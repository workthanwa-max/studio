"""Thai Neural TTS speech synthesizer with character voice profiles, emotion prosody, and pure Central Thai enforcement."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..application.ports import SpeechSynthesizer
from ..domain.errors import ArtifactError, ContractError
from .espeak_ng_tts import EspeakNGSpeechSynthesizer


ASCII_WORD_RE = re.compile(r"[A-Za-z]+")


@dataclass(frozen=True)
class VoiceProfile:
    neural_voice: str
    base_rate_pct: int
    base_pitch_hz: int
    eq_filter: str


CHARACTER_VOICE_PROFILES: dict[str, VoiceProfile] = {
    "narrator": VoiceProfile(
        neural_voice="th-TH-NiwatNeural",
        base_rate_pct=0,
        base_pitch_hz=-12,
        eq_filter="equalizer=f=105:t=q:w=1.0:g=4.0,equalizer=f=380:t=q:w=1.1:g=1.5,equalizer=f=3200:t=q:w=1.5:g=-2.0,acompressor=threshold=-18dB:ratio=2.5:attack=18:release=150",
    ),
    "conductor": VoiceProfile(
        neural_voice="th-TH-NiwatNeural",
        base_rate_pct=0,
        base_pitch_hz=0,
        eq_filter="equalizer=f=220:t=q:w=1.2:g=1.5,equalizer=f=2600:t=q:w=1.4:g=2.5,acompressor=threshold=-16dB:ratio=3.5:attack=5:release=80",
    ),
    "mali": VoiceProfile(
        neural_voice="th-TH-PremwadeeNeural",
        base_rate_pct=0,
        base_pitch_hz=2,
        eq_filter="equalizer=f=180:t=q:w=1.2:g=-1.5,equalizer=f=3400:t=q:w=1.4:g=2.0,acompressor=threshold=-18dB:ratio=2.5:attack=8:release=100",
    ),
}

VOICE_PROFILES_PATH = Path(__file__).resolve().parents[3] / "library" / "defaults" / "voices" / "profiles.json"

EMOTION_PROSODY: dict[str, tuple[int, int]] = {
    "neutral": (0, 0),
    "happy": (5, 4),
    "sad": (-7, -5),
    "angry": (6, 4),
    "uneasy": (-3, 2),
    "fear": (7, 5),
    "surprised": (6, 6),
    "mysterious": (-6, -4),
    "tense": (3, 2),
}


def _load_voice_profiles() -> dict[str, VoiceProfile]:
    if VOICE_PROFILES_PATH.is_file():
        try:
            raw = json.loads(VOICE_PROFILES_PATH.read_text(encoding="utf-8")).get("voices", {})
            loaded = {
                key: VoiceProfile(
                    neural_voice=str(val["neural_voice"]),
                    base_rate_pct=int(val.get("base_rate_pct", 0)),
                    base_pitch_hz=int(val.get("base_pitch_hz", 0)),
                    eq_filter=str(val.get("eq_filter", "acompressor=threshold=-18dB:ratio=2.5")),
                )
                for key, val in raw.items()
            }
            if loaded:
                return loaded
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass
    return CHARACTER_VOICE_PROFILES


def _fmt_signed(val: int, unit: str) -> str:
    return f"{val:+d}{unit}"


class ThaiNeuralSpeechSynthesizer(SpeechSynthesizer):
    """Synthesize authentic Central Thai dialogue via edge-tts with distinct character acoustics."""

    def __init__(self, ffmpeg: str | None = None, ffprobe: str | None = None) -> None:
        self._ffmpeg = ffmpeg or shutil.which("ffmpeg") or ""
        self._ffprobe = ffprobe or shutil.which("ffprobe") or ""
        self._edge_bin = os.environ.get("EDGE_TTS_BIN") or shutil.which("edge-tts") or ""
        self._fallback = EspeakNGSpeechSynthesizer(ffmpeg=self._ffmpeg, ffprobe=self._ffprobe)

    def synthesize_natural(self, text: str, voice_id: str, output_path: Path,
                           emotion: str = "neutral") -> tuple[Path, float]:
        """Synthesize pure Central Thai speech at natural speed with character acoustics and return (path, duration_sec)."""
        cleaned = text.strip()
        if not cleaned:
            raise ContractError("TTS needs non-empty dialogue text")
        if ASCII_WORD_RE.search(cleaned):
            raise ContractError(f"Central Thai dialogue must not contain English words: {cleaned}")
        if not self._ffmpeg or not self._ffprobe:
            raise ArtifactError("FFmpeg and ffprobe are required for Thai Neural TTS")

        edge_cmd = self._resolve_edge_tts_cmd()
        if edge_cmd is None:
            raise ArtifactError("edge-tts is required in .runtime/venv for Central Thai Neural TTS")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        raw_mp3 = output_path.with_name(f"{output_path.stem}.raw.mp3")
        profile = self._select_profile(voice_id)
        emo_rate, emo_pitch = EMOTION_PROSODY.get(emotion.lower(), EMOTION_PROSODY["neutral"])
        rate_val = max(-15, min(15, profile.base_rate_pct + emo_rate))
        pitch_val = max(-20, min(20, profile.base_pitch_hz + emo_pitch))
        rate_str = _fmt_signed(rate_val, "%")
        pitch_str = _fmt_signed(pitch_val, "Hz")

        request_timeout = max(10.0, float(os.environ.get("EDGE_TTS_TIMEOUT_SECONDS", "60")))
        # Preserve Edge TTS's natural delivery rate and all trailing syllables.
        # No tempo or sample-rate time manipulation is applied after synthesis.
        af_chain = f"silenceremove=start_periods=1:start_duration=0.03:start_threshold=-50dB,{profile.eq_filter},aresample=48000"
        try:
            last_err = ""
            for attempt in range(3):
                raw_mp3.unlink(missing_ok=True)
                try:
                    res = subprocess.run(
                        [*edge_cmd, "--voice", profile.neural_voice, f"--rate={rate_str}", f"--pitch={pitch_str}",
                         "--text", cleaned, "--write-media", str(raw_mp3)],
                        capture_output=True, text=True, timeout=request_timeout, check=False,
                    )
                except subprocess.TimeoutExpired:
                    last_err = f"edge-tts request exceeded {request_timeout:.0f}s on attempt {attempt + 1}"
                    if attempt < 2:
                        time.sleep(0.8 * (attempt + 1))
                        continue
                    raise ArtifactError(f"edge-tts timed out for voice {profile.neural_voice}: {last_err}")
                if res.returncode == 0 and raw_mp3.is_file() and raw_mp3.stat().st_size > 0:
                    break
                last_err = res.stderr.strip()
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
            else:
                raise ArtifactError(f"edge-tts failed for voice {profile.neural_voice}: {last_err}")

            encoded = subprocess.run(
                [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw_mp3),
                 "-af", af_chain, "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(output_path)],
                capture_output=True, text=True, timeout=60, check=False,
            )
            if encoded.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise ArtifactError(f"FFmpeg could not convert neural TTS WAV: {encoded.stderr.strip()}")

            probe = subprocess.run(
                [self._ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(output_path)],
                capture_output=True, text=True, timeout=15, check=False,
            )
            dur = float(probe.stdout.strip() or 0)
            if dur <= 0:
                raise ArtifactError("ffprobe could not measure synthesized Thai speech")
            return output_path, dur
        finally:
            raw_mp3.unlink(missing_ok=True)

    def synthesize(self, text: str, voice_id: str, duration_seconds: float, output_path: Path,
                   emotion: str = "neutral") -> Path:
        if duration_seconds <= 0:
            raise ContractError("TTS needs a positive timeline duration")
        if os.environ.get("STUDIO_TTS_PROVIDER", "auto").lower() == "espeak":
            return self._fallback.synthesize(text, voice_id, duration_seconds, output_path)

        raw_wav = output_path.with_name(f"{output_path.stem}.nat.wav")
        try:
            _, nat_dur = self.synthesize_natural(text, voice_id, raw_wav, emotion=emotion)
            # The timeline duration is a minimum slot, not permission to cut
            # the natural delivery. Preserve the whole utterance if it runs long.
            target_dur = max(duration_seconds, nat_dur + 0.45)
            filters = [
                f"apad=whole_dur={target_dur:.6f}",
                f"atrim=duration={target_dur:.6f}",
                "aresample=48000",
            ]
            encoded = subprocess.run(
                [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw_wav),
                 "-af", ",".join(filters), "-ac", "1", "-ar", "48000", "-t", f"{target_dur:.6f}",
                 "-c:a", "pcm_s16le", str(output_path)],
                capture_output=True, text=True, timeout=60, check=False,
            )
            if encoded.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise ArtifactError(f"FFmpeg could not lock neural TTS WAV: {encoded.stderr.strip()}")
            return output_path
        finally:
            raw_wav.unlink(missing_ok=True)

    def _resolve_edge_tts_cmd(self) -> list[str] | None:
        if self._edge_bin:
            return [self._edge_bin]
        venv_edge = Path(__file__).resolve().parents[3] / ".runtime" / "venv" / "bin" / "edge-tts"
        if venv_edge.is_file():
            return [str(venv_edge)]
        probe = subprocess.run([sys.executable, "-m", "edge_tts", "--help"],
                               capture_output=True, text=True, check=False)
        if probe.returncode == 0:
            return [sys.executable, "-m", "edge_tts"]
        return None

    @staticmethod
    def _select_profile(voice_id: str) -> VoiceProfile:
        profiles = _load_voice_profiles()
        lower = voice_id.lower()
        # 1. Exact profile key match (e.g. "char-hero:thai-male-young" or "watcher-narrator")
        for key, prof in profiles.items():
            if key in lower:
                return prof
        # 2. Narrator / Watcher archetype
        if any(tok in lower for tok in ("narrator", "watcher", "ผู้เฝ้ามอง")):
            return profiles.get("watcher-narrator", CHARACTER_VOICE_PROFILES["narrator"])
        # 3. Deterministic distinct voice selection per character_id
        male_pool = [p for k, p in profiles.items() if "-male-" in k] or [CHARACTER_VOICE_PROFILES["conductor"]]
        female_pool = [p for k, p in profiles.items() if "-female-" in k] or [CHARACTER_VOICE_PROFILES["mali"]]
        char_token = lower.split(":")[0] or lower
        digest = int(hashlib.sha256(char_token.encode("utf-8")).hexdigest(), 16)
        is_female = any(tok in lower for tok in ("female", "woman", "girl", "หญิง", "สาว"))
        is_male = (not is_female) and any(tok in lower for tok in ("male", "man", "boy", "conductor", "father", "elder", "officer", "นาย", "ชาย"))
        if is_male:
            return male_pool[digest % len(male_pool)]
        return female_pool[digest % len(female_pool)]
