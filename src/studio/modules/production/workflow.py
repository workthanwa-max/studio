"""Hard-gated episode workflow and its durable, hash-aware state machine."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
import re
import uuid
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from PIL import Image
from ...domain.errors import ArtifactError, ContractError, StudioError
from ...domain.models import EpisodeProject
from ...domain.render_rules import scene_input_hash
from ...application.ports import MediaRenderer
from ..projects.service import ProjectService
from .service import ProductionService


STAGES = ("0_plan", "1_audio", "2_assets", "3_scenes", "4_preview", "5_release")
APPROVAL_STAGES = {0: "0_plan", 4: "4_preview"}
SCHEMAS = Path(__file__).resolve().parents[4] / "schemas"
RENDERER_SOURCE = SCHEMAS.parent / "src" / "studio" / "infrastructure" / "blender_npr_renderer.py"
SCENE_LOADER_SOURCE = SCHEMAS.parent / "src" / "studio" / "infrastructure" / "blender" / "scene_loader.py"


def _digest_files(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: item.as_posix()):
        digest.update(path.as_posix().encode("utf-8"))
        if path.is_file():
            with path.open("rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
        else:
            digest.update(b"<missing>")
    return "sha256:" + digest.hexdigest()


class WorkflowService:
    """Coordinates lifecycle gates; project and media details stay behind services/adapters."""

    def __init__(self, projects: ProjectService, renderer: MediaRenderer, production: ProductionService) -> None:
        self._projects = projects
        self._renderer = renderer
        self._production = production

    @staticmethod
    def _path(project: EpisodeProject) -> Path:
        return project.root / "build" / "project_state.json"

    def _load(self, project: EpisodeProject) -> dict[str, Any]:
        path = self._path(project)
        if not path.is_file():
            raise ContractError("Workflow is not initialized. Run: python3 studio.py movie init <episode-dir>")
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            raise ContractError(f"Invalid project workflow state: {path}") from exc
        if state.get("schema_version") != 1 or not isinstance(state.get("stages"), dict):
            raise ContractError("project_state.json does not match workflow schema version 1")
        self._validate_schema(state, SCHEMAS / "project-state.schema.json")
        return state

    @staticmethod
    def _validate_schema(document: dict[str, Any], schema_path: Path) -> None:
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ContractError(f"Missing or invalid schema: {schema_path}") from exc
        errors = sorted(Draft202012Validator(schema).iter_errors(document), key=lambda item: list(item.path))
        if errors:
            item = errors[0]
            location = ".".join(str(part) for part in item.path) or "$"
            raise ContractError(f"Schema {schema_path.name} rejected {location}: {item.message}")

    def initialize(self, episode_dir: Path) -> dict[str, Any]:
        project = self._projects.get_episode(episode_dir)
        path = self._path(project)
        if path.exists():
            raise ContractError(f"Workflow already initialized: {path}")
        stages = {}
        for index, stage in enumerate(STAGES):
            stages[stage] = {"status": "READY" if index == 0 else "LOCKED", "artifact": None,
                             "input_hash": None, "human_approved": False, "attempts": 0, "last_error": None}
        state = {"schema_version": 1, "project_id": f"{project.series['series_id']}/{project.episode['episode_id']}",
                 "config": {"fps": project.timeline["fps"], "resolution": project.timeline["resolution"],
                            "style_preset": project.series.get("visual_style", "pixel-art"),
                            "max_retries_per_gate": 3},
                 "stages": stages, "next_action": "movie next"}
        self._write(project, state)
        return state

    def _write(self, project: EpisodeProject, state: dict[str, Any]) -> None:
        path = self._path(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._validate_schema(state, SCHEMAS / "project-state.schema.json")
        temp = path.parent / ".tmp" / f"project_state-{uuid.uuid4().hex}.json"
        temp.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)

    def _inputs(self, project: EpisodeProject) -> list[list[Path]]:
        root = project.root
        series = root.parent.parent
        manifest = series / "assets" / "manifest.json"
        manifest_entries = project.assets.get("assets", [])
        asset_files = [(series / item["path"]).resolve() for item in manifest_entries if item.get("path")
                       and (series / item["path"]).resolve().is_relative_to(series.resolve())]
        for entry in manifest_entries:
            for relative in [*entry.get("dependencies", []), *entry.get("animations", {}).values()]:
                if isinstance(relative, str):
                    dependency = (series / relative).resolve()
                    if dependency.is_relative_to(series.resolve()):
                        asset_files.append(dependency)
            rig_map = entry.get("rig_map_path")
            if isinstance(rig_map, str):
                dependency = (series / rig_map).resolve()
                if dependency.is_relative_to(series.resolve()):
                    asset_files.append(dependency)
        thumbnail_files = [(series / item["path"]).resolve().with_suffix(".png")
                           for item in manifest_entries if item.get("path")
                           and (series / item["path"]).resolve().is_relative_to(series.resolve())]
        audio_root = root / "audio"
        audio_files = sorted(path for path in audio_root.rglob("*")
                             if path.is_file() and path.name != "mix.wav"
                             and path.resolve().is_relative_to(root.resolve())) if audio_root.exists() else []
        preview_root = root / "build" / "previews"
        preview_files = sorted(path for path in preview_root.rglob("*.png")
                               if path.is_file() and path.resolve().is_relative_to(root.resolve())) if preview_root.exists() else []
        render_root = root / "build" / "renders"
        renders = sorted(path for path in render_root.glob("*.mp4")
                         if path.is_file() and path.resolve().is_relative_to(root.resolve())) if render_root.exists() else []
        return [
            [root / "episode.json", root.parent.parent / "series.json", root / "story_spec.json", SCHEMAS / "episode.schema.json",
             SCHEMAS / "story-spec.schema.json", SCHEMAS / "series.schema.json",
             SCHEMAS / "timeline.schema.json", SCHEMAS / "scene.schema.json"],
            [root / "timeline.json", SCHEMAS / "timeline.schema.json", *audio_files],
            [manifest, SCHEMAS / "asset-manifest.schema.json", *asset_files, *thumbnail_files,
             series / "assets" / "asset-review.json", SCHEMAS / "asset-review.schema.json"],
            [root / "timeline.json", SCHEMAS / "timeline.schema.json", SCHEMAS / "scene.schema.json",
             SCENE_LOADER_SOURCE, RENDERER_SOURCE, SCHEMAS.parent / "src" / "studio" / "infrastructure" / "blender" / "shot_presets.py",
             SCHEMAS.parent / "src" / "studio" / "infrastructure" / "blender" / "runtime-profile.json",
             *sorted((root / "scenes").glob("*.json"))],
            [root / "timeline.json", RENDERER_SOURCE, SCENE_LOADER_SOURCE, *preview_files, *sorted((root / "scenes").glob("*.json")),
             root / "build" / "previews" / "preview-state.json",
             root / "build" / "previews" / "visual-review.json", SCHEMAS / "visual-review.schema.json",
             SCHEMAS / "preview-state.schema.json"],
            [*renders, root / "audio" / "mix.wav", root / "build" / "final_movie.mp4",
             root / "build" / "qa_report.json"],
        ]

    def _input_hash(self, project: EpisodeProject, stage_index: int, state: dict[str, Any]) -> str:
        config = json.dumps(state["config"], sort_keys=True, separators=(",", ":"))
        material = _digest_files(self._inputs(project)[stage_index]) + config
        return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    def check_drift(self, episode_dir: Path) -> dict[str, list[str]]:
        project = self._projects.get_episode(episode_dir)
        state = self._load(project)
        stale: list[str] = []
        for index, stage in enumerate(STAGES):
            record = state["stages"][stage]
            recorded = record.get("input_hash")
            if recorded and recorded != self._input_hash(project, index, state):
                stale.extend(STAGES[index:])
                break
        stale = list(dict.fromkeys(stale))
        for stage in stale:
            state["stages"][stage].update(status="STALE", input_hash=None, human_approved=False)
        if stale:
            self._write(project, state)
        return {"stale": stale, "current": [s for s in STAGES if s not in stale]}

    def status(self, episode_dir: Path) -> dict[str, Any]:
        project = self._projects.get_episode(episode_dir)
        drift = self.check_drift(episode_dir)
        state = self._load(project)
        for index, stage in enumerate(STAGES):
            if index and state["stages"][stage]["status"] == "READY":
                if state["stages"][STAGES[index - 1]]["status"] != "PASSED":
                    state["stages"][stage]["status"] = "LOCKED"
            elif index and state["stages"][stage]["status"] in {"LOCKED", "STALE"}:
                prev = state["stages"][STAGES[index - 1]]["status"]
                if prev == "PASSED" and stage not in drift["stale"]:
                    state["stages"][stage]["status"] = "READY"
        waiting = next((stage for stage in STAGES if state["stages"][stage]["status"] == "WAITING_APPROVAL"), None)
        actionable = next((index for index, stage in enumerate(STAGES)
                           if (state["stages"][stage]["status"] in {"READY", "FAILED"}
                               or (state["stages"][stage]["status"] == "STALE"
                                   and (index == 0 or state["stages"][STAGES[index - 1]]["status"] == "PASSED")))
                           and (index == 0 or state["stages"][STAGES[index - 1]]["status"] == "PASSED")), None)
        if waiting:
            state["next_action"] = f"movie approve --stage {STAGES.index(waiting)}"
        elif actionable == 2 and not self._assets_complete(project):
            state["next_action"] = "Build every manifest asset and PNG thumbnail under the series assets/ folder, then movie next"
        elif actionable == 2 and not self._asset_review_current(project):
            state["next_action"] = "Run movie next to create the asset-review template; send thumbnails to VLM and save asset-review.json before Stage 2 verify"
        elif actionable == 4 and state["stages"]["4_preview"]["status"] == "FAILED":
            failure = state["stages"]["4_preview"].get("last_error") or "VLM review failed"
            state["next_action"] = f"Fix visual-review.json: {failure}; then movie verify --stage 4"
        elif actionable == 4 and self._preview_complete(project):
            state["next_action"] = ("movie verify --stage 4" if self._visual_review_current(project)
                                    else "Refresh VLM review from visual-review.template.json, save as visual-review.json, then movie verify --stage 4")
        elif actionable is not None and state["stages"][STAGES[actionable]]["status"] == "FAILED":
            failure = state["stages"][STAGES[actionable]].get("last_error") or "gate failure"
            state["next_action"] = f"Fix Stage {actionable}: {failure}; then movie next"
        else:
            state["next_action"] = "movie next" if actionable is not None else "All stages passed"
        self._write(project, state)
        return state

    def next(self, episode_dir: Path) -> dict[str, Any]:
        """Execute only the READY stage; stop at either approval checkpoint."""
        project = self._projects.get_episode(episode_dir)
        state = self.status(episode_dir)
        ready = next((index for index, stage in enumerate(STAGES)
                      if state["stages"][stage]["status"] in {"READY", "FAILED"}
                      and (index == 0 or state["stages"][STAGES[index - 1]]["status"] == "PASSED")), None)
        if ready is None:
            ready = next((index for index, stage in enumerate(STAGES)
                          if state["stages"][stage]["status"] == "STALE"
                          and (index == 0 or state["stages"][STAGES[index - 1]]["status"] == "PASSED")), None)
        if ready is None:
            waiting = next((index for index, stage in enumerate(STAGES)
                            if state["stages"][stage]["status"] == "WAITING_APPROVAL"), None)
            if waiting is not None:
                raise ContractError(f"Stage {waiting} is waiting for human approval; use movie approve --stage {waiting}")
            raise ContractError("No stage is READY; inspect movie status")
        if ready == 4:
            if not self._preview_complete(project):
                self.create_previews(episode_dir)
                return self.status(episode_dir)
            if not self._visual_review_current(project):
                raise ContractError("Stage 4 previews are ready; refresh the VLM visual-review.json from the current template")
            return self.verify(episode_dir, ready)
        if ready == 1:
            self.generate_audio(episode_dir)
            return self.verify(episode_dir, ready)
        if ready == 2:
            if not self._assets_complete(project):
                missing = self._missing_assets(project)
                raise ContractError("Stage 2 needs real registered asset files and PNG thumbnails: " + ", ".join(missing))
            if not self._asset_review_current(project):
                path = self.create_asset_review_template(episode_dir)
                raise ContractError(f"Asset thumbnails are ready for VLM review. Template written: {path}")
            return self.verify(episode_dir, ready)
        if ready == 5:
            self.require_render_approved(episode_dir)
            self._production.render_episode(episode_dir)
            self.mux(episode_dir)
            return self.verify(episode_dir, ready)
        return self.verify(episode_dir, ready)

    def generate_audio(self, episode_dir: Path, force: bool = False) -> list[Path]:
        project = self._projects.get_episode(episode_dir)
        state = self._load(project)
        self.check_drift(episode_dir)
        state = self._load(project)
        if state["stages"]["0_plan"]["status"] != "PASSED":
            raise ContractError("Audio generation is locked until the approved Stage 0 plan is PASSED")
        if state["stages"]["1_audio"]["status"] not in {"READY", "FAILED", "STALE"}:
            raise ContractError(f"Stage 1 audio cannot run while {state['stages']['1_audio']['status']}")
        return self._production.generate_dialogue_audio(episode_dir, force=force)

    def verify(self, episode_dir: Path, stage_number: int) -> dict[str, Any]:
        project = self._projects.get_episode(episode_dir)
        state = self._load(project)
        if not 0 <= stage_number < len(STAGES):
            raise ContractError("Stage must be between 0 and 5")
        stage = STAGES[stage_number]
        record = state["stages"][stage]
        if record["status"] not in {"READY", "FAILED", "STALE"}:
            raise ContractError(f"Stage {stage_number} cannot be verified while {record['status']}")
        if stage_number and state["stages"][STAGES[stage_number - 1]]["status"] != "PASSED":
            raise ContractError(f"Stage {stage_number} is locked; {STAGES[stage_number - 1]} must be PASSED")
        if record.get("attempts", 0) >= state["config"]["max_retries_per_gate"]:
            raise ContractError(f"Stage {stage_number} reached the 3-attempt gate limit; rollback for human recovery")
        try:
            self._run_gate(project, stage_number)
        except (ContractError, ArtifactError, OSError, ValueError, json.JSONDecodeError) as exc:
            record.update(status="FAILED", attempts=record.get("attempts", 0) + 1, last_error=str(exc))
            self._write(project, state)
            raise
        record.update(status="WAITING_APPROVAL" if stage_number in APPROVAL_STAGES else "PASSED",
                      input_hash=self._input_hash(project, stage_number, state), human_approved=False,
                      attempts=record.get("attempts", 0) + 1, last_error=None,
                      artifact=self._artifact_for(stage_number))
        self._unlock(state, stage_number)
        self._write(project, state)
        return self.status(episode_dir)

    @staticmethod
    def _artifact_for(index: int) -> str:
        return ("story_spec.json", "timeline.json", "../../assets/manifest.json", "scenes/",
                "build/previews/", "build/final_movie.mp4")[index]

    def approve(self, episode_dir: Path, stage_number: int) -> dict[str, Any]:
        project = self._projects.get_episode(episode_dir)
        state = self._load(project)
        stage = APPROVAL_STAGES.get(stage_number)
        if not stage:
            raise ContractError("Human approval is supported only for Stage 0 and Stage 4")
        record = state["stages"][stage]
        if record["status"] != "WAITING_APPROVAL":
            raise ContractError(f"Stage {stage_number} is not waiting for human approval")
        if record.get("input_hash") != self._input_hash(project, stage_number, state):
            record.update(status="STALE", human_approved=False, input_hash=None)
            self._write(project, state)
            raise ContractError(f"Stage {stage_number} changed after verification; verify it again")
        record.update(status="PASSED", human_approved=True)
        self._unlock(state, stage_number)
        self._write(project, state)
        return self.status(episode_dir)

    @staticmethod
    def _unlock(state: dict[str, Any], passed_index: int) -> None:
        if state["stages"][STAGES[passed_index]]["status"] != "PASSED":
            return
        next_index = passed_index + 1
        if next_index < len(STAGES) and state["stages"][STAGES[next_index]]["status"] == "LOCKED":
            state["stages"][STAGES[next_index]]["status"] = "READY"

    def rollback(self, episode_dir: Path, stage_number: int) -> dict[str, Any]:
        project = self._projects.get_episode(episode_dir)
        if not 0 <= stage_number < len(STAGES):
            raise ContractError("Rollback target must be between Stage 0 and 5")
        state = self._load(project)
        for index in range(stage_number, len(STAGES)):
            status = "STALE" if index > stage_number else "READY"
            state["stages"][STAGES[index]].update(status=status, input_hash=None, human_approved=False,
                                                  attempts=0, last_error=None)
        self._write(project, state)
        return self.status(episode_dir)

    def create_previews(self, episode_dir: Path, scene_id: str | None = None) -> list[Path]:
        project = self._projects.get_episode(episode_dir)
        state = self._load(project)
        if state["stages"]["3_scenes"]["status"] != "PASSED":
            raise ContractError("Preview is locked until Stage 3 (scene coding) is PASSED")
        selected = [scene_id] if scene_id else [item["scene_id"] for item in project.timeline["scenes"]]
        outputs: list[Path] = []
        for current in selected:
            outputs.extend(self._renderer.render_preview_frames(project, current))
        state_path = project.root / "build" / "previews" / "preview-state.json"
        try:
            preview_state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"schema_version": 1, "scenes": {}}
        except (OSError, json.JSONDecodeError) as exc:
            raise ContractError("Invalid preview-state.json") from exc
        self._validate_schema(preview_state, SCHEMAS / "preview-state.schema.json")
        for current in selected:
            frame_paths = self._preview_paths(project, current)
            h = scene_input_hash(project, current)
            if not h.startswith("sha256:"):
                h = "sha256:" + h
            preview_state.setdefault("scenes", {})[current] = {
                "input_hash": h, "frames_hash": _digest_files(frame_paths)}
        temp = project.root / "build" / ".tmp" / "preview-state.json"
        temp.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(preview_state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(state_path)
        review_path = project.root / "build" / "previews" / "visual-review.json"
        if review_path.exists():
            stale_review = project.root / "build" / ".tmp" / "visual-review.stale.json"
            stale_review.parent.mkdir(parents=True, exist_ok=True)
            stale_review.unlink(missing_ok=True)
            review_path.replace(stale_review)
        template = {"schema_version": 1, "scenes": [
            {"scene_id": item["scene_id"], "preview_hash": self._preview_hash(project, item["scene_id"]),
             "pass": False, "issues": [], "fix_hint": "", "checklist": {
                 "head_in_frame": False, "grounded": False, "unobstructed": False,
                 "exposure_ok": False, "mood_matches": False}}
            for item in project.timeline["scenes"]]}
        template_path = project.root / "build" / "previews" / "visual-review.template.json"
        temp_template = project.root / "build" / ".tmp" / "visual-review.template.json"
        temp_template.write_text(json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp_template.replace(template_path)
        return outputs

    @staticmethod
    def _preview_hash(project: EpisodeProject, scene_id: str) -> str:
        paths = WorkflowService._preview_paths(project, scene_id)
        material = scene_input_hash(project, scene_id) + _digest_files(paths)
        return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    @staticmethod
    def _preview_paths(project: EpisodeProject, scene_id: str) -> list[Path]:
        folder = project.root / "build" / "previews"
        return [folder / f"{scene_id}-{label}.png" for label in ("first", "middle", "last")]

    @staticmethod
    def _preview_complete(project: EpisodeProject) -> bool:
        folder = project.root / "build" / "previews"
        try:
            state = json.loads((folder / "preview-state.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        for scene in project.timeline["scenes"]:
            scene_id = scene["scene_id"]
            entry = state.get("scenes", {}).get(scene_id, {})
            paths = WorkflowService._preview_paths(project, scene_id)
            h = scene_input_hash(project, scene_id)
            if not h.startswith("sha256:"):
                h = "sha256:" + h
            if (entry.get("input_hash") != h
                    or entry.get("frames_hash") != _digest_files(paths)):
                return False
            for path in paths:
                if not path.is_file() or path.stat().st_size == 0:
                    return False
        return True

    @staticmethod
    def _missing_assets(project: EpisodeProject) -> list[str]:
        series_root = project.root.parent.parent.resolve()
        missing = []
        for entry in project.assets.get("assets", []):
            source = (series_root / entry.get("path", "")).resolve()
            thumbnail = source.with_suffix(".png")
            if not source.is_relative_to(series_root) or not source.is_file() or source.stat().st_size == 0:
                missing.append(f"{entry.get('asset_id')}:source")
                continue
            if not thumbnail.is_relative_to(series_root) or not thumbnail.is_file() or thumbnail.stat().st_size == 0:
                missing.append(f"{entry.get('asset_id')}:thumbnail")
                continue
            try:
                with Image.open(thumbnail) as image:
                    image.verify()
            except OSError:
                missing.append(f"{entry.get('asset_id')}:invalid-thumbnail")
        return missing

    def _assets_complete(self, project: EpisodeProject) -> bool:
        return not self._missing_assets(project)

    @staticmethod
    def _asset_input_hash(project: EpisodeProject, entry: dict[str, Any]) -> str:
        series_root = project.root.parent.parent
        source = (series_root / entry.get("path", "")).resolve()
        thumbnail = source.with_suffix(".png")
        payload = json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        material = payload + project.asset_hashes.get(entry.get("asset_id", ""), "missing") + _digest_files([thumbnail])
        return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _asset_review_current(self, project: EpisodeProject) -> bool:
        path = project.root.parent.parent / "assets" / "asset-review.json"
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            self._validate_schema(report, SCHEMAS / "asset-review.schema.json")
        except (OSError, json.JSONDecodeError, ContractError):
            return False
        records = {item["asset_id"]: item for item in report["assets"]}
        entries = project.assets.get("assets", [])
        return (len(records) == len(entries)
                and all(records.get(entry["asset_id"], {}).get("input_hash") == self._asset_input_hash(project, entry)
                        for entry in entries))

    def create_asset_review_template(self, episode_dir: Path) -> Path:
        project = self._projects.get_episode(episode_dir)
        missing = self._missing_assets(project)
        if missing:
            raise ContractError("Cannot prepare asset review until every asset and thumbnail exists: " + ", ".join(missing))
        template = {"schema_version": 1, "assets": [
            {"asset_id": entry["asset_id"], "input_hash": self._asset_input_hash(project, entry),
             "pass": False, "issues": [], "fix_hint": "", "checklist": {
                 "loads": False, "thumbnail_readable": False, "identity_matches": False}}
            for entry in project.assets.get("assets", [])]}
        assets_dir = project.root.parent.parent / "assets"
        report = assets_dir / "asset-review.json"
        if report.exists():
            stale = assets_dir / ".tmp" / "asset-review.stale.json"
            stale.parent.mkdir(parents=True, exist_ok=True)
            stale.unlink(missing_ok=True)
            report.replace(stale)
        template_path = assets_dir / "asset-review.template.json"
        temp = assets_dir / ".tmp" / "asset-review.template.json"
        temp.parent.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(template, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(template_path)
        return template_path

    def _visual_review_current(self, project: EpisodeProject) -> bool:
        report_path = project.root / "build" / "previews" / "visual-review.json"
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self._validate_schema(report, SCHEMAS / "visual-review.schema.json")
        except (OSError, json.JSONDecodeError, ContractError):
            return False
        records = {item["scene_id"]: item for item in report["scenes"]}
        return (len(records) == len(project.timeline["scenes"])
                and all(records.get(scene["scene_id"], {}).get("preview_hash") == self._preview_hash(project, scene["scene_id"])
                        for scene in project.timeline["scenes"]))

    def require_render_approved(self, episode_dir: Path) -> None:
        project = self._projects.get_episode(episode_dir)
        state = self._load(project)
        self.check_drift(episode_dir)
        state = self._load(project)
        if state["stages"]["4_preview"]["status"] != "PASSED" or not state["stages"]["4_preview"].get("human_approved"):
            raise ContractError("Full render is locked until every Stage 4 preview is verified and human-approved")

    def is_released(self, episode_dir: Path) -> bool:
        try:
            self.check_drift(episode_dir)
            project = self._projects.get_episode(episode_dir)
            state = self._load(project)
        except (StudioError, OSError, ValueError, KeyError, TypeError):
            return False
        return (state["stages"]["5_release"]["status"] == "PASSED"
                and state["stages"]["0_plan"]["human_approved"]
                and state["stages"]["4_preview"]["human_approved"])

    def mux(self, episode_dir: Path) -> dict[str, Any]:
        project = self._projects.get_episode(episode_dir)
        self.require_render_approved(episode_dir)
        scene_paths = [project.root / "build" / "renders" / f"{item['scene_id']}.mp4"
                       for item in project.timeline["scenes"]]
        missing = [path.name for path in scene_paths if not path.is_file() or path.stat().st_size == 0]
        if missing:
            raise ContractError(f"Cannot mux before every scene has rendered: {', '.join(missing)}")
        self._validate_scene_renders(project, scene_paths)
        return self._renderer.mux_episode(project, scene_paths, project.root / "build" / "final_movie.mp4")

    @staticmethod
    def _validate_scene_renders(project: EpisodeProject, paths: list[Path]) -> None:
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            raise ArtifactError("ffprobe is required to validate each rendered scene before mux")
        state_path = project.root / "build" / "render-state.json"
        try:
            render_state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ContractError("Scene renders must have a valid render-state.json record before mux") from exc
        records = render_state.get("scenes", {})
        fps = int(project.timeline["fps"])
        resolution = project.timeline["resolution"]
        for scene, path in zip(project.timeline["scenes"], paths):
            record = records.get(scene["scene_id"], {})
            artifact = (project.root / record.get("artifact", "")).resolve()
            if (not artifact.is_relative_to(project.root) or artifact != path.resolve()
                    or record.get("input_hash") != scene_input_hash(project, scene["scene_id"])):
                raise ContractError(f"Scene render {scene['scene_id']} is unrecorded or stale")
            result = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json",
                                    str(path)], capture_output=True, text=True, check=False)
            if result.returncode:
                raise ContractError(f"ffprobe cannot read scene render {scene['scene_id']}")
            metadata = json.loads(result.stdout)
            video = next((item for item in metadata.get("streams", []) if item.get("codec_type") == "video"), {})
            duration = float(metadata.get("format", {}).get("duration", 0))
            expected_duration = (scene["end_frame"] - scene["start_frame"]) / fps
            if (not video or video.get("width") != resolution["width"] or video.get("height") != resolution["height"]
                    or video.get("avg_frame_rate") != f"{fps}/1"
                    or abs(duration - expected_duration) > 1 / fps):
                raise ContractError(f"Scene render {scene['scene_id']} violates timeline resolution/FPS/duration")

    def _run_gate(self, project: EpisodeProject, number: int) -> None:
        root = project.root
        if number == 0:
            self._validate_schema(project.story, SCHEMAS / "story-spec.schema.json")
            self._validate_schema(project.episode, SCHEMAS / "episode.schema.json")
            self._validate_schema(project.series, SCHEMAS / "series.schema.json")
            self._validate_schema(project.timeline, SCHEMAS / "timeline.schema.json")
            self._validate_schema(project.assets, SCHEMAS / "asset-manifest.schema.json")
            manifest_ids = {item["asset_id"] for item in project.assets.get("assets", [])}
            dialogue = project.story.get("dialogue", [])
            if any(re.search(r"[A-Za-z]", str(line.get("text", ""))) for line in dialogue):
                raise ContractError("Stage 0: dialogue must be Central Thai only; Latin text is forbidden")
            character_ids = {item["character_id"] for item in project.story.get("characters", [])}
            if "char-narrator" not in character_ids or not any(
                    line.get("character_id") == "char-narrator" for line in dialogue):
                raise ContractError("Stage 0: every episode needs the third-person Watcher narrator")
            camera_presets: set[str] = set()
            for scene in project.scene_specs.values():
                self._validate_schema(scene, SCHEMAS / "scene.schema.json")
                camera = scene.get("camera", {})
                camera_presets.add(str(camera.get("preset", "")))
                focus_prop = camera.get("focus_prop")
                if focus_prop and (focus_prop not in manifest_ids or focus_prop not in scene.get("asset_ids", [])):
                    raise ContractError(f"Stage 0: {scene['scene_id']} focus_prop must be registered in asset_ids")
            if len(camera_presets) < 4:
                raise ContractError("Stage 0: at least four motivated camera presets are required per episode")
            # ProjectService already checked IDs, references, frame ranges and scene contracts.
            if not project.story.get("characters") or not project.story.get("environments"):
                raise ContractError("Gate 1 requires characters and environments in story_spec.json")
            for character in project.story["characters"]:
                if character.get("asset_id") not in manifest_ids:
                    raise ContractError(f"Gate 1: character {character.get('character_id')} has no registered asset")
            for environment in project.story["environments"]:
                if environment.get("asset_id") not in manifest_ids:
                    raise ContractError(f"Gate 1: environment {environment.get('environment_id')} has no registered asset")
        elif number == 1:
            ffprobe = shutil.which("ffprobe")
            if not ffprobe:
                raise ArtifactError("ffprobe is required to verify locked audio timing")
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise ArtifactError("ffmpeg is required to reject silent audio files")
            lines = {item["line_id"]: item for item in project.story.get("dialogue", [])}
            referenced: set[str] = set()
            observed_lines: set[str] = set()
            for scene in project.timeline["scenes"]:
                ranges = []
                events = sorted(scene.get("events", []), key=lambda item: item["start_frame"])
                previous_end = scene["start_frame"]
                max_gap = math.ceil(project.timeline["fps"] * 0.6)
                bed = project.timeline.get("audio_bed", {})
                bed_covers_scene = (bed.get("start_frame", 0) <= scene["start_frame"]
                                    and bed.get("end_frame", 0) >= scene["end_frame"])
                for event in events:
                    start, end = event["start_frame"], event["end_frame"]
                    if any(start < previous_end and previous_start < end for previous_start, previous_end in ranges):
                        raise ContractError(f"Gate 2: overlapping events in {scene['scene_id']}")
                    ranges.append((start, end))
                    if start - previous_end > max_gap and not bed_covers_scene:
                        raise ContractError(f"Gate 2: dead air exceeds 0.6s before {event.get('event_id')} in {scene['scene_id']}")
                    previous_end = end
                    if event.get("line_id"):
                        observed_lines.add(event["line_id"])
                        audio_ref = event.get("audio_ref")
                        if not audio_ref:
                            raise ContractError(f"Gate 2: {event['line_id']} has no real audio_ref")
                        audio = (root / audio_ref).resolve()
                        if not audio.is_relative_to(root) or not audio.is_file() or audio.stat().st_size == 0:
                            raise ContractError(f"Gate 2: missing/empty audio for {event['line_id']}: {audio_ref}")
                        if audio.suffix.lower() != ".wav":
                            raise ContractError(f"Gate 2: dialogue source must be a measured WAV file: {audio_ref}")
                        referenced.add(audio.as_posix())
                        result = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                                 "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
                                                capture_output=True, text=True, check=False)
                        duration = float(result.stdout.strip() or 0) if result.returncode == 0 else 0
                        expected = (end - start) / project.timeline["fps"]
                        if duration <= 0 or abs(duration - expected) > 1 / project.timeline["fps"]:
                            raise ContractError(f"Gate 2: ffprobe cannot measure audio for {event['line_id']}")
                        volume = subprocess.run([ffmpeg, "-hide_banner", "-i", str(audio), "-af", "volumedetect",
                                                 "-f", "null", "-"], capture_output=True, text=True, check=False)
                        peaks = re.findall(r"max_volume:\s*(-?inf|-?[0-9.]+) dB", volume.stderr)
                        if volume.returncode or not peaks or peaks[-1] == "-inf" or float(peaks[-1]) < -60:
                            raise ContractError(f"Gate 2: audio is silent or invalid for {event['line_id']}")
                        if event["line_id"] not in lines:
                            raise ContractError(f"Gate 2: unknown dialogue line {event['line_id']}")
                        if event.get("actor") != lines[event["line_id"]].get("character_id"):
                            raise ContractError(f"Gate 2: wrong speaker mapping for {event['line_id']}")
                if events and scene["end_frame"] - previous_end > max_gap and not bed_covers_scene:
                    raise ContractError(f"Gate 2: dead air exceeds 0.6s at the end of {scene['scene_id']}")
            if not referenced:
                raise ContractError("Gate 2: no measured dialogue audio is present")
            bed = project.timeline.get("audio_bed")
            if not bed:
                raise ContractError("Gate 2: every rough cut needs a measured ambience bed")
            bed_path = (root / bed.get("audio_ref", "")).resolve()
            if not bed_path.is_relative_to(root) or not bed_path.is_file() or bed_path.stat().st_size == 0:
                raise ContractError("Gate 2: missing or empty episode ambience bed")
            expected_episode = max(item["end_frame"] for item in project.timeline["scenes"]) / project.timeline["fps"]
            bed_probe = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                        "-of", "default=noprint_wrappers=1:nokey=1", str(bed_path)],
                                       capture_output=True, text=True, check=False)
            bed_duration = float(bed_probe.stdout.strip() or 0) if bed_probe.returncode == 0 else 0
            if bed_duration <= 0 or abs(bed_duration - expected_episode) > 1 / project.timeline["fps"]:
                raise ContractError("Gate 2: ambience bed must cover the episode duration")
            bed_volume = subprocess.run([ffmpeg, "-hide_banner", "-i", str(bed_path), "-af", "volumedetect",
                                         "-f", "null", "-"], capture_output=True, text=True, check=False)
            bed_peaks = re.findall(r"max_volume:\s*(-?inf|-?[0-9.]+) dB", bed_volume.stderr)
            if bed_volume.returncode or not bed_peaks or bed_peaks[-1] == "-inf" or float(bed_peaks[-1]) < -55:
                raise ContractError("Gate 2: ambience bed is silent or invalid")
            missing_lines = set(lines) - observed_lines
            if missing_lines:
                raise ContractError(f"Gate 2: dialogue lines lack timed audio events: {', '.join(sorted(missing_lines))}")
        elif number == 2:
            self._validate_schema(project.assets, SCHEMAS / "asset-manifest.schema.json")
            for entry in project.assets.get("assets", []):
                relative = Path(entry.get("path", ""))
                series_root = root.parent.parent.resolve()
                target = (series_root / relative).resolve()
                if not target.is_relative_to(series_root) or not target.is_file() or target.stat().st_size == 0:
                    raise ContractError(f"Gate 3: asset is missing or empty: {entry.get('asset_id')} ({relative})")
                if entry.get("kind") == "character":
                    if target.suffix.lower() not in {".vrm", ".glb"}:
                        raise ContractError(f"Gate 3: character {entry.get('asset_id')} must be a 3D .vrm or .glb model")
                    animations = entry.get("animations", {})
                    if not isinstance(animations, dict) or "idle" not in animations:
                        raise ContractError(f"Gate 3: character {entry.get('asset_id')} needs a registered idle animation clip")
                    defaults_root = (SCHEMAS.parent / "library" / "defaults").resolve()
                    for clip_id, clip_path in animations.items():
                        if isinstance(clip_path, str) and clip_path.startswith("defaults://"):
                            clip = (defaults_root / clip_path[len("defaults://"):]).resolve()
                            inside = clip.is_relative_to(defaults_root)
                        else:
                            clip = (series_root / clip_path).resolve()
                            inside = clip.is_relative_to(series_root)
                        if (not inside or not clip.is_file() or clip.suffix.lower() not in {".fbx", ".glb", ".vrma"}):
                            raise ContractError(f"Gate 3: invalid or missing {clip_id} animation for {entry.get('asset_id')}: {clip_path}")
                    rig_map = entry.get("rig_map_path")
                    if rig_map:
                        rig_map_file = (series_root / rig_map).resolve()
                        if not rig_map_file.is_relative_to(series_root) or not rig_map_file.is_file():
                            raise ContractError(f"Gate 3: missing humanoid rig map for {entry.get('asset_id')}: {rig_map}")
                thumbnail = target.with_suffix(".png")
                if not thumbnail.is_file() or thumbnail.stat().st_size == 0:
                    raise ContractError(f"Gate 3: missing asset thumbnail: {thumbnail}")
                try:
                    with Image.open(thumbnail) as image:
                        image.verify()
                except OSError as exc:
                    raise ContractError(f"Gate 3: unreadable asset thumbnail: {thumbnail}") from exc
            review_path = root.parent.parent / "assets" / "asset-review.json"
            if not review_path.is_file():
                raise ContractError("Gate 3: VLM asset-review.json is required for every manifest thumbnail")
            review = json.loads(review_path.read_text(encoding="utf-8"))
            self._validate_schema(review, SCHEMAS / "asset-review.schema.json")
            records = {item["asset_id"]: item for item in review["assets"]}
            if len(records) != len(project.assets.get("assets", [])):
                raise ContractError("Gate 3: VLM review must contain exactly one review per manifest asset")
            for asset in project.assets["assets"]:
                result = records.get(asset["asset_id"])
                if (not result or result["input_hash"] != self._asset_input_hash(project, asset)
                        or not result["pass"] or result["issues"] or not all(result["checklist"].values())):
                    raise ContractError(f"Gate 3: VLM asset review failed or is stale for {asset['asset_id']}")
        elif number == 3:
            self._validate_schema(project.timeline, SCHEMAS / "timeline.schema.json")
            if not SCENE_LOADER_SOURCE.is_file():
                raise ContractError(f"Gate 4: Blender Scene Loader is missing: {SCENE_LOADER_SOURCE}")
            try:
                loader_source = SCENE_LOADER_SOURCE.read_text(encoding="utf-8")
                compile(loader_source, str(SCENE_LOADER_SOURCE), "exec")
            except (OSError, SyntaxError) as exc:
                raise ContractError(f"Gate 4: Blender Scene Loader is invalid: {exc}") from exc
            for timed in project.timeline["scenes"]:
                self._validate_schema(project.scene_specs[timed["scene_id"]], SCHEMAS / "scene.schema.json")
                registered = {item["asset_id"] for item in project.assets.get("assets", [])}
                for asset_id in project.scene_specs[timed["scene_id"]].get("asset_ids", []):
                    if asset_id not in registered:
                        raise ContractError(f"Gate 4: unregistered manifest reference {asset_id} in {timed['scene_id']}")
        elif number == 4:
            expected = len(project.timeline["scenes"]) * 3
            previews = list((root / "build" / "previews").glob("*.png")) if (root / "build" / "previews").exists() else []
            if len(previews) != expected or any(path.stat().st_size == 0 for path in previews):
                raise ContractError(f"Gate 5: expected first/middle/last keyframes for every scene ({expected} PNGs)")
            if len({path.name for path in previews}) != expected:
                raise ContractError("Gate 5: preview keyframe names must be unique")
            if not self._preview_complete(project):
                raise ContractError("Gate 5: keyframes are stale or do not match current scene code/assets")
            for path in previews:
                try:
                    with Image.open(path) as image:
                        image.verify()
                        expected = project.timeline["resolution"]
                        if image.width > expected["width"] or image.height > expected["height"]:
                            raise ContractError(f"Gate 5: preview keyframe exceeds timeline resolution: {path.name}")
                except OSError as exc:
                    raise ContractError(f"Gate 5: unreadable preview keyframe: {path.name}") from exc
            review_path = root / "build" / "previews" / "visual-review.json"
            if not review_path.is_file():
                raise ContractError("Gate 5: a VLM visual-review.json report is required before human approval")
            review = json.loads(review_path.read_text(encoding="utf-8"))
            self._validate_schema(review, SCHEMAS / "visual-review.schema.json")
            scene_reviews = {item["scene_id"]: item for item in review["scenes"]}
            if len(scene_reviews) != len(project.timeline["scenes"]):
                raise ContractError("Gate 5: visual review must contain exactly one review per scene")
            for scene in project.timeline["scenes"]:
                result = scene_reviews.get(scene["scene_id"])
                if (not result or not result["pass"] or result["issues"]
                        or not all(result["checklist"].values())
                        or result["preview_hash"] != self._preview_hash(project, scene["scene_id"])):
                    raise ContractError(f"Gate 5: visual critic did not pass {scene['scene_id']}")
        elif number == 5:
            final_movie = root / "build" / "final_movie.mp4"
            mix = root / "audio" / "mix.wav"
            report_path = root / "build" / "qa_report.json"
            if not final_movie.is_file() or not mix.is_file() or not report_path.is_file():
                raise ContractError("Gate 6: run movie mux after every scene is rendered; final audio/video/QA report is required")
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self._validate_schema(report, SCHEMAS / "qa-report.schema.json")
            expected = project.timeline["resolution"]
            expected_duration = max(item["end_frame"] for item in project.timeline["scenes"]) / project.timeline["fps"]
            loudness = report.get("audio", {}).get("integrated_loudness_lufs")
            true_peak = report.get("audio", {}).get("true_peak_dbtp")
            if (report.get("status") != "PASSED" or report.get("video", {}).get("fps") != project.timeline["fps"]
                    or report.get("video", {}).get("width") != expected["width"]
                    or report.get("video", {}).get("height") != expected["height"]
                    or abs(report.get("video", {}).get("duration_seconds", 0) - expected_duration) > 1 / project.timeline["fps"]
                    or loudness is None or not -16 <= loudness <= -12 or true_peak is None or true_peak > -1):
                raise ContractError("Gate 6: qa_report.json reports a release contract violation")

