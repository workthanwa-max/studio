"""Read-only catalog HTTP server and local media downloads."""

import argparse
import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from ...bootstrap import build_services
from ...modules.catalog.service import CatalogService


ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
STATIC_FILES = {"/": "index.html", "/index.html": "index.html",
                "/theme/tokens.css": "theme/tokens.css", "/theme/studio.css": "theme/studio.css",
                "/pages/library.js": "pages/library.js", "/pages/studio.js": "pages/studio.js",
                "/pages/realtime.js": "pages/realtime.js",
                "/pages/architecture.js": "pages/architecture.js",
                "/pages/workflow.js": "pages/workflow.js",
                "/components/vrm-inspector.js": "components/vrm-inspector.js",
                "/app.js": "app.js", "/services/catalog-api.js": "services/catalog-api.js"}

mimetypes.add_type("model/gltf-binary", ".vrm")
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("model/gltf-binary", ".vrma")
mimetypes.add_type("application/javascript", ".js")


def make_handler(catalog: CatalogService, projects_root: Path, ui_root: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "StudioViewer/1.0"

        def _send_json(self, value: Any, status: int = 200) -> None:
            body = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path, download: bool = False) -> None:
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            stat = path.stat()
            file_size = stat.st_size
            cacheable = not download and path.suffix.lower() in {".vrm", ".glb", ".vrma", ".fbx", ".png", ".jpg", ".webp"}
            etag = f'"{stat.st_mtime_ns:x}-{file_size:x}"'
            if cacheable and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                return
            byte_range = self.headers.get("Range") if not download else None
            start, end, status = 0, max(0, file_size - 1), 200
            if byte_range:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", byte_range.strip())
                if not match or file_size == 0:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                first, last = match.groups()
                if first:
                    start = int(first)
                    end = int(last) if last else file_size - 1
                elif last:
                    length = int(last)
                    start = max(0, file_size - length)
                    end = file_size - 1
                else:
                    start = file_size
                if start >= file_size or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                end = min(end, file_size - 1)
                status = 206
            length = end - start + 1 if file_size else 0
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            if cacheable:
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "public, max-age=86400")
            else:
                self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if download:
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(path.name)}")
            self.end_headers()
            with path.open("rb") as stream:
                stream.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
            request_path = unquote(urlsplit(self.path).path)
            query = parse_qs(urlsplit(self.path).query)
            if request_path in STATIC_FILES:
                self._send_file(ui_root / STATIC_FILES[request_path])
                return
            if request_path == "/api/health":
                self._send_json({"status": "ok", "service": "studio-viewer", "database": catalog.database_health()})
                return
            if request_path == "/api/series":
                failures = catalog.refresh_catalog(projects_root)
                rows = catalog.list_series()
                self._send_json({"items": rows, "refresh_warnings": failures})
                return
            if request_path == "/api/studio/projects":
                failures = catalog.refresh_catalog(projects_root)
                self._send_json({"items": catalog.studio_projects(), "refresh_warnings": failures})
                return
            if request_path == "/api/studio/defaults/behaviors":
                self._send_json(catalog.get_default_behaviors(projects_root))
                return
            if request_path == "/api/studio/defaults/characters":
                self._send_json(catalog.get_default_characters(projects_root))
                return
            if request_path == "/api/studio/defaults/catalog":
                self._send_json(catalog.get_defaults_catalog(projects_root))
                return
            if request_path == "/api/studio/defaults/media":
                rel_path = query.get("path", [""])[0]
                if not rel_path.startswith("defaults://"):
                    self._send_json({"error": "Only defaults:// paths are allowed"}, 400)
                    return
                media_file = catalog.resolve_studio_media("", rel_path, projects_root)
                if media_file is None:
                    self._send_json({"error": "Default media file not found"}, 404)
                    return
                self._send_file(media_file, download=False)
                return
            if request_path == "/api/studio/tts-preview":
                import tempfile
                from ...infrastructure.thai_neural_tts import ThaiNeuralSpeechSynthesizer
                text = (query.get("text", [""])[0] or "").strip()[:200]
                voice = (query.get("voice", ["female"])[0] or "female").strip()[:40]
                emotion = (query.get("emotion", ["neutral"])[0] or "neutral").strip()[:20]
                if not text:
                    self._send_json({"error": "Text is required"}, 400)
                    return
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                    tmp_path = Path(tmp.name)
                try:
                    tts = ThaiNeuralSpeechSynthesizer()
                    tts.synthesize_natural(text, voice, tmp_path, emotion=emotion)
                    self._send_file(tmp_path, download=False)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 500)
                finally:
                    tmp_path.unlink(missing_ok=True)
                return
            if request_path == "/api/studio/render-jobs":
                import os
                from ...infrastructure.postgres_catalog import DEFAULT_POSTGRES_URL
                from ...infrastructure.postgres_render_jobs import PostgresRenderJobRepository
                project_id = query.get("project", [None])[0]
                episode_id = query.get("episode", [None])[0]
                if project_id and not ID_PATTERN.fullmatch(project_id):
                    self._send_json({"error": "Invalid project ID"}, 400)
                    return
                if episode_id and not ID_PATTERN.fullmatch(episode_id):
                    self._send_json({"error": "Invalid episode ID"}, 400)
                    return
                try:
                    dsn = os.environ.get("STUDIO_DATABASE_URL", DEFAULT_POSTGRES_URL).strip()
                    jobs = PostgresRenderJobRepository(dsn).list_jobs(project_id, episode_id)
                    self._send_json({"items": jobs})
                except Exception as exc:
                    self._send_json({"error": f"Render job queue unavailable: {exc}"}, 503)
                return
            studio_parts = request_path.strip("/").split("/")
            if len(studio_parts) == 5 and studio_parts[:3] == ["api", "studio", "projects"] and studio_parts[4] == "media":
                project_id = studio_parts[3]
                if not ID_PATTERN.fullmatch(project_id):
                    self._send_json({"error": "Invalid project ID"}, 400)
                    return
                rel_path = query.get("path", [""])[0]
                media_file = catalog.resolve_studio_media(project_id, rel_path, projects_root)
                if media_file is None:
                    self._send_json({"error": "Media file not found or forbidden"}, 404)
                    return
                self._send_file(media_file, download=False)
                return
            if len(studio_parts) in (4, 5) and studio_parts[:3] == ["api", "studio", "projects"]:
                project_id = studio_parts[3]
                if not ID_PATTERN.fullmatch(project_id):
                    self._send_json({"error": "Invalid project ID"}, 400)
                    return
                area = studio_parts[4] if len(studio_parts) == 5 else "overview"
                if area not in {"overview", "story", "audio", "models", "scenes", "timeline", "director-audit", "compiled-ir"}:
                    self._send_json({"error": "Unknown Studio section"}, 404)
                    return
                episode_id = query.get("episode", [None])[0]
                if episode_id is not None and not ID_PATTERN.fullmatch(episode_id):
                    self._send_json({"error": "Invalid episode ID"}, 400)
                    return
                if area == "director-audit":
                    audit = catalog.director_audit(project_id, episode_id)
                    if audit is None:
                        self._send_json({"error": "Project or episode not found"}, 404)
                        return
                    self._send_json(audit)
                    return
                if area == "compiled-ir":
                    ir = catalog.compiled_ir(project_id, episode_id)
                    if ir is None:
                        self._send_json({"error": "Project or episode not found"}, 404)
                        return
                    self._send_json(ir)
                    return
                result = catalog.studio_area(project_id, area, episode_id)
                if result is None:
                    self._send_json({"error": "Project or episode not found"}, 404)
                    return
                self._send_json(result)
                return
            parts = request_path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "series" and parts[3] == "episodes":
                series_id = parts[2]
                if not ID_PATTERN.fullmatch(series_id):
                    self._send_json({"error": "Invalid series ID"}, 400)
                    return
                if not any(item["series_id"] == series_id for item in catalog.list_series()):
                    self._send_json({"error": "Series not found"}, 404)
                    return
                episodes = catalog.list_episodes(series_id)
                for episode in episodes:
                    episode["duration_seconds"] = episode["duration_frames"] / episode["fps"]
                    episode["downloads"] = [
                        {key: value for key, value in item.items() if key != "download_path"}
                        for item in catalog.list_downloads(series_id, episode["episode_id"])
                    ]
                self._send_json({"items": episodes})
                return
            if len(parts) == 6 and parts[:2] == ["api", "series"] and parts[3] == "episodes" and parts[5] == "downloads":
                series_id, episode_id = parts[2], parts[4]
                if not ID_PATTERN.fullmatch(series_id) or not ID_PATTERN.fullmatch(episode_id):
                    self._send_json({"error": "Invalid ID"}, 400)
                    return
                if catalog.get_episode(series_id, episode_id) is None:
                    self._send_json({"error": "Episode not found"}, 404)
                    return
                items = [{k: v for k, v in item.items() if k != "download_path"}
                         for item in catalog.list_downloads(series_id, episode_id)]
                self._send_json({"items": items})
                return
            if len(parts) == 6 and parts[0] == "media" and parts[1] == "series" and parts[3] == "episodes" and parts[5].startswith("artifact-"):
                series_id, episode_id = parts[2], parts[4]
                artifact_id = parts[5][len("artifact-"):]
                if not all(ID_PATTERN.fullmatch(value) for value in (series_id, episode_id, artifact_id)):
                    self._send_json({"error": "Invalid media ID"}, 400)
                    return
                media = catalog.resolve_download(series_id, episode_id, artifact_id)
                if media is None:
                    self._send_json({"error": "Video not found"}, 404)
                    return
                self._send_file(media, download=False)
                return
            if len(parts) == 6 and parts[0] == "download" and parts[1] == "series" and parts[3] == "episodes" and parts[5].startswith("artifact-"):
                series_id, episode_id = parts[2], parts[4]
                artifact_id = parts[5][len("artifact-"):]
                if not all(ID_PATTERN.fullmatch(value) for value in (series_id, episode_id, artifact_id)):
                    self._send_json({"error": "Invalid download ID"}, 400)
                    return
                artifact = catalog.resolve_download(series_id, episode_id, artifact_id)
                if artifact is None:
                    self._send_json({"error": "Video not found"}, 404)
                    return
                self._send_file(artifact, download=True)
                return
            self._send_json({"error": "Not found"}, 404)

        def do_POST(self) -> None:  # noqa: N802 - stdlib handler API
            import os
            from ...infrastructure.postgres_catalog import DEFAULT_POSTGRES_URL
            from ...infrastructure.postgres_render_jobs import PostgresRenderJobRepository, VALID_JOB_TYPES
            request_path = unquote(urlsplit(self.path).path)
            parts = request_path.strip("/").split("/")
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 65536:
                self._send_json({"error": "Request body too large"}, 413)
                return
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json({"error": "Invalid JSON body"}, 400)
                return
            dsn = os.environ.get("STUDIO_DATABASE_URL", DEFAULT_POSTGRES_URL).strip()
            if request_path == "/api/studio/render-jobs":
                project_id = str(body.get("project_id", ""))
                episode_id = str(body.get("episode_id", ""))
                job_type = str(body.get("job_type", ""))
                scene_id = body.get("scene_id")
                if not ID_PATTERN.fullmatch(project_id) or not ID_PATTERN.fullmatch(episode_id):
                    self._send_json({"error": "Invalid project_id or episode_id"}, 400)
                    return
                if job_type not in VALID_JOB_TYPES:
                    self._send_json({"error": f"Invalid job_type. Allowed: {sorted(VALID_JOB_TYPES)}"}, 400)
                    return
                if scene_id is not None and not ID_PATTERN.fullmatch(str(scene_id)):
                    self._send_json({"error": "Invalid scene_id"}, 400)
                    return
                ep = catalog.get_episode(project_id, episode_id)
                if ep is None:
                    self._send_json({"error": "Episode not found"}, 404)
                    return
                try:
                    job = PostgresRenderJobRepository(dsn).enqueue_job(
                        project_id, episode_id, job_type,
                        scene_id=str(scene_id) if scene_id else None,
                        total_frames=int(ep.get("duration_frames", 0)),
                    )
                    self._send_json(job, 201)
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 500)
                return
            if len(parts) == 5 and parts[:3] == ["api", "studio", "render-jobs"] and parts[4] == "cancel":
                job_id = parts[3]
                if not ID_PATTERN.fullmatch(job_id):
                    self._send_json({"error": "Invalid job ID"}, 400)
                    return
                canceled = PostgresRenderJobRepository(dsn).cancel_job(job_id)
                if canceled is None:
                    self._send_json({"error": "Job not found or already finished"}, 404)
                    return
                self._send_json(canceled)
                return
            self._send_json({"error": "Not found"}, 404)

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[viewer] {self.address_string()} - {fmt % args}")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local Studio read-only viewer")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: localhost only)")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    projects, _, catalog, _ = build_services(root)
    warnings = catalog.refresh_catalog(root / "projects")
    for warning in warnings:
        print(f"[catalog warning] {warning}")
    ui_root = root / "ui"
    server = ThreadingHTTPServer((args.host, args.port), make_handler(catalog, root / "projects", ui_root))
    print(f"Studio Viewer running at http://{args.host}:{args.port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Studio Viewer...")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
