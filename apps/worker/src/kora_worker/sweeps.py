"""Background worker sweeps: webhook outbox, scheduled calls, workflow resumes, GDPR."""

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

import httpx
from kora_compliance.gates import assert_outbound_call_allowed
from kora_compliance.gdpr import purge_expired_calls
from kora_shared.config import Settings
from kora_shared.enums import OrgStatus
from kora_shared.models import ScheduledCall, utc_now
from kora_storage.protocols import StorageBundle
from kora_workflows.langgraph_runner import LangGraphWorkflowEngine

logger = logging.getLogger(__name__)

BACKOFF_SECONDS: tuple[int, ...] = (30, 120, 600, 3600, 21600)

DialerFn = Callable[[ScheduledCall], Awaitable[tuple[bool, str, str]]]


async def process_webhook_outbox(storage: StorageBundle, *, batch_size: int = 10) -> int:
    now = utc_now()
    due = await storage.webhook_outbox.claim_due_items(now, batch_size=batch_size)
    delivered = 0

    async with httpx.AsyncClient(timeout=10.0) as client:
        for item in due:
            try:
                resp = await client.post(item.target_url, json=item.payload)
                if 200 <= resp.status_code < 300:
                    await storage.webhook_outbox.mark_delivered(item.id, utc_now())
                    delivered += 1
                    continue
                err = f"HTTP {resp.status_code}"
            except Exception as exc:
                err = str(exc)

            attempts = item.attempts + 1
            exhausted = attempts >= item.max_attempts
            delay_s = BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)]
            await storage.webhook_outbox.mark_failed(
                item.id,
                attempts=attempts,
                status="dead_letter" if exhausted else "failed",
                next_retry_at=utc_now() + timedelta(seconds=delay_s),
                last_error=err,
            )
    return delivered


async def dispatch_due_scheduled_calls(
    *,
    storage: StorageBundle,
    settings: Settings,
    dialer: DialerFn,
    batch_size: int = 25,
) -> int:
    now = utc_now()
    due = await storage.workflows.list_due_scheduled_calls(now, limit=batch_size)
    dispatched = 0

    for row in due:
        if row.org_id and row.persona:
            cfg = await storage.agents.get_org_config(row.org_id, row.persona)
            if cfg is not None and not cfg.enabled:
                await storage.workflows.update_scheduled_call(
                    row.id,
                    {
                        "status": "cancelled",
                        "last_block_reason": "agent_disabled",
                        "last_block_detail": f"Agent '{row.persona}' is paused.",
                        "blocked_at": now,
                    },
                )
                continue

        gate = await assert_outbound_call_allowed(
            compliance_repo=storage.compliance,
            orgs_repo=storage.orgs,
            settings=settings,
            org_id=row.org_id,
            to_number=row.to_number,
            now=now,
        )
        if not gate.allowed:
            if gate.gate == "dnc":
                await storage.workflows.update_scheduled_call(
                    row.id,
                    {
                        "status": "cancelled",
                        "last_block_reason": gate.gate,
                        "last_block_detail": gate.reason,
                        "blocked_at": now,
                    },
                )
            else:
                await storage.workflows.update_scheduled_call(
                    row.id,
                    {
                        "status": "pending",
                        "run_at": now + timedelta(minutes=30),
                        "last_block_reason": gate.gate,
                        "last_block_detail": gate.reason,
                        "blocked_at": now,
                    },
                )
            continue

        ok, session_key, err_detail = await dialer(row)
        if not ok:
            await storage.workflows.update_scheduled_call(
                row.id,
                {
                    "status": "failed",
                    "last_block_reason": "place_failed",
                    "last_block_detail": err_detail,
                    "blocked_at": now,
                },
            )
            continue

        await storage.sessions.set(
            session_key,
            {
                "call_sid": session_key,
                "direction": "outbound",
                "org_id": row.org_id,
                "persona": row.persona,
                "webhook_url": row.webhook_url,
                "workflow_name": row.workflow_name,
                "workflow_attempt": row.attempt,
                "workflow_run_id": row.workflow_run_id,
                "workflow_metadata": row.metadata or {},
            },
        )
        await storage.workflows.update_scheduled_call(
            row.id,
            {
                "status": "dispatched",
                "last_block_reason": None,
                "last_block_detail": None,
                "blocked_at": None,
            },
        )
        dispatched += 1

    return dispatched


async def execute_due_workflow_runs(
    storage: StorageBundle, engine: LangGraphWorkflowEngine, *, batch_size: int = 25
) -> int:
    due = await storage.workflows.list_due_runs(utc_now(), limit=batch_size)
    resumed = 0
    for run in due:
        await engine.advance_run(run.id)
        resumed += 1
    return resumed


async def run_maintenance_sweeps(
    storage: StorageBundle, *, retention_days: int = 90
) -> dict[str, int]:
    purged = await purge_expired_calls(storage.calls, retention_days=retention_days)
    cutoff = utc_now() - timedelta(days=30)
    inactive = await storage.orgs.list_inactive_orgs(cutoff)
    suspended = 0
    for org in inactive:
        if org.status == OrgStatus.ACTIVE:
            await storage.orgs.update_org(org.id, {"status": OrgStatus.SUSPENDED})
            suspended += 1
    return {"calls_purged": purged, "orgs_suspended": suspended}

