"""ADR-120 capture provenance verification and prohibited-capture screening."""

import re
import unicodedata

PROHIBITED_CAPTURE_KEYS: tuple[str, ...] = (
    "ssn",
    "social_security",
    "routing",
    "account_number",
    "bank_account",
    "card_number",
    "date_of_birth",
    "dob",
    "premium",
    "carrier",
    "beneficiary_name",
    "diagnosis",
    "condition",
    "medication",
    "voice_signature",
    "ach",
    "aadhaar",
    "aadhar",
    "passport",
    "pan",
    "iban",
    "ifsc",
    "cvv",
    "credit_card",
    "debit_card",
    "driver_license",
    "drivers_license",
    "driving_licence",
)

_APOSTROPHES_RE = re.compile(r"['‘’]")
_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_COMPACT_RE = re.compile(r"[^a-z0-9]+")


def compact_key(key: str) -> str:
    return _COMPACT_RE.sub("", key.lower())


def tokenize_key(key: str) -> list[str]:
    spaced = _CAMEL_RE.sub(r"\1 \2", key).lower()
    return [t for t in _COMPACT_RE.split(spaced) if t]


def is_prohibited_capture_key(raw_key: str) -> bool:
    compacted = compact_key(raw_key)
    tokens = tokenize_key(raw_key)
    for banned in PROHIBITED_CAPTURE_KEYS:
        banned_compact = compact_key(banned)
        if len(banned_compact) >= 4:
            if banned_compact in compacted:
                return True
        elif banned_compact in tokens:
            return True
    return False


def screen_capture(field: str) -> tuple[bool, str | None]:
    if is_prohibited_capture_key(field):
        return (
            False,
            f'Collecting "{field}" is not permitted; hand off to a licensed team member instead.',
        )
    return True, None


def tokenize_speech(text: str) -> list[str]:
    """Unicode-aware speech tokenizer preserving Devanagari combining marks (Mn/Mc)."""
    cleaned = _APOSTROPHES_RE.sub("", text.lower())
    out_chars: list[str] = []
    for ch in cleaned:
        cat = unicodedata.category(ch)
        if cat[0] in {"L", "N"} or cat in {"Mn", "Mc"}:
            out_chars.append(ch)
        else:
            out_chars.append(" ")
    return [tok for tok in "".join(out_chars).split() if tok]


def heard_in_caller_speech(heard: str, caller_tokens: list[str]) -> bool:
    """True when `heard`'s tokens appear contiguously inside `caller_tokens`."""
    needle = tokenize_speech(heard)
    if not needle or len(needle) > len(caller_tokens):
        return False
    limit = len(caller_tokens) - len(needle) + 1
    return any(caller_tokens[i : i + len(needle)] == needle for i in range(limit))
