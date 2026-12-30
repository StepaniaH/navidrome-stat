"""Descriptive review highlights, based only on locally recorded history."""

import aiosqlite

from src.artist_credits import artist_query_source
from src.schema import LEGACY_SOURCE_ID
from src.sqlite import connect_db


def _source_match_sql(source_id: str) -> tuple[str, list]:
    if source_id == LEGACY_SOURCE_ID:
        return "(source_id = ? OR source_id IS NULL)", [LEGACY_SOURCE_ID]
    return "source_id = ?", [source_id]


async def review_highlights(
    path,
    identity_pred,
    identity_params,
    window_params,
    previous_pred,
    previous_params,
    top_artists,
    artist_mode,
    *,
    metric: str = "plays",
):
    start, end = window_params
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT EXISTS("
            "SELECT 1 FROM play_history "
            "WHERE (track_id IS NULL OR track_id = '') LIMIT 1"
            ")"
        ) as cursor:
            has_idless_tracks = bool((await cursor.fetchone())[0])

        if has_idless_tracks:
            order_by = (
                "COALESCE(f.total_listen_sec, 0) DESC, f.count DESC, name, "
                "f.normalized_source_id, f.track_id_key, COALESCE(p.artist, ''), "
                "COALESCE(p.album, '')"
                if metric == "listen_time"
                else "f.count DESC, name, f.normalized_source_id, f.track_id_key, "
                "COALESCE(p.artist, ''), COALESCE(p.album, '')"
            )
            async with db.execute(
                f"""WITH first_tracks AS (
                    SELECT COALESCE(source_id, ?) AS normalized_source_id,
                           COALESCE(track_id, '') AS track_id_key,
                           CASE WHEN track_id IS NOT NULL AND track_id != '' THEN ''
                                ELSE COALESCE(title, '') END AS title_key,
                           CASE WHEN track_id IS NOT NULL AND track_id != '' THEN ''
                                ELSE COALESCE(artist, '') END AS artist_key,
                           CASE WHEN track_id IS NOT NULL AND track_id != '' THEN ''
                                ELSE COALESCE(album, '') END AS album_key,
                           MAX(id) AS representative_id,
                           COUNT(*) AS count,
                           SUM(listen_duration_sec) AS total_listen_sec
                    FROM play_history
                    WHERE ({identity_pred}) AND played_at_epoch < ?
                      AND (NULLIF(track_id, '') IS NOT NULL OR NULLIF(title, '') IS NOT NULL)
                    GROUP BY normalized_source_id, track_id_key, title_key, artist_key, album_key
                    HAVING MIN(played_at_epoch) >= ?
                ) SELECT f.normalized_source_id AS source_id,
                         NULLIF(f.track_id_key, '') AS track_id,
                         f.count,
                         f.total_listen_sec,
                         COALESCE(NULLIF(p.title, ''), NULLIF(p.track_id, ''), '-') AS name,
                         p.artist,
                         p.album,
                         p.album_id,
                         COUNT(*) OVER () AS all_count
                  FROM first_tracks f JOIN play_history p ON p.id = f.representative_id
                  ORDER BY {order_by} LIMIT 10""",
                [LEGACY_SOURCE_ID, *identity_params, end, start],
            ) as cursor:
                new_tracks = [dict(row) for row in await cursor.fetchall()]
        elif metric == "listen_time":
            async with db.execute(
                f"""WITH raw_tracks AS MATERIALIZED (
                    SELECT source_id, track_id,
                           MAX(id) AS representative_id,
                           COUNT(*) AS count,
                           SUM(listen_duration_sec) AS total_listen_sec,
                           MIN(played_at_epoch) AS min_epoch
                    FROM play_history
                    WHERE ({identity_pred}) AND played_at_epoch < ?
                      AND track_id IS NOT NULL AND track_id != ''
                    GROUP BY source_id, track_id
                ), first_tracks AS (
                    SELECT COALESCE(source_id, ?) AS normalized_source_id,
                           track_id,
                           MAX(representative_id) AS representative_id,
                           SUM(count) AS count,
                           SUM(total_listen_sec) AS total_listen_sec
                    FROM raw_tracks
                    GROUP BY normalized_source_id, track_id
                    HAVING MIN(min_epoch) >= ?
                ) SELECT f.normalized_source_id AS source_id,
                         f.track_id,
                         f.count,
                         f.total_listen_sec,
                         p.title AS name,
                         p.artist,
                         p.album,
                         p.album_id,
                         COUNT(*) OVER () AS all_count
                  FROM first_tracks f JOIN play_history p ON p.id = f.representative_id
                  ORDER BY COALESCE(f.total_listen_sec, 0) DESC, f.count DESC, name,
                           f.normalized_source_id, f.track_id LIMIT 10""",
                [*identity_params, end, LEGACY_SOURCE_ID, start],
            ) as cursor:
                new_tracks = [dict(row) for row in await cursor.fetchall()]
        else:
            async with db.execute(
                f"""WITH raw_tracks AS MATERIALIZED (
                    SELECT source_id, track_id,
                           MAX(id) AS representative_id,
                           COUNT(*) AS count,
                           MIN(played_at_epoch) AS min_epoch
                    FROM play_history
                    WHERE ({identity_pred}) AND played_at_epoch < ?
                      AND track_id IS NOT NULL AND track_id != ''
                    GROUP BY source_id, track_id
                ), first_tracks AS (
                    SELECT COALESCE(source_id, ?) AS normalized_source_id,
                           track_id,
                           MAX(representative_id) AS representative_id,
                           SUM(count) AS count
                    FROM raw_tracks
                    GROUP BY normalized_source_id, track_id
                    HAVING MIN(min_epoch) >= ?
                ) SELECT f.normalized_source_id AS source_id,
                         f.track_id,
                         f.count,
                         p.title AS name,
                         p.artist,
                         p.album,
                         p.album_id,
                         COUNT(*) OVER () AS all_count
                  FROM first_tracks f JOIN play_history p ON p.id = f.representative_id
                  ORDER BY f.count DESC, name, f.normalized_source_id, f.track_id LIMIT 10""",
                [*identity_params, end, LEGACY_SOURCE_ID, start],
            ) as cursor:
                new_tracks = [dict(row) for row in await cursor.fetchall()]

            for row in new_tracks:
                src_sql, src_params = _source_match_sql(row["source_id"])
                async with db.execute(
                    f"""SELECT SUM(listen_duration_sec)
                        FROM play_history
                        WHERE ({identity_pred})
                          AND {src_sql}
                          AND track_id = ?
                          AND played_at_epoch >= ?
                          AND played_at_epoch < ?""",
                    [*identity_params, *src_params, row["track_id"], start, end],
                ) as cursor:
                    row["total_listen_sec"] = (await cursor.fetchone())[0]

        async with db.execute(
            f"""SELECT 1 FROM play_history
                WHERE ({identity_pred}) AND played_at_epoch < ?
                LIMIT 1""",
            [*identity_params, start],
        ) as cursor:
            has_prior_history = await cursor.fetchone() is not None

        returning_albums: list[dict] = []
        if has_prior_history:
            if metric == "listen_time":
                async with db.execute(
                    f"""WITH raw_albums AS MATERIALIZED (
                        SELECT source_id, album_id, album, artist,
                               MAX(CASE WHEN played_at_epoch >= ? THEN id END) AS representative_id,
                               SUM(CASE WHEN played_at_epoch >= ? THEN 1 ELSE 0 END) AS count,
                               SUM(CASE WHEN played_at_epoch >= ? THEN listen_duration_sec END)
                                   AS total_listen_sec,
                               MIN(CASE WHEN played_at_epoch >= ? THEN played_at_epoch END)
                                   AS first_return,
                               MAX(CASE WHEN played_at_epoch < ? THEN played_at_epoch END)
                                   AS previous_play
                        FROM play_history
                        WHERE ({identity_pred}) AND played_at_epoch < ?
                          AND album IS NOT NULL AND album != ''
                        GROUP BY source_id, album_id, album, artist
                    ), albums AS (
                        SELECT COALESCE(source_id, ?) AS normalized_source_id,
                               COALESCE(album_id, '') AS album_id_key,
                               CASE WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                                    ELSE album END AS album_key,
                               CASE WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                                    ELSE COALESCE(artist, '') END AS artist_key,
                               MAX(representative_id) AS representative_id,
                               SUM(count) AS count,
                               SUM(total_listen_sec) AS total_listen_sec,
                               MIN(first_return) AS first_return,
                               MAX(previous_play) AS previous_play
                        FROM raw_albums
                        GROUP BY normalized_source_id, album_id_key, album_key, artist_key
                        HAVING MIN(first_return) - MAX(previous_play) >= 7776000
                    ) SELECT a.normalized_source_id AS source_id,
                             a.count,
                             a.total_listen_sec,
                             a.first_return,
                             a.previous_play,
                             p.album_id,
                             p.album AS name,
                             p.artist
                      FROM albums a JOIN play_history p ON p.id = a.representative_id
                      ORDER BY COALESCE(a.total_listen_sec, 0) DESC, a.count DESC, name,
                               a.normalized_source_id, p.album_id LIMIT 5""",
                    [start, start, start, start, start, *identity_params, end, LEGACY_SOURCE_ID],
                ) as cursor:
                    returning_albums = [dict(row) for row in await cursor.fetchall()]
            else:
                async with db.execute(
                    f"""WITH raw_albums AS MATERIALIZED (
                        SELECT source_id, album_id, album, artist,
                               MAX(CASE WHEN played_at_epoch >= ? THEN id END) AS representative_id,
                               SUM(CASE WHEN played_at_epoch >= ? THEN 1 ELSE 0 END) AS count,
                               MIN(CASE WHEN played_at_epoch >= ? THEN played_at_epoch END)
                                   AS first_return,
                               MAX(CASE WHEN played_at_epoch < ? THEN played_at_epoch END)
                                   AS previous_play
                        FROM play_history
                        WHERE ({identity_pred}) AND played_at_epoch < ?
                          AND album IS NOT NULL AND album != ''
                        GROUP BY source_id, album_id, album, artist
                    ), albums AS (
                        SELECT COALESCE(source_id, ?) AS normalized_source_id,
                               COALESCE(album_id, '') AS album_id_key,
                               CASE WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                                    ELSE album END AS album_key,
                               CASE WHEN album_id IS NOT NULL AND album_id != '' THEN ''
                                    ELSE COALESCE(artist, '') END AS artist_key,
                               MAX(representative_id) AS representative_id,
                               SUM(count) AS count,
                               MIN(first_return) AS first_return,
                               MAX(previous_play) AS previous_play
                        FROM raw_albums
                        GROUP BY normalized_source_id, album_id_key, album_key, artist_key
                        HAVING MIN(first_return) - MAX(previous_play) >= 7776000
                    ) SELECT a.normalized_source_id AS source_id,
                             a.album_id_key,
                             a.album_key,
                             a.artist_key,
                             a.count,
                             a.first_return,
                             a.previous_play,
                             p.album_id,
                             p.album AS name,
                             p.artist
                      FROM albums a JOIN play_history p ON p.id = a.representative_id
                      ORDER BY a.count DESC, name, a.normalized_source_id, p.album_id LIMIT 5""",
                    [start, start, start, start, *identity_params, end, LEGACY_SOURCE_ID],
                ) as cursor:
                    raw_returning = [dict(row) for row in await cursor.fetchall()]

                for row in raw_returning:
                    src_sql, src_params = _source_match_sql(row["source_id"])
                    album_id_key = row.pop("album_id_key")
                    album_key = row.pop("album_key")
                    artist_key = row.pop("artist_key")
                    if album_id_key:
                        album_sql = "album_id = ? AND album IS NOT NULL AND album != ''"
                        album_params = [album_id_key]
                    else:
                        if artist_key == "":
                            artist_sql = "(artist IS NULL OR artist = '')"
                            artist_params: list = []
                        else:
                            artist_sql = "artist = ?"
                            artist_params = [artist_key]
                        album_sql = (
                            f"(album_id IS NULL OR album_id = '') AND album = ? AND {artist_sql}"
                        )
                        album_params = [album_key, *artist_params]
                    async with db.execute(
                        f"""SELECT SUM(listen_duration_sec)
                            FROM play_history
                            WHERE ({identity_pred})
                              AND {src_sql}
                              AND {album_sql}
                              AND played_at_epoch >= ?
                              AND played_at_epoch < ?""",
                        [*identity_params, *src_params, *album_params, start, end],
                    ) as cursor:
                        row["total_listen_sec"] = (await cursor.fetchone())[0]
                    returning_albums.append(row)

        rising = None
        if top_artists:
            source, column, _ = artist_query_source(artist_mode)
            names = [entry["name"] for entry in top_artists]
            async with db.execute(
                f"SELECT {column}, COUNT(*), COALESCE(SUM(listen_duration_sec), 0) "
                f"FROM {source} WHERE ({previous_pred}) "
                f"AND {column} IN ({','.join('?' for _ in names)}) GROUP BY {column}",
                [*previous_params, *names],
            ) as cursor:
                previous = {
                    row[0]: (int(row[1] or 0), int(row[2] or 0))
                    for row in await cursor.fetchall()
                }
            if metric == "listen_time":
                candidate = max(
                    top_artists,
                    key=lambda item: (
                        int(item.get("total_listen_sec") or 0)
                        - previous.get(item["name"], (0, 0))[1],
                        int(item.get("count") or 0)
                        - previous.get(item["name"], (0, 0))[0],
                    ),
                )
                prev_cnt, prev_listen = previous.get(candidate["name"], (0, 0))
                if int(candidate.get("total_listen_sec") or 0) > prev_listen:
                    rising = {
                        **candidate,
                        "previous_count": prev_cnt,
                        "previous_listen_sec": prev_listen,
                    }
            else:
                candidate = max(
                    top_artists,
                    key=lambda item: int(item.get("count") or 0)
                    - previous.get(item["name"], (0, 0))[0],
                )
                prev_cnt, prev_listen = previous.get(candidate["name"], (0, 0))
                if int(candidate.get("count") or 0) > prev_cnt:
                    rising = {
                        **candidate,
                        "previous_count": prev_cnt,
                        "previous_listen_sec": prev_listen,
                    }
    return {
        "first_recorded_tracks": new_tracks[0]["all_count"] if new_tracks else 0,
        "new_tracks": [
            {
                **{key: value for key, value in row.items() if key != "all_count"},
                "cover_art_id": row.get("album_id"),
            }
            for row in new_tracks
        ],
        "returning_albums": [
            {**row, "cover_art_id": row.get("album_id")} for row in returning_albums
        ],
        "rising_artist": rising,
    }
