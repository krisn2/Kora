"""Pure call-health classification and estimated per-call cost calculation."""

from dataclasses import dataclass

from kora_shared.enums import CallHealthStatus

DEAD_AIR_DEGRADED_MS = 1200
DEAD_AIR_SILENT_MS = 8000
LLM_TTFT_DEGRADED_MS = 2500
STT_CONNECT_DEGRADED_MS = 700
MAX_TURN_V2V_DEGRADED_MS = 2000


@dataclass(frozen=True)
class CallHealthInput:
    final_status: str
    answered: bool
    turn_count: int
    transcript_count: int
    caller_transcript_count: int
    had_disposition: bool
    stt_connect_ms: int | None = None
    llm_ttft_ms: int | None = None
    tts_first_byte_ms: int | None = None
    pickup_to_first_audio_ms: int | None = None
    stt_reconnect_count: int = 0
    provider_failover_count: int = 0
    max_turn_v2v_ms: int | None = None
    had_fabricated_capture: bool = False
    had_undelivered_outcome: bool = False


@dataclass(frozen=True)
class CallHealthResult:
    status: CallHealthStatus
    reasons: list[str]


def classify_call_health(inp: CallHealthInput) -> CallHealthResult:
    if not inp.answered:
        return CallHealthResult(status=CallHealthStatus.HEALTHY, reasons=[])

    reasons: list[str] = []
    silent = False

    if inp.turn_count == 0 or inp.transcript_count == 0:
        silent = True
        reasons.append("Agent produced no conversational turns")
    if inp.pickup_to_first_audio_ms is not None:
        if inp.pickup_to_first_audio_ms >= DEAD_AIR_SILENT_MS:
            silent = True
            reasons.append(f"Dead air before first audio ({inp.pickup_to_first_audio_ms}ms)")
        elif inp.pickup_to_first_audio_ms >= DEAD_AIR_DEGRADED_MS:
            reasons.append(f"Slow pickup-to-audio ({inp.pickup_to_first_audio_ms}ms)")

    if inp.caller_transcript_count == 0 and inp.turn_count > 0:
        reasons.append("No caller speech transcribed during answered call")

    if inp.stt_connect_ms is not None and inp.stt_connect_ms >= STT_CONNECT_DEGRADED_MS:
        reasons.append(f"Slow STT connect ({inp.stt_connect_ms}ms)")
    if inp.llm_ttft_ms is not None and inp.llm_ttft_ms >= LLM_TTFT_DEGRADED_MS:
        reasons.append(f"Slow LLM first token ({inp.llm_ttft_ms}ms)")
    if inp.max_turn_v2v_ms is not None and inp.max_turn_v2v_ms >= MAX_TURN_V2V_DEGRADED_MS:
        reasons.append(f"High turn voice-to-voice latency ({inp.max_turn_v2v_ms}ms)")
    if inp.provider_failover_count > 0:
        reasons.append(f"Mid-call provider failover ({inp.provider_failover_count})")
    if inp.stt_reconnect_count > 1:
        reasons.append(f"Repeated STT reconnects ({inp.stt_reconnect_count})")
    if inp.had_fabricated_capture:
        reasons.append("Refused fabricated field capture")
    if inp.had_undelivered_outcome:
        reasons.append("Promised outcome was not delivered")

    if silent:
        return CallHealthResult(status=CallHealthStatus.SILENT_FAILURE, reasons=reasons)
    if reasons:
        return CallHealthResult(status=CallHealthStatus.DEGRADED, reasons=reasons)
    return CallHealthResult(status=CallHealthStatus.HEALTHY, reasons=[])


_PROVIDER_CENTS_PER_MIN: dict[str, float] = {
    "deepgram": 0.43,
    "sarvam": 0.50,
    "elevenlabs": 1.80,
    "cartesia": 0.70,
    "gateway": 0.25,
    "litellm": 0.25,
    "mock": 0.0,
}


def estimate_call_cost_cents(
    *,
    duration_seconds: float,
    stt_provider: str | None,
    tts_provider: str | None,
    llm_provider: str | None,
) -> float | None:
    if duration_seconds <= 0:
        return None
    if stt_provider == "mock" and tts_provider == "mock":
        return 0.0
    minutes = duration_seconds / 60.0
    rate = (
        _PROVIDER_CENTS_PER_MIN.get(stt_provider or "deepgram", 0.5)
        + _PROVIDER_CENTS_PER_MIN.get(tts_provider or "cartesia", 0.7)
        + _PROVIDER_CENTS_PER_MIN.get(llm_provider or "litellm", 0.25)
    )
    return round(minutes * rate, 2)

