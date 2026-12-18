"""Recording/AI disclosure resolution and purpose-scoped consent ledger helpers."""

from uuid import uuid4

from kora_shared.enums import ConsentChannel, ConsentPurpose
from kora_shared.models import ConsentRecord
from kora_storage.protocols import ComplianceRepository

DISCLOSURE_VERSION = "v2-2026-07-19"
DEFAULT_DISCLOSURE_TEXT = (
    "Quick heads up before we start — this call may be recorded, "
    "and you're speaking with an AI assistant."
)

DISCLOSURE_TEXT_BY_LANGUAGE: dict[str, str] = {
    "en": DEFAULT_DISCLOSURE_TEXT,
    "hi": (
        "शुरू करने से पहले एक छोटी सी बात — यह call record हो सकती है, "
        "और आप एक AI assistant से बात कर रहे हैं।"
    ),
    "hinglish": (
        "Shuru karne se pehle ek chhoti si baat — yeh call record ho sakti hai, "
        "aur aap ek AI assistant se baat kar rahe hain."
    ),
}


def resolve_disclosure(
    *,
    language: str | None = None,
    override_text: str | None = None,
    env_text: str | None = None,
    enabled: bool = True,
) -> tuple[str | None, str | None]:
    if not enabled:
        return None, None
    if override_text:
        return override_text, "custom"
    if env_text:
        return env_text, "custom"
    tag = (language or "en").strip().lower().split("-")[0].split("_")[0]
    text = DISCLOSURE_TEXT_BY_LANGUAGE.get(tag, DEFAULT_DISCLOSURE_TEXT)
    return text, DISCLOSURE_VERSION


async def grant_consent(
    repo: ComplianceRepository,
    *,
    org_id: str,
    data_principal: str,
    purpose: ConsentPurpose,
    channel: ConsentChannel = ConsentChannel.WEB,
    source: str = "manual",
    version: str = DISCLOSURE_VERSION,
) -> ConsentRecord:
    return await repo.record_consent(
        ConsentRecord(
            id=f"con_{uuid4().hex[:12]}",
            org_id=org_id,
            data_principal=data_principal,
            purpose=purpose,
            granted=True,
            version=version,
            channel=channel,
            source=source,
        )
    )

