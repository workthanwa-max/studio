"""Pure project validation rules; no filesystem, database, or framework access."""

from typing import Any

from .errors import ContractError
from .models import EpisodeProject


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def validate_project(project: EpisodeProject) -> None:
    series, episode, story, timeline, assets = (project.series, project.episode, project.story,
                                                 project.timeline, project.assets)
    for name, document in (("series", series), ("episode", episode), ("story_spec", story), ("timeline", timeline)):
        _require(document.get("schema_version") == 1, f"{name}.schema_version must be 1")
    _require(episode.get("series_id") == series.get("series_id"), "episode.series_id does not match series.json")
    _require(story.get("episode_id") == episode.get("episode_id"), "story_spec.episode_id does not match episode.json")
    _require(timeline.get("episode_id") == episode.get("episode_id"), "timeline.episode_id does not match episode.json")
    fps = timeline.get("fps")
    _require(isinstance(fps, int) and not isinstance(fps, bool) and 1 <= fps <= 120,
             "timeline.fps must be an integer from 1 to 120")

    characters = {item["character_id"] for item in story.get("characters", [])}
    environments = {item["environment_id"] for item in story.get("environments", [])}
    asset_ids = {item["asset_id"] for item in assets.get("assets", [])}
    story_scenes = {item["scene_id"]: item for item in story.get("scenes", [])}
    time_scenes = {item["scene_id"]: item for item in timeline.get("scenes", [])}
    _require(len(story_scenes) == len(story.get("scenes", [])), "story_spec has duplicate scene_id")
    _require(len(time_scenes) == len(timeline.get("scenes", [])), "timeline has duplicate scene_id")
    _require(bool(story_scenes), "episode must contain at least one scene")
    _require(set(story_scenes) == set(time_scenes), "story_spec and timeline scene IDs must match")

    dialogue_ids: set[str] = set()
    for line in story.get("dialogue", []):
        _require(line.get("character_id") in characters, f"dialogue {line.get('line_id')} references unknown character")
        line_id = line.get("line_id")
        _require(isinstance(line_id, str) and line_id not in dialogue_ids,
                 f"duplicate or invalid dialogue line_id {line_id}")
        dialogue_ids.add(line_id)

    for scene_id, scene in story_scenes.items():
        _require(scene.get("environment_id") in environments, f"{scene_id} references unknown environment")
        for character_id in scene.get("character_ids", []):
            _require(character_id in characters, f"{scene_id} references unknown character {character_id}")
        timed = time_scenes[scene_id]
        spec = project.scene_specs.get(scene_id)
        _require(spec is not None, f"Missing scene spec for {scene_id}")
        _require(spec.get("scene_id") == scene_id, f"scene file ID mismatch for {scene_id}")
        _require(spec.get("schema_version") == 1, f"{scene_id}.schema_version must be 1")
        for asset_id in spec.get("asset_ids", []):
            _require(asset_id in asset_ids, f"{scene_id} references unknown asset {asset_id}")
        start, end = timed.get("start_frame"), timed.get("end_frame")
        _require(isinstance(start, int) and isinstance(end, int) and start >= 0 and end > start,
                 f"{scene_id} must have integer start_frame >= 0 and end_frame > start_frame")
        for event in timed.get("events", []):
            a, b = event.get("start_frame"), event.get("end_frame")
            _require(isinstance(a, int) and isinstance(b, int) and start <= a < b <= end,
                     f"{scene_id} event {event.get('event_id')} has invalid frame range")
            if event.get("line_id"):
                _require(event["line_id"] in dialogue_ids, f"{scene_id} references unknown dialogue {event['line_id']}")
        if scene.get("asset_ids"):
            for asset_id in scene["asset_ids"]:
                _require(asset_id in asset_ids, f"{scene_id} references unknown asset {asset_id}")
