"""US TCPA & mini-TCPA (FL/OK/WA) calling-window compliance pack."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

US_CALL_WINDOW_START_HOUR = 8
US_CALL_WINDOW_END_HOUR = 21  # 9pm federal TCPA baseline
MINI_TCPA_END_HOUR = 20  # 8pm in FL/OK/WA

AREA_CODE_TIMEZONES: dict[str, str] = {
    # Eastern
    "212": "America/New_York",
    "215": "America/New_York",
    "216": "America/New_York",
    "302": "America/New_York",
    "305": "America/New_York",
    "321": "America/New_York",
    "352": "America/New_York",
    "386": "America/New_York",
    "404": "America/New_York",
    "407": "America/New_York",
    "410": "America/New_York",
    "412": "America/New_York",
    "561": "America/New_York",
    "617": "America/New_York",
    "631": "America/New_York",
    "646": "America/New_York",
    "678": "America/New_York",
    "704": "America/New_York",
    "718": "America/New_York",
    "727": "America/New_York",
    "754": "America/New_York",
    "770": "America/New_York",
    "772": "America/New_York",
    "786": "America/New_York",
    "813": "America/New_York",
    "845": "America/New_York",
    "863": "America/New_York",
    "904": "America/New_York",
    "917": "America/New_York",
    "929": "America/New_York",
    "941": "America/New_York",
    "954": "America/New_York",
    # Central
    "214": "America/Chicago",
    "217": "America/Chicago",
    "281": "America/Chicago",
    "312": "America/Chicago",
    "314": "America/Chicago",
    "405": "America/Chicago",
    "409": "America/Chicago",
    "512": "America/Chicago",
    "580": "America/Chicago",
    "601": "America/Chicago",
    "615": "America/Chicago",
    "713": "America/Chicago",
    "773": "America/Chicago",
    "832": "America/Chicago",
    "901": "America/Chicago",
    "918": "America/Chicago",
    "972": "America/Chicago",
    # Mountain
    "303": "America/Denver",
    "385": "America/Denver",
    "406": "America/Denver",
    "480": "America/Phoenix",
    "505": "America/Denver",
    "520": "America/Phoenix",
    "602": "America/Phoenix",
    "719": "America/Denver",
    "801": "America/Denver",
    "928": "America/Phoenix",
    # Pacific
    "206": "America/Los_Angeles",
    "209": "America/Los_Angeles",
    "213": "America/Los_Angeles",
    "253": "America/Los_Angeles",
    "310": "America/Los_Angeles",
    "323": "America/Los_Angeles",
    "408": "America/Los_Angeles",
    "415": "America/Los_Angeles",
    "425": "America/Los_Angeles",
    "503": "America/Los_Angeles",
    "509": "America/Los_Angeles",
    "510": "America/Los_Angeles",
    "530": "America/Los_Angeles",
    "541": "America/Los_Angeles",
    "559": "America/Los_Angeles",
    "562": "America/Los_Angeles",
    "619": "America/Los_Angeles",
    "626": "America/Los_Angeles",
    "650": "America/Los_Angeles",
    "657": "America/Los_Angeles",
    "702": "America/Los_Angeles",
    "707": "America/Los_Angeles",
    "714": "America/Los_Angeles",
    "725": "America/Los_Angeles",
    "760": "America/Los_Angeles",
    "775": "America/Los_Angeles",
    "805": "America/Los_Angeles",
    "818": "America/Los_Angeles",
    "858": "America/Los_Angeles",
    "909": "America/Los_Angeles",
    "916": "America/Los_Angeles",
    "925": "America/Los_Angeles",
    "949": "America/Los_Angeles",
    "951": "America/Los_Angeles",
    # Alaska / Hawaii
    "907": "America/Anchorage",
    "808": "America/Honolulu",
}

MINI_TCPA_AREA_CODE_STATE: dict[str, str] = {
    "305": "FL",
    "321": "FL",
    "352": "FL",
    "386": "FL",
    "407": "FL",
    "561": "FL",
    "727": "FL",
    "754": "FL",
    "772": "FL",
    "786": "FL",
    "813": "FL",
    "850": "FL",
    "863": "FL",
    "904": "FL",
    "941": "FL",
    "954": "FL",
    "405": "OK",
    "580": "OK",
    "918": "OK",
    "206": "WA",
    "253": "WA",
    "425": "WA",
    "509": "WA",
}


@dataclass(frozen=True)
class CallingWindowResult:
    allowed: bool
    reason: str
    resolved_timezone: str | None
    local_hour: int


def extract_nanp_area_code(e164: str) -> str | None:
    m = re.match(r"^\+1(\d{3})\d{7}$", e164.strip())
    return m.group(1) if m else None


def is_florida_number(e164: str) -> bool:
    ac = extract_nanp_area_code(e164)
    return MINI_TCPA_AREA_CODE_STATE.get(ac or "") == "FL"


def get_hour_in_timezone(tz_name: str, now: datetime) -> int:
    aware = now if now.tzinfo else now.replace(tzinfo=UTC)
    return aware.astimezone(ZoneInfo(tz_name)).hour


def check_us_calling_window(to_number: str, now: datetime | None = None) -> CallingWindowResult:
    dt = now or datetime.now(UTC)
    area_code = extract_nanp_area_code(to_number)
    tz_name = AREA_CODE_TIMEZONES.get(area_code or "")

    if tz_name is None:
        # Conservative TCPA fallback: 11am-9pm Eastern guarantees 8am-9pm across mainland US.
        local_hour = get_hour_in_timezone("America/New_York", dt)
        allowed = 11 <= local_hour < US_CALL_WINDOW_END_HOUR
        return CallingWindowResult(
            allowed=allowed,
            resolved_timezone=None,
            local_hour=local_hour,
            reason=(
                "within conservative US calling window"
                if allowed
                else (
                    f"outside conservative US calling window ({local_hour}:00 ET; "
                    "allowed 11:00-21:00 ET)"
                )
            ),
        )

    local_hour = get_hour_in_timezone(tz_name, dt)
    mini_state = MINI_TCPA_AREA_CODE_STATE.get(area_code or "")
    end_hour = MINI_TCPA_END_HOUR if mini_state else US_CALL_WINDOW_END_HOUR
    allowed = US_CALL_WINDOW_START_HOUR <= local_hour < end_hour
    label = f"{mini_state} mini-TCPA" if mini_state else "TCPA"
    return CallingWindowResult(
        allowed=allowed,
        resolved_timezone=tz_name,
        local_hour=local_hour,
        reason=(
            "within allowed calling window"
            if allowed
            else (
                f"outside {label} window ({local_hour}:00 in {tz_name}; "
                f"allowed {US_CALL_WINDOW_START_HOUR}:00-{end_hour}:00)"
            )
        ),
    )
