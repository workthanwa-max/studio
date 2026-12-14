"""Background Render Worker consuming PostgreSQL render_jobs."""

from __future__ import annotations

import time
from pathlib import Path

from ...infrastructure.postgres_render_jobs import PostgresRenderJobRepository
from .service import ProductionService
from .workflow import WorkflowService


class RenderWorker:
    def __init__(
        self,
        projects_root: Path,
        jobs: PostgresRenderJobRepository,
        production: ProductionService,
        workflow: WorkflowService,
    ) -> None:
        self._projects_root = projects_root.resolve()
        self._jobs = jobs
        self._production = production
        self._workflow = workflow

    def process_one(self) -> bool:
        job = self._jobs.claim_next_job()
        if job is None:
            return False
        job_id = job["job_id"]
        episode_dir = (self._projects_root / job["series_id"] / "episodes" / job["episode_id"]).resolve()
        if not episode_dir.is_relative_to(self._projects_root) or not episode_dir.is_dir():
            self._jobs.fail_job(job_id, f"Episode directory not found: {job['series_id']}/{job['episode_id']}")
            return True
        try:
            job_type = job["job_type"]
            if job_type == "preview":
                self._jobs.update_progress(job_id, 20, 0, "Rendering Blender EEVEE preview keyframes...")
                outputs = self._workflow.create_previews(episode_dir, job.get("scene_id"))
                self._jobs.complete_job(job_id, f"Rendered {len(outputs)} preview frames")
            elif job_type == "render_scene":
                scene_id = job.get("scene_id")
                if not scene_id:
                    raise ValueError("scene_id is required for render_scene job")
                self._workflow.require_render_approved(episode_dir)
                self._jobs.update_progress(job_id, 15, 0, f"Rendering scene {scene_id}...")
                self._production.render_scenes(episode_dir, [scene_id])
                self._jobs.complete_job(job_id, f"Scene {scene_id} rendered")
            elif job_type == "render_episode":
                self._workflow.require_render_approved(episode_dir)
                self._jobs.update_progress(job_id, 10, 0, "Rendering changed episode scenes...")
                scenes, final_path = self._production.render_episode(episode_dir)
                self._jobs.complete_job(job_id, f"Assembled {len(scenes)} scenes -> {final_path.name}")
            elif job_type == "mux_master":
                self._jobs.update_progress(job_id, 25, 0, "Mixing dialogue/BGM ducking, subtitles & ebur128 QA...")
                self._workflow.mux(episode_dir)
                self._jobs.complete_job(job_id, "Master MP4 muxed and QA verified")
            else:
                self._jobs.fail_job(job_id, f"Unsupported job_type: {job_type}")
        except Exception as exc:
            self._jobs.fail_job(job_id, str(exc))
        return True

    def run_forever(self, poll_seconds: float = 2.0) -> None:
        while True:
            worked = self.process_one()
            if not worked:
                time.sleep(poll_seconds)
