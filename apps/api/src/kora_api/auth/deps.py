"""FastAPI dependencies for StorageBundle, JWT user/org scoping, and Admin API keys."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status
from kora_api.auth.security import decode_access_token, hash_api_key
from kora_shared.config import Settings, get_settings
from kora_shared.errors import UnauthorizedError
from kora_storage.protocols import StorageBundle


@dataclass
class AuthContext:
    user_id: str
    org_id: str
    email: str
    role: str


def get_app_settings(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or get_settings()


def get_storage(request: Request) -> StorageBundle:
    return request.app.state.storage  # type: ignore[no-any-return]


async def get_current_auth(
    authorization: Annotated[str | None, Header()] = None,
    settings: Annotated[Settings, Depends(get_app_settings)] = None,  # type: ignore[assignment]
) -> AuthContext:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    token = authorization[7:].strip()
    try:
        payload = decode_access_token(token, settings)
    except UnauthorizedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    return AuthContext(
        user_id=str(payload["sub"]),
        org_id=str(payload["org_id"]),
        email=str(payload.get("email", "")),
        role=str(payload.get("role", "owner")),
    )


async def require_admin_actor(
    x_admin_key: Annotated[str | None, Header(alias="X-Admin-Key")] = None,
    authorization: Annotated[str | None, Header()] = None,
    settings: Annotated[Settings, Depends(get_app_settings)] = None,  # type: ignore[assignment]
    storage: Annotated[StorageBundle, Depends(get_storage)] = None,  # type: ignore[assignment]
) -> str:
    raw_key = x_admin_key
    if not raw_key and authorization and authorization.lower().startswith("bearer "):
        raw_key = authorization[7:].strip()
    if not raw_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing admin key")
    if settings.admin_api_key and raw_key == settings.admin_api_key:
        return "env-admin"
    hashed = hash_api_key(raw_key)
    key_record = await storage.admin.resolve_admin_key(hashed)
    if key_record is not None:
        return f"key:{key_record.label}"
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin key")

