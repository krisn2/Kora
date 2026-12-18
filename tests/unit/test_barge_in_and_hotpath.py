"""Unit tests for Slice 2 pure audio hot-path, barge-in, backchannel, and turn detection."""

from kora_voice_engine.backchannel import BackchannelDecisionInput, should_backchannel
from kora_voice_engine.barge_in import BargeInDecisionInput, decide_barge_in
from kora_voice_engine.hotpath.filters import RollingNoiseFilter, WindHighPassFilter
from kora_voice_engine.hotpath.mulaw import (
    generate_mulaw_tone,
    mulaw_to_pcm16,
    pcm16_to_mulaw,
)
from kora_voice_engine.turn_detection import (
    BudgetedTurnDetector,
    CompositeTurnDetector,
    HeuristicTurnDetector,
    TurnEndDecision,
    TurnEndInput,
    ends_mid_thought,
)


def test_mulaw_roundtrip_and_tone() -> None:
    mulaw = generate_mulaw_tone(duration_ms=40, freq_hz=440.0, amplitude=3000)
    assert len(mulaw) == 320  # 40ms @ 8kHz = 320 bytes
    pcm = mulaw_to_pcm16(mulaw)
    assert len(pcm) == 640
    reencoded = pcm16_to_mulaw(pcm)
    assert reencoded == mulaw


def test_noise_and_wind_filters_preserve_length() -> None:
    mulaw = generate_mulaw_tone(duration_ms=20, freq_hz=60.0, amplitude=2500)
    hp = WindHighPassFilter()
    nf = RollingNoiseFilter()
    out_hp = hp.apply_mulaw(mulaw)
    out_nf = nf.apply_mulaw(out_hp)
    assert len(out_hp) == len(mulaw)
    assert len(out_nf) == len(mulaw)


def test_barge_in_streak_and_immediate_bypass() -> None:
    # Single short blip while speaking -> does not fire immediately
    d1 = decide_barge_in(BargeInDecisionInput(agent_is_speaking=True, text="uh", prior_streak=0))
    assert d1.fire is False and d1.next_streak == 1

    # Second short hit -> fires
    d2 = decide_barge_in(
        BargeInDecisionInput(agent_is_speaking=True, text="no", prior_streak=d1.next_streak)
    )
    assert d2.fire is True and d2.next_streak == 0

    # Deliberate >= 4 char interruption -> fires immediately
    d3 = decide_barge_in(BargeInDecisionInput(agent_is_speaking=True, text="wait", prior_streak=0))
    assert d3.fire is True

    # VAD + short interim -> fires
    d4 = decide_barge_in(
        BargeInDecisionInput(agent_is_speaking=True, text="", prior_streak=0, vad="speech_started")
    )
    assert d4.fire is False and d4.next_streak == 1
    d5 = decide_barge_in(
        BargeInDecisionInput(agent_is_speaking=True, text="hi", prior_streak=d4.next_streak)
    )
    assert d5.fire is True


def test_backchannel_guardrails() -> None:
    assert (
        should_backchannel(
            BackchannelDecisionInput(
                enabled=True,
                agent_is_speaking=False,
                speech_final=False,
                has_text=True,
                utterance_ms=3000,
                ms_since_last_backchannel=None,
            )
        )
        is True
    )
    assert (
        should_backchannel(
            BackchannelDecisionInput(
                enabled=True,
                agent_is_speaking=True,
                speech_final=False,
                has_text=True,
                utterance_ms=3000,
                ms_since_last_backchannel=None,
            )
        )
        is False
    )


async def test_turn_detection_heuristic_and_budget_fallback() -> None:
    assert ends_mid_thought("So I wanted to ask and") is True
    assert ends_mid_thought("Yes, Tuesday works.") is False

    class SlowRefiner:
        name = "slow"

        async def decide(self, inp: TurnEndInput) -> TurnEndDecision:
            import asyncio

            await asyncio.sleep(0.5)
            return TurnEndDecision(done=False, by="slow")

    heuristic = HeuristicTurnDetector()
    budgeted = BudgetedTurnDetector(SlowRefiner(), heuristic, budget_ms=15)
    comp = CompositeTurnDetector(heuristic, budgeted)

    # Heuristic says incomplete -> skips slow refiner immediately
    r1 = await comp.decide(TurnEndInput(text="Well um"))
    assert r1.done is False and r1.by == "heuristic"

    # Heuristic says complete -> refiner times out -> falls back to heuristic
    r2 = await comp.decide(TurnEndInput(text="Tuesday at 3pm works."))
    assert r2.done is True and r2.by == "heuristic"

