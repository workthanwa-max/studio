"""CLI controller: parse/validate command input, invoke use cases, format output."""

import argparse
import sys
from pathlib import Path

from ...bootstrap import build_services
from ...domain.errors import StudioError


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and plan incremental Studio renders.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "plan", "catalog"):
        sub = commands.add_parser(command)
        sub.add_argument("episode_dir", type=Path)
    record = commands.add_parser("record-render")
    record.add_argument("episode_dir", type=Path)
    record.add_argument("scene_id")
    record.add_argument("artifact", type=Path)
    npr_shot = commands.add_parser("npr-shot", help="Render the isolated 3D NPR test shot")
    npr_shot.add_argument("shot_spec", type=Path)
    npr_shot.add_argument("--manifest", type=Path, help="Defaults to asset-manifest.json beside the shot spec")
    npr_shot.add_argument("--series-root", type=Path, help="Defaults to the parent series directory")
    npr_shot.add_argument("--output", type=Path, help="Defaults to render-tests/<shot>/build/<shot-id>.mp4")
    render = commands.add_parser("render-episode", help="Render changed scene MP4s and assemble the final episode")
    render.add_argument("episode_dir", type=Path)
    render.add_argument("--force", action="store_true", help="Render every scene, including reusable scenes")
    movie = commands.add_parser("movie", help="Manage the hard-gated episode lifecycle")
    movie_commands = movie.add_subparsers(dest="movie_command", required=True)
    init = movie_commands.add_parser("init", help="Create project_state.json for an episode")
    init.add_argument("episode_dir", type=Path)
    for name in ("status", "check-drift", "next"):
        sub = movie_commands.add_parser(name)
        sub.add_argument("episode_dir", type=Path)
    verify = movie_commands.add_parser("verify", help="Run deterministic hard gates for one stage")
    verify.add_argument("episode_dir", type=Path)
    verify.add_argument("--stage", type=int, choices=range(6), required=True)
    approve = movie_commands.add_parser("approve", help="Record a human approval checkpoint")
    approve.add_argument("episode_dir", type=Path)
    approve.add_argument("--stage", type=int, choices=(0, 4), required=True)
    rollback = movie_commands.add_parser("rollback", help="Invalidate a stage and everything downstream")
    rollback.add_argument("episode_dir", type=Path)
    rollback.add_argument("--to", type=int, choices=range(6), required=True)
    preview = movie_commands.add_parser("preview", help="Render first/middle/last keyframes without video")
    preview.add_argument("episode_dir", type=Path)
    preview.add_argument("--scene", help="Render keyframes for one scene")
    mux = movie_commands.add_parser("mux", help="Mix timeline audio, mux final MP4, and write QA report")
    mux.add_argument("episode_dir", type=Path)
    movie_render = movie_commands.add_parser("render", help="Render approved scenes to isolated MP4 files")
    movie_render.add_argument("episode_dir", type=Path)
    movie_render.add_argument("--scene", action="append", dest="scene_ids", help="Repeat to render a subset; omit for every scene")
    asset_review = movie_commands.add_parser("asset-review-template", help="Write a hash-bound VLM template for asset thumbnails")
    asset_review.add_argument("episode_dir", type=Path)
    audio = movie_commands.add_parser("audio", help="Generate local Thai dialogue WAVs and update audio_ref values")
    audio.add_argument("episode_dir", type=Path)
    audio.add_argument("--force", action="store_true", help="Regenerate existing dialogue WAVs")
    char_cmd = commands.add_parser("character", help="Manage immutable base VRMs and isolated story characters")
    char_sub = char_cmd.add_subparsers(dest="character_command", required=True)
    char_sub.add_parser("list-bases", help="List bare base VRM templates and verify SHA-256 integrity")
    char_create = char_sub.add_parser("create", help="Clone a bare base VRM into a story's isolated character folder")
    char_create.add_argument("series_dir", type=Path)
    char_create.add_argument("character_id")
    char_create.add_argument("--base", default="realistic-asian-female", help="Base VRM ID from library/defaults/manifest.json")
    char_create.add_argument("--name", default="", help="Display name for the story character")
    char_create.add_argument("--role", default="supporting", help="Character role in the story")
    char_create.add_argument("--appearance", default="thai-modern-casual", help="Thai appearance preset ID")
    char_create.add_argument("--voice", default="", help="Voice profile ID from library/defaults/voices/profiles.json")
    worker_cmd = commands.add_parser("worker", help="Run background PostgreSQL render job worker")
    worker_cmd.add_argument("--once", action="store_true", help="Process at most one queued job and exit")
    args = parser.parse_args()
    projects, production, catalog, workflow = build_services()
    try:
        if args.command == "validate":
            project = projects.get_episode(args.episode_dir)
            print(f"Valid: {project.episode['episode_id']} ({len(project.story['scenes'])} scenes)")
        elif args.command == "plan":
            plan = production.create_render_plan(args.episode_dir)
            for scene in plan.scenes:
                print(f"{scene.action:6} {scene.scene_id}")
            print(f"Wrote {args.episode_dir / 'build' / 'render-plan.json'}")
        elif args.command == "catalog":
            print(f"Updated catalog: {catalog.index_episode(args.episode_dir)}")
        elif args.command == "record-render":
            workflow.require_render_approved(args.episode_dir)
            production.record_render(args.episode_dir, args.scene_id, args.artifact)
            print(f"Recorded successful render: {args.scene_id}")
        elif args.command == "npr-shot":
            import json
            shot_spec = args.shot_spec.resolve()
            manifest = (args.manifest or shot_spec.with_name("asset-manifest.json")).resolve()
            series_root = args.series_root.resolve() if args.series_root else shot_spec.parents[2]
            shot_data = json.loads(shot_spec.read_text(encoding="utf-8"))
            output = args.output or shot_spec.parent / "build" / f"{shot_data['shot_id']}.mp4"
            print(f"Rendered NPR shot: {production.render_test_shot(shot_spec, manifest, series_root, output)}")
            return 0
        elif args.command == "render-episode":
            workflow.require_render_approved(args.episode_dir)
            scene_paths, final_path = production.render_episode(args.episode_dir, force=args.force)
            for path in scene_paths:
                print(f"Rendered/using scene: {path}")
            print(f"Assembled episode: {final_path}")
        elif args.command == "movie":
            if args.movie_command == "init":
                state = workflow.initialize(args.episode_dir)
            elif args.movie_command == "status":
                state = workflow.status(args.episode_dir)
            elif args.movie_command == "check-drift":
                state = workflow.check_drift(args.episode_dir)
            elif args.movie_command == "next":
                state = workflow.next(args.episode_dir)
            elif args.movie_command == "verify":
                state = workflow.verify(args.episode_dir, args.stage)
            elif args.movie_command == "approve":
                state = workflow.approve(args.episode_dir, args.stage)
            elif args.movie_command == "rollback":
                state = workflow.rollback(args.episode_dir, args.to)
            elif args.movie_command == "preview":
                for path in workflow.create_previews(args.episode_dir, args.scene):
                    print(path)
                return 0
            elif args.movie_command == "mux":
                state = workflow.mux(args.episode_dir)
            elif args.movie_command == "asset-review-template":
                print(workflow.create_asset_review_template(args.episode_dir))
                return 0
            elif args.movie_command == "audio":
                for path in workflow.generate_audio(args.episode_dir, force=args.force):
                    print(path)
                return 0
            elif args.movie_command == "render":
                workflow.require_render_approved(args.episode_dir)
                project = projects.get_episode(args.episode_dir)
                scene_ids = args.scene_ids or [item["scene_id"] for item in project.timeline["scenes"]]
                for path in production.render_scenes(args.episode_dir, scene_ids):
                    print(f"Rendered scene: {path}")
                return 0
            else:
                raise StudioError(f"Unknown movie command: {args.movie_command}")
            import json
            print(json.dumps(state, ensure_ascii=False, indent=2))
        elif args.command == "character":
            import json
            from ...modules.projects.character_factory import create_story_character, list_base_vrms
            defaults_root = Path.cwd().resolve() / "library" / "defaults"
            if args.character_command == "list-bases":
                print(json.dumps(list_base_vrms(defaults_root), ensure_ascii=False, indent=2))
            elif args.character_command == "create":
                result = create_story_character(
                    args.series_dir, args.character_id, defaults_root,
                    base_id=args.base, name=args.name, role=args.role,
                    appearance_preset=args.appearance, voice_profile=args.voice,
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "worker":
            import os
            from ...infrastructure.postgres_catalog import DEFAULT_POSTGRES_URL
            from ...infrastructure.postgres_render_jobs import PostgresRenderJobRepository
            from ...modules.production.worker import RenderWorker
            dsn = os.environ.get("STUDIO_DATABASE_URL", DEFAULT_POSTGRES_URL).strip()
            worker = RenderWorker(Path.cwd() / "projects", PostgresRenderJobRepository(dsn), production, workflow)
            if args.once:
                processed = worker.process_one()
                print("Processed 1 job" if processed else "No queued jobs")
            else:
                print("Render worker polling PostgreSQL render_jobs...")
                worker.run_forever()
    except (StudioError, OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0
