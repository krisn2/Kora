"""Slice 1 unit & integration tests: storage, Argon2/JWT auth, and org isolation."""

from fastapi.testclient import TestClient
from kora_api.main import create_app
from kora_shared.config import Settings
from kora_shared.models import Organization, OrgMember
from kora_storage.memory.repos import create_memory_storage


def _make_client() -> TestClient:
    settings = Settings(
        storage_backend="memory",
        mock_providers=True,
        jwt_secret="test-secret-with-at-least-32-characters-1234",
        admin_api_key="test-admin-key",
    )
    storage = create_memory_storage()
    app = create_app(settings=settings, storage=storage)
    return TestClient(app)


def test_register_login_refresh_logout_and_org_isolation() -> None:
    with _make_client() as client:
        reg1 = client.post(
            "/api/auth/register",
            json={
                "email": "alice@example.com",
                "password": "StrongPassword123!",
                "org_name": "Alpha Agency",
            },
        )
        assert reg1.status_code == 201, reg1.text
        data1 = reg1.json()
        assert data1["org_id"].startswith("org_")
        assert data1["access_token"]
        assert data1["refresh_token"]

        # Duplicate email rejected
        dup = client.post(
            "/api/auth/register",
            json={"email": "alice@example.com", "password": "StrongPassword123!"},
        )
        assert dup.status_code == 409

        # Register second user -> separate org
        reg2 = client.post(
            "/api/auth/register",
            json={
                "email": "bob@example.com",
                "password": "StrongPassword123!",
                "org_name": "Beta Corp",
            },
        )
        assert reg2.status_code == 201
        data2 = reg2.json()
        assert data2["org_id"] != data1["org_id"]

        # Login works and returns same org
        login1 = client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "StrongPassword123!"},
        )
        assert login1.status_code == 200
        assert login1.json()["org_id"] == data1["org_id"]

        # /me returns scoped org
        me = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {login1.json()['access_token']}"},
        )
        assert me.status_code == 200
        assert me.json()["org_id"] == data1["org_id"]
        assert me.json()["needs_onboarding"] is False

        # Refresh rotates token and revokes old one
        refreshed = client.post(
            "/api/auth/refresh",
            json={"refresh_token": login1.json()["refresh_token"]},
        )
        assert refreshed.status_code == 200
        old_reuse = client.post(
            "/api/auth/refresh",
            json={"refresh_token": login1.json()["refresh_token"]},
        )
        assert old_reuse.status_code == 401

        # Logout revokes new refresh token
        out = client.post(
            "/api/auth/logout", json={"refresh_token": refreshed.json()["refresh_token"]}
        )
        assert out.status_code == 204
        after_logout = client.post(
            "/api/auth/refresh",
            json={"refresh_token": refreshed.json()["refresh_token"]},
        )
        assert after_logout.status_code == 401


def test_health_and_drain_state() -> None:
    with _make_client() as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200
        client.post("/internal/drain")
        assert client.get("/health/ready").status_code == 503


async def test_memory_state_stores_and_org_creation_idempotency() -> None:
    storage = create_memory_storage()
    org1 = Organization(id="org_a", name="Org A")
    mem1 = OrgMember(id="m1", user_id="u1", org_id="org_a", role="owner")
    o1, m1 = await storage.orgs.create_org_with_owner(org1, mem1)
    o2, m2 = await storage.orgs.create_org_with_owner(
        Organization(id="org_b", name="Org B"),
        OrgMember(id="m2", user_id="u1", org_id="org_b", role="owner"),
    )
    assert o1.id == o2.id == "org_a"
    assert m1.org_id == m2.org_id == "org_a"

    await storage.sessions.set(
        "CA123", {"org_id": "org_a", "persona": "agency-inbound-receptionist"}
    )
    await storage.sessions.update("CA123", {"db_call_id": "call_1"})
    sess = await storage.sessions.get("CA123")
    assert sess is not None and sess["db_call_id"] == "call_1"
    assert await storage.sessions.size() == 1

    assert await storage.rate_limiter.is_rate_limited("org_a:preview", 60, 2) is False
    assert await storage.rate_limiter.is_rate_limited("org_a:preview", 60, 2) is False
    assert await storage.rate_limiter.is_rate_limited("org_a:preview", 60, 2) is True

