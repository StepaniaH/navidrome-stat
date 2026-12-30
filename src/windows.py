"""Local-time window arithmetic and SQL predicate composition.

Timezone names are validated here and never interpolated into SQL; window
bounds are computed on local calendars before UTC conversion so DST
transitions keep their day boundaries.
"""

import re
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from src.schema import LEGACY_SOURCE_ID

TIMEZONE_DEFAULT = "UTC"
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_COMPACT_OFFSET_RE = re.compile(
    r"^(\d{4}-?\d{2}-?\d{2}[Tt ]\d{2}:?\d{2}(?::?\d{2}(?:[.,]\d+)?)?)([+-])(\d{2})(\d{2})$"
)
_COMPACT_OFFSET_SEC_RE = re.compile(
    r"^(\d{4}-?\d{2}-?\d{2}[Tt ]\d{2}:?\d{2}:?\d{2}(?:[.,]\d+)?)([+-])(\d{2})(\d{2})(\d{2})(\.\d+)?$"
)
_FRACTIONAL_COMMA_RE = re.compile(
    r"(\d{2}),(\d+)(?=(?:[Zz]|[+-]\d{2}:?\d{2}(?::?\d{2}(?:\.\d+)?)?)?$)"
)
_TRAILING_OFFSET_RE = re.compile(
    r"([+-])(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?$"
)

# Renames for the same location, not guesses or merged-zone aliases.
# Source: https://data.iana.org/time-zones/tzdb/backward
_TIMEZONE_RENAMES = {
    "Europe/Kiev": "Europe/Kyiv",
    "Asia/Calcutta": "Asia/Kolkata",
    "Asia/Saigon": "Asia/Ho_Chi_Minh",
    "Asia/Rangoon": "Asia/Yangon",
    "Asia/Katmandu": "Asia/Kathmandu",
    "Asia/Ulan_Bator": "Asia/Ulaanbaatar",
    "Asia/Macao": "Asia/Macau",
}


def resolve_timezone(timezone_name: str | None) -> ZoneInfo:
    """Resolve an IANA timezone name, normalizing unknown names to ``ValueError``.

    If the installed tzdata omits a renamed location's backward link, retry
    its current name. Existing names retain their installed rules. The name
    is used only for Python date arithmetic, never SQL construction.
    """
    name = timezone_name or TIMEZONE_DEFAULT
    try:
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            current_name = _TIMEZONE_RENAMES.get(name)
            if current_name is None:
                raise
            return ZoneInfo(current_name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(str(exc)) from exc


def datetime_to_utc_epoch(dt: datetime) -> int | None:
    """Convert a datetime to exact floor Unix seconds across years 0001..9999."""
    try:
        utc_dt = (
            dt.astimezone(timezone.utc)
            if dt.tzinfo is not None
            else dt.replace(tzinfo=timezone.utc)
        )
    except (ValueError, OverflowError):
        return None
    delta = utc_dt - _UNIX_EPOCH
    return delta.days * 86400 + delta.seconds


def utc_instant(dt: datetime) -> str:
    """Format an aware datetime for SQLite instant comparisons.

    SQLite ``datetime()`` normalizes stored ISO 8601 timestamps to this UTC form.
    """
    utc_dt = dt.astimezone(timezone.utc)
    return (
        f"{utc_dt.year:04d}-{utc_dt.month:02d}-{utc_dt.day:02d} "
        f"{utc_dt.hour:02d}:{utc_dt.minute:02d}:{utc_dt.second:02d}"
    )


def _utc_epoch(instant: str) -> int:
    """Convert an internally formatted UTC instant to Unix seconds."""
    parsed = datetime.fromisoformat(instant)
    epoch = datetime_to_utc_epoch(parsed)
    if epoch is None:
        raise ValueError(f"Invalid UTC instant: {instant!r}")
    return epoch


def _window_bounds(days: int, tz: ZoneInfo) -> tuple[str | None, str | None]:
    """Return UTC bounds for ``[today-(days-1), tomorrow)`` in ``tz``.

    Local-calendar arithmetic happens before UTC conversion, preserving DST
    transitions. ``days <= 0`` returns unbounded values.
    """
    if days <= 0:
        return (None, None)
    today_local = datetime.now(tz).date()
    start_local = today_local - timedelta(days=int(days) - 1)
    start_dt = datetime.combine(start_local, time.min, tzinfo=tz)
    end_dt = datetime.combine(today_local + timedelta(days=1), time.min, tzinfo=tz)
    return (utc_instant(start_dt), utc_instant(end_dt))


def _date_window_bounds(
    start_date: date,
    end_date: date,
    tz: ZoneInfo,
) -> tuple[str, str]:
    """Return UTC bounds for an inclusive local calendar-date range."""
    start_dt = datetime.combine(start_date, time.min, tzinfo=tz)
    end_dt = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=tz)
    return (utc_instant(start_dt), utc_instant(end_dt))


def _previous_window_bounds(days: int, tz: ZoneInfo) -> tuple[str | None, str | None]:
    """Return UTC bounds for the preceding equal-length local-calendar window.

    Local-date arithmetic avoids a one-hour shift across DST transitions.
    """
    if days <= 0:
        return (None, None)
    today_local = datetime.now(tz).date()
    current_start = today_local - timedelta(days=int(days) - 1)
    previous_end = current_start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=int(days) - 1)
    return _date_window_bounds(previous_start, previous_end, tz)


def _window_predicate(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[str, list]:
    """Return a parameterized predicate and UTC bounds for a local window.

    All history uses ``("1=1", [])``. Timezone names are validated and never
    interpolated into SQL.
    """
    if start_date is not None and end_date is not None:
        start, end = _date_window_bounds(
            start_date,
            end_date,
            resolve_timezone(timezone_name),
        )
    elif days <= 0:
        return ("1=1", [])
    else:
        start, end = _window_bounds(days, resolve_timezone(timezone_name))
    return (
        "played_at_epoch >= ? AND played_at_epoch < ?",
        [_utc_epoch(start), _utc_epoch(end)],
    )


def _previous_window_predicate(
    days: int,
    timezone_name: str = TIMEZONE_DEFAULT,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[str, list]:
    """Return a predicate for the previous equal-length local window.

    All history selects no rows; local-date bounds preserve DST semantics.
    """
    if start_date is not None and end_date is not None:
        tz = resolve_timezone(timezone_name)
        span_days = (end_date - start_date).days + 1
        previous_end = start_date - timedelta(days=1)
        previous_start = previous_end - timedelta(days=span_days - 1)
        start, end = _date_window_bounds(previous_start, previous_end, tz)
    elif days <= 0:
        return ("1=0", [])
    else:
        start, end = _previous_window_bounds(days, resolve_timezone(timezone_name))
    if start is None or end is None:
        return ("1=0", [])
    return (
        "played_at_epoch >= ? AND played_at_epoch < ?",
        [_utc_epoch(start), _utc_epoch(end)],
    )


def _source_predicate(
    predicate: str,
    params: list,
    source_id: str | None,
    *,
    column: str = "source_id",
) -> tuple[str, list]:
    if source_id is None:
        return predicate, params
    if source_id == LEGACY_SOURCE_ID:
        return (
            f"({predicate}) AND ({column} = ? OR {column} IS NULL OR {column} = '')",
            [*params, source_id],
        )
    return (
        f"({predicate}) AND {column} = ?",
        [*params, source_id],
    )


def _username_predicate(
    predicate: str,
    params: list,
    username: str | None,
    *,
    column: str = "username",
) -> tuple[str, list]:
    if username is None:
        return predicate, params
    return (
        f"({predicate}) AND {column} = ?",
        [*params, username],
    )


def _normalize_iso_timestamp(played_at: str) -> str | None:
    raw = played_at.strip()
    if not raw:
        return None
    if raw[-1] in ("Z", "z"):
        raw = raw[:-1] + "+00:00"
    else:
        raw = _COMPACT_OFFSET_RE.sub(r"\1\2\3:\4", raw)
        raw = _COMPACT_OFFSET_SEC_RE.sub(
            lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}:{m.group(4)}:{m.group(5)}{m.group(6) or ''}",
            raw,
        )
    raw = _FRACTIONAL_COMMA_RE.sub(r"\1.\2", raw)
    # Reject out-of-range offset components (e.g. +00:99) that Python 3.11
    # datetime.fromisoformat() otherwise carries into hours/minutes.
    for sep in ("T", "t", " "):
        sep_idx = raw.find(sep)
        if sep_idx != -1:
            match = _TRAILING_OFFSET_RE.search(raw[sep_idx + 1 :])
            if match is not None:
                hh = int(match.group(2))
                mm = int(match.group(3))
                ss = int(match.group(4)) if match.group(4) is not None else 0
                if hh > 23 or mm > 59 or ss > 59:
                    return None
            break
    return raw


def _played_at_to_local_datetime(
    played_at: str,
    tz: tzinfo,
) -> datetime | None:
    if not isinstance(played_at, str):
        return None
    raw = _normalize_iso_timestamp(played_at)
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        return dt.astimezone(tz)
    except (ValueError, OverflowError):
        return None


def _played_at_to_local_date(played_at: str, tz: ZoneInfo) -> date | None:
    """Return the local date for a stored UTC timestamp, or None if invalid."""
    local = _played_at_to_local_datetime(played_at, tz)
    return local.date() if local is not None else None


def whole_hour_bucket_seconds(
    tz: ZoneInfo,
    start_date: date | None,
    end_date: date | None,
) -> int:
    """Return 3600 when ``tz`` uses whole-hour UTC offsets across the span, else 900."""
    if getattr(tz, "key", None) == "UTC":
        return 3600
    if start_date is None or end_date is None:
        return 900
    start_year = start_date.year
    end_year = end_date.year
    if start_year < 2000 or end_year > 2075 or (end_year - start_year) > 5:
        return 900
    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            offset = datetime(year, month, 1, 12, tzinfo=tz).utcoffset()
            if offset is None or int(offset.total_seconds()) % 3600 != 0:
                return 900
    return 3600


def bucket_straddles_offset_transition(
    bucket_epoch: int,
    bucket_seconds: int,
    tz_obj,
    *,
    start_dt: datetime | None = None,
) -> bool:
    """Return True if a UTC epoch bucket spans a mid-bucket UTC offset change."""
    if tz_obj is timezone.utc or getattr(tz_obj, "key", None) == "UTC":
        return False
    try:
        if start_dt is None:
            start_dt = datetime.fromtimestamp(bucket_epoch, tz_obj)
        end_dt = datetime.fromtimestamp(bucket_epoch + bucket_seconds - 1, tz_obj)
    except (OSError, OverflowError, ValueError):
        return False
    return start_dt.utcoffset() != end_dt.utcoffset()


def _local_date_range(
    days: int,
    tz: ZoneInfo,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[date | None, date | None]:
    """Return the requested or derived finite local-date range."""
    if start_date is not None and end_date is not None:
        return (start_date, end_date)
    if days <= 0:
        return (None, None)
    today = datetime.now(tz).date()
    return (today - timedelta(days=int(days) - 1), today)
