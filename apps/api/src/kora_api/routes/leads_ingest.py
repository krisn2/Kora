"""External lead ingest endpoint (/api/leads/ingest) with API-key auth & field blocklist."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from kora_api.auth.deps import get_storage
from kora_api.auth.security import hash_api_key
from kora_shared.validation import is_valid_e164, normalize_e164
from kora_storage.protocols import StorageBundle
from kora_voice_engine.provenance import is_prohibited_capture_key

router = APIRouter(prefix="/api/leads", tags=["leads-ingest"])


class LeadIngestRequest(BaseModel):
    phone: str
    name: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    source: str = "api"


@router.post("/ingest", status_code=status.HTTP_201_CREATED)
async def ingest_lead(
    body: LeadIngestRequest,
    storage: Annotated[StorageBundle, Depends(get_storage)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> dict[str, object]:
    raw_key = x_api_key
    if not raw_key and authorization and authorization.lower().startswith("bearer "):
        raw_key = authorization[7:].strip()
    if not raw_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing lead API key")

    key_rec = await storage.leads.resolve_lead_api_key(hash_api_key(raw_key))
    if not key_rec:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid lead API key")

    phone = normalize_e164(body.phone)
    if not is_valid_e164(phone):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="phone must be valid E.164",
        )

    for field_key in body.fields:
        if is_prohibited_capture_key(field_key):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f'Regulated field "{field_key}" is blocked at lead ingest.',
            )

    source = (
        body.source if body.source in {"call", "form", "webhook", "crm", "manual"} else "webhook"
    )
    lead = await storage.leads.upsert_lead(
        key_rec.org_id,
        phone,
        name=body.name,
        fields=body.fields,
        source=source,
    )
    return {"lead": lead.model_dump(mode="json")}

