"""Mock TTS service emitting 8 kHz PCM16 tone bursts in 20 ms chunks."""

import asyncio
import math
import struct
from collections.abc import AsyncGenerator
from typing import Any

from pipecat.frames.frames import (
    Frame,
    InterruptionFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.tts_service import TTSService


def _pcm16_sine(duration_ms: int = 20, freq_hz: float = 340.0, amplitude: int = 2000) -> bytes:
    samples = max(1, int(8000 * duration_ms / 1000))
    buf = bytearray(samples * 2)
    for i in range(samples):
        val = int(amplitude * math.sin(2.0 * math.pi * freq_hz * i / 8000.0))
        struct.pack_into("<h", buf, i * 2, val)
    return bytes(buf)


class MockTTSService(TTSService):
    """Synthesizes deterministic 8 kHz PCM16 chunks and aborts cleanly on InterruptionFrame."""

    def __init__(
        self, *, chunk_delay_ms: int = 5, chunks_per_utterance: int = 8, **kwargs: Any
    ) -> None:
        super().__init__(sample_rate=8000, **kwargs)
        self._chunk_delay_s = max(0.0, chunk_delay_ms / 1000.0)
        self._chunks_per_utterance = chunks_per_utterance
        self._interrupted = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        if isinstance(frame, InterruptionFrame):
            self._interrupted = True
        await super().process_frame(frame, direction)

    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame | None, None]:
        self._interrupted = False
        yield TTSStartedFrame(context_id=context_id)
        num_chunks = max(2, min(self._chunks_per_utterance, max(2, len(text) // 12)))
        chunk_bytes = _pcm16_sine(duration_ms=20)
        for _ in range(num_chunks):
            if self._interrupted:
                break
            yield TTSAudioRawFrame(
                audio=chunk_bytes,
                sample_rate=8000,
                num_channels=1,
                context_id=context_id,
            )
            if self._chunk_delay_s > 0:
                await asyncio.sleep(self._chunk_delay_s)
        yield TTSStoppedFrame(context_id=context_id)
