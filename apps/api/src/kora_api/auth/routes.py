"""Custom JWT + Argon2id auth routes (/api/auth/*) — zero Supabase."""

from datetime import timedelta
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from kora_api.auth.deps import AuthContext, get_app_settings, get_current_auth, get_storage
from kora_api.auth.security import (
    create_access_token,
    generate_opaque_token,
    hash_api_key,
    hash_password,
    verify_password,
)
from kora_shared.config import Settings
from kora_shared.errors import ConflictError
from kora_shared.models import Organization, OrgMember, RefreshTokenRecord, User, utc_now
from kora_storage.protocols import StorageBundle

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Allows RFC/internal domains such as .local for seeded local dev accounts.
_EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=_EMAIL_PATTERN)
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=120)
    org_name: str | None = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=_EMAIL_PATTERN)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: dict[str, str | None]
    org_id: str


async def _issue_token_pair(
    *,
    user: User,
    org_id: str,
    role: str,
    settings: Settings,
    storage: StorageBundle,
) -> TokenResponse:
    access_token = create_access_token(
        user_id=user.id,
        org_id=org_id,
        email=user.email,
        role=role,
        settings=settings,
    )
    raw_refresh, refresh_hash = generate_opaque_token("wkr")
    await storage.users.store_refresh_token(
        RefreshTokenRecord(
            id=str(uuid4()),
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=utc_now() + timedelta(seconds=settings.jwt_refresh_ttl_seconds),
        )
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=settings.jwt_access_ttl_seconds,
        user={"id": user.id, "email": user.email, "full_name": user.full_name},
        org_id=org_id,
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> TokenResponse:
    user = User(
        id=f"usr_{uuid4().hex}",
        email=str(body.email).strip().lower(),
        full_name=body.full_name,
        password_hash=hash_password(body.password),
    )
    try:
        user = await storage.users.create_user(user)
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    org = Organization(
        id=f"org_{uuid4().hex}",
        name=body.org_name.strip() if body.org_name else None,
        vertical="agency",
        contact_email=user.email,
    )
    member = OrgMember(
        id=f"mem_{uuid4().hex}",
        user_id=user.id,
        org_id=org.id,
        role="owner",
        email=user.email,
    )
    org, member = await storage.orgs.create_org_with_owner(org, member)
    return await _issue_token_pair(
        user=user, org_id=org.id, role=member.role, settings=settings, storage=storage
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> TokenResponse:
    user = await storage.users.get_by_email(str(body.email))
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password"
        )
    member = await storage.orgs.get_member_by_user(user.id)
    if not member:
        org = Organization(id=f"org_{uuid4().hex}", vertical="agency", contact_email=user.email)
        member = OrgMember(
            id=f"mem_{uuid4().hex}", user_id=user.id, org_id=org.id, role="owner", email=user.email
        )
        org, member = await storage.orgs.create_org_with_owner(org, member)
    return await _issue_token_pair(
        user=user, org_id=member.org_id, role=member.role, settings=settings, storage=storage
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_tokens(
    body: RefreshRequest,
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> TokenResponse:
    token_hash = hash_api_key(body.refresh_token)
    rec = await storage.users.get_refresh_token(token_hash)
    if not rec or rec.revoked_at is not None or rec.expires_at <= utc_now():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token"
        )
    user = await storage.users.get_by_id(rec.user_id)
    member = await storage.orgs.get_member_by_user(rec.user_id) if user else None
    if not user or not member:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable")
    await storage.users.revoke_refresh_token(token_hash)
    return await _issue_token_pair(
        user=user, org_id=member.org_id, role=member.role, settings=settings, storage=storage
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    body: RefreshRequest,
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await storage.users.revoke_refresh_token(hash_api_key(body.refresh_token))


@router.get("/me")
async def auth_me(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    org = await storage.orgs.get_org(auth.org_id)
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return {
        "user": {"id": auth.user_id, "email": auth.email},
        "role": auth.role,
        "org_id": org.id,
        "needs_onboarding": not (org.name and org.name.strip()),
    }

