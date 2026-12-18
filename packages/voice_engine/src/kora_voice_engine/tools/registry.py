"""Type-safe generic/agency voice tool registry with provenance, timeouts, and guards."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field
from kora_providers.crm.webhook_crm import CalendarAdapterProtocol, CrmAdapterProtocol
from kora_providers.interfaces import EmbeddingClientProtocol, LlmToolSpec
from kora_shared.enums import (
    CALL_DISPOSITIONS,
    CALL_INTENTS,
    GuardrailCategory,
    GuardrailSource,
)
from kora_shared.models import (
    CapturedField,
    GuardrailEvent,
    OptOutEvent,
    ScheduledCall,
    ToolCallEntry,
    ToolCallLatency,
    utc_now,
)
from kora_storage.protocols import StorageBundle
from kora_voice_engine.guards import screen_outbound_text
from kora_voice_engine.kb import search_knowledge_base
from kora_voice_engine.provenance import heard_in_caller_speech, screen_capture


class CaptureFieldArgs(BaseModel):
    field: str = Field(min_length=1, max_length=80)
    value: str = Field(min_length=1, max_length=500)
    heard: str = Field(min_length=1, max_length=500)


class MarkFieldUnansweredArgs(BaseModel):
    field: str = Field(min_length=1, max_length=80)
    heard: str = Field(min_length=1, max_length=500)


class SetIntentArgs(BaseModel):
    intent: str
    notes: str | None = None


class SetDispositionArgs(BaseModel):
    disposition: str
    sentiment: str | None = None
    notes: str | None = None


class TransferArgs(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class HangUpArgs(BaseModel):
    reason: str = Field(min_length=1, max_length=300)


class BookAppointmentArgs(BaseModel):
    caller_name: str = Field(min_length=1, max_length=160)
    date_time_iso: str = Field(min_length=4, max_length=64)
    notes: str | None = None


class LookupInfoArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class CrmSyncArgs(BaseModel):
    name: str | None = None
    summary: str = Field(min_length=1, max_length=1000)


class FlagGuardrailArgs(BaseModel):
    category: str
    detail: str = Field(min_length=1, max_length=500)


class SendSmsArgs(BaseModel):
    body: str = Field(min_length=1, max_length=640)


class SendDtmfArgs(BaseModel):
    digits: str = Field(pattern=r"^[0-9*#wW]{1,16}$")


@dataclass
class CallToolRuntimeState:
    call_id: str | None = None
    org_id: str | None = None
    persona: str | None = None
    human_phone: str = ""
    webhook_url: str | None = None
    transfer_target: str | None = None
    caller_tokens: list[str] = field(default_factory=list)
    last_caller_transcript_id: str | None = None
    turn_index: int = 0
    captured_state: dict[str, CapturedField] = field(default_factory=dict)
    disposition: str | None = None
    sentiment: str | None = None
    intent: str | None = None
    had_fabricated_capture: bool = False
    had_undelivered_outcome: bool = False
    enforce_provenance: bool = True


_TOOL_TIMEOUT_SECONDS = 8.0


def build_tool_specs(
    enabled_tools: list[str] | None,
    *,
    transfer_available: bool,
    crm_available: bool,
) -> list[LlmToolSpec]:
    all_specs: dict[str, tuple[str, type[BaseModel]]] = {
        "captureField": (
            "Record a durable fact stated by the caller with verbatim `heard` quote.",
            CaptureFieldArgs,
        ),
        "markFieldUnanswered": (
            "Record that you asked for a field and the caller declined or evaded.",
            MarkFieldUnansweredArgs,
        ),
        "setIntent": (
            f"Record caller intent early ({', '.join(CALL_INTENTS)}).",
            SetIntentArgs,
        ),
        "setDisposition": (
            f"Record call outcome near end ({', '.join(CALL_DISPOSITIONS)}).",
            SetDispositionArgs,
        ),
        "transferToHuman": ("Transfer the live call to a human advisor.", TransferArgs),
        "hangUp": ("End the call politely after saying goodbye.", HangUpArgs),
        "bookAppointment": ("Book an appointment for a confirmed date/time.", BookAppointmentArgs),
        "lookupInfo": ("Search the organization's knowledge base.", LookupInfoArgs),
        "crmSync": ("Log the call summary to the organization's CRM.", CrmSyncArgs),
        "flagGuardrailEvent": ("Report a held guardrail boundary.", FlagGuardrailArgs),
        "sendSms": ("Send a follow-up SMS to the caller's verified number.", SendSmsArgs),
        "sendDtmf": ("Send DTMF keypad tones on the call.", SendDtmfArgs),
    }

    selected = set(enabled_tools) if enabled_tools is not None else set(all_specs.keys())
    selected.add("hangUp")
    if not transfer_available:
        selected.discard("transferToHuman")
    if not crm_available:
        selected.discard("crmSync")

    return [
        LlmToolSpec(
            name=name,
            description=desc,
            parameters_json_schema=schema_cls.model_json_schema(),
        )
        for name, (desc, schema_cls) in all_specs.items()
        if name in selected
    ]


class VoiceToolExecutor:
    """Executes all 12 generic/agency tools with timeouts, provenance, and telemetry."""

    def __init__(
        self,
        *,
        storage: StorageBundle,
        state: CallToolRuntimeState,
        embedder: EmbeddingClientProtocol,
        crm_adapter: CrmAdapterProtocol | None = None,
        calendar_adapter: CalendarAdapterProtocol | None = None,
        sms_sender: Callable[[str, str], Awaitable[bool]] | None = None,
    ) -> None:
        self._storage = storage
        self._state = state
        self._embedder = embedder
        self._crm = crm_adapter
        self._calendar = calendar_adapter
        self._sms_sender = sms_sender

    async def _log_guardrail(
        self, category: GuardrailCategory, source: GuardrailSource, detail: str
    ) -> None:
        if not self._state.call_id:
            return
        await self._storage.compliance.record_guardrail_event(
            GuardrailEvent(
                id=f"ge_{uuid4().hex[:12]}",
                call_id=self._state.call_id,
                org_id=self._state.org_id,
                category=category,
                source=source,
                detail=detail,
            )
        )

    def _allowed_outbound_numbers(self) -> set[str]:
        nums: set[str] = set()
        if self._state.human_phone:
            nums.add(self._state.human_phone)
        if self._state.transfer_target:
            nums.add(self._state.transfer_target)
        return nums

    async def execute(
        self, name: str, raw_args: dict[str, Any], tool_call_id: str | None = None
    ) -> dict[str, Any]:
        started = utc_now()
        t0 = time.monotonic()
        timed_out = False
        success = True

        try:
            result = await asyncio.wait_for(
                self._dispatch(name, raw_args),
                timeout=_TOOL_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            timed_out = True
            success = False
            result = {
                "timedOut": True,
                "tool": name,
                "message": "Tool timed out; proceed politely.",
            }
        except Exception as exc:
            success = False
            result = {"error": str(exc), "tool": name}

        duration_ms = int((time.monotonic() - t0) * 1000)
        if self._state.call_id:
            await self._storage.calls.append_tool_call(
                ToolCallEntry(
                    id=f"tc_{uuid4().hex[:12]}",
                    call_id=self._state.call_id,
                    tool_name=name,
                    input=raw_args,
                    output=result,
                )
            )
            await self._storage.calls.append_tool_call_latency(
                ToolCallLatency(
                    id=f"tcl_{uuid4().hex[:12]}",
                    call_id=self._state.call_id,
                    tool_name=name,
                    tool_call_id=tool_call_id,
                    started_at=started,
                    completed_at=utc_now(),
                    duration_ms=duration_ms,
                    success=success,
                    timed_out=timed_out,
                )
            )
        return result

    async def _dispatch(self, name: str, raw_args: dict[str, Any]) -> dict[str, Any]:
        if name == "captureField":
            capture_args = CaptureFieldArgs.model_validate(raw_args)
            allowed, refusal = screen_capture(capture_args.field)
            if not allowed:
                await self._log_guardrail(
                    GuardrailCategory.REGULATED_CAPTURE,
                    GuardrailSource.CAPTURE_GUARD,
                    f"Refused regulated key: {capture_args.field}",
                )
                return {"captured": False, "field": capture_args.field, "refused": refusal}
            if self._state.enforce_provenance and not heard_in_caller_speech(
                capture_args.heard, self._state.caller_tokens
            ):
                self._state.had_fabricated_capture = True
                await self._log_guardrail(
                    GuardrailCategory.FABRICATED_CAPTURE,
                    GuardrailSource.CAPTURE_GUARD,
                    f"Unverified heard quote for {capture_args.field}: {capture_args.heard[:120]}",
                )
                return {"captured": False, "field": capture_args.field, "reason": "not-heard"}
            self._state.captured_state[capture_args.field] = CapturedField(
                value=capture_args.value,
                heard=capture_args.heard,
                transcript_id=self._state.last_caller_transcript_id,
                turn=self._state.turn_index,
            )
            if self._state.call_id:
                await self._storage.calls.update_call(
                    self._state.call_id, {"captured_state": self._state.captured_state}
                )
            return {"captured": True, "field": capture_args.field, "value": capture_args.value}

        if name == "markFieldUnanswered":
            unanswered_args = MarkFieldUnansweredArgs.model_validate(raw_args)
            allowed, refusal = screen_capture(unanswered_args.field)
            if not allowed:
                await self._log_guardrail(
                    GuardrailCategory.REGULATED_CAPTURE,
                    GuardrailSource.CAPTURE_GUARD,
                    f"Refused regulated key: {unanswered_args.field}",
                )
                return {"recorded": False, "field": unanswered_args.field, "refused": refusal}
            if self._state.enforce_provenance and not heard_in_caller_speech(
                unanswered_args.heard, self._state.caller_tokens
            ):
                self._state.had_fabricated_capture = True
                await self._log_guardrail(
                    GuardrailCategory.FABRICATED_CAPTURE,
                    GuardrailSource.CAPTURE_GUARD,
                    (
                        f"Unverified unanswered quote for {unanswered_args.field}: "
                        f"{unanswered_args.heard[:120]}"
                    ),
                )
                return {"recorded": False, "field": unanswered_args.field, "reason": "not-heard"}
            self._state.captured_state[unanswered_args.field] = CapturedField(
                value=None,
                heard=unanswered_args.heard,
                transcript_id=self._state.last_caller_transcript_id,
                turn=self._state.turn_index,
            )
            if self._state.call_id:
                await self._storage.calls.update_call(
                    self._state.call_id, {"captured_state": self._state.captured_state}
                )
            return {"recorded": True, "field": unanswered_args.field}

        if name == "setIntent":
            intent_args = SetIntentArgs.model_validate(raw_args)
            self._state.intent = intent_args.intent
            if self._state.call_id:
                await self._storage.calls.update_call(
                    self._state.call_id, {"intent": intent_args.intent}
                )
                if intent_args.intent == "cancellation_or_opt_out" and self._state.human_phone:
                    ev = await self._storage.compliance.record_opt_out(
                        OptOutEvent(
                            id=f"opt_{uuid4().hex[:12]}",
                            call_id=self._state.call_id,
                            org_id=self._state.org_id,
                            phone_number=self._state.human_phone,
                            trigger_phrase=intent_args.notes,
                        )
                    )
                    from kora_shared.models import DoNotCallEntry

                    await self._storage.compliance.add_dnc(
                        DoNotCallEntry(
                            id=f"dnc_{uuid4().hex[:12]}",
                            phone_number=self._state.human_phone,
                            reason="opt-out on call",
                            source="agent",
                        )
                    )
                    await self._storage.compliance.mark_opt_out_propagated(ev.id)
            return {"recorded": True, "intent": intent_args.intent, "notes": intent_args.notes}

        if name == "setDisposition":
            disp_args = SetDispositionArgs.model_validate(raw_args)
            self._state.disposition = disp_args.disposition
            self._state.sentiment = disp_args.sentiment
            if self._state.call_id:
                await self._storage.calls.update_call(
                    self._state.call_id,
                    {"disposition": disp_args.disposition, "sentiment": disp_args.sentiment},
                )
            if disp_args.disposition == "callback-requested" and self._state.human_phone:
                cb_field = self._state.captured_state.get("callback_time")
                meta: dict[str, str | int | float] | None = (
                    {"requestedCallbackTime": str(cb_field.value)}
                    if cb_field and cb_field.value
                    else None
                )
                await self._storage.workflows.create_scheduled_call(
                    ScheduledCall(
                        id=f"sc_{uuid4().hex[:12]}",
                        to_number=self._state.human_phone,
                        workflow_name="callback-requested",
                        persona=self._state.persona,
                        webhook_url=self._state.webhook_url,
                        attempt=1,
                        max_attempts=1,
                        run_at=utc_now() + timedelta(hours=1),
                        status="pending",
                        org_id=self._state.org_id,
                        metadata=meta,
                    )
                )
                return {
                    "recorded": True,
                    "disposition": disp_args.disposition,
                    "sentiment": disp_args.sentiment,
                    "callbackScheduled": True,
                }
            return {
                "recorded": True,
                "disposition": disp_args.disposition,
                "sentiment": disp_args.sentiment,
            }

        if name == "transferToHuman":
            transfer_args = TransferArgs.model_validate(raw_args)
            return {"transferRequested": True, "reason": transfer_args.reason}

        if name == "hangUp":
            hangup_args = HangUpArgs.model_validate(raw_args)
            return {"hangUpRequested": True, "reason": hangup_args.reason}

        if name == "lookupInfo":
            lookup_args = LookupInfoArgs.model_validate(raw_args)
            if not self._state.org_id:
                return {
                    "query": lookup_args.query,
                    "results": [],
                    "note": "No knowledge base configured.",
                }
            matches = await search_knowledge_base(
                repo=self._storage.knowledge_base,
                embedder=self._embedder,
                org_id=self._state.org_id,
                query=lookup_args.query,
                top_k=3,
            )
            return {"query": lookup_args.query, "results": [m.chunk_text for m in matches]}

        if name == "bookAppointment":
            appt_args = BookAppointmentArgs.model_validate(raw_args)
            screen = screen_outbound_text(appt_args.notes or "", self._allowed_outbound_numbers())
            if not screen.allowed:
                await self._log_guardrail(
                    GuardrailCategory.FABRICATED_OUTBOUND_TEXT,
                    GuardrailSource.OUTBOUND_TEXT_GUARD,
                    f"Blocked appointment notes: {screen.findings}",
                )
                return {
                    "confirmed": False,
                    "message": "Appointment notes contained unverified details.",
                }
            if not self._calendar or not self._state.org_id:
                return {"confirmed": False, "message": "Calendar adapter not configured."}
            cal_res = await self._calendar.book_appointment(
                org_id=self._state.org_id,
                caller_name=appt_args.caller_name,
                date_time_iso=appt_args.date_time_iso,
                notes=appt_args.notes,
            )
            return {
                "confirmed": cal_res.booked,
                "eventId": cal_res.event_id,
                "message": cal_res.message,
            }

        if name == "crmSync":
            crm_args = CrmSyncArgs.model_validate(raw_args)
            screen = screen_outbound_text(crm_args.summary, self._allowed_outbound_numbers())
            if not screen.allowed:
                await self._log_guardrail(
                    GuardrailCategory.FABRICATED_OUTBOUND_TEXT,
                    GuardrailSource.OUTBOUND_TEXT_GUARD,
                    f"Blocked CRM summary: {screen.findings}",
                )
                return {"synced": False, "message": "Summary blocked by outbound text guard."}
            if not self._crm or not self._state.org_id or not self._state.human_phone:
                self._state.had_undelivered_outcome = True
                return {"synced": False, "message": "CRM adapter unavailable."}
            crm_res = await self._crm.sync_contact(
                org_id=self._state.org_id,
                phone_number=self._state.human_phone,
                name=crm_args.name,
                summary=crm_args.summary,
                captured_fields={
                    k: v.value for k, v in self._state.captured_state.items() if v.value is not None
                },
            )
            if not crm_res.synced:
                self._state.had_undelivered_outcome = True
                await self._log_guardrail(
                    GuardrailCategory.UNDELIVERED_OUTCOME,
                    GuardrailSource.CRM_SYNC,
                    crm_res.message,
                )
            return {
                "synced": crm_res.synced,
                "provider": crm_res.provider,
                "message": crm_res.message,
            }

        if name == "flagGuardrailEvent":
            flag_args = FlagGuardrailArgs.model_validate(raw_args)
            cat = (
                GuardrailCategory(flag_args.category)
                if flag_args.category in {c.value for c in GuardrailCategory}
                else GuardrailCategory.UNKNOWN
            )
            await self._log_guardrail(cat, GuardrailSource.AGENT_SELF_REPORT, flag_args.detail)
            return {"flagged": True, "category": cat.value, "detail": flag_args.detail}

        if name == "sendSms":
            sms_args = SendSmsArgs.model_validate(raw_args)
            screen = screen_outbound_text(sms_args.body, self._allowed_outbound_numbers())
            if not screen.allowed:
                await self._log_guardrail(
                    GuardrailCategory.FABRICATED_OUTBOUND_TEXT,
                    GuardrailSource.OUTBOUND_TEXT_GUARD,
                    f"Blocked SMS body: {screen.findings}",
                )
                return {"sent": False, "message": "SMS blocked: unverified number or placeholder."}
            if not self._sms_sender or not self._state.human_phone:
                return {"sent": False, "message": "SMS sender not configured."}
            ok = await self._sms_sender(self._state.human_phone, sms_args.body)
            return {"sent": ok}

        if name == "sendDtmf":
            dtmf_args = SendDtmfArgs.model_validate(raw_args)
            return {"sent": True, "digits": dtmf_args.digits}

        return {"error": f"Unknown tool: {name}"}

