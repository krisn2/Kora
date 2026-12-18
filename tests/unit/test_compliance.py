"""Slice 4 unit tests: DNC (never bypassable), US/India windows, FTSA cap, consent, audit."""

from datetime import UTC, datetime, timedelta

from kora_compliance.audit_trail import build_call_audit_record, render_audit_trail_text
from kora_compliance.calling_window import check_calling_window
from kora_compliance.consent import grant_consent, resolve_disclosure
from kora_compliance.dnc import add_to_dnc
from kora_compliance.gates import assert_outbound_call_allowed
from kora_shared.config import Settings
from kora_shared.enums import CallDirection, ConsentPurpose
from kora_shared.models import CallRecord, Organization, OrgMember, TranscriptEntry
from kora_storage.memory.repos import create_memory_storage


def test_us_and_india_calling_windows() -> None:
    # 15:00 UTC -> 10:00 EST (NYC allowed) and 20:30 IST (India allowed)
    day_utc = datetime(2026, 11, 27, 15, 0, tzinfo=UTC)
    assert check_calling_window("+12125550100", now=day_utc).allowed is True
    assert check_calling_window("+919876543210", now=day_utc).allowed is True

    # 01:30 UTC -> 20:30 EST (Florida mini-TCPA 8pm cutoff -> blocked; NYC 9pm -> allowed)
    evening_utc = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
    assert check_calling_window("+13055550100", now=evening_utc).allowed is False
    assert check_calling_window("+12125550100", now=evening_utc).allowed is True

    # 16:30 UTC -> 22:00 IST (India TRAI 9pm cutoff -> blocked)
    late_india_utc = datetime(2026, 11, 27, 16, 30, tzinfo=UTC)
    assert check_calling_window("+919876543210", now=late_india_utc).allowed is False


async def test_dnc_never_bypassable_and_ftsa_cap() -> None:
    storage = create_memory_storage()
    org, _ = await storage.orgs.create_org_with_owner(
        Organization(
            id="org_1",
            name="Acme",
            calling_window_test_mode_until=datetime.now(UTC) + timedelta(hours=24),
        ),
        OrgMember(id="m1", user_id="u1", org_id="org_1"),
    )

    # Even with BYPASS_COMPLIANCE=true in development, DNC is NEVER bypassed
    dev_bypass = Settings(app_env="development", bypass_compliance=True)
    await add_to_dnc(storage.compliance, "+12125550111", reason="opted out", source="agent")
    dnc_res = await assert_outbound_call_allowed(
        compliance_repo=storage.compliance,
        orgs_repo=storage.orgs,
        settings=dev_bypass,
        org_id=org.id,
        to_number="+12125550111",
    )
    assert dnc_res.allowed is False and dnc_res.gate == "dnc"

    # Florida FTSA 3 attempts / 24h cap
    strict_settings = Settings(app_env="production", bypass_compliance=True)
    fl_num = "+13055550123"
    for _ in range(3):
        storage.compliance.record_attempt_for_test(fl_num)  # type: ignore[attr-defined]
    ftsa_res = await assert_outbound_call_allowed(
        compliance_repo=storage.compliance,
        orgs_repo=storage.orgs,
        settings=strict_settings,
        org_id=org.id,
        to_number=fl_num,
        now=datetime(2026, 11, 27, 16, 0, tzinfo=UTC),
    )
    assert ftsa_res.allowed is False and ftsa_res.gate == "attempt_cap"


async def test_consent_and_audit_trail() -> None:
    storage = create_memory_storage()
    text_hi, ver = resolve_disclosure(language="hi-IN")
    assert text_hi is not None and ver is not None and "record" in text_hi

    await grant_consent(
        storage.compliance,
        org_id="org_1",
        data_principal="+12125550199",
        purpose=ConsentPurpose.SERVICE,
    )
    assert (
        await storage.compliance.has_consent("org_1", "+12125550199", ConsentPurpose.SERVICE)
        is True
    )
    await storage.compliance.withdraw_consent("org_1", "+12125550199", ConsentPurpose.SERVICE)
    assert (
        await storage.compliance.has_consent("org_1", "+12125550199", ConsentPurpose.SERVICE)
        is False
    )

    call = await storage.calls.create_call(
        CallRecord(
            id="call_aud",
            provider_call_sid="CA_AUD",
            org_id="org_1",
            direction=CallDirection.OUTBOUND,
            from_number="+14155550100",
            to_number="+12125550199",
            disclosure_text="this call may be recorded",
        )
    )
    await storage.calls.append_transcript(
        TranscriptEntry(
            id="t1",
            call_id=call.id,
            role="agent",
            text="Quick heads up — this call may be recorded.",
            sequence=1,
        )
    )
    rec = await build_call_audit_record(
        call=call, calls_repo=storage.calls, compliance_repo=storage.compliance
    )
    assert rec.disclosure_confirmed is True
    rendered = render_audit_trail_text(rec)
    assert "Disclosure Confirmed: True" in rendered

