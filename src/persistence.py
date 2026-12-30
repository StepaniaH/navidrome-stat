"""Durable playback writes.

``save_play_session`` implements a monotonic upsert protocol: checkpoint
retries and final updates reuse the session ID so repeated saves never add
duplicate plays. Duration only grows, lower-bound status is never erased,
and timestamps reconcile to the latest known value.
"""

import re
import uuid
from datetime import datetime, timezone
from typing import Any

from src import config
from src.artist_credits import encode_artists
from src.privacy_markers import event_is_after_cutoff, get_user_deletion_cutoff
from src.schema import LEGACY_SOURCE_ID, LEGACY_SOURCE_NAME
from src.sqlite import connect_db
from src.windows import (
    _normalize_iso_timestamp,
    _played_at_to_local_datetime,
    datetime_to_utc_epoch,
)


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


def _played_at_epoch(played_at: str | None) -> int | None:
    if not played_at or not isinstance(played_at, str):
        return None
    dt = _played_at_to_local_datetime(played_at, timezone.utc)
    if dt is None:
        return None
    return datetime_to_utc_epoch(dt)


_SQLITE_NATIVE_ISO_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$"
)


def _normalize_session_timestamp(value: Any) -> Any:
    """Normalize non-SQLite parseable timestamps (basic ISO, comma, compact offset)."""
    if not isinstance(value, str):
        return value
    parsed = _played_at_to_local_datetime(value, timezone.utc)
    if parsed is None:
        return value
    if _SQLITE_NATIVE_ISO_RE.match(value):
        return value
    normalized = _normalize_iso_timestamp(value)
    if normalized is not None:
        try:
            original = datetime.fromisoformat(normalized)
            if original.tzinfo is None:
                original = original.replace(tzinfo=timezone.utc)
            return original.isoformat()
        except ValueError:
            pass
    return parsed.isoformat()


def _normalized_julianday_sql(column: str) -> str:
    return (
        f"CASE WHEN {column} GLOB '*[+-][0-9][0-9][0-9][0-9]' "
        f"THEN julianday(substr({column}, 1, length({column}) - 2) "
        f"|| ':' || substr({column}, -2)) "
        f"ELSE julianday({column}) END"
    )


async def save_play_session(session: dict, db_path: str | None = None):
    """Upsert a playback session by ID, or append when the ID is absent.

    Checkpoint retries and final updates reuse the ID to avoid duplicate rows.
    """
    path = _path(db_path)
    played_at = _normalize_session_timestamp(session.get("last_seen_at"))
    played_at_epoch = _played_at_epoch(played_at)
    finalized_at = _normalize_session_timestamp(session.get("finalized_at"))
    checkpointed_at = _normalize_session_timestamp(
        session.get("checkpointed_at", played_at)
    )
    async with connect_db(path) as db:
        columns = (
            "played_at, played_at_epoch, username, client_name, track_id, title, artist, "
            "artist_id, album, album_id, is_transcoding, listen_duration_sec, source, "
            "source_id, source_name, session_id, duration_confidence, finalized, "
            "finalized_at, checkpointed_at, record_id, artists"
        )
        values = (
            played_at,
            played_at_epoch,
            session.get("username"),
            session.get("client_name"),
            session.get("track_id"),
            session.get("title"),
            session.get("artist"),
            session.get("artist_id"),
            session.get("album"),
            session.get("album_id"),
            session.get("is_transcoding"),
            session.get("duration_sec"),
            session.get("source", "poller"),
            session.get("source_id", LEGACY_SOURCE_ID),
            session.get("source_name", LEGACY_SOURCE_NAME),
            session.get("session_id"),
            session.get("duration_confidence", "estimated"),
            int(bool(session.get("finalized", False))),
            finalized_at,
            checkpointed_at,
            session.get("record_id") or uuid.uuid4().hex,
            encode_artists(session.get("artists")),
        )
        if session.get("session_id"):
            excl_played_jd = _normalized_julianday_sql("excluded.played_at")
            hist_played_jd = _normalized_julianday_sql("play_history.played_at")
            excl_final_jd = _normalized_julianday_sql("excluded.finalized_at")
            hist_final_jd = _normalized_julianday_sql("play_history.finalized_at")
            excl_chk_jd = _normalized_julianday_sql("excluded.checkpointed_at")
            hist_chk_jd = _normalized_julianday_sql("play_history.checkpointed_at")
            await db.execute(
                f"""
                INSERT INTO play_history ({columns})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) WHERE session_id IS NOT NULL DO UPDATE SET
                    played_at=CASE
                        WHEN play_history.played_at IS NULL THEN excluded.played_at
                        WHEN excluded.played_at IS NULL THEN play_history.played_at
                        WHEN ({excl_played_jd}) IS NOT NULL
                            AND ({hist_played_jd}) IS NOT NULL
                            AND ({excl_played_jd}) >= ({hist_played_jd})
                            THEN excluded.played_at
                        WHEN (({excl_played_jd}) IS NULL
                              OR ({hist_played_jd}) IS NULL)
                            AND excluded.played_at_epoch IS NOT NULL
                            AND (play_history.played_at_epoch IS NULL
                                 OR excluded.played_at_epoch >= play_history.played_at_epoch)
                            THEN excluded.played_at
                        ELSE play_history.played_at
                    END,
                    played_at_epoch=CASE
                        WHEN play_history.played_at IS NULL THEN excluded.played_at_epoch
                        WHEN excluded.played_at IS NULL THEN play_history.played_at_epoch
                        WHEN ({excl_played_jd}) IS NOT NULL
                            AND ({hist_played_jd}) IS NOT NULL
                            AND ({excl_played_jd}) >= ({hist_played_jd})
                            THEN excluded.played_at_epoch
                        WHEN (({excl_played_jd}) IS NULL
                              OR ({hist_played_jd}) IS NULL)
                            AND excluded.played_at_epoch IS NOT NULL
                            AND (play_history.played_at_epoch IS NULL
                                 OR excluded.played_at_epoch >= play_history.played_at_epoch)
                            THEN excluded.played_at_epoch
                        ELSE play_history.played_at_epoch
                    END,
                    username=excluded.username,
                    client_name=excluded.client_name,
                    track_id=excluded.track_id,
                    title=excluded.title,
                    artist=excluded.artist,
                    artist_id=excluded.artist_id,
                    artists=COALESCE(excluded.artists, play_history.artists),
                    album=excluded.album,
                    album_id=excluded.album_id,
                    is_transcoding=excluded.is_transcoding,
                    listen_duration_sec=MAX(
                        COALESCE(play_history.listen_duration_sec, 0),
                        COALESCE(excluded.listen_duration_sec, 0)
                    ),
                    source=excluded.source,
                    source_id=excluded.source_id,
                    source_name=excluded.source_name,
                    duration_confidence=CASE
                        WHEN play_history.duration_confidence = 'lower_bound'
                            OR excluded.duration_confidence = 'lower_bound'
                            THEN 'lower_bound'
                        WHEN play_history.duration_confidence = 'reported'
                            OR excluded.duration_confidence = 'reported'
                            THEN 'reported'
                        ELSE COALESCE(
                            excluded.duration_confidence,
                            play_history.duration_confidence,
                            'estimated'
                        )
                    END,
                    finalized=MAX(
                        COALESCE(play_history.finalized, 0),
                        COALESCE(excluded.finalized, 0)
                    ),
                    finalized_at=CASE
                        WHEN play_history.finalized_at IS NULL
                            THEN excluded.finalized_at
                        WHEN excluded.finalized_at IS NULL
                            THEN play_history.finalized_at
                        WHEN ({excl_final_jd}) >= ({hist_final_jd})
                            THEN excluded.finalized_at
                        ELSE play_history.finalized_at
                    END,
                    checkpointed_at=CASE
                        WHEN play_history.checkpointed_at IS NULL
                            THEN excluded.checkpointed_at
                        WHEN excluded.checkpointed_at IS NULL
                            THEN play_history.checkpointed_at
                        WHEN ({excl_chk_jd}) >= ({hist_chk_jd})
                            THEN excluded.checkpointed_at
                        ELSE play_history.checkpointed_at
                    END
                """,
                values,
            )
        else:
            await db.execute(
                f"""
                INSERT INTO play_history ({columns})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
        await db.commit()


async def save_imported_events(events: list[dict], db_path: str | None = None) -> int:
    """Insert listen events keyed by ``external_event_key``; returns new rows.

    Re-runs with the same events are a no-op: the partial unique index
    (schema v11) makes every insert conflict-safe via DO NOTHING.
    """
    if not events:
        return 0
    path = _path(db_path)
    columns = (
        "played_at, played_at_epoch, username, client_name, track_id, title, artist, "
        "artist_id, album, album_id, is_transcoding, listen_duration_sec, source, "
        "source_id, source_name, duration_confidence, external_event_key, record_id, artists"
    )
    inserted = 0
    async with connect_db(path) as db:
        await db.execute("BEGIN")
        try:
            deletion_cutoffs: dict[str, str | None] = {}
            for event in events:
                username = event.get("username")
                if isinstance(username, str) and username:
                    if username not in deletion_cutoffs:
                        deletion_cutoffs[username] = await get_user_deletion_cutoff(
                            db, username
                        )
                    cutoff = deletion_cutoffs[username]
                    if cutoff and not event_is_after_cutoff(
                        event.get("played_at"), cutoff
                    ):
                        continue
                legacy_keys: list[str] = []
                single_legacy = event.get("legacy_external_event_key")
                if isinstance(single_legacy, str) and single_legacy:
                    legacy_keys.append(single_legacy)
                multi_legacy = event.get("legacy_external_event_keys")
                if isinstance(multi_legacy, (list, tuple, set)):
                    for item in multi_legacy:
                        if isinstance(item, str) and item and item not in legacy_keys:
                            legacy_keys.append(item)
                if legacy_keys and isinstance(username, str) and username:
                    placeholders = ", ".join("?" for _ in legacy_keys)
                    async with db.execute(
                        "SELECT 1 FROM play_history "
                        f"WHERE external_event_key IN ({placeholders}) "
                        "AND username = ? LIMIT 1",
                        (*legacy_keys, username),
                    ) as legacy_cursor:
                        if await legacy_cursor.fetchone() is not None:
                            continue
                played_at = event.get("played_at")
                played_at_epoch = _played_at_epoch(played_at)
                ext_key = event["external_event_key"]
                if isinstance(ext_key, str) and ext_key:
                    async with db.execute(
                        "SELECT 1 FROM play_history WHERE external_event_key = ? LIMIT 1",
                        (ext_key,),
                    ) as existing_key_cursor:
                        if await existing_key_cursor.fetchone() is not None:
                            continue
                    if isinstance(username, str) and username:
                        if played_at_epoch is not None:
                            time_sql = "played_at_epoch = ?"
                            time_param: Any = played_at_epoch
                        else:
                            time_sql = "played_at = ?"
                            time_param = played_at
                        async with db.execute(
                            f"""
                            SELECT id FROM play_history
                            WHERE external_event_key IS NULL
                              AND source IN ('import', 'listenbrainz', 'backfill', 'song_history')
                              AND username = ?
                              AND COALESCE(source_id, '') = ?
                              AND {time_sql}
                              AND COALESCE(track_id, '') = ?
                              AND COALESCE(title, '') = ?
                              AND COALESCE(artist, '') = ?
                            ORDER BY id ASC
                            LIMIT 1
                            """,
                            (
                                username,
                                event.get("source_id") or "",
                                time_param,
                                event.get("track_id") or "",
                                event.get("title") or "",
                                event.get("artist") or "",
                            ),
                        ) as restored_cursor:
                            restored_row = await restored_cursor.fetchone()
                        if restored_row is not None:
                            await db.execute(
                                "UPDATE OR IGNORE play_history "
                                "SET external_event_key = ? WHERE id = ?",
                                (ext_key, int(restored_row[0])),
                            )
                            continue
                cursor = await db.execute(
                    f"""
                    INSERT INTO play_history ({columns})
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(external_event_key) WHERE external_event_key IS NOT NULL
                    DO NOTHING
                    """,
                    (
                        played_at,
                        played_at_epoch,
                        event.get("username"),
                        event.get("client_name"),
                        event.get("track_id"),
                        event.get("title"),
                        event.get("artist"),
                        event.get("artist_id"),
                        event.get("album"),
                        event.get("album_id"),
                        (
                            None
                            if event.get("is_transcoding") is None
                            else int(bool(event.get("is_transcoding")))
                        ),
                        event.get("listen_duration_sec"),
                        event.get("source", "backfill"),
                        event.get("source_id"),
                        event.get("source_name"),
                        event.get("duration_confidence", "estimated"),
                        ext_key,
                        event.get("record_id") or uuid.uuid4().hex,
                        encode_artists(event.get("artists")),
                    ),
                )
                inserted += max(cursor.rowcount, 0)
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
    return inserted


async def save_play_attempt(attempt: dict, db_path: str | None = None):
    """Save a below-threshold playback attempt without counting it as a play."""
    path = _path(db_path)
    played_at = attempt.get("last_seen_at")
    played_at_epoch = _played_at_epoch(played_at)
    async with connect_db(path) as db:
        await db.execute("""
            INSERT INTO play_attempts (
                played_at, played_at_epoch, username, client_name, track_id, title, artist,
                album, album_id, is_transcoding, duration_sec, outcome, source_id,
                source_name, attempt_id, duration_confidence, artist_id, record_id, artists
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(attempt_id) WHERE attempt_id IS NOT NULL DO UPDATE SET
                played_at=excluded.played_at,
                played_at_epoch=excluded.played_at_epoch,
                duration_sec=excluded.duration_sec,
                artist_id=excluded.artist_id,
                artists=COALESCE(excluded.artists, play_attempts.artists),
                album_id=excluded.album_id,
                duration_confidence=excluded.duration_confidence
        """, (
            played_at, played_at_epoch, attempt.get("username"),
            attempt.get("client_name"), attempt.get("track_id"),
            attempt.get("title"), attempt.get("artist"), attempt.get("album"),
            attempt.get("album_id"), attempt.get("is_transcoding"),
            int(attempt.get("duration_sec", 0)),
            attempt.get("outcome", "short_play"),
            attempt.get("source_id", LEGACY_SOURCE_ID),
            attempt.get("source_name", LEGACY_SOURCE_NAME),
            attempt.get("session_id"),
            attempt.get("duration_confidence", "estimated"),
            attempt.get("artist_id"),
            attempt.get("record_id") or uuid.uuid4().hex,
            encode_artists(attempt.get("artists")),
        ))
        await db.commit()
