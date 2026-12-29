"""Artist, album, and track ranking statistics."""

from datetime import date

import aiosqlite

from src.artist_credits import artist_query_source
from src.schema import LEGACY_SOURCE_ID, LEGACY_SOURCE_NAME
from src.sqlite import connect_db
from src.stats_query_common import database_path as _path
from src.windows import (
    TIMEZONE_DEFAULT,
    _source_predicate,
    _username_predicate,
    _window_predicate,
)


async def get_top_artists(
    limit: int = 10,
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    metric: str = "plays",
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
    artist_mode: str = "combined",
):
    """Return artists ranked by plays or listen time for the selected window.

    ``value`` contains the selected metric; ties sort by artist name. Metric
    values map to fixed SQL expressions and timezone bounds stay parameterized.
    """
    return await _get_top_entity(
        entity_column="artist",
        artist_mode=artist_mode,
        entity_id_column="artist_id",
        limit=limit,
        days=days,
        timezone_name=timezone_name,
        metric=metric,
        db_path=db_path,
        source_id=source_id,
        start_date=start_date,
        end_date=end_date,
        username=username,
    )


async def get_top_albums(
    limit: int = 10,
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    metric: str = "plays",
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
):
    """Return albums ranked by plays or listen time for the selected window."""
    if metric not in ("plays", "listen_time"):
        raise ValueError(f"unknown ranking metric: {metric!r}")

    value_column = "play_count" if metric == "plays" else "total_listen_sec"
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    # Resolve display metadata only after aggregation, using the epoch index.
    # The username constraint must also apply to equal-time metadata candidates.
    latest_user_pred, latest_user_params = _username_predicate(
        "1=1", [], username, column="ph.username",
    )
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            WITH aggregated AS (
                SELECT
                    COALESCE(source_id, ?) AS normalized_source_id,
                    CASE
                        WHEN NULLIF(album_id, '') IS NOT NULL
                            THEN 'id:' || album_id
                        ELSE 'legacy:' || album || char(31) || COALESCE(artist, '')
                    END AS album_key,
                    COUNT(*) AS play_count,
                    COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                    MAX(played_at_epoch) AS latest_played_at_epoch
                FROM play_history
                WHERE album IS NOT NULL AND album != '' AND ({pred})
                GROUP BY normalized_source_id, album_key
            ), latest AS (
                SELECT aggregated.*, MAX(ph.id) AS latest_id
                FROM aggregated
                JOIN play_history ph
                  ON ph.played_at_epoch IS aggregated.latest_played_at_epoch
                 AND COALESCE(ph.source_id, ?) = aggregated.normalized_source_id
                 AND CASE
                       WHEN NULLIF(ph.album_id, '') IS NOT NULL
                           THEN 'id:' || ph.album_id
                       ELSE 'legacy:' || ph.album || char(31) || COALESCE(ph.artist, '')
                     END = aggregated.album_key
                 AND ph.album IS NOT NULL AND ph.album != ''
                 AND ({latest_user_pred})
                GROUP BY aggregated.normalized_source_id, aggregated.album_key
            )
            SELECT
                ph.album,
                ph.artist,
                NULLIF(ph.album_id, '') AS album_id,
                latest.normalized_source_id AS source_id,
                latest.play_count AS count,
                latest.total_listen_sec,
                latest.{value_column} AS value
            FROM latest
            JOIN play_history ph ON ph.id = latest.latest_id
            ORDER BY value DESC, album ASC, artist ASC, source_id ASC
            LIMIT ?
            """,
            [LEGACY_SOURCE_ID, *params, LEGACY_SOURCE_ID, *latest_user_params, limit],
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {
            "album": row["album"],
            "artist": row["artist"],
            "album_id": row["album_id"],
            "source_id": row["source_id"],
            "count": int(row["count"] or 0),
            "total_listen_sec": int(row["total_listen_sec"] or 0),
            "value": int(row["value"] or 0),
        }
        for row in rows
    ]


async def get_top_tracks(
    limit: int = 10,
    days: int = 0,
    timezone_name: str = TIMEZONE_DEFAULT,
    metric: str = "plays",
    db_path: str | None = None,
    source_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    username: str | None = None,
):
    """Return tracks ranked by plays or listen time for the selected window."""
    if metric not in ("plays", "listen_time"):
        raise ValueError(f"unknown ranking metric: {metric!r}")

    value_column = "play_count" if metric == "plays" else "total_listen_sec"
    order_by = (
        "count DESC, total_listen_sec DESC, title ASC, COALESCE(artist, '') ASC, "
        "source_id ASC, COALESCE(track_id, '') ASC"
        if metric == "plays"
        else "total_listen_sec DESC, count DESC, title ASC, COALESCE(artist, '') ASC, "
        "source_id ASC, COALESCE(track_id, '') ASC"
    )
    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    latest_user_pred, latest_user_params = _username_predicate(
        "1=1", [], username, column="ph.username",
    )
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            WITH aggregated AS (
                SELECT
                    COALESCE(source_id, ?) AS normalized_source_id,
                    CASE
                        WHEN NULLIF(track_id, '') IS NOT NULL
                            THEN 'id:' || track_id
                        ELSE 'legacy:' || COALESCE(title, '') || char(31)
                             || COALESCE(artist, '') || char(31)
                             || COALESCE(album, '')
                    END AS track_key,
                    COUNT(*) AS play_count,
                    COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                    MAX(played_at_epoch) AS latest_played_at_epoch,
                    MAX(NULLIF(album_id, '')) AS fallback_album_id
                FROM play_history
                WHERE (NULLIF(track_id, '') IS NOT NULL OR NULLIF(title, '') IS NOT NULL)
                  AND ({pred})
                GROUP BY normalized_source_id, track_key
            ), latest AS (
                SELECT aggregated.*, MAX(ph.id) AS latest_id
                FROM aggregated
                JOIN play_history ph
                  ON ph.played_at_epoch IS aggregated.latest_played_at_epoch
                 AND COALESCE(ph.source_id, ?) = aggregated.normalized_source_id
                 AND CASE
                       WHEN NULLIF(ph.track_id, '') IS NOT NULL
                           THEN 'id:' || ph.track_id
                       ELSE 'legacy:' || COALESCE(ph.title, '') || char(31)
                            || COALESCE(ph.artist, '') || char(31)
                            || COALESCE(ph.album, '')
                     END = aggregated.track_key
                 AND ({latest_user_pred})
                GROUP BY aggregated.normalized_source_id, aggregated.track_key
            )
            SELECT
                NULLIF(ph.track_id, '') AS track_id,
                COALESCE(NULLIF(ph.title, ''), NULLIF(ph.track_id, ''), '-') AS title,
                ph.artist,
                NULLIF(ph.artist_id, '') AS artist_id,
                ph.album,
                COALESCE(NULLIF(ph.album_id, ''), latest.fallback_album_id) AS album_id,
                latest.normalized_source_id AS source_id,
                COALESCE(s.display_name, NULLIF(ph.source_name, ''), ?) AS source_name,
                latest.play_count AS count,
                latest.total_listen_sec,
                latest.{value_column} AS value
            FROM latest
            JOIN play_history ph ON ph.id = latest.latest_id
            LEFT JOIN servers s ON s.id = latest.normalized_source_id
            ORDER BY {order_by}
            LIMIT ?
            """,
            [
                LEGACY_SOURCE_ID,
                *params,
                LEGACY_SOURCE_ID,
                *latest_user_params,
                LEGACY_SOURCE_NAME,
                limit,
            ],
        ) as cursor:
            rows = await cursor.fetchall()
    return [
        {
            "track_id": row["track_id"],
            "title": row["title"],
            "artist": row["artist"],
            "artist_id": row["artist_id"],
            "album": row["album"],
            "album_id": row["album_id"],
            "cover_art_id": row["album_id"],
            "source_id": row["source_id"],
            "source_name": row["source_name"],
            "count": int(row["count"] or 0),
            "total_listen_sec": int(row["total_listen_sec"] or 0),
            "value": int(row["value"] or 0),
        }
        for row in rows
    ]


async def _get_top_entity(
    entity_column: str,
    limit: int,
    days: int,
    timezone_name: str,
    metric: str,
    db_path: str | None,
    source_id: str | None,
    start_date: date | None,
    end_date: date | None,
    username: str | None = None,
    entity_id_column: str | None = None,
    artist_mode: str = "combined",
):
    if metric not in ("plays", "listen_time"):
        raise ValueError(f"unknown ranking metric: {metric!r}")

    source, name_column, id_column = artist_query_source(artist_mode)

    # SQLite cannot reuse a SELECT alias elsewhere in the same SELECT list.
    if metric == "plays":
        value_expr = "COUNT(*)"
    else:
        value_expr = "COALESCE(SUM(listen_duration_sec), 0)"

    # MAX over text picks one deterministic non-empty id per entity name;
    # NULLIF keeps blank identifiers from winning over real ones.
    if entity_id_column:
        id_expr = f"MAX(NULLIF({id_column}, '')) AS entity_id, "
    else:
        id_expr = ""

    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            f"""
            SELECT
                {name_column} AS name,
                {id_expr}
                COUNT(*) AS count,
                COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                {value_expr} AS value
            FROM {source}
            WHERE {name_column} IS NOT NULL AND {name_column} != "" AND ({pred})
            GROUP BY {name_column}
            ORDER BY value DESC, {name_column} ASC
            LIMIT ?
            """,
            [*params, limit],
        ) as cursor:
            rows = await cursor.fetchall()

    out = []
    for row in rows:
        entry = {
            entity_column: row["name"],
            "count": int(row["count"] or 0),
            "total_listen_sec": int(row["total_listen_sec"] or 0),
            "value": int(row["value"] or 0),
        }
        if entity_id_column:
            entry[f"{entity_id_column}"] = row["entity_id"]
        out.append(entry)
    return out
