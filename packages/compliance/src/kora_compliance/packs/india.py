"""India TRAI TCCCPR calling-window pack (9am-9pm IST)."""

import re
from datetime import UTC, datetime

from kora_compliance.packs.us import CallingWindowResult, get_hour_in_timezone

INDIA_CALL_WINDOW_START_HOUR = 9
INDIA_CALL_WINDOW_END_HOUR = 21
INDIA_TIMEZONE = "Asia/Kolkata"
_INDIA_RE = re.compile(r"^\+91\d{10}$")


def is_indian_number(e164: str) -> bool:
    return bool(_INDIA_RE.match(e164.strip()))


def check_india_calling_window(
    _to_number: str,
    now: datetime | None = None,
    *,
    start_hour: int = INDIA_CALL_WINDOW_START_HOUR,
    end_hour: int = INDIA_CALL_WINDOW_END_HOUR,
) -> CallingWindowResult:
    dt = now or datetime.now(UTC)
    local_hour = get_hour_in_timezone(INDIA_TIMEZONE, dt)
    allowed = start_hour <= local_hour < end_hour
    return CallingWindowResult(
        allowed=allowed,
        resolved_timezone=INDIA_TIMEZONE,
        local_hour=local_hour,
        reason=(
            "within allowed calling window"
            if allowed
            else (
                f"outside TRAI calling window ({local_hour}:00 IST; "
                f"allowed {start_hour}:00-{end_hour}:00 IST)"
            )
        ),
    )

