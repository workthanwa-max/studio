"""Stage 1: create real dialogue WAVs and lock Audio-First timeline frames."""

from __future__ import annotations

import math
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from ...application.ports import SpeechSynthesizer
from ...domain.errors import ContractError
from ..projects.service import ProjectService


SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


class AudioProductionService:
    def __init__(self, projects: ProjectService, synthesizer: SpeechSynthesizer) -> None:
        self._projects = projects
        self._synthesizer = synthesizer

    def generate_dialogue(self, episode_dir: Path, force: bool = False) -> list[Path]:
        project = self._projects.get_episode(episode_dir)
        dialogue = {item["line_id"]: item for item in project.story.get("dialogue", [])}
        events = [(scene, event) for scene in project.timeline["scenes"] for event in scene.get("events", [])
                  if event.get("line_id")]
        timed_lines = {event["line_id"] for _, event in events}
        missing = sorted(set(dialogue) - timed_lines)
        if missing:
            raise ContractError("Every dialogue line needs a timed timeline event before TTS: " + ", ".join(missing))
        if not events:
            raise ContractError("No dialogue events were found to synthesize")

        fps = int(project.timeline["fps"])
        # Keep only a brief natural breath between lines. Dialogue itself is
        # never time-stretched or clipped to fit the episode target.
        lead_frames = max(2, round(fps * 0.07))
        tail_frames = max(5, round(fps * 0.15))

        staging = project.root / "build" / ".tmp" / f"audio-{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=True)
        outputs: list[tuple[Path, Path]] = []
        updated_timeline = {
            **project.timeline,
            "scenes": [
                dict(scene, events=[dict(event) for event in scene.get("events", [])])
                for scene in project.timeline["scenes"]
            ],
        }

        try:
            cursor = 0
            for scene in updated_timeline["scenes"]:
                scene_start = cursor
                scene_events = scene.get("events", [])
                if not scene_events:
                    dur_frames = max(fps * 2, scene["end_frame"] - scene["start_frame"])
                    scene["start_frame"] = scene_start
                    scene["end_frame"] = scene_start + dur_frames
                    cursor = scene["end_frame"]
                    continue

                for event in scene_events:
                    if not event.get("line_id"):
                        dur_frames = max(fps, event["end_frame"] - event["start_frame"])
                        event["start_frame"] = cursor
                        event["end_frame"] = cursor + dur_frames
                        cursor = event["end_frame"]
                        continue

                    line = dialogue[event["line_id"]]
                    if not SAFE_ID.fullmatch(str(scene.get("scene_id", ""))) or not SAFE_ID.fullmatch(str(event.get("event_id", ""))):
                        raise ContractError(f"Unsafe event ID for dialogue {event['line_id']}")

                    relative = f"audio/dialogue/{scene['scene_id']}-{event['event_id']}.wav"
                    final_path = (project.root / relative).resolve()
                    if not final_path.is_relative_to(project.root):
                        raise ContractError(f"Unsafe audio path for {event['event_id']}")

                    speaker = line.get("character_id") or event.get("actor")
                    blocking = next(
                        (actor for actor in project.scene_specs[scene["scene_id"]].get("blocking", [])
                         if actor.get("character_id") == speaker),
                        {},
                    )
                    emotion = event.get("emotion", line.get("emotion", blocking.get("emotion", "neutral")))
                    voice_hint = f"{speaker}:{line.get('voice_id', 'th-neutral')}"

                    staged_path = staging / f"{scene['scene_id']}-{event['event_id']}.wav"
                    synth_natural = getattr(self._synthesizer, "synthesize_natural", None)
                    if callable(synth_natural):
                        _, nat_dur = synth_natural(line["text"], voice_hint, staged_path, emotion=emotion)
                        speech_frames = max(12, math.ceil(nat_dur * fps))
                    else:
                        speech_frames = max(12, event["end_frame"] - event["start_frame"])
                        self._synthesizer.synthesize(line["text"], voice_hint, speech_frames / fps, staged_path)

                    ev_start = cursor + lead_frames
                    ev_end = ev_start + speech_frames
                    event["start_frame"] = ev_start
                    event["end_frame"] = ev_end
                    event["audio_ref"] = relative
                    event["subtitle"] = line["text"]
                    cursor = ev_end + tail_frames
                    outputs.append((staged_path, final_path))

                scene["start_frame"] = scene_start
                scene["end_frame"] = max(scene_start + fps, cursor)
                cursor = scene["end_frame"]

            target_seconds = float(project.series.get("target_episode_seconds", 60))
            target_frames = round(target_seconds * fps)
            max_frames = round((target_seconds + 5.0) * fps)
            if not target_seconds or cursor > max_frames:
                raise ContractError(
                    f"Natural dialogue runs {cursor / fps:.1f}s, beyond the {target_seconds + 5.0:.1f}s rough-cut limit; shorten the script"
                )
            if not updated_timeline["scenes"]:
                raise ContractError("Cannot place an ambience bed without a timed scene")
            # Preserve natural dialogue if it needs a few more seconds than
            # the nominal one-minute target. Never speed up or clip speech.
            target_frames = max(target_frames, cursor)
            updated_timeline["scenes"][-1]["end_frame"] = target_frames
            cursor = target_frames

            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise ContractError("FFmpeg is required to build the continuous train ambience bed")
            bed_relative = "audio/ambience/night-train.wav"
            bed_path = (project.root / bed_relative).resolve()
            if not bed_path.is_relative_to(project.root):
                raise ContractError("Unsafe ambience bed path")
            staged_bed = staging / "night-train-bed.wav"
            seconds = target_frames / fps
            noise_args = [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.16:sample_rate=48000:duration={seconds:.3f}",
                "-f", "lavfi", "-i", f"anoisesrc=color=white:amplitude=0.025:sample_rate=48000:duration={seconds:.3f}",
                "-f", "lavfi", "-i", f"sine=frequency=57:sample_rate=48000:duration={seconds:.3f}",
                "-filter_complex",
                "[0:a]lowpass=f=190,volume=0.9, acompressor=threshold=-28dB:ratio=2.0[rumble];"
                "[1:a]highpass=f=900,lowpass=f=5200,volume=0.22[air];"
                "[2:a]volume=0.035,tremolo=f=0.18:d=0.16[rail];"
                "[rumble][air][rail]amix=inputs=3:duration=longest:normalize=0,"
                f"afade=t=in:st=0:d=1.5,afade=t=out:st={max(0,seconds - 2):.3f}:d=2,alimiter=limit=0.95[out]",
                "-map", "[out]", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(staged_bed),
            ]
            result = subprocess.run(noise_args, capture_output=True, text=True, check=False)
            if result.returncode or not staged_bed.is_file() or staged_bed.stat().st_size == 0:
                raise ContractError(f"Could not build train ambience bed: {result.stderr.strip()}")
            updated_timeline["audio_bed"] = {
                "audio_ref": bed_relative, "start_frame": 0, "end_frame": target_frames,
            }

            for staged_path, final_path in outputs:
                final_path.parent.mkdir(parents=True, exist_ok=True)
                staged_path.replace(final_path)
            bed_path.parent.mkdir(parents=True, exist_ok=True)
            staged_bed.replace(bed_path)
            self._projects.update_timeline(episode_dir, updated_timeline)
            return [final for _, final in outputs] + [bed_path]
        finally:
            shutil.rmtree(staging, ignore_errors=True)
