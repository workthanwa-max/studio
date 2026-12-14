"""Pure-domain Unified Scene/Shot IR compiler shared by Three.js Preview and Blender Render."""

from __future__ import annotations

from typing import Any

from .behavior_engine import CharacterIntent, resolve_motion_directive
from .models import EpisodeProject
from .render_rules import scene_input_hash

CAMERA_GRAMMAR: dict[str, dict[str, Any]] = {
    "wide_establishing": {"fov": 40.0, "lens_mm": 35.0, "fstop": 5.6, "roll_deg": 0.0, "pos": [-0.35, 2.15, 5.4], "target": [0.0, 1.05, 0.0]},
    "imax_wide": {"fov": 44.0, "lens_mm": 28.0, "fstop": 8.0, "roll_deg": 0.0, "pos": [-0.45, 2.25, 6.0], "target": [0.0, 1.05, 0.0]},
    "over_the_shoulder": {"fov": 34.0, "lens_mm": 52.0, "fstop": 2.8, "roll_deg": 0.0, "pos": [0.55, 1.50, 2.55], "target": [0.0, 1.30, 0.0]},
    "close_up_prop": {"fov": 28.0, "lens_mm": 75.0, "fstop": 2.0, "roll_deg": 0.0, "pos": [0.36, 1.52, 2.20], "target": [0.34, 1.18, 0.68]},
    "close_up": {"fov": 28.0, "lens_mm": 75.0, "fstop": 2.0, "roll_deg": 0.0, "pos": [0.36, 1.52, 2.20], "target": [0.0, 1.44, 0.0]},
    "dramatic_low_angle": {"fov": 36.0, "lens_mm": 40.0, "fstop": 4.0, "roll_deg": -2.5, "pos": [-0.30, 0.80, 2.35], "target": [0.0, 1.32, 0.0]},
    "low_angle": {"fov": 36.0, "lens_mm": 40.0, "fstop": 4.0, "roll_deg": -2.0, "pos": [-0.30, 0.80, 2.35], "target": [0.0, 1.32, 0.0]},
    "dutch_tension": {"fov": 34.0, "lens_mm": 45.0, "fstop": 2.8, "roll_deg": 6.5, "pos": [0.45, 1.36, 2.45], "target": [0.0, 1.32, 0.0]},
    "handheld_chase": {"fov": 38.0, "lens_mm": 35.0, "fstop": 2.8, "roll_deg": 2.0, "pos": [-0.25, 1.42, 2.50], "target": [0.0, 1.28, 0.0]},
    "medium_shot": {"fov": 38.0, "lens_mm": 42.0, "fstop": 4.0, "roll_deg": 0.0, "pos": [0.22, 1.38, 3.00], "target": [0.0, 1.20, 0.0]},
}


def compile_episode_ir(
    project: EpisodeProject,
    lipsync_tracks: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Compile story, timeline, and scene specs into one deterministic Scene/Shot IR."""
    timeline = project.timeline
    fps = max(1, int(timeline.get("fps", 30)))
    resolution = timeline.get("resolution", {"width": 1920, "height": 1080})
    story_scenes = {s["scene_id"]: s for s in project.story.get("scenes", [])}
    characters_by_id = {c["character_id"]: c for c in project.story.get("characters", [])}
    dialogue_by_id = {d["line_id"]: d for d in project.story.get("dialogue", [])}
    lipsync_tracks = lipsync_tracks or {}

    compiled_scenes: list[dict[str, Any]] = []
    for order, timed_scene in enumerate(timeline.get("scenes", []), 1):
        scene_id = timed_scene["scene_id"]
        story_scene = story_scenes.get(scene_id, {})
        spec = project.scene_specs.get(scene_id, {})
        start_frame = int(timed_scene["start_frame"])
        end_frame = int(timed_scene["end_frame"])

        # Multi-shot support: use authored shots[] or compile single camera block into 1 shot
        raw_shots = spec.get("shots")
        shots: list[dict[str, Any]] = []
        if isinstance(raw_shots, list) and raw_shots:
            for idx, s in enumerate(raw_shots, 1):
                preset = str(s.get("preset", "medium_shot"))
                grammar = CAMERA_GRAMMAR.get(preset, CAMERA_GRAMMAR["medium_shot"])
                shots.append({
                    "shot_id": str(s.get("shot_id") or f"{scene_id}-shot-{idx}"),
                    "preset": preset,
                    "start_frame": int(s.get("start_frame", start_frame)),
                    "end_frame": int(s.get("end_frame", end_frame)),
                    "fov": float(s.get("fov", grammar["fov"])),
                    "lens_mm": float(s.get("lens_mm", grammar["lens_mm"])),
                    "fstop": float(s.get("fstop", grammar["fstop"])),
                    "roll_deg": float(s.get("roll_deg", grammar["roll_deg"])),
                    "position": s.get("position", grammar["pos"]),
                    "target": s.get("target_pos", grammar["target"]),
                    "focus_prop": s.get("focus_prop"),
                    "motion": str(s.get("motion", "push_in")),
                })
        else:
            cam = spec.get("camera", {})
            preset = str(cam.get("preset", "medium_shot"))
            grammar = CAMERA_GRAMMAR.get(preset, CAMERA_GRAMMAR["medium_shot"])
            shots.append({
                "shot_id": f"{scene_id}-shot-1",
                "preset": preset,
                "start_frame": start_frame,
                "end_frame": end_frame,
                "fov": float(cam.get("fov", grammar["fov"])),
                "lens_mm": float(cam.get("lens_mm", grammar["lens_mm"])),
                "fstop": float(cam.get("fstop", grammar["fstop"])),
                "roll_deg": float(cam.get("roll_deg", grammar["roll_deg"])),
                "position": grammar["pos"],
                "target": grammar["target"],
                "focus_prop": cam.get("focus_prop"),
                "motion": str(cam.get("motion", "push_in")),
            })

        # Multi-segment actor tracks
        actors: list[dict[str, Any]] = []
        for blk in spec.get("blocking", []):
            char_id = str(blk.get("character_id", ""))
            char_meta = characters_by_id.get(char_id, {})
            emotion = str(blk.get("emotion", "neutral"))
            action = str(blk.get("action", "idle"))
            raw_segments = blk.get("action_segments")
            if isinstance(raw_segments, list) and raw_segments:
                segments = [
                    {
                        "action": str(seg.get("action", action)),
                        "emotion": str(seg.get("emotion", emotion)),
                        "start_frame": int(seg.get("start_frame", start_frame)),
                        "end_frame": int(seg.get("end_frame", end_frame)),
                        "blend_frames": int(seg.get("blend_frames", 6)),
                    }
                    for seg in raw_segments
                ]
            else:
                directive = resolve_motion_directive(CharacterIntent(char_id, action, emotion))  # type: ignore[arg-type]
                segments = [{
                    "action": action,
                    "clip_id": directive.clip_id,
                    "gesture_style": directive.gesture_style,
                    "emotion": emotion,
                    "start_frame": start_frame,
                    "end_frame": end_frame,
                    "blend_frames": 6,
                }]
            actors.append({
                "character_id": char_id,
                "name": char_meta.get("name", char_id),
                "asset_id": char_meta.get("asset_id", ""),
                "position": blk.get("position", [0.0, 0.0, 0.0]),
                "emotion": emotion,
                "action_segments": segments,
            })

        # Dialogue events + real WAV-driven viseme keyframes
        dialogue_events: list[dict[str, Any]] = []
        for ev in timed_scene.get("events", []):
            ev_id = str(ev.get("event_id", ""))
            line = dialogue_by_id.get(ev.get("line_id"), {})
            actor_id = str(ev.get("actor") or line.get("character_id") or "")
            ev_start = int(ev["start_frame"])
            ev_end = int(ev["end_frame"])
            dialogue_events.append({
                "event_id": ev_id,
                "line_id": str(ev.get("line_id", "")),
                "actor_id": actor_id,
                "speaker": characters_by_id.get(actor_id, {}).get("name", ""),
                "text": str(line.get("text") or ev.get("subtitle", "")),
                "subtitle": str(ev.get("subtitle") or line.get("text", "")),
                "start_frame": ev_start,
                "end_frame": ev_end,
                "start_seconds": ev_start / fps,
                "end_seconds": ev_end / fps,
                "audio_ref": str(ev.get("audio_ref") or ""),
                "viseme_keyframes": lipsync_tracks.get(ev_id, []),
            })

        compiled_scenes.append({
            "scene_id": scene_id,
            "scene_order": order,
            "title": story_scene.get("title", scene_id),
            "environment_id": story_scene.get("environment_id", ""),
            "start_frame": start_frame,
            "end_frame": end_frame,
            "start_seconds": start_frame / fps,
            "end_seconds": end_frame / fps,
            "input_hash": scene_input_hash(project, scene_id),
            "lighting": spec.get("lighting", {"preset": "studio-stage"}),
            "shots": shots,
            "actors": actors,
            "dialogue_events": dialogue_events,
            "transition_out": spec.get("transition_out", {"type": "cut", "duration_frames": 0}),
        })

    return {
        "schema_version": 2,
        "ir_format": "studio-unified-scene-ir",
        "series_id": project.series["series_id"],
        "episode_id": project.episode["episode_id"],
        "fps": fps,
        "resolution": resolution,
        "duration_frames": max((s["end_frame"] for s in compiled_scenes), default=0),
        "post_production": timeline.get("post_production", {}),
        "scenes": compiled_scenes,
    }
