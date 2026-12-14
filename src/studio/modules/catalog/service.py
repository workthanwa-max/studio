"""Catalog writes a read model through its own repository boundary."""

from pathlib import Path
from typing import Any
from urllib.parse import quote

from ...application.ports import CatalogRepository, ReleasePolicy
from ...domain.director_audit import audit_episode_directing
from ...domain.errors import StudioError
from ...domain.scene_ir import compile_episode_ir
from ..projects.service import ProjectService


STUDIO_MEDIA_EXTENSIONS = {".vrm", ".glb", ".vrma", ".fbx", ".png", ".jpg", ".webp", ".wav", ".mp3", ".json"}


def _media_url(series_id: str, relative_path: str) -> str:
    return f"/api/studio/projects/{series_id}/media?path={quote(relative_path, safe='')}"


class CatalogService:
    def __init__(self, projects: ProjectService, repository: CatalogRepository, releases: ReleasePolicy) -> None:
        self._projects = projects
        self._repository = repository
        self._releases = releases

    def index_episode(self, episode_dir: Path) -> Path:
        # The catalog consumes the Projects public service; it never queries project tables.
        return self._repository.index_episode(self._projects.get_episode(episode_dir))

    def refresh_catalog(self, projects_root: Path) -> list[str]:
        """Rebuild/update the read model from all valid episode source files."""
        failures: list[str] = []
        for episode_file in sorted(projects_root.glob("*/episodes/*/episode.json")):
            try:
                self.index_episode(episode_file.parent)
            except (StudioError, OSError, KeyError, TypeError, ValueError) as exc:
                failures.append(f"{episode_file.parent}: {exc}")
        return failures

    def list_series(self) -> list[dict[str, Any]]:
        return self._repository.list_series()

    def database_health(self) -> dict[str, Any]:
        health_fn = getattr(self._repository, "health_check", None)
        if callable(health_fn):
            return health_fn()
        return {"backend": "sqlite", "connected": True}

    def studio_projects(self) -> list[dict[str, Any]]:
        """Project list for the read-only Studio workspace."""
        return self.list_series()

    def director_audit(self, project_id: str, episode_id: str | None = None) -> dict[str, Any] | None:
        episode_rows = self.list_episodes(project_id)
        if not episode_rows:
            return None
        target_row = next((r for r in episode_rows if r["episode_id"] == episode_id), episode_rows[0])
        snapshot = self._projects.get_episode(Path(target_row["spec_path"]).resolve().parent)
        return audit_episode_directing(snapshot)

    def compiled_ir(self, project_id: str, episode_id: str | None = None) -> dict[str, Any] | None:
        from ...infrastructure.audio_lipsync import analyze_wav_lipsync
        episode_rows = self.list_episodes(project_id)
        if not episode_rows:
            return None
        target_row = next((r for r in episode_rows if r["episode_id"] == episode_id), episode_rows[0])
        snapshot = self._projects.get_episode(Path(target_row["spec_path"]).resolve().parent)
        fps = max(1, int(snapshot.timeline.get("fps", 30)))
        dialogue_by_id = {d["line_id"]: d for d in snapshot.story.get("dialogue", [])}
        lipsync_tracks: dict[str, list[dict[str, Any]]] = {}
        for scene in snapshot.timeline.get("scenes", []):
            for ev in scene.get("events", []):
                ev_id = str(ev.get("event_id", ""))
                if not ev_id:
                    continue
                audio_ref = str(ev.get("audio_ref") or "")
                wav_path = (snapshot.root / audio_ref).resolve() if audio_ref else Path("")
                text = str(ev.get("subtitle") or dialogue_by_id.get(ev.get("line_id"), {}).get("text", ""))
                if audio_ref and wav_path.is_relative_to(snapshot.root.resolve()) and wav_path.is_file():
                    lipsync_tracks[ev_id] = analyze_wav_lipsync(
                        wav_path, text, int(ev["start_frame"]), int(ev["end_frame"]), fps=fps
                    )
                else:
                    lipsync_tracks[ev_id] = analyze_wav_lipsync(
                        Path(""), text, int(ev["start_frame"]), int(ev["end_frame"]), fps=fps
                    )
        return compile_episode_ir(snapshot, lipsync_tracks=lipsync_tracks)

    def studio_area(self, project_id: str, area: str, episode_id: str | None = None) -> dict[str, Any] | None:
        """Return one bounded view model assembled through the Projects public service."""
        series_row = next((item for item in self.list_series() if item["series_id"] == project_id), None)
        if series_row is None:
            return None
        episode_rows = self.list_episodes(project_id)
        project_snapshots = [self._projects.get_episode(Path(row["spec_path"]).resolve().parent)
                             for row in episode_rows]
        if not project_snapshots:
            return {"project": series_row, "episodes": [], "items": [], "counts": {}}

        first = project_snapshots[0]
        episode_lookup: dict[str, dict[str, Any]] = {}
        line_items: list[dict[str, Any]] = []
        character_items: dict[str, dict[str, Any]] = {}
        environment_items: dict[str, dict[str, Any]] = {}
        asset_items: dict[str, dict[str, Any]] = {}
        scene_items: list[dict[str, Any]] = []
        timeline_items: dict[str, dict[str, Any]] = {}

        for project in project_snapshots:
            episode = project.episode
            timeline = project.timeline
            episode_key = episode["episode_id"]
            fps = timeline["fps"]
            timed_scenes = {scene["scene_id"]: scene for scene in timeline["scenes"]}
            story_scenes = {scene["scene_id"]: scene for scene in project.story["scenes"]}
            duration_frames = max((scene["end_frame"] for scene in timeline["scenes"]), default=0)
            episode_lookup[episode_key] = {
                "episode_id": episode_key,
                "title": episode["title"],
                "episode_number": episode["episode_number"],
                "fps": fps,
                "duration_frames": duration_frames,
                "duration_seconds": duration_frames / fps,
                "logline": project.story.get("logline", ""),
                "scene_count": len(project.story["scenes"]),
            }

            dialogue_by_id = {line["line_id"]: line for line in project.story.get("dialogue", [])}
            characters_by_id = {character["character_id"]: character
                                for character in project.story.get("characters", [])}
            environments_by_id = {environment["environment_id"]: environment
                                  for environment in project.story.get("environments", [])}
            series_root = project.root.parent.parent.resolve()
            defaults_root = series_root.parent.parent / "library" / "defaults"
            for asset in project.assets.get("assets", []):
                rel_str = str(asset.get("path", ""))
                if rel_str.startswith("defaults://"):
                    resolved = (defaults_root / rel_str[len("defaults://"):]).resolve()
                    exists = resolved.is_relative_to(defaults_root.resolve()) and resolved.is_file()
                else:
                    resolved = (series_root / rel_str).resolve()
                    exists = resolved.is_relative_to(series_root) and resolved.is_file()
                anim_urls = {
                    clip_id: _media_url(project_id, clip_path)
                    for clip_id, clip_path in asset.get("animations", {}).items()
                }
                thumb_path = resolved.with_suffix(".png")
                thumb_rel = ""
                if not rel_str.startswith("defaults://") and thumb_path.is_file() and thumb_path.is_relative_to(series_root):
                    thumb_rel = str(thumb_path.relative_to(series_root))
                asset_items.setdefault(asset["asset_id"], {
                    **asset,
                    "file_available": exists,
                    "media_url": _media_url(project_id, rel_str) if exists else "",
                    "thumbnail_url": _media_url(project_id, thumb_rel) if thumb_rel else "",
                    "animation_urls": anim_urls,
                })
            for character in project.story.get("characters", []):
                asset_id = character.get("asset_id")
                asset_meta = asset_items.get(asset_id, {})
                character_items.setdefault(character["character_id"], {
                    **character,
                    "asset_available": asset_meta.get("file_available", False),
                    "media_url": asset_meta.get("media_url", ""),
                    "thumbnail_url": asset_meta.get("thumbnail_url", ""),
                    "format": asset_meta.get("format", ""),
                    "animation_urls": asset_meta.get("animation_urls", {}),
                })
            for environment in project.story.get("environments", []):
                asset_id = environment.get("asset_id")
                asset_meta = asset_items.get(asset_id, {})
                environment_items.setdefault(environment["environment_id"], {
                    **environment,
                    "asset_available": asset_meta.get("file_available", False),
                    "media_url": asset_meta.get("media_url", ""),
                    "thumbnail_url": asset_meta.get("thumbnail_url", ""),
                })

            scene_clips: list[dict[str, Any]] = []
            dialogue_clips: list[dict[str, Any]] = []
            music_sfx_clips: list[dict[str, Any]] = []
            subtitle_clips: list[dict[str, Any]] = []
            for scene_id, timed_scene in timed_scenes.items():
                story_scene = story_scenes[scene_id]
                scene_spec = project.scene_specs.get(scene_id, {})
                scene_end = timed_scene["end_frame"]
                scene_start = timed_scene["start_frame"]
                preview_urls = []
                for label in ("first", "middle", "last"):
                    preview_file = project.root / "build" / "previews" / f"{scene_id}-{label}.png"
                    if preview_file.is_file():
                        rel_preview = str(preview_file.relative_to(series_root))
                        preview_urls.append({"label": label, "url": _media_url(project_id, rel_preview)})
                scene_info = {
                    "episode_id": episode_key,
                    "episode_title": episode["title"],
                    "episode_number": episode["episode_number"],
                    "scene_id": scene_id,
                    "title": story_scene.get("title", scene_id),
                    "summary": story_scene.get("summary", ""),
                    "environment_id": story_scene.get("environment_id", ""),
                    "environment_name": environments_by_id.get(story_scene.get("environment_id", ""), {}).get("name", ""),
                    "character_ids": story_scene.get("character_ids", []),
                    "character_names": [characters_by_id[item]["name"] for item in story_scene.get("character_ids", [])
                                        if item in characters_by_id],
                    "start_frame": scene_start,
                    "end_frame": scene_end,
                    "duration_frames": scene_end - scene_start,
                    "duration_seconds": (scene_end - scene_start) / fps,
                    "fps": fps,
                    "camera": scene_spec.get("camera", {}),
                    "lighting": scene_spec.get("lighting", {}),
                    "blocking": scene_spec.get("blocking", []),
                    "preview_urls": preview_urls,
                }
                scene_items.append(scene_info)
                scene_clips.append({key: scene_info[key] for key in (
                    "scene_id", "title", "start_frame", "end_frame", "duration_frames", "environment_name")})

                for event in timed_scene.get("events", []):
                    line = dialogue_by_id.get(event.get("line_id"), {})
                    actor = characters_by_id.get(event.get("actor") or line.get("character_id"), {})
                    event_start, event_end = event["start_frame"], event["end_frame"]
                    audio_ref = event.get("audio_ref") or event.get("audio_file")
                    audio_path = (project.root / audio_ref).resolve() if audio_ref else None
                    audio_exists = bool(audio_path and audio_path.is_relative_to(project.root) and audio_path.is_file())
                    audio_rel = str(audio_path.relative_to(series_root)) if audio_exists and audio_path else ""
                    common_event = {
                        "event_id": event.get("event_id", ""),
                        "line_id": event.get("line_id", ""),
                        "speaker": actor.get("name", ""),
                        "text": line.get("text", event.get("subtitle", "")),
                        "subtitle": event.get("subtitle", line.get("text", "")),
                        "voice_id": line.get("voice_id", ""),
                        "start_frame": event_start,
                        "end_frame": event_end,
                        "duration_frames": event_end - event_start,
                        "start_seconds": event_start / fps,
                        "end_seconds": event_end / fps,
                        "duration_seconds": (event_end - event_start) / fps,
                        "audio_ref": audio_ref or "",
                        "audio_available": audio_exists,
                        "audio_url": _media_url(project_id, audio_rel) if audio_rel else "",
                        "timing_source": "timeline_spec",
                    }
                    if event.get("line_id") or event.get("action") in {"talk", "voiceover"}:
                        dialogue_clips.append(common_event)
                    if event.get("action") in {"bgm", "music", "sfx", "effect"}:
                        music_sfx_clips.append(common_event)
                    if common_event["subtitle"]:
                        subtitle_clips.append(common_event)

            for line in project.story.get("dialogue", []):
                matches = [event for scene in timeline["scenes"] for event in scene.get("events", [])
                           if event.get("line_id") == line["line_id"]]
                actor = characters_by_id.get(line["character_id"], {})
                timing = []
                for event in matches:
                    start, end = event["start_frame"], event["end_frame"]
                    audio_ref = event.get("audio_ref") or event.get("audio_file") or ""
                    audio_path = (project.root / audio_ref).resolve() if audio_ref else None
                    audio_exists = bool(audio_path and audio_path.is_relative_to(project.root) and audio_path.is_file())
                    audio_rel = str(audio_path.relative_to(series_root)) if audio_exists and audio_path else ""
                    timing.append({
                        "scene_id": next(scene["scene_id"] for scene in timeline["scenes"] if event in scene.get("events", [])),
                        "start_frame": start, "end_frame": end,
                        "start_seconds": start / fps, "end_seconds": end / fps,
                        "audio_ref": audio_ref,
                        "audio_available": audio_exists,
                        "audio_url": _media_url(project_id, audio_rel) if audio_rel else "",
                    })
                line_items.append({
                    "episode_id": episode_key,
                    "episode_title": episode["title"],
                    "episode_number": episode["episode_number"],
                    "line_id": line["line_id"],
                    "speaker": actor.get("name", ""),
                    "character_id": line["character_id"],
                    "text": line["text"],
                    "voice_id": line.get("voice_id", ""),
                    "timing_source": "timeline_spec" if timing else "not_timed",
                    "timing": timing,
                })
            bed_spec = timeline.get("audio_bed") or {}
            bed_ref = str(bed_spec.get("audio_ref") or "")
            if bed_ref and not any(c.get("audio_ref") == bed_ref for c in music_sfx_clips):
                bed_path = (project.root / bed_ref).resolve()
                bed_exists = bed_path.is_relative_to(project.root.resolve()) and bed_path.is_file()
                bed_rel = str(bed_path.relative_to(series_root)) if bed_exists else ""
                music_sfx_clips.insert(0, {
                    "event_id": "ambience-bed",
                    "title": bed_spec.get("label") or f"บรรยากาศพื้นหลัง ({Path(bed_ref).name})",
                    "start_frame": 0,
                    "end_frame": duration_frames,
                    "duration_frames": duration_frames,
                    "start_seconds": 0.0,
                    "end_seconds": duration_frames / fps,
                    "duration_seconds": duration_frames / fps,
                    "audio_ref": bed_ref,
                    "audio_available": bed_exists,
                    "audio_url": _media_url(project_id, bed_rel) if bed_rel else "",
                    "timing_source": "audio_bed",
                })
            timeline_items[episode_key] = {
                "episode_id": episode_key,
                "title": episode["title"],
                "episode_number": episode["episode_number"],
                "fps": fps,
                "duration_frames": duration_frames,
                "duration_seconds": duration_frames / fps,
                "tracks": [
                    {"track_id": "scenes", "label": "ภาพ / ซีน", "kind": "video", "clips": scene_clips},
                    {"track_id": "dialogue", "label": "บทพูด / เสียง", "kind": "audio", "clips": dialogue_clips},
                    {"track_id": "music-sfx", "label": "เพลง / SFX", "kind": "audio", "clips": music_sfx_clips},
                    {"track_id": "subtitles", "label": "ซับไตเติล", "kind": "subtitle", "clips": subtitle_clips},
                ],
            }

        episodes = sorted(episode_lookup.values(), key=lambda item: (item["episode_number"], item["title"]))
        scene_count = len(scene_items)
        counts: dict[str, Any] = {
            "story": {"count": len(episodes), "summary": f"{len(episodes)} ตอน"},
            "audio": {"count": len(line_items), "summary": f"{len(line_items)} บทพูด" if line_items else "ยังไม่มีบทพูด"},
            "models": {"count": len(character_items), "summary": f"{len(character_items)} ตัวละคร" if character_items else "ยังไม่มีตัวละคร"},
            "scenes": {"count": scene_count, "summary": f"{scene_count} ซีน" if scene_count else "ยังไม่มีซีน"},
            "timeline": {"count": len(timeline_items), "summary": f"{len(timeline_items)} ตอน" if timeline_items else "ยังไม่มี timeline"},
        }
        payload: dict[str, Any] = {
            "project": {**series_row,
                        "canon": first.series.get("canon", {}),
                        "episodes": episodes},
            "episodes": episodes,
            "counts": counts,
            "story": {"canon": first.series.get("canon", {}), "episodes": episodes},
            "audio": {"items": line_items},
            "models": {"characters": list(character_items.values()),
                       "environments": list(environment_items.values()),
                       "assets": list(asset_items.values())},
            "scenes": {"items": scene_items},
            "timelines": timeline_items,
        }
        if area == "overview":
            return {key: payload[key] for key in ("project", "episodes", "counts")}
        if area == "story":
            return payload["story"]
        if area == "audio":
            result = payload["audio"]
            result["episodes"] = episodes
            return result
        if area == "models":
            return payload["models"]
        if area == "scenes":
            result = payload["scenes"]
            result["episodes"] = episodes
            return result
        if area == "timeline":
            target_episode = episode_id or (episodes[0]["episode_id"] if episodes else "")
            return payload["timelines"].get(target_episode)
        return None

    def list_episodes(self, series_id: str) -> list[dict[str, Any]]:
        return self._repository.list_episodes(series_id)

    def get_episode(self, series_id: str, episode_id: str) -> dict[str, Any] | None:
        return self._repository.get_episode(series_id, episode_id)

    def list_downloads(self, series_id: str, episode_id: str) -> list[dict[str, str]]:
        episode = self._repository.get_episode(series_id, episode_id)
        if episode is None:
            return []
        downloads = self._repository.list_downloads(series_id, episode_id)
        current = self._releases.is_released(Path(episode["spec_path"]).resolve().parent)
        for item in downloads:
            artifact_path = Path(item["download_path"])
            try:
                stat = artifact_path.stat()
                item["updated_at_ns"] = stat.st_mtime_ns
                item["size_bytes"] = stat.st_size
            except OSError:
                item["updated_at_ns"] = 0
                item["size_bytes"] = 0
            item["is_current_release"] = current
            if not current:
                item["label"] = f"{item['label']} (ยังไม่ผ่าน release)"
        return downloads

    def resolve_download(self, series_id: str, episode_id: str, artifact_id: str) -> Path | None:
        episode = self.get_episode(series_id, episode_id)
        if episode is None:
            return None
        for item in self.list_downloads(series_id, episode_id):
            if item["artifact_id"] == artifact_id:
                path = Path(item["download_path"]).resolve()
                episode_root = Path(episode["spec_path"]).resolve().parent
                if path.is_relative_to(episode_root) and path.is_file():
                    return path
        return None

    def resolve_studio_media(self, project_id: str, relative_path: str, projects_root: Path) -> Path | None:
        if not relative_path or "\x00" in relative_path:
            return None
        if relative_path.startswith("defaults://"):
            defaults_root = projects_root.parent.resolve() / "library" / "defaults"
            target = (defaults_root / relative_path[len("defaults://"):]).resolve()
            if not target.is_relative_to(defaults_root):
                return None
        else:
            series_root = (projects_root / project_id).resolve()
            if not series_root.is_dir():
                return None
            target = (series_root / relative_path).resolve()
            if not target.is_relative_to(series_root):
                return None
        if not target.is_file() or target.suffix.lower() not in STUDIO_MEDIA_EXTENSIONS:
            return None
        return target

    def get_default_behaviors(self, projects_root: Path) -> dict[str, Any]:
        import json
        defaults_dir = projects_root.parent.resolve() / "library" / "defaults" / "behaviors"
        result: dict[str, Any] = {}
        for key, filename in (("emotions", "emotion-profiles.json"), ("micro_behaviors", "micro-behaviors.json")):
            path = defaults_dir / filename
            if path.is_file():
                result[key] = json.loads(path.read_text(encoding="utf-8"))
        return result

    def get_default_characters(self, projects_root: Path) -> dict[str, Any]:
        from ..projects.character_factory import list_base_vrms
        defaults_root = projects_root.parent.resolve() / "library" / "defaults"
        items = list_base_vrms(defaults_root)
        for item in items:
            rel = item.get("relative_path", "")
            item["media_url"] = f"/api/studio/defaults/media?path={quote(f'defaults://{rel}', safe='')}" if item["file_available"] else ""
        return {"items": items}

    def get_defaults_catalog(self, projects_root: Path) -> dict[str, Any]:
        import json
        defaults_root = projects_root.parent.resolve() / "library" / "defaults"
        def _read(rel: str, key: str) -> dict[str, Any]:
            p = defaults_root / rel
            return json.loads(p.read_text(encoding="utf-8")).get(key, {}) if p.is_file() else {}
        return {
            "characters": self.get_default_characters(projects_root)["items"],
            "voices": _read("voices/profiles.json", "voices"),
            "actions": _read("animations/catalog.json", "actions"),
            "atmosphere": _read("atmosphere/presets.json", "presets"),
            "appearance": _read("appearance/thai-presets.json", "presets"),
        }
