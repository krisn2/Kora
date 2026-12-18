"""Single fail-closed outbound compliance chokepoint (DNC, calling window, FTSA cap)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kora_shared.config import Settings
from kora_shared.enums import ConsentPurpose
from kora_storage.protocols import ComplianceRepository, OrgRepository

from kora_compliance.calling_window import check_calling_window
from kora_compliance.dnc import is_on_dnc
from kora_compliance.packs.us import is_florida_number

FTSA_MAX_ATTEMPTS_24H = 3


@dataclass(frozen=True)
class OutboundGateResult:
    allowed: bool
    gate: str | None = None
    reason: str = ""


async def check_calling_window_for_org(
    *,
    orgs_repo: OrgRepository,
    org_id: str | None,
    to_number: str,
    now: datetime | None = None,
) -> tuple[bool, str]:
    dt = now or datetime.now(UTC)
    if org_id:
        org = await orgs_repo.get_org(org_id)
        if org and org.calling_window_test_mode_until:
            until = org.calling_window_test_mode_until
            aware_until = until if until.tzinfo else until.replace(tzinfo=UTC)
            if aware_until > dt:
                return True, "org calling-window test mode is active"
    res = check_calling_window(to_number, now=dt)
    return res.allowed, res.reason


async def assert_outbound_call_allowed(
    *,
    compliance_repo: ComplianceRepository,
    orgs_repo: OrgRepository,
    settings: Settings,
    org_id: str | None,
    to_number: str,
    require_consent_purpose: ConsentPurpose | None = None,
    now: datetime | None = None,
) -> OutboundGateResult:
    """Run all dial-time gates fail-closed. DNC is NEVER bypassed in any environment."""
    dt = now or datetime.now(UTC)
    try:
        if await is_on_dnc(compliance_repo, to_number):
            return OutboundGateResult(
                allowed=False,
                gate="dnc",
                reason="This number is on the Do Not Call list.",
            )
    except Exception as exc:
        return OutboundGateResult(
            allowed=False, gate="dnc", reason=f"DNC check failed closed: {exc}"
        )

    if settings.app_env != "production" and settings.bypass_compliance:
        return OutboundGateResult(allowed=True)

    try:
        if is_florida_number(to_number):
            since = dt - timedelta(hours=24)
            attempts = await compliance_repo.count_recent_attempts(to_number, since)
            if attempts >= FTSA_MAX_ATTEMPTS_24H:
                return OutboundGateResult(
                    allowed=False,
                    gate="attempt_cap",
                    reason="Florida FTSA cap reached (max 3 attempts per 24 hours).",
                )
    except Exception as exc:
        return OutboundGateResult(
            allowed=False, gate="attempt_cap", reason=f"Attempt cap check failed closed: {exc}"
        )

    try:
        win_ok, win_reason = await check_calling_window_for_org(
            orgs_repo=orgs_repo, org_id=org_id, to_number=to_number, now=dt
        )
        if not win_ok:
            return OutboundGateResult(allowed=False, gate="calling_window", reason=win_reason)
    except Exception as exc:
        return OutboundGateResult(
            allowed=False, gate="calling_window", reason=f"Calling window failed closed: {exc}"
        )

    if require_consent_purpose is not None and org_id:
        try:
            has_grant = await compliance_repo.has_consent(
                org_id, to_number, require_consent_purpose
            )
            if not has_grant:
                return OutboundGateResult(
                    allowed=False,
                    gate="consent",
                    reason=f"No active consent on record for purpose '{require_consent_purpose}'.",
                )
        except Exception as exc:
            return OutboundGateResult(
                allowed=False, gate="consent", reason=f"Consent check failed closed: {exc}"
            )

    return OutboundGateResult(allowed=True)

