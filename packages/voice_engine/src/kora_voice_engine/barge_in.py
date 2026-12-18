"""Pure barge-in gate ported from kora-main/packages/api/src/voice/barge-in.ts."""

from dataclasses import dataclass
from typing import Literal

BARGE_IN_STREAK_REQUIRED = 2
BARGE_IN_MIN_CHARS = 4


@dataclass(frozen=True)
class BargeInDecisionInput:
    agent_is_speaking: bool
    text: str
    prior_streak: int
    vad: Literal["speech_started"] | None = None


@dataclass(frozen=True)
class BargeInDecision:
    fire: bool
    next_streak: int


def decide_barge_in(inp: BargeInDecisionInput) -> BargeInDecision:
    """Decide whether incoming speech/VAD should interrupt active TTS playback."""
    if inp.vad == "speech_started":
        if not inp.agent_is_speaking:
            return BargeInDecision(fire=False, next_streak=0)
        streak = inp.prior_streak + 1
        if streak >= BARGE_IN_STREAK_REQUIRED:
            return BargeInDecision(fire=True, next_streak=0)
        return BargeInDecision(fire=False, next_streak=streak)

    trimmed = inp.text.strip()
    if not inp.agent_is_speaking or not trimmed:
        return BargeInDecision(fire=False, next_streak=0)

    if len(trimmed) >= BARGE_IN_MIN_CHARS:
        return BargeInDecision(fire=True, next_streak=0)

    streak = inp.prior_streak + 1
    if streak >= BARGE_IN_STREAK_REQUIRED:
        return BargeInDecision(fire=True, next_streak=0)
    return BargeInDecision(fire=False, next_streak=streak)

