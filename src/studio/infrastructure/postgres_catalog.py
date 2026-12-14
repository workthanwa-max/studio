"""PostgreSQL read-model & timing/metadata adapter for the Studio catalog."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from ..domain.models import EpisodeProject


DEFAULT_POSTGRES_URL = "postgresql://studio:studio_dev@127.0.0.1:55432/studio"


class PostgresCatalogRepository:
    """Stores series, episode, scene, timing, and workflow metadata in PostgreSQL (no media binaries)."""

    def __init__(self, dsn: str = DEFAULT_POSTGRES_URL) -> None:
        self._dsn = dsn
        self._schema_initialized = False

    def _connect(self) -> psycopg.Connection[dict[str, Any]]:
        conn = psycopg.connect(self._dsn, row_factory=dict_row, connect_timeout=5)
        if not self._schema_initialized:
            self._ensure_schema(conn)
            self._schema_initialized = True
        return conn

    @staticmethod
    def _ensure_schema(conn: psycopg.Connection[dict[str, Any]]) -> None:
        with conn.transaction():
            conn.execute("""
            CREATE TABLE IF NOT EXISTS series (
              series_id TEXT PRIMARY KEY,
              title TEXT NOT NULL,
              language TEXT NOT NULL,
              visual_style TEXT NOT NULL,
              series_path TEXT NOT NULL,
              canon_json JSONB NOT NULL DEFAULT '{}'::jsonb,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """)
            conn.execute("""
            CREATE TABLE IF NOT EXISTS episodes (
              series_id TEXT NOT NULL,
              episode_id TEXT NOT NULL,
              title TEXT NOT NULL,
              episode_number INTEGER NOT NULL,
              fps INTEGER NOT NULL,
              duration_frames INTEGER NOT NULL,
              duration_seconds DOUBLE PRECISION NOT NULL,
              spec_path TEXT NOT NULL,
              logline TEXT NOT NULL DEFAULT '',
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              PRIMARY KEY (series_id, episode_id),
              FOREIGN KEY (series_id) REFERENCES series(series_id) ON DELETE CASCADE
            );
            """)
            conn.execute("""
            CREATE TABLE IF NOT EXISTS scenes (
              series_id TEXT NOT NULL,
              episode_id TEXT NOT NULL,
              scene_id TEXT NOT NULL,
              scene_order INTEGER NOT NULL,
              title TEXT NOT NULL,
              summary TEXT NOT NULL DEFAULT '',
              environment_id TEXT NOT NULL DEFAULT '',
              start_frame INTEGER NOT NULL,
              end_frame INTEGER NOT NULL,
              start_seconds DOUBLE PRECISION NOT NULL,
              end_seconds DOUBLE PRECISION NOT NULL,
              camera_json JSONB NOT NULL DEFAULT '{}'::jsonb,
              lighting_json JSONB NOT NULL DEFAULT '{}'::jsonb,
              blocking_json JSONB NOT NULL DEFAULT '[]'::jsonb,
              PRIMARY KEY (series_id, episode_id, scene_id),
              FOREIGN KEY (series_id, episode_id) REFERENCES episodes(series_id, episode_id) ON DELETE CASCADE
            );
            """)
            conn.execute("""
            CREATE TABLE IF NOT EXISTS timeline_events (
              series_id TEXT NOT NULL,
              episode_id TEXT NOT NULL,
              scene_id TEXT NOT NULL,
              event_id TEXT NOT NULL,
              event_order INTEGER NOT NULL,
              track_kind TEXT NOT NULL,
              action TEXT NOT NULL DEFAULT '',
              line_id TEXT NOT NULL DEFAULT '',
              actor_id TEXT NOT NULL DEFAULT '',
              speaker TEXT NOT NULL DEFAULT '',
              subtitle_text TEXT NOT NULL DEFAULT '',
              voice_id TEXT NOT NULL DEFAULT '',
              emotion TEXT NOT NULL DEFAULT 'neutral',
              start_frame INTEGER NOT NULL,
              end_frame INTEGER NOT NULL,
              start_seconds DOUBLE PRECISION NOT NULL,
              end_seconds DOUBLE PRECISION NOT NULL,
              audio_ref TEXT NOT NULL DEFAULT '',
              audio_available BOOLEAN NOT NULL DEFAULT FALSE,
              metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
              PRIMARY KEY (series_id, episode_id, scene_id, event_id),
              FOREIGN KEY (series_id, episode_id, scene_id)
                REFERENCES scenes(series_id, episode_id, scene_id) ON DELETE CASCADE
            );
            """)
            conn.execute("""
            CREATE TABLE IF NOT EXISTS workflow_stages (
              series_id TEXT NOT NULL,
              episode_id TEXT NOT NULL,
              stage_id TEXT NOT NULL,
              status TEXT NOT NULL,
              human_approved BOOLEAN NOT NULL DEFAULT FALSE,
              input_hash TEXT,
              artifact_path TEXT,
              attempts INTEGER NOT NULL DEFAULT 0,
              last_error TEXT,
              updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              PRIMARY KEY (series_id, episode_id, stage_id),
              FOREIGN KEY (series_id, episode_id) REFERENCES episodes(series_id, episode_id) ON DELETE CASCADE
            );
            """)

    def health_check(self) -> dict[str, Any]:
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT COUNT(*) AS episodes, (SELECT COUNT(*) FROM timeline_events) AS events FROM episodes"
                ).fetchone()
                return {
                    "backend": "postgresql",
                    "connected": True,
                    "episodes_indexed": int(row["episodes"]) if row else 0,
                    "timeline_events_indexed": int(row["events"]) if row else 0,
                }
        except Exception as exc:
            return {"backend": "postgresql", "connected": False, "error": str(exc)}

    def index_episode(self, project: EpisodeProject) -> Path:
        with self._connect() as conn:
            with conn.transaction():
                self._index_series(conn, project)
                self._index_episode(conn, project)
                self._index_scenes_and_events(conn, project)
                self._index_workflow_stages(conn, project)
        return project.root / "episode.json"

    @staticmethod
    def _index_series(conn: psycopg.Connection[dict[str, Any]], project: EpisodeProject) -> None:
        series = project.series
        series_path = project.root.parent.parent / "series.json"
        conn.execute(
            """
            INSERT INTO series (series_id, title, language, visual_style, series_path, canon_json, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s::jsonb, NOW())
            ON CONFLICT (series_id) DO UPDATE SET
              title = EXCLUDED.title,
              language = EXCLUDED.language,
              visual_style = EXCLUDED.visual_style,
              series_path = EXCLUDED.series_path,
              canon_json = EXCLUDED.canon_json,
              updated_at = NOW()
            """,
            (
                series["series_id"],
                series["title"],
                series.get("language", ""),
                series.get("visual_style", ""),
                str(series_path),
                json.dumps(series.get("canon", {}), ensure_ascii=False),
            ),
        )

    @staticmethod
    def _index_episode(conn: psycopg.Connection[dict[str, Any]], project: EpisodeProject) -> None:
        episode, timeline = project.episode, project.timeline
        fps = int(timeline["fps"])
        duration_frames = max((int(scene["end_frame"]) for scene in timeline["scenes"]), default=0)
        duration_seconds = duration_frames / fps if fps > 0 else 0.0
        conn.execute(
            """
            INSERT INTO episodes (
              series_id, episode_id, title, episode_number, fps,
              duration_frames, duration_seconds, spec_path, logline, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (series_id, episode_id) DO UPDATE SET
              title = EXCLUDED.title,
              episode_number = EXCLUDED.episode_number,
              fps = EXCLUDED.fps,
              duration_frames = EXCLUDED.duration_frames,
              duration_seconds = EXCLUDED.duration_seconds,
              spec_path = EXCLUDED.spec_path,
              logline = EXCLUDED.logline,
              updated_at = NOW()
            """,
            (
                episode["series_id"],
                episode["episode_id"],
                episode["title"],
                int(episode["episode_number"]),
                fps,
                duration_frames,
                duration_seconds,
                str(project.root / "episode.json"),
                project.story.get("logline", ""),
            ),
        )

    @staticmethod
    def _index_scenes_and_events(conn: psycopg.Connection[dict[str, Any]], project: EpisodeProject) -> None:
        episode, timeline = project.episode, project.timeline
        series_id, episode_id = episode["series_id"], episode["episode_id"]
        fps = max(1, int(timeline["fps"]))

        conn.execute("DELETE FROM scenes WHERE series_id = %s AND episode_id = %s", (series_id, episode_id))

        story_scenes = {item["scene_id"]: item for item in project.story.get("scenes", [])}
        dialogue_by_id = {line["line_id"]: line for line in project.story.get("dialogue", [])}
        characters_by_id = {char["character_id"]: char for char in project.story.get("characters", [])}

        for order, scene in enumerate(timeline["scenes"], 1):
            scene_id = scene["scene_id"]
            story_scene = story_scenes.get(scene_id, {})
            scene_spec = project.scene_specs.get(scene_id, {})
            start_frame = int(scene["start_frame"])
            end_frame = int(scene["end_frame"])
            conn.execute(
                """
                INSERT INTO scenes (
                  series_id, episode_id, scene_id, scene_order, title, summary,
                  environment_id, start_frame, end_frame, start_seconds, end_seconds,
                  camera_json, lighting_json, blocking_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
                """,
                (
                    series_id,
                    episode_id,
                    scene_id,
                    order,
                    story_scene.get("title", scene_id),
                    story_scene.get("summary", ""),
                    story_scene.get("environment_id", ""),
                    start_frame,
                    end_frame,
                    start_frame / fps,
                    end_frame / fps,
                    json.dumps(scene_spec.get("camera", {}), ensure_ascii=False),
                    json.dumps(scene_spec.get("lighting", {}), ensure_ascii=False),
                    json.dumps(scene_spec.get("blocking", []), ensure_ascii=False),
                ),
            )

            for ev_order, event in enumerate(scene.get("events", []), 1):
                line = dialogue_by_id.get(event.get("line_id"), {})
                actor_id = event.get("actor") or line.get("character_id") or ""
                actor = characters_by_id.get(actor_id, {})
                ev_start = int(event["start_frame"])
                ev_end = int(event["end_frame"])
                audio_ref = str(event.get("audio_ref") or event.get("audio_file") or "")
                audio_path = (project.root / audio_ref).resolve() if audio_ref else None
                audio_exists = bool(audio_path and audio_path.is_relative_to(project.root.resolve()) and audio_path.is_file())
                action = str(event.get("action", ""))
                if event.get("line_id") or action in {"talk", "voiceover"}:
                    track_kind = "dialogue"
                elif action in {"bgm", "music", "sfx", "effect"}:
                    track_kind = "music_sfx"
                else:
                    track_kind = "action"
                event_id = str(event.get("event_id") or f"{scene_id}-ev-{ev_order}")
                conn.execute(
                    """
                    INSERT INTO timeline_events (
                      series_id, episode_id, scene_id, event_id, event_order, track_kind,
                      action, line_id, actor_id, speaker, subtitle_text, voice_id, emotion,
                      start_frame, end_frame, start_seconds, end_seconds,
                      audio_ref, audio_available, metadata_json
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        series_id,
                        episode_id,
                        scene_id,
                        event_id,
                        ev_order,
                        track_kind,
                        action,
                        str(event.get("line_id", "")),
                        actor_id,
                        actor.get("name", ""),
                        str(event.get("subtitle", line.get("text", ""))),
                        str(line.get("voice_id", "")),
                        str(event.get("emotion", "neutral")),
                        ev_start,
                        ev_end,
                        ev_start / fps,
                        ev_end / fps,
                        audio_ref,
                        audio_exists,
                        json.dumps({k: v for k, v in event.items() if k not in {"subtitle"}}, ensure_ascii=False),
                    ),
                )

    @staticmethod
    def _index_workflow_stages(conn: psycopg.Connection[dict[str, Any]], project: EpisodeProject) -> None:
        series_id, episode_id = project.episode["series_id"], project.episode["episode_id"]
        conn.execute("DELETE FROM workflow_stages WHERE series_id = %s AND episode_id = %s", (series_id, episode_id))
        state_path = project.root / "build" / "project_state.json"
        if not state_path.is_file():
            return
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        for stage_id, info in (state.get("stages") or {}).items():
            conn.execute(
                """
                INSERT INTO workflow_stages (
                  series_id, episode_id, stage_id, status, human_approved,
                  input_hash, artifact_path, attempts, last_error, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """,
                (
                    series_id,
                    episode_id,
                    stage_id,
                    str(info.get("status", "LOCKED")),
                    bool(info.get("human_approved", False)),
                    info.get("input_hash"),
                    info.get("artifact"),
                    int(info.get("attempts", 0)),
                    info.get("last_error"),
                ),
            )

    def list_series(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT s.series_id, s.title, s.language, s.visual_style,
                       COUNT(e.episode_id)::integer AS episode_count,
                       COALESCE(SUM(e.duration_frames * 1.0 / e.fps), 0)::double precision AS total_seconds
                FROM series s
                LEFT JOIN episodes e ON e.series_id = s.series_id
                GROUP BY s.series_id
                ORDER BY LOWER(s.title)
            """).fetchall()
            return [dict(row) for row in rows]

    def list_episodes(self, series_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT series_id, episode_id, title, episode_number, fps, duration_frames, spec_path
                FROM episodes
                WHERE series_id = %s
                ORDER BY episode_number, LOWER(title)
                """,
                (series_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def get_episode(self, series_id: str, episode_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM episodes WHERE series_id = %s AND episode_id = %s",
                (series_id, episode_id),
            ).fetchone()
            return dict(row) if row else None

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
                result.append({
                    "artifact_id": artifact_id,
                    "label": label,
                    "file_name": resolved.name,
                    "download_path": str(resolved),
                })
        return result
