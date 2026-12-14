"""Pure-domain Human Behavior Engine: separates Intent/Emotion decisions from Animation Runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

EmotionState = Literal["neutral", "happy", "sad", "angry", "uneasy", "fear", "surprised"]


@dataclass(frozen=True)
class BehaviorProfile:
    emotion: EmotionState
    motion_speed: float
    posture_tension: float
    head_pitch_deg: float
    eye_contact: float
    blink_rate_per_min: float
    expressions: dict[str, float] = field(default_factory=dict)


EMOTION_PROFILES: dict[str, BehaviorProfile] = {
    "neutral": BehaviorProfile("neutral", 1.0, 0.30, 0.0, 0.65, 16.0, {"neutral": 1.0, "relaxed": 0.2}),
    "happy": BehaviorProfile("happy", 1.08, 0.25, 3.0, 0.85, 18.0, {"happy": 0.8, "relaxed": 0.35}),
    "sad": BehaviorProfile("sad", 0.72, 0.15, -10.0, 0.25, 11.0, {"sad": 0.85}),
    "angry": BehaviorProfile("angry", 1.18, 0.85, -4.0, 0.92, 10.0, {"angry": 0.85}),
    "uneasy": BehaviorProfile("uneasy", 0.88, 0.65, -3.5, 0.35, 24.0, {"sad": 0.4, "angry": 0.1, "surprised": 0.15}),
    "fear": BehaviorProfile("fear", 1.05, 0.92, 2.0, 0.45, 28.0, {"sad": 0.35, "surprised": 0.65}),
    "surprised": BehaviorProfile("surprised", 1.15, 0.70, 4.0, 0.90, 8.0, {"surprised": 0.9}),
}


@dataclass(frozen=True)
class CharacterIntent:
    character_id: str
    goal: str  # e.g., "inspect_ticket", "board_train", "converse", "idle_wait"
    emotion: EmotionState = "neutral"
    target_id: str | None = None


@dataclass(frozen=True)
class RuntimeMotionDirective:
    clip_id: str
    gesture_style: str
    profile: BehaviorProfile
    gaze_target_id: str | None
    enable_auto_blink: bool = True
    enable_breathing: bool = True
    enable_weight_shift: bool = True


def resolve_motion_directive(intent: CharacterIntent) -> RuntimeMotionDirective:
    """Translate high-level AI/Director intent into physical animation runtime parameters."""
    goal = intent.goal.lower()
    if any(tok in goal for tok in ("walk", "board", "move", "approach", "step")):
        clip_id = "walk"
        gesture_style = "board_train" if "board" in goal else "stride"
    elif any(tok in goal for tok in ("hold_ticket", "ticket", "inspect", "show", "read")):
        clip_id = "look_at_object"
        gesture_style = "hold_ticket"
    elif any(tok in goal for tok in ("point_clock", "point", "clock")):
        clip_id = "look_at_object"
        gesture_style = "point_clock"
    elif any(tok in goal for tok in ("turn_head", "turn", "glance")):
        clip_id = "idle"
        gesture_style = "turn_head"
    elif any(tok in goal for tok in ("talk_gesture", "talk", "speak", "converse")):
        clip_id = "idle"
        gesture_style = "talk_gesture"
    else:
        clip_id = "idle"
        gesture_style = "idle"
    profile = EMOTION_PROFILES.get(intent.emotion, EMOTION_PROFILES["neutral"])
    return RuntimeMotionDirective(
        clip_id=clip_id,
        gesture_style=gesture_style,
        profile=profile,
        gaze_target_id=intent.target_id,
    )
