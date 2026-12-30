"""Polling collectors and their playback-session trackers.

One collector runs per enabled Navidrome source. Desired state is derived
from saved servers, falling back to the legacy environment connection while
no server entries exist, and reconciled onto the collector manager.
"""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

import anyio

from src.artist_metadata import ArtistMetadataResolver
from src.client import NavidromeClient
from src.collector_manager import CollectorManager as BaseCollectorManager
from src.config import env_flag, env_int
from src.connection_diagnostics import classify_connection_exception
from src.database import (
    LEGACY_SOURCE_ID,
    LEGACY_SOURCE_NAME,
    get_earliest_poller_played_at,
    list_servers,
    ping_db,
)
from src.importers.backfill_service import BackfillRunner, watch_forever
from src.importers.cursor_store import (
    load_song_history_cursor,
    save_song_history_cursor,
)
from src.importers.song_history import run_song_history
from src.listenbrainz_ingest import playing_now_store
from src.runtime_state import runtime_state
from src.sessions import PlaybackPersistenceError, PlaybackSessionTracker
from src.source_config import has_full_config, resolve_effective_source_config
from src.stats_service import exception_kind, stats_service

logger = logging.getLogger(__name__)


class CollectorApplyError(RuntimeError):
    """A saved collector configuration could not be applied at runtime."""

POLL_INTERVAL = env_int("POLL_INTERVAL", default=10, min_value=5, max_value=300)
MAX_POLL_BACKOFF_SEC = env_int(
    "MAX_POLL_BACKOFF_SEC", default=60, min_value=1, max_value=3600
)
PLAY_THRESHOLD_SEC = env_int(
    "PLAY_THRESHOLD_SEC", default=30, min_value=1, max_value=3600
)
PAUSE_GRACE_SEC = env_int("PAUSE_GRACE_SEC", default=30, min_value=0, max_value=3600)
MAX_INFERRED_INTERVAL_SEC = env_int(
    "MAX_INFERRED_INTERVAL_SEC", default=30, min_value=1, max_value=3600
)
# A healthy poll includes request latency in addition to POLL_INTERVAL. Ensure
# the inference limit accommodates normal custom polling schedules.
ACTIVE_INTERVAL_LIMIT_SEC = max(MAX_INFERRED_INTERVAL_SEC, POLL_INTERVAL * 2)
CHECKPOINT_INTERVAL_SEC = env_int(
    "CHECKPOINT_INTERVAL_SEC", default=60, min_value=10, max_value=3600
)


def _record_source_session(session: dict, source_id: str, source_name: str) -> None:
    return stats_service.record_session(
        {**session, "source_id": source_id, "source_name": source_name}
    )


session_tracker = PlaybackSessionTracker(
    stats_service.record_session,
    play_threshold_sec=PLAY_THRESHOLD_SEC,
    stale_threshold_sec=ACTIVE_INTERVAL_LIMIT_SEC,
    pause_grace_sec=PAUSE_GRACE_SEC,
    checkpoint_interval_sec=CHECKPOINT_INTERVAL_SEC,
    save_attempt=stats_service.record_attempt,
)

# Completed imports are cached in-process; durable cursor state remains the
# source of truth across restarts and for partial runs.
_song_history_imports_done: set[tuple[str, str]] = set()


def _reset_song_history_import_guard() -> None:
    """Test hook: clear the one-shot import guard between tests."""
    _song_history_imports_done.clear()


async def _run_initial_song_history(source_id: str, source_name: str, client) -> None:
    username = getattr(client, "user", "") or ""
    guard_key = (source_id, username)
    if guard_key in _song_history_imports_done:
        return
    cursor = {
        "next_offset": 0,
        "complete": False,
        "failure_count": 0,
        "retry_at": None,
    }
    try:
        cursor = await load_song_history_cursor(source_id, username)
        if cursor["complete"]:
            _song_history_imports_done.add(guard_key)
            return
        retry_at = cursor.get("retry_at")
        if retry_at:
            retry_moment = datetime.fromisoformat(retry_at)
            if retry_moment > datetime.now(timezone.utc):
                return

        async def checkpoint(next_offset: int, complete: bool) -> None:
            cursor.update(
                next_offset=next_offset,
                complete=complete,
                failure_count=0,
                retry_at=None,
            )
            await save_song_history_cursor(source_id, username, cursor)

        earliest = await get_earliest_poller_played_at(source_id, username)
        result = await run_song_history(
            client,
            record=stats_service.record_imported_events,
            source_id=source_id,
            source_name=source_name,
            username=username,
            earliest_poller_played_at=earliest,
            start_offset=cursor["next_offset"],
            checkpoint=checkpoint,
        )
        cursor.update(
            next_offset=int(result.get("next_offset", cursor["next_offset"])),
            complete=bool(result.get("complete", True)),
            failure_count=0,
            retry_at=None,
        )
        await save_song_history_cursor(source_id, username, cursor)
        if cursor["complete"]:
            _song_history_imports_done.add(guard_key)
        runtime_state.record_backfill_result(source_id, result.get("imported", 0))
        logger.info(
            "getSongHistory import page run completed (complete=%s)",
            cursor["complete"],
        )
    except Exception as exc:
        failure_count = min(int(cursor.get("failure_count", 0)) + 1, 30)
        retry_delay = min(
            POLL_INTERVAL * (2 ** (failure_count - 1)),
            MAX_POLL_BACKOFF_SEC,
        )
        failed_cursor = dict(cursor)
        failed_cursor.update(
            next_offset=int(failed_cursor.get("next_offset", 0)),
            complete=False,
            failure_count=failure_count,
            retry_at=(
                datetime.now(timezone.utc) + timedelta(seconds=retry_delay)
            ).isoformat(),
        )
        try:
            await save_song_history_cursor(source_id, username, failed_cursor)
        except Exception:
            logger.error("getSongHistory cursor persistence failed")
        runtime_state.record_backfill_error(source_id)
        logger.error(
            "getSongHistory initial import failed (type=%s)",
            exception_kind(exc),
        )

# Trackers created for saved server connections; empty when only the legacy
# environment fallback is in use.
_runtime_trackers: list[PlaybackSessionTracker] = []


def _live_trackers() -> tuple[PlaybackSessionTracker, ...]:
    return tuple(_runtime_trackers) or (session_tracker,)


def active_now_playing() -> list[dict]:
    return [
        *(
            session
            for tracker in _live_trackers()
            for session in tracker.now_playing()
        ),
        *playing_now_store.active(),
    ]


def discard_user_sessions(username: str) -> set[str]:
    """Drop active sessions at the privacy-deletion boundary."""
    discarded: set[str] = set()
    trackers = (session_tracker, *_runtime_trackers)
    for tracker in dict.fromkeys(trackers):
        discarded.update(tracker.discard_user(username))
    playing_now_store.clear_user(username)
    return discarded


stats_service.set_session_discarder(discard_user_sessions)


async def polling_loop(client: NavidromeClient):
    await polling_loop_for_tracker(client, session_tracker)


async def polling_loop_for_tracker(client: NavidromeClient, tracker: PlaybackSessionTracker):
    logger.info("Starting polling loop with interval: %s seconds", POLL_INTERVAL)
    artist_metadata = ArtistMetadataResolver(client)
    consecutive_failures = 0
    try:
        playback_report = await client.supports_playback_report()
    except Exception:
        playback_report = False
    tracker.set_playback_report_supported(playback_report)
    logger.info(
        "OpenSubsonic playback report capability: %s",
        "available" if playback_report else "legacy_fallback",
    )
    song_history = False
    if env_flag("SONG_HISTORY_ENABLED", default=False):
        try:
            song_history = await client.supports_song_history()
            song_history = song_history is True
        except Exception:
            song_history = False
        if song_history:
            logger.info("OpenSubsonic getSongHistory endpoint: available")
    runtime_state.set_song_history(tracker.source_id, song_history)

    while True:
        current_time = datetime.now(timezone.utc)
        sleep_for = POLL_INTERVAL
        try:
            data = await client.get_now_playing()
            response = data.get("subsonic-response", {})
            if response.get("status") != "ok":
                error_info = response.get("error", {})
                error_code_raw = (
                    error_info.get("code") if isinstance(error_info, dict) else None
                )
                try:
                    error_code = int(error_code_raw)
                except (TypeError, ValueError):
                    error_code = None
                runtime_state.record_poll_upstream_error(
                    current_time, error_code, tracker.source_id
                )
                logger.error("Error from Navidrome API (code=%s)", error_code)
                consecutive_failures += 1
                sleep_for = min(
                    POLL_INTERVAL * (2 ** (consecutive_failures - 1)),
                    MAX_POLL_BACKOFF_SEC,
                )
            else:
                entries = NavidromeClient.now_playing_entries(data)
                entries = await artist_metadata.enrich_entries(entries)
                try:
                    await tracker.process_poll(entries, current_time)
                except PlaybackPersistenceError as exc:
                    runtime_state.mark_save_failure(tracker.source_id)
                    logger.error(
                        "Play persistence failed after successful poll (type=%s)",
                        exception_kind(exc),
                    )
                runtime_state.record_poll_success(current_time, tracker.source_id)
                if song_history:
                    await _run_initial_song_history(
                        tracker.source_id, tracker.source_name, client
                    )
                consecutive_failures = 0

        except Exception as exc:
            runtime_state.record_poll_exception(
                current_time,
                tracker.source_id,
                classify_connection_exception(exc),
            )
            logger.error(
                "Polling cycle failed (type=%s)",
                exception_kind(exc),
            )
            consecutive_failures += 1
            sleep_for = min(
                POLL_INTERVAL * (2 ** (consecutive_failures - 1)),
                MAX_POLL_BACKOFF_SEC,
            )

        runtime_state.set_collector_retry(
            tracker.source_id,
            (
                current_time + timedelta(seconds=sleep_for)
                if consecutive_failures
                else None
            ),
        )
        await asyncio.sleep(sleep_for)


def _tracker_for_server(server: dict) -> PlaybackSessionTracker:
    sid, name = server["id"], server["display_name"]
    return PlaybackSessionTracker(
        lambda session: _record_source_session(session, sid, name),
        play_threshold_sec=PLAY_THRESHOLD_SEC,
        stale_threshold_sec=ACTIVE_INTERVAL_LIMIT_SEC,
        pause_grace_sec=PAUSE_GRACE_SEC,
        save_attempt=lambda attempt: stats_service.record_attempt(
            {**attempt, "source_id": sid, "source_name": name}
        ),
        source_id=sid,
        source_name=name,
        checkpoint_interval_sec=CHECKPOINT_INTERVAL_SEC,
    )


backfill_runner = BackfillRunner(
    client_factory=lambda **config: NavidromeClient(**config)
)


def _watch_factory_for_server(server: dict, client):
    """Spawn the smart-playlist watch loop when a playlist is configured."""
    if not server.get("backfill_playlist_id"):
        return None
    return watch_forever(backfill_runner, server, client)


class CollectorManager(BaseCollectorManager):
    """Collector manager bound to the application factories and runtime state."""

    def __init__(self, client_factory, poller, tracker_registry: list, **kwargs):
        kwargs.setdefault("watch_factory", _watch_factory_for_server)
        super().__init__(
            client_factory,
            poller,
            tracker_registry,
            tracker_factory=_tracker_for_server,
            runtime_state=runtime_state,
            **kwargs,
        )


collector_manager = CollectorManager(
    lambda **config: NavidromeClient(**config),
    polling_loop_for_tracker,
    _runtime_trackers,
)


async def _desired_collector_configs() -> list[dict]:
    configured = await list_servers()
    if configured:
        _warn_if_env_connection_shadowed(len(configured))
        desired: list[dict] = []
        for server in configured:
            if not server.get("enabled", True):
                continue
            if "password" in server and not server["password"]:
                logger.warning(
                    "Skipping enabled server %s with missing or undecryptable password",
                    server.get("id"),
                )
                continue
            desired.append(server)
        return desired
    config = await resolve_effective_source_config()
    if not has_full_config(config):
        return []
    return [{
        "id": LEGACY_SOURCE_ID,
        "display_name": LEGACY_SOURCE_NAME,
        **config,
        "enabled": True,
    }]


# Logged at most once per process so reconcile churn cannot spam the log.
_env_shadow_warning_emitted = False


def _warn_if_env_connection_shadowed(server_count: int) -> None:
    global _env_shadow_warning_emitted
    if _env_shadow_warning_emitted:
        return
    env_names = ("NAVIDROME_URL", "NAVIDROME_USER", "NAVIDROME_PASS")
    if any(os.getenv(name) for name in env_names):
        _env_shadow_warning_emitted = True
        logger.warning(
            "%s environment variables are ignored while %d saved connection(s) "
            "exist; manage connections in the settings page",
            "/".join(env_names),
            server_count,
        )


async def reconcile_collectors() -> None:
    await collector_manager.reconcile(await _desired_collector_configs())


async def _compensate_collector_config_mutation(restore) -> None:
    try:
        await restore()
    except Exception as exc:
        logger.error(
            "Collector configuration rollback failed (type=%s)",
            exception_kind(exc),
        )

    await stats_service.invalidate()
    try:
        await reconcile_collectors()
    except Exception as exc:
        logger.error(
            "Collector reconciliation after rollback failed (type=%s)",
            exception_kind(exc),
        )


async def apply_collector_runtime_or_rollback(restore) -> None:
    try:
        await reconcile_collectors()
    except asyncio.CancelledError:
        # ASGI cancellation is delivered repeatedly inside the request's cancel
        # scope, which would kill the rollback at its first await. Shielding
        # lets the compensation finish before the error propagates.
        with anyio.CancelScope(shield=True):
            await _compensate_collector_config_mutation(restore)
        raise
    except Exception as exc:
        logger.error("Saved collector configuration could not be applied")
        await _compensate_collector_config_mutation(restore)
        raise CollectorApplyError("Saved configuration could not be applied") from exc


async def build_readiness_report() -> dict:
    db_ok = await ping_db()
    collectors = list(runtime_state.collectors.values())
    polling_running = bool(collectors) and all(
        collector.task_alive() for collector in collectors
    )

    if runtime_state.client_initialized:
        polling_status = "running" if polling_running else "stopped"
    else:
        polling_status = "not_started"

    last_states = [collector.last_poll_ok for collector in collectors]
    if last_states and all(state is True for state in last_states):
        upstream_status = "ok"
    elif any(state is False for state in last_states):
        upstream_status = "error"
    else:
        upstream_status = "unknown"

    persistence_ok = runtime_state.persistence_ok()
    if persistence_ok is True:
        persistence_status = "ok"
    elif persistence_ok is False:
        persistence_status = "error"
    else:
        persistence_status = "unknown"

    if not db_ok or persistence_status == "error":
        overall = "not_ready"
    elif runtime_state.client_initialized and not polling_running:
        overall = "not_ready"
    elif upstream_status == "error" or not runtime_state.client_initialized:
        overall = "degraded"
    else:
        overall = "ready"

    seconds_since_poll = None
    poll_times = [
        collector.last_poll_at
        for collector in collectors
        if collector.last_poll_at is not None
    ]
    if poll_times:
        seconds_since_poll = int(
            (datetime.now(timezone.utc) - min(poll_times)).total_seconds()
        )
    healthy_collectors = sum(
        1
        for collector in collectors
        if collector.task_alive() and collector.last_poll_ok is True
    )
    degraded_collectors = sum(
        1
        for collector in collectors
        if not collector.task_alive() or collector.last_poll_ok is False
    )

    return {
        "status": overall,
        "checks": {
            "database": "ok" if db_ok else "error",
            "polling_task": polling_status,
            "upstream": upstream_status,
            "persistence": persistence_status,
        },
        "metrics": {
            "poll_success_total": runtime_state.poll_success_count,
            "poll_failure_total": runtime_state.poll_failure_count,
            "save_success_total": runtime_state.save_success_count,
            "save_failure_total": runtime_state.save_failure_count,
            "active_sessions": len(active_now_playing()),
            "seconds_since_last_poll": seconds_since_poll,
            "last_upstream_error_code": runtime_state.last_upstream_error_code,
            "collector_count": len(collectors),
            "healthy_collector_count": healthy_collectors,
            "degraded_collector_count": degraded_collectors,
            "backfill_run_total": sum(
                collector.backfill_run_count for collector in collectors
            ),
            "backfill_imported_total": sum(
                collector.backfill_imported_total for collector in collectors
            ),
            "backfill_error_total": sum(
                collector.backfill_error_count for collector in collectors
            ),
        },
    }
