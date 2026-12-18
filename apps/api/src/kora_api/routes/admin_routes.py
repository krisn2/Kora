"""Admin ops API endpoints (/api/admin/*) protected by hashed admin API key."""

from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from kora_api.auth.deps import get_storage, require_admin_actor
from kora_compliance.dnc import add_to_dnc, list_dnc, remove_from_dnc
from kora_shared.models import AdminAuditLog, AgentTemplate, FeatureFlag
from kora_shared.validation import is_valid_e164
from kora_storage.protocols import StorageBundle

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UpsertTemplateRequest(BaseModel):
    key: str = Field(min_length=2, max_length=80)
    vertical: str = "agency"
    name: str = Field(min_length=2, max_length=120)
    description: str | None = None
    default_persona_prompt: str | None = None
    literal_greeting_template: str | None = None
    default_tools: list[str] = Field(default_factory=list)
    active: bool = True
    visibility: Literal["public", "private"] = "public"
    owner_org_id: str | None = None


class UpsertFlagRequest(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    org_id: str = ""
    enabled: bool
    description: str | None = None


class AddDncRequest(BaseModel):
    phone_number: str
    reason: str | None = None
    source: str = "manual"


@router.get("/orgs")
async def admin_list_orgs(
    _actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    orgs = await storage.orgs.list_orgs(limit=200)
    return {"orgs": [o.model_dump(mode="json") for o in orgs]}


@router.get("/agent-templates")
async def admin_list_templates(
    _actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    items = await storage.agents.list_templates(active_only=False)
    return {"templates": [t.model_dump(mode="json") for t in items]}


@router.post("/agent-templates", status_code=status.HTTP_201_CREATED)
async def admin_upsert_template(
    body: UpsertTemplateRequest,
    actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    tpl = AgentTemplate(
        key=body.key,
        vertical=body.vertical,
        name=body.name,
        description=body.description,
        default_persona_prompt=body.default_persona_prompt,
        literal_greeting_template=body.literal_greeting_template,
        default_tools=body.default_tools,
        active=body.active,
        visibility=body.visibility,
        owner_org_id=body.owner_org_id,
    )
    saved = await storage.agents.upsert_template(tpl)
    await storage.admin.append_audit_log(
        AdminAuditLog(
            id=f"aud_{uuid4().hex[:12]}",
            actor=actor,
            action="agent_template.upserted",
            detail={"key": saved.key},
        )
    )
    return {"template": saved.model_dump(mode="json")}


@router.get("/flags")
async def admin_list_flags(
    _actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    flags = await storage.feature_flags.list_flags()
    return {"flags": [f.model_dump(mode="json") for f in flags]}


@router.post("/flags")
async def admin_upsert_flag(
    body: UpsertFlagRequest,
    actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    saved = await storage.feature_flags.upsert_flag(
        FeatureFlag(
            id=f"flg_{uuid4().hex[:12]}",
            key=body.key,
            org_id=body.org_id,
            enabled=body.enabled,
            description=body.description,
        )
    )
    await storage.admin.append_audit_log(
        AdminAuditLog(
            id=f"aud_{uuid4().hex[:12]}",
            actor=actor,
            action="flag.upserted",
            detail={"key": saved.key, "org_id": saved.org_id, "enabled": saved.enabled},
        )
    )
    return {"flag": saved.model_dump(mode="json")}


@router.delete("/flags/{flag_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_flag(
    flag_id: str,
    actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await storage.feature_flags.delete_flag(flag_id)
    await storage.admin.append_audit_log(
        AdminAuditLog(
            id=f"aud_{uuid4().hex[:12]}",
            actor=actor,
            action="flag.deleted",
            detail={"id": flag_id},
        )
    )


@router.get("/dnc")
async def admin_list_dnc(
    _actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    entries = await list_dnc(storage.compliance)
    return {"entries": [e.model_dump(mode="json") for e in entries]}


@router.post("/dnc", status_code=status.HTTP_201_CREATED)
async def admin_add_dnc(
    body: AddDncRequest,
    actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    if not is_valid_e164(body.phone_number):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="phone_number must be valid E.164",
        )
    entry = await add_to_dnc(
        storage.compliance, body.phone_number, reason=body.reason, source=body.source
    )
    await storage.admin.append_audit_log(
        AdminAuditLog(
            id=f"aud_{uuid4().hex[:12]}",
            actor=actor,
            action="dnc.added",
            detail={"phone_number": body.phone_number},
        )
    )
    return {"entry": entry.model_dump(mode="json")}


@router.delete("/dnc/{phone_number}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_remove_dnc(
    phone_number: str,
    actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await remove_from_dnc(storage.compliance, phone_number)
    await storage.admin.append_audit_log(
        AdminAuditLog(
            id=f"aud_{uuid4().hex[:12]}",
            actor=actor,
            action="dnc.removed",
            detail={"phone_number": phone_number},
        )
    )


@router.get("/compliance/overview")
async def admin_compliance_overview(
    _actor: Annotated[str, Depends(require_admin_actor)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    dnc_entries = await list_dnc(storage.compliance, limit=500)
    guardrails = await storage.compliance.list_guardrail_events(limit=200)
    return {
        "dnc_count": len(dnc_entries),
        "guardrail_event_count": len(guardrails),
        "recent_guardrail_events": [g.model_dump(mode="json") for g in guardrails[:20]],
    }

