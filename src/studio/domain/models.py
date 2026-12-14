"""Typed contracts shared inside the domain and application layers."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict


class SceneTime(TypedDict):
    scene_id: str
    start_frame: int
    end_frame: int
    events: list[dict[str, Any]]


class EpisodeDocument(TypedDict):
    schema_version: int
    episode_id: str
    series_id: str
    episode_number: int
    title: str
    status: str


@dataclass(frozen=True)
class EpisodeProject:
    root: Path
    series: dict[str, Any]
    episode: EpisodeDocument
    story: dict[str, Any]
    timeline: dict[str, Any]
    assets: dict[str, Any]
    scene_specs: dict[str, dict[str, Any]]
    asset_hashes: dict[str, str] = field(default_factory=dict)
    scene_code_hashes: dict[str, str] = field(default_factory=dict)
    renderer_hash: str = "missing"


@dataclass(frozen=True)
class SceneRenderPlan:
    scene_id: str
    input_hash: str
    action: str


@dataclass(frozen=True)
class RenderPlan:
    schema_version: int
    series_id: str
    episode_id: str
    scenes: tuple[SceneRenderPlan, ...]

    def as_json(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "series_id": self.series_id,
                "episode_id": self.episode_id,
                "scenes": [{"scene_id": s.scene_id, "input_hash": s.input_hash, "action": s.action}
                           for s in self.scenes]}
