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


def _source_match_sql(source_id: str) -> tuple[str, list]:
    if source_id == LEGACY_SOURCE_ID:
        return "(source_id = ? OR source_id IS NULL)", [LEGACY_SOURCE_ID]
    return "source_id = ?", [source_id]


async def _source_seek_clause(
    db: aiosqlite.Connection,
    source_id: str | None,
) -> tuple[str, list]:
    """Return a leading ``source_id IN (...) AND `` predicate to enable index seeks."""
    if source_id is not None:
        return "", []
    async with db.execute("SELECT DISTINCT source_id FROM play_history") as cursor:
        rows = await cursor.fetchall()
    if not rows or any(row[0] is None for row in rows):
        return "", []
    source_ids = [row[0] for row in rows]
    placeholders = ",".join("?" for _ in source_ids)
    return f"source_id IN ({placeholders}) AND ", source_ids


_ALBUM_UNIQUE_TRACKS_SQL = """
    COUNT(DISTINCT CASE
        WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
        ELSE 'legacy:' || COALESCE(title, '') || char(31) || COALESCE(artist, '')
    END)
"""

_ARTIST_UNIQUE_TRACKS_SQL = """
    COUNT(DISTINCT (
        COALESCE(source_id, ?) || char(31) ||
        CASE
            WHEN track_id IS NOT NULL AND track_id != '' THEN 'id:' || track_id
            ELSE 'legacy:' || COALESCE(title, '') || char(31)
                 || COALESCE(artist, '') || char(31) || COALESCE(album, '')
        END
    ))
"""


def _artist_provenance_expr(id_column: str) -> str:
    """Single-row provenance tuple ensuring artist_id/album_id and source_id match."""
    return f"""
        CASE
            WHEN NULLIF({id_column}, '') IS NOT NULL
                THEN '2' || char(31) || {id_column} || char(31) || COALESCE(NULLIF(source_id, ''), ?)
            WHEN NULLIF(album_id, '') IS NOT NULL
                THEN '1' || char(31) || album_id || char(31) || COALESCE(NULLIF(source_id, ''), ?)
            ELSE '0' || char(31) || '' || char(31) || COALESCE(NULLIF(source_id, ''), ?)
        END
    """


def _artist_provenance_sql(id_column: str) -> str:
    return f"MAX({_artist_provenance_expr(id_column)})"


def _unpack_artist_provenance(
    packed: str | None,
) -> tuple[str | None, str | None, str | None]:
    if not packed:
        return None, None, None
    parts = packed.split("\x1f", 2)
    if len(parts) != 3:
        return None, None, None
    tier, art_id, src_id = parts
    source_id = src_id or LEGACY_SOURCE_ID
    if tier == "2" and art_id:
        return art_id, art_id, source_id
    if tier == "1" and art_id:
        return None, art_id, source_id
    return None, None, source_id


def _album_match_sql(
    album_id_key: str,
    album_key: str,
    artist_key: str,
) -> tuple[str, list]:
    if album_id_key:
        return "album_id = ? AND album IS NOT NULL AND album != ''", [album_id_key]
    if artist_key == "":
        artist_sql = "(artist IS NULL OR artist = '')"
        artist_params: list = []
    else:
        artist_sql = "artist = ?"
        artist_params = [artist_key]
    return (
        f"(album_id IS NULL OR album_id = '') AND album = ? AND {artist_sql}",
        [album_key, *artist_params],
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
        if metric == "plays" and username is None and 0 < limit <= 100:
            async with db.execute(
                f"""
                WITH raw_albums AS MATERIALIZED (
                    SELECT
                        source_id,
                        album_id,
                        album,
                        artist,
                        COUNT(*) AS play_count,
                        MAX(played_at_epoch) AS latest_played_at_epoch
                    FROM play_history INDEXED BY idx_play_history_source_album_id_epoch
                    WHERE album IS NOT NULL AND album != '' AND ({pred})
                    GROUP BY source_id, album_id, album, artist
                ), aggregated AS (
                    SELECT
                        COALESCE(source_id, ?) AS normalized_source_id,
                        COALESCE(album_id, '') AS album_id_key,
                        CASE
                            WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                            ELSE album
                        END AS album_key,
                        CASE
                            WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                            ELSE COALESCE(artist, '')
                        END AS artist_key,
                        SUM(play_count) AS play_count,
                        MAX(latest_played_at_epoch) AS latest_played_at_epoch
                    FROM raw_albums
                    GROUP BY normalized_source_id, album_id_key, album_key, artist_key
                ), cutoff AS (
                    SELECT MIN(val) AS min_val, COUNT(*) AS cnt
                    FROM (
                        SELECT play_count AS val
                        FROM aggregated
                        ORDER BY val DESC
                        LIMIT ?
                    )
                ), candidates AS (
                    SELECT aggregated.*
                    FROM aggregated
                    CROSS JOIN cutoff
                    WHERE cutoff.cnt < ? OR aggregated.play_count >= cutoff.min_val
                ), latest AS (
                    SELECT candidates.*, MAX(ph.id) AS latest_id
                    FROM candidates
                    JOIN play_history ph
                      ON ph.played_at_epoch IS candidates.latest_played_at_epoch
                     AND COALESCE(ph.source_id, ?) = candidates.normalized_source_id
                     AND COALESCE(ph.album_id, '') = candidates.album_id_key
                     AND CASE
                           WHEN ph.album_id IS NOT NULL AND ph.album_id != '' THEN ''
                           ELSE ph.album
                         END = candidates.album_key
                     AND CASE
                           WHEN ph.album_id IS NOT NULL AND ph.album_id != '' THEN ''
                           ELSE COALESCE(ph.artist, '')
                         END = candidates.artist_key
                     AND ph.album IS NOT NULL AND ph.album != ''
                    GROUP BY candidates.normalized_source_id,
                             candidates.album_id_key,
                             candidates.album_key,
                             candidates.artist_key
                )
                SELECT
                    ph.album,
                    ph.artist,
                    NULLIF(ph.album_id, '') AS album_id,
                    latest.normalized_source_id AS source_id,
                    latest.album_id_key,
                    latest.album_key,
                    latest.artist_key,
                    latest.play_count AS count
                FROM latest
                JOIN play_history ph ON ph.id = latest.latest_id
                ORDER BY count DESC, album ASC, artist ASC, source_id ASC
                LIMIT ?
                """,
                [*params, LEGACY_SOURCE_ID, limit, limit, LEGACY_SOURCE_ID, limit],
            ) as cursor:
                winners = await cursor.fetchall()
            out = []
            for row in winners:
                src_sql, src_params = _source_match_sql(row["source_id"])
                album_sql, album_params = _album_match_sql(
                    row["album_id_key"],
                    row["album_key"],
                    row["artist_key"],
                )
                async with db.execute(
                    f"""
                    SELECT
                        COALESCE(SUM(listen_duration_sec), 0),
                        {_ALBUM_UNIQUE_TRACKS_SQL}
                    FROM play_history
                    WHERE {src_sql} AND {album_sql} AND ({pred})
                    """,
                    [*src_params, *album_params, *params],
                ) as cursor:
                    detail_row = await cursor.fetchone()
                total_listen_sec = int(detail_row[0] or 0)
                unique_tracks = int(detail_row[1] or 0)
                count = int(row["count"] or 0)
                out.append({
                    "album": row["album"],
                    "artist": row["artist"],
                    "album_id": row["album_id"],
                    "source_id": row["source_id"],
                    "count": count,
                    "total_listen_sec": total_listen_sec,
                    "value": count,
                    "unique_tracks": unique_tracks,
                })
            return out

        async with db.execute(
            f"""
            WITH aggregated AS (
                SELECT
                    COALESCE(source_id, ?) AS normalized_source_id,
                    COALESCE(album_id, '') AS album_id_key,
                    CASE
                        WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                        ELSE album
                    END AS album_key,
                    CASE
                        WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                        ELSE COALESCE(artist, '')
                    END AS artist_key,
                    COUNT(*) AS play_count,
                    COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                    MAX(played_at_epoch) AS latest_played_at_epoch
                FROM play_history
                WHERE album IS NOT NULL AND album != '' AND ({pred})
                GROUP BY normalized_source_id, album_id_key, album_key, artist_key
            ), cutoff AS (
                SELECT MIN(val) AS min_val, COUNT(*) AS cnt
                FROM (
                    SELECT {value_column} AS val
                    FROM aggregated
                    ORDER BY val DESC
                    LIMIT ?
                )
            ), candidates AS (
                SELECT aggregated.*
                FROM aggregated
                CROSS JOIN cutoff
                WHERE cutoff.cnt < ? OR aggregated.{value_column} >= cutoff.min_val
            ), latest AS (
                SELECT candidates.*, MAX(ph.id) AS latest_id
                FROM candidates
                JOIN play_history ph
                  ON ph.played_at_epoch IS candidates.latest_played_at_epoch
                 AND COALESCE(ph.source_id, ?) = candidates.normalized_source_id
                 AND COALESCE(ph.album_id, '') = candidates.album_id_key
                 AND CASE
                       WHEN ph.album_id IS NOT NULL AND ph.album_id != '' THEN ''
                       ELSE ph.album
                     END = candidates.album_key
                 AND CASE
                       WHEN ph.album_id IS NOT NULL AND ph.album_id != '' THEN ''
                       ELSE COALESCE(ph.artist, '')
                     END = candidates.artist_key
                 AND ph.album IS NOT NULL AND ph.album != ''
                 AND ({latest_user_pred})
                GROUP BY candidates.normalized_source_id,
                         candidates.album_id_key,
                         candidates.album_key,
                         candidates.artist_key
            )
            SELECT
                ph.album,
                ph.artist,
                NULLIF(ph.album_id, '') AS album_id,
                latest.normalized_source_id AS source_id,
                latest.album_id_key,
                latest.album_key,
                latest.artist_key,
                latest.play_count AS count,
                latest.total_listen_sec,
                latest.{value_column} AS value
            FROM latest
            JOIN play_history ph ON ph.id = latest.latest_id
            ORDER BY value DESC, album ASC, artist ASC, source_id ASC
            LIMIT ?
            """,
            [LEGACY_SOURCE_ID, *params, limit, limit, LEGACY_SOURCE_ID, *latest_user_params, limit],
        ) as cursor:
            rows = await cursor.fetchall()
        out = []
        for row in rows:
            src_sql, src_params = _source_match_sql(row["source_id"])
            album_sql, album_params = _album_match_sql(
                row["album_id_key"],
                row["album_key"],
                row["artist_key"],
            )
            async with db.execute(
                f"""
                SELECT {_ALBUM_UNIQUE_TRACKS_SQL}
                FROM play_history
                WHERE {src_sql} AND {album_sql} AND ({pred})
                """,
                [*src_params, *album_params, *params],
            ) as cursor:
                unique_tracks = int((await cursor.fetchone())[0] or 0)
            out.append({
                "album": row["album"],
                "artist": row["artist"],
                "album_id": row["album_id"],
                "source_id": row["source_id"],
                "count": int(row["count"] or 0),
                "total_listen_sec": int(row["total_listen_sec"] or 0),
                "value": int(row["value"] or 0),
                "unique_tracks": unique_tracks,
            })
        return out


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
    *,
    _out_meta: dict | None = None,
    _prefer_table_scan: bool = False,
):
    """Return tracks ranked by plays or listen time for the selected window."""
    if metric not in ("plays", "listen_time"):
        raise ValueError(f"unknown ranking metric: {metric!r}")

    value_column = "play_count" if metric == "plays" else "total_listen_sec"
    secondary_column = "total_listen_sec" if metric == "plays" else "play_count"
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
            SELECT 1 FROM play_history
            WHERE ({pred}) AND (track_id IS NULL OR track_id = '')
            LIMIT 1
            """,
            params,
        ) as cursor:
            has_legacy_tracks = await cursor.fetchone() is not None

        if not has_legacy_tracks:
            total_unique_col = (
                ", (SELECT COUNT(*) FROM aggregated) AS total_unique_tracks"
                if _out_meta is not None
                else ""
            )
            scan_hint = (
                " NOT INDEXED"
                if _prefer_table_scan and source_id is None and username is None
                else ""
            )
            async with db.execute(
                f"""
                WITH aggregated AS (
                    SELECT
                        COALESCE(source_id, ?) AS normalized_source_id,
                        track_id AS track_id_key,
                        COUNT(*) AS play_count,
                        COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                        MAX(played_at_epoch) AS latest_played_at_epoch
                    FROM play_history{scan_hint}
                    WHERE track_id IS NOT NULL AND track_id != '' AND ({pred})
                    GROUP BY normalized_source_id, track_id_key
                ), cutoff AS (
                    SELECT
                        {value_column} AS min_primary,
                        {secondary_column} AS min_secondary,
                        COUNT(*) OVER () AS cnt
                    FROM (
                        SELECT {value_column}, {secondary_column}
                        FROM aggregated
                        ORDER BY {value_column} DESC, {secondary_column} DESC
                        LIMIT ?
                    )
                    ORDER BY {value_column} ASC, {secondary_column} ASC
                    LIMIT 1
                ), candidates AS (
                    SELECT a.*
                    FROM aggregated a
                    LEFT JOIN cutoff c ON 1=1
                    WHERE (c.cnt IS NOT NULL AND c.cnt < ?)
                       OR a.{value_column} > c.min_primary
                       OR (
                           a.{value_column} = c.min_primary
                           AND a.{secondary_column} >= c.min_secondary
                       )
                ), latest AS (
                    SELECT c.*, MAX(ph.id) AS latest_id
                    FROM candidates c
                    JOIN play_history ph
                      ON ph.played_at_epoch IS c.latest_played_at_epoch
                     AND COALESCE(ph.source_id, ?) = c.normalized_source_id
                     AND ph.track_id = c.track_id_key
                     AND ({latest_user_pred})
                    GROUP BY c.normalized_source_id, c.track_id_key
                )
                SELECT
                    NULLIF(ph.track_id, '') AS track_id,
                    COALESCE(NULLIF(ph.title, ''), NULLIF(ph.track_id, ''), '-') AS title,
                    ph.artist,
                    NULLIF(ph.artist_id, '') AS artist_id,
                    ph.album,
                    NULLIF(ph.album_id, '') AS album_id,
                    latest.normalized_source_id AS source_id,
                    COALESCE(s.display_name, NULLIF(ph.source_name, ''), ?) AS source_name,
                    latest.play_count AS count,
                    latest.total_listen_sec,
                    latest.{value_column} AS value
                    {total_unique_col}
                FROM latest
                JOIN play_history ph ON ph.id = latest.latest_id
                LEFT JOIN servers s ON s.id = latest.normalized_source_id
                ORDER BY {order_by}
                LIMIT ?
                """,
                [
                    LEGACY_SOURCE_ID,
                    *params,
                    limit,
                    limit,
                    LEGACY_SOURCE_ID,
                    *latest_user_params,
                    LEGACY_SOURCE_NAME,
                    limit,
                ],
            ) as cursor:
                rows = await cursor.fetchall()
            if _out_meta is not None:
                _out_meta["unique_tracks"] = (
                    int(rows[0]["total_unique_tracks"] or 0) if rows else 0
                )
            out = []
            for row in rows:
                album_id = row["album_id"]
                if album_id is None:
                    src_sql, src_params = _source_match_sql(row["source_id"])
                    async with db.execute(
                        f"""
                        SELECT MAX(NULLIF(album_id, ''))
                        FROM play_history
                        WHERE {src_sql} AND track_id = ? AND ({pred})
                        """,
                        [*src_params, row["track_id"], *params],
                    ) as cursor:
                        album_id = (await cursor.fetchone())[0]
                out.append({
                    "track_id": row["track_id"],
                    "title": row["title"],
                    "artist": row["artist"],
                    "artist_id": row["artist_id"],
                    "album": row["album"],
                    "album_id": album_id,
                    "cover_art_id": album_id,
                    "source_id": row["source_id"],
                    "source_name": row["source_name"],
                    "count": int(row["count"] or 0),
                    "total_listen_sec": int(row["total_listen_sec"] or 0),
                    "value": int(row["value"] or 0),
                })
            return out

        async with db.execute(
            f"""
            WITH aggregated AS (
                SELECT
                    COALESCE(source_id, ?) AS normalized_source_id,
                    COALESCE(track_id, '') AS track_id_key,
                    CASE
                        WHEN track_id IS NOT NULL AND track_id != '' THEN ''
                        ELSE COALESCE(title, '')
                    END AS title_key,
                    CASE
                        WHEN track_id IS NOT NULL AND track_id != '' THEN ''
                        ELSE COALESCE(artist, '')
                    END AS artist_key,
                    CASE
                        WHEN track_id IS NOT NULL AND track_id != '' THEN ''
                        ELSE COALESCE(album, '')
                    END AS album_key,
                    COUNT(*) AS play_count,
                    COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                    MAX(played_at_epoch) AS latest_played_at_epoch,
                    MAX(NULLIF(album_id, '')) AS fallback_album_id
                FROM play_history
                WHERE (NULLIF(track_id, '') IS NOT NULL OR NULLIF(title, '') IS NOT NULL)
                  AND ({pred})
                GROUP BY normalized_source_id, track_id_key, title_key, artist_key, album_key
            ), cutoff AS (
                SELECT
                    {value_column} AS min_primary,
                    {secondary_column} AS min_secondary,
                    COUNT(*) OVER () AS cnt
                FROM (
                    SELECT {value_column}, {secondary_column}
                    FROM aggregated
                    ORDER BY {value_column} DESC, {secondary_column} DESC
                    LIMIT ?
                )
                ORDER BY {value_column} ASC, {secondary_column} ASC
                LIMIT 1
            ), candidates AS (
                SELECT a.*
                FROM aggregated a
                LEFT JOIN cutoff c ON 1=1
                WHERE (c.cnt IS NOT NULL AND c.cnt < ?)
                   OR a.{value_column} > c.min_primary
                   OR (
                       a.{value_column} = c.min_primary
                       AND a.{secondary_column} >= c.min_secondary
                   )
            ), latest AS (
                SELECT c.*, MAX(ph.id) AS latest_id
                FROM candidates c
                JOIN play_history ph
                  ON ph.played_at_epoch IS c.latest_played_at_epoch
                 AND COALESCE(ph.source_id, ?) = c.normalized_source_id
                 AND COALESCE(ph.track_id, '') = c.track_id_key
                 AND CASE
                       WHEN ph.track_id IS NOT NULL AND ph.track_id != '' THEN ''
                       ELSE COALESCE(ph.title, '')
                     END = c.title_key
                 AND CASE
                       WHEN ph.track_id IS NOT NULL AND ph.track_id != '' THEN ''
                       ELSE COALESCE(ph.artist, '')
                     END = c.artist_key
                 AND CASE
                       WHEN ph.track_id IS NOT NULL AND ph.track_id != '' THEN ''
                       ELSE COALESCE(ph.album, '')
                     END = c.album_key
                 AND ({latest_user_pred})
                GROUP BY c.normalized_source_id,
                         c.track_id_key,
                         c.title_key,
                         c.artist_key,
                         c.album_key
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
                limit,
                limit,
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

    # Pack coherent (tier, art_id, source_id) from one row before MAX() so
    # artist_id/album_id and source_id never come from different servers.
    if entity_id_column:
        prov_expr = f"{_artist_provenance_sql(id_column)} AS artwork_provenance, "
        prov_params = [LEGACY_SOURCE_ID, LEGACY_SOURCE_ID, LEGACY_SOURCE_ID]
    else:
        prov_expr = ""
        prov_params = []

    path = _path(db_path)
    pred, params = _window_predicate(days, timezone_name, start_date, end_date)
    pred, params = _source_predicate(pred, params, source_id)
    pred, params = _username_predicate(pred, params, username)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        if (
            entity_column == "artist"
            and artist_mode == "combined"
            and metric == "plays"
            and username is None
            and 0 < limit <= 100
        ):
            async with db.execute(
                f"""
                WITH raw_artists AS MATERIALIZED (
                    SELECT source_id, artist, COUNT(*) AS raw_count
                    FROM play_history INDEXED BY idx_play_history_source_artist_epoch
                    WHERE artist IS NOT NULL AND artist != '' AND ({pred})
                    GROUP BY source_id, artist
                )
                SELECT artist AS name, SUM(raw_count) AS count
                FROM raw_artists
                GROUP BY artist
                ORDER BY count DESC, artist ASC
                LIMIT ?
                """,
                [*params, limit],
            ) as cursor:
                winners = await cursor.fetchall()
            if not winners:
                return []
            names = [row["name"] for row in winners]
            placeholders = ",".join("?" for _ in names)
            seek_sql, seek_params = await _source_seek_clause(db, source_id)
            async with db.execute(
                f"""
                SELECT
                    artist AS name,
                    {prov_expr}
                    COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                    {_ARTIST_UNIQUE_TRACKS_SQL} AS unique_tracks
                FROM play_history
                WHERE {seek_sql}artist IN ({placeholders}) AND ({pred})
                GROUP BY artist
                """,
                [*prov_params, LEGACY_SOURCE_ID, *seek_params, *names, *params],
            ) as cursor:
                details = {row["name"]: row for row in await cursor.fetchall()}
            out = []
            for row in winners:
                name = row["name"]
                detail = details.get(name)
                count = int(row["count"] or 0)
                entry = {
                    entity_column: name,
                    "count": count,
                    "total_listen_sec": int(detail["total_listen_sec"] or 0) if detail else 0,
                    "value": count,
                    "unique_tracks": int(detail["unique_tracks"] or 0) if detail else 0,
                }
                if entity_id_column:
                    art_id, cover_id, resolved_src = _unpack_artist_provenance(
                        detail["artwork_provenance"] if detail else None
                    )
                    entry[entity_id_column] = art_id
                    entry["cover_art_id"] = cover_id
                    entry["source_id"] = resolved_src
                out.append(entry)
            return out

        async with db.execute(
            f"""
            SELECT
                {name_column} AS name,
                {prov_expr}
                COUNT(*) AS count,
                COALESCE(SUM(listen_duration_sec), 0) AS total_listen_sec,
                {value_expr} AS value
            FROM {source}
            WHERE {name_column} IS NOT NULL AND {name_column} != "" AND ({pred})
            GROUP BY {name_column}
            ORDER BY value DESC, {name_column} ASC
            LIMIT ?
            """,
            [*prov_params, *params, limit],
        ) as cursor:
            rows = await cursor.fetchall()

        unique_track_map: dict[str, int] = {}
        if rows and entity_column == "artist":
            names = [row["name"] for row in rows]
            placeholders = ",".join("?" for _ in names)
            if artist_mode == "combined":
                seek_sql, seek_params = (
                    await _source_seek_clause(db, source_id)
                    if username is None
                    else ("", [])
                )
                async with db.execute(
                    f"""
                    SELECT
                        artist AS name,
                        {_ARTIST_UNIQUE_TRACKS_SQL} AS unique_tracks
                    FROM play_history
                    WHERE {seek_sql}artist IN ({placeholders}) AND ({pred})
                    GROUP BY artist
                    """,
                    [LEGACY_SOURCE_ID, *seek_params, *names, *params],
                ) as cursor:
                    unique_track_map = {
                        r["name"]: int(r["unique_tracks"] or 0)
                        for r in await cursor.fetchall()
                    }
            else:
                async with db.execute(
                    f"""
                    SELECT
                        {name_column} AS name,
                        {_ARTIST_UNIQUE_TRACKS_SQL} AS unique_tracks
                    FROM {source}
                    WHERE {name_column} IN ({placeholders}) AND ({pred})
                    GROUP BY {name_column}
                    """,
                    [LEGACY_SOURCE_ID, *names, *params],
                ) as cursor:
                    unique_track_map = {
                        r["name"]: int(r["unique_tracks"] or 0)
                        for r in await cursor.fetchall()
                    }

    out = []
    for row in rows:
        entry = {
            entity_column: row["name"],
            "count": int(row["count"] or 0),
            "total_listen_sec": int(row["total_listen_sec"] or 0),
            "value": int(row["value"] or 0),
        }
        if entity_column == "artist":
            entry["unique_tracks"] = unique_track_map.get(row["name"], 0)
        if entity_id_column:
            art_id, cover_id, resolved_src = _unpack_artist_provenance(
                row["artwork_provenance"]
            )
            entry[f"{entity_id_column}"] = art_id
            entry["cover_art_id"] = cover_id
            entry["source_id"] = resolved_src
        out.append(entry)
    return out
