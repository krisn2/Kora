"""Taskiq background tasks for sweeps and async workflow execution."""

from kora_shared.config import get_settings
from kora_shared.models import ScheduledCall
from kora_storage.factory import create_storage_bundle
from kora_workflows.langgraph_runner import LangGraphWorkflowEngine

from kora_worker.broker import broker
from kora_worker.sweeps import (
    dispatch_due_scheduled_calls,
    execute_due_workflow_runs,
    process_webhook_outbox,
    run_maintenance_sweeps,
)


async def _mock_dialer(row: ScheduledCall) -> tuple[bool, str, str]:
    return True, f"out_{row.id}", ""


@broker.task(schedule=[{"cron": "* * * * *"}])
async def scheduled_dispatch_tick() -> dict[str, int]:
    settings = get_settings()
    storage = create_storage_bundle(settings)
    await storage.ensure_indexes()
    try:
        engine = LangGraphWorkflowEngine(storage=storage)
        resumed = await execute_due_workflow_runs(storage, engine)
        dispatched = await dispatch_due_scheduled_calls(
            storage=storage, settings=settings, dialer=_mock_dialer
        )
        webhooks = await process_webhook_outbox(storage)
        return {"resumed": resumed, "dispatched": dispatched, "webhooks": webhooks}
    finally:
        await storage.close()


@broker.task(schedule=[{"cron": "0 * * * *"}])
async def hourly_maintenance_tick() -> dict[str, int]:
    settings = get_settings()
    storage = create_storage_bundle(settings)
    try:
        return await run_maintenance_sweeps(storage)
    finally:
        await storage.close()

