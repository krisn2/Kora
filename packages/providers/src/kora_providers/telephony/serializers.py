"""Pipecat FrameSerializers for browser test calls and telephony streams."""

import base64
import json
import time
from dataclasses import dataclass
from typing import Any

from fastapi import WebSocket
from pipecat.audio import g711
from pipecat.frames.frames import (
    AudioRawFrame,
    EndFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    OutputTransportMessageFrame,
    OutputTransportMessageUrgentFrame,
    TranscriptionFrame,
)
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.serializers.exotel import ExotelFrameSerializer
from pipecat.serializers.plivo import PlivoFrameSerializer
from pipecat.serializers.twilio import TwilioFrameSerializer
from kora_shared.enums import TelephonyProvider


@dataclass
class TelephonyStartInfo:
    provider: TelephonyProvider
    stream_sid: str
    call_sid: str
    from_number: str = ""
    to_number: str = ""
    encoding: str = "mulaw"


class BrowserTestCallSerializer(FrameSerializer):
    """JSON WebSocket wire protocol matching kora-main's Preview Drawer test-call client."""

    class InputParams(FrameSerializer.InputParams):
        audio_in_sample_rate: int = 8000
        audio_out_sample_rate: int = 8000

    def __init__(self, params: InputParams | None = None) -> None:
        super().__init__(params or BrowserTestCallSerializer.InputParams())

    async def serialize(self, frame: Frame) -> str | bytes | None:
        if self.should_ignore_frame(frame):
            return None
        if isinstance(frame, InterruptionFrame):
            await self._reset_audio_out()  # type: ignore[no-untyped-call]
            return json.dumps({"type": "clear"})
        if isinstance(frame, AudioRawFrame):
            pcm = await self._resample_audio_out(frame)
            mulaw_bytes = g711.pcm_to_ulaw(pcm)
            return json.dumps(
                {"type": "audio", "audio": base64.b64encode(mulaw_bytes).decode("ascii")}
            )
        if isinstance(frame, (OutputTransportMessageFrame, OutputTransportMessageUrgentFrame)):
            return json.dumps(frame.message)
        return None

    async def deserialize(self, data: str | bytes) -> Frame | None:
        raw = data.decode("utf-8") if isinstance(data, bytes) else data
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return None
        msg_type = msg.get("type")
        if msg_type == "media":
            payload_b64 = str(msg.get("audio", ""))
            if not payload_b64:
                return None
            mulaw_bytes = base64.b64decode(payload_b64)
            pcm_8k = g711.ulaw_to_pcm(mulaw_bytes)
            pcm = await self._resample_audio_in(pcm_8k)
            return InputAudioRawFrame(
                audio=pcm, sample_rate=self._sample_rate or 8000, num_channels=1
            )
        if msg_type == "text":
            text = str(msg.get("text", "")).strip()
            if text:
                return TranscriptionFrame(
                    text=text,
                    user_id="caller",
                    timestamp=str(time.time()),
                    finalized=True,
                )
        if msg_type in {"barge_in", "interrupt"}:
            return InterruptionFrame()
        if msg_type == "stop":
            return EndFrame()
        return None


async def read_telephony_start(
    websocket: WebSocket, provider: TelephonyProvider
) -> TelephonyStartInfo:
    """Read initial connected/start event from Twilio, Plivo, or Exotel WebSocket."""
    for _ in range(5):
        raw = await websocket.receive_text()
        try:
            msg: dict[str, Any] = json.loads(raw)
        except json.JSONDecodeError:
            continue
        event = msg.get("event")
        if event == "connected":
            continue
        if event == "start":
            start = msg.get("start") or {}
            if provider == TelephonyProvider.TWILIO:
                custom = start.get("customParameters") or {}
                return TelephonyStartInfo(
                    provider=provider,
                    stream_sid=str(start.get("streamSid", "")),
                    call_sid=str(start.get("callSid", "")),
                    from_number=str(custom.get("from", "")),
                    to_number=str(custom.get("to", "")),
                )
            if provider == TelephonyProvider.PLIVO:
                return TelephonyStartInfo(
                    provider=provider,
                    stream_sid=str(start.get("streamId", "")),
                    call_sid=str(start.get("callId", "")),
                )
            # Exotel
            media_fmt = start.get("mediaFormat") or start.get("media_format") or {}
            enc = (
                str(media_fmt.get("encoding", "mulaw")) if isinstance(media_fmt, dict) else "mulaw"
            )
            return TelephonyStartInfo(
                provider=provider,
                stream_sid=str(start.get("stream_sid", start.get("streamSid", ""))),
                call_sid=str(start.get("call_sid", start.get("callSid", ""))),
                from_number=str(start.get("from", "")),
                to_number=str(start.get("to", "")),
                encoding=enc,
            )
    return TelephonyStartInfo(provider=provider, stream_sid="mock-stream", call_sid="mock-call")


def create_telephony_serializer(start: TelephonyStartInfo) -> FrameSerializer:
    """Instantiate Pipecat's native serializer for the resolved telephony provider."""
    if start.provider == TelephonyProvider.TWILIO:
        return TwilioFrameSerializer(
            stream_sid=start.stream_sid,
            call_sid=start.call_sid,
            params=TwilioFrameSerializer.InputParams(auto_hang_up=False),
        )
    if start.provider == TelephonyProvider.PLIVO:
        return PlivoFrameSerializer(
            stream_id=start.stream_sid,
            call_id=start.call_sid,
            params=PlivoFrameSerializer.InputParams(auto_hang_up=False),
        )
    return ExotelFrameSerializer(stream_sid=start.stream_sid, call_sid=start.call_sid)

