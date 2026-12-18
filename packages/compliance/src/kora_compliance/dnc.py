"""Do-Not-Call list operations (never bypassable)."""

from uuid import uuid4

from kora_shared.models import DoNotCallEntry
from kora_storage.protocols import ComplianceRepository


async def is_on_dnc(repo: ComplianceRepository, phone_number: str) -> bool:
    return await repo.is_dnc_listed(phone_number)


async def add_to_dnc(
    repo: ComplianceRepository,
    phone_number: str,
    *,
    reason: str | None = None,
    source: str = "manual",
) -> DoNotCallEntry:
    return await repo.add_dnc(
        DoNotCallEntry(
            id=f"dnc_{uuid4().hex[:12]}",
            phone_number=phone_number,
            reason=reason,
            source=source,
        )
    )


async def remove_from_dnc(repo: ComplianceRepository, phone_number: str) -> bool:
    return await repo.remove_dnc(phone_number)


async def list_dnc(repo: ComplianceRepository, limit: int = 200) -> list[DoNotCallEntry]:
    return await repo.list_dnc(limit=limit)

