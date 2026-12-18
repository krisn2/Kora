"""Telephony HTTP webhooks and outbound call placement (/api/voice/*)."""

from typing import Annotated
from uuid import uuid4
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from pydantic import BaseModel
from kora_api.auth.deps import get_app_settings, get_storage, require_admin_actor
from kora_compliance.gates import assert_outbound_call_allowed
from kora_shared.config import Settings
from kora_shared.enums import CallDirection, TelephonyProvider
from kora_shared.models import CallRecord
from kora_shared.validation import is_valid_e164
from kora_storage.protocols import StorageBundle
from kora_workflows.langgraph_runner import LangGraphWorkflowEngine

router = APIRouter(prefix="/api/voice", tags=["voice"])


class OutboundCallRequest(BaseModel):
    org_id: str | None = None
    to_number: str
    from_number: str | None = None
    persona: str = "agency-lead-qualifier"
    webhook_url: str | None = None


@router.post("/incoming")
async def twilio_incoming_twiml(
    request: Request,
    CallSid: Annotated[str, Form()] = "",
    From: Annotated[str, Form()] = "",
    To: Annotated[str, Form()] = "",
    orgId: str | None = None,
    settings: Annotated[Settings, Depends(get_app_settings)] = None,  # type: ignore[assignment]
    storage: Annotated[StorageBundle, Depends(get_storage)] = None,  # type: ignore[assignment]
) -> Response:
    if CallSid and not await storage.sessions.get(CallSid):
        resolved_org = orgId or await storage.agents.find_org_by_number(To)
        await storage.sessions.set(
            CallSid,
            {
                "call_sid": CallSid,
                "direction": "outbound" if orgId else "inbound",
                "org_id": resolved_org,
                "from_number": From,
                "to_number": To,
            },
        )
    ws_base = settings.public_base_url.replace("https://", "wss://").replace("http://", "ws://")
    stream_url = escape(f"{ws_base.rstrip('/')}/api/voice/stream/twilio")
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        "<Connect>"
        f'<Stream url="{stream_url}">'
        f'<Parameter name="from" value="{escape(From)}" />'
        f'<Parameter name="to" value="{escape(To)}" />'
        "</Stream>"
        "</Connect>"
        "</Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@router.post("/status-callback")
async def twilio_status_callback(
    CallSid: Annotated[str, Form()] = "",
    CallStatus: Annotated[str, Form()] = "",
    storage: Annotated[StorageBundle, Depends(get_storage)] = None,  # type: ignore[assignment]
) -> dict[str, bool]:
    if not CallSid or not CallStatus:
        return {"ok": True}
    is_new = await storage.calls.mark_provider_status_event(CallSid, CallStatus)
    if not is_new:
        return {"ok": True}

    call = await storage.calls.get_call_by_sid(CallSid)
    if call and CallStatus in {"completed", "no-answer", "busy", "failed", "canceled"}:
        await storage.calls.update_call(call.id, {"status": CallStatus})

    session = await storage.sessions.get(CallSid)
    wf_run_id = session.get("workflow_run_id") if session else None
    if wf_run_id and CallStatus in {"completed", "no-answer", "busy", "failed"}:
        outcome = (call.disposition if call and call.disposition else None) or CallStatus
        engine = LangGraphWorkflowEngine(storage=storage)
        await engine.advance_run(str(wf_run_id), call_outcome=outcome)
    return {"ok": True}


@router.post("/calls/outbound")
async def place_outbound(
    body: OutboundCallRequest,
    _actor: Annotated[str, Depends(require_admin_actor)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> dict[str, object]:
    if not is_valid_e164(body.to_number):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="to_number must be valid E.164",
        )
    gate = await assert_outbound_call_allowed(
        compliance_repo=storage.compliance,
        orgs_repo=storage.orgs,
        settings=settings,
        org_id=body.org_id,
        to_number=body.to_number,
    )
    if not gate.allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"gate": gate.gate, "reason": gate.reason},
        )

    call_sid = f"CA_out_{uuid4().hex[:12]}"
    await storage.sessions.set(
        call_sid,
        {
            "call_sid": call_sid,
            "direction": "outbound",
            "org_id": body.org_id,
            "persona": body.persona,
            "webhook_url": body.webhook_url,
        },
    )
    call = await storage.calls.create_call(
        CallRecord(
            id=f"call_{uuid4().hex[:12]}",
            provider=TelephonyProvider.TWILIO,
            provider_call_sid=call_sid,
            org_id=body.org_id,
            direction=CallDirection.OUTBOUND,
            from_number=body.from_number or settings.twilio_phone_number or "+10000000000",
            to_number=body.to_number,
            status="queued" if not settings.mock_providers else "mock-queued",
            agent_persona=body.persona,
            webhook_url=body.webhook_url,
        )
    )
    return {"ok": True, "call_id": call.id, "call_sid": call_sid, "mock": settings.mock_providers}

