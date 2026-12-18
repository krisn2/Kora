"""In-memory repository implementations matching MongoDB semantics for fast tests & local dev."""

import copy
from datetime import datetime
from typing import Any
from uuid import uuid4

from kora_shared.enums import ConsentPurpose, LeadSource, LeadStatus, WorkflowRunStatus
from kora_shared.errors import ConflictError
from kora_shared.models import (
    AdminAuditLog,
    AdminKey,
    AgentTemplate,
    CallerMemoryRecord,
    CallLatency,
    CallRecord,
    CapturedField,
    ConsentRecord,
    DoNotCallEntry,
    FeatureFlag,
    GuardrailEvent,
    KnowledgeChunk,
    KnowledgeDocument,
    Lead,
    LeadApiKey,
    LeadFieldDef,
    LeadIntakeSchema,
    OnboardingState,
    OptOutEvent,
    OrgAgentConfig,
    Organization,
    OrgIntegration,
    OrgMember,
    OrgPhoneNumber,
    OrgWorkflowConfig,
    RefreshTokenRecord,
    ScheduledCall,
    ToolCallEntry,
    ToolCallLatency,
    TranscriptEntry,
    TurnLatency,
    User,
    WebhookOutboxItem,
    WorkflowRun,
    WorkflowTemplate,
    utc_now,
)
from kora_storage.crypto import CredentialCipher
from kora_storage.memory.state import (
    MemoryCallSessionStore,
    MemoryOneTimeTokenStore,
    MemoryRateLimiter,
    MemoryTtsAudioCache,
)
from kora_storage.protocols import StorageBundle


class MemoryUserRepository:
    def __init__(self) -> None:
        self._users: dict[str, User] = {}
        self._by_email: dict[str, str] = {}
        self._refresh: dict[str, RefreshTokenRecord] = {}

    async def create_user(self, user: User) -> User:
        email_key = user.email.strip().lower()
        if email_key in self._by_email:
            raise ConflictError("Email already registered")
        stored = user.model_copy(update={"email": email_key})
        self._users[stored.id] = stored
        self._by_email[email_key] = stored.id
        return stored

    async def get_by_email(self, email: str) -> User | None:
        uid = self._by_email.get(email.strip().lower())
        return self._users.get(uid) if uid else None

    async def get_by_id(self, user_id: str) -> User | None:
        return self._users.get(user_id)

    async def store_refresh_token(self, record: RefreshTokenRecord) -> None:
        self._refresh[record.token_hash] = record

    async def get_refresh_token(self, token_hash: str) -> RefreshTokenRecord | None:
        return self._refresh.get(token_hash)

    async def revoke_refresh_token(self, token_hash: str) -> None:
        rec = self._refresh.get(token_hash)
        if rec:
            self._refresh[token_hash] = rec.model_copy(update={"revoked_at": utc_now()})


class MemoryOrgRepository:
    def __init__(self) -> None:
        self._orgs: dict[str, Organization] = {}
        self._members_by_user: dict[str, OrgMember] = {}

    async def create_org_with_owner(
        self, org: Organization, member: OrgMember
    ) -> tuple[Organization, OrgMember]:
        if member.user_id in self._members_by_user:
            existing_member = self._members_by_user[member.user_id]
            return self._orgs[existing_member.org_id], existing_member
        self._orgs[org.id] = org
        self._members_by_user[member.user_id] = member
        return org, member

    async def get_org(self, org_id: str) -> Organization | None:
        return self._orgs.get(org_id)

    async def update_org(self, org_id: str, patch: dict[str, Any]) -> Organization | None:
        existing = self._orgs.get(org_id)
        if not existing:
            return None
        updated = existing.model_copy(update=patch)
        self._orgs[org_id] = updated
        return updated

    async def get_member_by_user(self, user_id: str) -> OrgMember | None:
        return self._members_by_user.get(user_id)

    async def list_orgs(self, limit: int = 100) -> list[Organization]:
        return list(self._orgs.values())[:limit]

    async def list_inactive_orgs(self, cutoff: datetime) -> list[Organization]:
        return [o for o in self._orgs.values() if o.last_activity_at < cutoff]


class MemoryAgentRepository:
    def __init__(self) -> None:
        self._templates: dict[str, AgentTemplate] = {}
        self._configs: dict[tuple[str, str], OrgAgentConfig] = {}
        self._numbers: dict[str, OrgPhoneNumber] = {}

    async def list_templates(
        self, vertical: str | None = None, org_id: str | None = None, active_only: bool = True
    ) -> list[AgentTemplate]:
        out: list[AgentTemplate] = []
        for t in self._templates.values():
            if active_only and not t.active:
                continue
            if vertical and t.vertical != vertical:
                continue
            if t.visibility == "private" and t.owner_org_id != org_id:
                continue
            out.append(t)
        return sorted(out, key=lambda x: x.key)

    async def get_template(self, key: str) -> AgentTemplate | None:
        return self._templates.get(key)

    async def upsert_template(self, template: AgentTemplate) -> AgentTemplate:
        self._templates[template.key] = template
        return template

    async def list_org_configs(self, org_id: str) -> list[OrgAgentConfig]:
        return [c for (oid, _), c in self._configs.items() if oid == org_id]

    async def get_org_config(self, org_id: str, template_key: str) -> OrgAgentConfig | None:
        return self._configs.get((org_id, template_key))

    async def upsert_org_config(self, config: OrgAgentConfig) -> OrgAgentConfig:
        updated = config.model_copy(update={"updated_at": utc_now()})
        self._configs[(config.org_id, config.template_key)] = updated
        return updated

    async def list_phone_numbers(self, org_id: str) -> list[OrgPhoneNumber]:
        return [n for n in self._numbers.values() if n.org_id == org_id]

    async def add_phone_number(self, number: OrgPhoneNumber) -> OrgPhoneNumber:
        self._numbers[number.id] = number
        return number

    async def release_phone_number(self, org_id: str, number_id: str) -> OrgPhoneNumber | None:
        num = self._numbers.get(number_id)
        if not num or num.org_id != org_id:
            return None
        updated = num.model_copy(update={"status": "released"})
        self._numbers[number_id] = updated
        return updated

    async def find_org_by_number(self, phone_number: str) -> str | None:
        for num in self._numbers.values():
            if num.phone_number == phone_number and num.status == "active":
                return num.org_id
        return None


class MemoryCallRepository:
    def __init__(self) -> None:
        self._calls: dict[str, CallRecord] = {}
        self._by_sid: dict[str, str] = {}
        self._transcripts: dict[str, list[TranscriptEntry]] = {}
        self._tool_calls: dict[str, list[ToolCallEntry]] = {}
        self._call_latency: dict[str, CallLatency] = {}
        self._turn_latencies: dict[str, list[TurnLatency]] = {}
        self._tool_latencies: dict[str, list[ToolCallLatency]] = {}
        self._caller_memory: dict[tuple[str, str], CallerMemoryRecord] = {}
        self._status_events: set[tuple[str, str]] = set()

    async def create_call(self, call: CallRecord) -> CallRecord:
        self._calls[call.id] = call
        self._by_sid[call.provider_call_sid] = call.id
        return call

    async def get_call(self, call_id: str, org_id: str | None = None) -> CallRecord | None:
        c = self._calls.get(call_id)
        if not c:
            return None
        if org_id is not None and c.org_id != org_id:
            return None
        return c

    async def get_call_by_sid(self, provider_call_sid: str) -> CallRecord | None:
        cid = self._by_sid.get(provider_call_sid)
        return self._calls.get(cid) if cid else None

    async def update_call(self, call_id: str, patch: dict[str, Any]) -> CallRecord | None:
        c = self._calls.get(call_id)
        if not c:
            return None
        updated = c.model_copy(update=patch)
        self._calls[call_id] = updated
        return updated

    async def list_org_calls(self, org_id: str, limit: int = 50) -> list[CallRecord]:
        items = [c for c in self._calls.values() if c.org_id == org_id]
        items.sort(key=lambda x: x.started_at, reverse=True)
        return items[:limit]

    async def list_calls_in_range(
        self, org_id: str, since: datetime, limit: int = 500
    ) -> list[CallRecord]:
        items = [c for c in self._calls.values() if c.org_id == org_id and c.started_at >= since]
        items.sort(key=lambda x: x.started_at, reverse=True)
        return items[:limit]

    async def append_transcript(self, entry: TranscriptEntry) -> TranscriptEntry:
        self._transcripts.setdefault(entry.call_id, []).append(entry)
        return entry

    async def list_transcripts(self, call_id: str) -> list[TranscriptEntry]:
        rows = list(self._transcripts.get(call_id, []))
        rows.sort(key=lambda r: (r.sequence if r.sequence is not None else 10**9, r.created_at))
        return rows

    async def append_tool_call(self, entry: ToolCallEntry) -> ToolCallEntry:
        self._tool_calls.setdefault(entry.call_id, []).append(entry)
        return entry

    async def list_tool_calls(self, call_id: str) -> list[ToolCallEntry]:
        return list(self._tool_calls.get(call_id, []))

    async def upsert_call_latency(self, latency: CallLatency) -> None:
        self._call_latency[latency.call_id] = latency

    async def get_call_latency(self, call_id: str) -> CallLatency | None:
        return self._call_latency.get(call_id)

    async def append_turn_latency(self, entry: TurnLatency) -> None:
        self._turn_latencies.setdefault(entry.call_id, []).append(entry)

    async def list_turn_latencies(self, call_id: str) -> list[TurnLatency]:
        return list(self._turn_latencies.get(call_id, []))

    async def append_tool_call_latency(self, entry: ToolCallLatency) -> None:
        self._tool_latencies.setdefault(entry.call_id, []).append(entry)

    async def get_caller_memory(self, org_id: str, phone_number: str) -> CallerMemoryRecord | None:
        return self._caller_memory.get((org_id, phone_number))

    async def upsert_caller_memory(
        self, org_id: str, phone_number: str, facts: dict[str, CapturedField], last_call_id: str
    ) -> CallerMemoryRecord:
        existing = self._caller_memory.get((org_id, phone_number))
        merged = dict(existing.facts) if existing else {}
        merged.update(facts)
        rec = CallerMemoryRecord(
            org_id=org_id,
            phone_number=phone_number,
            facts=merged,
            last_call_id=last_call_id,
            updated_at=utc_now(),
        )
        self._caller_memory[(org_id, phone_number)] = rec
        return rec

    async def erase_caller_data(self, org_id: str, phone_number: str) -> int:
        deleted = 0
        self._caller_memory.pop((org_id, phone_number), None)
        for cid, call in list(self._calls.items()):
            if call.org_id == org_id and (
                call.from_number == phone_number or call.to_number == phone_number
            ):
                self._calls.pop(cid, None)
                self._by_sid.pop(call.provider_call_sid, None)
                self._transcripts.pop(cid, None)
                self._tool_calls.pop(cid, None)
                self._call_latency.pop(cid, None)
                self._turn_latencies.pop(cid, None)
                self._tool_latencies.pop(cid, None)
                deleted += 1
        return deleted

    async def mark_provider_status_event(self, call_sid: str, status: str) -> bool:
        key = (call_sid, status)
        if key in self._status_events:
            return False
        self._status_events.add(key)
        return True

    async def purge_calls_older_than(self, cutoff: datetime) -> int:
        to_delete = [cid for cid, c in self._calls.items() if c.started_at < cutoff]
        for cid in to_delete:
            call = self._calls.pop(cid)
            self._by_sid.pop(call.provider_call_sid, None)
            self._transcripts.pop(cid, None)
            self._tool_calls.pop(cid, None)
        return len(to_delete)


class MemoryComplianceRepository:
    def __init__(self) -> None:
        self._dnc: dict[str, DoNotCallEntry] = {}
        self._consents: list[ConsentRecord] = []
        self._opt_outs: dict[str, OptOutEvent] = {}
        self._guardrails: list[GuardrailEvent] = []
        self._attempts: list[tuple[str, datetime]] = []

    async def is_dnc_listed(self, phone_number: str) -> bool:
        return phone_number in self._dnc

    async def get_dnc_entry(self, phone_number: str) -> DoNotCallEntry | None:
        return self._dnc.get(phone_number)

    async def add_dnc(self, entry: DoNotCallEntry) -> DoNotCallEntry:
        self._dnc[entry.phone_number] = entry
        return entry

    async def remove_dnc(self, phone_number: str) -> bool:
        return self._dnc.pop(phone_number, None) is not None

    async def list_dnc(self, limit: int = 200) -> list[DoNotCallEntry]:
        return list(self._dnc.values())[:limit]

    async def record_consent(self, record: ConsentRecord) -> ConsentRecord:
        self._consents.append(record)
        return record

    async def has_consent(self, org_id: str, data_principal: str, purpose: ConsentPurpose) -> bool:
        now = utc_now()
        matching = [
            c
            for c in self._consents
            if c.org_id == org_id and c.data_principal == data_principal and c.purpose == purpose
        ]
        if not matching:
            return False
        latest = max(matching, key=lambda c: c.granted_at)
        if not latest.granted or latest.withdrawn_at is not None:
            return False
        return not (latest.expires_at is not None and latest.expires_at <= now)

    async def list_consent_records(
        self, org_id: str, data_principal: str | None = None
    ) -> list[ConsentRecord]:
        return [
            c
            for c in self._consents
            if c.org_id == org_id and (data_principal is None or c.data_principal == data_principal)
        ]

    async def withdraw_consent(
        self, org_id: str, data_principal: str, purpose: ConsentPurpose
    ) -> int:
        now = utc_now()
        count = 0
        for idx, rec in enumerate(self._consents):
            if (
                rec.org_id == org_id
                and rec.data_principal == data_principal
                and rec.purpose == purpose
                and rec.withdrawn_at is None
            ):
                self._consents[idx] = rec.model_copy(update={"withdrawn_at": now})
                count += 1
        return count

    async def record_opt_out(self, event: OptOutEvent) -> OptOutEvent:
        self._opt_outs[event.id] = event
        return event

    async def mark_opt_out_propagated(self, event_id: str) -> None:
        ev = self._opt_outs.get(event_id)
        if ev:
            self._opt_outs[event_id] = ev.model_copy(update={"dnc_propagated_at": utc_now()})

    async def list_opt_outs_for_call(self, call_id: str) -> list[OptOutEvent]:
        return [e for e in self._opt_outs.values() if e.call_id == call_id]

    async def record_guardrail_event(self, event: GuardrailEvent) -> GuardrailEvent:
        self._guardrails.append(event)
        return event

    async def list_guardrail_events(
        self, org_id: str | None = None, call_id: str | None = None, limit: int = 200
    ) -> list[GuardrailEvent]:
        items = [
            g
            for g in self._guardrails
            if (org_id is None or g.org_id == org_id) and (call_id is None or g.call_id == call_id)
        ]
        items.sort(key=lambda x: x.fired_at, reverse=True)
        return items[:limit]

    async def count_recent_attempts(self, to_number: str, since: datetime) -> int:
        return sum(1 for num, ts in self._attempts if num == to_number and ts >= since)

    def record_attempt_for_test(self, to_number: str, at: datetime | None = None) -> None:
        self._attempts.append((to_number, at or utc_now()))


class MemoryLeadRepository:
    def __init__(self) -> None:
        self._leads: dict[str, Lead] = {}
        self._by_org_phone: dict[tuple[str, str], str] = {}
        self._schemas: dict[tuple[str, str | None], LeadIntakeSchema] = {}
        self._api_keys: dict[str, LeadApiKey] = {}

    async def upsert_lead(
        self,
        org_id: str,
        phone: str,
        *,
        name: str | None = None,
        fields: dict[str, str] | None = None,
        source: str = "manual",
    ) -> Lead:
        now = utc_now()
        existing_id = self._by_org_phone.get((org_id, phone))
        if existing_id:
            existing = self._leads[existing_id]
            merged_fields = {**existing.fields, **(fields or {})}
            updated = existing.model_copy(
                update={
                    "name": name or existing.name,
                    "fields": merged_fields,
                    "last_activity_at": now,
                    "updated_at": now,
                }
            )
            self._leads[existing_id] = updated
            return updated
        lead = Lead(
            id=str(uuid4()),
            org_id=org_id,
            phone=phone,
            name=name,
            fields=dict(fields or {}),
            source=LeadSource(source),
            first_seen_at=now,
            last_activity_at=now,
            created_at=now,
            updated_at=now,
        )
        self._leads[lead.id] = lead
        self._by_org_phone[(org_id, phone)] = lead.id
        return lead

    async def get_lead(self, org_id: str, lead_id: str) -> Lead | None:
        lead = self._leads.get(lead_id)
        return lead if lead and lead.org_id == org_id else None

    async def get_lead_by_phone(self, org_id: str, phone: str) -> Lead | None:
        lid = self._by_org_phone.get((org_id, phone))
        return self._leads.get(lid) if lid else None

    async def list_leads(
        self, org_id: str, status: LeadStatus | None = None, limit: int = 100
    ) -> list[Lead]:
        items = [
            lead
            for lead in self._leads.values()
            if lead.org_id == org_id and (status is None or lead.status == status)
        ]
        items.sort(key=lambda x: x.last_activity_at, reverse=True)
        return items[:limit]

    async def update_lead(self, org_id: str, lead_id: str, patch: dict[str, Any]) -> Lead | None:
        lead = await self.get_lead(org_id, lead_id)
        if not lead:
            return None
        updated = lead.model_copy(update={**patch, "updated_at": utc_now()})
        self._leads[lead_id] = updated
        return updated

    async def get_intake_schema(
        self, org_id: str, agent_id: str | None = None
    ) -> LeadIntakeSchema | None:
        return self._schemas.get((org_id, agent_id))

    async def set_intake_schema(
        self, org_id: str, fields: list[LeadFieldDef], agent_id: str | None = None
    ) -> LeadIntakeSchema:
        existing = self._schemas.get((org_id, agent_id))
        now = utc_now()
        schema = LeadIntakeSchema(
            id=existing.id if existing else str(uuid4()),
            org_id=org_id,
            agent_id=agent_id,
            fields=list(fields),
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self._schemas[(org_id, agent_id)] = schema
        return schema

    async def reset_intake_schema(self, org_id: str, agent_id: str | None = None) -> None:
        self._schemas.pop((org_id, agent_id), None)

    async def create_lead_api_key(self, key: LeadApiKey) -> LeadApiKey:
        self._api_keys[key.id] = key
        return key

    async def list_lead_api_keys(self, org_id: str) -> list[LeadApiKey]:
        return [k for k in self._api_keys.values() if k.org_id == org_id]

    async def revoke_lead_api_key(self, org_id: str, key_id: str) -> bool:
        k = self._api_keys.get(key_id)
        if not k or k.org_id != org_id:
            return False
        self._api_keys[key_id] = k.model_copy(update={"revoked_at": utc_now()})
        return True

    async def resolve_lead_api_key(self, key_hash: str) -> LeadApiKey | None:
        for k in self._api_keys.values():
            if k.key_hash == key_hash and k.revoked_at is None:
                return k
        return None


class MemoryKnowledgeBaseRepository:
    def __init__(self) -> None:
        self._docs: dict[str, KnowledgeDocument] = {}
        self._chunks: list[KnowledgeChunk] = []

    async def create_document(self, doc: KnowledgeDocument) -> KnowledgeDocument:
        self._docs[doc.id] = doc
        return doc

    async def update_document(self, doc_id: str, patch: dict[str, Any]) -> KnowledgeDocument | None:
        doc = self._docs.get(doc_id)
        if not doc:
            return None
        updated = doc.model_copy(update=patch)
        self._docs[doc_id] = updated
        return updated

    async def list_documents(self, org_id: str) -> list[KnowledgeDocument]:
        return [d for d in self._docs.values() if d.org_id == org_id]

    async def delete_document(self, org_id: str, doc_id: str) -> bool:
        doc = self._docs.get(doc_id)
        if not doc or doc.org_id != org_id:
            return False
        self._docs.pop(doc_id, None)
        self._chunks = [c for c in self._chunks if c.document_id != doc_id]
        return True

    async def insert_chunks(self, chunks: list[KnowledgeChunk]) -> None:
        self._chunks.extend(chunks)

    async def list_org_chunks(self, org_id: str) -> list[KnowledgeChunk]:
        return [c for c in self._chunks if c.org_id == org_id]


class MemoryWorkflowRepository:
    def __init__(self) -> None:
        self._templates: dict[str, WorkflowTemplate] = {}
        self._configs: dict[tuple[str, str], OrgWorkflowConfig] = {}
        self._runs: dict[str, WorkflowRun] = {}
        self._scheduled: dict[str, ScheduledCall] = {}

    async def list_templates(
        self, vertical: str | None = None, active_only: bool = True
    ) -> list[WorkflowTemplate]:
        return [
            t
            for t in self._templates.values()
            if (not active_only or t.active) and (vertical is None or t.vertical == vertical)
        ]

    async def get_template(self, template_id: str) -> WorkflowTemplate | None:
        return self._templates.get(template_id)

    async def upsert_template(self, template: WorkflowTemplate) -> WorkflowTemplate:
        self._templates[template.id] = template
        return template

    async def get_org_config(self, org_id: str, template_key: str) -> OrgWorkflowConfig | None:
        return self._configs.get((org_id, template_key))

    async def list_org_configs(self, org_id: str) -> list[OrgWorkflowConfig]:
        return [c for (oid, _), c in self._configs.items() if oid == org_id]

    async def upsert_org_config(self, config: OrgWorkflowConfig) -> OrgWorkflowConfig:
        self._configs[(config.org_id, config.template_key)] = copy.deepcopy(config)
        return config

    async def create_run(self, run: WorkflowRun) -> WorkflowRun:
        self._runs[run.id] = run
        return run

    async def get_run(self, run_id: str) -> WorkflowRun | None:
        return self._runs.get(run_id)

    async def update_run(
        self, run_id: str, patch: dict[str, Any], expected_version: int | None = None
    ) -> WorkflowRun | None:
        run = self._runs.get(run_id)
        if not run:
            return None
        if expected_version is not None and run.version != expected_version:
            return None
        updated = run.model_copy(
            update={**patch, "version": run.version + 1, "updated_at": utc_now()}
        )
        self._runs[run_id] = updated
        return updated

    async def list_runs(
        self, org_id: str | None = None, status: WorkflowRunStatus | None = None, limit: int = 100
    ) -> list[WorkflowRun]:
        items = [
            r
            for r in self._runs.values()
            if (org_id is None or r.org_id == org_id) and (status is None or r.status == status)
        ]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return items[:limit]

    async def list_due_runs(self, now: datetime, limit: int = 25) -> list[WorkflowRun]:
        due = [
            r
            for r in self._runs.values()
            if r.status == WorkflowRunStatus.WAITING
            and r.next_run_at is not None
            and r.next_run_at <= now
        ]
        return due[:limit]

    async def create_scheduled_call(self, item: ScheduledCall) -> ScheduledCall:
        self._scheduled[item.id] = item
        return item

    async def get_scheduled_call(
        self, call_id: str, org_id: str | None = None
    ) -> ScheduledCall | None:
        item = self._scheduled.get(call_id)
        if not item:
            return None
        if org_id is not None and item.org_id != org_id:
            return None
        return item

    async def list_scheduled_calls(self, org_id: str, limit: int = 100) -> list[ScheduledCall]:
        items = [s for s in self._scheduled.values() if s.org_id == org_id]
        items.sort(key=lambda s: s.run_at, reverse=True)
        return items[:limit]

    async def list_due_scheduled_calls(self, now: datetime, limit: int = 25) -> list[ScheduledCall]:
        return [s for s in self._scheduled.values() if s.status == "pending" and s.run_at <= now][
            :limit
        ]

    async def update_scheduled_call(
        self, call_id: str, patch: dict[str, Any]
    ) -> ScheduledCall | None:
        item = self._scheduled.get(call_id)
        if not item:
            return None
        updated = item.model_copy(update=patch)
        self._scheduled[call_id] = updated
        return updated


class MemoryWebhookOutboxRepository:
    def __init__(self) -> None:
        self._items: dict[str, WebhookOutboxItem] = {}

    async def enqueue(self, item: WebhookOutboxItem) -> WebhookOutboxItem:
        self._items[item.id] = item
        return item

    async def claim_due_items(self, now: datetime, batch_size: int = 10) -> list[WebhookOutboxItem]:
        claimed: list[WebhookOutboxItem] = []
        for item_id, item in list(self._items.items()):
            if item.status in {"pending", "failed"} and item.next_retry_at <= now:
                locked = item.model_copy(update={"status": "delivering"})
                self._items[item_id] = locked
                claimed.append(locked)
                if len(claimed) >= batch_size:
                    break
        return claimed

    async def mark_delivered(self, item_id: str, delivered_at: datetime) -> None:
        item = self._items.get(item_id)
        if item:
            self._items[item_id] = item.model_copy(
                update={"status": "delivered", "delivered_at": delivered_at}
            )

    async def mark_failed(
        self,
        item_id: str,
        *,
        attempts: int,
        status: str,
        next_retry_at: datetime,
        last_error: str,
    ) -> None:
        item = self._items.get(item_id)
        if item:
            self._items[item_id] = item.model_copy(
                update={
                    "attempts": attempts,
                    "status": status,
                    "next_retry_at": next_retry_at,
                    "last_error": last_error,
                }
            )


class MemoryIntegrationRepository:
    def __init__(self, cipher: CredentialCipher) -> None:
        self._cipher = cipher
        self._items: dict[tuple[str, str], OrgIntegration] = {}

    async def get_integration(self, org_id: str, provider: str) -> OrgIntegration | None:
        rec = self._items.get((org_id, provider))
        if not rec:
            return None
        return rec.model_copy(update={"credentials": self._cipher.decrypt_dict(rec.credentials)})

    async def upsert_integration(self, integration: OrgIntegration) -> OrgIntegration:
        encrypted = self._cipher.encrypt_dict(integration.credentials)
        stored = integration.model_copy(update={"credentials": encrypted, "updated_at": utc_now()})
        self._items[(integration.org_id, integration.provider)] = stored
        return integration

    async def list_integrations(self, org_id: str) -> list[OrgIntegration]:
        out: list[OrgIntegration] = []
        for (oid, _), rec in self._items.items():
            if oid == org_id:
                out.append(
                    rec.model_copy(
                        update={"credentials": self._cipher.decrypt_dict(rec.credentials)}
                    )
                )
        return out

    async def delete_integration(self, org_id: str, provider: str) -> bool:
        return self._items.pop((org_id, provider), None) is not None


class MemoryFeatureFlagRepository:
    def __init__(self) -> None:
        self._flags: dict[str, FeatureFlag] = {}

    async def get_effective_flags(self, org_id: str | None = None) -> dict[str, bool]:
        resolved: dict[str, bool] = {}
        for f in self._flags.values():
            if f.org_id == "":
                resolved[f.key] = f.enabled
        if org_id:
            for f in self._flags.values():
                if f.org_id == org_id:
                    resolved[f.key] = f.enabled
        return resolved

    async def list_flags(self) -> list[FeatureFlag]:
        return list(self._flags.values())

    async def upsert_flag(self, flag: FeatureFlag) -> FeatureFlag:
        for fid, existing in list(self._flags.items()):
            if existing.key == flag.key and existing.org_id == flag.org_id:
                updated = existing.model_copy(
                    update={
                        "enabled": flag.enabled,
                        "description": flag.description,
                        "updated_at": utc_now(),
                    }
                )
                self._flags[fid] = updated
                return updated
        self._flags[flag.id] = flag
        return flag

    async def delete_flag(self, flag_id: str) -> bool:
        return self._flags.pop(flag_id, None) is not None


class MemoryOnboardingRepository:
    def __init__(self) -> None:
        self._states: dict[str, OnboardingState] = {}

    async def get_state(self, org_id: str) -> OnboardingState:
        return self._states.get(org_id) or OnboardingState(org_id=org_id)

    async def update_state(
        self,
        org_id: str,
        steps: dict[str, bool] | None = None,
        dismissed: bool | None = None,
        completed_at: datetime | None = None,
    ) -> OnboardingState:
        current = await self.get_state(org_id)
        merged_steps = {**current.steps, **(steps or {})}
        updated = current.model_copy(
            update={
                "steps": merged_steps,
                "dismissed": current.dismissed if dismissed is None else dismissed,
                "completed_at": completed_at or current.completed_at,
                "updated_at": utc_now(),
            }
        )
        self._states[org_id] = updated
        return updated


class MemoryAdminRepository:
    def __init__(self) -> None:
        self._keys: dict[str, AdminKey] = {}
        self._logs: list[AdminAuditLog] = []

    async def create_admin_key(self, key: AdminKey) -> AdminKey:
        self._keys[key.id] = key
        return key

    async def list_admin_keys(self) -> list[AdminKey]:
        return list(self._keys.values())

    async def revoke_admin_key(self, key_id: str) -> bool:
        k = self._keys.get(key_id)
        if not k:
            return False
        self._keys[key_id] = k.model_copy(update={"revoked_at": utc_now()})
        return True

    async def resolve_admin_key(self, key_hash: str) -> AdminKey | None:
        for k in self._keys.values():
            if k.key_hash == key_hash and k.revoked_at is None:
                return k
        return None

    async def append_audit_log(self, log: AdminAuditLog) -> AdminAuditLog:
        self._logs.append(log)
        return log

    async def list_audit_logs(self, limit: int = 100) -> list[AdminAuditLog]:
        return sorted(self._logs, key=lambda x: x.created_at, reverse=True)[:limit]


def create_memory_storage(encryption_secret: str = "") -> StorageBundle:
    """Create a complete in-memory StorageBundle for local dev or unit tests."""
    cipher = CredentialCipher(encryption_secret)
    return StorageBundle(
        users=MemoryUserRepository(),
        orgs=MemoryOrgRepository(),
        agents=MemoryAgentRepository(),
        calls=MemoryCallRepository(),
        compliance=MemoryComplianceRepository(),
        leads=MemoryLeadRepository(),
        knowledge_base=MemoryKnowledgeBaseRepository(),
        workflows=MemoryWorkflowRepository(),
        webhook_outbox=MemoryWebhookOutboxRepository(),
        integrations=MemoryIntegrationRepository(cipher),
        feature_flags=MemoryFeatureFlagRepository(),
        onboarding=MemoryOnboardingRepository(),
        admin=MemoryAdminRepository(),
        sessions=MemoryCallSessionStore(),
        tts_cache=MemoryTtsAudioCache(),
        rate_limiter=MemoryRateLimiter(),
        test_call_tokens=MemoryOneTimeTokenStore(),
    )

