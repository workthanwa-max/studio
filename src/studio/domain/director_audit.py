"""Pure-domain Christopher Nolan Directing Audit (Zero Dead Air, Object Focus, Motivated Action)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import EpisodeProject
from .pose_gate import audit_scene_pose_safety

# Allow authentic cinematic reaction beats / dramatic silence (up to 2.50s); reject only true dead air (> 2.50s)
MAX_DEAD_AIR_SECONDS = 2.50
BASE_PROP_KEYWORDS: tuple[str, ...] = (
    "ตั๋ว", "นาฬิกา", "ประตู", "รถไฟ", "จดหมาย", "กุญแจ", "โทรศัพท์", "แหวน", "ดาบ", "ปืน",
    "ticket", "watch", "clock", "door", "letter", "key", "phone", "ring",
)


def _extract_project_prop_keywords(project: EpisodeProject) -> tuple[str, ...]:
    keywords = set(BASE_PROP_KEYWORDS)
    for asset in project.assets.get("assets", []):
        if asset.get("kind") != "prop":
            continue
        for token in str(asset.get("asset_id", "")).replace("prop-", "").replace("_", "-").split("-"):
            if len(token) >= 3:
                keywords.add(token.lower())
        for kw in asset.get("keywords", []):
            if str(kw).strip():
                keywords.add(str(kw).strip().lower())
    return tuple(sorted(keywords))


@dataclass(frozen=True)
class SceneAudit:
    scene_id: str
    title: str
    dead_air_seconds: float
    dead_air_ok: bool
    motivated_action_ok: bool
    object_focus_ok: bool
    emotional_truth_ok: bool
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "title": self.title,
            "dead_air_seconds": round(self.dead_air_seconds, 3),
            "dead_air_ok": self.dead_air_ok,
            "motivated_action_ok": self.motivated_action_ok,
            "object_focus_ok": self.object_focus_ok,
            "emotional_truth_ok": self.emotional_truth_ok,
            "passed": self.dead_air_ok and self.motivated_action_ok and self.object_focus_ok and self.emotional_truth_ok,
            "warnings": list(self.warnings),
        }


def audit_episode_directing(project: EpisodeProject) -> dict[str, Any]:
    """Audit an episode against the 6 Iron-Law Directing Mandates."""
    timeline = project.timeline
    fps = max(1, int(timeline.get("fps", 30)))
    story_scenes = {s["scene_id"]: s for s in project.story.get("scenes", [])}
    dialogue_by_id = {d["line_id"]: d for d in project.story.get("dialogue", [])}

    has_watcher = any(
        ev.get("actor") == "char-narrator"
        for sc in timeline.get("scenes", [])
        for ev in sc.get("events", [])
    )
    prop_keywords = _extract_project_prop_keywords(project)

    scene_audits: list[SceneAudit] = []
    for timed_scene in timeline.get("scenes", []):
        scene_id = timed_scene["scene_id"]
        story_scene = story_scenes.get(scene_id, {})
        spec = project.scene_specs.get(scene_id, {})
        events = timed_scene.get("events", [])
        scene_start = int(timed_scene["start_frame"])
        scene_end = int(timed_scene["end_frame"])

        speech_events = [
            ev for ev in events
            if ev.get("line_id") or ev.get("action") in {"talk", "voiceover"}
        ]
        last_speech_end = max((int(ev["end_frame"]) for ev in speech_events), default=scene_start)
        dead_air_sec = max(0.0, (scene_end - last_speech_end) / fps)
        dead_air_ok = dead_air_sec <= MAX_DEAD_AIR_SECONDS

        blocking = spec.get("blocking", [])
        actions = [str(b.get("action", "")).strip() for b in blocking if b.get("action")]
        emotions = [str(b.get("emotion", "")).strip() for b in blocking if b.get("emotion")]
        motivated_action_ok = bool(actions) and not all(a == "idle" for a in actions)
        emotional_truth_ok = bool(emotions) and bool(spec.get("camera", {}).get("preset"))

        spoken_text = " ".join(
            str(ev.get("subtitle") or dialogue_by_id.get(ev.get("line_id"), {}).get("text", ""))
            for ev in speech_events
        ).lower()
        mentions_prop = any(kw in spoken_text for kw in prop_keywords)
        cam = spec.get("camera", {})
        has_prop_focus = bool(cam.get("focus_prop")) or cam.get("preset") == "close_up_prop"
        object_focus_ok = (not mentions_prop) or has_prop_focus
        pose_check = audit_scene_pose_safety(spec)
        motivated_action_ok = motivated_action_ok and pose_check["pose_ok"]

        warnings: list[str] = []
        if not dead_air_ok:
            warnings.append(f"Dead Air ท้ายซีน {dead_air_sec:.2f}s (เกินเกณฑ์ {MAX_DEAD_AIR_SECONDS:.2f}s)")
        if not motivated_action_ok:
            warnings.append("ไม่มี Motivated Action ชัดเจน (หรือยืน idle/T-pose)")
        warnings.extend(pose_check["issues"])
        if not object_focus_ok:
            warnings.append("บทพูดเอ่ยถึงสิ่งของสำคัญ แต่กล้องไม่ได้ตั้ง focus_prop / close_up_prop")
        if not emotional_truth_ok:
            warnings.append("ขาดการระบุ emotion หรือ camera preset ที่ชัดเจน")

        scene_audits.append(
            SceneAudit(
                scene_id=scene_id,
                title=story_scene.get("title", scene_id),
                dead_air_seconds=dead_air_sec,
                dead_air_ok=dead_air_ok,
                motivated_action_ok=motivated_action_ok,
                object_focus_ok=object_focus_ok,
                emotional_truth_ok=emotional_truth_ok,
                warnings=tuple(warnings),
            )
        )

    total = max(1, len(scene_audits))
    passed_count = sum(1 for s in scene_audits if s.dead_air_ok and s.motivated_action_ok and s.object_focus_ok and s.emotional_truth_ok)
    score = round((passed_count / total) * 100)
    if not has_watcher:
        score = max(0, score - 15)

    return {
        "episode_id": project.episode["episode_id"],
        "director_standard": "Christopher Nolan Mandate",
        "score": score,
        "has_watcher_narration": has_watcher,
        "total_scenes": len(scene_audits),
        "passed_scenes": passed_count,
        "verdict": "APPROVED" if passed_count == len(scene_audits) and has_watcher else "NEEDS_REVISION",
        "scenes": [s.to_dict() for s in scene_audits],
    }
