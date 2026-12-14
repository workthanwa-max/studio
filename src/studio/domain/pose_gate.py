"""Pure-domain Automated Pose & T-Pose Sanity Gate for Humanoid rigs."""

from __future__ import annotations

from typing import Any

MIN_NATURAL_ARM_DROP_DEG = 20.0
SUSPICIOUS_TPOSE_ACTIONS = frozenset({"", "tpose", "t_pose", "a_pose", "bind_pose"})


def audit_scene_pose_safety(scene_spec: dict[str, Any]) -> dict[str, Any]:
    """Verify blocking entries have motivated actions and do not leave rigs in robotic T-pose."""
    issues: list[str] = []
    blocking = scene_spec.get("blocking", [])
    for actor in blocking:
        char_id = str(actor.get("character_id", "unknown"))
        action = str(actor.get("action", "")).strip().lower()
        if action in SUSPICIOUS_TPOSE_ACTIONS:
            issues.append(f"{char_id}: action '{action or 'empty'}' เสี่ยงเกิด T-pose แขนค้าง")
        arm_drop = actor.get("arm_drop_deg")
        if arm_drop is not None and float(arm_drop) < MIN_NATURAL_ARM_DROP_DEG:
            issues.append(f"{char_id}: arm_drop_deg={arm_drop} ต่ำกว่า {MIN_NATURAL_ARM_DROP_DEG}° (แขนชูระดับไหล่)")
    return {
        "pose_ok": len(issues) == 0,
        "issues": issues,
    }
