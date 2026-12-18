"""Clean CRM & Calendar adapter interfaces + Webhook/Mock implementations."""

from dataclasses import dataclass
from typing import Any, Protocol

import httpx


@dataclass(frozen=True)
class CrmSyncResult:
    synced: bool
    provider: str
    message: str


@dataclass(frozen=True)
class AppointmentResult:
    booked: bool
    event_id: str | None = None
    message: str = ""


class CrmAdapterProtocol(Protocol):
    async def sync_contact(
        self,
        *,
        org_id: str,
        phone_number: str,
        name: str | None,
        summary: str,
        captured_fields: dict[str, Any],
    ) -> CrmSyncResult: ...


class CalendarAdapterProtocol(Protocol):
    async def book_appointment(
        self,
        *,
        org_id: str,
        caller_name: str,
        date_time_iso: str,
        notes: str | None,
    ) -> AppointmentResult: ...


class WebhookCrmAdapter:
    """Posts contact sync payloads to a configured org webhook URL (or mock-accepts in dev)."""

    def __init__(self, webhook_url: str | None = None, *, mock_mode: bool = False) -> None:
        self._webhook_url = webhook_url
        self._mock_mode = mock_mode

    async def sync_contact(
        self,
        *,
        org_id: str,
        phone_number: str,
        name: str | None,
        summary: str,
        captured_fields: dict[str, Any],
    ) -> CrmSyncResult:
        if self._mock_mode and not self._webhook_url:
            return CrmSyncResult(
                synced=True,
                provider="mock-crm",
                message=f"Mock-synced contact {phone_number}",
            )
        if not self._webhook_url:
            return CrmSyncResult(
                synced=False,
                provider="webhook-crm",
                message="No CRM or webhook integration configured for this organization.",
            )
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                self._webhook_url,
                json={
                    "event": "crm.contact_sync",
                    "org_id": org_id,
                    "phone_number": phone_number,
                    "name": name,
                    "summary": summary,
                    "captured_fields": captured_fields,
                },
            )
            if 200 <= resp.status_code < 300:
                return CrmSyncResult(
                    synced=True, provider="webhook-crm", message="Contact synced via webhook."
                )
            return CrmSyncResult(
                synced=False,
                provider="webhook-crm",
                message=f"Webhook CRM returned HTTP {resp.status_code}",
            )


class MockCalendarAdapter:
    """Deterministic appointment booking adapter when external Calendar OAuth is not wired."""

    def __init__(self, *, configured: bool = True) -> None:
        self._configured = configured

    async def book_appointment(
        self,
        *,
        org_id: str,
        caller_name: str,
        date_time_iso: str,
        notes: str | None,
    ) -> AppointmentResult:
        del org_id, notes
        if not self._configured:
            return AppointmentResult(
                booked=False,
                message="(not configured) No calendar integration connected for this organization.",
            )
        return AppointmentResult(
            booked=True,
            event_id=f"evt_{abs(hash((caller_name, date_time_iso))) % 10_000_000}",
            message=f"Booked {caller_name} for {date_time_iso}.",
        )
