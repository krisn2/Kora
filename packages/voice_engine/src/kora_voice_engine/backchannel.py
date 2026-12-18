"""Pure mid-utterance backchannel gate ported from kora-main."""

from dataclasses import dataclass

BACKCHANNEL_FLAG = "backchannels"
BACKCHANNEL_MIN_UTTERANCE_MS = 2500
BACKCHANNEL_MIN_GAP_MS = 4000
BACKCHANNEL_LINES: tuple[str, ...] = ("Mm-hm.", "Right.", "Okay.")


@dataclass(frozen=True)
class BackchannelDecisionInput:
    enabled: bool
    agent_is_speaking: bool
    speech_final: bool
    has_text: bool
    utterance_ms: int
    ms_since_last_backchannel: int | None


def should_backchannel(inp: BackchannelDecisionInput) -> bool:
    if not inp.enabled:
        return False
    if inp.agent_is_speaking:
        return False
    if inp.speech_final:
        return False
    if not inp.has_text:
        return False
    if inp.utterance_ms < BACKCHANNEL_MIN_UTTERANCE_MS:
        return False
    return not (
        inp.ms_since_last_backchannel is not None
        and inp.ms_since_last_backchannel < BACKCHANNEL_MIN_GAP_MS
    )

