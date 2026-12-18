"""Pipecat voice call pipeline: audio pre-filter, barge-in gate, agent turn loop, and runner."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from fastapi import WebSocket
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    ClientConnectedFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    OutputTransportMessageUrgentFrame,
    TextFrame,
    TranscriptionFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    VADUserStartedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.workers.runner import WorkerRunner
from kora_providers.interfaces import LlmClientProtocol, LlmToolSpec

from kora_voice_engine.barge_in import BargeInDecisionInput, decide_barge_in
from kora_voice_engine.guards import scrub_spoken_text
from kora_voice_engine.hotpath.filters import RollingNoiseFilter, WindHighPassFilter
from kora_voice_engine.telemetry import VoiceTracer
from kora_voice_engine.turn_detection import (
    CompositeTurnDetector,
    HeuristicTurnDetector,
    TurnEndDetector,
    TurnEndInput,
)


class AudioDenoiseProcessor(FrameProcessor):
    """Applies optional wind high-pass and rolling-RMS noise gate on inbound PCM16 audio."""

    def __init__(
        self,
        *,
        enable_wind_filter: bool = False,
        enable_noise_filter: bool = False,
        name: str | None = None,
    ) -> None:
        super().__init__(name=name)
        self._wind = WindHighPassFilter() if enable_wind_filter else None
        self._noise = RollingNoiseFilter() if enable_noise_filter else None

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame) and direction == FrameDirection.DOWNSTREAM:
            audio = frame.audio
            if self._wind is not None:
                audio = self._wind.apply_pcm16(audio)
            if self._noise is not None:
                audio = self._noise.apply_pcm16(audio)
            if audio is not frame.audio:
                frame = InputAudioRawFrame(
                    audio=audio,
                    sample_rate=frame.sample_rate,
                    num_channels=frame.num_channels,
                )
        await self.push_frame(frame, direction)


class BargeInTurnProcessor(FrameProcessor):
    """Enforces persistence-gated barge-in and mid-thought turn buffering."""

    def __init__(
        self,
        *,
        turn_detector: TurnEndDetector | None = None,
        mid_thought_hold_ms: int = 350,
        name: str | None = None,
    ) -> None:
        super().__init__(name=name)
        self._agent_speaking = False
        self._barge_in_streak = 0
        self._turn_detector = turn_detector or CompositeTurnDetector(HeuristicTurnDetector())
        self._mid_thought_hold_s = mid_thought_hold_ms / 1000.0
        self._buffered_parts: list[str] = []
        self._flush_task: asyncio.Task[None] | None = None

    def _cancel_flush(self) -> None:
        if self._flush_task and not self._flush_task.done():
            self._flush_task.cancel()
        self._flush_task = None

    async def _trigger_barge_in(self) -> None:
        self._agent_speaking = False
        self._barge_in_streak = 0
        await self.push_frame(InterruptionFrame(), FrameDirection.UPSTREAM)
        await self.push_frame(InterruptionFrame(), FrameDirection.DOWNSTREAM)

    async def _schedule_flush(self, user_id: str) -> None:
        self._cancel_flush()

        async def _flush() -> None:
            await asyncio.sleep(self._mid_thought_hold_s)
            if self._buffered_parts:
                combined = " ".join(self._buffered_parts).strip()
                self._buffered_parts.clear()
                if combined:
                    await self.push_frame(
                        TranscriptionFrame(
                            text=combined,
                            user_id=user_id,
                            timestamp=str(time.time()),
                            finalized=True,
                        ),
                        FrameDirection.DOWNSTREAM,
                    )

        self._flush_task = asyncio.create_task(_flush())

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, (TTSStartedFrame, BotStartedSpeakingFrame)):
            self._agent_speaking = True
            self._barge_in_streak = 0
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, (TTSStoppedFrame, BotStoppedSpeakingFrame)):
            self._agent_speaking = False
            self._barge_in_streak = 0
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, VADUserStartedSpeakingFrame):
            decision = decide_barge_in(
                BargeInDecisionInput(
                    agent_is_speaking=self._agent_speaking,
                    text="",
                    prior_streak=self._barge_in_streak,
                    vad="speech_started",
                )
            )
            self._barge_in_streak = decision.next_streak
            if decision.fire:
                await self._trigger_barge_in()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, InterimTranscriptionFrame):
            decision = decide_barge_in(
                BargeInDecisionInput(
                    agent_is_speaking=self._agent_speaking,
                    text=frame.text,
                    prior_streak=self._barge_in_streak,
                )
            )
            self._barge_in_streak = decision.next_streak
            if decision.fire:
                await self._trigger_barge_in()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM:
            if self._agent_speaking:
                decision = decide_barge_in(
                    BargeInDecisionInput(
                        agent_is_speaking=True,
                        text=frame.text,
                        prior_streak=self._barge_in_streak,
                    )
                )
                self._barge_in_streak = decision.next_streak
                if decision.fire or len(frame.text.strip()) > 0:
                    await self._trigger_barge_in()

            self._cancel_flush()
            text = frame.text.strip()
            if not text:
                return
            self._buffered_parts.append(text)
            combined = " ".join(self._buffered_parts).strip()
            verdict = await self._turn_detector.decide(TurnEndInput(text=combined))
            if not verdict.done and len(self._buffered_parts) == 1:
                await self._schedule_flush(frame.user_id)
                return

            self._buffered_parts.clear()
            await self.push_frame(
                TranscriptionFrame(
                    text=combined,
                    user_id=frame.user_id,
                    timestamp=frame.timestamp,
                    finalized=True,
                ),
                direction,
            )
            return

        if isinstance(frame, (EndFrame, CancelFrame)):
            self._cancel_flush()

        await self.push_frame(frame, direction)


ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class VoiceSessionContext:
    call_sid: str
    call_id: str | None = None
    org_id: str | None = None
    persona_prompt: str = "You are a helpful AI voice assistant."
    greeting_text: str = "Hello! Thanks for calling. How can I help you today?"
    llm_model: str = "mock/voice-agent"
    llm_fallback_models: list[str] = field(default_factory=list)
    emit_sandbox_events: bool = False
    tools: list[LlmToolSpec] = field(default_factory=list)
    tool_executor: ToolExecutor | None = None
    tracer: VoiceTracer | None = None
    prompt_version: str = "v1"
    provider: str = "mock"
    direction: str = "inbound"
    on_caller_speech: Callable[[str], Awaitable[None]] | None = None
    on_transcript: Callable[[str, str], Awaitable[None]] | None = None
    on_ended: Callable[[str], Awaitable[None]] | None = None


class VoiceAgentProcessor(FrameProcessor):
    """Handles greeting, LLM streaming turns, tool calls, and clean call termination."""

    def __init__(
        self,
        *,
        llm: LlmClientProtocol,
        session: VoiceSessionContext,
        name: str | None = None,
    ) -> None:
        super().__init__(name=name)
        self._llm = llm
        self._session = session
        self._history: list[dict[str, Any]] = [
            {"role": "system", "content": session.persona_prompt}
        ]
        self._greeted = False
        self._turn_task: asyncio.Task[None] | None = None
        self._ended = False

    async def _speak_text(self, text: str) -> None:
        clean, _ = scrub_spoken_text(text)
        clean = clean.strip()
        if not clean:
            return
        await self.push_frame(LLMFullResponseStartFrame(), FrameDirection.DOWNSTREAM)
        await self.push_frame(TextFrame(text=clean), FrameDirection.DOWNSTREAM)
        await self.push_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)
        self._history.append({"role": "assistant", "content": clean})
        if self._session.emit_sandbox_events:
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={"type": "transcript", "role": "agent", "text": clean}
                ),
                FrameDirection.DOWNSTREAM,
            )
        if self._session.on_transcript:
            await self._session.on_transcript("agent", clean)

    async def _run_greeting(self) -> None:
        if self._greeted:
            return
        self._greeted = True
        if self._session.emit_sandbox_events:
            ready_msg: dict[str, Any] = {"type": "ready"}
            if self._session.call_id:
                ready_msg["call_id"] = self._session.call_id
            await self.push_frame(
                OutputTransportMessageUrgentFrame(message=ready_msg),
                FrameDirection.DOWNSTREAM,
            )
        await self._speak_text(self._session.greeting_text)

    async def _handle_user_turn(self, text: str) -> None:
        if self._ended:
            return
        if self._session.on_caller_speech:
            await self._session.on_caller_speech(text)
        self._history.append({"role": "user", "content": text})
        if self._session.emit_sandbox_events:
            await self.push_frame(
                OutputTransportMessageUrgentFrame(
                    message={"type": "transcript", "role": "caller", "text": text}
                ),
                FrameDirection.DOWNSTREAM,
            )
        if self._session.on_transcript:
            await self._session.on_transcript("caller", text)

        pending_control: tuple[str, str] | None = None
        collected_text: list[str] = []
        started = False
        tracer = self._session.tracer or VoiceTracer(enabled=False)

        with tracer.observe_generation(
            name="voice.agent.turn",
            model=self._session.llm_model,
            prompt_version=self._session.prompt_version,
            messages=self._history,
        ) as gen:
            last_usage: dict[str, int] | None = None
            async for event in self._llm.stream_turn(
                messages=self._history,
                model=self._session.llm_model,
                fallback_models=self._session.llm_fallback_models,
                tools=self._session.tools or None,
            ):
                for tc in event.tool_calls:
                    if self._session.tool_executor is not None:
                        with tracer.observe_span(
                            name=f"voice.tool.{tc.name}", input_data=tc.arguments
                        ) as tool_span:
                            res = await self._session.tool_executor(tc.name, tc.arguments)
                            tool_span.update(output=res)
                        if self._session.emit_sandbox_events:
                            await self.push_frame(
                                OutputTransportMessageUrgentFrame(
                                    message={
                                        "type": "tool_call",
                                        "name": tc.name,
                                        "arguments": tc.arguments,
                                        "result": res,
                                    }
                                ),
                                FrameDirection.DOWNSTREAM,
                            )
                    if tc.name in {"hangUp", "transferToHuman"}:
                        reason = str(tc.arguments.get("reason", tc.name))
                        if pending_control is None or tc.name == "transferToHuman":
                            pending_control = (tc.name, reason)

                if event.text_delta:
                    if not started:
                        started = True
                        await self.push_frame(
                            LLMFullResponseStartFrame(), FrameDirection.DOWNSTREAM
                        )
                    collected_text.append(event.text_delta)
                    await self.push_frame(
                        TextFrame(text=event.text_delta), FrameDirection.DOWNSTREAM
                    )

                if event.usage is not None:
                    last_usage = {
                        "input": event.usage.input_tokens,
                        "output": event.usage.output_tokens,
                        "total": event.usage.input_tokens + event.usage.output_tokens,
                    }

            if started:
                await self.push_frame(LLMFullResponseEndFrame(), FrameDirection.DOWNSTREAM)

            full_reply, _ = scrub_spoken_text("".join(collected_text))
            full_reply = full_reply.strip()
            gen.update(output=full_reply, usage_details=last_usage)
        if full_reply:
            self._history.append({"role": "assistant", "content": full_reply})
            if self._session.emit_sandbox_events:
                await self.push_frame(
                    OutputTransportMessageUrgentFrame(
                        message={"type": "transcript", "role": "agent", "text": full_reply}
                    ),
                    FrameDirection.DOWNSTREAM,
                )
            if self._session.on_transcript:
                await self._session.on_transcript("agent", full_reply)

        if pending_control is not None and not self._ended:
            self._ended = True
            _, reason = pending_control
            await asyncio.sleep(0.05)
            if self._session.emit_sandbox_events:
                await self.push_frame(
                    OutputTransportMessageUrgentFrame(message={"type": "ended", "reason": reason}),
                    FrameDirection.DOWNSTREAM,
                )
            if self._session.on_ended:
                await self._session.on_ended(reason)
            await self.push_frame(EndFrame(), FrameDirection.DOWNSTREAM)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)

        if isinstance(frame, ClientConnectedFrame):
            await self.push_frame(frame, direction)
            await self._run_greeting()
            return

        if isinstance(frame, InterruptionFrame):
            if self._turn_task and not self._turn_task.done():
                self._turn_task.cancel()
            await self.push_frame(frame, direction)
            return

        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM:
            if self._turn_task and not self._turn_task.done():
                self._turn_task.cancel()
            self._turn_task = asyncio.create_task(self._handle_user_turn(frame.text))
            return

        if isinstance(frame, (EndFrame, CancelFrame)):
            self._ended = True
            if self._turn_task and not self._turn_task.done():
                self._turn_task.cancel()

        await self.push_frame(frame, direction)


async def run_ws_voice_pipeline(
    *,
    websocket: WebSocket,
    serializer: FrameSerializer,
    stt: STTService,
    tts: TTSService,
    llm: LlmClientProtocol,
    session: VoiceSessionContext,
    enable_wind_filter: bool = False,
    enable_noise_filter: bool = False,
) -> None:
    """Assemble and run one bounded Pipecat pipeline task for an active WebSocket call."""
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_in_sample_rate=8000,
            audio_out_sample_rate=8000,
            add_wav_header=False,
            serializer=serializer,
        ),
    )

    denoise = AudioDenoiseProcessor(
        enable_wind_filter=enable_wind_filter,
        enable_noise_filter=enable_noise_filter,
    )
    barge_in_gate = BargeInTurnProcessor()
    agent = VoiceAgentProcessor(llm=llm, session=session)

    pipeline = Pipeline(
        [
            transport.input(),
            denoise,
            stt,
            barge_in_gate,
            agent,
            tts,
            transport.output(),
        ]
    )

    worker = PipelineWorker(
        pipeline,
        name=f"call-{session.call_sid or uuid4().hex[:8]}",
        params=PipelineParams(
            audio_in_sample_rate=8000,
            audio_out_sample_rate=8000,
            enable_metrics=True,
        ),
    )

    async def _on_disconnect(_transport: object, _ws: WebSocket) -> None:
        await worker.cancel()

    transport.add_event_handler("on_client_disconnected", _on_disconnect)

    runner = WorkerRunner(handle_sigint=False, handle_sigterm=False)
    await runner.add_workers(worker)
    tracer = session.tracer or VoiceTracer(enabled=False)
    with tracer.observe_call(
        call_sid=session.call_sid,
        org_id=session.org_id,
        provider=session.provider,
        direction=session.direction,
    ):
        await runner.run()

