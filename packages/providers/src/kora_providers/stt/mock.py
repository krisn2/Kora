"""Mock STT service for zero-cost local E2E testing and load testing."""

import time
from collections.abc import AsyncGenerator
from typing import Any

import numpy as np
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.stt_service import STTService


class MockSTTService(STTService):
    """Detects voiced PCM16 bursts or injected test frames and emits deterministic transcripts."""

    def __init__(
        self,
        *,
        energy_threshold: float = 200.0,
        min_voiced_chunks: int = 2,
        silence_chunks_to_finalize: int = 2,
        canned_utterance: str = "Hello, I would like to schedule a consultation.",
        **kwargs: Any,
    ) -> None:
        super().__init__(sample_rate=8000, **kwargs)
        self._energy_threshold = energy_threshold
        self._min_voiced_chunks = min_voiced_chunks
        self._silence_chunks_to_finalize = silence_chunks_to_finalize
        self._canned_utterance = canned_utterance
        self._voiced_chunks = 0
        self._silence_chunks = 0
        self._in_speech = False
        self._turn_counter = 0

    @property
    def send_sample_rate(self) -> int:
        return 8000

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM:
            await self.push_frame(frame, direction)
            return
        await super().process_frame(frame, direction)

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame | None, None]:
        if len(audio) < 2:
            yield None
            return

        samples = np.frombuffer(audio[: len(audio) - (len(audio) % 2)], dtype="<i2").astype(
            np.float64
        )
        rms = float(np.sqrt(np.mean(samples * samples))) if len(samples) else 0.0

        if rms >= self._energy_threshold:
            self._silence_chunks = 0
            self._voiced_chunks += 1
            if not self._in_speech:
                self._in_speech = True
                yield UserStartedSpeakingFrame()
            if self._voiced_chunks >= self._min_voiced_chunks:
                yield InterimTranscriptionFrame(
                    text=self._canned_utterance[:12],
                    user_id="caller",
                    timestamp=str(time.time()),
                )
        elif self._in_speech:
            self._silence_chunks += 1
            if self._silence_chunks >= self._silence_chunks_to_finalize:
                self._in_speech = False
                self._voiced_chunks = 0
                self._silence_chunks = 0
                self._turn_counter += 1
                yield TranscriptionFrame(
                    text=self._canned_utterance,
                    user_id="caller",
                    timestamp=str(time.time()),
                    finalized=True,
                )
                yield UserStoppedSpeakingFrame()
                return
        yield None

    async def inject_text_turn(self, text: str) -> None:
        """Helper for deterministic tests using raw text injection."""
        await self.push_frame(
            InputAudioRawFrame(audio=b"\x00\x00" * 160, sample_rate=8000, num_channels=1)
        )
        await self.push_frame(UserStartedSpeakingFrame())
        await self.push_frame(
            TranscriptionFrame(
                text=text,
                user_id="caller",
                timestamp=str(time.time()),
                finalized=True,
            )
        )
        await self.push_frame(UserStoppedSpeakingFrame())
