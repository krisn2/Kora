"""Org-scoped user workspace API (/api/app/*) protected by custom JWT."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from kora_api.auth.deps import AuthContext, get_app_settings, get_current_auth, get_storage
from kora_api.auth.security import generate_opaque_token
from kora_compliance.consent import resolve_disclosure
from kora_compliance.gates import assert_outbound_call_allowed
from kora_providers.llm_litellm import LiteLLMClient, MockLLMClient
from kora_shared.config import Settings
from kora_shared.enums import CallDirection, OrgStatus, TelephonyProvider
from kora_shared.models import (
    CallRecord,
    GuardrailSettings,
    LeadApiKey,
    LeadFieldDef,
    OrgAgentConfig,
    OrgIntegration,
    OrgPhoneNumber,
    OrgWorkflowConfig,
    WebhookOutboxItem,
    WorkflowGraph,
    utc_now,
)
from kora_shared.validation import is_valid_e164, normalize_e164
from kora_storage.protocols import StorageBundle
from kora_voice_engine.kb import (
    LiteLLMEmbeddingClient,
    MockEmbeddingClient,
    extract_text_from_pdf,
    extract_text_from_url,
    ingest_knowledge_document,
)
from kora_voice_engine.prompts import compose_system_prompt
from kora_voice_engine.provenance import is_prohibited_capture_key
from kora_workflows.ai_draft import draft_workflow_graph
from kora_workflows.langgraph_runner import LangGraphWorkflowEngine
from kora_workflows.preview_walker import walk_workflow_preview
from kora_workflows.scaffold import build_blank_workflow_scaffold, validate_workflow_graph

router = APIRouter(prefix="/api/app", tags=["app"])

DEFAULT_AGENCY_INTAKE_FIELDS: list[LeadFieldDef] = [
    LeadFieldDef(key="full_name", label="Full name", type="text", pii_class="contact"),
    LeadFieldDef(key="email", label="Email", type="text", pii_class="contact"),
    LeadFieldDef(key="company", label="Company", type="text"),
    LeadFieldDef(
        key="interest_area",
        label="Service interest",
        type="enum",
        options=["inbound_reception", "lead_qualification", "appointments", "support", "other"],
    ),
    LeadFieldDef(key="callback_time", label="Preferred callback", type="text"),
]

VOICE_CATALOG: list[dict[str, str]] = [
    {
        "provider": "cartesia",
        "id": "a0e99841-438c-4a64-b679-ae501e7d6091",
        "name": "Barbershop Man",
        "language": "en",
    },
    {
        "provider": "cartesia",
        "id": "79a125e8-cd45-4c13-8a67-188112f4dd22",
        "name": "British Lady",
        "language": "en",
    },
    {"provider": "elevenlabs", "id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel", "language": "en"},
    {"provider": "sarvam", "id": "meera", "name": "Meera (EN/HI)", "language": "hi"},
    {"provider": "sarvam", "id": "arvind", "name": "Arvind (EN/HI)", "language": "hi"},
]


def _embedder(settings: Settings) -> MockEmbeddingClient | LiteLLMEmbeddingClient:
    return (
        MockEmbeddingClient()
        if settings.mock_providers
        else LiteLLMEmbeddingClient(settings.embedding_model)
    )


class UpdateSettingsRequest(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    timezone: str | None = None
    country_code: str | None = None
    currency: str | None = None
    webhook_url: str | None = None
    human_transfer_number: str | None = None
    telephony_provider: TelephonyProvider | None = None


class UpsertAgentConfigRequest(BaseModel):
    enabled: bool = True
    name: str | None = Field(default=None, max_length=80)
    greeting_line: str | None = Field(default=None, max_length=500)
    closing_line: str | None = Field(default=None, max_length=500)
    tone_style: str | None = None
    persona_prompt: str | None = Field(default=None, max_length=8000)
    voice_provider: str | None = None
    voice_id: str | None = None
    language: str | None = None
    stt_provider: str | None = None
    llm_model: str | None = None
    tools_enabled: list[str] | None = None
    guardrails: GuardrailSettings | None = None
    human_transfer_number: str | None = None


class TestChatRequest(BaseModel):
    messages: list[dict[str, str]]
    persona_prompt: str | None = None


class CompiledPromptRequest(BaseModel):
    persona_prompt: str | None = None
    tone_style: str | None = None
    language: str | None = None
    tools_enabled: list[str] | None = None
    guardrails: GuardrailSettings | None = None


class AddByoNumberRequest(BaseModel):
    provider: TelephonyProvider
    phone_number: str


class CreateLeadRequest(BaseModel):
    phone: str
    name: str | None = None
    fields: dict[str, str] = Field(default_factory=dict)


class UpdateLeadRequest(BaseModel):
    name: str | None = None
    status: str | None = None
    fields: dict[str, str] | None = None


class UpsertWorkflowConfigRequest(BaseModel):
    enabled: bool = True
    custom_graph: WorkflowGraph | None = None
    overrides: dict[str, dict[str, Any]] | None = None


class AiDraftRequest(BaseModel):
    description: str = Field(min_length=5, max_length=2000)


class PreviewWorkflowRequest(BaseModel):
    graph: WorkflowGraph
    outcomes_by_split: dict[str, str] = Field(default_factory=dict)


class UpsertIntegrationRequest(BaseModel):
    credentials: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


@router.get("/me")
async def app_me(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    org = await storage.orgs.get_org(auth.org_id)
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    next_status = OrgStatus.ACTIVE if org.status == OrgStatus.SUSPENDED else org.status
    await storage.orgs.update_org(
        auth.org_id, {"last_activity_at": utc_now(), "status": next_status}
    )
    return {
        "user": {"id": auth.user_id, "email": auth.email},
        "role": auth.role,
        "needsOnboarding": not (org.name and org.name.strip()),
        "org": org.model_dump(mode="json"),
    }


@router.patch("/settings")
async def update_settings(
    body: UpdateSettingsRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    patch = body.model_dump(exclude_none=True)
    if patch.get("human_transfer_number") and not is_valid_e164(patch["human_transfer_number"]):
        raise HTTPException(status_code=422, detail="human_transfer_number must be valid E.164")
    updated = await storage.orgs.update_org(auth.org_id, patch)
    if not updated:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {"org": updated.model_dump(mode="json")}


@router.post("/org/close")
async def close_org(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    updated = await storage.orgs.update_org(auth.org_id, {"status": OrgStatus.CLOSED})
    return {"ok": True, "status": updated.status if updated else "closed"}


@router.post("/webhooks/test")
async def test_webhook(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    org = await storage.orgs.get_org(auth.org_id)
    if not org or not org.webhook_url:
        raise HTTPException(status_code=400, detail="No webhook_url configured in Settings")
    item = await storage.webhook_outbox.enqueue(
        WebhookOutboxItem(
            id=f"wh_{uuid4().hex[:12]}",
            org_id=auth.org_id,
            event_type="webhook.test",
            payload={
                "event": "webhook.test",
                "org_id": auth.org_id,
                "timestamp": utc_now().isoformat(),
            },
            target_url=org.webhook_url,
        )
    )
    return {"queued": True, "outbox_id": item.id}


@router.get("/agent-configs")
async def list_agent_configs(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    templates = await storage.agents.list_templates(vertical="agency", org_id=auth.org_id)
    configs = {c.template_key: c for c in await storage.agents.list_org_configs(auth.org_id)}
    merged = [
        {
            "templateKey": t.key,
            "templateName": t.name,
            "description": t.description,
            "defaultTools": t.default_tools,
            "defaultPersonaPrompt": t.default_persona_prompt,
            "literalGreetingTemplate": t.literal_greeting_template,
            "config": configs[t.key].model_dump(mode="json") if t.key in configs else None,
        }
        for t in templates
    ]
    return {"agentConfigs": merged}


@router.put("/agent-configs/{template_key}")
async def upsert_agent_config(
    template_key: str,
    body: UpsertAgentConfigRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    tpl = await storage.agents.get_template(template_key)
    if not tpl or (tpl.visibility == "private" and tpl.owner_org_id != auth.org_id):
        raise HTTPException(status_code=404, detail="Agent template not found")
    if body.human_transfer_number and not is_valid_e164(body.human_transfer_number):
        raise HTTPException(status_code=422, detail="human_transfer_number must be valid E.164")
    existing = await storage.agents.get_org_config(auth.org_id, template_key)
    cfg = OrgAgentConfig(
        id=existing.id if existing else f"ac_{uuid4().hex[:12]}",
        org_id=auth.org_id,
        template_key=template_key,
        **body.model_dump(exclude_none=True),
    )
    saved = await storage.agents.upsert_org_config(cfg)
    return {"config": saved.model_dump(mode="json")}


@router.post("/agent-configs/{template_key}/compiled-prompt")
async def get_compiled_prompt(
    template_key: str,
    body: CompiledPromptRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    tpl = await storage.agents.get_template(template_key)
    if not tpl:
        raise HTTPException(status_code=404, detail="Agent template not found")
    org = await storage.orgs.get_org(auth.org_id)
    cfg = await storage.agents.get_org_config(auth.org_id, template_key)
    disclosure, _ = resolve_disclosure(language=body.language or (cfg.language if cfg else None))
    prompt = compose_system_prompt(
        persona_prompt=body.persona_prompt
        or (cfg.persona_prompt if cfg else None)
        or tpl.default_persona_prompt
        or "",
        disclosure_line=disclosure,
        merge_context={
            "merchant_name": (org.name if org and org.name else "our team"),
            "agent_name": (cfg.name if cfg and cfg.name else tpl.name),
        },
        guardrails=body.guardrails or (cfg.guardrails if cfg else None),
        enabled_tools=body.tools_enabled or (cfg.tools_enabled if cfg else tpl.default_tools),
        transfer_available=bool(
            (cfg and cfg.human_transfer_number) or (org and org.human_transfer_number)
        ),
    )
    return {"compiledPrompt": prompt}


@router.post("/agent-configs/{template_key}/test-chat")
async def agent_test_chat(
    template_key: str,
    body: TestChatRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    tpl = await storage.agents.get_template(template_key)
    if not tpl:
        raise HTTPException(status_code=404, detail="Agent template not found")
    org = await storage.orgs.get_org(auth.org_id)
    system = compose_system_prompt(
        persona_prompt=body.persona_prompt or tpl.default_persona_prompt or "",
        merge_context={
            "merchant_name": (org.name if org and org.name else "our team"),
            "agent_name": tpl.name,
        },
    )
    messages = [{"role": "system", "content": system}, *body.messages]
    client = MockLLMClient() if settings.mock_providers else LiteLLMClient()
    chunks: list[str] = []
    usage_dict: dict[str, int] = {}
    async for ev in client.stream_turn(
        messages=messages,
        model="mock/voice-agent" if settings.mock_providers else settings.llm_model,
        fallback_models=settings.llm_fallback_model_list,
    ):
        if ev.text_delta:
            chunks.append(ev.text_delta)
        if ev.usage:
            usage_dict = {
                "input_tokens": ev.usage.input_tokens,
                "output_tokens": ev.usage.output_tokens,
            }
    return {"reply": "".join(chunks).strip(), "usage": usage_dict}


@router.get("/voices")
async def list_voices() -> dict[str, Any]:
    return {"voices": VOICE_CATALOG}


@router.get("/calls")
async def list_calls(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    calls = await storage.calls.list_org_calls(auth.org_id, limit=limit)
    return {"calls": [c.model_dump(mode="json") for c in calls]}


@router.get("/calls/{call_id}")
async def get_call_detail(
    call_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    call = await storage.calls.get_call(call_id, org_id=auth.org_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    latency = await storage.calls.get_call_latency(call_id)
    turns = await storage.calls.list_turn_latencies(call_id)
    return {
        "call": call.model_dump(mode="json"),
        "latency": latency.model_dump(mode="json") if latency else None,
        "turnLatencies": [t.model_dump(mode="json") for t in turns],
    }


@router.get("/calls/{call_id}/transcript")
async def get_call_transcript(
    call_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    call = await storage.calls.get_call(call_id, org_id=auth.org_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    rows = await storage.calls.list_transcripts(call_id)
    return {"transcript": [r.model_dump(mode="json") for r in rows]}


@router.get("/calls/{call_id}/tool-calls")
async def get_call_tool_calls(
    call_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    call = await storage.calls.get_call(call_id, org_id=auth.org_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    rows = await storage.calls.list_tool_calls(call_id)
    return {"toolCalls": [r.model_dump(mode="json") for r in rows]}


@router.get("/analytics")
async def get_analytics(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
    days: int = Query(default=30, ge=1, le=365),
) -> dict[str, Any]:
    since = utc_now() - timedelta(days=days)
    calls = await storage.calls.list_calls_in_range(auth.org_id, since=since, limit=1000)
    disp_counts: dict[str, int] = {}
    intent_counts: dict[str, int] = {}
    health_counts: dict[str, int] = {}
    total_seconds = 0.0
    for c in calls:
        if c.disposition:
            disp_counts[c.disposition] = disp_counts.get(c.disposition, 0) + 1
        if c.intent:
            intent_counts[c.intent] = intent_counts.get(c.intent, 0) + 1
        if c.health_status:
            health_counts[str(c.health_status)] = health_counts.get(str(c.health_status), 0) + 1
        if c.ended_at and c.started_at:
            total_seconds += max(0.0, (c.ended_at - c.started_at).total_seconds())
    guardrails = await storage.compliance.list_guardrail_events(org_id=auth.org_id, limit=200)
    return {
        "totalCalls": len(calls),
        "totalMinutes": round(total_seconds / 60.0, 2),
        "dispositionBreakdown": disp_counts,
        "intentBreakdown": intent_counts,
        "healthBreakdown": health_counts,
        "guardrailEventCount": len(guardrails),
    }


@router.get("/billing/usage")
async def get_usage_quotas(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    org = await storage.orgs.get_org(auth.org_id)
    since = utc_now() - timedelta(days=30)
    calls = await storage.calls.list_calls_in_range(auth.org_id, since=since, limit=1000)
    minutes = 0.0
    for c in calls:
        if c.ended_at and c.started_at:
            minutes += max(0.0, (c.ended_at - c.started_at).total_seconds()) / 60.0
    return {
        "rangeDays": 30,
        "planName": org.plan_name if org else "starter",
        "currency": org.currency if org else "USD",
        "calls": len(calls),
        "minutes": round(minutes, 2),
        "minuteLimit": 500,
    }


@router.get("/onboarding")
async def get_onboarding(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    state = await storage.onboarding.get_state(auth.org_id)
    return {"onboarding": state.model_dump(mode="json")}


@router.patch("/onboarding")
async def patch_onboarding(
    body: dict[str, Any],
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    state = await storage.onboarding.update_state(
        auth.org_id,
        steps=body.get("steps"),
        dismissed=body.get("dismissed"),
    )
    return {"onboarding": state.model_dump(mode="json")}


@router.post("/compliance/test-mode")
async def enable_calling_window_test_mode(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    until = datetime.now(UTC) + timedelta(hours=24)
    await storage.orgs.update_org(auth.org_id, {"calling_window_test_mode_until": until})
    return {"callingWindowTestModeUntil": until.isoformat()}


@router.get("/compliance/consent-summary")
async def get_consent_summary(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    records = await storage.compliance.list_consent_records(auth.org_id)
    return {
        "totalRecords": len(records),
        "records": [r.model_dump(mode="json") for r in records[:50]],
    }


# --- Leads ---


@router.get("/leads")
async def list_leads(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    leads = await storage.leads.list_leads(auth.org_id)
    return {"leads": [lead.model_dump(mode="json") for lead in leads]}


@router.post("/leads", status_code=status.HTTP_201_CREATED)
async def create_lead(
    body: CreateLeadRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    phone = normalize_e164(body.phone)
    if not is_valid_e164(phone):
        raise HTTPException(status_code=422, detail="phone must be valid E.164")
    for k in body.fields:
        if is_prohibited_capture_key(k):
            raise HTTPException(status_code=422, detail=f'Regulated field "{k}" is blocked.')
    lead = await storage.leads.upsert_lead(
        auth.org_id, phone, name=body.name, fields=body.fields, source="manual"
    )
    return {"lead": lead.model_dump(mode="json")}


@router.patch("/leads/{lead_id}")
async def update_lead(
    lead_id: str,
    body: UpdateLeadRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    patch = body.model_dump(exclude_none=True)
    updated = await storage.leads.update_lead(auth.org_id, lead_id, patch)
    if not updated:
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"lead": updated.model_dump(mode="json")}


@router.post("/leads/{lead_id}/call-now")
async def call_lead_now(
    lead_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    lead = await storage.leads.get_lead(auth.org_id, lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    gate = await assert_outbound_call_allowed(
        compliance_repo=storage.compliance,
        orgs_repo=storage.orgs,
        settings=settings,
        org_id=auth.org_id,
        to_number=lead.phone,
    )
    if not gate.allowed:
        raise HTTPException(status_code=403, detail={"gate": gate.gate, "reason": gate.reason})
    call_sid = f"CA_lead_{uuid4().hex[:10]}"
    call = await storage.calls.create_call(
        CallRecord(
            id=f"call_{uuid4().hex[:12]}",
            provider_call_sid=call_sid,
            org_id=auth.org_id,
            direction=CallDirection.OUTBOUND,
            from_number=settings.twilio_phone_number or "+10000000000",
            to_number=lead.phone,
            status="mock-queued" if settings.mock_providers else "queued",
            agent_persona="agency-lead-qualifier",
            lead_id=lead.id,
        )
    )
    return {"ok": True, "call": call.model_dump(mode="json")}


@router.get("/leads/intake-schema")
async def get_intake_schema(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    custom = await storage.leads.get_intake_schema(auth.org_id)
    fields = custom.fields if custom else DEFAULT_AGENCY_INTAKE_FIELDS
    return {"custom": custom is not None, "fields": [f.model_dump(mode="json") for f in fields]}


@router.put("/leads/intake-schema")
async def put_intake_schema(
    body: dict[str, Any],
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    fields = [LeadFieldDef.model_validate(f) for f in body.get("fields", [])]
    for f in fields:
        if is_prohibited_capture_key(f.key) or is_prohibited_capture_key(f.label):
            raise HTTPException(status_code=422, detail=f'Regulated field "{f.key}" is blocked.')
    saved = await storage.leads.set_intake_schema(auth.org_id, fields)
    return {"fields": [f.model_dump(mode="json") for f in saved.fields]}


@router.get("/leads/api-keys")
async def list_lead_keys(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    keys = await storage.leads.list_lead_api_keys(auth.org_id)
    return {
        "keys": [
            {
                "id": k.id,
                "label": k.label,
                "created_at": k.created_at.isoformat(),
                "revoked_at": k.revoked_at.isoformat() if k.revoked_at else None,
            }
            for k in keys
        ]
    }


@router.post("/leads/api-keys", status_code=status.HTTP_201_CREATED)
async def create_lead_key(
    body: dict[str, str],
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    raw, key_hash = generate_opaque_token("wkl")
    saved = await storage.leads.create_lead_api_key(
        LeadApiKey(
            id=f"lk_{uuid4().hex[:12]}",
            org_id=auth.org_id,
            label=body.get("label", "Default API Key"),
            key_hash=key_hash,
        )
    )
    return {"id": saved.id, "label": saved.label, "key": raw}


@router.delete("/leads/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_lead_key(
    key_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await storage.leads.revoke_lead_api_key(auth.org_id, key_id)


# --- Knowledge Base ---


@router.get("/knowledge-base")
async def list_kb_docs(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    docs = await storage.knowledge_base.list_documents(auth.org_id)
    return {"documents": [d.model_dump(mode="json") for d in docs]}


@router.post("/knowledge-base", status_code=status.HTTP_201_CREATED)
async def upload_kb_doc(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
    title: Annotated[str, Form()] = "",
    source_type: Annotated[Literal["text", "url", "pdf"], Form()] = "text",
    text_content: Annotated[str, Form()] = "",
    source_url: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> dict[str, Any]:
    raw_text = text_content
    if source_type == "url":
        if not source_url:
            raise HTTPException(status_code=422, detail="source_url is required")
        raw_text = await extract_text_from_url(source_url)
    elif source_type == "pdf":
        if not file:
            raise HTTPException(status_code=422, detail="PDF file is required")
        raw_text = extract_text_from_pdf(await file.read())
    doc = await ingest_knowledge_document(
        repo=storage.knowledge_base,
        embedder=_embedder(settings),
        org_id=auth.org_id,
        title=title or (file.filename if file and file.filename else "Untitled Document"),
        source_type=source_type,
        raw_text=raw_text,
        source_url=source_url,
    )
    return {"document": doc.model_dump(mode="json")}


@router.delete("/knowledge-base/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_kb_doc(
    doc_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await storage.knowledge_base.delete_document(auth.org_id, doc_id)


# --- Workflows ---


@router.get("/workflows")
async def list_workflows(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    templates = await storage.workflows.list_templates(vertical="agency")
    configs = {c.template_key: c for c in await storage.workflows.list_org_configs(auth.org_id)}
    return {
        "workflows": [
            {
                "id": t.id,
                "name": t.name,
                "description": t.description,
                "graph": (
                    (configs[t.id].custom_graph if t.id in configs else None) or t.graph
                ).model_dump(mode="json"),
                "enabled": configs[t.id].enabled if t.id in configs else True,
                "hasCustomGraph": bool(t.id in configs and configs[t.id].custom_graph),
            }
            for t in templates
        ]
    }


@router.get("/workflows/scaffold")
async def get_blank_scaffold() -> dict[str, Any]:
    return {"graph": build_blank_workflow_scaffold().model_dump(mode="json")}


@router.put("/workflows/{template_key}")
async def save_org_workflow(
    template_key: str,
    body: UpsertWorkflowConfigRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    if body.custom_graph is not None:
        check = validate_workflow_graph(body.custom_graph)
        if not check.valid:
            raise HTTPException(status_code=422, detail="; ".join(check.errors))
    saved = await storage.workflows.upsert_org_config(
        OrgWorkflowConfig(
            org_id=auth.org_id,
            template_key=template_key,
            enabled=body.enabled,
            overrides=body.overrides,
            custom_graph=body.custom_graph,
        )
    )
    return {"config": saved.model_dump(mode="json")}


@router.post("/workflows/ai-draft")
async def ai_draft_workflow(
    body: AiDraftRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    tpls = await storage.agents.list_templates(vertical="agency", org_id=auth.org_id)
    res = await draft_workflow_graph(
        description=body.description,
        persona_keys=[t.key for t in tpls],
        llm_model=settings.llm_model,
        mock_providers=settings.mock_providers,
    )
    if not res.ok or not res.graph:
        raise HTTPException(status_code=422, detail=res.error or "Failed to draft workflow")
    return {"graph": res.graph.model_dump(mode="json")}


@router.post("/workflows/preview")
async def preview_workflow(body: PreviewWorkflowRequest) -> dict[str, Any]:
    steps = walk_workflow_preview(body.graph, body.outcomes_by_split)
    return {
        "steps": [
            {"nodeId": s.node_id, "nodeType": s.node_type, "branchTaken": s.branch_taken}
            for s in steps
        ]
    }


@router.post("/workflows/{template_key}/run")
async def trigger_workflow_run(
    template_key: str,
    body: dict[str, Any],
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    engine = LangGraphWorkflowEngine(storage=storage)
    run = await engine.start_run(
        org_id=auth.org_id,
        template_key=template_key,
        context=body.get("context") or {},
    )
    return {"run": run.model_dump(mode="json")}


@router.get("/workflow-runs")
async def list_workflow_runs(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    runs = await storage.workflows.list_runs(org_id=auth.org_id)
    return {"runs": [r.model_dump(mode="json") for r in runs]}


# --- Phone Numbers & Integrations ---


@router.get("/numbers")
async def list_numbers(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    nums = await storage.agents.list_phone_numbers(auth.org_id)
    return {"numbers": [n.model_dump(mode="json") for n in nums]}


@router.post("/numbers/byo", status_code=status.HTTP_201_CREATED)
async def add_byo_number(
    body: AddByoNumberRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    if not is_valid_e164(body.phone_number):
        raise HTTPException(status_code=422, detail="phone_number must be valid E.164")
    num = await storage.agents.add_phone_number(
        OrgPhoneNumber(
            id=f"num_{uuid4().hex[:12]}",
            org_id=auth.org_id,
            provider=body.provider,
            phone_number=body.phone_number,
            source="byo",
        )
    )
    return {"number": num.model_dump(mode="json")}


@router.delete("/numbers/{number_id}", status_code=status.HTTP_204_NO_CONTENT)
async def release_number(
    number_id: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await storage.agents.release_phone_number(auth.org_id, number_id)


@router.get("/integrations")
async def list_integrations(
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    items = await storage.integrations.list_integrations(auth.org_id)
    return {
        "integrations": [
            {
                "id": item.id,
                "provider": item.provider,
                "enabled": item.enabled,
                "configuredKeys": list(item.credentials.keys()),
                "updatedAt": item.updated_at.isoformat(),
            }
            for item in items
        ]
    }


@router.put("/integrations/{provider}")
async def upsert_integration(
    provider: str,
    body: UpsertIntegrationRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, Any]:
    saved = await storage.integrations.upsert_integration(
        OrgIntegration(
            id=f"int_{uuid4().hex[:12]}",
            org_id=auth.org_id,
            provider=provider,
            credentials=body.credentials,
            enabled=body.enabled,
        )
    )
    return {"ok": True, "provider": saved.provider, "enabled": saved.enabled}


@router.delete("/integrations/{provider}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_integration(
    provider: str,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> None:
    await storage.integrations.delete_integration(auth.org_id, provider)

