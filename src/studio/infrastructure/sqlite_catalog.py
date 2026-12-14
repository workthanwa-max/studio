"""SQLite read-model adapter for the viewer catalog."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from ..domain.models import EpisodeProject


class SqliteCatalogRepository:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def _connect(self) -> sqlite3.Connection:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        self._ensure_schema(connection)
        return connection

    @staticmethod
    def _ensure_schema(connection: sqlite3.Connection) -> None:
        # Catalog data is a disposable projection and can always be rebuilt from source JSON.
        existing = connection.execute("PRAGMA table_info(episodes)").fetchall()
        primary_key = [row["name"] for row in sorted(existing, key=lambda row: row["pk"]) if row["pk"]]
        if existing and primary_key != ["series_id", "episode_id"]:
            connection.execute("DROP TABLE IF EXISTS scenes")
            connection.execute("DROP TABLE IF EXISTS episodes")
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS series (
          series_id TEXT PRIMARY KEY, title TEXT NOT NULL, language TEXT NOT NULL,
          visual_style TEXT NOT NULL, series_path TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS episodes (
          series_id TEXT NOT NULL, episode_id TEXT NOT NULL, title TEXT NOT NULL,
          episode_number INTEGER NOT NULL, fps INTEGER NOT NULL, duration_frames INTEGER NOT NULL,
          spec_path TEXT NOT NULL,
          PRIMARY KEY (series_id, episode_id),
          FOREIGN KEY (series_id) REFERENCES series(series_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS scenes (
          series_id TEXT NOT NULL, episode_id TEXT NOT NULL, scene_id TEXT NOT NULL,
          scene_order INTEGER NOT NULL, title TEXT NOT NULL,
          start_frame INTEGER NOT NULL, end_frame INTEGER NOT NULL,
          PRIMARY KEY (series_id, episode_id, scene_id),
          FOREIGN KEY (series_id, episode_id) REFERENCES episodes(series_id, episode_id) ON DELETE CASCADE
        );
        """)

    def index_episode(self, project: EpisodeProject) -> Path:
        connection = self._connect()
        try:
            with connection:
                self._index_series(connection, project)
                self._index_episode(connection, project)
        finally:
            connection.close()
        return self._database_path

    @staticmethod
    def _index_series(connection: sqlite3.Connection, project: EpisodeProject) -> None:
        series = project.series
        series_path = project.root.parent.parent / "series.json"
        connection.execute("""INSERT INTO series VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(series_id) DO UPDATE SET title=excluded.title, language=excluded.language,
            visual_style=excluded.visual_style, series_path=excluded.series_path""",
            (series["series_id"], series["title"], series.get("language", ""),
             series.get("visual_style", ""), str(series_path)))

    @staticmethod
    def _index_episode(connection: sqlite3.Connection, project: EpisodeProject) -> None:
        episode, timeline = project.episode, project.timeline
        duration = max(scene["end_frame"] for scene in timeline["scenes"])
        connection.execute("""INSERT INTO episodes VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(series_id, episode_id) DO UPDATE SET title=excluded.title,
            episode_number=excluded.episode_number, fps=excluded.fps,
            duration_frames=excluded.duration_frames, spec_path=excluded.spec_path""",
            (episode["series_id"], episode["episode_id"], episode["title"], episode["episode_number"],
             timeline["fps"], duration, str(project.root / "episode.json")))
        connection.execute("DELETE FROM scenes WHERE series_id=? AND episode_id=?",
                           (episode["series_id"], episode["episode_id"]))
        titles = {item["scene_id"]: item["title"] for item in project.story["scenes"]}
        for order, scene in enumerate(timeline["scenes"], 1):
            connection.execute("INSERT INTO scenes VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (episode["series_id"], episode["episode_id"], scene["scene_id"], order,
                                titles[scene["scene_id"]], scene["start_frame"], scene["end_frame"]))

    def list_series(self) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute("""SELECT s.series_id, s.title, s.language, s.visual_style,
                COUNT(e.episode_id) AS episode_count, COALESCE(SUM(e.duration_frames * 1.0 / e.fps), 0) AS total_seconds
                FROM series s LEFT JOIN episodes e ON e.series_id=s.series_id
                GROUP BY s.series_id ORDER BY s.title COLLATE NOCASE""").fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def list_episodes(self, series_id: str) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute("""SELECT series_id, episode_id, title, episode_number,
                fps, duration_frames, spec_path FROM episodes WHERE series_id=?
                ORDER BY episode_number, title COLLATE NOCASE""", (series_id,)).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()

    def get_episode(self, series_id: str, episode_id: str) -> dict[str, Any] | None:
        connection = self._connect()
        try:
            row = connection.execute("SELECT * FROM episodes WHERE series_id=? AND episode_id=?",
                                     (series_id, episode_id)).fetchone()
            return dict(row) if row else None
        finally:
            connection.close()

    def list_downloads(self, series_id: str, episode_id: str) -> list[dict[str, str]]:
        episode = self.get_episode(series_id, episode_id)
        if episode is None:
            return []
        episode_root = Path(episode["spec_path"]).resolve().parent
        candidates: list[tuple[str, str, Path]] = [
            ("final", "หนังฉบับเต็ม", episode_root / "build" / "final_movie.mp4")
        ]
        state_path = episode_root / "build" / "render-state.json"
        if state_path.is_file():
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
                for scene_id, item in state.get("scenes", {}).items():
                    artifact = (episode_root / item.get("artifact", "")).resolve()
                    if artifact.is_relative_to(episode_root) and artifact.is_file():
                        candidates.append((f"scene-{scene_id}", f"วิดีโอซีน {scene_id}", artifact))
            except (OSError, json.JSONDecodeError, AttributeError):
                pass
        result = []
        for artifact_id, label, path in candidates:
            resolved = path.resolve()
            if resolved.is_relative_to(episode_root) and resolved.is_file():
                result.append({"artifact_id": artifact_id, "label": label,
                               "file_name": resolved.name, "download_path": str(resolved)})
        return result
