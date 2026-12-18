"""Slice 2 E2E integration tests: mock call loop over WebSocket (STT -> LLM -> TTS + barge-in)."""

import base64
import json

from fastapi.testclient import TestClient
from kora_api.main import create_app
from kora_shared.config import Settings
from kora_storage.memory.repos import create_memory_storage
from kora_voice_engine.hotpath.mulaw import generate_mulaw_tone


def _make_client() -> tuple[TestClient, object]:
    settings = Settings(
        storage_backend="memory",
        mock_providers=True,
        jwt_secret="test-secret-with-at-least-32-characters-1234",
        admin_api_key="test-admin-key",
    )
    storage = create_memory_storage()
    app = create_app(settings=settings, storage=storage)
    return TestClient(app), storage


def test_test_call_ws_mock_loop_audio_and_barge_in() -> None:
    client, _ = _make_client()
    with client:
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "voice@example.com",
                "password": "StrongPassword123!",
                "org_name": "Acme Voice Co",
            },
        )
        assert reg.status_code == 201
        token_resp = client.post(
            "/api/app/agent-configs/agency-inbound-receptionist/test-call-token",
            headers={"Authorization": f"Bearer {reg.json()['access_token']}"},
            json={},
        )
        assert token_resp.status_code == 200
        ws_path = token_resp.json()["ws_path"]

        with client.websocket_connect(ws_path) as ws:
            seen_types: list[str] = []
            agent_texts: list[str] = []
            audio_frames = 0

            # 1. Read ready + greeting transcript + greeting audio chunks
            for _ in range(15):
                msg = json.loads(ws.receive_text())
                seen_types.append(msg["type"])
                if msg["type"] == "transcript" and msg["role"] == "agent":
                    agent_texts.append(msg["text"])
                if msg["type"] == "audio":
                    audio_frames += 1
                    raw_mulaw = base64.b64decode(msg["audio"])
                    assert len(raw_mulaw) > 0
                if audio_frames >= 2 and agent_texts:
                    break

            assert "ready" in seen_types
            assert len(agent_texts) >= 1
            assert "Acme Voice Co" in agent_texts[0]
            assert audio_frames >= 2

            # 2. Send voiced mu-law frames + silence -> MockSTT -> MockLLM -> MockTTS
            voiced_b64 = base64.b64encode(
                generate_mulaw_tone(duration_ms=20, amplitude=3000)
            ).decode("ascii")
            silence_b64 = base64.b64encode(b"\xff" * 160).decode("ascii")
            for _ in range(3):
                ws.send_text(json.dumps({"type": "media", "audio": voiced_b64}))
            for _ in range(3):
                ws.send_text(json.dumps({"type": "media", "audio": silence_b64}))

            reply_audio = 0
            reply_texts: list[str] = []
            for _ in range(30):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "transcript" and msg["role"] == "agent":
                    reply_texts.append(msg["text"])
                if msg["type"] == "audio":
                    reply_audio += 1
                if reply_texts and reply_audio >= 2:
                    break

            assert len(reply_texts) >= 1
            assert reply_audio >= 2

            # 3. Trigger barge-in during an active agent response and then hang up via goodbye
            ws.send_text(json.dumps({"type": "text", "text": "Tell me about your services?"}))
            saw_caller_turn = False
            for _ in range(50):
                msg = json.loads(ws.receive_text())
                if (
                    msg["type"] == "transcript"
                    and msg.get("role") == "caller"
                    and "services" in msg.get("text", "")
                ):
                    saw_caller_turn = True
                elif saw_caller_turn and msg["type"] == "audio":
                    # Interrupt immediately while TTS for this turn is actively streaming
                    ws.send_text(json.dumps({"type": "text", "text": "Wait, hold on!"}))
                    break
            assert saw_caller_turn is True

            clear_seen = False
            for _ in range(40):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "clear":
                    clear_seen = True
                    break
            assert clear_seen is True

            ws.send_text(json.dumps({"type": "text", "text": "Goodbye, that is all."}))
            ended_seen = False
            for _ in range(40):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "ended":
                    ended_seen = True
                    break
            assert ended_seen is True


def test_twilio_stream_ws_mock_loop() -> None:
    client, storage = _make_client()
    with client, client.websocket_connect("/api/voice/stream/twilio") as ws:
        ws.send_text(json.dumps({"event": "connected", "protocol": "Call"}))
        ws.send_text(
            json.dumps(
                {
                    "event": "start",
                    "start": {
                        "streamSid": "MZ_test_1",
                        "callSid": "CA_test_1",
                        "customParameters": {"from": "+14155550101", "to": "+14155550199"},
                    },
                }
            )
        )
        outbound_media = 0
        for _ in range(15):
            msg = json.loads(ws.receive_text())
            if msg.get("event") == "media":
                outbound_media += 1
                assert msg["streamSid"] == "MZ_test_1"
                assert len(base64.b64decode(msg["media"]["payload"])) > 0
            if outbound_media >= 2:
                break
        assert outbound_media >= 2
        ws.send_text(json.dumps({"event": "stop"}))

    # Call row and greeting transcript persisted
    import asyncio

    rec = asyncio.run(storage.calls.get_call_by_sid("CA_test_1"))  # type: ignore[attr-defined]
    assert rec is not None
    assert rec.from_number == "+14155550101"


def test_voice_pipeline_wires_tools_and_tracing() -> None:
    import asyncio
    from contextlib import contextmanager
    from unittest.mock import patch

    spans: list[tuple[str, str]] = []

    class _FakeSpan:
        def update(self, **_kw: object) -> None:
            pass

    class _FakeClient:
        @contextmanager
        def start_as_current_observation(self, *, as_type: str, name: str, **_kw: object):
            spans.append((as_type, name))
            yield _FakeSpan()

    settings = Settings(
        storage_backend="memory",
        mock_providers=True,
        tracing_enabled=True,
        jwt_secret="test-secret-with-at-least-32-characters-1234",
        admin_api_key="test-admin-key",
    )
    storage = create_memory_storage()
    app = create_app(settings=settings, storage=storage)
    client = TestClient(app)

    with patch("langfuse.get_client", return_value=_FakeClient()), client:
        reg = client.post(
            "/api/auth/register",
            json={
                "email": "tools-ws@example.com",
                "password": "StrongPassword123!",
                "org_name": "Tool Wire Co",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        tct = client.post(
            "/api/app/agent-configs/agency-inbound-receptionist/test-call-token",
            headers={"Authorization": f"Bearer {token}"},
            json={},
        )
        assert tct.status_code == 200
        with client.websocket_connect(tct.json()["ws_path"]) as ws:
            for _ in range(15):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "audio":
                    break
            ws.send_text(json.dumps({"type": "text", "text": "My email is alice@example.com."}))
            for _ in range(30):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "transcript" and msg["role"] == "agent":
                    break
            ws.send_text(json.dumps({"type": "text", "text": "Goodbye."}))
            for _ in range(35):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "ended":
                    break

    assert any(as_type == "span" and name.startswith("voice.call:") for as_type, name in spans)
    assert any(as_type == "generation" and name == "voice.agent.turn" for as_type, name in spans)
    assert any(as_type == "span" and name == "voice.tool.captureField" for as_type, name in spans)
    assert any(as_type == "span" and name == "voice.tool.hangUp" for as_type, name in spans)
    assert asyncio.run(storage.calls.list_org_calls("nonexistent")) == []

