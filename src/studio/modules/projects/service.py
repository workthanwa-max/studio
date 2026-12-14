"""Public service interface for reading and validating authored project data."""

from dataclasses import replace
from pathlib import Path
from typing import Any

from ...application.ports import ProjectRepository
from ...domain.models import EpisodeProject
from ...domain.project_rules import validate_project


class ProjectService:
    def __init__(self, repository: ProjectRepository) -> None:
        self._repository = repository

    def get_episode(self, episode_dir: Path) -> EpisodeProject:
        project = self._repository.load_episode(episode_dir)
        validate_project(project)
        return project

    def update_timeline(self, episode_dir: Path, timeline: dict[str, Any]) -> None:
        project = self.get_episode(episode_dir)
        updated = replace(project, timeline=timeline)
        validate_project(updated)
        self._repository.save_timeline(project, timeline)
