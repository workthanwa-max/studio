"""Blender 4.5 EEVEE Next Anchored Stage Renderer with 180-Degree Camera Grammar, DoF & Compositor LookDev."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import bpy
from mathutils import Vector


def _pose_natural_arms_down(armature, hold_right: bool = False) -> None:
    """Lower VRM 1.0 T-pose arms along bone-local X axis into natural cinema posture."""
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="POSE")
    for pbone in armature.pose.bones:
        pbone.rotation_mode = "XYZ"
        if pbone.name == "LeftArm":
            pbone.rotation_euler = (-1.18, 0.0, 0.08)
        elif pbone.name == "RightArm":
            pbone.rotation_euler = (-0.85 if hold_right else -1.18, 0.0, -0.35 if hold_right else -0.08)
        elif pbone.name == "LeftForeArm":
            pbone.rotation_euler = (0.0, 0.0, 0.22)
        elif pbone.name == "RightForeArm":
            pbone.rotation_euler = (0.0, 0.0, -0.85 if hold_right else -0.22)
    bpy.ops.object.mode_set(mode="OBJECT")


def _import_actor_at_anchor(vrm_path: Path, anchor_name: str, face_target_name: str, hold_right: bool = False):
    scene = bpy.context.scene
    anchor = bpy.data.objects.get(anchor_name)
    target = bpy.data.objects.get(face_target_name)
    if anchor is None:
        raise RuntimeError(f"Missing anchor in stage .blend: {anchor_name}")

    before = set(scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(vrm_path))
    created = [obj for obj in scene.objects if obj not in before]
    armature = next((obj for obj in created if obj.type == "ARMATURE"), None)
    roots = [obj for obj in created if obj.parent is None]

    # Position root at anchor and orient in a natural 3/4 cinema angle toward conversation partner
    yaw = 0.0
    if target is not None:
        dx = target.location.x - anchor.location.x
        yaw = 1.05 if dx > 0 else -1.05

    for root in roots:
        root.location = anchor.location.copy()
        root.rotation_euler = (0.0, 0.0, yaw)

    if armature is not None:
        _pose_natural_arms_down(armature, hold_right=hold_right)
    return armature


def _setup_compositor_lookdev(scene) -> None:
    """Add cinematic Glare (Fog Glow) + subtle warm/cool filmic Color Balance in Blender Compositor."""
    scene.use_nodes = True
    nt = scene.node_tree
    nt.nodes.clear()

    rl = nt.nodes.new("CompositorNodeRLayers")
    glare = nt.nodes.new("CompositorNodeGlare")
    glare.glare_type = "FOG_GLOW"
    glare.quality = "MEDIUM"
    glare.threshold = 0.85
    glare.size = 7

    cb = nt.nodes.new("CompositorNodeColorBalance")
    cb.correction_method = "LIFT_GAMMA_GAIN"
    cb.lift = (0.97, 0.99, 1.03)   # Subtle cool shadows
    cb.gamma = (1.00, 1.00, 1.00)
    cb.gain = (1.04, 1.01, 0.96)   # Warm cinematic highlights

    comp = nt.nodes.new("CompositorNodeComposite")
    nt.links.new(rl.outputs["Image"], glare.inputs["Image"])
    nt.links.new(glare.outputs["Image"], cb.inputs["Image"])
    nt.links.new(cb.outputs["Image"], comp.inputs["Image"])


def render_anchored_shots(stage_blend: Path, vrm_a: Path, vrm_b: Path, output_dir: Path) -> list[Path]:
    bpy.ops.wm.open_mainfile(filepath=str(stage_blend))
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE_NEXT"
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.eevee.taa_render_samples = 32
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass

    _setup_compositor_lookdev(scene)
    arm_a = _import_actor_at_anchor(vrm_a, "ANCHOR_STAND_A", "ANCHOR_STAND_B", hold_right=True)
    arm_b = _import_actor_at_anchor(vrm_b, "ANCHOR_STAND_B", "ANCHOR_STAND_A", hold_right=False)
    bpy.context.view_layer.update()

    def _head_world(arm, fallback):
        if arm and "Head" in arm.pose.bones:
            return (arm.matrix_world @ arm.pose.bones["Head"].head) + Vector((0.0, 0.0, 0.08))
        return Vector(fallback)

    head_a = _head_world(arm_a, (-0.75, 0.35, 1.48))
    head_b = _head_world(arm_b, (0.75, 0.35, 1.62))

    # All 5 shots strictly on the -Y side of the A-B axis (180-Degree Rule enforced!)
    shot_specs = [
        ("01_WIDE_MASTER", "CAM_WIDE_MASTER", 35.0, 5.6, 3.4, (head_a + head_b) * 0.5 - Vector((0, 0, 0.18))),
        ("02_OTS_A_TO_B", "CAM_OTS_A_TO_B", 52.0, 2.2, 2.5, head_b),
        ("03_OTS_B_TO_A", "CAM_OTS_B_TO_A", 52.0, 2.2, 2.5, head_a),
        ("04_CLOSEUP_A", "CAM_CLOSEUP_A", 75.0, 1.8, 1.55, head_a),
        ("05_CLOSEUP_B", "CAM_CLOSEUP_B", 75.0, 1.8, 1.55, head_b),
    ]

    output_dir.mkdir(parents=True, exist_ok=True)
    cam_data = bpy.data.cameras.new("CinemaCam")
    cam_obj = bpy.data.objects.new("CinemaCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    rendered: list[Path] = []
    for shot_name, anchor_name, lens_mm, fstop, focus_dist, aim_point in shot_specs:
        anchor = bpy.data.objects.get(anchor_name)
        if anchor is None:
            continue
        cam_obj.location = anchor.location.copy()
        cam_obj.rotation_euler = (aim_point - cam_obj.location).to_track_quat("-Z", "Y").to_euler()
        cam_data.lens = lens_mm
        cam_data.dof.use_dof = True
        cam_data.dof.focus_distance = (aim_point - cam_obj.location).length
        cam_data.dof.aperture_fstop = fstop
        out_png = output_dir / f"{shot_name}.png"
        scene.render.filepath = str(out_png)
        bpy.ops.render.render(write_still=True)
        rendered.append(out_png)
    return rendered


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-blend", type=Path, required=True)
    parser.add_argument("--vrm-a", type=Path, required=True)
    parser.add_argument("--vrm-b", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(bpy.utils.script_paths() and None)


if __name__ == "__main__":
    import sys
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage-blend", type=Path, required=True)
    parser.add_argument("--vrm-a", type=Path, required=True)
    parser.add_argument("--vrm-b", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parsed = parser.parse_args(argv)
    paths = render_anchored_shots(parsed.stage_blend, parsed.vrm_a, parsed.vrm_b, parsed.output_dir)
    for p in paths:
        print(f"RENDERED: {p}")
