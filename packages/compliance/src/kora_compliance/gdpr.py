"""GDPR right-to-erasure and automated call retention purge."""

from datetime import UTC, datetime, timedelta

from kora_storage.protocols import CallRepository


async def erase_caller_data(calls_repo: CallRepository, org_id: str, phone_number: str) -> int:
    return await calls_repo.erase_caller_data(org_id, phone_number)


async def purge_expired_calls(calls_repo: CallRepository, *, retention_days: int = 90) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    return await calls_repo.purge_calls_older_than(cutoff)

