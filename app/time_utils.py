from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def now_tz(tz: ZoneInfo) -> datetime:
    return datetime.now(tz)


def session_start(dt: datetime, tz: ZoneInfo, reset_hour: int = 3, reset_minute: int = 0) -> datetime:
    """Return the current VWAP session start in the given timezone.

    Example for Turkey reset 03:00:
    - 2026-05-27 02:30 -> 2026-05-26 03:00
    - 2026-05-27 03:01 -> 2026-05-27 03:00
    """
    local = dt.astimezone(tz)
    candidate = local.replace(hour=reset_hour, minute=reset_minute, second=0, microsecond=0)
    if local < candidate:
        candidate -= timedelta(days=1)
    return candidate


def next_session_start(dt: datetime, tz: ZoneInfo, reset_hour: int = 3, reset_minute: int = 0) -> datetime:
    return session_start(dt, tz, reset_hour, reset_minute) + timedelta(days=1)


def to_ms(dt: datetime) -> int:
    return int(dt.astimezone(timezone.utc).timestamp() * 1000)


def floor_minute_ms(dt: datetime) -> int:
    utc = dt.astimezone(timezone.utc)
    floored = utc.replace(second=0, microsecond=0)
    return int(floored.timestamp() * 1000)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat(timespec="seconds")
