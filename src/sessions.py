import uuid
from datetime import datetime, timedelta
from typing import Awaitable, Callable

from src.config import env_int
from src.core_types import PlaybackMetadata, PlaybackObservation, PlaybackSession, PlaybackWrite

PLAY_THRESHOLD_SEC = 30
STALE_THRESHOLD_SEC = 30
PAUSE_GRACE_SEC = 30

# OpenSubsonic playbackReport terminal states: a stopped (or expired) entry
# ends the session immediately instead of entering the pause grace window.
TERMINAL_PLAYBACK_STATES = frozenset({"stopped", "expired"})

# Constructor defaults are read from the environment once at import time.
_DEFAULT_PLAY_THRESHOLD_SEC = env_int(
    "PLAY_THRESHOLD_SEC", default=30, min_value=1, max_value=3600
)
_DEFAULT_PAUSE_GRACE_SEC = env_int(
    "PAUSE_GRACE_SEC", default=30, min_value=0, max_value=3600
)
_DEFAULT_CHECKPOINT_INTERVAL_SEC = env_int(
    "CHECKPOINT_INTERVAL_SEC", default=60, min_value=10, max_value=3600
)

SaveSessionCallback = Callable[[PlaybackWrite], Awaitable[None]]


class SessionFinalizationError(RuntimeError):
    """Redacted batch-finalization failure."""


class PlaybackPersistenceError(RuntimeError):
    """A durable playback write failed after the upstream poll succeeded."""


class PlaybackSessionTracker:
    """Tracks in-memory playback sessions between Navidrome polls.

    Only intervals between active observations add to `active_duration_sec`;
    paused and missing gaps are excluded. A track change finalizes the current
    session immediately.
    """

    def __init__(
        self,
        save_session: SaveSessionCallback,
        *,
        play_threshold_sec: int = _DEFAULT_PLAY_THRESHOLD_SEC,
        stale_threshold_sec: int = STALE_THRESHOLD_SEC,
        pause_grace_sec: int = _DEFAULT_PAUSE_GRACE_SEC,
        save_attempt: SaveSessionCallback | None = None,
        source_id: str = "legacy",
        source_name: str = "Legacy environment source",
        supports_playback_report: bool = False,
        checkpoint_interval_sec: int = _DEFAULT_CHECKPOINT_INTERVAL_SEC,
    ):
        self._sessions: dict[str, PlaybackSession] = {}
        self._save_session = save_session
        self.play_threshold_sec = play_threshold_sec
        self.stale_threshold_sec = stale_threshold_sec
        self.pause_grace_sec = pause_grace_sec
        self._save_attempt = save_attempt
        self.source_id = source_id
        self.source_name = source_name
        self.supports_playback_report = supports_playback_report
        self.checkpoint_interval_sec = checkpoint_interval_sec

    def set_playback_report_supported(self, supported: bool) -> None:
        """Use playback-report timing when the server advertises it."""
        self.supports_playback_report = bool(supported)

    def now_playing(self) -> list[dict]:
        """Return copies of unpaused sessions for display endpoints."""
        return [
            dict(session)
            for session in self._sessions.values()
            if not session.get("paused")
        ]

    def active_count(self) -> int:
        """Count unpaused sessions."""
        return sum(
            1 for session in self._sessions.values() if not session.get("paused")
        )

    def discard_user(self, username: str) -> set[str]:
        """Forget one user's active sessions without persisting them.

        Returned session IDs let the write boundary suppress commits that were
        already queued before a privacy deletion acquired its mutation lock.
        """
        discarded: set[str] = set()
        for player_id, session in list(self._sessions.items()):
            if session.get("username") != username:
                continue
            session["discarded"] = True
            session_id = session.get("session_id")
            if session_id:
                discarded.add(str(session_id))
            self._sessions.pop(player_id, None)
        return discarded

    async def finalize_session(self, player_id: str) -> None:
        if player_id not in self._sessions:
            return

        session = self._sessions[player_id]
        duration = session.get("active_duration_sec", 0.0)
        if duration >= self.play_threshold_sec:
            await self._commit_session(session, int(duration), finalized=True)
        elif self._save_attempt is not None:
            await self._persist(
                self._save_attempt,
                {**self._write_payload(session, int(duration), finalized=True), "outcome": "short_play"},
            )
        self._sessions.pop(player_id, None)

    @staticmethod
    async def _persist(callback: SaveSessionCallback, payload: PlaybackWrite) -> None:
        try:
            await callback(payload)
        except PlaybackPersistenceError:
            raise
        except Exception as exc:
            raise PlaybackPersistenceError("Playback persistence failed") from exc

    async def _commit_session(
        self,
        session: PlaybackSession,
        duration_sec: int,
        *,
        finalized: bool,
    ) -> None:
        await self._persist(
            self._save_session, self._write_payload(session, duration_sec, finalized=finalized)
        )

    @staticmethod
    def _write_payload(session: PlaybackSession, duration_sec: int, *, finalized: bool) -> PlaybackWrite:
        # Anchor played_at to active listening, excluding any trailing idle gap.
        instant = session["last_active_at"].isoformat()
        return {
            **{key: session[key] for key in PlaybackMetadata.__annotations__},
            "session_id": session["session_id"],
            "duration_confidence": session["duration_confidence"],
            "duration_sec": duration_sec,
            "last_seen_at": instant,
            "finalized": finalized,
            "finalized_at": instant if finalized else None,
            "checkpointed_at": instant,
        }

    async def _maybe_commit_active_session(self, player_id: str) -> None:
        session = self._sessions.get(player_id)
        if not session:
            return

        duration = session.get("active_duration_sec", 0.0)
        if duration < self.play_threshold_sec:
            return
        last_checkpoint = session.get("last_checkpoint_duration_sec")
        if session.get("committed") and (
            last_checkpoint is not None
            and duration - last_checkpoint < self.checkpoint_interval_sec
            and not session.get("artist_metadata_changed")
        ):
            return

        await self._commit_session(session, int(duration), finalized=False)
        # Mark the checkpoint only after persistence so failures remain retryable.
        session["committed"] = True
        session["last_checkpoint_duration_sec"] = duration
        session["artist_metadata_changed"] = False

    async def finalize_all(self) -> None:
        errors: list[Exception] = []
        for player_id in list(self._sessions.keys()):
            try:
                await self.finalize_session(player_id)
            except Exception as exc:
                errors.append(exc)
        if errors:
            raise SessionFinalizationError(
                f"Failed to finalize {len(errors)} playback sessions"
            )

    def _normalize_entries(self, entries) -> list[PlaybackObservation]:
        if isinstance(entries, PlaybackObservation):
            return [entries]
        if isinstance(entries, dict):
            return [PlaybackObservation.from_mapping(entries)]
        if isinstance(entries, list):
            return [
                entry
                if isinstance(entry, PlaybackObservation)
                else PlaybackObservation.from_mapping(entry)
                for entry in entries
                if isinstance(entry, (dict, PlaybackObservation))
            ]
        return []

    def _session_from_entry(
        self,
        entry: PlaybackObservation,
        current_time: datetime,
    ) -> PlaybackSession:
        position_ms = self._position_ms(entry)
        return {
            "session_id": uuid.uuid4().hex,
            "first_seen_at": current_time,
            "last_seen_at": current_time,
            "last_active_at": current_time,
            "active_duration_sec": 0.0,
            "last_position_ms": position_ms,
            "track_duration_sec": entry.duration_sec,
            "duration_confidence": (
                "reported"
                if self._has_playback_report(entry) and position_ms is not None
                else "estimated"
            ),
            "username": entry.username,
            "client_name": entry.player_name,
            "track_id": entry.track_id,
            "title": entry.title,
            "artist": entry.artist,
            "artist_id": entry.artist_id,
            "artists": entry.artist_mappings() or None,
            "album": entry.album,
            "album_id": entry.album_id,
            "is_transcoding": 1 if entry.transcoded_content_type else 0,
            "paused": False,
            "source_id": self.source_id,
            "source_name": self.source_name,
        }

    @staticmethod
    def _position_ms(entry: PlaybackObservation) -> float | None:
        value = entry.position_ms
        if isinstance(value, bool):
            return None
        try:
            position = float(value)
        except (TypeError, ValueError):
            return None
        return position if position >= 0 else None

    @staticmethod
    def _playback_rate(entry: PlaybackObservation) -> float:
        value = entry.playback_rate
        if isinstance(value, bool):
            return 1.0
        try:
            rate = float(value)
        except (TypeError, ValueError):
            return 1.0
        return rate if rate > 0 else 1.0

    def _has_playback_report(self, entry: PlaybackObservation) -> bool:
        return self.supports_playback_report and entry.state is not None

    def _is_playing(self, entry: PlaybackObservation) -> bool:
        if self.supports_playback_report:
            state = entry.state
            if isinstance(state, str):
                return state.lower() in {"starting", "playing"}
        return bool(entry.is_playing)

    def _is_terminal_state(self, entry: PlaybackObservation) -> bool:
        if not self.supports_playback_report:
            return False
        state = entry.state
        return isinstance(state, str) and state.lower() in TERMINAL_PLAYBACK_STATES

    def _mark_unobserved_gap(
        self,
        session: PlaybackSession,
        current_time: datetime,
    ) -> bool:
        last_seen = session.get("last_seen_at") or session["last_active_at"]
        if (current_time - last_seen).total_seconds() <= self.stale_threshold_sec:
            return False
        session["duration_confidence"] = "lower_bound"
        return True

    def _active_delta(
        self,
        session: PlaybackSession,
        entry: PlaybackObservation,
        current_time: datetime,
    ) -> float:
        wall_delta = (current_time - session["last_active_at"]).total_seconds()
        if wall_delta <= 0:
            return 0.0

        if self._mark_unobserved_gap(session, current_time):
            # A delayed successful poll cannot prove that playback continued
            # throughout an outage. Exclude the whole unobserved interval and
            # retain a lower-bound marker for every later checkpoint/finalize.
            return 0.0

        current_position = self._position_ms(entry)
        previous_position = session.get("last_position_ms")
        if (
            self._has_playback_report(entry)
            and current_position is not None
            and previous_position is not None
        ):
            if session.get("duration_confidence") != "lower_bound":
                session["duration_confidence"] = "reported"
            progress_ms = current_position - previous_position
            if progress_ms == 0:
                # Position snapshots can stay unchanged between infrequent
                # client reports (Navidrome UI defaults to one per minute).
                # The explicit playing state still observes this wall-clock
                # interval as active; treating it as paused severely undercounts
                # a collector that polls more often than the client reports.
                return wall_delta
            if progress_ms < 0:
                # A backwards seek still consumed wall-clock listening time;
                # do not count media position twice.
                return wall_delta
            reported_delta = progress_ms / 1000 / self._playback_rate(entry)
            # A large forward seek must not be counted as listened time.
            if reported_delta > wall_delta * 2 + 2:
                return wall_delta
            return min(reported_delta, wall_delta)

        if session.get("duration_confidence") != "lower_bound":
            session["duration_confidence"] = "estimated"
        return wall_delta

    def _is_repeat_wrap_around(
        self,
        session: PlaybackSession,
        entry: PlaybackObservation,
        current_time: datetime,
    ) -> tuple[bool, float, float]:
        """Detect a single-track repeat loop wrapping back near track start."""
        if not self.supports_playback_report:
            return False, 0.0, 0.0
        previous_position = session.get("last_position_ms")
        current_position = self._position_ms(entry)
        if previous_position is None or current_position is None:
            return False, 0.0, 0.0
        wall_delta = (current_time - session["last_active_at"]).total_seconds()
        if wall_delta <= 0 or wall_delta > self.stale_threshold_sec:
            return False, 0.0, 0.0
        track_duration_sec = entry.duration_sec or session.get("track_duration_sec")
        min_drop_ms = max(self.play_threshold_sec * 1000, 30_000)
        if track_duration_sec is not None and track_duration_sec > 0:
            min_drop_ms = min(min_drop_ms, max(track_duration_sec * 500, 10_000))
        if previous_position - current_position < min_drop_ms:
            return False, 0.0, 0.0
        rate = self._playback_rate(entry)
        if (current_position / rate) > 25_000:
            return False, 0.0, 0.0
        if (
            track_duration_sec is not None
            and track_duration_sec > 0
            and previous_position < track_duration_sec * 500
        ):
            return False, 0.0, 0.0
        remaining_before_wrap = (
            max(0.0, (track_duration_sec * 1000 - previous_position) / 1000)
            if track_duration_sec is not None and track_duration_sec > 0
            else 0.0
        )
        if track_duration_sec is not None and track_duration_sec > 0:
            if (remaining_before_wrap + current_position / 1000) / rate > wall_delta + 15.0:
                return False, 0.0, 0.0
        head_sec = min((current_position / 1000) / rate, wall_delta)
        tail_sec = min(
            remaining_before_wrap / rate,
            max(0.0, wall_delta - head_sec),
        )
        if session.get("active_duration_sec", 0.0) + tail_sec < self.play_threshold_sec:
            return False, 0.0, 0.0
        return True, tail_sec, head_sec

    async def process_poll(self, entries, current_time: datetime) -> None:
        # Paused players stay out of this set so repeated pause polls still expire.
        actively_seen_player_ids: set[str] = set()

        for entry in self._normalize_entries(entries):
            player_id_raw = entry.player_id
            if player_id_raw is None:
                continue

            player_id = str(player_id_raw)
            track_id = entry.track_id

            session = self._sessions.get(player_id)
            if session is not None and session["track_id"] == track_id:
                artists = entry.artist_mappings()
                if artists and artists != session.get("artists"):
                    session["artists"] = artists
                    session["artist_metadata_changed"] = True

            if self._is_terminal_state(entry):
                # stopped/expired end the session at once; do not linger in
                # the pause grace window after playback actually ended.
                if player_id in self._sessions:
                    self._mark_unobserved_gap(self._sessions[player_id], current_time)
                await self.finalize_session(player_id)
                continue

            if track_id is None:
                continue

            is_playing = self._is_playing(entry)

            if not is_playing:
                # A pause updates visibility without advancing listen duration.
                if (
                    player_id in self._sessions
                    and self._sessions[player_id]["track_id"] == track_id
                ):
                    session = self._sessions[player_id]
                    self._mark_unobserved_gap(session, current_time)
                    session["last_seen_at"] = current_time
                    session["paused"] = True
                    if session.get("artist_metadata_changed"):
                        await self._maybe_commit_active_session(player_id)
                continue

            actively_seen_player_ids.add(player_id)

            if player_id in self._sessions:
                if self._sessions[player_id]["track_id"] == track_id:
                    session = self._sessions[player_id]
                    if entry.duration_sec is not None and session.get("track_duration_sec") is None:
                        session["track_duration_sec"] = entry.duration_sec
                    if session.get("paused"):
                        # Resume from this timestamp so the idle gap is excluded.
                        session["last_active_at"] = current_time
                        session["last_position_ms"] = self._position_ms(entry)
                        session["paused"] = False
                        session["last_seen_at"] = current_time
                        await self._maybe_commit_active_session(player_id)
                    else:
                        wrapped, tail_sec, head_sec = self._is_repeat_wrap_around(
                            session, entry, current_time
                        )
                        if wrapped:
                            prev_duration = session["active_duration_sec"]
                            prev_last_active = session["last_active_at"]
                            if tail_sec > 0:
                                session["active_duration_sec"] = prev_duration + tail_sec
                                session["last_active_at"] = min(
                                    current_time,
                                    prev_last_active + timedelta(seconds=tail_sec),
                                )
                            try:
                                await self.finalize_session(player_id)
                            except Exception:
                                session["active_duration_sec"] = prev_duration
                                session["last_active_at"] = prev_last_active
                                raise
                            new_session = self._session_from_entry(entry, current_time)
                            if head_sec > 0:
                                new_session["active_duration_sec"] = head_sec
                            self._sessions[player_id] = new_session
                            await self._maybe_commit_active_session(player_id)
                        else:
                            delta = self._active_delta(session, entry, current_time)
                            if delta > 0:
                                session["active_duration_sec"] += delta
                            session["last_active_at"] = current_time
                            session["last_position_ms"] = self._position_ms(entry)
                            session["last_seen_at"] = current_time
                            await self._maybe_commit_active_session(player_id)
                else:
                    self._mark_unobserved_gap(self._sessions[player_id], current_time)
                    await self.finalize_session(player_id)
                    self._sessions[player_id] = self._session_from_entry(entry, current_time)
            else:
                self._sessions[player_id] = self._session_from_entry(entry, current_time)

        stale_players: list[str] = []
        for pid, session in self._sessions.items():
            if pid in actively_seen_player_ids:
                continue
            last_active = session.get("last_active_at") or session["last_seen_at"]
            time_since_active = (current_time - last_active).total_seconds()
            if time_since_active < self.pause_grace_sec:
                # Keep the session during grace; the next active poll starts a new interval.
                session["paused"] = True
                session["last_seen_at"] = current_time
                continue
            stale_players.append(pid)

        for pid in stale_players:
            if pid not in self._sessions:
                continue
            self._mark_unobserved_gap(self._sessions[pid], current_time)
            await self.finalize_session(pid)
