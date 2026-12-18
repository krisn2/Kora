"""Jurisdiction calling-window resolver."""

from datetime import datetime

from kora_compliance.packs.india import check_india_calling_window, is_indian_number
from kora_compliance.packs.us import CallingWindowResult, check_us_calling_window


def check_calling_window(to_number: str, now: datetime | None = None) -> CallingWindowResult:
    if is_indian_number(to_number):
        return check_india_calling_window(to_number, now=now)
    return check_us_calling_window(to_number, now=now)

