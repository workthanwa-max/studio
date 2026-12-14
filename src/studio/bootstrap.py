"""Composition root: the only place that selects concrete infrastructure adapters."""

import os
from pathlib import Path

from .infrastructure.filesystem import JsonProjectRepository, JsonRenderRepository
from .infrastructure.thai_neural_tts import ThaiNeuralSpeechSynthesizer
from .infrastructure.blender_npr_renderer import BlenderNPRRenderer
from .infrastructure.sqlite_catalog import SqliteCatalogRepository
from .modules.catalog.service import CatalogService
from .modules.production.service import ProductionService
from .modules.production.workflow import WorkflowService
from .modules.projects.service import ProjectService


def _select_catalog_repository(root: Path):
    backend = os.environ.get("STUDIO_DB_BACKEND", "").strip().lower()
    if backend == "sqlite":
        return SqliteCatalogRepository(root / "projects" / "catalog.sqlite3")
    try:
        from .infrastructure.postgres_catalog import DEFAULT_POSTGRES_URL, PostgresCatalogRepository

        dsn = os.environ.get("STUDIO_DATABASE_URL", DEFAULT_POSTGRES_URL).strip()
        repo = PostgresCatalogRepository(dsn)
        status = repo.health_check()
        if status.get("connected"):
            return repo
    except Exception:
        if backend == "postgres":
            raise
    return SqliteCatalogRepository(root / "projects" / "catalog.sqlite3")


def _select_speech_synthesizer():
    provider = os.environ.get("STUDIO_TTS_PROVIDER", "auto").strip().lower()
    if provider == "edge":
        return ThaiNeuralSpeechSynthesizer()
    try:
        import torch
        import f5_tts_th  # noqa: F401
        if provider == "f5" or torch.cuda.is_available():
            from .infrastructure.f5_thai_tts import F5ThaiSpeechSynthesizer
            return F5ThaiSpeechSynthesizer()
    except Exception:
        if provider == "f5":
            raise
    return ThaiNeuralSpeechSynthesizer()


def build_services(project_root: Path | None = None) -> tuple[ProjectService, ProductionService, CatalogService, WorkflowService]:
    root = (project_root or Path.cwd()).resolve()
    project_repository = JsonProjectRepository()
    projects = ProjectService(project_repository)
    renderer = BlenderNPRRenderer()
    production = ProductionService(projects, JsonRenderRepository(), renderer, _select_speech_synthesizer())
    workflow = WorkflowService(projects, renderer, production)
    catalog = CatalogService(projects, _select_catalog_repository(root), workflow)
    return projects, production, catalog, workflow
