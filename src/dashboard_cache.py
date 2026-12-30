"""Process-local cache for immutable dashboard snapshots."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime, timezone
from typing import Any

from src.runtime_state import runtime_state
from src.windows import _played_at_to_local_datetime, resolve_timezone


def _extract_event_year(
    played_at: str | datetime | None,
    tz=timezone.utc,
) -> int | None:
    if played_at is None:
        return None
    if isinstance(played_at, datetime):
        if played_at.tzinfo is None:
            return played_at.replace(tzinfo=timezone.utc).astimezone(tz).year
        return played_at.astimezone(tz).year
    if isinstance(played_at, str):
        parsed = _played_at_to_local_datetime(played_at, tz)
        return parsed.year if parsed is not None else None
    return None


def _normalize_event_instants(
    played_at: str | datetime | Iterable[str | datetime | None] | None,
) -> list[str | datetime | None] | None:
    if played_at is None:
        return None
    if isinstance(played_at, (str, datetime)):
        return [played_at]
    items = list(played_at)
    return items if items else None


class DashboardSnapshotCache:
    def __init__(self, ttl_sec: int = 60, max_entries: int = 64):
        self.ttl_sec = ttl_sec
        self.max_entries = max_entries
        self._entries: OrderedDict[tuple, tuple[float, dict[str, Any]]] = OrderedDict()
        self._inflight: dict[
            tuple,
            tuple[asyncio.Task[dict[str, Any]], int],
        ] = {}
        self._generation = 0
        self._lock = asyncio.Lock()

    @staticmethod
    def _review_timezone(key: tuple):
        if len(key) >= 4 and isinstance(key[3], str):
            try:
                return resolve_timezone(key[3])
            except ValueError:
                return timezone.utc
        return timezone.utc

    @classmethod
    def _should_evict_for_play(
        cls,
        key: tuple,
        instants: list[str | datetime | None] | None,
        *,
        cached_value: dict[str, Any] | None = None,
        affects_recorded_years: bool = True,
    ) -> bool:
        if not key:
            return True
        if key[0] != "review":
            return True
        if instants is None or len(key) < 2 or not isinstance(key[1], int):
            return True
        entry_year = key[1]
        tz = cls._review_timezone(key)
        recorded_years = (
            cached_value.get("recorded_years")
            if isinstance(cached_value, dict)
            else None
        )
        available_years = (
            cached_value.get("available_years")
            if isinstance(cached_value, dict)
            else None
        )
        for instant in instants:
            event_year = _extract_event_year(instant, tz)
            if event_year is None:
                return True
            if not affects_recorded_years:
                if abs(entry_year - event_year) <= 1:
                    return True
                continue
            if entry_year >= event_year or abs(entry_year - event_year) <= 1:
                return True
            if (
                recorded_years is None
                or available_years is None
                or event_year not in recorded_years
                or event_year not in available_years
            ):
                return True
        return False

    async def get_or_create(
        self,
        key: tuple,
        factory: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        async with self._lock:
            cached = self._entries.get(key)
            now = time.monotonic()
            if cached is not None and cached[0] > now:
                self._entries.move_to_end(key)
                runtime_state.record_dashboard_cache_hit()
                return cached[1]
            self._entries.pop(key, None)
            inflight = self._inflight.get(key)
            if inflight is None:
                runtime_state.record_dashboard_cache_miss()
                generation = self._generation
                task = asyncio.create_task(factory())
                self._inflight[key] = (task, generation)
            else:
                runtime_state.record_dashboard_cache_shared()
                task, generation = inflight

        try:
            value = await asyncio.shield(task)
        except asyncio.CancelledError:
            # Keep the shared factory running if one waiter is cancelled.
            raise
        except Exception:
            async with self._lock:
                if self._inflight.get(key) == (task, generation):
                    self._inflight.pop(key, None)
            raise

        async with self._lock:
            if self._inflight.get(key) == (task, generation):
                self._inflight.pop(key, None)
                if generation == self._generation:
                    self._entries[key] = (time.monotonic() + self.ttl_sec, value)
                    self._entries.move_to_end(key)
                    while len(self._entries) > self.max_entries:
                        self._entries.popitem(last=False)
        return value

    async def invalidate_for_play(
        self,
        played_at: str | datetime | Iterable[str | datetime | None] | None = None,
        *,
        affects_recorded_years: bool = True,
    ) -> None:
        instants = _normalize_event_instants(played_at)
        async with self._lock:
            for key in [
                existing
                for existing, (_exp, val) in self._entries.items()
                if self._should_evict_for_play(
                    existing,
                    instants,
                    cached_value=val,
                    affects_recorded_years=affects_recorded_years,
                )
            ]:
                self._entries.pop(key, None)
            for key in [
                existing
                for existing in self._inflight
                if self._should_evict_for_play(
                    existing,
                    instants,
                    cached_value=None,
                    affects_recorded_years=affects_recorded_years,
                )
            ]:
                self._inflight.pop(key, None)

    async def invalidate(self) -> None:
        async with self._lock:
            self._generation += 1
            self._entries.clear()
            self._inflight.clear()


dashboard_snapshot_cache = DashboardSnapshotCache()
