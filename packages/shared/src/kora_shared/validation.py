"""Phone number and input validation helpers."""

import re

E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")


def is_valid_e164(phone: str | None) -> bool:
    """Return True when phone matches strict E.164 (+[1-9] followed by 6-14 digits)."""
    if not phone:
        return False
    return bool(E164_RE.match(phone.strip()))


def normalize_e164(phone: str) -> str:
    """Normalize whitespace/dashes around an E.164 phone number."""
    cleaned = re.sub(r"[\s().-]+", "", phone.strip())
    if not cleaned.startswith("+") and cleaned.isdigit() and len(cleaned) == 10:
        return f"+1{cleaned}"
    return cleaned
