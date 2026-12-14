"""Shared FFmpeg assembly, audio mux, and release measurements for render adapters."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..domain.errors import ArtifactError, ContractError
from ..domain.models import EpisodeProject


class FFmpegFinalizer:
    def __init__(self, ffmpeg: str | None = None) -> None:
        self._ffmpeg = ffmpeg or shutil.which("ffmpeg") or ""

    def assemble_episode(self, scene_paths: list[Path], output_path: Path) -> Path:
        if not self._ffmpeg:
            raise ArtifactError("FFmpeg is required to assemble the rendered scenes")
        if not scene_paths or any(not path.is_file() for path in scene_paths):
            raise ArtifactError("Every scene MP4 must exist before episode assembly")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        staging = output_path.parent / ".tmp"
        staging.mkdir(parents=True, exist_ok=True)
        manifest = staging / "scene-concat.txt"
        temp = staging / f"{output_path.stem}.assembling.mp4"
        manifest.write_text("".join(f"file '{path.resolve().as_posix()}'\n" for path in scene_paths), encoding="utf-8")
        try:
            result = subprocess.run([self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
                                     "-safe", "0", "-i", str(manifest), "-c", "copy", "-movflags", "+faststart",
                                     str(temp)], capture_output=True, text=True, check=False)
            if result.returncode or not temp.is_file() or temp.stat().st_size < 1024:
                raise ArtifactError(f"FFmpeg concat failed: {result.stderr.strip()}")
            temp.replace(output_path)
            return output_path
        finally:
            manifest.unlink(missing_ok=True)
            temp.unlink(missing_ok=True)

    def mux_episode(self, project: EpisodeProject, scene_paths: list[Path], output_path: Path) -> dict[str, Any]:
        if not self._ffmpeg:
            raise ArtifactError("FFmpeg is required to mux the episode")
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise ArtifactError("ffprobe is required for release QA")
        events = [(scene, event) for scene in project.timeline["scenes"] for event in scene.get("events", [])
                  if event.get("line_id")]
        if not events:
            raise ContractError("Cannot release without dialogue audio referenced by timeline.json")
        audio_paths: list[Path] = []
        delays: list[int] = []
        for _, event in events:
            audio_ref = event.get("audio_ref")
            if not audio_ref:
                raise ContractError(f"No audio_ref for dialogue event {event.get('event_id')}")
            audio_path = (project.root / audio_ref).resolve()
            if not audio_path.is_relative_to(project.root) or not audio_path.is_file() or audio_path.stat().st_size == 0:
                raise ContractError(f"Missing or empty dialogue audio: {audio_ref}")
            audio_paths.append(audio_path)
            delays.append(round(event["start_frame"] * 1000 / project.timeline["fps"]))

        frame_end = max(item["end_frame"] for item in project.timeline["scenes"])
        duration = frame_end / project.timeline["fps"]
        bed_spec = project.timeline.get("audio_bed")
        if bed_spec:
            bed_path = (project.root / bed_spec.get("audio_ref", "")).resolve()
            if (not bed_path.is_relative_to(project.root) or not bed_path.is_file()
                    or bed_path.stat().st_size == 0):
                raise ContractError("Missing episode ambience audio bed")
        else:
            bed_path = None
        build, output_path = project.root / "build", output_path.resolve()
        staging = build / ".tmp"
        staging.mkdir(parents=True, exist_ok=True)
        silent, mix, final = staging / "release-video.mp4", staging / "mix.wav", staging / "final_movie.mp4"
        self.assemble_episode(scene_paths, silent)
        command = [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        for audio in audio_paths:
            command.extend(["-i", str(audio)])
        if bed_path:
            command.extend(["-i", str(bed_path)])
        labels, filters = [], []
        for index, delay in enumerate(delays):
            labels.append(f"[a{index}]")
            filters.append(f"[{index}:a]adelay={delay}|{delay},aresample=48000[a{index}]")
        if bed_path:
            bed_index = len(audio_paths)
            filters.append(
                f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,"
                f"asplit=2[dlg_out][dlg_key]"
            )
            filters.append(f"[{bed_index}:a]volume=0.72,aresample=48000[bed_in]")
            filters.append(
                "[bed_in][dlg_key]sidechaincompress=threshold=0.04:ratio=4:attack=40:release=350[bed_ducked]"
            )
            filters.append(
                f"[dlg_out][bed_ducked]amix=inputs=2:duration=longest:normalize=0,"
                f"apad=whole_dur={duration:.6f},atrim=duration={duration:.6f}[rawmix]"
            )
        else:
            filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,"
                           f"apad=whole_dur={duration:.6f},atrim=duration={duration:.6f}[rawmix]")
        raw_mix = staging / "raw_mix.wav"
        command += ["-filter_complex", ";".join(filters), "-map", "[rawmix]", "-t", f"{duration:.6f}",
                    "-c:a", "pcm_s16le", str(raw_mix)]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode:
            raise ArtifactError(f"Audio mix failed: {result.stderr.strip()}")
        # Two-pass loudnorm ensures sparse dialogue hits -14 LUFS and <= -1 dBTP cleanly
        pass1 = subprocess.run(
            [self._ffmpeg, "-hide_banner", "-i", str(raw_mix), "-af",
             "loudnorm=I=-13.8:TP=-2.0:LRA=11:print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, check=False,
        )
        norm_filter = "loudnorm=I=-13.8:TP=-2.0:LRA=11"
        if pass1.returncode == 0 and "{" in pass1.stderr:
            try:
                stats_json = pass1.stderr[pass1.stderr.rfind("{"):pass1.stderr.rfind("}") + 1]
                stats = json.loads(stats_json)
                norm_filter = (
                    f"loudnorm=I=-13.8:TP=-2.0:LRA=11:measured_I={stats['input_i']}:"
                    f"measured_TP={stats['input_tp']}:measured_LRA={stats['input_lra']}:"
                    f"measured_thresh={stats['input_thresh']}:offset={stats['target_offset']}:linear=true"
                )
            except (ValueError, KeyError):
                pass
        pass2 = subprocess.run(
            [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw_mix),
             "-af", norm_filter, "-ar", "48000", "-ac", "1",
             "-t", f"{duration:.6f}", "-c:a", "pcm_s16le", str(mix)],
            capture_output=True, text=True, check=False,
        )
        if pass2.returncode:
            raise ArtifactError(f"Audio loudnorm failed: {pass2.stderr.strip()}")
        srt_path = self.write_episode_srt(project, build / "subtitles.srt")
        post = project.timeline.get("post_production") or {}
        lut_rel = str(post.get("lut_path", "")).strip()
        lut_path = (project.root.parent.parent / lut_rel).resolve() if lut_rel else None
        use_lut = bool(lut_path and lut_path.is_relative_to(project.root.parent.parent.resolve()) and lut_path.is_file())

        mux_cmd = [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent), "-i", str(mix)]
        if srt_path:
            mux_cmd.extend(["-i", str(srt_path)])
        mux_cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
        if srt_path:
            mux_cmd.extend(["-map", "2:s:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=tha"])
        if use_lut and lut_path:
            mux_cmd.extend(["-vf", f"lut3d={lut_path.as_posix()}", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p"])
        else:
            mux_cmd.extend(["-c:v", "copy"])
        mux_cmd.extend(["-c:a", "aac", "-b:a", "192k", "-t", f"{duration:.6f}", "-movflags", "+faststart", str(final)])
        result = subprocess.run(mux_cmd, capture_output=True, text=True, check=False)
        if result.returncode:
            raise ArtifactError(f"Video/audio mux failed: {result.stderr.strip()}")
        probe = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(final)],
                               capture_output=True, text=True, check=False)
        if probe.returncode:
            raise ArtifactError(f"ffprobe failed after mux: {probe.stderr.strip()}")
        metadata = json.loads(probe.stdout)
        streams = metadata.get("streams", [])
        video = next((item for item in streams if item.get("codec_type") == "video"), {})
        audio = next((item for item in streams if item.get("codec_type") == "audio"), {})
        measured = float(metadata.get("format", {}).get("duration", 0))
        fps, width, height = project.timeline["fps"], project.timeline["resolution"]["width"], project.timeline["resolution"]["height"]
        if not video or not audio or abs(measured - duration) > 1 / fps:
            raise ArtifactError("Release QA failed: missing stream or duration outside one frame")
        if (int(video.get("width", 0)) != width or int(video.get("height", 0)) != height
                or video.get("avg_frame_rate") != f"{fps}/1"):
            raise ArtifactError("Release QA failed: resolution or FPS differs from timeline.json")
        loudness = subprocess.run([self._ffmpeg, "-hide_banner", "-i", str(final), "-vn", "-filter_complex",
                                   "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True, check=False)
        if loudness.returncode:
            raise ArtifactError(f"ebur128 audio QA failed: {loudness.stderr.strip()}")
        integrated = self._parse(loudness.stderr, r"I:\s*(-?inf|-?[0-9.]+)\s+LUFS")
        peak = self._parse(loudness.stderr, r"Peak:\s*(-?inf|-?[0-9.]+)\s+dBFS")
        if integrated is None or peak is None or peak > -1.0 or not -16.0 <= integrated <= -12.0:
            raise ArtifactError("Release QA failed: loudness must be near -14 LUFS and true peak at/below -1 dBTP")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        final.replace(output_path)
        audio_dir = project.root / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        mix.replace(audio_dir / "mix.wav")
        report = {"schema_version": 1, "status": "PASSED", "video": {"codec": video.get("codec_name"),
                  "width": width, "height": height, "fps": fps, "duration_seconds": measured,
                  "duration_tolerance_frames": 1}, "audio": {"codec": audio.get("codec_name"),
                  "sample_rate": int(audio.get("sample_rate", 0)), "channels": int(audio.get("channels", 0)),
                  "integrated_loudness_lufs": integrated, "true_peak_dbtp": peak,
                  "loudness_target_lufs": -14, "true_peak_ceiling_dbtp": -1,
                  "normalization": "ffmpeg loudnorm"}, "dialogue_events": len(events)}
        report_temp = staging / "qa_report.json"
        report_temp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report_temp.replace(build / "qa_report.json")
        shutil.rmtree(staging, ignore_errors=True)
        return report

    @staticmethod
    def _parse(output: str, pattern: str) -> float | None:
        values = re.findall(pattern, output)
        if not values:
            return None
        try:
            return float(values[-1])
        except ValueError:
            return None

    @staticmethod
    def _format_srt_time(seconds: float) -> str:
        ms_total = max(0, int(round(seconds * 1000)))
        hrs, rem = divmod(ms_total, 3600_000)
        mins, rem = divmod(rem, 60_000)
        secs, ms = divmod(rem, 1000)
        return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"

    @classmethod
    def write_episode_srt(cls, project: EpisodeProject, output_path: Path) -> Path | None:
        fps = max(1, int(project.timeline.get("fps", 30)))
        dialogue_by_id = {d["line_id"]: d for d in project.story.get("dialogue", [])}
        entries: list[str] = []
        idx = 1
        for scene in project.timeline.get("scenes", []):
            for ev in scene.get("events", []):
                text = str(ev.get("subtitle") or dialogue_by_id.get(ev.get("line_id"), {}).get("text", "")).strip()
                if not text:
                    continue
                t0 = cls._format_srt_time(int(ev["start_frame"]) / fps)
                t1 = cls._format_srt_time(int(ev["end_frame"]) / fps)
                entries.append(f"{idx}\n{t0} --> {t1}\n{text}\n")
                idx += 1
        if not entries:
            return None
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("\n".join(entries), encoding="utf-8")
        return output_path
