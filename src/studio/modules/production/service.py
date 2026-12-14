"""Render planning and artifact tracking use cases."""

from pathlib import Path

from ...application.ports import MediaRenderer, RenderRepository, SpeechSynthesizer
from ...domain.errors import ArtifactError, ContractError
from ...domain.models import RenderPlan, SceneRenderPlan
from ...domain.render_rules import scene_input_hash
from ..projects.service import ProjectService
from .audio import AudioProductionService


class ProductionService:
    def __init__(self, projects: ProjectService, renders: RenderRepository, renderer: MediaRenderer,
                 synthesizer: SpeechSynthesizer) -> None:
        self._projects = projects
        self._renders = renders
        self._renderer = renderer
        self._audio = AudioProductionService(projects, synthesizer)

    def generate_dialogue_audio(self, episode_dir: Path, force: bool = False) -> list[Path]:
        return self._audio.generate_dialogue(episode_dir, force=force)

    def render_test_shot(self, shot_spec: Path, asset_manifest: Path, series_root: Path,
                         output_path: Path) -> Path:
        render = getattr(self._renderer, "render_test_shot", None)
        if not callable(render):
            raise ArtifactError("The configured renderer does not support isolated NPR test shots")
        return render(shot_spec, asset_manifest, series_root, output_path)

    def create_render_plan(self, episode_dir: Path) -> RenderPlan:
        project = self._projects.get_episode(episode_dir)
        previous = self._renders.load_render_state(project).get("scenes", {})
        scenes: list[SceneRenderPlan] = []
        for timed in project.timeline["scenes"]:
            scene_id = timed["scene_id"]
            digest = scene_input_hash(project, scene_id)
            recorded = previous.get(scene_id, {})
            reusable = recorded.get("input_hash") == digest and self._renders.artifact_exists(
                project, recorded.get("artifact"))
            scenes.append(SceneRenderPlan(scene_id, digest, "reuse" if reusable else "render"))
        plan = RenderPlan(1, project.series["series_id"], project.episode["episode_id"], tuple(scenes))
        self._renders.save_render_plan(project, plan)
        return plan

    def record_render(self, episode_dir: Path, scene_id: str, artifact: Path) -> None:
        project = self._projects.get_episode(episode_dir)
        if scene_id not in {scene["scene_id"] for scene in project.timeline["scenes"]}:
            raise ContractError(f"Unknown scene_id: {scene_id}")
        expected = (project.root / "build" / "renders" / f"{scene_id}.mp4").resolve()
        if artifact.resolve() != expected:
            raise ContractError(f"Scene artifact must be stored at {expected}")
        self._renders.record_scene_artifact(project, scene_id, artifact)

    def render_scenes(self, episode_dir: Path, scene_ids: list[str]) -> list[Path]:
        project = self._projects.get_episode(episode_dir)
        known = {item["scene_id"] for item in project.timeline["scenes"]}
        if not scene_ids or len(scene_ids) != len(set(scene_ids)) or not set(scene_ids) <= known:
            raise ContractError("Render requires one or more unique scene IDs from the approved timeline")
        outputs = []
        for scene_id in scene_ids:
            artifact = project.root / "build" / "renders" / f"{scene_id}.mp4"
            self._renderer.render_scene(project, scene_id, artifact)
            self._renders.record_scene_artifact(project, scene_id, artifact)
            outputs.append(artifact)
        return outputs

    def render_episode(self, episode_dir: Path, force: bool = False) -> tuple[list[Path], Path]:
        """Render changed scenes, record each completed artifact, and assemble the episode."""
        project = self._projects.get_episode(episode_dir)
        plan = self.create_render_plan(episode_dir)
        previous = self._renders.load_render_state(project).get("scenes", {})
        scene_paths: list[Path] = []
        for scene in plan.scenes:
            recorded = previous.get(scene.scene_id, {})
            if scene.action == "reuse" and not force:
                artifact = (project.root / recorded["artifact"]).resolve()
                if not artifact.is_relative_to(project.root) or not artifact.is_file():
                    raise ArtifactError(f"Recorded artifact is unavailable for {scene.scene_id}")
            else:
                artifact = project.root / "build" / "renders" / f"{scene.scene_id}.mp4"
                self._renderer.render_scene(project, scene.scene_id, artifact)
                self._renders.record_scene_artifact(project, scene.scene_id, artifact)
            scene_paths.append(artifact)

        final_path = project.root / "build" / "final_movie.mp4"
        self._renderer.assemble_episode(scene_paths, final_path)
        return scene_paths, final_path
