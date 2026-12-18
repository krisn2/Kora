"""Regulatory audit trail assembly and human-readable export."""

from dataclasses import dataclass
from datetime import datetime

from kora_shared.enums import ConsentPurpose
from kora_shared.models import CallRecord, ConsentRecord, OptOutEvent, TranscriptEntry
from kora_storage.protocols import CallRepository, ComplianceRepository


@dataclass(frozen=True)
class ConsentBasisEntry:
    purpose: ConsentPurpose
    tier: str
    granted_at: datetime
    version: str
    channel: str
    source: str
    active: bool
    withdrawn_at: datetime | None


@dataclass(frozen=True)
class CallAuditRecord:
    call_id: str
    direction: str
    from_number: str
    to_number: str
    started_at: datetime
    ended_at: datetime | None
    status: str
    disposition: str | None
    disclosure_confirmed: bool
    disclosure_fired_at: datetime | None
    consent_basis: list[ConsentBasisEntry]
    opt_out_events: list[OptOutEvent]
    dnc_listed: bool
    transcript: list[TranscriptEntry]


def _tier_for_purpose(purpose: ConsentPurpose) -> str:
    return "PEWC" if purpose == ConsentPurpose.MARKETING else "PEC"


def _to_consent_basis(records: list[ConsentRecord]) -> list[ConsentBasisEntry]:
    return [
        ConsentBasisEntry(
            purpose=r.purpose,
            tier=_tier_for_purpose(r.purpose),
            granted_at=r.granted_at,
            version=r.version,
            channel=str(r.channel),
            source=r.source,
            active=r.granted and r.withdrawn_at is None,
            withdrawn_at=r.withdrawn_at,
        )
        for r in records
    ]


async def build_call_audit_record(
    *,
    call: CallRecord,
    calls_repo: CallRepository,
    compliance_repo: ComplianceRepository,
) -> CallAuditRecord:
    human_number = call.from_number if call.direction == "inbound" else call.to_number
    transcript = await calls_repo.list_transcripts(call.id)
    opt_outs = await compliance_repo.list_opt_outs_for_call(call.id)
    consents = (
        await compliance_repo.list_consent_records(call.org_id, human_number) if call.org_id else []
    )
    dnc_listed = await compliance_repo.is_dnc_listed(human_number)

    disclosure_confirmed = bool(call.disclosure_fired_at)
    if not disclosure_confirmed and call.disclosure_text:
        needle = call.disclosure_text.lower()[:30]
        disclosure_confirmed = any(
            t.role == "agent" and needle in t.text.lower() for t in transcript
        )

    return CallAuditRecord(
        call_id=call.id,
        direction=str(call.direction),
        from_number=call.from_number,
        to_number=call.to_number,
        started_at=call.started_at,
        ended_at=call.ended_at,
        status=call.status,
        disposition=call.disposition,
        disclosure_confirmed=disclosure_confirmed,
        disclosure_fired_at=call.disclosure_fired_at,
        consent_basis=_to_consent_basis(consents),
        opt_out_events=opt_outs,
        dnc_listed=dnc_listed,
        transcript=transcript,
    )


def render_audit_trail_text(record: CallAuditRecord) -> str:
    lines = [
        f"Call ID: {record.call_id}",
        f"Direction: {record.direction} | From: {record.from_number} -> To: {record.to_number}",
        (
            f"Started: {record.started_at.isoformat()} | Status: {record.status} | "
            f"Disposition: {record.disposition or 'none'}"
        ),
        f"Disclosure Confirmed: {record.disclosure_confirmed} | DNC Listed: {record.dnc_listed}",
        (
            f"Consent Records: {len(record.consent_basis)} | "
            f"Opt-Out Events: {len(record.opt_out_events)}"
        ),
        "--- Transcript ---",
    ]
    for row in record.transcript:
        lines.append(f"[{row.role}] {row.text}")
    return "\n".join(lines)

