"""Milestone 1 verification tests: seeded demo auth, /health, and persisted Demo Call WS."""

import asyncio
import json

from fastapi.testclient import TestClient
from kora_api.main import create_app
from kora_api.seed_templates import seed_defaults
from kora_shared.config import Settings
from kora_storage.memory.repos import create_memory_storage


def _make_app_and_storage() -> tuple[TestClient, object, Settings]:
    settings = Settings(
        storage_backend="memory",
        mock_providers=True,
        seed_demo_user=True,
        jwt_secret="test-secret-with-at-least-32-characters-1234",
        admin_api_key="test-admin-key",
    )
    storage = create_memory_storage()
    app = create_app(settings=settings, storage=storage)
    return TestClient(app), storage, settings


def test_health_and_idempotent_demo_seed_login() -> None:
    client, storage, settings = _make_app_and_storage()
    with client:
        # Re-run seeding to confirm idempotency
        asyncio.run(seed_defaults(storage, settings))  # type: ignore[arg-type]

        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["mock_providers"] is True

        login = client.post(
            "/api/auth/login",
            json={"email": "demo@kora.local", "password": "DemoPass123!"},
        )
        assert login.status_code == 200
        tok = login.json()
        assert tok["user"]["email"] == "demo@kora.local"
        headers = {"Authorization": f"Bearer {tok['access_token']}"}

        me = client.get("/api/app/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["org"]["name"] == "Demo Agency"
        assert me.json()["needsOnboarding"] is False

        agents = client.get("/api/app/agent-configs", headers=headers)
        assert agents.status_code == 200
        receptionist = next(
            r
            for r in agents.json()["agentConfigs"]
            if r["templateKey"] == "agency-inbound-receptionist"
        )
        assert receptionist["config"] is not None
        assert receptionist["config"]["enabled"] is True


def test_demo_call_streams_tool_calls_barge_in_and_persists() -> None:
    client, _storage, _settings = _make_app_and_storage()
    with client:
        login = client.post(
            "/api/auth/login",
            json={"email": "demo@kora.local", "password": "DemoPass123!"},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        token_resp = client.post(
            "/api/app/agent-configs/agency-inbound-receptionist/test-call-token",
            headers=headers,
            json={},
        )
        assert token_resp.status_code == 200
        ws_path = token_resp.json()["ws_path"]

        call_id: str | None = None
        seen_tools: list[str] = []
        saw_clear = False
        saw_ended = False

        with client.websocket_connect(ws_path) as ws:
            for _ in range(15):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "ready":
                    call_id = msg.get("call_id")
                if msg["type"] == "audio":
                    break

            assert call_id is not None

            # Trigger captureField
            ws.send_text(json.dumps({"type": "text", "text": "My email is alice@example.com"}))
            for _ in range(30):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "tool_call":
                    seen_tools.append(msg["name"])
                if msg["type"] == "transcript" and msg["role"] == "agent":
                    break

            # Trigger explicit client barge_in
            ws.send_text(json.dumps({"type": "barge_in"}))
            for _ in range(20):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "clear":
                    saw_clear = True
                    break

            # Trigger setIntent + wait for reply
            ws.send_text(json.dumps({"type": "text", "text": "I want to schedule a consult"}))
            for _ in range(30):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "tool_call":
                    seen_tools.append(msg["name"])
                if msg["type"] == "transcript" and msg["role"] == "agent":
                    break

            # Trigger setDisposition + hangUp
            ws.send_text(json.dumps({"type": "text", "text": "Goodbye, that's all"}))
            for _ in range(40):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "tool_call":
                    seen_tools.append(msg["name"])
                if msg["type"] == "ended":
                    saw_ended = True
                    break

        assert "captureField" in seen_tools
        assert "setIntent" in seen_tools
        assert "setDisposition" in seen_tools
        assert saw_clear is True
        assert saw_ended is True

        detail = client.get(f"/api/app/calls/{call_id}", headers=headers)
        assert detail.status_code == 200
        call_data = detail.json()["call"]
        assert call_data["is_test_call"] is True
        assert call_data["provider"] == "browser-sandbox"
        assert call_data["status"] == "completed"
        assert call_data["intent"] == "purchase_or_booking"
        assert call_data["disposition"] == "interested"

        tr = client.get(f"/api/app/calls/{call_id}/transcript", headers=headers)
        assert tr.status_code == 200
        assert len(tr.json()["transcript"]) >= 4

        tcs = client.get(f"/api/app/calls/{call_id}/tool-calls", headers=headers)
        assert tcs.status_code == 200
        names = {tc["tool_name"] for tc in tcs.json()["toolCalls"]}
        assert {"captureField", "setIntent", "setDisposition", "hangUp"}.issubset(names)

