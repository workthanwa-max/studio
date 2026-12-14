"""Local Thai speech adapter built from espeak-ng and FFmpeg."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ..application.ports import SpeechSynthesizer
from ..domain.errors import ArtifactError, ContractError


class EspeakNGSpeechSynthesizer(SpeechSynthesizer):
    def __init__(self, executable: str | None = None, ffmpeg: str | None = None,
                 ffprobe: str | None = None) -> None:
        self._executable = executable or os.environ.get("ESPEAK_NG_BIN") or shutil.which("espeak-ng") or ""
        self._ffmpeg = ffmpeg or shutil.which("ffmpeg") or ""
        self._ffprobe = ffprobe or shutil.which("ffprobe") or ""

    def synthesize(self, text: str, voice_id: str, duration_seconds: float, output_path: Path,
                   emotion: str = "neutral") -> Path:
        if not self._executable:
            raise ArtifactError("espeak-ng is required; install it with: sudo apt install -y espeak-ng")
        if not self._ffmpeg or not self._ffprobe:
            raise ArtifactError("FFmpeg and ffprobe are required to lock WAV duration to the timeline")
        if not text.strip() or duration_seconds <= 0:
            raise ContractError("TTS needs non-empty dialogue text and a positive timeline duration")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path = output_path.with_name(f"{output_path.stem}.raw.wav")
        pitch = "72" if "female" in voice_id.lower() else "43"
        result = subprocess.run([self._executable, "-v", "th", "-s", "155", "-p", pitch,
                                 "-w", str(raw_path), "--stdin"], input=text, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=30, check=False)
        try:
            if result.returncode != 0 or not raw_path.is_file() or raw_path.stat().st_size == 0:
                raise ArtifactError(f"espeak-ng failed for voice {voice_id}: {result.stderr.strip()}")
            probe = subprocess.run([self._ffprobe, "-v", "error", "-show_entries", "format=duration",
                                    "-of", "default=noprint_wrappers=1:nokey=1", str(raw_path)],
                                   capture_output=True, text=True, timeout=15, check=False)
            raw_duration = float(probe.stdout.strip() or 0) if probe.returncode == 0 else 0
            if raw_duration <= 0:
                raise ArtifactError("ffprobe could not measure synthesized Thai speech")
            tempo = raw_duration / duration_seconds
            filters: list[str] = []
            while tempo > 2.0:
                filters.append("atempo=2.0")
                tempo /= 2.0
            if tempo > 1.001:
                filters.append(f"atempo={tempo:.6f}")
            filters.extend((f"apad=whole_dur={duration_seconds:.6f}",
                            f"atrim=duration={duration_seconds:.6f}", "aresample=48000"))
            command = [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw_path),
                       "-af", ",".join(filters), "-ac", "1", "-ar", "48000", "-t", f"{duration_seconds:.6f}",
                       "-c:a", "pcm_s16le", str(output_path)]
            encoded = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
            if encoded.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise ArtifactError(f"FFmpeg could not lock dialogue WAV: {encoded.stderr.strip()}")
            return output_path
        finally:
            raw_path.unlink(missing_ok=True)
