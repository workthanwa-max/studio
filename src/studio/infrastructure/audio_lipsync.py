"""Frame-accurate audio-driven lip-sync analyzer using stdlib WAV PCM amplitude + Thai visemes."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path
from typing import Any


def extract_thai_visemes(text: str) -> list[str]:
    seq: list[str] = []
    for ch in str(text or ""):
        if ch in "ะาำไใั":
            seq.append("aa")
        elif ch in "ิีึื":
            seq.append("ih")
        elif ch in "ุู":
            seq.append("ou")
        elif ch in "เแ":
            seq.append("ee")
        elif ch in "โอ":
            seq.append("oh")
    return seq or ["aa", "ee", "oh", "ih"]


def analyze_wav_lipsync(
    wav_path: Path,
    text: str,
    start_frame: int,
    end_frame: int,
    fps: int = 30,
    silence_threshold: float = 0.025,
) -> list[dict[str, Any]]:
    """Compute per-frame viseme and jawOpen weights from a real 16-bit PCM WAV file."""
    total_frames = max(1, int(end_frame) - int(start_frame))
    visemes = extract_thai_visemes(text)
    if not wav_path.is_file():
        return _fallback_text_lipsync(visemes, start_frame, total_frames)

    try:
        with wave.open(str(wav_path), "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            if sampwidth != 2 or framerate <= 0 or nframes <= 0:
                return _fallback_text_lipsync(visemes, start_frame, total_frames)
            raw = wf.readframes(nframes)
    except (wave.Error, OSError):
        return _fallback_text_lipsync(visemes, start_frame, total_frames)

    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    if channels > 1:
        samples = samples[::channels]

    samples_per_video_frame = max(1, int(round(framerate / max(1, fps))))
    rms_values: list[float] = []
    for idx in range(total_frames):
        s0 = idx * samples_per_video_frame
        s1 = min(len(samples), s0 + samples_per_video_frame)
        if s0 >= len(samples) or s1 <= s0:
            rms_values.append(0.0)
            continue
        chunk = samples[s0:s1]
        mean_sq = sum(val * val for val in chunk) / len(chunk)
        rms_values.append(math.sqrt(mean_sq) / 32768.0)

    peak = max(rms_values, default=0.0)
    norm = max(peak, 0.08)

    keyframes: list[dict[str, Any]] = []
    active_frame_indices = [i for i, r in enumerate(rms_values) if (r / norm) >= silence_threshold]
    active_count = max(1, len(active_frame_indices))
    active_rank = 0
    for idx, rms in enumerate(rms_values):
        energy = min(1.0, rms / norm)
        frame = int(start_frame) + idx
        if energy < silence_threshold:
            keyframes.append({"frame": frame, "viseme": "sil", "weight": 0.0, "jaw_open": 0.0})
            continue
        v_idx = min(len(visemes) - 1, int((active_rank / active_count) * len(visemes)))
        active_rank += 1
        viseme = visemes[v_idx]
        weight = round(min(0.92, 0.22 + energy * 0.68), 3)
        jaw = round(weight * (0.62 if viseme == "aa" else 0.32), 3)
        keyframes.append({"frame": frame, "viseme": viseme, "weight": weight, "jaw_open": jaw})
    return _smooth_viseme_curve(keyframes)


def _smooth_viseme_curve(keyframes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply 3-frame cosine-weighted smoothing so jaw and viseme weights move organically without jitter."""
    if len(keyframes) < 3:
        return keyframes
    smoothed: list[dict[str, Any]] = []
    for i, cur in enumerate(keyframes):
        prev_kf = keyframes[max(0, i - 1)]
        next_kf = keyframes[min(len(keyframes) - 1, i + 1)]
        w = round(0.25 * prev_kf["weight"] + 0.50 * cur["weight"] + 0.25 * next_kf["weight"], 3)
        j = round(0.25 * prev_kf["jaw_open"] + 0.50 * cur["jaw_open"] + 0.25 * next_kf["jaw_open"], 3)
        smoothed.append({**cur, "weight": w, "jaw_open": j})
    return smoothed


def _fallback_text_lipsync(visemes: list[str], start_frame: int, total_frames: int) -> list[dict[str, Any]]:
    keyframes: list[dict[str, Any]] = []
    for idx in range(total_frames):
        v = visemes[min(len(visemes) - 1, int((idx / max(1, total_frames)) * len(visemes)))]
        pulse = round(0.45 + 0.35 * abs(math.sin(idx * 0.45)), 3)
        keyframes.append({
            "frame": int(start_frame) + idx,
            "viseme": v,
            "weight": pulse,
            "jaw_open": round(pulse * (0.6 if v == "aa" else 0.3), 3),
        })
    return keyframes
