"""Blender background entry point for one 3D anime-NPR shot or episode scene.

Run only through Blender's bundled Python, for example:
  blender --background --factory-startup --python scene_loader.py -- --shot-spec ...
"""

from __future__ import annotations

import argparse
import addon_utils
import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Matrix, Vector

try:
    from .shot_presets import LEGACY_PRESETS, PRESETS
except ImportError:  # Blender executes a file path, not an importable package.
    _HERE = Path(__file__).resolve().parent
    if str(_HERE) not in sys.path:
        sys.path.insert(0, str(_HERE))
    from shot_presets import LEGACY_PRESETS, PRESETS


HUMANOID_KEYS = (
    "hips", "spine", "chest", "upper_chest", "neck", "head",
    "left_shoulder", "left_upper_arm", "left_lower_arm", "left_hand",
    "right_shoulder", "right_upper_arm", "right_lower_arm", "right_hand",
    "left_upper_leg", "left_lower_leg", "left_foot", "left_toes",
    "right_upper_leg", "right_lower_leg", "right_foot", "right_toes",
)
MOTION_BONES = {
    "hips": "Hips", "spine": "Spine", "chest": "Spine1", "upper_chest": "Spine2",
    "neck": "Neck", "head": "Head", "left_shoulder": "LeftShoulder",
    "left_upper_arm": "LeftArm", "left_lower_arm": "LeftForeArm", "left_hand": "LeftHand",
    "right_shoulder": "RightShoulder", "right_upper_arm": "RightArm",
    "right_lower_arm": "RightForeArm", "right_hand": "RightHand",
    "left_upper_leg": "LeftUpLeg", "left_lower_leg": "LeftLeg", "left_foot": "LeftFoot",
    "left_toes": "LeftToeBase", "right_upper_leg": "RightUpLeg", "right_lower_leg": "RightLeg",
    "right_foot": "RightFoot", "right_toes": "RightToeBase",
}
KINEMIQ_BONES = {
    "hips": "pelvis", "spine": "spine_01", "chest": "spine_02", "upper_chest": "spine_03",
    "neck": "neck_01", "head": "Head", "left_shoulder": "clavicle_l",
    "left_upper_arm": "upperarm_l", "left_lower_arm": "lowerarm_l", "left_hand": "hand_l",
    "right_shoulder": "clavicle_r", "right_upper_arm": "upperarm_r",
    "right_lower_arm": "lowerarm_r", "right_hand": "hand_r",
    "left_upper_leg": "thigh_l", "left_lower_leg": "calf_l", "left_foot": "foot_l",
    "right_upper_leg": "thigh_r", "right_lower_leg": "calf_r", "right_foot": "foot_r",
}


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Cannot read JSON input {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError(f"Expected a JSON object in {path}")
    return value


STUDIO_DEFAULTS_ROOT = Path(__file__).resolve().parents[4] / "library" / "defaults"


def _inside(root: Path, relative: str) -> Path:
    if relative.startswith("defaults://"):
        rel = relative[len("defaults://"):]
        target = (STUDIO_DEFAULTS_ROOT / rel).resolve()
        if not target.is_relative_to(STUDIO_DEFAULTS_ROOT.resolve()):
            raise RuntimeError(f"Default asset path escapes library/defaults: {relative}")
        if not target.is_file():
            raise RuntimeError(f"Required default 3D asset is missing: {target}")
        return target
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()):
        raise RuntimeError(f"Asset path escapes the series directory: {relative}")
    if not target.is_file():
        raise RuntimeError(f"Required 3D asset is missing: {target}")
    return target


def _episode_shot(episode_dir: Path, scene_id: str) -> tuple[dict[str, Any], dict[str, Any], Path]:
    episode_dir = episode_dir.resolve()
    series_root = episode_dir.parent.parent.resolve()
    assets = _read_json(series_root / "assets" / "manifest.json")
    story = _read_json(episode_dir / "story_spec.json")
    timeline = _read_json(episode_dir / "timeline.json")
    scene = _read_json(episode_dir / "scenes" / f"{scene_id}.json")
    story_scene = next((item for item in story.get("scenes", []) if item.get("scene_id") == scene_id), None)
    timed_scene = next((item for item in timeline.get("scenes", []) if item.get("scene_id") == scene_id), None)
    if story_scene is None or timed_scene is None:
        raise RuntimeError(f"Unknown scene ID: {scene_id}")
    characters = {item["character_id"]: item for item in story.get("characters", [])}
    environments = {item["environment_id"]: item for item in story.get("environments", [])}
    env = environments.get(story_scene.get("environment_id"), {})
    character_asset_ids = {item["character_id"]: item["asset_id"] for item in story.get("characters", [])}
    asset_entries = {item["asset_id"]: item for item in assets.get("assets", [])}
    dialogue_events = [
        {
            "event_id": ev.get("event_id"),
            "actor": ev.get("actor"),
            "line_id": ev.get("line_id"),
            "start_frame": int(ev.get("start_frame", timed_scene["start_frame"])),
            "end_frame": int(ev.get("end_frame", timed_scene["end_frame"])),
            "text": str(ev.get("subtitle", "")),
        }
        for ev in timed_scene.get("events", [])
        if ev.get("line_id")
    ]
    actors = []
    for actor in scene.get("blocking", []):
        character_id = actor.get("character_id", "")
        if actor.get("action") == "voiceover" or character_id not in characters:
            continue
        asset_id = character_asset_ids.get(character_id)
        if asset_id not in asset_entries:
            raise RuntimeError(f"No registered 3D asset for character {character_id}")
        action = str(actor.get("action", "")).lower()
        if any(word in action for word in ("walk", "board", "step", "approach")):
            clip_id = "walk"
        elif any(word in action for word in ("inspect", "ticket", "hold", "show", "watch", "check")):
            clip_id = "hold_ticket"
        elif any(word in action for word in ("talk", "speak", "explain", "ask", "announce")):
            clip_id = "talk_gesture"
        elif any(word in action for word in ("look", "search", "turn", "scan")):
            clip_id = "look_around"
        else:
            clip_id = "idle"
        asset = asset_entries[asset_id]
        actors.append({"character_id": character_id, "asset_id": asset_id,
                       "position": actor.get("position", [0, 0, 0]),
                       "emotion": str(actor.get("emotion", "neutral")).lower(),
                       "action": action,
                       "animation_segments": [{"clip_id": clip_id,
                           "frame_start": timed_scene["start_frame"] + 1,
                           "frame_end": timed_scene["end_frame"]}]})
    if not actors:
        raise RuntimeError(f"Scene {scene_id} has no visible character to load")
    old_camera = scene.get("camera", {})
    preset = LEGACY_PRESETS.get(old_camera.get("preset"), old_camera.get("preset", "medium_shot"))
    focus_prop = old_camera.get("focus_prop") or scene.get("focus_prop")
    if not focus_prop:
        joined_text = " ".join(ev["text"] for ev in dialogue_events)
        if "ตั๋ว" in joined_text and "prop-blue-ticket" in scene.get("asset_ids", []):
            focus_prop = "prop-blue-ticket"
        elif "นาฬิกา" in joined_text and "prop-pocket-watch" in scene.get("asset_ids", []):
            focus_prop = "prop-pocket-watch"

    # Speaker-locked camera: prefer the active speaker if present in blocking
    visible_ids = {a["character_id"] for a in actors}
    speaker_id = next((ev["actor"] for ev in dialogue_events if ev.get("actor") in visible_ids), None)
    target_char_id = speaker_id or old_camera.get("target") or actors[0]["character_id"]
    focus_actor = next((a for a in actors if a["character_id"] == target_char_id), actors[0])
    focus_pos = Vector(focus_actor["position"])
    # Face direction: VRM1/0 character faces -Y (toward camera at -Y)
    if preset == "close_up_prop" and focus_prop:
        prop_target = (focus_pos.x + 0.16, focus_pos.y - 0.34, 1.05)
        camera_preset = {"position": (prop_target[0] + 0.14, prop_target[1] - 2.35, 1.80),
                         "target": (prop_target[0], prop_target[1], prop_target[2] + 0.35),
                         "lens_mm": 50.0, "focus_prop": focus_prop}
    elif preset == "close_up":
        # Give the full head and shoulders safe frame margins on narrow shots.
        camera_preset = {"position": (focus_pos.x + 0.18, focus_pos.y - 2.05, 1.60),
                         "target": (focus_pos.x, focus_pos.y, 1.53), "lens_mm": 52.0}
    elif preset == "low_angle":
        # Preserve the low perspective while leaving safe clearance above the
        # conductor's cap and below the frame for the full uniform silhouette.
        camera_preset = {"position": (focus_pos.x - 0.35, focus_pos.y - 3.2, 0.95),
                         "target": (focus_pos.x, focus_pos.y, 1.40), "lens_mm": 42.0}
    elif preset == "over_the_shoulder":
        camera_preset = {"position": (focus_pos.x + 0.55, focus_pos.y - 2.6, 1.55),
                         "target": (focus_pos.x, focus_pos.y, 1.35), "lens_mm": 50.0}
    elif preset == "wide_establishing":
        camera_preset = {"position": (focus_pos.x - 0.4, focus_pos.y - 6.2, 2.25),
                         "target": (focus_pos.x, focus_pos.y + 0.3, 1.15), "lens_mm": 32.0}
    else:  # medium_shot
        camera_preset = {"position": (focus_pos.x + 0.25, focus_pos.y - 3.1, 1.42),
                         "target": (focus_pos.x, focus_pos.y, 1.25), "lens_mm": 45.0}
    camera_preset["motion"] = old_camera.get("motion", "pan_right" if preset == "wide_establishing" else "push_in")
    if focus_prop:
        camera_preset["focus_prop"] = focus_prop
    frame_start = timed_scene["start_frame"] + 1
    shot = {
        "schema_version": 1, "shot_id": scene_id, "fps": timeline["fps"],
        "resolution": timeline["resolution"], "frame_start": frame_start,
        "dialogue_events": dialogue_events,
        "frame_end": timed_scene["end_frame"],
        "asset_ids": list(dict.fromkeys([actor["asset_id"] for actor in actors] + scene.get("asset_ids", []))),
        "environment": env.get("asset_id", "platform-night"),
        "camera": {"preset": preset, **camera_preset},
        "lighting": {"key_color": [0.42, 0.62, 1.0], "key_energy": 1100.0,
                      "rim_color": [0.95, 0.74, 0.42] if "carriage" in env.get("asset_id", "") else [0.20, 0.65, 1.0],
                      "rim_energy": 1600.0,
                      "fill_color": [0.24, 0.28, 0.42], "fill_energy": 135.0, "fog_density": 0.015},
        "post_processing": {"bloom": 0.18, "depth_of_field": True,
                            "chromatic_aberration": 0.006, "film_grain": 0.018},
        "actors": actors, "render": {"engine": "CYCLES", "device": "OPTIX", "samples": 8,
                                       "color_management": "AgX"},
    }
    return shot, assets, series_root


def _clear_scene() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras,
                       bpy.data.lights, bpy.data.actions):
        for block in list(datablocks):
            if block.users == 0:
                datablocks.remove(block)


def _principled_color(principled: Any) -> Any:
    socket = principled.inputs.get("Base Color")
    if socket and socket.is_linked:
        return socket.links[0].from_socket
    return tuple(socket.default_value) if socket else (0.65, 0.65, 0.65, 1.0)


def _make_toon_material(material: Any) -> None:
    material.use_nodes = True
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    principled = next((node for node in nodes if node.type == "BSDF_PRINCIPLED"), None)
    output = next((node for node in nodes if node.type == "OUTPUT_MATERIAL"), None)
    if output is None:
        output = nodes.new("ShaderNodeOutputMaterial")
    color = _principled_color(principled) if principled else (0.55, 0.55, 0.60, 1.0)
    toon = nodes.new("ShaderNodeBsdfToon")
    toon.component = "DIFFUSE"
    if isinstance(color, tuple):
        toon.inputs["Color"].default_value = color
    else:
        links.new(color, toon.inputs["Color"])
    toon.inputs["Size"].default_value = 0.48
    toon.inputs["Smooth"].default_value = 0.0
    for link in list(links):
        if link.to_node == output and link.to_socket == output.inputs.get("Surface"):
            links.remove(link)
    links.new(toon.outputs["BSDF"], output.inputs["Surface"])


def _outline_material() -> Any:
    material = bpy.data.materials.new("NPR_Ink_Outline")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (0.012, 0.018, 0.035, 1.0)
    output = nodes.new("ShaderNodeOutputMaterial")
    material.node_tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    if hasattr(material, "use_backface_culling"):
        material.use_backface_culling = True
    return material


def _add_outline(obj: Any, material: Any) -> None:
    if obj.type != "MESH":
        return
    obj.data.materials.append(material)
    modifier = obj.modifiers.new("Anime_Inverted_Hull_Outline", "SOLIDIFY")
    modifier.thickness = -0.018
    modifier.offset = 1.0
    modifier.material_offset = len(obj.data.materials) - 1
    modifier.use_rim = False


def _toonize_character(objects: list[Any]) -> None:
    is_realistic_vrm = any(
        obj.type == "MESH" and any(tag in obj.name.lower() for tag in ("dds_highres", "highres", "h_l_eye", "h_r_eye"))
        for obj in objects
    )
    if is_realistic_vrm:
        # Preserve photorealistic Principled BSDF materials and avoid inverted-hull mouth artifacts on VRM 1.0
        return
    ink = _outline_material()
    for obj in objects:
        if obj.type != "MESH":
            continue
        for material in obj.data.materials:
            if material:
                _make_toon_material(material)
        name_low = obj.name.lower()
        if any(skip in name_low for skip in ("face", "eye", "lash", "brow", "mouth", "teeth")):
            continue
        _add_outline(obj, ink)


def _vrm_bone_map(armature: Any, asset: dict[str, Any]) -> dict[str, str]:
    explicit = asset.get("rig_map")
    if explicit:
        return {key: name for key, name in explicit.items() if name in armature.data.bones}
    extension = getattr(armature.data, "vrm_addon_extension", None)
    if extension is None:
        raise RuntimeError(f"{asset['asset_id']} has no VRM Humanoid metadata; provide a rig_map for GLB")
    result = {}
    is_vrm0 = getattr(extension, "is_vrm0", None)
    if callable(is_vrm0) and is_vrm0():
        import re as _re
        humanoid = getattr(getattr(extension, "vrm0", None), "humanoid", None)
        for entry in getattr(humanoid, "human_bones", []) if humanoid else []:
            raw_key = str(getattr(entry, "bone", ""))
            key = _re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw_key).lower()
            node = getattr(entry, "node", None)
            bone_name = getattr(node, "bone_name", "") if node else ""
            if key in HUMANOID_KEYS and bone_name and bone_name in armature.data.bones:
                result[key] = bone_name
    else:
        humanoid = getattr(getattr(extension, "vrm1", None), "humanoid", None)
        if humanoid is None:
            raise RuntimeError("Model has no VRM 0.x or VRM 1.0 Humanoid rig")
        human_bones = humanoid.human_bones
        for key in HUMANOID_KEYS:
            entry = getattr(human_bones, key, None)
            node = getattr(entry, "node", None) if entry else None
            bone_name = getattr(node, "bone_name", "") if node else ""
            if bone_name and bone_name in armature.data.bones:
                result[key] = bone_name
    if "hips" not in result or "head" not in result:
        raise RuntimeError(f"{asset['asset_id']} is missing required VRM Humanoid hips/head mappings")
    return result


def _find_motion_bone(armature: Any, humanoid_key: str, suffix: str, aliases: dict[str, str]) -> str | None:
    names = {bone.name for bone in armature.data.bones}
    kinemiq_name = aliases.get(humanoid_key)
    candidates = (f"mixamorig:{suffix}", f"mixamorig_{suffix}", suffix, kinemiq_name)
    for candidate in candidates:
        if candidate is None:
            continue
        if candidate in names:
            return candidate
    return None


def _import_character(asset: dict[str, Any], series_root: Path) -> Any:
    path = _inside(series_root, asset["path"])
    before = set(bpy.data.objects)
    if path.suffix.lower() == ".vrm":
        if not hasattr(bpy.ops.import_scene, "vrm"):
            try:
                addon_utils.enable("io_scene_vrm", default_set=False)
            except Exception as exc:
                raise RuntimeError("VRM Add-on for Blender is required; install io_scene_vrm in the selected Blender runtime") from exc
        if not hasattr(bpy.ops.import_scene, "vrm"):
            raise RuntimeError("VRM Add-on for Blender is installed but its import operator did not register")
        result = bpy.ops.import_scene.vrm(filepath=str(path))
    elif path.suffix.lower() == ".glb":
        result = bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        raise RuntimeError(f"Character asset must be .vrm or .glb, got: {path.name}")
    if "FINISHED" not in result:
        raise RuntimeError(f"Blender could not import character model: {path}")
    created = [obj for obj in bpy.data.objects if obj not in before]
    armature = next((obj for obj in created if obj.type == "ARMATURE"), None)
    if armature is None:
        raise RuntimeError(f"Character model has no armature: {path}")
    return armature, created


def _import_and_retarget_clip(character: Any, character_objects: list[Any], asset: dict[str, Any],
                              clip_id: str, frame_start: int, frame_end: int, series_root: Path,
                              emotion: str = "neutral") -> None:
    """Apply clean, anatomically accurate VRM Humanoid motion (idle, walk, look_at_object)
    with emotion-modulated speed, posture, breathing, weight shift, and connected joints."""
    target_bones = _vrm_bone_map(character, asset)
    target_anim = character.animation_data_create()
    prior_track_states = [(track, track.mute) for track in target_anim.nla_tracks]
    for track, _ in prior_track_states:
        track.mute = True

    baked = bpy.data.actions.new(f"NPR_{asset['asset_id']}_{clip_id}_{frame_start}")
    character.animation_data.action = baked

    ordered = sorted(
        list(target_bones.items()),
        key=lambda item: len(character.data.bones[item[1]].parent_recursive),
    )
    rests = {name: character.data.bones[name].matrix_local.copy() for _, name in ordered}
    rest_dirs = {
        name: (character.data.bones[name].tail_local - character.data.bones[name].head_local).normalized()
        for _, name in ordered
    }
    # Determine character facing sign in armature space (VRM1 faces -Y, VRM0 faces +Y)
    arm_ext = getattr(character.data, "vrm_addon_extension", None)
    is_vrm0 = bool(arm_ext and callable(getattr(arm_ext, "is_vrm0", None)) and arm_ext.is_vrm0())
    if is_vrm0:
        character.rotation_euler.z = math.pi
    bpy.context.view_layer.update()

    emo_speed = {"happy": 1.08, "sad": 0.72, "angry": 1.18, "uneasy": 0.88, "fear": 1.05, "surprised": 1.15}.get(emotion, 1.0)
    emo_head_pitch = {"happy": -0.05, "sad": 0.16, "angry": 0.06, "uneasy": 0.08, "fear": -0.04, "surprised": -0.07}.get(emotion, 0.0)
    fps = float(bpy.context.scene.render.fps or 30)
    fwd_y = 1.0 if is_vrm0 else -1.0

    # Sample every 3 frames for fast, smooth animation
    sample_frames = list(range(frame_start, frame_end + 1, 3))
    if sample_frames[-1] != frame_end:
        sample_frames.append(frame_end)

    for target_frame in sample_frames:
        t = (target_frame - frame_start) / fps
        s = t * emo_speed
        for pose_bone in character.pose.bones:
            pose_bone.matrix_basis = Matrix.Identity(4)

        posed_matrices: dict[str, Matrix] = {}
        for humanoid_key, target_name in ordered:
            target_rest = rests[target_name]
            rdir = rest_dirs[target_name]
            sx = 1.0 if rdir.x >= 0 else -1.0
            rot_world = Matrix.Identity(3)
            hip_offset = Vector((0.0, 0.0, 0.0))

            if humanoid_key == "hips":
                if clip_id == "walk":
                    hip_offset.z = abs(math.cos(s * 5.2)) * 0.025
                    rot_world = Matrix.Rotation(math.sin(s * 5.2) * 0.03, 3, "Z")
                else:
                    hip_offset.x = math.sin(t * 0.85) * 0.012
            elif humanoid_key == "spine":
                slump = 0.08 if emotion in ("sad", "uneasy") else 0.0
                rot_world = Matrix.Rotation(math.sin(t * 0.85) * 0.02, 3, "Y") @ Matrix.Rotation(slump * (-fwd_y), 3, "X")
            elif humanoid_key == "chest":
                rot_world = Matrix.Rotation(math.sin(t * 1.65) * 0.022, 3, "X")
            elif humanoid_key == "head":
                if clip_id in ("look_around", "look_at_object"):
                    yaw = math.sin(s * 1.1) * 0.18
                    pitch = emo_head_pitch + 0.08
                elif clip_id == "hold_ticket":
                    yaw = math.sin(s * 0.5) * 0.05
                    pitch = emo_head_pitch + 0.18
                elif clip_id == "talk_gesture":
                    yaw = math.sin(s * 1.3) * 0.07
                    pitch = emo_head_pitch + math.sin(s * 2.5) * 0.04
                else:
                    yaw = math.sin(s * 0.6) * 0.04
                    pitch = emo_head_pitch
                rot_world = Matrix.Rotation(yaw, 3, "Z") @ Matrix.Rotation(pitch * (-fwd_y), 3, "X")
            elif humanoid_key in ("left_upper_arm", "right_upper_arm"):
                is_left = humanoid_key.startswith("left_")
                swing = (math.sin(s * 5.2) * 0.28 * (-1 if is_left else 1)) if clip_id == "walk" else 0.0
                if clip_id == "hold_ticket" and not is_left:
                    desired = Vector((sx * 0.14, fwd_y * 0.36, -0.88)).normalized()
                elif clip_id == "talk_gesture":
                    gesture = math.sin(s * 2.4 + (0.0 if is_left else 1.4)) * 0.08
                    desired = Vector((sx * 0.22, fwd_y * (0.14 + gesture), -0.94)).normalized()
                else:
                    desired = Vector((sx * 0.24, fwd_y * (0.06 + swing), -0.96)).normalized()
                rot_world = rdir.rotation_difference(desired).to_matrix()
            elif humanoid_key in ("left_lower_arm", "right_lower_arm"):
                is_left = humanoid_key.startswith("left_")
                if clip_id == "hold_ticket" and not is_left:
                    # Hold ticket/watch naturally at chest/waist level (Z <= -0.18, never raised above shoulder)
                    desired = Vector((sx * 0.04, fwd_y * 0.94, -0.22)).normalized()
                elif clip_id == "talk_gesture" and not is_left:
                    gest = math.sin(s * 2.6) * 0.14
                    desired = Vector((sx * 0.08, fwd_y * (0.62 + gest), -0.72)).normalized()
                elif clip_id == "talk_gesture" and is_left:
                    desired = Vector((sx * 0.10, fwd_y * 0.35, -0.92)).normalized()
                else:
                    desired = Vector((sx * 0.12, fwd_y * 0.20, -0.97)).normalized()
                rot_world = rdir.rotation_difference(desired).to_matrix()
            elif humanoid_key in ("left_hand", "right_hand"):
                if clip_id == "hold_ticket" and humanoid_key == "right_hand":
                    desired = Vector((sx * 0.04, fwd_y * 0.96, -0.10)).normalized()
                else:
                    desired = Vector((sx * 0.08, fwd_y * 0.18, -0.98)).normalized()
                rot_world = rdir.rotation_difference(desired).to_matrix()
            elif humanoid_key == "left_upper_leg":
                if clip_id == "walk":
                    rot_world = Matrix.Rotation(-math.sin(s * 5.2) * 0.36 * (-fwd_y), 3, "X")
            elif humanoid_key == "right_upper_leg":
                if clip_id == "walk":
                    rot_world = Matrix.Rotation(math.sin(s * 5.2) * 0.36 * (-fwd_y), 3, "X")
            elif humanoid_key == "left_lower_leg":
                if clip_id == "walk":
                    knee = max(0.0, math.sin(s * 5.2) * 0.48)
                    rot_world = Matrix.Rotation(knee * (-fwd_y), 3, "X")
            elif humanoid_key == "right_lower_leg":
                if clip_id == "walk":
                    knee = max(0.0, -math.sin(s * 5.2) * 0.48)
                    rot_world = Matrix.Rotation(knee * (-fwd_y), 3, "X")

            target_world_rot = rot_world @ target_rest.to_3x3()
            target_matrix = target_world_rot.to_4x4()
            target_pose_bone = character.pose.bones[target_name]
            if target_pose_bone.parent is not None:
                parent_name = target_pose_bone.parent.name
                parent_rest = character.data.bones[parent_name].matrix_local
                parent_posed = posed_matrices.get(parent_name, parent_rest)
                local_offset = (parent_rest.inverted_safe() @ target_rest).translation
                target_matrix.translation = parent_posed @ local_offset
            else:
                target_matrix.translation = target_rest.translation.copy()
            if humanoid_key == "hips":
                target_matrix.translation += hip_offset

            posed_matrices[target_name] = target_matrix
            target_pose_bone.matrix = target_matrix

        bpy.context.view_layer.update()
        for _, target_name in ordered:
            pose_bone = character.pose.bones[target_name]
            pose_bone.keyframe_insert(data_path="location", frame=target_frame, group=target_name)
            pose_bone.keyframe_insert(data_path="rotation_quaternion", frame=target_frame, group=target_name)

    # Keep baked action active directly on animation_data so Blender 4.5 evaluates all pose keyframes reliably
    character.animation_data.action = baked
    for other, was_muted in prior_track_states:
        other.mute = was_muted
    bpy.context.scene.frame_set(frame_start)


def _ground_character_to_floor(character: Any, asset: dict[str, Any],
                               frame_start: int, frame_end: int, floor_z: float = 0.0) -> None:
    """Adjust character root Z so the lowest foot bone rests cleanly on floor_z (prevents floating/sinking)."""
    bone_map = _vrm_bone_map(character, asset)
    foot_names = [bone_map[k] for k in ("left_foot", "right_foot", "left_toes", "right_toes") if k in bone_map]
    if not foot_names:
        return
    scene = bpy.context.scene
    sample_frames = sorted({frame_start, (frame_start + frame_end) // 2, frame_end})
    min_foot_z = float("inf")
    for frame in sample_frames:
        scene.frame_set(frame)
        bpy.context.view_layer.update()
        for bname in foot_names:
            pose_bone = character.pose.bones.get(bname)
            if pose_bone:
                world_z = (character.matrix_world @ pose_bone.head).z
                if world_z < min_foot_z:
                    min_foot_z = world_z
    if math.isfinite(min_foot_z):
        # Foot bone origin is at the ankle/toe joint (~0.06m above sole); clamp offset safely.
        sole_offset = 0.06
        character.location.z += (floor_z + sole_offset) - min_foot_z
        bpy.context.view_layer.update()


def _apply_facial_emotion_and_blink(objects: list[Any], emotion: str,
                                    frame_start: int, frame_end: int, fps: int) -> None:
    """Apply emotion shape keys and natural auto-blink keyframes onto VRM face meshes."""
    emotion_map = {
        "happy": {"happy": 0.75, "joy": 0.75},
        "sad": {"sad": 0.80, "sorrow": 0.80},
        "angry": {"angry": 0.80},
        "uneasy": {"sad": 0.35, "sorrow": 0.35, "surprised": 0.15},
        "fear": {"surprised": 0.65, "sad": 0.35},
        "surprised": {"surprised": 0.85},
        "mysterious": {"sad": 0.15},
        "tense": {"angry": 0.25, "surprised": 0.15},
    }
    weights = emotion_map.get(emotion.lower(), {})
    blink_interval = max(24, int(fps * 2.8))
    for obj in objects:
        if obj.type != "MESH" or not obj.data.shape_keys:
            continue
        keys = obj.data.shape_keys.key_blocks
        for kb in keys:
            k_low = kb.name.lower()
            for target_name, val in weights.items():
                if target_name in k_low:
                    kb.value = val
                    kb.keyframe_insert(data_path="value", frame=frame_start)
            if "blink" in k_low and "left" not in k_low and "right" not in k_low:
                for f in range(frame_start + blink_interval // 2, frame_end - 4, blink_interval):
                    kb.value = 0.0
                    kb.keyframe_insert(data_path="value", frame=f - 2)
                    kb.value = 1.0
                    kb.keyframe_insert(data_path="value", frame=f)
                    kb.value = 0.0
                    kb.keyframe_insert(data_path="value", frame=f + 3)


def _thai_text_to_visemes(text: str) -> list[str]:
    """Map Central Thai vowels to VRM viseme keys (a, i, u, e, o)."""
    visemes: list[str] = []
    for ch in text:
        if ch in ("า", "ะ", "ั", "ำ", "ไ", "ใ"):
            visemes.append("a")
        elif ch in ("ิ", "ี", "ึ", "ื"):
            visemes.append("i")
        elif ch in ("ุ", "ู"):
            visemes.append("u")
        elif ch in ("เ", "แ"):
            visemes.append("e")
        elif ch in ("โ", "อ", "็"):
            visemes.append("o")
        elif "ก" <= ch <= "ฮ":
            if not visemes or visemes[-1] != "a":
                visemes.append("a")
    return visemes or ["a", "o", "e"]


def _apply_thai_viseme_lipsync(objects: list[Any], actor_id: str,
                               dialogue_events: list[dict[str, Any]], fps: int) -> None:
    """Drive VRM vowel shape keys (aa/ih/ou/ee/oh) synced to the actor's Thai dialogue frames."""
    actor_events = [ev for ev in dialogue_events if ev.get("actor") == actor_id]
    if not actor_events:
        return
    viseme_aliases = {
        "a": ("aa", "a", "fcl_mth_a", "vrc.v_aa"),
        "i": ("ih", "i", "fcl_mth_i", "vrc.v_ih"),
        "u": ("ou", "u", "fcl_mth_u", "vrc.v_ou"),
        "e": ("ee", "e", "fcl_mth_e", "vrc.v_ee"),
        "o": ("oh", "o", "fcl_mth_o", "vrc.v_oh"),
    }
    for obj in objects:
        if obj.type != "MESH" or not obj.data.shape_keys:
            continue
        keys = obj.data.shape_keys.key_blocks
        found: dict[str, Any] = {}
        for vkey, aliases in viseme_aliases.items():
            for kb in keys:
                low = kb.name.lower()
                if low in aliases or any(low.endswith(f"_{a}") for a in aliases):
                    found[vkey] = kb
                    break
        if not found:
            continue
        for ev in actor_events:
            s_frame = int(ev["start_frame"])
            e_frame = int(ev["end_frame"])
            if e_frame <= s_frame:
                continue
            seq = _thai_text_to_visemes(ev.get("text", ""))
            step = max(3, round(fps / 6))
            for kb in found.values():
                kb.value = 0.0
                kb.keyframe_insert(data_path="value", frame=max(1, s_frame - 2))
            idx = 0
            for f in range(s_frame, e_frame - 2, step):
                vkey = seq[idx % len(seq)]
                idx += 1
                for k, kb in found.items():
                    kb.value = 0.72 if k == vkey else 0.0
                    kb.keyframe_insert(data_path="value", frame=f)
            for kb in found.values():
                kb.value = 0.0
                kb.keyframe_insert(data_path="value", frame=e_frame)


def _build_environment(environment_id: str, series_root: Path, assets: dict[str, Any]) -> bool:
    """Build or import 3D environment geometry with a guaranteed walkable floor at Z=0.

    Returns True when a Full-Room Anchored .blend stage with authored motivated lighting
    was loaded from library/defaults/stages/<env_key>-stage.blend.
    """
    env_key = environment_id.replace("env-", "").replace("_", "-")
    stage_blend = STUDIO_DEFAULTS_ROOT / "stages" / f"{env_key}-stage.blend"
    if stage_blend.is_file():
        with bpy.data.libraries.load(str(stage_blend), link=False) as (data_from, data_to):
            data_to.objects = list(data_from.objects)
            data_to.worlds = list(data_from.worlds)
        for obj in data_to.objects:
            if obj is not None and obj.name not in bpy.context.scene.collection.objects:
                bpy.context.scene.collection.objects.link(obj)
        if data_to.worlds and data_to.worlds[0] is not None:
            bpy.context.scene.world = data_to.worlds[0]
        return True
    registered = assets.get(environment_id)
    if registered and str(registered.get("path", "")).lower().endswith(".glb"):
        path = _inside(series_root, registered["path"])
        existing_objects = set(bpy.context.scene.objects)
        bpy.ops.import_scene.gltf(filepath=str(path))
        # Keep the authored GLB as the set foundation, then add the staged
        # station/carriage geometry below so simple base models do not render
        # as empty silhouettes.
        imported_objects = set(bpy.context.scene.objects) - existing_objects
        meshes = [obj for obj in imported_objects if obj.type == "MESH"]
        if not meshes:
            raise RuntimeError(f"3D environment GLB has no mesh objects: {path}")
        # Keep emissive fixtures readable in the dark station lighting. GLTF
        # emissive-strength values are authored for real-time exposure and
        # clip to white under the three-point cinematic lighting used here.
        for obj in meshes:
            for mat in obj.data.materials:
                if not mat or not mat.use_nodes or not mat.node_tree:
                    continue
                for node in mat.node_tree.nodes:
                    if node.type == "BSDF_PRINCIPLED":
                        strength = node.inputs.get("Emission Strength")
                        color = node.inputs.get("Emission Color") or node.inputs.get("Emission")
                        base = node.inputs.get("Base Color")
                        if "lamp_glow" in mat.name.lower():
                            night_tint = (0.16, 0.23, 0.34, 1.0)
                            if base:
                                base.default_value = night_tint
                            mat.diffuse_color = night_tint
                            if color:
                                color.default_value = night_tint
                            if strength:
                                strength.default_value = 0.18
                            continue
                    elif node.type == "EMISSION":
                        strength = node.inputs.get("Strength")
                        color = node.inputs.get("Color")
                    else:
                        continue
                    if strength and float(strength.default_value) > 0.08:
                        scale = 0.08 / float(strength.default_value)
                        strength.default_value = 0.08
                        if color:
                            rgb = color.default_value
                            color.default_value = (rgb[0] * scale, rgb[1] * scale, rgb[2] * scale, rgb[3])
        if env_key not in {"platform-night", "train-carriage"}:
            return False
    if env_key == "studio-stage":
        bpy.ops.mesh.primitive_plane_add(size=24, location=(0, 0, 0.0))
        floor = bpy.context.object
        floor.name = "Studio_Floor"
        mat = bpy.data.materials.new(name="Studio_Floor_toon")
        mat.use_nodes = True
        principled = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        principled.inputs["Base Color"].default_value = (0.16, 0.18, 0.22, 1.0)
        _make_toon_material(mat)
        floor.data.materials.append(mat)
        return False
    if env_key == "train-carriage":
        def box(name: str, location: tuple[float, float, float], scale: tuple[float, float, float],
                color: tuple[float, float, float, float], emissive: float = 0.0) -> Any:
            bpy.ops.mesh.primitive_cube_add(size=1, location=location)
            obj = bpy.context.object
            obj.name = name
            obj.dimensions = scale
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            mat = bpy.data.materials.new(name=f"{name}_mat")
            mat.use_nodes = True
            if emissive > 0:
                mat.node_tree.nodes.clear()
                em = mat.node_tree.nodes.new("ShaderNodeEmission")
                em.inputs["Color"].default_value = color
                em.inputs["Strength"].default_value = emissive
                out = mat.node_tree.nodes.new("ShaderNodeOutputMaterial")
                mat.node_tree.links.new(em.outputs["Emission"], out.inputs["Surface"])
            else:
                principled = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
                principled.inputs["Base Color"].default_value = color
                _make_toon_material(mat)
            obj.data.materials.append(mat)
            return obj

        box("Carriage_Floor", (0, 0, -0.10), (3.4, 20.0, 0.20), (0.20, 0.16, 0.13, 1.0))
        box("Carriage_Aisle_Runner", (0, 0, 0.004), (1.05, 19.6, 0.01), (0.38, 0.12, 0.14, 1.0))
        # Side walls with window bays & brass frames
        for side_x in (-1.68, 1.68):
            box(f"Carriage_LowerWall_{side_x}", (side_x, 0, 0.45), (0.12, 20.0, 0.90), (0.15, 0.17, 0.22, 1.0))
            box(f"Carriage_UpperWall_{side_x}", (side_x, 0, 2.35), (0.12, 20.0, 0.70), (0.13, 0.15, 0.20, 1.0))
            for py in (-7.5, -4.5, -1.5, 1.5, 4.5, 7.5):
                box(f"Window_Pillar_{side_x}_{py}", (side_x, py, 1.45), (0.14, 0.28, 1.15), (0.16, 0.19, 0.25, 1.0))
                box(f"Window_NightGlass_{side_x}_{py}", (side_x * 1.02, py + 1.5, 1.45), (0.04, 2.6, 1.05), (0.03, 0.07, 0.16, 1.0), emissive=0.45)
        box("Carriage_Roof", (0, 0, 2.75), (3.6, 20.0, 0.14), (0.11, 0.13, 0.17, 1.0))
        box("Carriage_EndDoor", (0, 9.8, 1.35), (1.2, 0.12, 2.5), (0.22, 0.24, 0.28, 1.0))
        box("Carriage_DoorWindow", (0, 9.73, 1.65), (0.55, 0.04, 0.85), (0.06, 0.12, 0.22, 1.0), emissive=0.6)
        # Cushioned benches + backrests + vertical brass grab poles + ceiling warm lights
        for side in (-1.15, 1.15):
            for y in (-5.2, -2.0, 1.2, 4.4):
                box(f"Seat_Base_{side}_{y}", (side, y, 0.24), (0.72, 2.2, 0.42), (0.16, 0.26, 0.42, 1.0))
                box(f"Seat_Back_{side}_{y}", (side + (0.30 if side > 0 else -0.30), y, 0.68), (0.14, 2.2, 0.55), (0.19, 0.30, 0.48, 1.0))
        for gx in (-0.58, 0.58):
            for gy in (-3.6, 0.0, 3.6):
                box(f"Grab_Pole_{gx}_{gy}", (gx, gy, 1.38), (0.045, 0.045, 2.7), (0.82, 0.68, 0.32, 1.0))
        for ly in (-5.0, -1.5, 2.0, 5.5):
            box(f"Ceiling_Lamp_{ly}", (0, ly, 2.65), (0.45, 1.35, 0.06), (0.78, 0.58, 0.34, 1.0), emissive=1.2)
        return False
    _build_platform(environment_id)
    return False


def _import_scene_props(asset_ids: list[str], assets: dict[str, Any], series_root: Path,
                        actors: list[dict[str, Any]],
                        actor_armatures: list[tuple[dict[str, Any], Any]] | None = None,
                        focus_prop: str | None = None) -> dict[str, Vector]:
    prop_positions: dict[str, Vector] = {}
    holder = None
    holder_arm = None
    if actor_armatures:
        for spec, arm in actor_armatures:
            if any(k in spec.get("action", "") for k in ("ticket", "inspect", "hold", "watch", "show")):
                holder, holder_arm = spec, arm
                break
        if holder is None:
            return prop_positions
    actor = holder or (actors[0] if actors else {"position": (0, 0, 0)})
    origin = Vector(actor.get("position", (0, 0, 0)))
    hand_pos = origin + Vector((0.16, -0.34, 1.05))
    if holder_arm is not None:
        try:
            bmap = _vrm_bone_map(holder_arm, assets[holder["asset_id"]])
            rhand = bmap.get("right_hand")
            if rhand and rhand in holder_arm.pose.bones:
                hand_pos = holder_arm.matrix_world @ holder_arm.pose.bones[rhand].head
                hand_pos += Vector((0.0, -0.05, 0.02))
        except Exception:
            pass

    for idx, asset_id in enumerate(asset_ids):
        entry = assets.get(asset_id, {})
        if entry.get("kind") != "prop" or not str(entry.get("path", "")).lower().endswith(".glb"):
            continue
        path = _inside(series_root, entry["path"])
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(path))
        objects = [obj for obj in bpy.data.objects if obj not in before]
        meshes = [obj for obj in objects if obj.type == "MESH"]
        if not meshes:
            raise RuntimeError(f"3D prop GLB has no mesh objects: {path}")
        palette = {"Ticket_Blue": (0.04, 0.34, 0.72, 1), "Ticket_Gold": (0.90, 0.72, 0.28, 1),
                   "Watch_Brass": (0.72, 0.48, 0.14, 1), "Watch_Face": (0.92, 0.90, 0.82, 1)}
        for obj in meshes:
            for material in obj.data.materials:
                if not material:
                    continue
                color = next((rgba for key, rgba in palette.items() if key in material.name), None)
                if color is not None:
                    material.diffuse_color = color
                    material.use_nodes = True
                    nodes = material.node_tree.nodes
                    nodes.clear()
                    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
                    bsdf.inputs["Base Color"].default_value = color
                    bsdf.inputs["Metallic"].default_value = 0.65 if "Gold" in material.name or "Brass" in material.name else 0.05
                    bsdf.inputs["Roughness"].default_value = 0.35
                    out = nodes.new("ShaderNodeOutputMaterial")
                    material.node_tree.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
                    _make_toon_material(material)
        focus_insert = asset_id == focus_prop
        scale = (0.30 if "ticket" in asset_id else 0.32) if focus_insert else (0.24 if "ticket" in asset_id else 0.28)
        if focus_insert:
            # In an object insert, move the prop clear of the torso and toward
            # the lens so the audience can read it while the speaker remains visible.
            target_pos = origin + Vector((0.18, -0.56, 1.28))
        else:
            target_pos = hand_pos + Vector((idx * 0.04, -idx * 0.03, 0.01))
        for obj in objects:
            obj.location += target_pos
            obj.scale *= scale
            obj.rotation_euler[0] += math.pi / 3
            obj.rotation_euler[2] += 0.25
            if (not focus_insert and holder_arm is not None
                    and "right_hand" in _vrm_bone_map(holder_arm, assets[holder["asset_id"]])):
                obj.parent = holder_arm
                obj.matrix_parent_inverse = holder_arm.matrix_world.inverted()
        prop_positions[asset_id] = target_pos
    return prop_positions


def _tint_material(material: Any, tint_rgba: tuple[float, float, float, float], factor: float = 0.65) -> None:
    if not material or not material.use_nodes:
        return
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    toon = next((n for n in nodes if n.type == "BSDF_TOON"), None)
    if toon is None:
        return
    col_in = toon.inputs.get("Color")
    if col_in is None:
        return
    if col_in.is_linked:
        src = col_in.links[0].from_socket
        links.remove(col_in.links[0])
        mix = nodes.new("ShaderNodeMixRGB")
        mix.blend_type = "MIX"
        mix.inputs["Fac"].default_value = factor
        mix.inputs[2].default_value = tint_rgba
        links.new(src, mix.inputs[1])
        links.new(mix.outputs["Color"], col_in)
    else:
        c = col_in.default_value
        col_in.default_value = (
            c[0] * (1 - factor) + tint_rgba[0] * factor,
            c[1] * (1 - factor) + tint_rgba[1] * factor,
            c[2] * (1 - factor) + tint_rgba[2] * factor,
            1.0,
        )


def _attach_to_bone(obj: Any, armature: Any, bone_name: str | None, world_pos: Vector) -> None:
    world_matrix = obj.matrix_world.copy()
    if world_pos is not None:
        world_matrix.translation = world_pos
    if bone_name and bone_name in armature.data.bones:
        obj.parent = armature
        obj.parent_type = "BONE"
        obj.parent_bone = bone_name
        # Preserve the accessory's authored world transform when attaching to
        # a moving bone. Subtracting the armature-space tail from a world-space
        # location offsets VRM accessories (caps/scarves) behind the character.
        obj.matrix_world = world_matrix
    else:
        obj.parent = armature
        obj.matrix_world = world_matrix


def _customize_character_identity(character: Any, objects: list[Any], asset_id: str,
                                  asset: dict[str, Any] | None = None) -> None:
    """Restyle VRoid base materials to authentic Thai appearance and attach bone-locked story accessories."""
    low = asset_id.lower()
    bone_map = _vrm_bone_map(character, asset or {"asset_id": asset_id}) if asset else {}
    neck_bone = bone_map.get("neck")
    head_bone = bone_map.get("head")

    for obj in objects:
        if obj.type != "MESH":
            continue
        for mat in obj.data.materials:
            if not mat or "NPR_Ink_Outline" in mat.name:
                continue
            mlow = mat.name.lower()
            if any(k in mlow for k in ("skin", "face", "body", "head")):
                _tint_material(mat, (0.76, 0.56, 0.43, 1.0), factor=0.38)
            elif any(k in mlow for k in ("hair", "brow", "lash")):
                _tint_material(mat, (0.035, 0.025, 0.022, 1.0), factor=0.82)
            elif "eye" in mlow and "white" not in mlow:
                _tint_material(mat, (0.08, 0.045, 0.025, 1.0), factor=0.72)
            elif "mali" in low:
                if any(k in mlow for k in ("top", "shirt", "blouse", "cloth", "coat")):
                    _tint_material(mat, (0.86, 0.84, 0.78, 1.0), factor=0.60)
                elif any(k in mlow for k in ("skirt", "pant", "bottom")):
                    _tint_material(mat, (0.09, 0.13, 0.24, 1.0), factor=0.75)
            elif "conductor" in low:
                if any(k in mlow for k in ("top", "shirt", "jacket", "cloth", "coat")):
                    _tint_material(mat, (0.24, 0.28, 0.36, 1.0), factor=0.78)
                elif any(k in mlow for k in ("pant", "bottom", "trouser")):
                    _tint_material(mat, (0.06, 0.08, 0.14, 1.0), factor=0.85)

    def _bone_world(bname: str | None, fallback_z: float) -> Vector:
        if bname and bname in character.data.bones:
            return character.matrix_world @ character.data.bones[bname].head_local
        return character.location + Vector((0.0, 0.0, fallback_z))

    if "mali" in low:
        neck_pos = _bone_world(neck_bone, 1.29)
        neck_pos -= Vector((0.0, 0.0, 0.08))
        bpy.ops.mesh.primitive_torus_add(major_radius=0.085, minor_radius=0.018, location=neck_pos)
        scarf = bpy.context.object
        scarf.name = "Mali_Red_Scarf"
        mat = bpy.data.materials.new("Mali_Scarf_Mat")
        mat.use_nodes = True
        bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = (0.43, 0.025, 0.045, 1.0)
        _make_toon_material(mat)
        scarf.data.materials.append(mat)
        _attach_to_bone(scarf, character, neck_bone, neck_pos)
    elif "conductor" in low:
        head_pos = (_bone_world(head_bone, 1.56) if not head_bone else
                    character.matrix_world @ character.data.bones[head_bone].tail_local)
        head_pos += Vector((0.0, 0.0, 0.08))
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.128, depth=0.085, location=head_pos)
        cap = bpy.context.object
        cap.name = "Conductor_Cap"
        navy = bpy.data.materials.new("Conductor_Navy_Mat")
        navy.use_nodes = True
        bsdf = next(n for n in navy.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = (0.05, 0.09, 0.20, 1.0)
        _make_toon_material(navy)
        cap.data.materials.append(navy)
        _attach_to_bone(cap, character, head_bone, head_pos)

        band_pos = head_pos + Vector((0.0, 0.0, -0.032))
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.131, depth=0.022, location=band_pos)
        band = bpy.context.object
        band.name = "Conductor_Gold_Band"
        gold = bpy.data.materials.new("Conductor_Gold_Mat")
        gold.use_nodes = True
        gbsdf = next(n for n in gold.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        gbsdf.inputs["Base Color"].default_value = (0.88, 0.70, 0.24, 1.0)
        _make_toon_material(gold)
        band.data.materials.append(gold)
        _attach_to_bone(band, character, head_bone, band_pos)

        visor_pos = head_pos + Vector((0.0, -0.115, -0.042))
        bpy.ops.mesh.primitive_cube_add(size=1, location=visor_pos)
        visor = bpy.context.object
        visor.name = "Conductor_Cap_Visor"
        visor.dimensions = (0.19, 0.09, 0.012)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        visor.data.materials.append(navy)
        _attach_to_bone(visor, character, head_bone, visor_pos)


def _build_platform(environment_id: str) -> None:
    """Build a reusable 3D night platform from volumetric meshes and beveled rail curves."""
    def cube(name: str, location: tuple[float, float, float], scale: tuple[float, float, float], color: tuple[float, float, float, float]) -> Any:
        bpy.ops.mesh.primitive_cube_add(size=1, location=location)
        obj = bpy.context.object
        obj.name = name
        obj.dimensions = scale
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        mat = bpy.data.materials.new(name=f"{name}_toon")
        mat.diffuse_color = color
        mat.use_nodes = True
        principled = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        principled.inputs["Base Color"].default_value = color
        _make_toon_material(mat)
        obj.data.materials.append(mat)
        return obj

    cube("Platform_Concrete", (0, 2.4, -0.175), (10, 30, 0.35), (0.14, 0.19, 0.27, 1))
    cube("Track_Bed", (0, 7.8, -0.42), (6.5, 40, 0.18), (0.035, 0.045, 0.065, 1))
    for rail_x in (-1.45, 1.45):
        cube("Steel_Rail", (rail_x, 7.8, -0.28), (0.13, 40, 0.16), (0.38, 0.45, 0.57, 1))
    for index in range(24):
        y = -9.0 + index * 1.45
        cube("Track_Sleeper", (0, y, -0.36), (4.4, 0.22, 0.12), (0.16, 0.13, 0.12, 1))
    cube("Tactile_Edge", (0, -0.95, 0.025), (9.8, 0.32, 0.07), (0.76, 0.65, 0.38, 1))
    for x in (-4.2, 4.2):
        for y in (-2, 5, 12, 19):
            cube("Station_Column", (x, y, 3.2), (0.34, 0.34, 6.4), (0.10, 0.15, 0.23, 1))
        cube("Canopy_Beam", (x, 5.0, 6.5), (0.24, 34, 0.24), (0.12, 0.18, 0.27, 1))
    cube("Canopy_Roof", (0, 5.0, 6.8), (10, 34, 0.28), (0.055, 0.09, 0.15, 1))
    # Receding city blocks establish real depth without any flat backdrop illustration.
    for index in range(10):
        side = -1 if index % 2 else 1
        y = 10 + index * 4.4
        height = 6 + (index * 7 % 13)
        cube("Distant_City_Block", (side * (10 + index % 3), y, height / 2),
             (4.5, 3.2, height), (0.025, 0.045, 0.09, 1))
    for y in (-1, 7, 15):
        cube("Station_Lamp", (0, y, 6.45), (0.42, 2.2, 0.12), (0.96, 0.72, 0.39, 1))
    # Station benches, clock post (00:13), signboard & waiting train silhouette
    for by in (-2.5, 6.5):
        cube(f"Bench_Seat_{by}", (-3.2, by, 0.44), (0.65, 2.1, 0.08), (0.28, 0.18, 0.12, 1))
        cube(f"Bench_Back_{by}", (-3.48, by, 0.78), (0.08, 2.1, 0.55), (0.28, 0.18, 0.12, 1))
    cube("Clock_Post", (2.8, 4.0, 1.8), (0.12, 0.12, 3.6), (0.18, 0.22, 0.28, 1))
    cube("Clock_Face", (2.8, 3.88, 3.35), (0.58, 0.08, 0.58), (0.96, 0.92, 0.80, 1))
    cube("Station_Signboard", (0, 4.5, 4.6), (3.2, 0.12, 0.75), (0.12, 0.25, 0.45, 1))
    cube("Train_Body_Bg", (0, 8.2, 1.85), (22.0, 2.9, 3.1), (0.07, 0.10, 0.16, 1))
    # Keep the distant train windows luminous but preserve night exposure; the
    # previous near-white base color clipped to featureless white rectangles.
    for wx in (-7.5, -4.5, -1.5, 1.5, 4.5, 7.5):
        cube(f"Train_Window_Bg_{wx}", (wx, 6.74, 2.05), (1.8, 0.05, 1.0), (0.20, 0.26, 0.34, 1))
    if environment_id in {"platform-night", "env-platform-night", "platform_night"}:
        return


def _look_at(obj: Any, point: tuple[float, float, float]) -> None:
    direction = Vector(point) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _setup_camera(shot: dict[str, Any]) -> tuple[Any, Any]:
    spec = shot["camera"]
    preset = PRESETS.get(spec.get("preset"), PRESETS["wide_establishing"])
    target_loc = Vector(spec.get("target", preset["target"]))
    cam_target = bpy.data.objects.new("Camera_Target", None)
    cam_target.empty_display_type = "PLAIN_AXES"
    cam_target.location = target_loc
    bpy.context.scene.collection.objects.link(cam_target)

    data = bpy.data.cameras.new("Shot_Camera")
    camera = bpy.data.objects.new("Shot_Camera", data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = Vector(spec.get("position", preset["position"]))
    track = camera.constraints.new(type="TRACK_TO")
    track.target = cam_target
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    data.lens = float(spec.get("lens_mm", preset["lens_mm"]))
    data.dof.use_dof = bool(shot["post_processing"].get("depth_of_field", True))
    data.dof.focus_object = cam_target
    data.dof.aperture_fstop = 2.8
    bpy.context.scene.camera = camera
    return camera, cam_target


def _setup_lighting(shot: dict[str, Any], has_stage_lights: bool = False) -> None:
    if has_stage_lights:
        # Full-Room Anchored .blend stage already provides calibrated motivated lighting.
        return
    lighting = shot["lighting"]
    locations = ((-4.0, -1.0, 7.0), (3.5, 4.0, 5.2), (0.0, -5.0, 4.0))
    for name, color_key, energy_key, location in (
        ("Key_Cold", "key_color", "key_energy", locations[0]),
        ("Rim_Strong", "rim_color", "rim_energy", locations[1]),
        ("Fill_Soft", "fill_color", "fill_energy", locations[2]),
    ):
        data = bpy.data.lights.new(name=name, type="AREA")
        data.energy = float(lighting[energy_key])
        data.color = tuple(lighting[color_key])
        data.shape = "DISK"
        data.size = 3.0
        light = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(light)
        light.location = location
        _look_at(light, (0.0, 2.0, 1.0))

    # Practical warm tungsten station lamps for warm-vs-cool atmospheric depth
    env_key = str(shot.get("environment", "")).lower()
    lamp_positions = ((0.0, -1.0, 3.8), (0.0, 4.0, 3.8)) if "carriage" not in env_key else ((0.0, -1.5, 2.5), (0.0, 2.0, 2.5))
    for idx, lpos in enumerate(lamp_positions):
        pdata = bpy.data.lights.new(name=f"Warm_Station_Lamp_{idx}", type="POINT")
        pdata.energy = 140.0 if "carriage" in env_key else 260.0
        pdata.color = (1.0, 0.72, 0.42)
        pdata.shadow_soft_size = 0.45
        pobj = bpy.data.objects.new(f"Warm_Station_Lamp_{idx}", pdata)
        bpy.context.scene.collection.objects.link(pobj)
        pobj.location = lpos

    density = float(lighting.get("fog_density", 0))
    import os as _os
    engine_pref = _os.environ.get("STUDIO_RENDER_ENGINE", "").upper()
    profile_pref = _os.environ.get("STUDIO_RENDER_PROFILE", "production").lower()
    if density and "carriage" not in env_key and engine_pref != "EEVEE" and profile_pref != "fast_npr":
        bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 5, 3.2))
        volume = bpy.context.object
        volume.name = "Atmosphere_Volume"
        volume.dimensions = (24, 46, 12)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        material = bpy.data.materials.new("Night_Mist")
        material.use_nodes = True
        nodes = material.node_tree.nodes
        nodes.clear()
        volume_node = nodes.new("ShaderNodeVolumePrincipled")
        volume_node.inputs["Color"].default_value = (0.21, 0.31, 0.52, 1)
        volume_node.inputs["Density"].default_value = density
        if "Anisotropy" in volume_node.inputs:
            volume_node.inputs["Anisotropy"].default_value = 0.35
        output = nodes.new("ShaderNodeOutputMaterial")
        material.node_tree.links.new(volume_node.outputs["Volume"], output.inputs["Volume"])
        volume.data.materials.append(material)


def _setup_post(shot: dict[str, Any]) -> None:
    import os as _os
    scene = bpy.context.scene
    if _os.environ.get("STUDIO_RENDER_PROFILE", "production").lower() == "fast_npr":
        scene.use_nodes = False
        return
    scene.use_nodes = True
    nodes = scene.node_tree.nodes
    nodes.clear()
    render = nodes.new("CompositorNodeRLayers")
    current = render.outputs["Image"]
    post = shot["post_processing"]
    bloom = nodes.new("CompositorNodeGlare")
    bloom.glare_type = "FOG_GLOW"
    bloom.threshold = 0.85
    bloom.quality = "HIGH"
    bloom.size = 7
    bloom.mix = -0.45
    scene.node_tree.links.new(current, bloom.inputs["Image"])
    current = bloom.outputs["Image"]

    cb = nodes.new("CompositorNodeColorBalance")
    cb.correction_method = "LIFT_GAMMA_GAIN"
    cb.lift = (0.95, 0.97, 1.04)
    cb.gamma = (1.00, 1.00, 1.00)
    cb.gain = (1.05, 1.00, 0.94)
    scene.node_tree.links.new(current, cb.inputs["Image"])
    current = cb.outputs["Image"]
    dispersion = float(post.get("chromatic_aberration", 0))
    if dispersion:
        lens = nodes.new("CompositorNodeLensdist")
        lens.inputs["Dispersion"].default_value = dispersion
        scene.node_tree.links.new(current, lens.inputs["Image"])
        current = lens.outputs["Image"]
    grain_amount = float(post.get("film_grain", 0))
    import os as _os
    if grain_amount and _os.environ.get("STUDIO_RENDER_ENGINE", "").upper() != "EEVEE":
        texture = bpy.data.textures.new("Subtle_Film_Grain", type="CLOUDS")
        texture.noise_scale = 0.035
        grain = nodes.new("CompositorNodeTexture")
        grain.texture = texture
        mix = nodes.new("CompositorNodeMixRGB")
        mix.blend_type = "OVERLAY"
        mix.inputs["Fac"].default_value = grain_amount
        scene.node_tree.links.new(current, mix.inputs[1])
        scene.node_tree.links.new(grain.outputs["Color"], mix.inputs[2])
        current = mix.outputs["Image"]
    output = nodes.new("CompositorNodeComposite")
    scene.node_tree.links.new(current, output.inputs["Image"])


def _enable_gpu_devices(preferred: str = "OPTIX") -> str:
    """Enable all available NVIDIA GPUs for Cycles (OPTIX -> CUDA -> CPU fallback)."""
    prefs = bpy.context.preferences.addons.get("cycles")
    if prefs is None:
        return "CPU"
    c_prefs = prefs.preferences
    for dev_type in (preferred, "CUDA"):
        if dev_type == "CPU":
            continue
        try:
            c_prefs.compute_device_type = dev_type
            c_prefs.get_devices()
            gpu_devices = [d for d in c_prefs.devices if d.type == dev_type]
            if gpu_devices:
                for d in c_prefs.devices:
                    d.use = (d.type == dev_type)
                return "GPU"
        except Exception:
            continue
    return "CPU"


def _configure_render(shot: dict[str, Any], render_mode: str = "production",
                      has_anchored_stage: bool = False) -> None:
    scene = bpy.context.scene
    settings = shot.get("render", {})
    import os as _os
    engine_pref = _os.environ.get("STUDIO_RENDER_ENGINE", "").upper()
    profile_pref = _os.environ.get("STUDIO_RENDER_PROFILE", "production").lower()
    use_eevee = (
        engine_pref == "EEVEE"
        or (engine_pref != "CYCLES" and (render_mode == "preview" or has_anchored_stage))
    )
    if use_eevee:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
        if hasattr(scene, "eevee"):
            scene.eevee.taa_render_samples = 24 if render_mode == "preview" else 48
            if hasattr(scene.eevee, "use_gtao"):
                scene.eevee.use_gtao = True
            if hasattr(scene.eevee, "use_raytracing"):
                scene.eevee.use_raytracing = True
    elif render_mode == "preview":
        scene.render.engine = "CYCLES"
        scene.cycles.device = "CPU"
        scene.cycles.samples = 8
        scene.cycles.use_denoising = True
        scene.cycles.use_adaptive_sampling = True
        scene.cycles.adaptive_threshold = 0.035
    else:
        scene.render.engine = "CYCLES"
        device_mode = _enable_gpu_devices(str(settings.get("device", "OPTIX")))
        scene.cycles.device = device_mode
        if profile_pref == "fast_npr":
            scene.cycles.samples = 6
            scene.cycles.use_denoising = False
            scene.cycles.use_adaptive_sampling = True
            scene.cycles.adaptive_threshold = 0.05
        else:
            scene.cycles.samples = int(settings.get("samples", 32 if device_mode == "GPU" else 12))
            scene.cycles.use_denoising = True
            if hasattr(scene.cycles, "denoiser"):
                scene.cycles.denoiser = "OPENIMAGEDENOISE"
            scene.cycles.use_adaptive_sampling = True
            scene.cycles.adaptive_threshold = 0.02
    if profile_pref == "fast_npr":
        scene.render.resolution_x = 1280
        scene.render.resolution_y = 720
    else:
        scene.render.resolution_x = int(shot["resolution"]["width"])
        scene.render.resolution_y = int(shot["resolution"]["height"])
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = False
    scene.render.fps = int(shot["fps"])
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = settings.get("color_management", "AgX")
    if has_anchored_stage:
        try:
            scene.view_settings.look = "AgX - Medium High Contrast"
        except Exception:
            pass
        scene.view_settings.exposure = 0.20
    scene.render.use_file_extension = True
    scene.render.threads_mode = "FIXED"
    scene.render.threads = max(1, min(16, __import__("os").cpu_count() or 2))
    scene.frame_start = int(shot["frame_start"])
    scene.frame_end = int(shot["frame_end"])


def _ensure_camera_clear_line_of_sight(camera: Any, actor_targets: list[Any]) -> None:
    """Hide static architectural obstacles (columns/walls) from camera rays if they block an actor."""
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for target in actor_targets:
        aim = target.location + Vector((0.0, 0.0, 1.35))
        direction = aim - camera.location
        dist = direction.length
        if dist < 0.1:
            continue
        direction.normalize()
        hit, _loc, _norm, _idx, hit_obj, _mat = scene.ray_cast(depsgraph, camera.location, direction, distance=dist - 0.3)
        if hit and hit_obj is not None and hit_obj.name.startswith(("Station_Column", "Carriage_Wall", "Canopy_")):
            hit_obj.visible_camera = False


def _animate_camera(camera: Any, cam_target: Any, shot: dict[str, Any]) -> None:
    seed = int(shot["camera"].get("micro_shake_seed", 0))
    motion = str(shot["camera"].get("motion", "push_in")).lower()
    start, end = int(shot["frame_start"]), int(shot["frame_end"])
    base_cam = camera.location.copy()
    base_tgt = cam_target.location.copy()
    view_dir = (base_tgt - base_cam).normalized() if (base_tgt - base_cam).length > 0.05 else Vector((0.0, 1.0, 0.0))

    for frame in range(start, end + 1):
        progress = (frame - start) / max(1, end - start)
        smooth = 0.5 - 0.5 * math.cos(math.pi * progress)
        phase = (frame + seed) * 0.61
        shake = Vector((math.sin(phase) * 0.004, math.cos(phase * 0.83) * 0.005, math.sin(phase * 1.17) * 0.003))

        cam_offset = Vector((0.0, 0.0, 0.0))
        tgt_offset = Vector((0.0, 0.0, 0.0))
        if motion in ("pan_left", "pan-left"):
            tgt_offset = Vector((0.0, 0.0, 0.0))
            cam_offset = Vector((0.45 - 0.90 * smooth, 0.0, 0.0))
        elif motion in ("pan_right", "pan-right"):
            tgt_offset = Vector((0.0, 0.0, 0.0))
            cam_offset = Vector((-0.45 + 0.90 * smooth, 0.0, 0.0))
        elif motion in ("pull_back", "pull-back"):
            cam_offset = -view_dir * (0.90 * smooth) + Vector((0.22 * smooth, 0.0, 0.10 * smooth))
        elif motion in ("track", "dolly_track"):
            cam_offset = Vector((-0.55 + 1.10 * smooth, 0.45 * smooth, 0.0))
            tgt_offset = Vector((-0.22 + 0.44 * smooth, 0.32 * smooth, 0.0))
        else:  # push_in (default Nolan slow push-in + subtle lateral arc)
            cam_offset = view_dir * (0.72 * smooth) + Vector((0.18 * smooth, 0.0, -0.06 * smooth))

        camera.location = base_cam + cam_offset + shake
        cam_target.location = base_tgt + tgt_offset
        camera.keyframe_insert(data_path="location", frame=frame, group="Nolan_Camera_Motion")
        cam_target.keyframe_insert(data_path="location", frame=frame, group="Nolan_Camera_Target")

    for obj in (camera, cam_target):
        if obj.animation_data and obj.animation_data.action:
            for curve in obj.animation_data.action.fcurves:
                for key in curve.keyframe_points:
                    key.interpolation = "LINEAR"


def _actor_head_world_pos(armature: Any, asset: dict[str, Any]) -> Vector:
    try:
        bmap = _vrm_bone_map(armature, asset)
        hname = bmap.get("head")
        if hname and hname in armature.pose.bones:
            return armature.matrix_world @ armature.pose.bones[hname].head
    except Exception:
        pass
    return armature.location + Vector((0.0, 0.0, 1.52))


def _apply_anchored_staging_and_camera(
    shot: dict[str, Any],
    assets: dict[str, Any],
    actor_armatures: list[tuple[dict[str, Any], Any]],
    camera: Any,
    cam_target: Any,
) -> None:
    """Snap actors to stage Named Anchors and aim camera at actual Head bone world Z with cinematic DoF."""
    bpy.context.scene.frame_set(int(shot["frame_start"]))
    bpy.context.view_layer.update()

    anchor_center = bpy.data.objects.get("ANCHOR_CENTER")
    anchor_a = bpy.data.objects.get("ANCHOR_STAND_A")
    anchor_b = bpy.data.objects.get("ANCHOR_STAND_B")

    if len(actor_armatures) == 1 and anchor_center is not None:
        spec, arm = actor_armatures[0]
        arm.location.x = anchor_center.location.x
        arm.location.y = anchor_center.location.y
        arm.rotation_mode = "XYZ"
        arm.rotation_euler.z = 0.14
    elif len(actor_armatures) >= 2 and anchor_a is not None and anchor_b is not None:
        _, arm_a = actor_armatures[0]
        _, arm_b = actor_armatures[1]
        arm_a.location.x = anchor_a.location.x
        arm_a.location.y = anchor_a.location.y
        arm_a.rotation_mode = "XYZ"
        arm_a.rotation_euler.z = 1.05
        arm_b.location.x = anchor_b.location.x
        arm_b.location.y = anchor_b.location.y
        arm_b.rotation_mode = "XYZ"
        arm_b.rotation_euler.z = -1.05
    bpy.context.view_layer.update()

    # Determine active speaker / focus actor
    dialogue_events = shot.get("dialogue_events", [])
    visible_ids = {spec["character_id"] for spec, _ in actor_armatures}
    speaker_id = next((ev.get("actor") for ev in dialogue_events if ev.get("actor") in visible_ids), None)
    focus_idx = 0
    for i, (spec, _) in enumerate(actor_armatures):
        if spec["character_id"] == speaker_id:
            focus_idx = i
            break
    focus_spec, focus_arm = actor_armatures[focus_idx]
    head_pos = _actor_head_world_pos(focus_arm, assets[focus_spec["asset_id"]])
    preset = str(shot["camera"].get("preset", "medium_shot"))

    cam_wide = bpy.data.objects.get("CAM_WIDE_MASTER")
    cam_ots_a_to_b = bpy.data.objects.get("CAM_OTS_A_TO_B")
    cam_ots_b_to_a = bpy.data.objects.get("CAM_OTS_B_TO_A")
    cam_cu_a = bpy.data.objects.get("CAM_CLOSEUP_A")
    cam_cu_b = bpy.data.objects.get("CAM_CLOSEUP_B")

    if len(actor_armatures) >= 2:
        if preset == "wide_establishing" and cam_wide is not None:
            camera.location = cam_wide.location.copy()
            cam_target.location = Vector((0.0, head_pos.y, head_pos.z - 0.18))
            camera.data.lens = 35.0
            camera.data.dof.aperture_fstop = 4.0
        elif preset in ("close_up", "close_up_prop"):
            cam_anchor = cam_cu_b if focus_idx == 1 else cam_cu_a
            camera.location = cam_anchor.location.copy() if cam_anchor else (head_pos + Vector((0.30, -1.35, 0.04)))
            cam_target.location = head_pos + Vector((0.0, 0.0, 0.04))
            camera.data.lens = 65.0
            camera.data.dof.aperture_fstop = 2.0
        else:
            # 180-Degree Shot-Reverse-Shot OTS locked on -Y side
            cam_anchor = cam_ots_a_to_b if focus_idx == 1 else cam_ots_b_to_a
            camera.location = cam_anchor.location.copy() if cam_anchor else (head_pos + Vector((-0.95, -1.65, 0.05)))
            cam_target.location = head_pos + Vector((0.0, 0.0, 0.04))
            camera.data.lens = 52.0
            camera.data.dof.aperture_fstop = 2.2
    else:
        if preset == "wide_establishing" and cam_wide is not None:
            camera.location = cam_wide.location.copy()
            cam_target.location = head_pos + Vector((0.0, 0.0, -0.20))
            camera.data.lens = 36.0
            camera.data.dof.aperture_fstop = 4.0
        elif preset in ("close_up", "close_up_prop"):
            camera.location = Vector((head_pos.x + 0.30, head_pos.y - 1.48, head_pos.z + 0.04))
            cam_target.location = head_pos + Vector((0.0, 0.0, 0.03))
            camera.data.lens = 60.0
            camera.data.dof.aperture_fstop = 2.0
        elif preset == "over_the_shoulder":
            camera.location = Vector((head_pos.x - 0.65, head_pos.y - 1.85, head_pos.z + 0.06))
            cam_target.location = head_pos + Vector((0.0, 0.0, 0.02))
            camera.data.lens = 50.0
            camera.data.dof.aperture_fstop = 2.2
        else:
            camera.location = Vector((head_pos.x + 0.42, head_pos.y - 2.25, head_pos.z + 0.02))
            cam_target.location = head_pos + Vector((0.0, 0.0, -0.06))
            camera.data.lens = 48.0
            camera.data.dof.aperture_fstop = 2.6

    camera.data.dof.use_dof = True
    camera.data.dof.focus_object = cam_target


def _make_shot(shot: dict[str, Any], manifest: dict[str, Any], series_root: Path,
               render_mode: str = "production") -> None:
    _clear_scene()
    scene = bpy.context.scene
    scene.frame_set(int(shot["frame_start"]))
    scene.render.film_transparent = False
    assets = {item["asset_id"]: item for item in manifest.get("assets", [])}
    for asset_id in shot["asset_ids"]:
        if asset_id not in assets:
            raise RuntimeError(f"Shot references unregistered asset ID: {asset_id}")
    has_anchored_stage = _build_environment(shot.get("environment", "platform-night"), series_root, assets)
    camera, cam_target = _setup_camera(shot)
    _setup_lighting(shot, has_stage_lights=has_anchored_stage)
    _setup_post(shot)
    _configure_render(shot, render_mode=render_mode, has_anchored_stage=has_anchored_stage)
    actor_targets = []
    actor_armatures: list[tuple[dict[str, Any], Any]] = []
    dialogue_events = shot.get("dialogue_events", [])
    for actor in shot["actors"]:
        asset = assets.get(actor["asset_id"])
        if not asset or asset.get("kind") != "character":
            raise RuntimeError(f"Character asset is not registered: {actor['asset_id']}")
        target, objects = _import_character(asset, series_root)
        target.location = Vector(actor.get("position", (0, 0, 0)))
        _toonize_character(objects)
        _customize_character_identity(target, objects, actor["asset_id"], asset=asset)
        for segment in actor["animation_segments"]:
            _import_and_retarget_clip(target, objects, asset, segment["clip_id"],
                                      int(segment["frame_start"]), int(segment["frame_end"]), series_root,
                                      emotion=str(actor.get("emotion", "neutral")))
        _ground_character_to_floor(target, asset, int(shot["frame_start"]), int(shot["frame_end"]), floor_z=0.0)
        _apply_facial_emotion_and_blink(objects, str(actor.get("emotion", "neutral")),
                                        int(shot["frame_start"]), int(shot["frame_end"]), int(shot["fps"]))
        _apply_thai_viseme_lipsync(objects, actor["character_id"], dialogue_events, int(shot["fps"]))
        actor_targets.append(target)
        actor_armatures.append((actor, target))
    if has_anchored_stage and actor_armatures:
        _apply_anchored_staging_and_camera(shot, assets, actor_armatures, camera, cam_target)
    focus_prop = shot["camera"].get("focus_prop")
    prop_positions = _import_scene_props(shot["asset_ids"], assets, series_root, shot["actors"], actor_armatures,
                                         focus_prop=focus_prop)
    if (not has_anchored_stage and focus_prop and focus_prop in prop_positions
            and shot["camera"].get("preset") == "close_up_prop"):
        ppos = prop_positions[focus_prop]
        cam_target.location = ppos + Vector((0.0, 0.0, 0.35))
        camera.location = ppos + Vector((0.14, -2.35, 0.78))
    _animate_camera(camera, cam_target, shot)
    _ensure_camera_clear_line_of_sight(camera, actor_targets)
    bpy.context.scene.frame_set(int(shot["frame_start"]))


def _arguments(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    parser = argparse.ArgumentParser()
    parser.add_argument("--shot-spec", type=Path)
    parser.add_argument("--asset-manifest", type=Path)
    parser.add_argument("--series-root", type=Path)
    parser.add_argument("--episode-dir", type=Path)
    parser.add_argument("--scene-id")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--frames", required=True, help="Comma-separated Blender frame numbers")
    parser.add_argument("--resolution", help="Optional widthxheight override for preview keyframes")
    parser.add_argument("--render-mode", choices=("preview", "production"), default="production",
                        help="preview uses EEVEE Next on GPU; production uses Cycles OptiX")
    return parser.parse_args(argv)


def main() -> None:
    args = _arguments(sys.argv)
    if args.shot_spec:
        if not args.asset_manifest or not args.series_root:
            raise RuntimeError("Shot mode requires --asset-manifest and --series-root")
        shot = _read_json(args.shot_spec.resolve())
        manifest = _read_json(args.asset_manifest.resolve())
        series_root = args.series_root.resolve()
    elif args.episode_dir and args.scene_id:
        shot, manifest, series_root = _episode_shot(args.episode_dir, args.scene_id)
    else:
        raise RuntimeError("Specify --shot-spec or both --episode-dir and --scene-id")
    if args.resolution:
        try:
            width, height = (int(value) for value in args.resolution.lower().split("x", 1))
        except (ValueError, TypeError) as exc:
            raise RuntimeError("Preview resolution must use WIDTHxHEIGHT") from exc
        if width < 320 or height < 180:
            raise RuntimeError("Preview resolution must be at least 320x180")
        shot["resolution"] = {"width": width, "height": height}
    _make_shot(shot, manifest, series_root, render_mode=args.render_mode)
    frames = [int(value) for value in args.frames.split(",") if value]
    if not frames:
        raise RuntimeError("No render frames requested")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for frame in frames:
        if not int(shot["frame_start"]) <= frame <= int(shot["frame_end"]):
            raise RuntimeError(f"Requested frame {frame} is outside the shot range")
        bpy.context.scene.frame_set(frame)
        bpy.context.scene.render.filepath = str(args.output_dir / f"frame_{frame:06d}.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"NPR_SCENE_LOADER_ERROR: {exc}", file=sys.stderr)
        raise
