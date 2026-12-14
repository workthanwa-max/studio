"""Perspective camera presets for the NPR Blender scene loader."""

from __future__ import annotations

from typing import Any

PRESETS: dict[str, dict[str, Any]] = {
    "wide_establishing": {"position": (0.4, -13.5, 4.7), "target": (0.0, 2.8, 1.4), "lens_mm": 35.0, "fstop": 5.6, "roll_deg": 0.0},
    "imax_wide": {"position": (-0.6, -15.0, 4.2), "target": (0.0, 3.2, 1.5), "lens_mm": 28.0, "fstop": 8.0, "roll_deg": 0.0},
    "over_the_shoulder": {"position": (1.0, -3.6, 2.1), "target": (0.0, 1.5, 1.55), "lens_mm": 52.0, "fstop": 2.8, "roll_deg": 0.0},
    "close_up_prop": {"position": (0.45, -1.2, 1.65), "target": (0.0, -0.1, 1.35), "lens_mm": 75.0, "fstop": 2.0, "roll_deg": 0.0},
    "dramatic_low_angle": {"position": (-0.4, -8.2, 0.65), "target": (0.0, 1.4, 1.8), "lens_mm": 40.0, "fstop": 4.0, "roll_deg": -2.5},
    "dutch_tension": {"position": (0.55, -3.1, 1.45), "target": (0.0, 0.6, 1.45), "lens_mm": 45.0, "fstop": 2.8, "roll_deg": 6.5},
    "handheld_chase": {"position": (-0.35, -2.8, 1.55), "target": (0.0, 0.4, 1.35), "lens_mm": 35.0, "fstop": 2.8, "roll_deg": 2.0},
}

LEGACY_PRESETS = {
    "slow-push-in": "wide_establishing",
    "over-shoulder-to-wide": "over_the_shoulder",
    "wide-to-medium": "wide_establishing",
    "two-shot-aisle": "over_the_shoulder",
    "close-up-insert": "close_up_prop",
}
