"""User, source, client, transcoding, and summary statistics."""

from datetime import date, datetime, timezone

import aiosqlite

from src.artist_credits import ARTIST_MODES
from src.core_types import (
    DurationQuality,
    combine_duration_qualities,
)
from src.schema import LEGACY_SOURCE_ID, LEGACY_SOURCE_NAME
from src.sqlite import connect_db
from src.stats_query_common import database_path as _path
from src.windows import (
    TIMEZONE_DEFAULT,
    _played_at_to_local_date,
    _previous_window_predicate,
    _source_predicate,
    _username_predicate,
    _window_predicate,
    bucket_straddles_offset_transition,
    resolve_timezone,
)


async def list_usernames(
    db_path: str | None = None,
    source_id: str | None = None,
) -> list[str]:
    """Return usernames seen in play history, case-insensitively ordered."""
    path = _path(db_path)
    pred, params = _source_predicate("1=1", [], source_id)
    async with connect_db(path) as db:
        async with db.execute(
            "SELECT DISTINCT username FROM play_history "
            f"WHERE ({pred}) AND username IS NOT NULL AND username != '' "
            "ORDER BY username COLLATE NOCASE",
            params,
        ) as cursor:
            return [row[0] for row in await cursor.fetchall()]


async def get_earliest_poller_played_at(
    source_id: str,
    username: str,
    db_path: str | None = None,
) -> str | None:
    """Return the oldest live-poller play instant for an importer cutoff."""
    path = _path(db_path)
    async with connect_db(path) as db:
        async with db.execute(
            "SELECT played_at FROM play_history "
            "WHERE source = 'poller' AND source_id = ? AND username = ? "
            "ORDER BY played_at_epoch ASC, id ASC LIMIT 1",
            (source_id, username),
        ) as cursor:
            row = await cursor.fetchone()
    return row[0] if row else None


async def get_short_play_stats(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
):
    """Return short-play counts among recorded attempts; this is not skip rate."""
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT COUNT(*) AS short_count, COALESCE(SUM(duration_sec), 0) AS short_listen_sec
            FROM play_attempts WHERE {pred} AND outcome = 'short_play'
        """,
            params,
        ) as cursor:
            short = await cursor.fetchone()
        async with db.execute(
            f"""
            SELECT COUNT(*) AS counted_count FROM play_history
            WHERE {pred} AND COALESCE(source, 'poller') IN ('poller', 'import')
        """,
            params,
        ) as cursor:
            counted = await cursor.fetchone()
    short_count = int(short["short_count"] or 0)
    counted_count = int(counted["counted_count"] or 0)
    attempt_count = short_count + counted_count
    return {
        "short_count": short_count,
        "counted_count": counted_count,
        "attempt_count": attempt_count,
        "short_listen_sec": int(short["short_listen_sec"] or 0),
        "short_play_rate_pct": round(short_count / attempt_count * 100, 2)
        if attempt_count
        else 0.0,
    }


async def get_source_stats(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    username: str | None = None,
):
    """Return play counts grouped by provenance."""
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT COALESCE(source, 'poller') AS source,
                   COUNT(*) AS count,
                   COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec
            FROM play_history WHERE {pred}
            GROUP BY COALESCE(source, 'poller')
            ORDER BY count DESC, source ASC
        """,
            params,
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]


async def get_server_stats(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    source_id: str | None = None,
    db_path: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
):
    """Return play counts grouped by configured server."""
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    where, params = _source_predicate(pred, params, source_id, column="ph.source_id")
    where, params = _username_predicate(where, params, username, column="ph.username")
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT COALESCE(ph.source_id, ?) AS source_id,
                   COALESCE(s.display_name, MAX(ph.source_name), ?) AS source_name,
                   COUNT(*) AS count,
                   COALESCE(SUM(ph.listen_duration_sec), 0) AS total_listen_sec
            FROM play_history ph
            LEFT JOIN servers s ON s.id = ph.source_id
            WHERE {where}
            GROUP BY COALESCE(ph.source_id, ?)
            ORDER BY count DESC, source_name ASC
        """,
            [LEGACY_SOURCE_ID, LEGACY_SOURCE_NAME, *params, LEGACY_SOURCE_ID],
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]


async def get_player_stats(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
):
    """Return client play and listening aggregates for the selected window.

    Results sort by play count and client name. Window bounds follow the
    requested local calendar; timezone names are never interpolated into SQL.
    """
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT
                client_name,
                COUNT(*) AS count,
                COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                COALESCE(SUM(CASE WHEN is_transcoding = 1 THEN 1 ELSE 0 END), 0) AS transcoded_count,
                COALESCE(SUM(CASE WHEN is_transcoding IS NOT NULL THEN 1 ELSE 0 END), 0)
                    AS known_transcoding_count
            FROM play_history
            WHERE {pred}
            GROUP BY client_name
            ORDER BY count DESC, COALESCE(client_name, '') ASC
            """,
            params,
        ) as cursor:
            rows = await cursor.fetchall()

    out: list[dict] = []
    for row in rows:
        count = int(row["count"] or 0)
        total_listen_sec = int(row["total_listen_sec"] or 0)
        transcoded_count = int(row["transcoded_count"] or 0)
        known_transcoding_count = int(row["known_transcoding_count"] or 0)
        average_listen_sec = round(total_listen_sec / count, 2) if count > 0 else 0.0
        transcoding_rate_pct = (
            round((transcoded_count / known_transcoding_count) * 100, 2)
            if known_transcoding_count > 0
            else None
        )
        out.append(
            {
                "client_name": row["client_name"],
                "count": count,
                "total_listen_sec": total_listen_sec,
                "average_listen_sec": average_listen_sec,
                "transcoded_count": transcoded_count,
                "transcoding_rate_pct": transcoding_rate_pct,
            }
        )
    return out


async def get_transcoding_stats(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
):
    """Return play and listen-time aggregates by transcoding mode.

    Percentages are rounded to two decimals and use zero for empty totals.
    """
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT
                is_transcoding,
                COUNT(*) AS count,
                COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec
            FROM play_history
            WHERE {pred}
            GROUP BY is_transcoding
            """,
            params,
        ) as cursor:
            rows = await cursor.fetchall()

    total_plays = sum(int(r["count"] or 0) for r in rows)
    total_listen_sec_all = sum(int(r["total_listen_sec"] or 0) for r in rows)
    out: list[dict] = []
    for row in rows:
        count = int(row["count"] or 0)
        total_listen_sec = int(row["total_listen_sec"] or 0)
        plays_pct = round((count / total_plays) * 100, 2) if total_plays > 0 else 0.0
        listen_sec_pct = (
            round((total_listen_sec / total_listen_sec_all) * 100, 2)
            if total_listen_sec_all > 0
            else 0.0
        )
        out.append(
            {
                "is_transcoding": row["is_transcoding"],
                "count": count,
                "total_listen_sec": total_listen_sec,
                "plays_pct": plays_pct,
                "listen_sec_pct": listen_sec_pct,
            }
        )
    return out


def compute_top5_artist_share_pct(
    top_artists: list[dict],
    *,
    total_plays: int,
    total_listen_sec: int = 0,
    metric: str = "plays",
) -> float | None:
    """Return the percentage share of the top 5 artists for the active metric."""
    if metric == "listen_time":
        if total_listen_sec <= 0:
            return None
        top5 = sum(int(row.get("total_listen_sec") or 0) for row in top_artists[:5])
        return min(100.0, round(top5 / total_listen_sec * 100, 1))
    if total_plays <= 0:
        return None
    top5 = sum(int(row.get("count") or 0) for row in top_artists[:5])
    return min(100.0, round(top5 / total_plays * 100, 1))


async def compute_separate_top5_artist_share_pct(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    top_artists: list[dict],
    *,
    total_plays: int,
    total_listen_sec: int = 0,
    metric: str = "plays",
) -> float | None:
    """Deduplicate collaborations when computing Top-5 share in separate artist mode."""
    names = [
        str(row.get("artist") or row.get("name") or "")
        for row in top_artists[:5]
        if row.get("artist") or row.get("name")
    ]
    if not names:
        return compute_top5_artist_share_pct(
            top_artists,
            total_plays=total_plays,
            total_listen_sec=total_listen_sec,
            metric=metric,
        )
    denom = total_listen_sec if metric == "listen_time" else total_plays
    if denom <= 0:
        return None
    placeholders = ",".join("?" for _ in names)
    async with db.execute(
        f"""
        SELECT COUNT(*), COALESCE(SUM(listen_duration_sec), 0)
        FROM play_history
        WHERE ({predicate})
          AND EXISTS (
              SELECT 1
              FROM json_each(artist_credits(artist, artists, artist_id)) AS credit
              WHERE json_extract(credit.value, '$.name') IN ({placeholders})
          )
        """,
        [*params, *names],
    ) as cursor:
        row = await cursor.fetchone()
    num = int(row[1] or 0) if metric == "listen_time" else int(row[0] or 0)
    return min(100.0, round(num / denom * 100, 1))


async def count_unique_artists(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    *,
    artist_mode: str = "combined",
    username: str | None = None,
) -> int:
    """Count distinct non-empty artists in the filtered play_history window."""
    if artist_mode not in ARTIST_MODES:
        raise ValueError("artist_mode must be one of: combined, separate")
    if artist_mode == "separate":
        async with db.execute(
            f"""
            WITH distinct_credit_rows AS MATERIALIZED (
                SELECT DISTINCT artist, artists, artist_id
                FROM play_history
                WHERE ({predicate})
                  AND ((artist IS NOT NULL AND artist != '') OR artists IS NOT NULL)
            )
            SELECT COUNT(DISTINCT credited_artist)
            FROM (
                SELECT json_extract(credit.value, '$.name') AS credited_artist
                FROM distinct_credit_rows,
                     json_each(artist_credits(artist, artists, artist_id)) AS credit
            )
            WHERE credited_artist IS NOT NULL AND credited_artist != ''
            """,
            params,
        ) as cursor:
            return int((await cursor.fetchone())[0] or 0)
    if username is None:
        async with db.execute(
            f"""
            WITH raw_artists AS MATERIALIZED (
                SELECT source_id, artist
                FROM play_history INDEXED BY idx_play_history_source_artist_epoch
                WHERE artist IS NOT NULL AND artist != '' AND ({predicate})
                GROUP BY source_id, artist
            )
            SELECT COUNT(*) FROM (
                SELECT 1 FROM raw_artists GROUP BY artist
            )
            """,
            params,
        ) as cursor:
            return int((await cursor.fetchone())[0] or 0)
    async with db.execute(
        f"""
        SELECT COUNT(DISTINCT artist)
        FROM play_history
        WHERE artist IS NOT NULL AND artist != '' AND ({predicate})
        """,
        params,
    ) as cursor:
        return int((await cursor.fetchone())[0] or 0)


async def count_unique_albums(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    *,
    username: str | None = None,
) -> int:
    """Count distinct non-empty normalized albums in the filtered window."""
    if username is None:
        async with db.execute(
            f"""
            WITH raw_albums AS MATERIALIZED (
                SELECT source_id, album_id, album, artist
                FROM play_history INDEXED BY idx_play_history_source_album_id_epoch
                WHERE album IS NOT NULL AND album != '' AND ({predicate})
                GROUP BY source_id, album_id, album, artist
            )
            SELECT COUNT(*) FROM (
                SELECT 1 FROM raw_albums
                GROUP BY
                    COALESCE(source_id, ?),
                    COALESCE(NULLIF(album_id, ''), ''),
                    CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE album END,
                    CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE COALESCE(artist, '') END
            )
            """,
            [*params, LEGACY_SOURCE_ID],
        ) as cursor:
            return int((await cursor.fetchone())[0] or 0)
    async with db.execute(
        f"""
        SELECT COUNT(*) FROM (
            SELECT 1
            FROM play_history
            WHERE album IS NOT NULL AND album != '' AND ({predicate})
            GROUP BY
                COALESCE(source_id, ?),
                COALESCE(NULLIF(album_id, ''), ''),
                CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE album END,
                CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE COALESCE(artist, '') END
        )
        """,
        [*params, LEGACY_SOURCE_ID],
    ) as cursor:
        return int((await cursor.fetchone())[0] or 0)


async def count_short_plays(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
) -> int:
    """Count below-threshold short-play attempts in the filtered window."""
    async with db.execute(
        f"""
        SELECT COUNT(*)
        FROM play_attempts
        WHERE ({predicate}) AND outcome = 'short_play'
        """,
        params,
    ) as cursor:
        return int((await cursor.fetchone())[0] or 0)


async def get_summary(
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
    artist_mode: str = "combined",
):
    """Return listening aggregates and previous-window comparisons.

    Explicit averages cover both active days and calendar days. Legacy averages
    retain active days for finite windows and the first-to-last recorded date
    span for all history. Comparisons are absent for all history and when the
    previous total is zero.
    """
    if artist_mode not in ARTIST_MODES:
        raise ValueError("artist_mode must be one of: combined, separate")
    path = _path(db_path)
    tz = resolve_timezone(timezone_name)
    cur_pred, cur_params = _window_predicate(
        days,
        timezone_name,
        start_date,
        end_date,
    )
    cur_pred, cur_params = _source_predicate(cur_pred, cur_params, source_id)
    cur_pred, cur_params = _username_predicate(cur_pred, cur_params, username)
    local_dates: set[date] = set()
    duration_quality_counts: dict[DurationQuality, int] = {
        "reported": 0,
        "estimated": 0,
        "lower_bound": 0,
        "unknown": 0,
    }
    play_source_counts: dict[str, int] = {}
    inline_breadth = username is not None and artist_mode == "combined"
    inline_breadth_sql = (
        """
                , COUNT(DISTINCT NULLIF(artist, '')) AS unique_artists,
                COUNT(DISTINCT CASE
                    WHEN album IS NOT NULL AND album != '' THEN
                        COALESCE(source_id, 'legacy') || char(31) ||
                        COALESCE(NULLIF(album_id, ''), '') || char(31) ||
                        CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE album END
                        || char(31) ||
                        CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN ''
                             ELSE COALESCE(artist, '') END
                END) AS unique_albums
        """
        if inline_breadth
        else ""
    )
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT
                COUNT(*) AS total_plays,
                COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                COUNT(DISTINCT (
                    COALESCE(source_id, 'legacy') || char(31) ||
                    CASE
                        WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
                        ELSE 'legacy:' || COALESCE(title, '') || char(31)
                             || COALESCE(artist, '') || char(31) || COALESCE(album, '')
                    END
                )) AS unique_tracks,
                COUNT(DISTINCT client_name) AS client_count,
                COALESCE(SUM(CASE WHEN is_transcoding = 0 THEN 1 ELSE 0 END), 0) AS direct_plays,
                COALESCE(SUM(CASE WHEN is_transcoding = 1 THEN 1 ELSE 0 END), 0) AS transcoded_plays
                {inline_breadth_sql}
            FROM play_history
            WHERE {cur_pred}
            """,
            cur_params,
        ) as cursor:
            row = await cursor.fetchone()

        total_plays = int(row["total_plays"] or 0)
        total_listen_sec = int(row["total_listen_sec"] or 0)
        unique_tracks = int(row["unique_tracks"] or 0)
        client_count = int(row["client_count"] or 0)
        direct_plays = int(row["direct_plays"] or 0)
        transcoded_plays = int(row["transcoded_plays"] or 0)
        if total_plays == 0:
            unique_artists = 0
            unique_albums = 0
        elif inline_breadth:
            unique_artists = int(row["unique_artists"] or 0)
            unique_albums = int(row["unique_albums"] or 0)
        else:
            unique_artists = await count_unique_artists(
                db,
                cur_pred,
                cur_params,
                artist_mode=artist_mode,
                username=username,
            )
            unique_albums = await count_unique_albums(
                db,
                cur_pred,
                cur_params,
                username=username,
            )
        short_play_count = await count_short_plays(db, cur_pred, cur_params)
        known_transcoding = direct_plays + transcoded_plays
        direct_play_pct = (
            round(direct_plays / known_transcoding * 100, 1)
            if known_transcoding > 0
            else None
        )
        attempts_total = total_plays + short_play_count
        completion_rate_pct = (
            round(total_plays / attempts_total * 100, 1)
            if attempts_total > 0
            else None
        )

        async with db.execute(
            f"""
            SELECT COALESCE(source, 'poller') AS play_source,
                   CASE
                       WHEN listen_duration_sec IS NULL THEN 'unknown'
                       WHEN duration_confidence = 'lower_bound' THEN 'lower_bound'
                       WHEN COALESCE(source, 'poller') = 'poller'
                            AND (NULLIF(session_id, '') IS NULL OR COALESCE(finalized, 1) = 0)
                            THEN 'lower_bound'
                       WHEN COALESCE(source, 'poller') = 'poller' THEN 'estimated'
                       WHEN duration_confidence = 'reported' THEN 'reported'
                       ELSE 'estimated'
                   END AS quality,
                   COUNT(*) AS count
            FROM play_history WHERE {cur_pred}
            GROUP BY play_source, quality
            """,
            cur_params,
        ) as cursor:
            async for current in cursor:
                count = int(current["count"])
                duration_quality_counts[current["quality"]] += count
                source = current["play_source"]
                play_source_counts[source] = play_source_counts.get(source, 0) + count

        epoch_bucket_900 = "played_at_epoch - ((played_at_epoch % 900 + 900) % 900)"
        tz_obj = timezone.utc if getattr(tz, "key", None) == "UTC" else tz
        straddling_buckets: set[int] = set()
        async with db.execute(
            f"""
            SELECT {epoch_bucket_900} AS bucket_epoch, NULL AS played_at
            FROM play_history
            WHERE ({cur_pred}) AND played_at_epoch IS NOT NULL
            GROUP BY bucket_epoch
            UNION ALL
            SELECT NULL AS bucket_epoch, played_at
            FROM play_history
            WHERE ({cur_pred}) AND played_at_epoch IS NULL
            """,
            cur_params * 2,
        ) as cursor:
            async for bucket_row in cursor:
                if bucket_row[0] is not None:
                    ep = int(bucket_row[0])
                    if bucket_straddles_offset_transition(ep, 900, tz_obj):
                        straddling_buckets.add(ep)
                        continue
                    try:
                        local_dates.add(datetime.fromtimestamp(ep, tz_obj).date())
                    except (OSError, OverflowError, ValueError):
                        continue
                elif bucket_row[1] is not None:
                    parsed_date = _played_at_to_local_date(bucket_row[1], tz)
                    if parsed_date is not None:
                        local_dates.add(parsed_date)

        for ep in sorted(straddling_buckets):
            async with db.execute(
                f"""
                SELECT DISTINCT played_at_epoch
                FROM play_history
                WHERE ({cur_pred})
                  AND played_at_epoch >= ?
                  AND played_at_epoch < ?
                """,
                [*cur_params, ep, ep + 900],
            ) as cursor:
                for (exact_ep,) in await cursor.fetchall():
                    try:
                        local_dates.add(datetime.fromtimestamp(int(exact_ep), tz_obj).date())
                    except (OSError, OverflowError, ValueError):
                        continue

        duration_count = total_plays - duration_quality_counts["unknown"]
        duration_coverage_pct = (
            round(duration_count / total_plays * 100, 2) if total_plays else 0.0
        )
        duration_quality = combine_duration_qualities(
            quality
            for quality, count in duration_quality_counts.items()
            if count > 0
        )

        active_days = len(local_dates)

        previous_total_plays: int | None = None
        previous_total_listen_sec: int | None = None
        plays_change_pct: float | None = None
        listen_change_pct: float | None = None
        avg_daily_plays: float | None
        avg_daily_listen_sec: float | None
        previous_duration_quality: DurationQuality | None = None
        previous_duration_coverage_pct: float | None = None
        listen_change_reason = "all_history"

        is_custom_window = start_date is not None and end_date is not None
        calendar_days = (
            (end_date - start_date).days + 1 if is_custom_window else days
        )
        active_daily_plays = round(total_plays / active_days, 2) if active_days else 0.0
        active_daily_listen_sec = (
            round(total_listen_sec / active_days, 2) if active_days else 0.0
        )
        if days <= 0 and not is_custom_window:
            denom: int | None = None
            if local_dates:
                span_days = (max(local_dates) - min(local_dates)).days + 1
                calendar_days = span_days
                if span_days > 0:
                    denom = span_days
            if denom and denom > 0:
                avg_daily_plays = round(total_plays / denom, 2)
                avg_daily_listen_sec = round(total_listen_sec / denom, 2)
            else:
                avg_daily_plays = 0.0 if total_plays == 0 else None
                avg_daily_listen_sec = 0.0 if total_listen_sec == 0 else None
        else:
            # Preserve the original API's finite-window averages.
            avg_daily_plays = active_daily_plays
            avg_daily_listen_sec = active_daily_listen_sec
            prev_pred, prev_params = _previous_window_predicate(
                days,
                timezone_name,
                start_date,
                end_date,
            )
            prev_pred, prev_params = _source_predicate(prev_pred, prev_params, source_id)
            prev_pred, prev_params = _username_predicate(prev_pred, prev_params, username)
            async with db.execute(
                f"""
                SELECT
                    COUNT(*) AS p_plays,
                    COALESCE(SUM(listen_duration_sec), 0) AS p_listen_sec,
                    COUNT(listen_duration_sec) AS p_duration_count,
                    COALESCE(SUM(CASE
                        WHEN listen_duration_sec IS NOT NULL AND (
                            duration_confidence = 'lower_bound'
                            OR (
                                COALESCE(source, 'poller') = 'poller'
                                AND (NULLIF(session_id, '') IS NULL OR COALESCE(finalized, 1) = 0)
                            )
                        ) THEN 1 ELSE 0 END), 0) AS p_lower_bound_count,
                    COALESCE(SUM(CASE
                        WHEN listen_duration_sec IS NOT NULL
                         AND COALESCE(source, 'poller') != 'poller'
                         AND duration_confidence = 'reported'
                        THEN 1 ELSE 0 END), 0) AS p_reported_count
                FROM play_history
                WHERE {prev_pred}
                """,
                prev_params,
            ) as cursor:
                prow = await cursor.fetchone()
            previous_total_plays = int(prow["p_plays"] or 0)
            previous_total_listen_sec = int(prow["p_listen_sec"] or 0)
            previous_duration_count = int(prow["p_duration_count"] or 0)
            previous_lower_bound_count = int(prow["p_lower_bound_count"] or 0)
            previous_reported_count = int(prow["p_reported_count"] or 0)
            previous_duration_coverage_pct = (
                round(previous_duration_count / previous_total_plays * 100, 2)
                if previous_total_plays
                else 0.0
            )
            previous_qualities: set[DurationQuality] = set()
            if previous_duration_count < previous_total_plays:
                previous_qualities.add("unknown")
            if previous_lower_bound_count:
                previous_qualities.add("lower_bound")
            if previous_reported_count:
                previous_qualities.add("reported")
            previous_estimated_count = (
                previous_duration_count
                - previous_lower_bound_count
                - previous_reported_count
            )
            if previous_estimated_count > 0:
                previous_qualities.add("estimated")
            previous_duration_quality = combine_duration_qualities(previous_qualities)
            if previous_total_plays:
                plays_change_pct = round(
                    (total_plays - previous_total_plays) / previous_total_plays * 100, 2
                )
            current_duration_incomplete = total_plays > 0 and duration_quality in {
                "lower_bound",
                "unknown",
            }
            previous_duration_incomplete = (
                previous_total_plays > 0
                and previous_duration_quality in {"lower_bound", "unknown"}
            )
            if current_duration_incomplete or previous_duration_incomplete:
                listen_change_reason = "incomplete_duration"
            elif previous_total_listen_sec:
                listen_change_pct = round(
                    (total_listen_sec - previous_total_listen_sec)
                    / previous_total_listen_sec
                    * 100,
                    2,
                )
                listen_change_reason = "available"
            else:
                listen_change_reason = "no_previous_data"

        return {
            "total_plays": total_plays,
            "total_listen_sec": total_listen_sec,
            "unique_tracks": unique_tracks,
            "client_count": client_count,
            "active_days": active_days,
            "calendar_days": calendar_days,
            "first_recorded_date": min(local_dates).isoformat() if local_dates else None,
            "last_recorded_date": max(local_dates).isoformat() if local_dates else None,
            "average_daily_plays": avg_daily_plays,
            "average_daily_listen_sec": avg_daily_listen_sec,
            "average_active_daily_plays": active_daily_plays,
            "average_active_daily_listen_sec": active_daily_listen_sec,
            "average_calendar_daily_plays": (
                round(total_plays / calendar_days, 2) if calendar_days > 0 else 0.0
            ),
            "average_calendar_daily_listen_sec": (
                round(total_listen_sec / calendar_days, 2) if calendar_days > 0 else 0.0
            ),
            "previous_total_plays": previous_total_plays,
            "previous_total_listen_sec": previous_total_listen_sec,
            "plays_change_pct": plays_change_pct,
            "listen_change_pct": listen_change_pct,
            "listen_change_reason": listen_change_reason,
            "window_days": (
                (end_date - start_date).days + 1
                if is_custom_window
                else (days if days > 0 else None)
            ),
            "duration_quality": duration_quality,
            "duration_coverage_pct": duration_coverage_pct,
            "duration_quality_counts": duration_quality_counts,
            "play_source_counts": play_source_counts,
            "previous_duration_quality": previous_duration_quality,
            "previous_duration_coverage_pct": previous_duration_coverage_pct,
            "unique_artists": unique_artists,
            "unique_albums": unique_albums,
            "short_play_count": short_play_count,
            "completion_rate_pct": completion_rate_pct,
            "direct_play_pct": direct_play_pct,
            "top5_artist_share_pct": None,
        }
