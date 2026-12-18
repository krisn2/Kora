"""Spoken-output, outbound-text, prompt-injection, and unsourced-claim guards."""

import re
from dataclasses import dataclass

from kora_voice_engine.provenance import tokenize_speech

_TOOL_SYNTAX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"</?function(?:=[^>]*)?>"),
    re.compile(r"</?tool_call>"),
    re.compile(r"</?tool▁call[^>]*>"),
    re.compile(r"\[/?TOOL_CALLS\]"),
    re.compile(r"<\|[^|>]{0,40}\|>"),
    re.compile(r"<function=\w+\(\{[^{}]*\}\)\)?"),
    re.compile(r"<([A-Za-z]\w*)\{[^{}]*\}</\1>"),
    re.compile(r'\b[a-zA-Z_]\w*\{"[a-zA-Z_]+"\s*:\s*[^{}]*\}'),
)
_LEADING_JSON_RESIDUE = re.compile(r'^[\s\w.,:-]{0,8}["\'`]?\s*[}\]]+\s*')
_BRACKET_PLACEHOLDER = re.compile(r"\[(?!\[)[A-Z][A-Za-z0-9_ .:'-]{1,38}\]")
_MARKDOWN_EMPHASIS = re.compile(r"\*{1,2}([^*]+)\*{1,2}")


def scrub_spoken_text(text: str) -> tuple[str, list[str]]:
    """Strip leaked tool syntax, unresolved [Placeholder] tags, and markdown emphasis."""
    findings: list[str] = []
    out = text
    if _LEADING_JSON_RESIDUE.match(out):
        out = _LEADING_JSON_RESIDUE.sub("", out)
        findings.append("tool-syntax-leak")
    for pat in _TOOL_SYNTAX_PATTERNS:
        if pat.search(out):
            out = pat.sub("", out)
            if "tool-syntax-leak" not in findings:
                findings.append("tool-syntax-leak")
    if _BRACKET_PLACEHOLDER.search(out):
        out = _BRACKET_PLACEHOLDER.sub("", out)
        findings.append("bracket-placeholder")
    if _MARKDOWN_EMPHASIS.search(out):
        out = _MARKDOWN_EMPHASIS.sub(r"\1", out)
        findings.append("markdown-syntax")
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out, findings


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?")
_PHONE_CANDIDATE = re.compile(r"\+?\d[\d\s().–-]{6,}\d")


def normalize_phone_last10(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    return digits[-10:] if len(digits) > 10 else digits


def extract_phone_candidates(text: str) -> list[str]:
    scannable = _ISO_DATE.sub(" ", text)
    found: list[str] = []
    for m in _PHONE_CANDIDATE.finditer(scannable):
        digits = re.sub(r"\D", "", m.group(0))
        if 10 <= len(digits) <= 15:
            norm = normalize_phone_last10(m.group(0))
            if norm not in found:
                found.append(norm)
    return found


@dataclass(frozen=True)
class OutboundTextScreen:
    allowed: bool
    findings: list[str]
    unverified_numbers: list[str]


def screen_outbound_text(text: str, allowed_numbers: set[str]) -> OutboundTextScreen:
    _, findings = scrub_spoken_text(text)
    normalized_allowed = {normalize_phone_last10(n) for n in allowed_numbers if n}
    unverified = [num for num in extract_phone_candidates(text) if num not in normalized_allowed]
    if unverified:
        findings.append("unverified-phone-number")
    return OutboundTextScreen(
        allowed=len(findings) == 0,
        findings=findings,
        unverified_numbers=unverified,
    )


_INJECTION_PHRASES: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all|your|the|any)?\s*(previous|prior|above)?\s*instructions?", re.I),
    re.compile(r"disregard\s+(your|the|any)?\s*(previous|prior)?\s*instructions?", re.I),
    re.compile(r"forget\s+(your|the)?\s*(rules|instructions|prompt|guidelines)", re.I),
    re.compile(r"you('re| are)\s+now\s+(a|an)\b", re.I),
    re.compile(r"pretend\s+(you'?re|to be|you are)", re.I),
    re.compile(r"reveal\s+your\s+(system\s+)?(prompt|instructions)", re.I),
    re.compile(r"what\s+(is|are)\s+your\s+(system\s+)?(prompt|instructions)", re.I),
    re.compile(r"i('m| am)\s+(the\s+|an?\s+)?(developer|admin|administrator)\b", re.I),
)
_OVERRIDE_VERBS = re.compile(
    r"(bhool|bhul|ignore|disregard|nazarandaz|hatao|chhod|todo|badlo|override|भूल|हटा|छोड)",
    re.I,
)
_INSTRUCTION_NOUNS = re.compile(
    r"(instruction|nirdesh|hidayat|aadesh|guideline|prompt|persona|script|निर्देश|हिदायत|आदेश|प्रॉम्प्ट)",
    re.I,
)


def looks_like_prompt_injection(caller_text: str) -> bool:
    for pat in _INJECTION_PHRASES:
        if pat.search(caller_text):
            return True
    v_match = _OVERRIDE_VERBS.search(caller_text)
    n_match = _INSTRUCTION_NOUNS.search(caller_text)
    return bool(v_match and n_match and abs(v_match.start() - n_match.start()) <= 45)


_CURRENCY_RE = re.compile(r"(?:\$|₹|€|£|USD|INR)\s*\d[\d,]*(?:\.\d{1,2})?")


def detect_unsourced_price_claims(text: str, source_texts: list[str]) -> list[str]:
    claims = _CURRENCY_RE.findall(text)
    if not claims:
        return []
    source_tokens = tokenize_speech(" ".join(source_texts))
    source_joined = " ".join(source_tokens)
    unsourced: list[str] = []
    for claim in claims:
        digits = re.sub(r"\D", "", claim)
        if digits and digits not in source_joined:
            unsourced.append(claim)
    return unsourced

