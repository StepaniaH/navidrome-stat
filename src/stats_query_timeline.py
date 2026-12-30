"""Hourly, daily, and weekday/hour statistics from one history scan."""

from datetime import date, datetime, timedelta, timezone

from src.sqlite import connect_db
from src.stats_query_common import database_path as _path
from src.windows import (
    TIMEZONE_DEFAULT,
    _local_date_range,
    _played_at_to_local_datetime,
    _source_predicate,
    _username_predicate,
    _window_predicate,
    bucket_straddles_offset_transition,
    resolve_timezone,
)


async def get_hourly_stats(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
):
    """Return non-empty local-hour buckets in ascending order.

    Stored timestamps remain UTC; timezone conversion controls window and
    bucket boundaries.
    """
    buckets = await get_time_bucket_stats(
        days=days,
        timezone_name=timezone_name,
        db_path=db_path,
        source_id=source_id,
        username=username,
    )
    return buckets["hourly"]


CLIENT_HOURLY_TOP_LIMIT = 5
CLIENT_HOURLY_OTHER_KEY = "__other__"


def empty_client_hourly() -> dict:
    """Return an empty 24-hour client handoff structure."""
    return {
        "series": [],
        "direct_hourly": [0] * WEEKDAY_HOUR_HOUR_COUNT,
        "transcoded_hourly": [0] * WEEKDAY_HOUR_HOUR_COUNT,
    }


def _build_client_hourly(
    per_client_plays: dict[str, list[int]],
    per_client_listen: dict[str, list[int]],
    direct_hourly: list[int],
    transcoded_hourly: list[int],
) -> dict:
    ranked = sorted(
        per_client_plays,
        key=lambda name: (
            -sum(per_client_plays[name]),
            -sum(per_client_listen[name]),
            name == "",
            name.casefold(),
            name,
        ),
    )
    series: list[dict] = []
    for name in ranked[:CLIENT_HOURLY_TOP_LIMIT]:
        hourly = per_client_plays[name]
        hourly_listen = per_client_listen[name]
        series.append(
            {
                "client_name": name,
                "is_other": False,
                "total_plays": sum(hourly),
                "total_listen_sec": sum(hourly_listen),
                "hourly": hourly,
                "hourly_listen_sec": hourly_listen,
            }
        )
    overflow = ranked[CLIENT_HOURLY_TOP_LIMIT:]
    if overflow:
        other_hourly = [0] * WEEKDAY_HOUR_HOUR_COUNT
        other_listen = [0] * WEEKDAY_HOUR_HOUR_COUNT
        for name in overflow:
            client_plays = per_client_plays[name]
            client_listen = per_client_listen[name]
            for hour in range(WEEKDAY_HOUR_HOUR_COUNT):
                other_hourly[hour] += client_plays[hour]
                other_listen[hour] += client_listen[hour]
        series.append(
            {
                "client_name": CLIENT_HOURLY_OTHER_KEY,
                "is_other": True,
                "total_plays": sum(other_hourly),
                "total_listen_sec": sum(other_listen),
                "hourly": other_hourly,
                "hourly_listen_sec": other_listen,
            }
        )
    return {
        "series": series,
        "direct_hourly": direct_hourly,
        "transcoded_hourly": transcoded_hourly,
    }


async def get_time_bucket_stats(
    days: int = 30,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
    include_client_hourly: bool = False,
) -> dict:
    """Build hourly, daily and weekday/hour buckets from one SQLite scan."""

    path = _path(db_path)
    tz = resolve_timezone(timezone_name)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    hourly_counts: dict[int, int] = {}
    daily_counts: dict[date, int] = {}
    heatmap_counts = {
        (weekday, hour): 0
        for weekday in range(WEEKDAY_HOUR_WEEKDAY_COUNT)
        for hour in range(WEEKDAY_HOUR_HOUR_COUNT)
    }
    per_client_plays: dict[str, list[int]] = {}
    per_client_listen: dict[str, list[int]] = {}
    direct_hourly = [0] * WEEKDAY_HOUR_HOUR_COUNT
    transcoded_hourly = [0] * WEEKDAY_HOUR_HOUR_COUNT
    is_utc = getattr(tz, "key", None) == "UTC"
    tz_obj = timezone.utc if is_utc else tz
    async with connect_db(path) as db:
        if include_client_hourly:
            bucket_seconds = 3600 if is_utc else 900
            epoch_bucket = (
                f"played_at_epoch - ((played_at_epoch % {bucket_seconds} + {bucket_seconds}) "
                f"% {bucket_seconds})"
            )
            query = (
                f"SELECT {epoch_bucket} AS bucket_epoch, NULL, "
                "COALESCE(NULLIF(client_name, ''), ''), is_transcoding, "
                "COUNT(*), COALESCE(SUM(listen_duration_sec), 0) "
                "FROM play_history "
                f"WHERE ({pred}) AND played_at_epoch IS NOT NULL "
                "GROUP BY 1, 3, 4 "
                "UNION ALL SELECT NULL, played_at, "
                "COALESCE(NULLIF(client_name, ''), ''), is_transcoding, "
                "1, COALESCE(listen_duration_sec, 0) "
                "FROM play_history "
                f"WHERE ({pred}) AND played_at_epoch IS NULL"
            )
            bucket_cache: dict[int, tuple[date, int, int] | None] = {}
            straddling_buckets: set[int] = set()
            async with db.execute(query, params * 2) as cursor:
                async for row in cursor:
                    if row[0] is not None:
                        epoch = int(row[0])
                        if epoch in straddling_buckets:
                            continue
                        resolved = bucket_cache.get(epoch)
                        if epoch not in bucket_cache:
                            if bucket_straddles_offset_transition(epoch, bucket_seconds, tz_obj):
                                straddling_buckets.add(epoch)
                                continue
                            try:
                                local = datetime.fromtimestamp(epoch, tz_obj)
                            except (OSError, OverflowError, ValueError):
                                bucket_cache[epoch] = None
                                continue
                            resolved = (local.date(), local.weekday(), local.hour)
                            bucket_cache[epoch] = resolved
                        if resolved is None:
                            continue
                        local_date, weekday, hour = resolved
                    else:
                        local = _played_at_to_local_datetime(row[1], tz)
                        if local is None:
                            continue
                        local_date, weekday, hour = local.date(), local.weekday(), local.hour
                    client_key = str(row[2] or "")
                    is_transcoding = row[3]
                    count = int(row[4] or 0)
                    listen_sec = int(row[5] or 0)
                    hourly_counts[hour] = hourly_counts.get(hour, 0) + count
                    daily_counts[local_date] = daily_counts.get(local_date, 0) + count
                    heatmap_counts[(weekday, hour)] += count
                    client_plays = per_client_plays.get(client_key)
                    if client_plays is None:
                        client_plays = [0] * WEEKDAY_HOUR_HOUR_COUNT
                        per_client_plays[client_key] = client_plays
                        per_client_listen[client_key] = [0] * WEEKDAY_HOUR_HOUR_COUNT
                    client_plays[hour] += count
                    per_client_listen[client_key][hour] += listen_sec
                    if is_transcoding == 0:
                        direct_hourly[hour] += count
                    elif is_transcoding == 1:
                        transcoded_hourly[hour] += count

            for ep in sorted(straddling_buckets):
                async with db.execute(
                    f"""
                    SELECT played_at_epoch,
                           COALESCE(NULLIF(client_name, ''), ''),
                           is_transcoding,
                           COALESCE(listen_duration_sec, 0)
                    FROM play_history
                    WHERE ({pred})
                      AND played_at_epoch >= ?
                      AND played_at_epoch < ?
                    """,
                    [*params, ep, ep + bucket_seconds],
                ) as cursor:
                    async for exact_ep, client_key_raw, is_transcoding, row_listen in cursor:
                        try:
                            local = datetime.fromtimestamp(int(exact_ep), tz_obj)
                        except (OSError, OverflowError, ValueError):
                            continue
                        local_date, weekday, hour = local.date(), local.weekday(), local.hour
                        client_key = str(client_key_raw or "")
                        listen_sec = int(row_listen or 0)
                        hourly_counts[hour] = hourly_counts.get(hour, 0) + 1
                        daily_counts[local_date] = daily_counts.get(local_date, 0) + 1
                        heatmap_counts[(weekday, hour)] += 1
                        client_plays = per_client_plays.get(client_key)
                        if client_plays is None:
                            client_plays = [0] * WEEKDAY_HOUR_HOUR_COUNT
                            per_client_plays[client_key] = client_plays
                            per_client_listen[client_key] = [0] * WEEKDAY_HOUR_HOUR_COUNT
                        client_plays[hour] += 1
                        per_client_listen[client_key][hour] += listen_sec
                        if is_transcoding == 0:
                            direct_hourly[hour] += 1
                        elif is_transcoding == 1:
                            transcoded_hourly[hour] += 1
        else:
            # SQLite pre-aggregates by 900s UTC buckets; any rare bucket straddling
            # a non-15m historical offset transition is refined using exact row epochs.
            epoch_bucket_900 = "played_at_epoch - ((played_at_epoch % 900 + 900) % 900)"
            query = (
                f"SELECT {epoch_bucket_900} AS bucket_epoch, NULL, COUNT(*) FROM play_history "
                f"WHERE ({pred}) AND played_at_epoch IS NOT NULL GROUP BY bucket_epoch "
                "UNION ALL SELECT NULL, played_at, 1 FROM play_history "
                f"WHERE ({pred}) AND played_at_epoch IS NULL"
            )
            straddling_buckets = set()
            async with db.execute(query, params * 2) as cursor:
                async for row in cursor:
                    # Older timestamps can be parseable by Python but not SQLite
                    # (for example a compact +0000 offset). Keep their fallback.
                    if row[0] is not None:
                        ep = int(row[0])
                        if bucket_straddles_offset_transition(ep, 900, tz_obj):
                            straddling_buckets.add(ep)
                            continue
                        try:
                            local = datetime.fromtimestamp(ep, tz_obj)
                        except (OSError, OverflowError, ValueError):
                            continue
                    else:
                        local = _played_at_to_local_datetime(row[1], tz)
                    if local is None:
                        continue
                    count = row[2]
                    hourly_counts[local.hour] = hourly_counts.get(local.hour, 0) + count
                    local_date = local.date()
                    daily_counts[local_date] = daily_counts.get(local_date, 0) + count
                    heatmap_counts[(local.weekday(), local.hour)] += count

            for ep in sorted(straddling_buckets):
                async with db.execute(
                    f"""
                    SELECT played_at_epoch
                    FROM play_history
                    WHERE ({pred})
                      AND played_at_epoch >= ?
                      AND played_at_epoch < ?
                    """,
                    [*params, ep, ep + 900],
                ) as cursor:
                    async for (exact_ep,) in cursor:
                        try:
                            local = datetime.fromtimestamp(int(exact_ep), tz_obj)
                        except (OSError, OverflowError, ValueError):
                            continue
                        hourly_counts[local.hour] = hourly_counts.get(local.hour, 0) + 1
                        local_date = local.date()
                        daily_counts[local_date] = daily_counts.get(local_date, 0) + 1
                        heatmap_counts[(local.weekday(), local.hour)] += 1

    hourly = [{"hour": hour, "count": hourly_counts[hour]} for hour in sorted(hourly_counts)]
    if days <= 0 and (start_date is None or end_date is None):
        if daily_counts:
            start_date, end_date = min(daily_counts), max(daily_counts)
        else:
            start_date = end_date = None
    else:
        start_date, end_date = _local_date_range(
            days,
            tz,
            start_date,
            end_date,
        )
    daily = []
    cursor_date = start_date
    while cursor_date is not None and end_date is not None and cursor_date <= end_date:
        daily.append({"date": cursor_date.isoformat(), "count": daily_counts.get(cursor_date, 0)})
        cursor_date += timedelta(days=1)
    heatmap = [
        {"weekday": weekday, "hour": hour, "count": heatmap_counts[(weekday, hour)]}
        for weekday in range(WEEKDAY_HOUR_WEEKDAY_COUNT)
        for hour in range(WEEKDAY_HOUR_HOUR_COUNT)
    ]
    result: dict = {"hourly": hourly, "daily": daily, "heatmap": heatmap}
    if include_client_hourly:
        result["client_hourly"] = _build_client_hourly(
            per_client_plays,
            per_client_listen,
            direct_hourly,
            transcoded_hourly,
        )
    return result


WEEKDAY_HOUR_WEEKDAY_COUNT = 7


WEEKDAY_HOUR_HOUR_COUNT = 24


WEEKDAY_HOUR_CELL_COUNT = WEEKDAY_HOUR_WEEKDAY_COUNT * WEEKDAY_HOUR_HOUR_COUNT


async def get_daily_stats(
    days: int = 30,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
):
    """Return zero-filled local-date buckets in ascending order.

    Finite windows cover every requested date; all history spans the earliest
    through latest play. Bucketing converts stored UTC timestamps to local time.
    """
    buckets = await get_time_bucket_stats(
        days=days,
        timezone_name=timezone_name,
        db_path=db_path,
        source_id=source_id,
        username=username,
    )
    return buckets["daily"]


async def get_weekday_hour_stats(
    days: int = 30,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
):
    """Return a zero-filled 7 by 24 local weekday/hour grid.

    Weekdays follow ``date.weekday()`` (Monday=0); stored UTC timestamps are
    converted to the requested timezone before bucketing.
    """
    buckets = await get_time_bucket_stats(
        days=days,
        timezone_name=timezone_name,
        db_path=db_path,
        source_id=source_id,
        username=username,
    )
    return buckets["heatmap"]
