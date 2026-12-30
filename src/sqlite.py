"""Shared SQLite connection policy for the single-host application."""

from contextlib import asynccontextmanager
from contextvars import ContextVar

import aiosqlite

from src.artist_credits import artist_credits

SQLITE_BUSY_TIMEOUT_MS = 5_000
_ALBUM_RUN_MAX_SPAN_SEC = 5400
_active_read_connection: ContextVar[tuple[str, aiosqlite.Connection] | None] = ContextVar(
    "active_sqlite_read_connection", default=None
)


class AlbumRunCandidateAgg:
    """O(1)-memory SQLite aggregate detecting 3 plays within 5400s in DESC order.

    Fail-safe: if timestamps ever arrive out of non-increasing order, returns 1 so
    the caller falls back to the exact chronological album-run scan.
    """

    __slots__ = ("_e1", "_e2", "_found")

    def __init__(self) -> None:
        self._e1: int | None = None
        self._e2: int | None = None
        self._found = 0

    def step(self, epoch: int | None) -> None:
        if self._found or epoch is None:
            return
        e1 = self._e1
        if e1 is not None:
            e2 = self._e2
            if epoch > e1 or (e2 is not None and e2 - epoch <= _ALBUM_RUN_MAX_SPAN_SEC):
                self._found = 1
                return
            self._e2 = e1
        self._e1 = epoch

    def finalize(self) -> int:
        return self._found


@asynccontextmanager
async def connect_db(path: str, *, initialize: bool = False):
    """Open a connection with the application's SQLite pragmas."""

    active = _active_read_connection.get()
    if not initialize and active is not None and active[0] == str(path):
        yield active[1]
        return

    async with aiosqlite.connect(
        path,
        timeout=SQLITE_BUSY_TIMEOUT_MS / 1_000,
    ) as db:
        await db.create_function("artist_credits", 3, artist_credits, deterministic=True)
        await db._execute(
            db._conn.create_aggregate,
            "album_run_candidate",
            1,
            AlbumRunCandidateAgg,
        )
        await db.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
        await db.execute("PRAGMA foreign_keys = ON")
        if initialize:
            await db.execute("PRAGMA journal_mode = WAL")
        await db.execute("PRAGMA synchronous = NORMAL")
        yield db


@asynccontextmanager
async def read_snapshot(path: str):
    """Reuse one read transaction across nested query helpers in this task."""

    normalized_path = str(path)
    if _active_read_connection.get() is not None:
        raise RuntimeError("nested SQLite read snapshots are not supported")
    async with connect_db(normalized_path) as db:
        await db.execute("BEGIN")
        token = _active_read_connection.set((normalized_path, db))
        try:
            yield db
        finally:
            _active_read_connection.reset(token)
            await db.rollback()
