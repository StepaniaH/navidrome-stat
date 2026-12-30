"""Cross-dimensional statistics derived from the existing play history.

The endpoint intentionally returns chart-ready values without conclusions.  A
single selected dimension is related to time, dayparts, and the immediately
preceding equal-length period.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Literal

import aiosqlite

from src.artist_credits import artist_query_source
from src.schema import LEGACY_SOURCE_ID, LEGACY_SOURCE_NAME
from src.sqlite import connect_db
from src.stats_query_common import database_path as _path
from src.stats_query_common import scope_predicate
from src.stats_scope import StatsScope
from src.windows import (
    _local_date_range,
    bucket_straddles_offset_transition,
    resolve_timezone,
    whole_hour_bucket_seconds,
)

RelationDimension = Literal["artist", "album", "client"]
RelationGrain = Literal["day", "week", "month"]

RELATION_DIMENSIONS = ("artist", "album", "client")
DAYPARTS = ("night", "morning", "afternoon", "evening")
OTHER_KEY = "__other__"
TREND_LIMIT = 5
MATRIX_LIMIT = 8
COMPARISON_LIMIT = 8
SCATTER_LIMIT = 24
CLIENT_MATRIX_LIMIT = 5
PIPELINE_COLUMNS = ("Direct Play", "Transcoded", "Unknown")


def _totals_query(
    predicate: str, dimension: RelationDimension, artist_mode: str = "combined",
) -> str:
    """Build an aggregate query that groups by raw identity columns.

    Constructing the public string key once per aggregate group is materially
    cheaper than concatenating it for every history row before SQLite groups it.
    """
    if dimension == "album":
        return f"""
            SELECT
                COALESCE(NULLIF(source_id, ''), ?),
                MAX(COALESCE(NULLIF(source_name, ''), ?)),
                NULLIF(album_id, ''),
                album,
                NULLIF(artist, ''),
                COUNT(*) AS play_count,
                COALESCE(SUM(listen_duration_sec), 0)
                    AS total_listen_sec,
                COUNT(listen_duration_sec) AS duration_count,
                COALESCE(SUM(
                    CASE
                        WHEN listen_duration_sec IS NOT NULL
                         AND duration_confidence = 'reported' THEN 1
                        ELSE 0
                    END
                ), 0) AS reported_duration_count,
                MIN(played_at_epoch) AS first_epoch,
                MAX(played_at_epoch) AS last_epoch
            FROM play_history
            WHERE ({predicate}) AND album IS NOT NULL AND album != ''
            GROUP BY +source_id, album_id, album, artist
        """

    source, name_column, id_column = artist_query_source(
        artist_mode if dimension == "artist" else "combined"
    )
    if dimension == "artist":
        identity_columns = "NULL, NULL, MAX(resolved_artist_id), artist, NULL"
        eligible = "artist IS NOT NULL"
        grouping = "artist"
    else:
        identity_columns = "NULL, NULL, NULL, COALESCE(client, ''), NULL"
        eligible = "1=1"
        grouping = "client"

    return f"""
        WITH base AS (
            SELECT
                played_at_epoch,
                NULLIF(client_name, '') AS client,
                NULLIF({name_column}, '') AS artist,
                NULLIF({id_column}, '') AS resolved_artist_id,
                NULLIF(album, '') AS album,
                NULLIF(album_id, '') AS album_id,
                listen_duration_sec,
                duration_confidence,
                COALESCE(NULLIF(source_id, ''), ?) AS normalized_source_id,
                COALESCE(NULLIF(source_name, ''), ?) AS normalized_source_name
            FROM {source}
            WHERE {predicate}
        )
        SELECT
            {identity_columns},
            COUNT(*) AS play_count,
            COALESCE(SUM(COALESCE(listen_duration_sec, 0)), 0)
                AS total_listen_sec,
            COUNT(listen_duration_sec) AS duration_count,
            COALESCE(SUM(
                CASE
                    WHEN listen_duration_sec IS NOT NULL
                     AND duration_confidence = 'reported' THEN 1
                    ELSE 0
                END
            ), 0) AS reported_duration_count,
            MIN(played_at_epoch) AS first_epoch,
            MAX(played_at_epoch) AS last_epoch
        FROM base
        WHERE {eligible}
        GROUP BY {grouping}
    """


def _metric_value(values: dict, metric: str) -> int:
    field = "play_count" if metric == "plays" else "total_listen_sec"
    return int(values.get(field, 0) or 0)


def _ordered_keys(totals: dict[str, dict], metadata: dict[str, dict], metric: str) -> list[str]:
    return sorted(
        totals,
        key=lambda key: (
            -_metric_value(totals[key], metric),
            -int(totals[key].get("play_count", 0) or 0),
            str(metadata.get(key, {}).get("label", "")).casefold(),
            key,
        ),
    )


def _select_grain(start: date | None, end: date | None) -> RelationGrain:
    if start is None or end is None:
        return "day"
    span = (end - start).days + 1
    if span <= 45:
        return "day"
    if span <= 180:
        return "week"
    return "month"


def _bucket_for_day(value: date, grain: RelationGrain) -> str:
    if grain == "day":
        return value.isoformat()
    if grain == "week":
        return (value - timedelta(days=value.weekday())).isoformat()
    return f"{value.year:04d}-{value.month:02d}"


def _bucket_range(start: date | None, end: date | None, grain: RelationGrain) -> list[str]:
    if start is None or end is None:
        return []
    if grain == "day":
        count = (end - start).days + 1
        return [(start + timedelta(days=index)).isoformat() for index in range(count)]
    if grain == "week":
        current = start - timedelta(days=start.weekday())
        last = end - timedelta(days=end.weekday())
        buckets = []
        while current <= last:
            buckets.append(current.isoformat())
            current += timedelta(days=7)
        return buckets

    current_year, current_month = start.year, start.month
    last_key = f"{end.year:04d}-{end.month:02d}"
    buckets = []
    while True:
        key = f"{current_year:04d}-{current_month:02d}"
        buckets.append(key)
        if key == last_key:
            return buckets
        current_month += 1
        if current_month == 13:
            current_year += 1
            current_month = 1


def _daypart(hour: int) -> str:
    if hour < 6:
        return "night"
    if hour < 12:
        return "morning"
    if hour < 18:
        return "afternoon"
    return "evening"


def _empty_values() -> dict[str, int]:
    return {"play_count": 0, "total_listen_sec": 0}


def _add_aggregate(target: dict, key, plays: int, duration: int) -> None:
    value = target.get(key)
    if value is None:
        target[key] = {"play_count": plays, "total_listen_sec": duration}
        return
    value["play_count"] += plays
    value["total_listen_sec"] += duration


async def _scan_album_shapes(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    *,
    tz,
    grain: RelationGrain,
    bucket_seconds: int,
    trend_keys: set[str],
    matrix_keys: set[str],
    scatter_keys: set[str],
    metadata: dict[str, dict],
) -> tuple[
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[str, dict],
]:
    """Aggregate album trends, dayparts, and client handoffs in one pass."""
    await db.execute("DROP TABLE IF EXISTS relation_selected_album")
    await db.execute("""
        CREATE TEMP TABLE relation_selected_album (
            source_id_key TEXT NOT NULL,
            album_id_key TEXT NOT NULL,
            album_key TEXT NOT NULL,
            artist_key TEXT NOT NULL,
            entity_key TEXT NOT NULL,
            in_trend INTEGER NOT NULL,
            in_matrix INTEGER NOT NULL,
            in_scatter INTEGER NOT NULL,
            PRIMARY KEY (source_id_key, album_id_key, album_key, artist_key)
        ) WITHOUT ROWID
    """)
    selected_keys = trend_keys | matrix_keys | scatter_keys
    selected_rows = []
    for key in selected_keys:
        meta = metadata[key]
        source_id = str(meta.get("source_id") or LEGACY_SOURCE_ID)
        entity_id = str(meta.get("entity_id") or "")
        selected_rows.append((
            source_id,
            entity_id,
            "" if entity_id else str(meta.get("label") or ""),
            "" if entity_id else str(meta.get("artist") or ""),
            key,
            int(key in trend_keys),
            int(key in matrix_keys),
            int(key in scatter_keys),
        ))
    await db.executemany(
        """
        INSERT INTO relation_selected_album (
            source_id_key, album_id_key, album_key, artist_key,
            entity_key, in_trend, in_matrix, in_scatter
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        selected_rows,
    )
    is_utc = getattr(tz, "key", None) == "UTC"
    tz_obj = timezone.utc if is_utc else tz
    trend: dict[tuple[str, str], dict] = {}
    dayparts: dict[tuple[str, str], dict] = {}
    entity_cols: dict[tuple[str, str], dict] = {}
    col_totals: dict[str, dict] = {}
    bucket_cache: dict[int, tuple[str, str] | None] = {}
    straddling_buckets: set[int] = set()
    album_shape_from = """
        FROM play_history AS history
        LEFT JOIN relation_selected_album AS selected
          ON selected.source_id_key = COALESCE(NULLIF(history.source_id, ''), ?)
         AND selected.album_id_key = COALESCE(NULLIF(history.album_id, ''), '')
         AND selected.album_key = CASE
             WHEN NULLIF(history.album_id, '') IS NOT NULL THEN ''
             ELSE history.album
         END
         AND selected.artist_key = CASE
             WHEN NULLIF(history.album_id, '') IS NOT NULL THEN ''
             ELSE COALESCE(NULLIF(history.artist, ''), '')
         END
    """
    async with db.execute(
        f"""
        SELECT
            history.played_at_epoch - (
                (history.played_at_epoch % {bucket_seconds} + {bucket_seconds})
                % {bucket_seconds}
            ) AS bucket_epoch,
            CASE
                WHEN selected.in_trend = 1 THEN selected.entity_key
                ELSE ?
            END AS trend_key,
            CASE
                WHEN selected.in_scatter = 1 THEN selected.entity_key
                ELSE NULL
            END AS daypart_key,
            CASE
                WHEN selected.in_matrix = 1 THEN COALESCE(NULLIF(history.client_name, ''), '')
                ELSE NULL
            END AS col_key,
            COUNT(*) AS play_count,
            COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec
        {album_shape_from}
        WHERE ({predicate})
          AND history.album IS NOT NULL
          AND history.album != ''
          AND history.played_at_epoch IS NOT NULL
        GROUP BY 1, 2, 3, 4
        """,
        [OTHER_KEY, LEGACY_SOURCE_ID, *params],
    ) as cursor:
        rows = await cursor.fetchall()

    def _accumulate_album_row(epoch_val: int, trend_k, daypart_k, col_k, plays: int, duration: int) -> None:
        resolved = bucket_cache.get(epoch_val)
        if epoch_val not in bucket_cache:
            try:
                local = datetime.fromtimestamp(epoch_val, tz_obj)
            except (OSError, OverflowError, ValueError):
                bucket_cache[epoch_val] = None
                return
            resolved = (_bucket_for_day(local.date(), grain), _daypart(local.hour))
            bucket_cache[epoch_val] = resolved
        if resolved is None:
            return
        bucket, daypart = resolved
        _add_aggregate(trend, (bucket, str(trend_k)), plays, duration)
        if daypart_k is not None:
            entity_key = str(daypart_k)
            _add_aggregate(dayparts, (entity_key, daypart), plays, duration)
            if col_k is not None:
                col_key = str(col_k)
                _add_aggregate(entity_cols, (entity_key, col_key), plays, duration)
                _add_aggregate(col_totals, col_key, plays, duration)

    for row in rows:
        if row[0] is None:
            continue
        epoch = int(row[0])
        if epoch in straddling_buckets:
            continue
        if epoch not in bucket_cache and bucket_straddles_offset_transition(
            epoch, bucket_seconds, tz_obj
        ):
            straddling_buckets.add(epoch)
            continue
        _accumulate_album_row(
            epoch, row[1], row[2], row[3], int(row[4] or 0), int(row[5] or 0)
        )

    for ep in sorted(straddling_buckets):
        async with db.execute(
            f"""
            SELECT
                history.played_at_epoch,
                CASE WHEN selected.in_trend = 1 THEN selected.entity_key ELSE ? END,
                CASE WHEN selected.in_scatter = 1 THEN selected.entity_key ELSE NULL END,
                CASE WHEN selected.in_matrix = 1 THEN COALESCE(NULLIF(history.client_name, ''), '') ELSE NULL END,
                1,
                COALESCE(listen_duration_sec, 0)
            {album_shape_from}
            WHERE ({predicate})
              AND history.album IS NOT NULL
              AND history.album != ''
              AND history.played_at_epoch >= ?
              AND history.played_at_epoch < ?
            """,
            [OTHER_KEY, LEGACY_SOURCE_ID, *params, ep, ep + bucket_seconds],
        ) as cursor:
            for row in await cursor.fetchall():
                _accumulate_album_row(
                    int(row[0]), row[1], row[2], row[3], int(row[4] or 0), int(row[5] or 0)
                )
    return trend, dayparts, entity_cols, col_totals


async def _scan_totals(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    dimension: RelationDimension,
    *,
    tz=None,
    artist_mode: str = "combined",
    include_client_breadth: bool = False,
) -> tuple[
    dict[str, dict],
    dict[str, dict],
    int,
    int,
    int,
    date | None,
    date | None,
    dict[str, tuple[int, int]],
]:
    totals: dict[str, dict] = {}
    metadata: dict[str, dict] = {}
    client_breadth: dict[str, tuple[int, int]] = {}
    row_count = 0
    duration_count = 0
    reported_duration_count = 0
    first_epoch: int | None = None
    last_epoch: int | None = None

    if dimension == "client" and include_client_breadth:
        async with db.execute(
            f"""
            SELECT
                EXISTS(
                    SELECT 1 FROM play_history
                    WHERE ({predicate}) AND (track_id IS NULL OR track_id = '')
                    LIMIT 1
                ),
                EXISTS(
                    SELECT 1 FROM play_history
                    WHERE ({predicate}) AND album_id IS NOT NULL AND album_id != ''
                    LIMIT 1
                )
            """,
            params * 2,
        ) as cursor:
            has_legacy_tracks, has_album_ids = await cursor.fetchone()
        if not has_legacy_tracks:
            track_distinct = "COUNT(DISTINCT (COALESCE(source_id, ?) || char(31) || track_id))"
        else:
            track_distinct = """
                COUNT(DISTINCT (
                    COALESCE(source_id, ?) || char(31) ||
                    CASE
                        WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
                        ELSE 'legacy:' || COALESCE(title, '') || char(31)
                             || COALESCE(artist, '') || char(31) || COALESCE(album, '')
                    END
                ))
            """
        if not has_album_ids:
            album_distinct = """
                COUNT(DISTINCT CASE
                    WHEN album IS NOT NULL AND album != '' THEN
                        COALESCE(source_id, ?) || char(31) || album || char(31) ||
                        COALESCE(artist, '')
                END)
            """
        else:
            album_distinct = """
                COUNT(DISTINCT CASE
                    WHEN album IS NOT NULL AND album != '' THEN
                        COALESCE(source_id, ?) || char(31) ||
                        COALESCE(NULLIF(album_id, ''), '') || char(31) ||
                        CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE album END
                        || char(31) ||
                        CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN ''
                             ELSE COALESCE(artist, '') END
                END)
            """
        async with db.execute(
            f"""
            SELECT
                COALESCE(NULLIF(client_name, ''), '') AS client_key,
                COUNT(*) AS play_count,
                COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                COUNT(listen_duration_sec) AS duration_count,
                COALESCE(SUM(
                    CASE
                        WHEN listen_duration_sec IS NOT NULL
                         AND duration_confidence = 'reported' THEN 1
                        ELSE 0
                    END
                ), 0) AS reported_duration_count,
                MIN(played_at_epoch) AS first_epoch,
                MAX(played_at_epoch) AS last_epoch,
                {track_distinct} AS unique_tracks,
                {album_distinct} AS unique_albums
            FROM play_history
            WHERE {predicate}
            GROUP BY client_key
            """,
            [LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, *params],
        ) as cursor:
            async for row in cursor:
                label = str(row[0] or "")
                key = f"client:{label}" if label else "client:__unknown__"
                metadata[key] = {
                    "key": key,
                    "label": label,
                    "artist": None,
                    "entity_id": None,
                    "source_id": None,
                    "source_name": None,
                }
                plays = int(row[1] or 0)
                totals[key] = {
                    "play_count": plays,
                    "total_listen_sec": int(row[2] or 0),
                }
                row_count += plays
                duration_count += int(row[3] or 0)
                reported_duration_count += int(row[4] or 0)
                if row[5] is not None:
                    val = int(row[5])
                    first_epoch = val if first_epoch is None else min(first_epoch, val)
                if row[6] is not None:
                    val = int(row[6])
                    last_epoch = val if last_epoch is None else max(last_epoch, val)
                client_breadth[key] = (int(row[7] or 0), int(row[8] or 0))
        first_date = (
            datetime.fromtimestamp(first_epoch, tz).date()
            if tz is not None and first_epoch is not None
            else None
        )
        last_date = (
            datetime.fromtimestamp(last_epoch, tz).date()
            if tz is not None and last_epoch is not None
            else None
        )
        return (
            totals,
            metadata,
            row_count,
            duration_count,
            reported_duration_count,
            first_date,
            last_date,
            client_breadth,
        )

    async with db.execute(
        _totals_query(predicate, dimension, artist_mode),
        [LEGACY_SOURCE_ID, LEGACY_SOURCE_NAME, *params],
    ) as cursor:
        async for row in cursor:
            source_id = row[0]
            source_name = row[1]
            entity_id = row[2]
            label = str(row[3] or "")
            artist = row[4]
            if dimension == "artist":
                key = f"artist:{label}"
            elif dimension == "album":
                identity = (
                    f"id:{entity_id}"
                    if entity_id
                    else f"legacy:{label}\x1f{artist or ''}"
                )
                key = f"album:{source_id}\x1f{identity}"
            else:
                key = f"client:{label}" if label else "client:__unknown__"
            candidate = {
                "key": key,
                "label": label,
                "artist": artist,
                "entity_id": entity_id,
                "source_id": source_id,
                "source_name": source_name,
            }
            existing_meta = metadata.get(key)
            if existing_meta is None:
                metadata[key] = candidate
            else:
                for field in ("label", "artist", "source_name", "entity_id"):
                    value = candidate.get(field)
                    if value is not None and (
                        existing_meta.get(field) is None
                        or str(value) > str(existing_meta[field])
                    ):
                        existing_meta[field] = value
            values = totals.get(key)
            if values is None:
                totals[key] = {
                    "play_count": int(row[5] or 0),
                    "total_listen_sec": int(row[6] or 0),
                }
            else:
                values["play_count"] += int(row[5] or 0)
                values["total_listen_sec"] += int(row[6] or 0)
            row_count += int(row[5] or 0)
            duration_count += int(row[7] or 0)
            reported_duration_count += int(row[8] or 0)
            if row[9] is not None:
                value = int(row[9])
                first_epoch = value if first_epoch is None else min(first_epoch, value)
            if row[10] is not None:
                value = int(row[10])
                last_epoch = value if last_epoch is None else max(last_epoch, value)
    if dimension == "artist" and artist_mode == "separate":
        # Coverage measures recordings, including a duet only once.
        async with db.execute(
            f"""SELECT COUNT(*), COUNT(listen_duration_sec),
                       COALESCE(SUM(listen_duration_sec IS NOT NULL
                                    AND duration_confidence = 'reported'), 0)
                FROM play_history WHERE ({predicate})
                AND json_array_length(artist_credits(artist, artists, artist_id)) > 0""",
            params,
        ) as cursor:
            row_count, duration_count, reported_duration_count = await cursor.fetchone()
    first_date = (
        datetime.fromtimestamp(first_epoch, tz).date()
        if tz is not None and first_epoch is not None
        else None
    )
    last_date = (
        datetime.fromtimestamp(last_epoch, tz).date()
        if tz is not None and last_epoch is not None
        else None
    )
    return (
        totals,
        metadata,
        row_count,
        duration_count,
        reported_duration_count,
        first_date,
        last_date,
        client_breadth,
    )


async def _scan_grouped_shapes(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    dimension: RelationDimension,
    *,
    tz,
    grain: RelationGrain,
    bucket_seconds: int,
    trend_keys: set[str],
    matrix_keys: set[str],
    scatter_keys: set[str],
    metadata: dict[str, dict],
) -> tuple[
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[str, dict],
]:
    """Pre-aggregate artist/client observations by integer epoch buckets."""
    await db.execute("DROP TABLE IF EXISTS relation_selected_label")
    await db.execute("""
        CREATE TEMP TABLE relation_selected_label (
            label TEXT PRIMARY KEY,
            entity_key TEXT NOT NULL,
            in_trend INTEGER NOT NULL,
            in_matrix INTEGER NOT NULL,
            in_scatter INTEGER NOT NULL
        ) WITHOUT ROWID
    """)
    selected_keys = trend_keys | matrix_keys | scatter_keys
    await db.executemany(
        """
        INSERT INTO relation_selected_label (
            label, entity_key, in_trend, in_matrix, in_scatter
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (
                str(metadata[key].get("label") or ""),
                key,
                int(key in trend_keys),
                int(key in matrix_keys),
                int(key in scatter_keys),
            )
            for key in selected_keys
        ],
    )
    if dimension == "artist":
        label_expr = "history.artist"
        extra_where = "AND history.artist IS NOT NULL AND history.artist != ''"
        col_expr = "COALESCE(NULLIF(history.client_name, ''), '')"
    else:
        label_expr = "COALESCE(history.client_name, '')"
        extra_where = ""
        col_expr = (
            "CASE WHEN history.is_transcoding = 0 THEN 'Direct Play' "
            "WHEN history.is_transcoding = 1 THEN 'Transcoded' "
            "ELSE 'Unknown' END"
        )

    is_utc = getattr(tz, "key", None) == "UTC"
    tz_obj = timezone.utc if is_utc else tz
    trend: dict[tuple[str, str], dict] = {}
    dayparts: dict[tuple[str, str], dict] = {}
    entity_cols: dict[tuple[str, str], dict] = {}
    col_totals: dict[str, dict] = {}
    bucket_cache: dict[int, tuple[str, str] | None] = {}
    straddling_buckets: set[int] = set()
    async with db.execute(
        f"""
        SELECT
            history.played_at_epoch - (
                (history.played_at_epoch % {bucket_seconds} + {bucket_seconds})
                % {bucket_seconds}
            ) AS bucket_epoch,
            CASE
                WHEN selected.in_trend = 1 THEN selected.entity_key
                ELSE ?
            END AS trend_key,
            CASE
                WHEN selected.in_scatter = 1 THEN selected.entity_key
                ELSE NULL
            END AS daypart_key,
            CASE
                WHEN selected.in_matrix = 1 THEN {col_expr}
                ELSE NULL
            END AS col_key,
            COUNT(*) AS play_count,
            COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec
        FROM play_history AS history
        LEFT JOIN relation_selected_label AS selected
          ON selected.label = {label_expr}
        WHERE ({predicate})
          {extra_where}
          AND history.played_at_epoch IS NOT NULL
        GROUP BY 1, 2, 3, 4
        """,
        [OTHER_KEY, *params],
    ) as cursor:
        rows = await cursor.fetchall()

    def _accumulate_grouped_row(epoch_val: int, trend_k, daypart_k, col_k, plays: int, duration: int) -> None:
        resolved = bucket_cache.get(epoch_val)
        if epoch_val not in bucket_cache:
            try:
                local = datetime.fromtimestamp(epoch_val, tz_obj)
            except (OSError, OverflowError, ValueError):
                bucket_cache[epoch_val] = None
                return
            resolved = (_bucket_for_day(local.date(), grain), _daypart(local.hour))
            bucket_cache[epoch_val] = resolved
        if resolved is None:
            return
        bucket, daypart = resolved
        _add_aggregate(trend, (bucket, str(trend_k)), plays, duration)
        if daypart_k is not None:
            entity_key = str(daypart_k)
            _add_aggregate(dayparts, (entity_key, daypart), plays, duration)
            if col_k is not None:
                col_key = str(col_k)
                _add_aggregate(entity_cols, (entity_key, col_key), plays, duration)
                _add_aggregate(col_totals, col_key, plays, duration)

    for row in rows:
        if row[0] is None:
            continue
        epoch = int(row[0])
        if epoch in straddling_buckets:
            continue
        if epoch not in bucket_cache and bucket_straddles_offset_transition(
            epoch, bucket_seconds, tz_obj
        ):
            straddling_buckets.add(epoch)
            continue
        _accumulate_grouped_row(
            epoch, row[1], row[2], row[3], int(row[4] or 0), int(row[5] or 0)
        )

    for ep in sorted(straddling_buckets):
        async with db.execute(
            f"""
            SELECT
                history.played_at_epoch,
                CASE WHEN selected.in_trend = 1 THEN selected.entity_key ELSE ? END,
                CASE WHEN selected.in_scatter = 1 THEN selected.entity_key ELSE NULL END,
                CASE WHEN selected.in_matrix = 1 THEN {col_expr} ELSE NULL END,
                1,
                COALESCE(listen_duration_sec, 0)
            FROM play_history AS history
            LEFT JOIN relation_selected_label AS selected
              ON selected.label = {label_expr}
            WHERE ({predicate})
              {extra_where}
              AND history.played_at_epoch >= ?
              AND history.played_at_epoch < ?
            """,
            [OTHER_KEY, *params, ep, ep + bucket_seconds],
        ) as cursor:
            for row in await cursor.fetchall():
                _accumulate_grouped_row(
                    int(row[0]), row[1], row[2], row[3], int(row[4] or 0), int(row[5] or 0)
                )
    return trend, dayparts, entity_cols, col_totals


async def _scan_separate_artist_shapes(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    *,
    tz,
    grain: RelationGrain,
    bucket_seconds: int,
    trend_keys: set[str],
    matrix_keys: set[str],
    scatter_keys: set[str],
) -> tuple[
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[str, dict],
]:
    """Pre-aggregate separate-artist credits by integer epoch buckets in SQLite."""
    is_utc = getattr(tz, "key", None) == "UTC"
    tz_obj = timezone.utc if is_utc else tz
    trend: dict[tuple[str, str], dict] = {}
    dayparts: dict[tuple[str, str], dict] = {}
    entity_cols: dict[tuple[str, str], dict] = {}
    col_totals: dict[str, dict] = {}
    bucket_cache: dict[int, tuple[str, str] | None] = {}
    straddling_buckets: set[int] = set()
    credit_cache: dict[str, tuple[set[str], set[str], set[str]]] = {}
    async with db.execute(
        f"""
        SELECT
            played_at_epoch - (
                (played_at_epoch % {bucket_seconds} + {bucket_seconds})
                % {bucket_seconds}
            ) AS bucket_epoch,
            artist_credits(artist, artists, artist_id) AS credits_json,
            COALESCE(NULLIF(client_name, ''), '') AS client_key,
            COUNT(*) AS play_count,
            COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec
        FROM play_history
        WHERE ({predicate})
          AND ((artist IS NOT NULL AND artist != '') OR artists IS NOT NULL)
          AND played_at_epoch IS NOT NULL
        GROUP BY 1, 2, 3
        """,
        params,
    ) as cursor:
        rows = await cursor.fetchall()

    def _accumulate_sep_row(epoch_val: int, credits_json: str, client_k, plays: int, duration: int) -> None:
        resolved = bucket_cache.get(epoch_val)
        if epoch_val not in bucket_cache:
            try:
                local = datetime.fromtimestamp(epoch_val, tz_obj)
            except (OSError, OverflowError, ValueError):
                bucket_cache[epoch_val] = None
                return
            resolved = (_bucket_for_day(local.date(), grain), _daypart(local.hour))
            bucket_cache[epoch_val] = resolved
        if resolved is None:
            return
        cached_keys = credit_cache.get(credits_json)
        if cached_keys is None:
            entity_keys = {f"artist:{credit['name']}" for credit in json.loads(credits_json)}
            row_trend_keys = {key if key in trend_keys else OTHER_KEY for key in entity_keys}
            row_scatter_keys = entity_keys & scatter_keys
            row_matrix_keys = entity_keys & matrix_keys
            cached_keys = (row_trend_keys, row_scatter_keys, row_matrix_keys)
            credit_cache[credits_json] = cached_keys
        bucket, daypart = resolved
        client_key = str(client_k or "")
        row_trend_keys, row_scatter_keys, row_matrix_keys = cached_keys
        for trend_key in row_trend_keys:
            _add_aggregate(trend, (bucket, trend_key), plays, duration)
        for entity_key in row_scatter_keys:
            _add_aggregate(dayparts, (entity_key, daypart), plays, duration)
        for entity_key in row_matrix_keys:
            _add_aggregate(entity_cols, (entity_key, client_key), plays, duration)
            _add_aggregate(col_totals, client_key, plays, duration)

    for row in rows:
        if row[0] is None:
            continue
        epoch = int(row[0])
        if epoch in straddling_buckets:
            continue
        if epoch not in bucket_cache and bucket_straddles_offset_transition(
            epoch, bucket_seconds, tz_obj
        ):
            straddling_buckets.add(epoch)
            continue
        _accumulate_sep_row(epoch, row[1], row[2], int(row[3] or 0), int(row[4] or 0))

    for ep in sorted(straddling_buckets):
        async with db.execute(
            f"""
            SELECT
                played_at_epoch,
                artist_credits(artist, artists, artist_id) AS credits_json,
                COALESCE(NULLIF(client_name, ''), '') AS client_key,
                1,
                COALESCE(listen_duration_sec, 0)
            FROM play_history
            WHERE ({predicate})
              AND ((artist IS NOT NULL AND artist != '') OR artists IS NOT NULL)
              AND played_at_epoch >= ?
              AND played_at_epoch < ?
            """,
            [*params, ep, ep + bucket_seconds],
        ) as cursor:
            for row in await cursor.fetchall():
                _accumulate_sep_row(
                    int(row[0]), row[1], row[2], int(row[3] or 0), int(row[4] or 0)
                )
    return trend, dayparts, entity_cols, col_totals


async def _scan_shapes(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    dimension: RelationDimension,
    *,
    tz,
    grain: RelationGrain,
    bucket_seconds: int,
    trend_keys: set[str],
    matrix_keys: set[str],
    scatter_keys: set[str],
    metadata: dict[str, dict],
    artist_mode: str = "combined",
) -> tuple[
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[tuple[str, str], dict],
    dict[str, dict],
]:
    if dimension == "album":
        return await _scan_album_shapes(
            db,
            predicate,
            params,
            tz=tz,
            grain=grain,
            bucket_seconds=bucket_seconds,
            trend_keys=trend_keys,
            matrix_keys=matrix_keys,
            scatter_keys=scatter_keys,
            metadata=metadata,
        )
    if dimension == "artist" and artist_mode == "separate":
        return await _scan_separate_artist_shapes(
            db,
            predicate,
            params,
            tz=tz,
            grain=grain,
            bucket_seconds=bucket_seconds,
            trend_keys=trend_keys,
            matrix_keys=matrix_keys,
            scatter_keys=scatter_keys,
        )
    return await _scan_grouped_shapes(
        db,
        predicate,
        params,
        dimension,
        tz=tz,
        grain=grain,
        bucket_seconds=bucket_seconds,
        trend_keys=trend_keys,
        matrix_keys=matrix_keys,
        scatter_keys=scatter_keys,
        metadata=metadata,
    )


async def _source_seek_clause(
    db: aiosqlite.Connection,
    source_id: str | None,
) -> tuple[str, list]:
    if source_id is not None:
        return "", []
    async with db.execute("SELECT DISTINCT source_id FROM play_history") as cursor:
        rows = await cursor.fetchall()
    if not rows or any(row[0] is None for row in rows):
        return "", []
    source_ids = [row[0] for row in rows]
    placeholders = ",".join("?" for _ in source_ids)
    return f"source_id IN ({placeholders}) AND ", source_ids


async def _scan_scatter_breadth(
    db: aiosqlite.Connection,
    predicate: str,
    params: list,
    dimension: RelationDimension,
    *,
    scope: StatsScope,
    scatter_keys: list[str],
    metadata: dict[str, dict],
    all_entity_count: int,
) -> dict[str, tuple[int, int]]:
    """Compute (unique_tracks, unique_albums) for only the <= 24 scatter entities."""
    if not scatter_keys:
        return {}

    track_expr = """
        COUNT(DISTINCT (
            COALESCE(source_id, ?) || char(31) ||
            CASE
                WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
                ELSE 'legacy:' || COALESCE(title, '') || char(31)
                     || COALESCE(artist, '') || char(31) || COALESCE(album, '')
            END
        ))
    """
    album_expr = """
        COUNT(DISTINCT CASE
            WHEN album IS NOT NULL AND album != '' THEN
                COALESCE(source_id, ?) || char(31) ||
                COALESCE(NULLIF(album_id, ''), '') || char(31) ||
                CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE album END || char(31) ||
                CASE WHEN NULLIF(album_id, '') IS NOT NULL THEN '' ELSE COALESCE(artist, '') END
        END)
    """

    breadth: dict[str, tuple[int, int]] = {}
    if dimension == "artist":
        labels = [str(metadata[key]["label"]) for key in scatter_keys]
        placeholders = ",".join("?" for _ in labels)
        if scope.artist_mode == "combined":
            seek_sql, seek_params = (
                await _source_seek_clause(db, scope.source_id)
                if scope.username is None
                else ("", [])
            )
            async with db.execute(
                f"""
                SELECT
                    artist,
                    {track_expr} AS unique_tracks,
                    {album_expr} AS unique_albums
                FROM play_history
                WHERE {seek_sql}artist IN ({placeholders}) AND ({predicate})
                GROUP BY artist
                """,
                [LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, *seek_params, *labels, *params],
            ) as cursor:
                for row in await cursor.fetchall():
                    breadth[f"artist:{row[0]}"] = (int(row[1] or 0), int(row[2] or 0))
            return breadth

        source, name_column, _ = artist_query_source("separate")
        async with db.execute(
            f"""
            SELECT
                {name_column} AS name,
                {track_expr} AS unique_tracks,
                {album_expr} AS unique_albums
            FROM {source}
            WHERE {name_column} IN ({placeholders}) AND ({predicate})
            GROUP BY {name_column}
            """,
            [LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, *labels, *params],
        ) as cursor:
            for row in await cursor.fetchall():
                breadth[f"artist:{row[0]}"] = (int(row[1] or 0), int(row[2] or 0))
        return breadth

    if dimension == "album":
        album_track_expr = """
            COUNT(DISTINCT CASE
                WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
                ELSE 'legacy:' || COALESCE(title, '') || char(31) || COALESCE(artist, '')
            END)
        """
        for key in scatter_keys:
            meta = metadata[key]
            src_id = str(meta.get("source_id") or LEGACY_SOURCE_ID)
            if src_id == LEGACY_SOURCE_ID:
                src_sql, src_params = "(source_id = ? OR source_id IS NULL)", [LEGACY_SOURCE_ID]
            else:
                src_sql, src_params = "source_id = ?", [src_id]
            entity_id = str(meta.get("entity_id") or "")
            if entity_id:
                album_sql = "album_id = ? AND album IS NOT NULL AND album != ''"
                album_params: list = [entity_id]
            else:
                artist = str(meta.get("artist") or "")
                if artist == "":
                    artist_sql = "(artist IS NULL OR artist = '')"
                    artist_params: list = []
                else:
                    artist_sql = "artist = ?"
                    artist_params = [artist]
                album_sql = (
                    f"(album_id IS NULL OR album_id = '') AND album = ? AND {artist_sql}"
                )
                album_params = [str(meta.get("label") or ""), *artist_params]
            async with db.execute(
                f"""
                SELECT {album_track_expr}
                FROM play_history
                WHERE {src_sql} AND {album_sql} AND ({predicate})
                """,
                [*src_params, *album_params, *params],
            ) as cursor:
                unique_tracks = int((await cursor.fetchone())[0] or 0)
            breadth[key] = (unique_tracks, 1)
        return breadth

    # dimension == "client"
    client_labels = [str(metadata[key].get("label") or "") for key in scatter_keys]
    if len(scatter_keys) < all_entity_count:
        placeholders = ",".join("?" for _ in client_labels)
        client_filter = f"AND COALESCE(NULLIF(client_name, ''), '') IN ({placeholders})"
        client_params: list = list(client_labels)
    else:
        client_filter = ""
        client_params = []
    async with db.execute(
        f"""
        SELECT
            COALESCE(NULLIF(client_name, ''), '') AS client_key,
            {track_expr} AS unique_tracks,
            {album_expr} AS unique_albums
        FROM play_history
        WHERE ({predicate}) {client_filter}
        GROUP BY client_key
        """,
        [LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, *params, *client_params],
    ) as cursor:
        for row in await cursor.fetchall():
            label = str(row[0] or "")
            entity_key = f"client:{label}" if label else "client:__unknown__"
            breadth[entity_key] = (int(row[1] or 0), int(row[2] or 0))
    return breadth


def _series_meta(metadata: dict[str, dict], key: str) -> dict:
    if key == OTHER_KEY:
        return {
            "key": OTHER_KEY,
            "label": "",
            "artist": None,
            "entity_id": None,
            "source_id": None,
            "source_name": None,
        }
    return dict(metadata[key])


async def get_data_relations(
    scope: StatsScope,
    dimension: RelationDimension,
    *,
    db_path: str | None = None,
) -> dict:
    """Return chart-ready relationships for one dimension and stats scope."""
    if dimension not in RELATION_DIMENSIONS:
        raise ValueError("dimension must be one of: artist, album, client")

    path = _path(db_path)
    tz = resolve_timezone(scope.timezone_name)
    current_pred, current_params = scope_predicate(scope)
    previous_pred, previous_params = scope_predicate(scope, previous=True)

    async with connect_db(path) as db:
        (
            current_totals,
            current_meta,
            current_rows,
            duration_rows,
            reported_duration_rows,
            observed_start,
            observed_end,
            precomputed_client_breadth,
        ) = await _scan_totals(
            db,
            current_pred,
            current_params,
            dimension,
            tz=tz,
            artist_mode=scope.artist_mode,
            include_client_breadth=(dimension == "client"),
        )

        comparison_available = bool(
            scope.days > 0
            or (scope.start_date is not None and scope.end_date is not None)
        )
        previous_totals: dict[str, dict] = {}
        previous_meta: dict[str, dict] = {}
        if comparison_available:
            previous_totals, previous_meta, *_ = await _scan_totals(
                db,
                previous_pred,
                previous_params,
                dimension,
                artist_mode=scope.artist_mode,
            )

        requested_start, requested_end = _local_date_range(
            scope.days,
            tz,
            scope.start_date,
            scope.end_date,
        )
        range_start = requested_start or observed_start
        range_end = requested_end or observed_end
        grain = _select_grain(range_start, range_end)
        buckets = _bucket_range(range_start, range_end, grain)

        ordered_current = _ordered_keys(current_totals, current_meta, scope.metric)
        trend_keys = ordered_current[:TREND_LIMIT]
        matrix_keys = ordered_current[:MATRIX_LIMIT]
        scatter_keys = ordered_current[:SCATTER_LIMIT]
        trend_values: dict[tuple[str, str], dict] = {}
        daypart_values: dict[tuple[str, str], dict] = {}
        entity_col_values: dict[tuple[str, str], dict] = {}
        col_totals: dict[str, dict] = {}
        scatter_breadth: dict[str, tuple[int, int]] = {}
        if current_totals:
            shape_bucket_seconds = (
                21600
                if getattr(tz, "key", None) == "UTC"
                else whole_hour_bucket_seconds(tz, range_start, range_end)
            )
            (
                trend_values,
                daypart_values,
                entity_col_values,
                col_totals,
            ) = await _scan_shapes(
                db,
                current_pred,
                current_params,
                dimension,
                tz=tz,
                grain=grain,
                bucket_seconds=shape_bucket_seconds,
                trend_keys=set(trend_keys),
                matrix_keys=set(matrix_keys),
                scatter_keys=set(scatter_keys),
                metadata=current_meta,
                artist_mode=scope.artist_mode,
            )
            if dimension == "client" and precomputed_client_breadth:
                scatter_breadth = precomputed_client_breadth
            else:
                scatter_breadth = await _scan_scatter_breadth(
                    db,
                    current_pred,
                    current_params,
                    dimension,
                    scope=scope,
                    scatter_keys=scatter_keys,
                    metadata=current_meta,
                    all_entity_count=len(current_totals),
                )

    visible_trend_keys = list(trend_keys)
    if len(current_totals) > len(trend_keys):
        visible_trend_keys.append(OTHER_KEY)
    trend = []
    for key in visible_trend_keys:
        series = _series_meta(current_meta, key)
        series["points"] = [
            {
                "bucket": bucket,
                **trend_values.get((bucket, key), _empty_values()),
            }
            for bucket in buckets
        ]
        trend.append(series)

    matrix = []
    for key in matrix_keys:
        row = _series_meta(current_meta, key)
        row["points"] = [
            {
                "daypart": daypart,
                **daypart_values.get((key, daypart), _empty_values()),
            }
            for daypart in DAYPARTS
        ]
        matrix.append(row)

    scatter = []
    for key in scatter_keys:
        item = _series_meta(current_meta, key)
        totals = current_totals[key]
        play_count = int(totals.get("play_count", 0) or 0)
        total_listen_sec = int(totals.get("total_listen_sec", 0) or 0)
        unique_tracks, unique_albums = scatter_breadth.get(key, (0, 0))
        dominant_daypart = max(
            DAYPARTS,
            key=lambda dp: (
                _metric_value(daypart_values.get((key, dp), _empty_values()), scope.metric),
                int(daypart_values.get((key, dp), _empty_values()).get("play_count", 0) or 0),
                -DAYPARTS.index(dp),
            ),
        )
        item.update({
            "play_count": play_count,
            "total_listen_sec": total_listen_sec,
            "unique_tracks": unique_tracks,
            "unique_albums": unique_albums,
            "replay_intensity": round(play_count / max(1, unique_tracks), 2),
            "dominant_daypart": dominant_daypart,
        })
        scatter.append(item)

    if dimension == "client":
        client_matrix_mode = "pipeline"
        if not matrix_keys:
            client_columns: list[str] = []
        else:
            client_columns = ["Direct Play", "Transcoded"]
            if int(col_totals.get("Unknown", {}).get("play_count", 0) or 0) > 0:
                client_columns.append("Unknown")
    else:
        client_matrix_mode = "client"
        client_columns = sorted(
            col_totals,
            key=lambda col: (
                -_metric_value(col_totals[col], scope.metric),
                -int(col_totals[col].get("play_count", 0) or 0),
                col == "",
                col.casefold(),
                col,
            ),
        )[:CLIENT_MATRIX_LIMIT]
    client_matrix_rows = []
    for key in matrix_keys:
        row = _series_meta(current_meta, key)
        row["points"] = [
            {
                "client_name": col,
                **entity_col_values.get((key, col), _empty_values()),
            }
            for col in client_columns
        ]
        client_matrix_rows.append(row)
    client_matrix = {
        "mode": client_matrix_mode,
        "clients": client_columns,
        "rows": client_matrix_rows,
    }

    comparison = []
    if comparison_available:
        combined_meta = {**previous_meta, **current_meta}
        combined_totals = {
            key: {
                "play_count": int(current_totals.get(key, {}).get("play_count", 0) or 0)
                + int(previous_totals.get(key, {}).get("play_count", 0) or 0),
                "total_listen_sec": int(
                    current_totals.get(key, {}).get("total_listen_sec", 0) or 0
                ) + int(previous_totals.get(key, {}).get("total_listen_sec", 0) or 0),
            }
            for key in current_totals.keys() | previous_totals.keys()
        }
        comparison_keys = _ordered_keys(
            combined_totals,
            combined_meta,
            scope.metric,
        )[:COMPARISON_LIMIT]
        for key in comparison_keys:
            item = _series_meta(combined_meta, key)
            item.update({
                "current_play_count": int(
                    current_totals.get(key, {}).get("play_count", 0) or 0
                ),
                "previous_play_count": int(
                    previous_totals.get(key, {}).get("play_count", 0) or 0
                ),
                "current_total_listen_sec": int(
                    current_totals.get(key, {}).get("total_listen_sec", 0) or 0
                ),
                "previous_total_listen_sec": int(
                    previous_totals.get(key, {}).get("total_listen_sec", 0) or 0
                ),
            })
            comparison.append(item)

    coverage = round(duration_rows * 100 / current_rows, 1) if current_rows else 0.0
    reported = (
        round(reported_duration_rows * 100 / current_rows, 1)
        if current_rows
        else 0.0
    )
    return {
        "dimension": dimension,
        "metric": scope.metric,
        "grain": grain,
        "comparison_available": comparison_available,
        "duration_coverage_pct": coverage,
        "reported_duration_pct": reported,
        "trend": trend,
        "matrix": matrix,
        "comparison": comparison,
        "scatter": scatter,
        "client_matrix": client_matrix,
    }
