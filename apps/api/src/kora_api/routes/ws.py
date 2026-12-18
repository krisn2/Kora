"""WebSocket voice routes (/api/voice/test-call, /api/voice/stream/{provider}) and token minting."""

import time
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, status
from pydantic import BaseModel
from kora_api.auth.deps import AuthContext, get_current_auth, get_storage
from kora_providers.crm.webhook_crm import MockCalendarAdapter, WebhookCrmAdapter
from kora_providers.interfaces import LlmToolSpec
from kora_providers.llm_litellm import LiteLLMClient, MockLLMClient
from kora_providers.stt.mock import MockSTTService
from kora_providers.telephony.serializers import (
    BrowserTestCallSerializer,
    create_telephony_serializer,
    read_telephony_start,
)
from kora_providers.tts.mock import MockTTSService
from kora_shared.config import Settings
from kora_shared.enums import (
    CallDirection,
    GuardrailCategory,
    GuardrailSource,
    TelephonyProvider,
)
from kora_shared.models import CallRecord, GuardrailEvent, TranscriptEntry, utc_now
from kora_storage.protocols import StorageBundle
from kora_voice_engine.call_health import (
    CallHealthInput,
    classify_call_health,
    estimate_call_cost_cents,
)
from kora_voice_engine.caller_memory import (
    promote_lead_from_call,
    resolve_human_number,
    upsert_caller_memory_facts,
)
from kora_voice_engine.guards import looks_like_prompt_injection
from kora_voice_engine.kb import LiteLLMEmbeddingClient, MockEmbeddingClient
from kora_voice_engine.pipeline import VoiceSessionContext, run_ws_voice_pipeline
from kora_voice_engine.prompts import compose_system_prompt
from kora_voice_engine.provenance import tokenize_speech
from kora_voice_engine.telemetry import VoiceTracer
from kora_voice_engine.tools.registry import (
    CallToolRuntimeState,
    VoiceToolExecutor,
    build_tool_specs,
)

router = APIRouter(tags=["voice-ws"])


class TestCallTokenRequest(BaseModel):
    persona_prompt: str | None = None
    greeting_line: str | None = None
    language: str | None = None


class TestCallTokenResponse(BaseModel):
    token: str
    ws_path: str
    expires_in: int = 120


def _default_mock_tools() -> list[LlmToolSpec]:
    return [
        LlmToolSpec(
            name="captureField",
            description="Record a durable caller fact",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "field": {"type": "string"},
                    "value": {"type": "string"},
                    "heard": {"type": "string"},
                },
                "required": ["field", "value", "heard"],
            },
        ),
        LlmToolSpec(
            name="setIntent",
            description="Record caller intent",
            parameters_json_schema={
                "type": "object",
                "properties": {"intent": {"type": "string"}, "notes": {"type": "string"}},
                "required": ["intent"],
            },
        ),
        LlmToolSpec(
            name="setDisposition",
            description="Record call outcome",
            parameters_json_schema={
                "type": "object",
                "properties": {"disposition": {"type": "string"}, "sentiment": {"type": "string"}},
                "required": ["disposition"],
            },
        ),
        LlmToolSpec(
            name="transferToHuman",
            description="Transfer call to human",
            parameters_json_schema={
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": ["reason"],
            },
        ),
        LlmToolSpec(
            name="hangUp",
            description="End the call",
            parameters_json_schema={
                "type": "object",
                "properties": {"reason": {"type": "string"}},
                "required": ["reason"],
            },
        ),
    ]


@router.post(
    "/api/app/agent-configs/{template_key}/test-call-token", response_model=TestCallTokenResponse
)
async def issue_test_call_token(
    template_key: str,
    body: TestCallTokenRequest,
    auth: Annotated[AuthContext, Depends(get_current_auth)],
    storage: Annotated[StorageBundle, Depends(get_storage)],
) -> TestCallTokenResponse:
    limited = await storage.rate_limiter.is_rate_limited(f"{auth.org_id}:test-call", 60, 10)
    if limited:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded"
        )

    tpl = await storage.agents.get_template(template_key)
    if not tpl or (tpl.visibility == "private" and tpl.owner_org_id != auth.org_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Agent template not found"
        )

    cfg = await storage.agents.get_org_config(auth.org_id, template_key)
    org = await storage.orgs.get_org(auth.org_id)
    merchant_name = org.name if org and org.name else "our team"
    agent_name = cfg.name if cfg and cfg.name else tpl.name

    greeting = (
        body.greeting_line
        or (cfg.greeting_line if cfg else None)
        or tpl.literal_greeting_template
        or (f"Hi, this is {agent_name} from {merchant_name}. How can I help you today?")
    )
    greeting = greeting.replace("{{agent_name}}", agent_name).replace(
        "{{merchant_name}}", merchant_name
    )
    persona = (
        body.persona_prompt
        or (cfg.persona_prompt if cfg else None)
        or tpl.default_persona_prompt
        or (f"You are {agent_name}, a helpful assistant for {merchant_name}.")
    )

    token = f"tct_{uuid4().hex}"
    await storage.test_call_tokens.issue(
        token,
        {
            "org_id": auth.org_id,
            "template_key": template_key,
            "persona_prompt": persona,
            "greeting_text": greeting,
        },
        ttl_seconds=120,
    )
    return TestCallTokenResponse(token=token, ws_path=f"/api/voice/test-call?token={token}")


@router.websocket("/api/voice/test-call")
async def ws_test_call(websocket: WebSocket, token: str = Query(...)) -> None:
    app = websocket.app
    if getattr(app.state, "is_draining", False):
        await websocket.close(code=1013, reason="Server is draining")
        return

    storage: StorageBundle = app.state.storage
    settings: Settings = app.state.settings
    payload = await storage.test_call_tokens.consume(token)
    if not payload:
        await websocket.close(code=4401, reason="Invalid or expired token")
        return

    await websocket.accept()

    org_id = str(payload["org_id"])
    template_key = str(payload.get("template_key", ""))
    org = await storage.orgs.get_org(org_id)
    cfg = await storage.agents.get_org_config(org_id, template_key) if template_key else None
    call_sid = f"test_{uuid4().hex[:10]}"

    call_rec = await storage.calls.create_call(
        CallRecord(
            id=f"call_{uuid4().hex[:12]}",
            provider="browser-sandbox",
            provider_call_sid=call_sid,
            org_id=org_id,
            direction=CallDirection.INBOUND,
            from_number="browser-demo",
            to_number=template_key or "demo-agent",
            status="in-progress",
            is_test_call=True,
            agent_persona=template_key or None,
        )
    )

    runtime_state = CallToolRuntimeState(
        call_id=call_rec.id,
        org_id=org_id,
        persona=template_key or None,
        webhook_url=org.webhook_url if org else None,
        transfer_target=org.human_transfer_number if org else None,
        enforce_provenance=True,
    )
    use_live_llm = not settings.mock_providers or (
        settings.demo_llm_use_live and bool(settings.groq_api_key or settings.gemini_api_key)
    )
    embedder = (
        MockEmbeddingClient()
        if settings.mock_providers
        else LiteLLMEmbeddingClient(settings.embedding_model)
    )
    executor = VoiceToolExecutor(
        storage=storage,
        state=runtime_state,
        embedder=embedder,
        crm_adapter=WebhookCrmAdapter(
            webhook_url=org.webhook_url if org else None, mock_mode=settings.mock_providers
        ),
        calendar_adapter=MockCalendarAdapter(configured=True),
    )

    seq = 0
    caller_transcript_count = 0
    started_monotonic = time.monotonic()

    async def _on_caller_speech(text: str) -> None:
        runtime_state.turn_index += 1
        runtime_state.caller_tokens.extend(tokenize_speech(text))
        if looks_like_prompt_injection(text):
            await storage.compliance.record_guardrail_event(
                GuardrailEvent(
                    id=f"ge_{uuid4().hex[:12]}",
                    call_id=call_rec.id,
                    org_id=org_id,
                    category=GuardrailCategory.PROMPT_INJECTION,
                    source=GuardrailSource.HEURISTIC_DETECTOR,
                    detail=f"Caller utterance matched injection heuristic: {text[:120]}",
                )
            )

    async def _persist_transcript(role: str, text: str) -> None:
        nonlocal seq, caller_transcript_count
        seq += 1
        entry_id = f"tr_{uuid4().hex[:12]}"
        if role != "agent":
            caller_transcript_count += 1
            runtime_state.last_caller_transcript_id = entry_id
        await storage.calls.append_transcript(
            TranscriptEntry(
                id=entry_id,
                call_id=call_rec.id,
                role="agent" if role == "agent" else "caller",
                text=text,
                sequence=seq,
            )
        )

    async def _on_ended(reason: str) -> None:
        await storage.calls.update_call(
            call_rec.id,
            {
                "status": "completed",
                "disposition": runtime_state.disposition or reason,
                "ended_at": utc_now(),
            },
        )

    stt = MockSTTService()
    tts = MockTTSService(chunk_delay_ms=15, chunks_per_utterance=10)
    llm = LiteLLMClient() if use_live_llm else MockLLMClient()
    active_llm_model = settings.llm_model if use_live_llm else "mock/voice-agent"
    tools = (
        build_tool_specs(
            cfg.tools_enabled if cfg else None,
            transfer_available=bool(org and org.human_transfer_number),
            crm_available=bool(org and org.webhook_url) or settings.mock_providers,
        )
        if cfg
        else _default_mock_tools()
    )
    tracer = VoiceTracer(enabled=settings.tracing_enabled)

    session = VoiceSessionContext(
        call_sid=call_sid,
        call_id=call_rec.id,
        org_id=org_id,
        persona_prompt=compose_system_prompt(
            persona_prompt=str(payload["persona_prompt"]),
            guardrails=cfg.guardrails if cfg else None,
            enabled_tools=cfg.tools_enabled if cfg else None,
            tone_style=cfg.tone_style if cfg else None,
            transfer_available=bool(org and org.human_transfer_number),
        ),
        greeting_text=str(payload["greeting_text"]),
        llm_model=active_llm_model,
        llm_fallback_models=settings.llm_fallback_model_list,
        emit_sandbox_events=True,
        tools=tools,
        tool_executor=lambda name, args: executor.execute(name, args),
        tracer=tracer,
        provider="browser-sandbox",
        direction="inbound",
        on_caller_speech=_on_caller_speech,
        on_transcript=_persist_transcript,
        on_ended=_on_ended,
    )

    try:
        await run_ws_voice_pipeline(
            websocket=websocket,
            serializer=BrowserTestCallSerializer(),
            stt=stt,
            tts=tts,
            llm=llm,
            session=session,
        )
    finally:
        duration_seconds = max(1, int(time.monotonic() - started_monotonic))
        health = classify_call_health(
            CallHealthInput(
                final_status="completed",
                answered=True,
                turn_count=max(1, runtime_state.turn_index or seq),
                transcript_count=seq,
                caller_transcript_count=caller_transcript_count,
                had_disposition=runtime_state.disposition is not None,
                had_fabricated_capture=runtime_state.had_fabricated_capture,
                had_undelivered_outcome=runtime_state.had_undelivered_outcome,
            )
        )
        await storage.calls.update_call(
            call_rec.id,
            {
                "duration_seconds": duration_seconds,
                "ended_at": utc_now(),
                "status": "completed",
                "intent": runtime_state.intent,
                "disposition": runtime_state.disposition,
                "sentiment": runtime_state.sentiment,
                "captured_state": runtime_state.captured_state,
                "health_status": health.status.value,
                "health_reasons": health.reasons,
                "estimated_cost_usd_cents": 0.0,
            },
        )


@router.websocket("/api/voice/stream/{provider}")
async def ws_telephony_stream(websocket: WebSocket, provider: TelephonyProvider) -> None:
    app = websocket.app
    if getattr(app.state, "is_draining", False):
        await websocket.close(code=1013, reason="Server is draining")
        return

    storage: StorageBundle = app.state.storage
    settings: Settings = app.state.settings

    await websocket.accept()
    app.state.active_calls = getattr(app.state, "active_calls", 0) + 1
    try:
        start_info = await read_telephony_start(websocket, provider)
        serializer = create_telephony_serializer(start_info)

        call_rec = await storage.calls.get_call_by_sid(start_info.call_sid)
        if not call_rec:
            org_id = await storage.agents.find_org_by_number(start_info.to_number)
            call_rec = await storage.calls.create_call(
                CallRecord(
                    id=f"call_{uuid4().hex[:12]}",
                    provider=provider,
                    provider_call_sid=start_info.call_sid or f"sid_{uuid4().hex[:10]}",
                    org_id=org_id,
                    direction=CallDirection.INBOUND,
                    from_number=start_info.from_number or "unknown",
                    to_number=start_info.to_number or "unknown",
                    status="in-progress",
                )
            )

        org = await storage.orgs.get_org(call_rec.org_id) if call_rec.org_id else None
        configs = await storage.agents.list_org_configs(call_rec.org_id) if call_rec.org_id else []
        active_cfg = next((c for c in configs if c.enabled), configs[0] if configs else None)
        human_phone = resolve_human_number(
            call_rec.direction, call_rec.from_number, call_rec.to_number
        )
        runtime_state = CallToolRuntimeState(
            call_id=call_rec.id,
            org_id=call_rec.org_id,
            persona=active_cfg.template_key if active_cfg else None,
            human_phone=human_phone,
            webhook_url=org.webhook_url if org else None,
            transfer_target=org.human_transfer_number if org else None,
            enforce_provenance=True,
        )
        embedder = (
            MockEmbeddingClient()
            if settings.mock_providers
            else LiteLLMEmbeddingClient(settings.embedding_model)
        )
        executor = VoiceToolExecutor(
            storage=storage,
            state=runtime_state,
            embedder=embedder,
            crm_adapter=WebhookCrmAdapter(
                webhook_url=org.webhook_url if org else None, mock_mode=settings.mock_providers
            ),
            calendar_adapter=MockCalendarAdapter(configured=True),
        )

        seq = 0
        caller_transcript_count = 0
        started_monotonic = time.monotonic()

        async def _on_caller_speech(text: str) -> None:
            runtime_state.turn_index += 1
            runtime_state.caller_tokens.extend(tokenize_speech(text))
            if looks_like_prompt_injection(text):
                await storage.compliance.record_guardrail_event(
                    GuardrailEvent(
                        id=f"ge_{uuid4().hex[:12]}",
                        call_id=call_rec.id,
                        org_id=call_rec.org_id,
                        category=GuardrailCategory.PROMPT_INJECTION,
                        source=GuardrailSource.HEURISTIC_DETECTOR,
                        detail=f"Caller utterance matched injection heuristic: {text[:120]}",
                    )
                )

        async def _persist_transcript(role: str, text: str) -> None:
            nonlocal seq, caller_transcript_count
            seq += 1
            entry_id = f"tr_{uuid4().hex[:12]}"
            if role != "agent":
                caller_transcript_count += 1
                runtime_state.last_caller_transcript_id = entry_id
            await storage.calls.append_transcript(
                TranscriptEntry(
                    id=entry_id,
                    call_id=call_rec.id,
                    role="agent" if role == "agent" else "caller",
                    text=text,
                    sequence=seq,
                )
            )

        async def _on_ended(reason: str) -> None:
            await storage.calls.update_call(
                call_rec.id,
                {"status": "completed", "disposition": runtime_state.disposition or reason},
            )

        async def _exec_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
            return await executor.execute(name, args)

        stt = MockSTTService()
        tts = MockTTSService()
        llm = MockLLMClient() if settings.mock_providers else LiteLLMClient()
        tracer = VoiceTracer(enabled=settings.tracing_enabled)
        base_persona = (
            active_cfg.persona_prompt if active_cfg else None
        ) or "You are a helpful AI voice assistant."
        greeting = (
            active_cfg.greeting_line if active_cfg else None
        ) or "Hello! Thanks for calling. How can I help you today?"
        tools = (
            build_tool_specs(
                active_cfg.tools_enabled,
                transfer_available=bool(org and org.human_transfer_number),
                crm_available=bool(org and org.webhook_url) or settings.mock_providers,
            )
            if active_cfg
            else _default_mock_tools()
        )
        session = VoiceSessionContext(
            call_sid=call_rec.provider_call_sid,
            org_id=call_rec.org_id,
            persona_prompt=compose_system_prompt(
                persona_prompt=base_persona,
                guardrails=active_cfg.guardrails if active_cfg else None,
                enabled_tools=active_cfg.tools_enabled if active_cfg else None,
                tone_style=active_cfg.tone_style if active_cfg else None,
                transfer_available=bool(org and org.human_transfer_number),
            ),
            greeting_text=greeting,
            llm_model="mock/voice-agent" if settings.mock_providers else settings.llm_model,
            llm_fallback_models=settings.llm_fallback_model_list,
            emit_sandbox_events=False,
            tools=tools,
            tool_executor=_exec_tool,
            tracer=tracer,
            provider=provider.value,
            direction=call_rec.direction.value,
            on_caller_speech=_on_caller_speech,
            on_transcript=_persist_transcript,
            on_ended=_on_ended,
        )
        await run_ws_voice_pipeline(
            websocket=websocket,
            serializer=serializer,
            stt=stt,
            tts=tts,
            llm=llm,
            session=session,
        )

        duration_seconds = max(1, int(time.monotonic() - started_monotonic))
        health = classify_call_health(
            CallHealthInput(
                final_status="completed",
                answered=True,
                turn_count=max(1, runtime_state.turn_index or seq),
                transcript_count=seq,
                caller_transcript_count=caller_transcript_count,
                had_disposition=runtime_state.disposition is not None,
                had_fabricated_capture=runtime_state.had_fabricated_capture,
                had_undelivered_outcome=runtime_state.had_undelivered_outcome,
            )
        )
        cost_cents = estimate_call_cost_cents(
            duration_seconds=duration_seconds,
            stt_provider="mock" if settings.mock_providers else settings.stt_provider,
            tts_provider="mock" if settings.mock_providers else settings.tts_provider,
            llm_provider="mock" if settings.mock_providers else "litellm",
        )
        updated = await storage.calls.update_call(
            call_rec.id,
            {
                "duration_seconds": duration_seconds,
                "status": "completed",
                "intent": runtime_state.intent,
                "disposition": runtime_state.disposition,
                "sentiment": runtime_state.sentiment,
                "captured_state": runtime_state.captured_state,
                "health_status": health.status.value,
                "health_reasons": health.reasons,
                "estimated_cost_usd_cents": cost_cents,
            },
        )
        await upsert_caller_memory_facts(
            storage.calls,
            call_rec.org_id,
            human_phone,
            runtime_state.captured_state,
            call_rec.id,
        )
        if updated is not None:
            await promote_lead_from_call(storage.leads, updated)
    finally:
        app.state.active_calls = max(0, getattr(app.state, "active_calls", 1) - 1)

