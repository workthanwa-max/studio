"""Local GPU F5-TTS Thai speech synthesizer with natural phrasing, breathing pauses, and zero-shot voice cloning."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from ..application.ports import SpeechSynthesizer
from ..domain.errors import ArtifactError, ContractError

ASCII_WORD_RE = re.compile(r"[A-Za-z]+")
REFS_DIR = Path(__file__).resolve().parents[3] / "library" / "defaults" / "voices" / "refs"

# Preserve natural human speaking cadence (1.0x); emotion is driven by Multi-Emotion Reference Audio Bank
DEFAULT_NATURAL_SPEED = 0.96

_SHARED_F5_MODEL: Any = None


def _get_f5_model() -> Any:
    global _SHARED_F5_MODEL
    if _SHARED_F5_MODEL is None:
        from f5_tts_th.tts import TTS

        model_ver = os.environ.get("STUDIO_F5_MODEL", "v1").strip() or "v1"
        _SHARED_F5_MODEL = TTS(model=model_ver)
    return _SHARED_F5_MODEL


class F5ThaiSpeechSynthesizer(SpeechSynthesizer):
    """Synthesize natural human-like Central Thai speech locally on GPU via F5-TTS Thai."""

    def __init__(self, ffmpeg: str | None = None, ffprobe: str | None = None) -> None:
        self._ffmpeg = ffmpeg or shutil.which("ffmpeg") or ""
        self._ffprobe = ffprobe or shutil.which("ffprobe") or ""

    def _select_ref(self, voice_id: str, emotion: str = "neutral") -> tuple[Path, str, bool]:
        manifest_path = REFS_DIR / "manifest.json"
        if not manifest_path.is_file():
            raise ArtifactError(f"Missing F5 reference voice manifest: {manifest_path}")
        refs = json.loads(manifest_path.read_text(encoding="utf-8")).get("refs", {})
        lower = voice_id.lower()
        emo = emotion.lower()
        is_narrator = any(tok in lower for tok in ("narrator", "watcher", "ผู้เฝ้ามอง"))

        def _pick_emotion(entry: dict[str, Any]) -> tuple[Path, str]:
            emo_bank = entry.get("emotions") or {}
            if emo in emo_bank and (REFS_DIR / emo_bank[emo]["audio"]).is_file():
                return REFS_DIR / emo_bank[emo]["audio"], emo_bank[emo]["ref_text"]
            return REFS_DIR / entry["audio"], entry["ref_text"]

        if is_narrator and "watcher-narrator" in refs:
            a, t = _pick_emotion(refs["watcher-narrator"])
            return a, t, True
        for key, entry in refs.items():
            if key in lower:
                a, t = _pick_emotion(entry)
                return a, t, key == "watcher-narrator"
        is_female = any(tok in lower for tok in ("female", "woman", "girl", "ing", "mali", "หญิง"))
        fallback_key = "thai-female-sharp" if is_female else "thai-male-authority"
        entry = refs.get(fallback_key) or next(iter(refs.values()))
        a, t = _pick_emotion(entry)
        return a, t, is_narrator

    def synthesize_natural(
        self,
        text: str,
        voice_id: str,
        output_path: Path,
        emotion: str = "neutral",
    ) -> tuple[Path, float]:
        cleaned = text.strip()
        if not cleaned:
            raise ContractError("TTS needs non-empty dialogue text")
        if ASCII_WORD_RE.search(cleaned):
            raise ContractError(f"Central Thai dialogue must not contain English words: {cleaned}")
        if not self._ffmpeg or not self._ffprobe:
            raise ArtifactError("FFmpeg and ffprobe are required for F5-TTS Thai")

        import numpy as np
        import soundfile as sf

        ref_audio, ref_text, is_narrator = self._select_ref(voice_id, emotion=emotion)
        if not ref_audio.is_file():
            raise ArtifactError(f"Missing reference audio for F5-TTS: {ref_audio}")

        tts = _get_f5_model()
        speed = DEFAULT_NATURAL_SPEED
        # Split on natural Thai phrase breaks for organic breathing pauses
        clauses = [c.strip() for c in re.split(r"\s{2,}|\.\.\.|—", cleaned) if c.strip()]
        if not clauses:
            clauses = [cleaned]

        segments = []
        sr = 24000
        pause_samples = int(sr * (0.24 if emotion.lower() in {"mysterious", "sad", "uneasy"} else 0.16))
        for idx, clause in enumerate(clauses):
            wav = tts.infer(
                ref_audio=str(ref_audio),
                ref_text=ref_text,
                gen_text=clause,
                step=32,
                cfg=2.0,
                speed=speed,
            )
            arr = np.asarray(wav, dtype=np.float32).reshape(-1)
            segments.append(arr)
            if idx < len(clauses) - 1:
                segments.append(np.zeros(pause_samples, dtype=np.float32))

        full_wav = np.concatenate(segments) if len(segments) > 1 else segments[0]
        output_path.parent.mkdir(parents=True, exist_ok=True)
        raw_wav = output_path.with_name(f"{output_path.stem}.f5raw.wav")
        try:
            sf.write(str(raw_wav), full_wav, sr)
            # Subtle analog warmth + de-harshness; Watcher gets soft cinematic space reverb
            af_parts = [
                "silenceremove=start_periods=1:start_duration=0.03:start_threshold=-48dB",
                "highpass=f=75",
                "lowpass=f=11500",
                "equalizer=f=4800:t=q:w=1.5:g=-1.8",
            ]
            if is_narrator:
                af_parts.append("equalizer=f=110:t=q:w=1.0:g=3.0")
                af_parts.append("aecho=0.8:0.86:38|76:0.15|0.08")
            af_parts.append("acompressor=threshold=-18dB:ratio=2.2:attack=12:release=120")
            af_parts.append("aresample=48000")

            encoded = subprocess.run(
                [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw_wav),
                 "-af", ",".join(af_parts), "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(output_path)],
                capture_output=True, text=True, timeout=60, check=False,
            )
            if encoded.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise ArtifactError(f"FFmpeg post-process failed for F5-TTS: {encoded.stderr.strip()}")

            probe = subprocess.run(
                [self._ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(output_path)],
                capture_output=True, text=True, timeout=15, check=False,
            )
            dur = float(probe.stdout.strip() or 0)
            if dur <= 0:
                raise ArtifactError("ffprobe could not measure F5-TTS WAV duration")
            return output_path, dur
        finally:
            raw_wav.unlink(missing_ok=True)

    def synthesize(
        self,
        text: str,
        voice_id: str,
        duration_seconds: float,
        output_path: Path,
        emotion: str = "neutral",
    ) -> Path:
        self.synthesize_natural(text, voice_id, output_path, emotion=emotion)
        return output_path
