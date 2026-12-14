"""Blender-backed 3D anime-NPR renderer; deliberately has no 2D fallback."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from PIL import Image

from ..application.ports import MediaRenderer
from ..domain.errors import ArtifactError, ContractError
from ..domain.models import EpisodeProject
from .ffmpeg_finalizer import FFmpegFinalizer


SCHEMAS = Path(__file__).resolve().parents[3] / "schemas"
STUDIO_DEFAULTS_ROOT = SCHEMAS.parent / "library" / "defaults"
LOADER = Path(__file__).with_name("blender") / "scene_loader.py"
RUNTIME_PROFILE = Path(__file__).with_name("blender") / "runtime-profile.json"
DEFAULT_RENDER_CHUNK_SIZE = 450


class BlenderNPRRenderer(MediaRenderer):
    """Run Blender headlessly for 3D scenes and FFmpeg for final encoding/muxing."""

    def __init__(self, blender: str | None = None, ffmpeg: str | None = None,
                 render_timeout_seconds: int = 7200) -> None:
        bundled_blender = SCHEMAS.parent / ".runtime" / "blender-4.5.17-linux-x64" / "blender"
        self._blender = (blender or os.environ.get("BLENDER_BIN") or
                         (str(bundled_blender) if bundled_blender.is_file() else "") or
                         shutil.which("blender") or "")
        self._ffmpeg = ffmpeg or shutil.which("ffmpeg") or ""
        self._timeout = render_timeout_seconds
        self._finalizer = FFmpegFinalizer(self._ffmpeg)
        self._runtime_checked = False

    def render_scene(self, project: EpisodeProject, scene_id: str, output_path: Path) -> Path:
        timed = self._timed_scene(project, scene_id)
        scene_root = project.root / "build" / ".tmp" / f"blender-{scene_id}-{uuid.uuid4().hex}"
        scene_root.mkdir(parents=True, exist_ok=True)
        start, end = int(timed["start_frame"]) + 1, int(timed["end_frame"])
        all_frames = list(range(start, end + 1))
        try:
            for idx in range(0, len(all_frames), DEFAULT_RENDER_CHUNK_SIZE):
                chunk = all_frames[idx:idx + DEFAULT_RENDER_CHUNK_SIZE]
                frames_arg = ",".join(str(frame) for frame in chunk)
                self._render_episode_frames(project, scene_id, scene_root, frames_arg, render_mode="production")
            self._encode_frames(scene_root, start, int(project.timeline["fps"]),
                                end - start + 1, project.timeline["resolution"], output_path)
            return output_path
        finally:
            shutil.rmtree(scene_root, ignore_errors=True)

    def render_preview_frames(self, project: EpisodeProject, scene_id: str) -> list[Path]:
        timed = self._timed_scene(project, scene_id)
        if not LOADER.is_file():
            raise ArtifactError(f"Blender Scene Loader is missing: {LOADER}")
        start, end = int(timed["start_frame"]) + 1, int(timed["end_frame"])
        total = end - start + 1
        frames = [start, start + (total - 1) // 2, end]
        staging = project.root / "build" / ".tmp" / f"preview-{scene_id}-{uuid.uuid4().hex}"
        target_root = project.root / "build" / "previews"
        staging.mkdir(parents=True, exist_ok=True)
        target_root.mkdir(parents=True, exist_ok=True)
        try:
            self._render_episode_frames(project, scene_id, staging, ",".join(map(str, frames)),
                                        resolution={"width": 640, "height": 360}, render_mode="preview")
            names = ("first", "middle", "last")
            outputs = []
            for frame, name in zip(frames, names):
                rendered = staging / f"frame_{frame:06d}.png"
                with Image.open(rendered) as image:
                    image.verify()
                destination = target_root / f"{scene_id}-{name}.png"
                rendered.replace(destination)
                outputs.append(destination)
            return outputs
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def render_test_shot(self, shot_spec_path: Path, asset_manifest_path: Path,
                         series_root: Path, output_path: Path) -> Path:
        """Render the isolated authored NPR shot after validating its complete input bundle."""
        shot = self._validate_json(shot_spec_path, SCHEMAS / "npr-shot.schema.json")
        manifest = self._validate_json(asset_manifest_path, SCHEMAS / "npr-asset-manifest.schema.json")
        root = series_root.resolve()
        assets = {item["asset_id"]: item for item in manifest["assets"]}
        missing = []
        for asset_id in shot["asset_ids"]:
            entry = assets.get(asset_id)
            if not entry:
                raise ContractError(f"Shot references unregistered asset ID: {asset_id}")
            for relative in [entry["path"], *entry.get("animations", {}).values()]:
                target = (root / relative).resolve()
                if not target.is_relative_to(root) or not target.is_file():
                    missing.append(f"{asset_id}: {relative}")
        if missing:
            raise ArtifactError("NPR shot is waiting for these user-provided files: " + ", ".join(missing))
        self._require_runtime()
        output_path = output_path.resolve()
        temp_root = output_path.parent / ".tmp" / f"npr-shot-{uuid.uuid4().hex}"
        temp_root.mkdir(parents=True, exist_ok=True)
        frames = ",".join(str(frame) for frame in range(int(shot["frame_start"]), int(shot["frame_end"]) + 1))
        try:
            self._invoke_loader(temp_root, ["--shot-spec", str(shot_spec_path.resolve()),
                "--asset-manifest", str(asset_manifest_path.resolve()), "--series-root", str(root),
                "--output-dir", str(temp_root), "--frames", frames])
            count = int(shot["frame_end"]) - int(shot["frame_start"]) + 1
            self._encode_frames(temp_root, int(shot["frame_start"]), int(shot["fps"]), count,
                                shot["resolution"], output_path)
            return output_path
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    def assemble_episode(self, scene_paths: list[Path], output_path: Path) -> Path:
        return self._finalizer.assemble_episode(scene_paths, output_path)

    def mux_episode(self, project: EpisodeProject, scene_paths: list[Path], output_path: Path) -> dict[str, Any]:
        return self._finalizer.mux_episode(project, scene_paths, output_path)

    def _render_episode_frames(self, project: EpisodeProject, scene_id: str, output_dir: Path,
                               frames: str, resolution: dict[str, int] | None = None,
                               render_mode: str = "production") -> None:
        self._require_runtime()
        self._preflight_project_assets(project, scene_id)
        arguments = ["--episode-dir", str(project.root), "--scene-id", scene_id,
                     "--output-dir", str(output_dir), "--frames", frames,
                     "--render-mode", render_mode]
        if resolution:
            arguments.extend(["--resolution", f"{resolution['width']}x{resolution['height']}"])
            arguments.extend(["--render-mode", "preview"])
        self._invoke_loader(output_dir, arguments)

    def _invoke_loader(self, output_dir: Path, arguments: list[str]) -> None:
        if not LOADER.is_file():
            raise ArtifactError(f"Blender Scene Loader is missing: {LOADER}")
        command = [self._blender, "--background", "--python-exit-code", "1",
                   "--python", str(LOADER), "--", *arguments]
        environment = os.environ.copy()
        profile = self._read_runtime_profile()
        user_scripts = (SCHEMAS.parent / profile.get("vrm_addon_script_root", "")).resolve()
        user_config = (SCHEMAS.parent / profile.get("vrm_addon_config_root", "")).resolve()
        if user_scripts.is_dir():
            environment.setdefault("BLENDER_USER_SCRIPTS", str(user_scripts))
        if user_config.is_dir():
            environment.setdefault("BLENDER_USER_CONFIG", str(user_config))
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False,
                                    timeout=self._timeout, env=environment)
        except subprocess.TimeoutExpired as exc:
            raise ArtifactError(f"Blender NPR render exceeded {self._timeout}s and was stopped") from exc
        if result.returncode:
            details = (result.stderr or result.stdout).strip().splitlines()
            excerpt = "\n".join(details[-16:])
            raise ArtifactError(f"Blender NPR scene loader failed (exit {result.returncode}):\n{excerpt}")
        if not list(output_dir.glob("frame_*.png")):
            excerpt = "\n".join((result.stdout or result.stderr).strip().splitlines()[-16:])
            raise ArtifactError(f"Blender returned success but produced no frame images:\n{excerpt}")

    def _encode_frames(self, frame_dir: Path, start_number: int, fps: int, frame_count: int,
                       resolution: dict[str, int], output_path: Path) -> None:
        if not self._ffmpeg:
            raise ArtifactError("FFmpeg is required to encode Blender image sequences")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = output_path.parent / ".tmp" / f"{output_path.stem}-{uuid.uuid4().hex}.mp4"
        temporary.parent.mkdir(parents=True, exist_ok=True)
        command = [self._ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(fps),
                   "-start_number", str(start_number), "-i", str(frame_dir / "frame_%06d.png"),
                   "-frames:v", str(frame_count), "-vf",
                   f"scale={int(resolution['width'])}:{int(resolution['height'])}:flags=lanczos",
                   "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                   "-movflags", "+faststart", str(temporary)]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode or not temporary.is_file() or temporary.stat().st_size < 1024:
            raise ArtifactError(f"FFmpeg could not encode Blender frames: {result.stderr.strip()}")
        temporary.replace(output_path)

    def _preflight_project_assets(self, project: EpisodeProject, scene_id: str) -> None:
        series_root = project.root.parent.parent.resolve()
        manifest_path = series_root / "assets" / "manifest.json"
        assets = {item["asset_id"]: item for item in project.assets.get("assets", [])}
        spec = project.scene_specs[scene_id]
        missing = []
        for asset_id in spec.get("asset_ids", []):
            asset = assets.get(asset_id)
            if not asset or asset.get("kind") != "character":
                continue
            rel_vrm = str(asset.get("path", ""))
            if rel_vrm.startswith("defaults://"):
                path = (STUDIO_DEFAULTS_ROOT / rel_vrm[len("defaults://"):]).resolve()
                inside = path.is_relative_to(STUDIO_DEFAULTS_ROOT.resolve())
            else:
                path = (series_root / rel_vrm).resolve()
                inside = path.is_relative_to(series_root)
            if not inside or path.suffix.lower() not in {".vrm", ".glb"}:
                missing.append(f"{asset_id}: replace its current 2D descriptor with assets/characters/<name>/<name>.vrm or .glb")
            elif not path.is_file():
                missing.append(f"{asset_id}: {rel_vrm}")
            for clip_id, clip_path in asset.get("animations", {}).items():
                if clip_path.startswith("defaults://"):
                    rel = clip_path[len("defaults://"):]
                    target = (STUDIO_DEFAULTS_ROOT / rel).resolve()
                    if not target.is_relative_to(STUDIO_DEFAULTS_ROOT.resolve()) or not target.is_file():
                        missing.append(f"{asset_id} animation {clip_id}: {clip_path}")
                else:
                    target = (series_root / clip_path).resolve()
                    if not target.is_relative_to(series_root) or not target.is_file():
                        missing.append(f"{asset_id} animation {clip_id}: {clip_path}")
        if missing:
            raise ArtifactError("Blender renderer will not fall back to 2D. Add the registered 3D model/animation files first: "
                                + "; ".join(missing))
        if not manifest_path.is_file():
            raise ContractError(f"Missing series asset manifest: {manifest_path}")

    def _require_runtime(self) -> None:
        if not self._blender:
            raise ArtifactError("Blender is not installed or found on PATH. Install the pinned Blender runtime or set BLENDER_BIN.")
        if not self._ffmpeg:
            raise ArtifactError("FFmpeg is required to encode Blender frames")
        if not LOADER.is_file():
            raise ArtifactError(f"Blender Scene Loader is missing: {LOADER}")
        if not self._runtime_checked:
            try:
                profile = self._read_runtime_profile()
                version = subprocess.run([self._blender, "--version"], capture_output=True, text=True,
                                         check=False, timeout=15)
            except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
                raise ArtifactError(f"Cannot inspect the pinned Blender runtime: {exc}") from exc
            expected = str(profile.get("blender_release_line", ""))
            actual = next((line for line in version.stdout.splitlines() if line.startswith("Blender ")), "")
            if version.returncode or not actual.startswith(f"Blender {expected.split()[0]}"):
                raise ArtifactError(f"This NPR profile requires Blender {expected}; detected: {actual or 'unknown'}")
            self._runtime_checked = True

    @staticmethod
    def _read_runtime_profile() -> dict[str, Any]:
        try:
            return json.loads(RUNTIME_PROFILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ArtifactError(f"Cannot read Blender runtime profile: {exc}") from exc

    @staticmethod
    def _validate_json(path: Path, schema_path: Path) -> dict[str, Any]:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ContractError(f"Cannot read shot/asset JSON or schema: {exc}") from exc
        errors = sorted(Draft202012Validator(schema).iter_errors(document), key=lambda item: list(item.path))
        if errors:
            issue = errors[0]
            location = ".".join(str(part) for part in issue.path) or "$"
            raise ContractError(f"{path.name} rejected at {location}: {issue.message}")
        return document

    @staticmethod
    def _timed_scene(project: EpisodeProject, scene_id: str) -> dict[str, Any]:
        timed = next((item for item in project.timeline["scenes"] if item["scene_id"] == scene_id), None)
        if timed is None:
            raise ContractError(f"Unknown scene_id: {scene_id}")
        return timed
