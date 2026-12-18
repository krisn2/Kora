"""Cross-call caller memory and lead promotion helpers."""

from kora_shared.enums import CallDirection
from kora_shared.models import CallRecord, CapturedField, Lead
from kora_storage.protocols import CallRepository, LeadRepository


def resolve_human_number(direction: CallDirection, from_number: str, to_number: str) -> str:
    return from_number if direction == CallDirection.INBOUND else to_number


async def get_caller_memory_facts(
    calls_repo: CallRepository, org_id: str | None, phone_number: str
) -> dict[str, CapturedField]:
    if not phone_number:
        return {}
    rec = await calls_repo.get_caller_memory(org_id or "", phone_number)
    return dict(rec.facts) if rec else {}


async def upsert_caller_memory_facts(
    calls_repo: CallRepository,
    org_id: str | None,
    phone_number: str,
    captured_this_call: dict[str, CapturedField],
    call_id: str,
) -> None:
    # A2 rule: do not carry unanswered (value=None) markers into cross-call memory.
    confirmed = {k: v for k, v in captured_this_call.items() if v.value is not None}
    if not phone_number or not confirmed:
        return
    await calls_repo.upsert_caller_memory(org_id or "", phone_number, confirmed, call_id)


async def promote_lead_from_call(
    leads_repo: LeadRepository,
    call: CallRecord,
) -> Lead | None:
    if not call.org_id:
        return None
    phone = resolve_human_number(call.direction, call.from_number, call.to_number)
    if not phone or phone == "unknown":
        return None
    fields = {k: str(v.value) for k, v in call.captured_state.items() if v.value is not None}
    name = fields.get("full_name") or fields.get("caller_name") or fields.get("name")
    return await leads_repo.upsert_lead(
        call.org_id,
        phone,
        name=name,
        fields=fields,
        source="call",
    )

