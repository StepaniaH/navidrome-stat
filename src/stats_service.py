"""Playback write paths and the cached dashboard snapshot.

Every mutation goes through :class:`StatsService` so that "data changed"
implies a snapshot-cache invalidation; callers cannot forget it. Read-only
callers use ``dashboard()`` and keep their cache keys opaque.
"""

import asyncio
import logging
import sqlite3
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from datetime import datetime, timezone
from weakref import WeakKeyDictionary

from src.auth import current_access_context
from src.config import env_int
from src.dashboard_cache import (
    DashboardSnapshotCache,
    dashboard_snapshot_cache,
)
from src.persistence import save_imported_events, save_play_attempt, save_play_session
from src.privacy_ops import (
    apply_retention_purge,
    delete_user_data,
    import_user_data,
)
from src.review_queries import current_review_year, get_review_summary
from src.runtime_state import runtime_state
from src.server_registry import delete_server, save_server
from src.stats_query_entities import EntityIdentity
from src.stats_query_relations import RelationDimension
from src.stats_query_timeline import empty_client_hourly
from src.stats_read_repository import StatsReadRepository, stats_read_repository
from src.stats_scope import StatsScope
from src.windows import _played_at_to_local_datetime

logger = logging.getLogger(__name__)

SAVE_RETRY_ATTEMPTS = env_int("SAVE_RETRY_ATTEMPTS", default=3, min_value=1, max_value=10)


def exception_kind(exc: Exception) -> str:
    """Return a non-sensitive error category suitable for application logs."""
    return type(exc).__name__


def _is_sqlite_busy(exc: Exception) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and any(
        marker in str(exc).lower() for marker in ("locked", "busy")
    )


async def retry_save(operation, *, kind: str, attempts: int):
    """Run ``operation`` with backoff; returns its result on success."""
    for attempt in range(1, attempts + 1):
        try:
            return await operation()
        except Exception as exc:
            if _is_sqlite_busy(exc):
                runtime_state.record_sqlite_busy(retried=attempt < attempts)
            if attempt >= attempts:
                logger.error(
                    "%s persistence failed (type=%s, attempts=%s)",
                    kind,
                    exception_kind(exc),
                    attempt,
                )
                raise
            logger.warning(
                "%s persistence retry (type=%s, attempt=%s)",
                kind,
                exception_kind(exc),
                attempt,
            )
            await asyncio.sleep(0.05 * (2 ** (attempt - 1)))


class LoopLocalLock:
    """Provide one asyncio lock per event loop."""

    def __init__(self) -> None:
        self._locks: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
            WeakKeyDictionary()
        )
        self._guard = threading.Lock()

    def __call__(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        with self._guard:
            lock = self._locks.get(loop)
            if lock is None:
                lock = asyncio.Lock()
                self._locks[loop] = lock
            return lock


retention_policy_lock = LoopLocalLock()
server_mutation_lock = LoopLocalLock()
playback_mutation_lock = LoopLocalLock()


class StatsService:
    """Owns every playback write path; cache invalidation happens inside."""

    def __init__(
        self,
        cache: DashboardSnapshotCache | None = None,
        retry_attempts: int | None = None,
        read_repository: StatsReadRepository | None = None,
    ):
        self._cache = cache or dashboard_snapshot_cache
        self._retry_attempts = retry_attempts or SAVE_RETRY_ATTEMPTS
        self._read_repository = read_repository or stats_read_repository
        self._discard_user_sessions: Callable[[str], set[str]] = lambda _username: set()
        self._suppressed_session_ids: OrderedDict[str, None] = OrderedDict()

    def set_session_discarder(
        self,
        discard_user_sessions: Callable[[str], set[str]],
    ) -> None:
        self._discard_user_sessions = discard_user_sessions

    def _suppress_sessions(self, session_ids: set[str]) -> None:
        for session_id in session_ids:
            self._suppressed_session_ids[session_id] = None
            self._suppressed_session_ids.move_to_end(session_id)
        while len(self._suppressed_session_ids) > 10_000:
            self._suppressed_session_ids.popitem(last=False)

    def _session_is_suppressed(self, payload: dict) -> bool:
        session_id = payload.get("session_id")
        return bool(session_id and str(session_id) in self._suppressed_session_ids)

    async def invalidate(self) -> None:
        await self._cache.invalidate()

    async def _invalidate_after_playback_write(
        self,
        played_at=None,
        *,
        affects_recorded_years: bool = True,
    ) -> None:
        try:
            if hasattr(self._cache, "invalidate_for_play"):
                await self._cache.invalidate_for_play(
                    played_at,
                    affects_recorded_years=affects_recorded_years,
                )
            else:
                await self._cache.invalidate()
        except Exception as exc:
            logger.error(
                "Dashboard cache invalidation failed after a successful playback write "
                "(type=%s)",
                exception_kind(exc),
            )

    @staticmethod
    def _distinct_year_instants(events: list[dict]) -> list[str] | None:
        by_year: dict[int, str] = {}
        for event in events:
            raw = event.get("played_at")
            if isinstance(raw, datetime):
                utc_dt = (
                    raw.replace(tzinfo=timezone.utc)
                    if raw.tzinfo is None
                    else raw.astimezone(timezone.utc)
                )
            elif isinstance(raw, str):
                utc_dt = _played_at_to_local_datetime(raw, timezone.utc)
            else:
                return None
            if utc_dt is None:
                return None
            if (utc_dt.month == 1 and utc_dt.day <= 2) or (
                utc_dt.month == 12 and utc_dt.day >= 30
            ):
                candidate_years = (utc_dt.year - 1, utc_dt.year, utc_dt.year + 1)
            else:
                candidate_years = (utc_dt.year,)
            for cand_year in candidate_years:
                if 1 <= cand_year <= 9999 and cand_year not in by_year:
                    # Mid-year UTC instant resolves to cand_year in every IANA timezone.
                    by_year[cand_year] = f"{cand_year:04d}-06-15T12:00:00+00:00"
        return list(by_year.values()) if by_year else None

    async def record_session(self, session: dict) -> None:
        source_id = str(session.get("source_id") or "legacy")
        async with playback_mutation_lock():
            if self._session_is_suppressed(session):
                return
            try:
                await retry_save(
                    lambda: save_play_session(session),
                    kind="play_session",
                    attempts=self._retry_attempts,
                )
            except Exception:
                runtime_state.record_save_failure(source_id)
                raise
            runtime_state.record_save_success(source_id)
            await self._invalidate_after_playback_write(session.get("last_seen_at"))
            logger.debug("Recorded play session (duration=%ss)", session["duration_sec"])

    async def record_attempt(self, attempt: dict) -> None:
        source_id = str(attempt.get("source_id") or "legacy")
        async with playback_mutation_lock():
            if self._session_is_suppressed(attempt):
                return
            try:
                await retry_save(
                    lambda: save_play_attempt(attempt),
                    kind="play_attempt",
                    attempts=self._retry_attempts,
                )
            except Exception:
                runtime_state.record_save_failure(source_id)
                raise
            runtime_state.record_save_success(source_id)
            await self._invalidate_after_playback_write(
                attempt.get("last_seen_at"),
                affects_recorded_years=False,
            )

    async def record_imported_events(self, events: list[dict]) -> int:
        """Write importer events through the idempotent dedup path."""
        if not events:
            return 0
        started = time.perf_counter()
        source_id = str(events[0].get("source_id") or "legacy")
        try:
            async with playback_mutation_lock():
                try:
                    imported = await retry_save(
                        lambda: save_imported_events(events),
                        kind="imported_events",
                        attempts=self._retry_attempts,
                    )
                    runtime_state.record_save_success(source_id)
                except Exception:
                    runtime_state.record_save_failure(source_id)
                    raise
            if imported:
                await self._invalidate_after_playback_write(
                    self._distinct_year_instants(events)
                )
            return imported
        finally:
            runtime_state.record_import(time.perf_counter() - started)

    async def purge_retention(self) -> dict:
        result = await apply_retention_purge()
        if result["deleted"]:
            await self._cache.invalidate()
        return result

    async def import_user(self, username: str, payload: dict, *, merge: bool) -> dict:
        started = time.perf_counter()
        try:
            result = await import_user_data(username, payload, merge=merge)
            if not merge or result["imported"] or result.get("attempts_imported", 0):
                await self._cache.invalidate()
            return result
        finally:
            runtime_state.record_import(time.perf_counter() - started)

    async def delete_user(self, username: str) -> dict:
        async with playback_mutation_lock():
            result = await delete_user_data(username)
            discarded = self._discard_user_sessions(username)
            self._suppress_sessions(discarded)
        if result["deleted"]:
            await self._cache.invalidate()
        return result

    async def create_server(self, server: dict) -> None:
        await save_server(server)
        await self._cache.invalidate()

    async def update_server(self, server: dict) -> None:
        await save_server(server)
        await self._cache.invalidate()

    async def remove_server(self, server_id: str) -> bool:
        deleted = await delete_server(server_id)
        if not deleted:
            return False
        await self._cache.invalidate()
        return True

    async def dashboard(self, scope: StatsScope) -> dict:
        async def build() -> dict:
            started = time.perf_counter()
            try:
                return await self._build_snapshot(scope)
            finally:
                runtime_state.record_dashboard_build(time.perf_counter() - started)

        snapshot = await self._cache.get_or_create(("dashboard", scope), build)
        access = current_access_context()
        if access.level != "viewer":
            return snapshot
        if access.source_id is not None:
            visible_source_ids = {access.source_id}
        elif access.username is not None:
            visible_source_ids = {
                server.get("source_id")
                for server in snapshot["servers"]
                if server.get("source_id")
            }
        else:
            return snapshot
        return {
            **snapshot,
            "available_servers": [
                server
                for server in snapshot["available_servers"]
                if server.get("id") in visible_source_ids
            ],
        }

    async def entity_detail(
        self,
        scope: StatsScope,
        identity: EntityIdentity,
    ) -> dict:
        """Return a cached artist, album, client, or track detail for one stats scope."""
        async def build() -> dict:
            detail = await self._read_repository.entity_detail(scope, identity)
            if identity.entity_type != "album":
                return detail
            return {**detail, "cover_art_id": detail.get("cover_art_id") or identity.entity_id}

        return await self._cache.get_or_create(
            ("entity_detail", scope, identity),
            build,
        )

    async def data_relations(
        self,
        scope: StatsScope,
        dimension: RelationDimension,
    ) -> dict:
        """Return cached chart-ready relationships for one selected dimension."""
        return await self._cache.get_or_create(
            ("data_relations", scope, dimension),
            lambda: self._read_repository.data_relations(scope, dimension),
        )

    async def review(
        self,
        *,
        year: int | None = None,
        timezone_name: str,
        source_id: str | None = None,
        username: str | None = None,
        artist_mode: str = "combined",
        month: int | None = None,
        metric: str = "plays",
    ):
        key = (
            ("review", year, month, timezone_name, source_id, username, artist_mode, metric)
            if year is not None
            else (
                "review",
                None,
                current_review_year(timezone_name),
                month,
                timezone_name,
                source_id,
                username,
                artist_mode,
                metric,
            )
        )

        async def build() -> dict:
            summary = await get_review_summary(
                year,
                timezone_name,
                source_id=source_id,
                username=username,
                artist_mode=artist_mode,
                month=month,
                metric=metric,
            )
            summary["top_albums"] = self._attach_album_cover_ids(summary["top_albums"])
            return summary

        return await self._cache.get_or_create(key, build)

    @staticmethod
    def _attach_album_cover_ids(albums: list) -> list:
        """Keep artwork metadata local; missing covers resolve on image requests."""
        return [{**entry, "cover_art_id": entry.get("album_id")} for entry in albums]

    async def _build_snapshot(self, scope: StatsScope) -> dict:
        snapshot = await self._read_repository.dashboard(scope)
        summary = snapshot["summary"]
        time_buckets = snapshot["time_buckets"]
        available_servers = snapshot["available_servers"]
        top_albums = snapshot["top_albums"]
        top_albums = self._attach_album_cover_ids(top_albums)
        return {
            "summary": summary,
            "players": snapshot["players"],
            "transcoding": snapshot["transcoding"],
            "hourly": time_buckets["hourly"],
            "daily": time_buckets["daily"],
            "heatmap": time_buckets["heatmap"],
            "client_hourly": (
                snapshot.get("client_hourly")
                or time_buckets.get("client_hourly")
                or empty_client_hourly()
            ),
            "history": snapshot["history"],
            "servers": snapshot["servers"],
            "available_servers": [
                {"id": server["id"], "display_name": server["display_name"]}
                for server in available_servers
            ],
            "top_artists": snapshot["top_artists"],
            "top_albums": top_albums,
            "top_tracks": snapshot.get("top_tracks", []),
        }


stats_service = StatsService()
