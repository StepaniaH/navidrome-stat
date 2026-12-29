"""Calendar-year and calendar-month listening review queries.

Window predicates come from :mod:`src.windows`; top lists reuse the ranking
queries in :mod:`src.stats_queries` so review and dashboard rankings share
one metric implementation.
"""

import time
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

import aiosqlite

from src import config
from src.core_types import (
    DurationQuality,
    combine_duration_qualities,
)
from src.review_highlights import review_highlights
from src.runtime_state import runtime_state
from src.sqlite import connect_db, read_snapshot
from src.stats_queries import get_top_albums, get_top_artists, get_top_tracks
from src.stats_read_repository import QUERY_BUDGET_SECONDS
from src.windows import (
    TIMEZONE_DEFAULT,
    _date_window_bounds,
    _played_at_to_local_datetime,
    _source_predicate,
    _username_predicate,
    _utc_epoch,
    _window_predicate,
    resolve_timezone,
)

_QUALITY_BY_CODE: tuple[DurationQuality, ...] = (
    "unknown",
    "lower_bound",
    "estimated",
    "reported",
)


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


async def _available_years(
    db: aiosqlite.Connection,
    identity_pred: str,
    identity_params: list,
    *,
    tz,
    requested_year: int,
) -> list[int]:
    """Return distinct local calendar years present in history, sorted descending."""
    years: set[int] = {requested_year, datetime.now(tz).year}
    tz_obj = timezone.utc if getattr(tz, "key", None) == "UTC" else tz
    async with db.execute(
        f"""
        SELECT
            (SELECT MIN(played_at_epoch)
             FROM play_history
             WHERE ({identity_pred}) AND played_at_epoch IS NOT NULL),
            (SELECT MAX(played_at_epoch)
             FROM play_history
             WHERE ({identity_pred}) AND played_at_epoch IS NOT NULL)
        """,
        identity_params * 2,
    ) as cursor:
        min_epoch, max_epoch = await cursor.fetchone()
    if min_epoch is not None and max_epoch is not None:
        try:
            min_year = datetime.fromtimestamp(int(min_epoch), tz_obj).year
            max_year = datetime.fromtimestamp(int(max_epoch), tz_obj).year
        except (OSError, OverflowError, ValueError):
            min_year = max_year = None
        if min_year is not None and max_year is not None:
            years.add(min_year)
            years.add(max_year)
            for cand_year in range(min_year + 1, max_year):
                if cand_year in years:
                    continue
                try:
                    y_start_str, y_end_str = _date_window_bounds(
                        date(cand_year, 1, 1),
                        date(cand_year, 12, 31),
                        tz,
                    )
                except (OverflowError, ValueError):
                    continue
                y_start = _utc_epoch(y_start_str)
                y_end = _utc_epoch(y_end_str)
                async with db.execute(
                    f"""
                    SELECT 1 FROM play_history
                    WHERE ({identity_pred})
                      AND played_at_epoch >= ?
                      AND played_at_epoch < ?
                    LIMIT 1
                    """,
                    [*identity_params, y_start, y_end],
                ) as cursor:
                    if await cursor.fetchone() is not None:
                        years.add(cand_year)
    async with db.execute(
        f"""
        SELECT played_at
        FROM play_history
        WHERE ({identity_pred}) AND played_at_epoch IS NULL
        """,
        identity_params,
    ) as cursor:
        for (played_at,) in await cursor.fetchall():
            if played_at is not None:
                local = _played_at_to_local_datetime(played_at, tz)
                if local is not None:
                    years.add(local.year)
    return sorted(years, reverse=True)


async def get_review_summary(
    year: int,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
    artist_mode: str = "combined",
    month: int | None = None,
    metric: str = "plays",
):
    """Aggregate one local calendar year or month for the review page.

    All subqueries execute inside one SQLite read snapshot; time distributions
    pre-aggregate by aligned 900-second UTC epoch buckets before local conversion.
    """
    tz = resolve_timezone(timezone_name)
    if metric not in ("plays", "listen_time"):
        raise ValueError(f"unknown ranking metric: {metric!r}")
    if month is not None and not 1 <= month <= 12:
        raise ValueError("month must be between 1 and 12")
    if month is None:
        start = date(year, 1, 1)
        end = date(year, 12, 31)
        previous_start = date(year - 1, 1, 1)
        previous_end = date(year - 1, 12, 31)
    else:
        start = date(year, month, 1)
        end = date(year, month, monthrange(year, month)[1])
        previous_end = start - timedelta(days=1)
        previous_start = date(previous_end.year, previous_end.month, 1)
    _, window_params = _window_predicate(0, timezone_name, start, end)
    pred, params = _window_predicate(0, timezone_name, start, end)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)

    previous_pred, previous_params = _window_predicate(
        0,
        timezone_name,
        previous_start,
        previous_end,
    )
    previous_pred, previous_params = _source_predicate(
        previous_pred,
        previous_params,
        source_id,
    )
    previous_pred, previous_params = _username_predicate(
        previous_pred,
        previous_params,
        username,
    )
    identity_pred, identity_params = _source_predicate("1=1", [], source_id)
    identity_pred, identity_params = _username_predicate(
        identity_pred,
        identity_params,
        username,
    )

    path = _path(db_path)
    hourly_counts = [0] * 24
    hourly_listen_sec = [0] * 24
    weekday_counts = [0] * 7
    weekday_listen_sec = [0] * 7
    monthly_counts = [0] * 12
    monthly_listen_sec = [0] * 12
    daily_counts: dict[date, int] = {}
    daily_listen_sec: dict[date, int] = {}
    active_dates: set[date] = set()
    total_plays = 0
    total_listen_sec = 0
    duration_quality_counts: dict[DurationQuality, int] = {
        "reported": 0,
        "estimated": 0,
        "lower_bound": 0,
        "unknown": 0,
    }
    play_source_counts: dict[str, int] = {}
    unique_tracks = 0
    first_local: datetime | None = None
    last_local: datetime | None = None
    is_utc = getattr(tz, "key", None) == "UTC"
    tz_obj = timezone.utc if is_utc else tz
    bucket_seconds = 3600 if is_utc else 900
    epoch_bucket = (
        f"played_at_epoch - ((played_at_epoch % {bucket_seconds} + {bucket_seconds}) "
        f"% {bucket_seconds})"
    )
    quality_code_sql = """
        CASE
            WHEN listen_duration_sec IS NULL THEN 0
            WHEN duration_confidence = 'lower_bound' THEN 1
            WHEN source IS NULL OR source = 'poller' THEN
                CASE
                    WHEN session_id IS NULL OR session_id = '' OR finalized = 0 THEN 1
                    ELSE 2
                END
            WHEN duration_confidence = 'reported' THEN 3
            ELSE 2
        END
    """

    started = time.perf_counter()
    try:
        async with read_snapshot(path):
            async with connect_db(path) as db:
                # 1. Single-pass time buckets, totals, duration quality, and provenance.
                async with db.execute(
                    f"""
                    SELECT
                        {epoch_bucket} AS bucket_epoch,
                        NULL AS played_at,
                        COALESCE(source, 'poller') AS play_source,
                        {quality_code_sql} AS quality_code,
                        COUNT(*) AS play_count,
                        COALESCE(SUM(listen_duration_sec), 0) AS listen_sec
                    FROM play_history
                    WHERE ({pred}) AND played_at_epoch IS NOT NULL
                    GROUP BY 1, 3, 4
                    UNION ALL
                    SELECT
                        NULL AS bucket_epoch,
                        played_at,
                        COALESCE(source, 'poller') AS play_source,
                        {quality_code_sql} AS quality_code,
                        1 AS play_count,
                        COALESCE(listen_duration_sec, 0) AS listen_sec
                    FROM play_history
                    WHERE ({pred}) AND played_at_epoch IS NULL
                    """,
                    params * 2,
                ) as cursor:
                    bucket_rows = await cursor.fetchall()
                bucket_local_cache: dict[int, datetime | None] = {}
                for (
                    bucket_epoch,
                    played_at,
                    play_source,
                    quality_code,
                    play_count,
                    listen_sec,
                ) in bucket_rows:
                    count = int(play_count or 0)
                    seconds = int(listen_sec or 0)
                    total_plays += count
                    total_listen_sec += seconds
                    duration_quality_counts[_QUALITY_BY_CODE[int(quality_code)]] += count
                    source_key = str(play_source or "poller")
                    play_source_counts[source_key] = (
                        play_source_counts.get(source_key, 0) + count
                    )
                    if bucket_epoch is not None:
                        epoch_key = int(bucket_epoch)
                        if epoch_key in bucket_local_cache:
                            local = bucket_local_cache[epoch_key]
                        else:
                            try:
                                local = datetime.fromtimestamp(epoch_key, tz_obj)
                            except (OSError, OverflowError, ValueError):
                                local = None
                            bucket_local_cache[epoch_key] = local
                    else:
                        local = _played_at_to_local_datetime(played_at, tz)
                    if local is None:
                        continue
                    hourly_counts[local.hour] += count
                    hourly_listen_sec[local.hour] += seconds
                    weekday_counts[local.weekday()] += count
                    weekday_listen_sec[local.weekday()] += seconds
                    monthly_counts[local.month - 1] += count
                    monthly_listen_sec[local.month - 1] += seconds
                    local_day = local.date()
                    daily_counts[local_day] = daily_counts.get(local_day, 0) + count
                    daily_listen_sec[local_day] = (
                        daily_listen_sec.get(local_day, 0) + seconds
                    )
                    active_dates.add(local_day)

                # 2. Unique tracks (covering index, zero string concatenation) and exact endpoints.
                if total_plays:
                    async with db.execute(
                        f"""
                        WITH raw_tracks AS MATERIALIZED (
                            SELECT source_id, track_id
                            FROM play_history
                            WHERE ({pred}) AND track_id IS NOT NULL AND track_id != ''
                            GROUP BY source_id, track_id
                        )
                        SELECT COUNT(*) FROM (
                            SELECT 1 FROM raw_tracks
                            GROUP BY COALESCE(source_id, 'legacy'), track_id
                        )
                        """,
                        params,
                    ) as cursor:
                        unique_tracks = int((await cursor.fetchone())[0] or 0)
                    async with db.execute(
                        f"""
                        SELECT 1 FROM play_history
                        WHERE ({pred}) AND (track_id IS NULL OR track_id = '')
                        LIMIT 1
                        """,
                        params,
                    ) as cursor:
                        has_legacy_tracks = await cursor.fetchone() is not None
                    if has_legacy_tracks:
                        async with db.execute(
                            f"""
                            SELECT COUNT(*) FROM (
                                SELECT 1 FROM play_history
                                WHERE ({pred}) AND (track_id IS NULL OR track_id = '')
                                GROUP BY COALESCE(source_id, 'legacy'),
                                         COALESCE(title, ''),
                                         COALESCE(artist, ''),
                                         COALESCE(album, '')
                            )
                            """,
                            params,
                        ) as cursor:
                            unique_tracks += int((await cursor.fetchone())[0] or 0)

                    async with db.execute(
                        f"""
                        SELECT
                            (SELECT MIN(played_at_epoch) FROM play_history WHERE {pred}),
                            (SELECT MAX(played_at_epoch) FROM play_history WHERE {pred})
                        """,
                        params * 2,
                    ) as cursor:
                        min_epoch, max_epoch = await cursor.fetchone()
                    if min_epoch is not None:
                        async with db.execute(
                            f"SELECT played_at FROM play_history WHERE ({pred}) AND played_at_epoch = ?",
                            [*params, min_epoch],
                        ) as cursor:
                            for (played_at,) in await cursor.fetchall():
                                local = _played_at_to_local_datetime(played_at, tz)
                                if local is not None:
                                    if first_local is None or local < first_local:
                                        first_local = local
                                    if max_epoch == min_epoch and (
                                        last_local is None or local > last_local
                                    ):
                                        last_local = local
                    if max_epoch is not None and max_epoch != min_epoch:
                        async with db.execute(
                            f"SELECT played_at FROM play_history WHERE ({pred}) AND played_at_epoch = ?",
                            [*params, max_epoch],
                        ) as cursor:
                            for (played_at,) in await cursor.fetchall():
                                local = _played_at_to_local_datetime(played_at, tz)
                                if local is not None and (last_local is None or local > last_local):
                                    last_local = local

                async with db.execute(
                    f"SELECT COUNT(*) FROM play_history WHERE {previous_pred}",
                    previous_params,
                ) as cursor:
                    previous_total_plays = int((await cursor.fetchone())[0] or 0)

                available_years = await _available_years(
                    db,
                    identity_pred,
                    identity_params,
                    tz=tz,
                    requested_year=year,
                )

            raw_artists = await get_top_artists(
                artist_mode=artist_mode,
                limit=10,
                days=0,
                timezone_name=timezone_name,
                metric=metric,
                db_path=path,
                source_id=source_id,
                username=username,
                start_date=start,
                end_date=end,
            )
            top_artists = [{**entry, "name": entry.get("artist")} for entry in raw_artists]
            raw_albums = await get_top_albums(
                limit=10,
                days=0,
                timezone_name=timezone_name,
                metric=metric,
                db_path=path,
                source_id=source_id,
                username=username,
                start_date=start,
                end_date=end,
            )
            top_albums = [
                {
                    **entry,
                    "name": entry.get("album"),
                    "cover_art_id": entry.get("album_id"),
                }
                for entry in raw_albums
            ]
            raw_tracks = await get_top_tracks(
                limit=10,
                days=0,
                timezone_name=timezone_name,
                metric=metric,
                db_path=path,
                source_id=source_id,
                username=username,
                start_date=start,
                end_date=end,
            )
            top_tracks = [
                {
                    "name": entry.get("title") or "-",
                    "track_id": entry.get("track_id"),
                    "artist": entry.get("artist"),
                    "album": entry.get("album"),
                    "album_id": entry.get("album_id"),
                    "cover_art_id": entry.get("cover_art_id"),
                    "source_id": entry.get("source_id"),
                    "count": entry["count"],
                    "total_listen_sec": entry["total_listen_sec"],
                    "value": entry["value"],
                }
                for entry in raw_tracks
            ]

            highlights = await review_highlights(
                path,
                identity_pred,
                identity_params,
                window_params,
                previous_pred,
                previous_params,
                top_artists,
                artist_mode,
            )
    finally:
        runtime_state.record_stats_query(
            "review",
            time.perf_counter() - started,
            budget_seconds=QUERY_BUDGET_SECONDS,
        )

    if not previous_total_plays:
        highlights["rising_artist"] = None

    longest_streak = 0
    current_streak = 0
    previous_date: date | None = None
    for active_date in sorted(active_dates):
        if previous_date is not None and (active_date - previous_date).days == 1:
            current_streak += 1
        else:
            current_streak = 1
        longest_streak = max(longest_streak, current_streak)
        previous_date = active_date

    biggest_month = None
    if total_plays:
        peak = max(monthly_counts)
        if peak > 0:
            biggest_month = f"{year:04d}-{monthly_counts.index(peak) + 1:02d}"

    duration_count = total_plays - duration_quality_counts["unknown"]
    duration_coverage_pct = (
        round(duration_count / total_plays * 100, 2) if total_plays else 0.0
    )
    duration_quality = combine_duration_qualities(
        quality
        for quality, count in duration_quality_counts.items()
        if count > 0
    )

    return {
        "period": "month" if month is not None else "year",
        "year": year,
        "month": month,
        "metric": metric,
        "available_years": available_years,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "timezone": timezone_name,
        "source_id": source_id,
        "username": username,
        "total_plays": total_plays,
        "previous_total_plays": previous_total_plays,
        "plays_change_pct": (
            round((total_plays - previous_total_plays) / previous_total_plays * 100, 1)
            if previous_total_plays
            else None
        ),
        "total_listen_sec": total_listen_sec,
        "duration_quality": duration_quality,
        "duration_coverage_pct": duration_coverage_pct,
        "duration_quality_counts": duration_quality_counts,
        "play_source_counts": play_source_counts,
        "unique_tracks": unique_tracks,
        **highlights,
        "active_days": len(active_dates),
        "longest_streak_days": longest_streak,
        "first_played_at": first_local.isoformat() if first_local else None,
        "last_played_at": last_local.isoformat() if last_local else None,
        "biggest_month": biggest_month,
        "monthly": [
            {
                "month": f"{year:04d}-{m:02d}",
                "count": monthly_counts[m - 1],
                "total_listen_sec": monthly_listen_sec[m - 1],
            }
            for m in range(1, 13)
        ],
        "daily": [] if month is None else [
            {
                "date": cursor_date.isoformat(),
                "count": daily_counts.get(cursor_date, 0),
                "total_listen_sec": daily_listen_sec.get(cursor_date, 0),
            }
            for day_offset in range((end - start).days + 1)
            for cursor_date in (start + timedelta(days=day_offset),)
        ],
        "hourly": [
            {
                "hour": hour,
                "count": hourly_counts[hour],
                "total_listen_sec": hourly_listen_sec[hour],
            }
            for hour in range(24)
        ],
        "weekday": [
            {
                "weekday": weekday,
                "count": weekday_counts[weekday],
                "total_listen_sec": weekday_listen_sec[weekday],
            }
            for weekday in range(7)
        ],
        "top_artists": top_artists,
        "top_albums": top_albums,
        "top_tracks": top_tracks,
    }
