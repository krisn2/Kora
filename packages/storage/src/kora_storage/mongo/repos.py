"""PyMongo AsyncMongoClient repository implementations (zero Motor)."""

from datetime import datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError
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


class _MongoRepo[TModel: BaseModel]:
    """Shared async Mongo collection helper using PyMongo AsyncMongoClient."""

    def __init__(
        self, db: AsyncDatabase[dict[str, Any]], name: str, model_cls: type[TModel]
    ) -> None:
        self.col: AsyncCollection[dict[str, Any]] = db[name]
        self.model_cls = model_cls

    def _to_doc(self, model: TModel) -> dict[str, Any]:
        return model.model_dump(mode="python")

    def _from_doc(self, doc: dict[str, Any] | None) -> TModel | None:
        if not doc:
            return None
        doc.pop("_id", None)
        return self.model_cls.model_validate(doc)

    async def find_one(
        self, filt: dict[str, Any], sort: list[tuple[str, int]] | None = None
    ) -> TModel | None:
        doc = await self.col.find_one(filt, {"_id": 0}, sort=sort)
        return self._from_doc(doc)

    async def find_many(
        self,
        filt: dict[str, Any],
        *,
        sort: list[tuple[str, int]] | None = None,
        limit: int = 100,
    ) -> list[TModel]:
        cursor = self.col.find(filt, {"_id": 0})
        if sort:
            cursor = cursor.sort(sort)
        if limit > 0:
            cursor = cursor.limit(limit)
        docs = await cursor.to_list(length=limit if limit > 0 else None)
        return [self.model_cls.model_validate(d) for d in docs]


class MongoUserRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._users = _MongoRepo(db, "users", User)
        self._refresh = _MongoRepo(db, "refresh_tokens", RefreshTokenRecord)

    async def create_user(self, user: User) -> User:
        stored = user.model_copy(update={"email": user.email.strip().lower()})
        try:
            await self._users.col.insert_one(self._users._to_doc(stored))
        except DuplicateKeyError as exc:
            raise ConflictError("Email already registered") from exc
        return stored

    async def get_by_email(self, email: str) -> User | None:
        return await self._users.find_one({"email": email.strip().lower()})

    async def get_by_id(self, user_id: str) -> User | None:
        return await self._users.find_one({"id": user_id})

    async def store_refresh_token(self, record: RefreshTokenRecord) -> None:
        await self._refresh.col.insert_one(self._refresh._to_doc(record))

    async def get_refresh_token(self, token_hash: str) -> RefreshTokenRecord | None:
        return await self._refresh.find_one({"token_hash": token_hash})

    async def revoke_refresh_token(self, token_hash: str) -> None:
        await self._refresh.col.update_one(
            {"token_hash": token_hash}, {"$set": {"revoked_at": utc_now()}}
        )


class MongoOrgRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._orgs = _MongoRepo(db, "orgs", Organization)
        self._members = _MongoRepo(db, "org_members", OrgMember)

    async def create_org_with_owner(
        self, org: Organization, member: OrgMember
    ) -> tuple[Organization, OrgMember]:
        existing = await self.get_member_by_user(member.user_id)
        if existing:
            existing_org = await self.get_org(existing.org_id)
            if existing_org:
                return existing_org, existing
        await self._orgs.col.insert_one(self._orgs._to_doc(org))
        try:
            await self._members.col.insert_one(self._members._to_doc(member))
        except DuplicateKeyError:
            winner = await self.get_member_by_user(member.user_id)
            if winner:
                winner_org = await self.get_org(winner.org_id)
                if winner_org:
                    return winner_org, winner
        return org, member

    async def get_org(self, org_id: str) -> Organization | None:
        return await self._orgs.find_one({"id": org_id})

    async def update_org(self, org_id: str, patch: dict[str, Any]) -> Organization | None:
        doc = await self._orgs.col.find_one_and_update(
            {"id": org_id}, {"$set": patch}, projection={"_id": 0}, return_document=True
        )
        return self._orgs._from_doc(doc)

    async def get_member_by_user(self, user_id: str) -> OrgMember | None:
        return await self._members.find_one({"user_id": user_id})

    async def list_orgs(self, limit: int = 100) -> list[Organization]:
        return await self._orgs.find_many({}, sort=[("created_at", DESCENDING)], limit=limit)

    async def list_inactive_orgs(self, cutoff: datetime) -> list[Organization]:
        return await self._orgs.find_many({"last_activity_at": {"$lt": cutoff}}, limit=500)


class MongoAgentRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._templates = _MongoRepo(db, "agent_templates", AgentTemplate)
        self._configs = _MongoRepo(db, "org_agent_configs", OrgAgentConfig)
        self._numbers = _MongoRepo(db, "org_phone_numbers", OrgPhoneNumber)

    async def list_templates(
        self, vertical: str | None = None, org_id: str | None = None, active_only: bool = True
    ) -> list[AgentTemplate]:
        filt: dict[str, Any] = {}
        if active_only:
            filt["active"] = True
        if vertical:
            filt["vertical"] = vertical
        if org_id:
            filt["$or"] = [
                {"visibility": "public"},
                {"visibility": "private", "owner_org_id": org_id},
            ]
        else:
            filt["visibility"] = "public"
        return await self._templates.find_many(filt, sort=[("key", ASCENDING)], limit=200)

    async def get_template(self, key: str) -> AgentTemplate | None:
        return await self._templates.find_one({"key": key})

    async def upsert_template(self, template: AgentTemplate) -> AgentTemplate:
        doc = self._templates._to_doc(template)
        await self._templates.col.update_one({"key": template.key}, {"$set": doc}, upsert=True)
        return template

    async def list_org_configs(self, org_id: str) -> list[OrgAgentConfig]:
        return await self._configs.find_many({"org_id": org_id}, limit=200)

    async def get_org_config(self, org_id: str, template_key: str) -> OrgAgentConfig | None:
        return await self._configs.find_one({"org_id": org_id, "template_key": template_key})

    async def upsert_org_config(self, config: OrgAgentConfig) -> OrgAgentConfig:
        updated = config.model_copy(update={"updated_at": utc_now()})
        doc = self._configs._to_doc(updated)
        await self._configs.col.update_one(
            {"org_id": updated.org_id, "template_key": updated.template_key},
            {"$set": doc},
            upsert=True,
        )
        return updated

    async def list_phone_numbers(self, org_id: str) -> list[OrgPhoneNumber]:
        return await self._numbers.find_many({"org_id": org_id}, limit=100)

    async def add_phone_number(self, number: OrgPhoneNumber) -> OrgPhoneNumber:
        await self._numbers.col.insert_one(self._numbers._to_doc(number))
        return number

    async def release_phone_number(self, org_id: str, number_id: str) -> OrgPhoneNumber | None:
        doc = await self._numbers.col.find_one_and_update(
            {"id": number_id, "org_id": org_id},
            {"$set": {"status": "released"}},
            projection={"_id": 0},
            return_document=True,
        )
        return self._numbers._from_doc(doc)

    async def find_org_by_number(self, phone_number: str) -> str | None:
        num = await self._numbers.find_one({"phone_number": phone_number, "status": "active"})
        return num.org_id if num else None


class MongoCallRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._calls = _MongoRepo(db, "calls", CallRecord)
        self._transcripts = _MongoRepo(db, "transcripts", TranscriptEntry)
        self._tool_calls = _MongoRepo(db, "tool_calls", ToolCallEntry)
        self._call_latency = _MongoRepo(db, "call_latency", CallLatency)
        self._turn_latency = _MongoRepo(db, "turn_latency", TurnLatency)
        self._tool_latency = _MongoRepo(db, "tool_call_latency", ToolCallLatency)
        self._memory = _MongoRepo(db, "caller_memory", CallerMemoryRecord)
        self._status_events = db["provider_status_events"]

    async def create_call(self, call: CallRecord) -> CallRecord:
        await self._calls.col.insert_one(self._calls._to_doc(call))
        return call

    async def get_call(self, call_id: str, org_id: str | None = None) -> CallRecord | None:
        filt: dict[str, Any] = {"id": call_id}
        if org_id is not None:
            filt["org_id"] = org_id
        return await self._calls.find_one(filt)

    async def get_call_by_sid(self, provider_call_sid: str) -> CallRecord | None:
        return await self._calls.find_one({"provider_call_sid": provider_call_sid})

    async def update_call(self, call_id: str, patch: dict[str, Any]) -> CallRecord | None:
        serialized = {
            k: (v.model_dump(mode="python") if isinstance(v, BaseModel) else v)
            for k, v in patch.items()
        }
        if "captured_state" in serialized and isinstance(serialized["captured_state"], dict):
            serialized["captured_state"] = {
                fk: (fv.model_dump(mode="python") if isinstance(fv, BaseModel) else fv)
                for fk, fv in serialized["captured_state"].items()
            }
        doc = await self._calls.col.find_one_and_update(
            {"id": call_id}, {"$set": serialized}, projection={"_id": 0}, return_document=True
        )
        return self._calls._from_doc(doc)

    async def list_org_calls(self, org_id: str, limit: int = 50) -> list[CallRecord]:
        return await self._calls.find_many(
            {"org_id": org_id}, sort=[("started_at", DESCENDING)], limit=limit
        )

    async def list_calls_in_range(
        self, org_id: str, since: datetime, limit: int = 500
    ) -> list[CallRecord]:
        return await self._calls.find_many(
            {"org_id": org_id, "started_at": {"$gte": since}},
            sort=[("started_at", DESCENDING)],
            limit=limit,
        )

    async def append_transcript(self, entry: TranscriptEntry) -> TranscriptEntry:
        await self._transcripts.col.insert_one(self._transcripts._to_doc(entry))
        return entry

    async def list_transcripts(self, call_id: str) -> list[TranscriptEntry]:
        rows = await self._transcripts.find_many(
            {"call_id": call_id},
            sort=[("sequence", ASCENDING), ("created_at", ASCENDING)],
            limit=2000,
        )
        rows.sort(key=lambda r: (r.sequence if r.sequence is not None else 10**9, r.created_at))
        return rows

    async def append_tool_call(self, entry: ToolCallEntry) -> ToolCallEntry:
        await self._tool_calls.col.insert_one(self._tool_calls._to_doc(entry))
        return entry

    async def list_tool_calls(self, call_id: str) -> list[ToolCallEntry]:
        return await self._tool_calls.find_many(
            {"call_id": call_id}, sort=[("created_at", ASCENDING)], limit=500
        )

    async def upsert_call_latency(self, latency: CallLatency) -> None:
        await self._call_latency.col.update_one(
            {"call_id": latency.call_id}, {"$set": self._call_latency._to_doc(latency)}, upsert=True
        )

    async def get_call_latency(self, call_id: str) -> CallLatency | None:
        return await self._call_latency.find_one({"call_id": call_id})

    async def append_turn_latency(self, entry: TurnLatency) -> None:
        await self._turn_latency.col.insert_one(self._turn_latency._to_doc(entry))

    async def list_turn_latencies(self, call_id: str) -> list[TurnLatency]:
        return await self._turn_latency.find_many(
            {"call_id": call_id}, sort=[("turn_index", ASCENDING)], limit=500
        )

    async def append_tool_call_latency(self, entry: ToolCallLatency) -> None:
        if entry.tool_call_id:
            await self._tool_latency.col.update_one(
                {"tool_call_id": entry.tool_call_id},
                {"$setOnInsert": self._tool_latency._to_doc(entry)},
                upsert=True,
            )
            return
        await self._tool_latency.col.insert_one(self._tool_latency._to_doc(entry))

    async def get_caller_memory(self, org_id: str, phone_number: str) -> CallerMemoryRecord | None:
        return await self._memory.find_one({"org_id": org_id, "phone_number": phone_number})

    async def upsert_caller_memory(
        self, org_id: str, phone_number: str, facts: dict[str, CapturedField], last_call_id: str
    ) -> CallerMemoryRecord:
        existing = await self.get_caller_memory(org_id, phone_number)
        merged = dict(existing.facts) if existing else {}
        merged.update(facts)
        rec = CallerMemoryRecord(
            org_id=org_id,
            phone_number=phone_number,
            facts=merged,
            last_call_id=last_call_id,
            updated_at=utc_now(),
        )
        await self._memory.col.update_one(
            {"org_id": org_id, "phone_number": phone_number},
            {"$set": self._memory._to_doc(rec)},
            upsert=True,
        )
        return rec

    async def erase_caller_data(self, org_id: str, phone_number: str) -> int:
        await self._memory.col.delete_one({"org_id": org_id, "phone_number": phone_number})
        matching = await self._calls.find_many(
            {"org_id": org_id, "$or": [{"from_number": phone_number}, {"to_number": phone_number}]},
            limit=5000,
        )
        call_ids = [c.id for c in matching]
        if call_ids:
            await self._calls.col.delete_many({"id": {"$in": call_ids}})
            await self._transcripts.col.delete_many({"call_id": {"$in": call_ids}})
            await self._tool_calls.col.delete_many({"call_id": {"$in": call_ids}})
            await self._call_latency.col.delete_many({"call_id": {"$in": call_ids}})
            await self._turn_latency.col.delete_many({"call_id": {"$in": call_ids}})
            await self._tool_latency.col.delete_many({"call_id": {"$in": call_ids}})
        return len(call_ids)

    async def mark_provider_status_event(self, call_sid: str, status: str) -> bool:
        try:
            await self._status_events.insert_one(
                {"call_sid": call_sid, "status": status, "processed_at": utc_now()}
            )
            return True
        except DuplicateKeyError:
            return False

    async def purge_calls_older_than(self, cutoff: datetime) -> int:
        old = await self._calls.find_many({"started_at": {"$lt": cutoff}}, limit=5000)
        call_ids = [c.id for c in old]
        if not call_ids:
            return 0
        res = await self._calls.col.delete_many({"id": {"$in": call_ids}})
        await self._transcripts.col.delete_many({"call_id": {"$in": call_ids}})
        await self._tool_calls.col.delete_many({"call_id": {"$in": call_ids}})
        return int(res.deleted_count)


class MongoComplianceRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._dnc = _MongoRepo(db, "do_not_call", DoNotCallEntry)
        self._consent = _MongoRepo(db, "consent_records", ConsentRecord)
        self._opt_outs = _MongoRepo(db, "opt_out_events", OptOutEvent)
        self._guardrails = _MongoRepo(db, "guardrail_events", GuardrailEvent)
        self._calls = db["calls"]

    async def is_dnc_listed(self, phone_number: str) -> bool:
        return (await self._dnc.col.count_documents({"phone_number": phone_number}, limit=1)) > 0

    async def get_dnc_entry(self, phone_number: str) -> DoNotCallEntry | None:
        return await self._dnc.find_one({"phone_number": phone_number})

    async def add_dnc(self, entry: DoNotCallEntry) -> DoNotCallEntry:
        await self._dnc.col.update_one(
            {"phone_number": entry.phone_number},
            {"$setOnInsert": self._dnc._to_doc(entry)},
            upsert=True,
        )
        return entry

    async def remove_dnc(self, phone_number: str) -> bool:
        res = await self._dnc.col.delete_one({"phone_number": phone_number})
        return bool(res.deleted_count)

    async def list_dnc(self, limit: int = 200) -> list[DoNotCallEntry]:
        return await self._dnc.find_many({}, sort=[("added_at", DESCENDING)], limit=limit)

    async def record_consent(self, record: ConsentRecord) -> ConsentRecord:
        await self._consent.col.insert_one(self._consent._to_doc(record))
        return record

    async def has_consent(self, org_id: str, data_principal: str, purpose: ConsentPurpose) -> bool:
        latest = await self._consent.find_one(
            {"org_id": org_id, "data_principal": data_principal, "purpose": str(purpose)},
            sort=[("granted_at", DESCENDING)],
        )
        if not latest or not latest.granted or latest.withdrawn_at is not None:
            return False
        return not (latest.expires_at is not None and latest.expires_at <= utc_now())

    async def list_consent_records(
        self, org_id: str, data_principal: str | None = None
    ) -> list[ConsentRecord]:
        filt: dict[str, Any] = {"org_id": org_id}
        if data_principal:
            filt["data_principal"] = data_principal
        return await self._consent.find_many(filt, sort=[("granted_at", DESCENDING)], limit=500)

    async def withdraw_consent(
        self, org_id: str, data_principal: str, purpose: ConsentPurpose
    ) -> int:
        res = await self._consent.col.update_many(
            {
                "org_id": org_id,
                "data_principal": data_principal,
                "purpose": str(purpose),
                "withdrawn_at": None,
            },
            {"$set": {"withdrawn_at": utc_now()}},
        )
        return int(res.modified_count)

    async def record_opt_out(self, event: OptOutEvent) -> OptOutEvent:
        await self._opt_outs.col.insert_one(self._opt_outs._to_doc(event))
        return event

    async def mark_opt_out_propagated(self, event_id: str) -> None:
        await self._opt_outs.col.update_one(
            {"id": event_id}, {"$set": {"dnc_propagated_at": utc_now()}}
        )

    async def list_opt_outs_for_call(self, call_id: str) -> list[OptOutEvent]:
        return await self._opt_outs.find_many(
            {"call_id": call_id}, sort=[("fired_at", ASCENDING)], limit=100
        )

    async def record_guardrail_event(self, event: GuardrailEvent) -> GuardrailEvent:
        await self._guardrails.col.insert_one(self._guardrails._to_doc(event))
        return event

    async def list_guardrail_events(
        self, org_id: str | None = None, call_id: str | None = None, limit: int = 200
    ) -> list[GuardrailEvent]:
        filt: dict[str, Any] = {}
        if org_id is not None:
            filt["org_id"] = org_id
        if call_id is not None:
            filt["call_id"] = call_id
        return await self._guardrails.find_many(filt, sort=[("fired_at", DESCENDING)], limit=limit)

    async def count_recent_attempts(self, to_number: str, since: datetime) -> int:
        return int(
            await self._calls.count_documents(
                {"to_number": to_number, "direction": "outbound", "started_at": {"$gte": since}}
            )
        )


class MongoLeadRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._leads = _MongoRepo(db, "leads", Lead)
        self._schemas = _MongoRepo(db, "lead_intake_schemas", LeadIntakeSchema)
        self._keys = _MongoRepo(db, "lead_api_keys", LeadApiKey)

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
        existing = await self.get_lead_by_phone(org_id, phone)
        if existing:
            merged = {**existing.fields, **(fields or {})}
            doc = await self._leads.col.find_one_and_update(
                {"id": existing.id},
                {
                    "$set": {
                        "name": name or existing.name,
                        "fields": merged,
                        "last_activity_at": now,
                        "updated_at": now,
                    }
                },
                projection={"_id": 0},
                return_document=True,
            )
            return self._leads._from_doc(doc) or existing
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
        await self._leads.col.insert_one(self._leads._to_doc(lead))
        return lead

    async def get_lead(self, org_id: str, lead_id: str) -> Lead | None:
        return await self._leads.find_one({"id": lead_id, "org_id": org_id})

    async def get_lead_by_phone(self, org_id: str, phone: str) -> Lead | None:
        return await self._leads.find_one({"org_id": org_id, "phone": phone})

    async def list_leads(
        self, org_id: str, status: LeadStatus | None = None, limit: int = 100
    ) -> list[Lead]:
        filt: dict[str, Any] = {"org_id": org_id}
        if status is not None:
            filt["status"] = str(status)
        return await self._leads.find_many(
            filt, sort=[("last_activity_at", DESCENDING)], limit=limit
        )

    async def update_lead(self, org_id: str, lead_id: str, patch: dict[str, Any]) -> Lead | None:
        doc = await self._leads.col.find_one_and_update(
            {"id": lead_id, "org_id": org_id},
            {"$set": {**patch, "updated_at": utc_now()}},
            projection={"_id": 0},
            return_document=True,
        )
        return self._leads._from_doc(doc)

    async def get_intake_schema(
        self, org_id: str, agent_id: str | None = None
    ) -> LeadIntakeSchema | None:
        return await self._schemas.find_one({"org_id": org_id, "agent_id": agent_id})

    async def set_intake_schema(
        self, org_id: str, fields: list[LeadFieldDef], agent_id: str | None = None
    ) -> LeadIntakeSchema:
        now = utc_now()
        existing = await self.get_intake_schema(org_id, agent_id)
        schema = LeadIntakeSchema(
            id=existing.id if existing else str(uuid4()),
            org_id=org_id,
            agent_id=agent_id,
            fields=list(fields),
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        await self._schemas.col.update_one(
            {"org_id": org_id, "agent_id": agent_id},
            {"$set": self._schemas._to_doc(schema)},
            upsert=True,
        )
        return schema

    async def reset_intake_schema(self, org_id: str, agent_id: str | None = None) -> None:
        await self._schemas.col.delete_one({"org_id": org_id, "agent_id": agent_id})

    async def create_lead_api_key(self, key: LeadApiKey) -> LeadApiKey:
        await self._keys.col.insert_one(self._keys._to_doc(key))
        return key

    async def list_lead_api_keys(self, org_id: str) -> list[LeadApiKey]:
        return await self._keys.find_many(
            {"org_id": org_id}, sort=[("created_at", DESCENDING)], limit=50
        )

    async def revoke_lead_api_key(self, org_id: str, key_id: str) -> bool:
        res = await self._keys.col.update_one(
            {"id": key_id, "org_id": org_id}, {"$set": {"revoked_at": utc_now()}}
        )
        return bool(res.modified_count)

    async def resolve_lead_api_key(self, key_hash: str) -> LeadApiKey | None:
        return await self._keys.find_one({"key_hash": key_hash, "revoked_at": None})


class MongoKnowledgeBaseRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._docs = _MongoRepo(db, "knowledge_documents", KnowledgeDocument)
        self._chunks = _MongoRepo(db, "knowledge_chunks", KnowledgeChunk)

    async def create_document(self, doc: KnowledgeDocument) -> KnowledgeDocument:
        await self._docs.col.insert_one(self._docs._to_doc(doc))
        return doc

    async def update_document(self, doc_id: str, patch: dict[str, Any]) -> KnowledgeDocument | None:
        res = await self._docs.col.find_one_and_update(
            {"id": doc_id}, {"$set": patch}, projection={"_id": 0}, return_document=True
        )
        return self._docs._from_doc(res)

    async def list_documents(self, org_id: str) -> list[KnowledgeDocument]:
        return await self._docs.find_many(
            {"org_id": org_id}, sort=[("created_at", DESCENDING)], limit=200
        )

    async def delete_document(self, org_id: str, doc_id: str) -> bool:
        res = await self._docs.col.delete_one({"id": doc_id, "org_id": org_id})
        if res.deleted_count:
            await self._chunks.col.delete_many({"document_id": doc_id, "org_id": org_id})
            return True
        return False

    async def insert_chunks(self, chunks: list[KnowledgeChunk]) -> None:
        if chunks:
            await self._chunks.col.insert_many([self._chunks._to_doc(c) for c in chunks])

    async def list_org_chunks(self, org_id: str) -> list[KnowledgeChunk]:
        return await self._chunks.find_many({"org_id": org_id}, limit=5000)


class MongoWorkflowRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._templates = _MongoRepo(db, "workflow_templates", WorkflowTemplate)
        self._configs = _MongoRepo(db, "org_workflow_configs", OrgWorkflowConfig)
        self._runs = _MongoRepo(db, "workflow_runs", WorkflowRun)
        self._scheduled = _MongoRepo(db, "scheduled_calls", ScheduledCall)

    async def list_templates(
        self, vertical: str | None = None, active_only: bool = True
    ) -> list[WorkflowTemplate]:
        filt: dict[str, Any] = {}
        if active_only:
            filt["active"] = True
        if vertical:
            filt["vertical"] = vertical
        return await self._templates.find_many(filt, limit=100)

    async def get_template(self, template_id: str) -> WorkflowTemplate | None:
        return await self._templates.find_one({"id": template_id})

    async def upsert_template(self, template: WorkflowTemplate) -> WorkflowTemplate:
        await self._templates.col.update_one(
            {"id": template.id}, {"$set": self._templates._to_doc(template)}, upsert=True
        )
        return template

    async def get_org_config(self, org_id: str, template_key: str) -> OrgWorkflowConfig | None:
        return await self._configs.find_one({"org_id": org_id, "template_key": template_key})

    async def list_org_configs(self, org_id: str) -> list[OrgWorkflowConfig]:
        return await self._configs.find_many({"org_id": org_id}, limit=100)

    async def upsert_org_config(self, config: OrgWorkflowConfig) -> OrgWorkflowConfig:
        await self._configs.col.update_one(
            {"org_id": config.org_id, "template_key": config.template_key},
            {"$set": self._configs._to_doc(config)},
            upsert=True,
        )
        return config

    async def create_run(self, run: WorkflowRun) -> WorkflowRun:
        await self._runs.col.insert_one(self._runs._to_doc(run))
        return run

    async def get_run(self, run_id: str) -> WorkflowRun | None:
        return await self._runs.find_one({"id": run_id})

    async def update_run(
        self, run_id: str, patch: dict[str, Any], expected_version: int | None = None
    ) -> WorkflowRun | None:
        filt: dict[str, Any] = {"id": run_id}
        if expected_version is not None:
            filt["version"] = expected_version
        serialized = {
            k: (
                [x.model_dump(mode="python") if isinstance(x, BaseModel) else x for x in v]
                if isinstance(v, list)
                else v
            )
            for k, v in patch.items()
        }
        doc = await self._runs.col.find_one_and_update(
            filt,
            {"$set": {**serialized, "updated_at": utc_now()}, "$inc": {"version": 1}},
            projection={"_id": 0},
            return_document=True,
        )
        return self._runs._from_doc(doc)

    async def list_runs(
        self, org_id: str | None = None, status: WorkflowRunStatus | None = None, limit: int = 100
    ) -> list[WorkflowRun]:
        filt: dict[str, Any] = {}
        if org_id is not None:
            filt["org_id"] = org_id
        if status is not None:
            filt["status"] = str(status)
        return await self._runs.find_many(filt, sort=[("created_at", DESCENDING)], limit=limit)

    async def list_due_runs(self, now: datetime, limit: int = 25) -> list[WorkflowRun]:
        return await self._runs.find_many(
            {"status": str(WorkflowRunStatus.WAITING), "next_run_at": {"$lte": now}},
            limit=limit,
        )

    async def create_scheduled_call(self, item: ScheduledCall) -> ScheduledCall:
        await self._scheduled.col.insert_one(self._scheduled._to_doc(item))
        return item

    async def get_scheduled_call(
        self, call_id: str, org_id: str | None = None
    ) -> ScheduledCall | None:
        filt: dict[str, Any] = {"id": call_id}
        if org_id is not None:
            filt["org_id"] = org_id
        return await self._scheduled.find_one(filt)

    async def list_scheduled_calls(self, org_id: str, limit: int = 100) -> list[ScheduledCall]:
        return await self._scheduled.find_many(
            {"org_id": org_id}, sort=[("run_at", DESCENDING)], limit=limit
        )

    async def list_due_scheduled_calls(self, now: datetime, limit: int = 25) -> list[ScheduledCall]:
        return await self._scheduled.find_many(
            {"status": "pending", "run_at": {"$lte": now}},
            sort=[("run_at", ASCENDING)],
            limit=limit,
        )

    async def update_scheduled_call(
        self, call_id: str, patch: dict[str, Any]
    ) -> ScheduledCall | None:
        doc = await self._scheduled.col.find_one_and_update(
            {"id": call_id}, {"$set": patch}, projection={"_id": 0}, return_document=True
        )
        return self._scheduled._from_doc(doc)


class MongoWebhookOutboxRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._items = _MongoRepo(db, "webhook_outbox", WebhookOutboxItem)

    async def enqueue(self, item: WebhookOutboxItem) -> WebhookOutboxItem:
        await self._items.col.insert_one(self._items._to_doc(item))
        return item

    async def claim_due_items(self, now: datetime, batch_size: int = 10) -> list[WebhookOutboxItem]:
        claimed: list[WebhookOutboxItem] = []
        candidates = await self._items.find_many(
            {"status": {"$in": ["pending", "failed"]}, "next_retry_at": {"$lte": now}},
            limit=batch_size,
        )
        for item in candidates:
            doc = await self._items.col.find_one_and_update(
                {"id": item.id, "status": {"$in": ["pending", "failed"]}},
                {"$set": {"status": "delivering"}},
                projection={"_id": 0},
                return_document=True,
            )
            locked = self._items._from_doc(doc)
            if locked:
                claimed.append(locked)
        return claimed

    async def mark_delivered(self, item_id: str, delivered_at: datetime) -> None:
        await self._items.col.update_one(
            {"id": item_id}, {"$set": {"status": "delivered", "delivered_at": delivered_at}}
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
        await self._items.col.update_one(
            {"id": item_id},
            {
                "$set": {
                    "attempts": attempts,
                    "status": status,
                    "next_retry_at": next_retry_at,
                    "last_error": last_error,
                }
            },
        )


class MongoIntegrationRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]], cipher: CredentialCipher) -> None:
        self._items = _MongoRepo(db, "org_integrations", OrgIntegration)
        self._cipher = cipher

    async def get_integration(self, org_id: str, provider: str) -> OrgIntegration | None:
        rec = await self._items.find_one({"org_id": org_id, "provider": provider})
        if not rec:
            return None
        return rec.model_copy(update={"credentials": self._cipher.decrypt_dict(rec.credentials)})

    async def upsert_integration(self, integration: OrgIntegration) -> OrgIntegration:
        encrypted = self._cipher.encrypt_dict(integration.credentials)
        stored = integration.model_copy(update={"credentials": encrypted, "updated_at": utc_now()})
        await self._items.col.update_one(
            {"org_id": integration.org_id, "provider": integration.provider},
            {"$set": self._items._to_doc(stored)},
            upsert=True,
        )
        return integration

    async def list_integrations(self, org_id: str) -> list[OrgIntegration]:
        items = await self._items.find_many({"org_id": org_id}, limit=50)
        return [
            item.model_copy(update={"credentials": self._cipher.decrypt_dict(item.credentials)})
            for item in items
        ]

    async def delete_integration(self, org_id: str, provider: str) -> bool:
        res = await self._items.col.delete_one({"org_id": org_id, "provider": provider})
        return bool(res.deleted_count)


class MongoFeatureFlagRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._flags = _MongoRepo(db, "feature_flags", FeatureFlag)

    async def get_effective_flags(self, org_id: str | None = None) -> dict[str, bool]:
        org_ids = ["", org_id] if org_id else [""]
        rows = await self._flags.find_many({"org_id": {"$in": org_ids}}, limit=500)
        resolved = {r.key: r.enabled for r in rows if r.org_id == ""}
        if org_id:
            for r in rows:
                if r.org_id == org_id:
                    resolved[r.key] = r.enabled
        return resolved

    async def list_flags(self) -> list[FeatureFlag]:
        return await self._flags.find_many({}, limit=500)

    async def upsert_flag(self, flag: FeatureFlag) -> FeatureFlag:
        updated = flag.model_copy(update={"updated_at": utc_now()})
        await self._flags.col.update_one(
            {"key": flag.key, "org_id": flag.org_id},
            {"$set": self._flags._to_doc(updated)},
            upsert=True,
        )
        return updated

    async def delete_flag(self, flag_id: str) -> bool:
        res = await self._flags.col.delete_one({"id": flag_id})
        return bool(res.deleted_count)


class MongoOnboardingRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._col = _MongoRepo(db, "onboarding_state", OnboardingState)

    async def get_state(self, org_id: str) -> OnboardingState:
        return (await self._col.find_one({"org_id": org_id})) or OnboardingState(org_id=org_id)

    async def update_state(
        self,
        org_id: str,
        steps: dict[str, bool] | None = None,
        dismissed: bool | None = None,
        completed_at: datetime | None = None,
    ) -> OnboardingState:
        current = await self.get_state(org_id)
        updated = current.model_copy(
            update={
                "steps": {**current.steps, **(steps or {})},
                "dismissed": current.dismissed if dismissed is None else dismissed,
                "completed_at": completed_at or current.completed_at,
                "updated_at": utc_now(),
            }
        )
        await self._col.col.update_one(
            {"org_id": org_id}, {"$set": self._col._to_doc(updated)}, upsert=True
        )
        return updated


class MongoAdminRepository:
    def __init__(self, db: AsyncDatabase[dict[str, Any]]) -> None:
        self._keys = _MongoRepo(db, "admin_keys", AdminKey)
        self._logs = _MongoRepo(db, "admin_audit_log", AdminAuditLog)

    async def create_admin_key(self, key: AdminKey) -> AdminKey:
        await self._keys.col.insert_one(self._keys._to_doc(key))
        return key

    async def list_admin_keys(self) -> list[AdminKey]:
        return await self._keys.find_many({}, sort=[("created_at", DESCENDING)], limit=100)

    async def revoke_admin_key(self, key_id: str) -> bool:
        res = await self._keys.col.update_one({"id": key_id}, {"$set": {"revoked_at": utc_now()}})
        return bool(res.modified_count)

    async def resolve_admin_key(self, key_hash: str) -> AdminKey | None:
        return await self._keys.find_one({"key_hash": key_hash, "revoked_at": None})

    async def append_audit_log(self, log: AdminAuditLog) -> AdminAuditLog:
        await self._logs.col.insert_one(self._logs._to_doc(log))
        return log

    async def list_audit_logs(self, limit: int = 100) -> list[AdminAuditLog]:
        return await self._logs.find_many({}, sort=[("created_at", DESCENDING)], limit=limit)


async def ensure_mongo_indexes(db: AsyncDatabase[dict[str, Any]]) -> None:
    """Create indexes mirroring the relational schema's access patterns."""
    await db["users"].create_index([("email", ASCENDING)], unique=True)
    await db["users"].create_index([("id", ASCENDING)], unique=True)
    await db["refresh_tokens"].create_index([("token_hash", ASCENDING)], unique=True)
    await db["orgs"].create_index([("id", ASCENDING)], unique=True)
    await db["org_members"].create_index([("user_id", ASCENDING)], unique=True)
    await db["org_members"].create_index([("org_id", ASCENDING)])
    await db["agent_templates"].create_index([("key", ASCENDING)], unique=True)
    await db["org_agent_configs"].create_index(
        [("org_id", ASCENDING), ("template_key", ASCENDING)], unique=True
    )
    await db["org_phone_numbers"].create_index([("org_id", ASCENDING), ("status", ASCENDING)])
    await db["calls"].create_index([("provider_call_sid", ASCENDING)], unique=True)
    await db["calls"].create_index([("org_id", ASCENDING), ("started_at", DESCENDING)])
    await db["calls"].create_index([("id", ASCENDING)], unique=True)
    await db["transcripts"].create_index([("call_id", ASCENDING), ("sequence", ASCENDING)])
    await db["tool_calls"].create_index([("call_id", ASCENDING)])
    await db["turn_latency"].create_index([("call_id", ASCENDING), ("turn_index", ASCENDING)])
    await db["caller_memory"].create_index(
        [("org_id", ASCENDING), ("phone_number", ASCENDING)], unique=True
    )
    await db["do_not_call"].create_index([("phone_number", ASCENDING)], unique=True)
    await db["consent_records"].create_index(
        [("org_id", ASCENDING), ("data_principal", ASCENDING), ("purpose", ASCENDING)]
    )
    await db["opt_out_events"].create_index([("call_id", ASCENDING)])
    await db["guardrail_events"].create_index([("org_id", ASCENDING), ("fired_at", DESCENDING)])
    await db["leads"].create_index([("org_id", ASCENDING), ("phone", ASCENDING)], unique=True)
    await db["lead_intake_schemas"].create_index(
        [("org_id", ASCENDING), ("agent_id", ASCENDING)], unique=True
    )
    await db["lead_api_keys"].create_index([("key_hash", ASCENDING)], unique=True)
    await db["knowledge_chunks"].create_index([("org_id", ASCENDING), ("document_id", ASCENDING)])
    await db["workflow_templates"].create_index([("id", ASCENDING)], unique=True)
    await db["org_workflow_configs"].create_index(
        [("org_id", ASCENDING), ("template_key", ASCENDING)], unique=True
    )
    await db["workflow_runs"].create_index([("id", ASCENDING)], unique=True)
    await db["workflow_runs"].create_index([("status", ASCENDING), ("next_run_at", ASCENDING)])
    await db["scheduled_calls"].create_index([("status", ASCENDING), ("run_at", ASCENDING)])
    await db["webhook_outbox"].create_index([("status", ASCENDING), ("next_retry_at", ASCENDING)])
    await db["org_integrations"].create_index(
        [("org_id", ASCENDING), ("provider", ASCENDING)], unique=True
    )
    await db["feature_flags"].create_index([("key", ASCENDING), ("org_id", ASCENDING)], unique=True)
    await db["onboarding_state"].create_index([("org_id", ASCENDING)], unique=True)
    await db["provider_status_events"].create_index(
        [("call_sid", ASCENDING), ("status", ASCENDING)], unique=True
    )


def create_mongo_client(uri: str) -> AsyncMongoClient[dict[str, Any]]:
    return AsyncMongoClient(uri)

