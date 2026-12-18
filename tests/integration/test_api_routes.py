"""Slice 7 backend integration tests: /api/app/*, /api/voice/*, /api/leads/ingest, /api/admin/*."""

from fastapi.testclient import TestClient
from kora_api.main import create_app
from kora_shared.config import Settings
from kora_storage.memory.repos import create_memory_storage


def _make_client() -> TestClient:
    settings = Settings(
        storage_backend="memory",
        mock_providers=True,
        jwt_secret="test-secret-with-at-least-32-characters-1234",
        admin_api_key="test-admin-key",
        bypass_compliance=True,
    )
    return TestClient(create_app(settings=settings, storage=create_memory_storage()))


def test_full_agency_workspace_api_and_tenant_isolation() -> None:
    with _make_client() as client:
        r1 = client.post(
            "/api/auth/register",
            json={
                "email": "owner1@example.com",
                "password": "Password123!",
                "org_name": "Agency One",
            },
        )
        r2 = client.post(
            "/api/auth/register",
            json={
                "email": "owner2@example.com",
                "password": "Password123!",
                "org_name": "Agency Two",
            },
        )
        h1 = {"Authorization": f"Bearer {r1.json()['access_token']}"}
        h2 = {"Authorization": f"Bearer {r2.json()['access_token']}"}

        # Agent configs & test-chat
        ac = client.get("/api/app/agent-configs", headers=h1)
        assert ac.status_code == 200
        keys = [row["templateKey"] for row in ac.json()["agentConfigs"]]
        assert "agency-inbound-receptionist" in keys
        assert all("shopify" not in k for k in keys)

        chat = client.post(
            "/api/app/agent-configs/agency-inbound-receptionist/test-chat",
            headers=h1,
            json={"messages": [{"role": "user", "content": "I want to schedule an appointment"}]},
        )
        assert chat.status_code == 200 and chat.json()["reply"]

        # KB upload + list
        kb = client.post(
            "/api/app/knowledge-base",
            headers=h1,
            data={"title": "Services", "source_type": "text", "text_content": "24/7 AI answering."},
        )
        assert kb.status_code == 201 and kb.json()["document"]["chunk_count"] == 1

        # Leads + Lead API Key ingest + org isolation
        lkey = client.post("/api/app/leads/api-keys", headers=h1, json={"label": "Web Form"}).json()
        ingest = client.post(
            "/api/leads/ingest",
            headers={"X-API-Key": lkey["key"]},
            json={"phone": "+12125550101", "name": "Jane Doe", "fields": {"company": "Acme"}},
        )
        assert ingest.status_code == 201
        lead_id = ingest.json()["lead"]["id"]

        # Org 2 cannot see Org 1's leads
        assert client.get("/api/app/leads", headers=h2).json()["leads"] == []
        assert len(client.get("/api/app/leads", headers=h1).json()["leads"]) == 1

        # Regulated field blocked at ingest
        bad_ingest = client.post(
            "/api/leads/ingest",
            headers={"X-API-Key": lkey["key"]},
            json={"phone": "+12125550102", "fields": {"ssn": "123-45-6789"}},
        )
        assert bad_ingest.status_code == 422

        # Call lead + verify call appears in Org 1 only
        call_now = client.post(f"/api/app/leads/{lead_id}/call-now", headers=h1)
        assert call_now.status_code == 200
        assert len(client.get("/api/app/calls", headers=h1).json()["calls"]) == 1
        assert len(client.get("/api/app/calls", headers=h2).json()["calls"]) == 0

        # Workflows: AI draft + save + trigger run
        draft = client.post(
            "/api/app/workflows/ai-draft",
            headers=h1,
            json={"description": "Quick 30 min callback with SMS"},
        )
        assert draft.status_code == 200
        save_wf = client.put(
            "/api/app/workflows/agency-lead-followup-v1",
            headers=h1,
            json={"enabled": True, "custom_graph": draft.json()["graph"]},
        )
        assert save_wf.status_code == 200

        # Admin endpoints require key
        assert client.get("/api/admin/compliance/overview").status_code == 401
        ov = client.get("/api/admin/compliance/overview", headers={"X-Admin-Key": "test-admin-key"})
        assert ov.status_code == 200

