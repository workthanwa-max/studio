"""Pure render identity rules, independent of storage and rendering engines."""

import hashlib
import json
from typing import Any

from .models import EpisodeProject


def scene_input_hash(project: EpisodeProject, scene_id: str) -> str:
    story_scene = next(item for item in project.story["scenes"] if item["scene_id"] == scene_id)
    timed_scene = next(item for item in project.timeline["scenes"] if item["scene_id"] == scene_id)
    scene_spec = project.scene_specs[scene_id]
    assets = {item["asset_id"]: item for item in project.assets["assets"]}
    refs = set(scene_spec.get("asset_ids", [])) | set(story_scene.get("asset_ids", []))
    refs.update(item["asset_id"] for item in project.story.get("environments", [])
                if item["environment_id"] == story_scene["environment_id"])
    refs.update(item["asset_id"] for item in project.story.get("characters", [])
                if item["character_id"] in story_scene.get("character_ids", []))
    payload: dict[str, Any] = {
        "fps": project.timeline["fps"], "resolution": project.timeline["resolution"],
        "episode": project.episode, "scene": story_scene, "timing": timed_scene,
        "scene_spec": scene_spec, "assets": [assets[asset_id] for asset_id in sorted(refs)],
        "asset_source_hashes": {asset_id: project.asset_hashes.get(asset_id, "missing") for asset_id in sorted(refs)},
        "scene_code_hash": project.scene_code_hashes.get(scene_id, "missing"),
        "renderer_hash": project.renderer_hash,
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
