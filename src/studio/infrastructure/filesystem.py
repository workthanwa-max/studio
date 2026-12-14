"""JSON project and render-state persistence adapter."""

import json
import hashlib
import uuid
from pathlib import Path
from typing import Any

from ..application.ports import ProjectRepository, RenderRepository
from ..domain.errors import ArtifactError, ContractError
from ..domain.models import EpisodeProject, RenderPlan
from ..domain.render_rules import scene_input_hash


def _atomic_json_write(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.parent / ".tmp"
    staging.mkdir(parents=True, exist_ok=True)
    temp = staging / f"{path.stem}-{uuid.uuid4().hex}.json"
    try:
        temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ContractError(f"Missing required file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ContractError(f"Invalid JSON in {path}:{exc.lineno}:{exc.colno}: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ContractError(f"Expected a JSON object in {path}")
    return value


class JsonProjectRepository(ProjectRepository):
    def load_episode(self, episode_dir: Path) -> EpisodeProject:
        root = episode_dir.resolve()
        series_path = root.parent.parent / "series.json"
        series_dir = series_path.parent
        scene_specs = {path.stem: _read_json(path) for path in sorted((root / "scenes").glob("*.json"))}
        series = _read_json(series_path)
        assets = _read_json(series_dir / "assets" / "manifest.json")
        asset_hashes = {item["asset_id"]: _asset_entry_hash(item, series_dir)
                        for item in assets.get("assets", []) if item.get("path")}
        scene_code_hashes: dict[str, str] = {}
        repository_root = Path(__file__).resolve().parents[3]
        renderer_sources = [
            repository_root / "src/studio/infrastructure/blender_npr_renderer.py",
            repository_root / "src/studio/infrastructure/ffmpeg_finalizer.py",
            repository_root / "src/studio/infrastructure/blender/scene_loader.py",
            repository_root / "src/studio/infrastructure/blender/shot_presets.py",
            repository_root / "src/studio/infrastructure/blender/runtime-profile.json",
        ]
        renderer_hash = _hash_file_set(renderer_sources, repository_root)
        return EpisodeProject(root, series, _read_json(root / "episode.json"),
                              _read_json(root / "story_spec.json"), _read_json(root / "timeline.json"),
                              assets, scene_specs, asset_hashes, scene_code_hashes, renderer_hash)

    def save_timeline(self, project: EpisodeProject, timeline: dict[str, Any]) -> None:
        _atomic_json_write(project.root / "timeline.json", timeline)


def _file_hash(path: Path, boundary: Path) -> str:
    target = path.resolve()
    if not target.is_relative_to(boundary.resolve()):
        return "unsafe"
    if not target.is_file():
        return "missing"
    digest = hashlib.sha256()
    with target.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _asset_entry_hash(entry: dict[str, Any], series_dir: Path) -> str:
    dependencies = entry.get("dependencies", [])
    paths = [entry["path"]]
    if isinstance(dependencies, list):
        paths.extend(value for value in dependencies if isinstance(value, str))
    animations = entry.get("animations", {})
    if isinstance(animations, dict):
        paths.extend(value for value in animations.values() if isinstance(value, str))
    rig_map_path = entry.get("rig_map_path")
    if isinstance(rig_map_path, str):
        paths.append(rig_map_path)
    digest = hashlib.sha256()
    for relative in sorted(set(paths)):
        path = (series_dir / relative).resolve()
        digest.update(relative.encode("utf-8"))
        digest.update(_file_hash(path, series_dir).encode("ascii"))
    digest.update(json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return "sha256:" + digest.hexdigest()


def _hash_file_set(paths: list[Path], boundary: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        digest.update(path.relative_to(boundary).as_posix().encode("utf-8"))
        digest.update(_file_hash(path, boundary).encode("ascii"))
    return "sha256:" + digest.hexdigest()


class JsonRenderRepository(RenderRepository):
    """Persists render plans and completion state in generated episode files."""

    def load_render_state(self, project: EpisodeProject) -> dict[str, Any]:
        path = project.root / "build" / "render-state.json"
        return _read_json(path) if path.exists() else {"schema_version": 1, "scenes": {}}

    def artifact_exists(self, project: EpisodeProject, artifact: str | None) -> bool:
        if not artifact:
            return False
        target = (project.root / artifact).resolve()
        return target.is_relative_to(project.root) and target.is_file()

    def save_render_plan(self, project: EpisodeProject, plan: RenderPlan) -> Path:
        path = project.root / "build" / "render-plan.json"
        _atomic_json_write(path, plan.as_json())
        return path

    def record_scene_artifact(self, project: EpisodeProject, scene_id: str, artifact: Path) -> None:
        target = artifact.resolve()
        if not target.is_file() or not target.is_relative_to(project.root):
            raise ArtifactError("Render artifact must exist inside the episode directory")
        state = self.load_render_state(project)
        state.setdefault("scenes", {})[scene_id] = {
            "input_hash": scene_input_hash(project, scene_id),
            "artifact": target.relative_to(project.root).as_posix(),
        }
        path = project.root / "build" / "render-state.json"
        _atomic_json_write(path, state)
