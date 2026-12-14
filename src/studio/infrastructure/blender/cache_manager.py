"""Persistent .blend scene cache manager to avoid cold-start VRM imports across chunks/rerenders."""

from __future__ import annotations

from pathlib import Path

from ...domain.models import EpisodeProject
from ...domain.render_rules import scene_input_hash


def scene_blend_cache_path(project: EpisodeProject, scene_id: str) -> Path:
    """Return a deterministic .blend cache path keyed by scene_id and SHA-256 input hash."""
    digest = scene_input_hash(project, scene_id).replace("sha256:", "")[:16]
    cache_dir = project.root / "build" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"{scene_id}-{digest}.blend"
