"""Unified camera rig helper for Blender matching the domain CAMERA_GRAMMAR."""

from __future__ import annotations

from typing import Any

from .shot_presets import LEGACY_PRESETS, PRESETS


def resolve_camera_preset(preset_name: str) -> dict[str, Any]:
    canonical = LEGACY_PRESETS.get(preset_name, preset_name)
    return dict(PRESETS.get(canonical, PRESETS["wide_establishing"]))
