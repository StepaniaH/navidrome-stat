"""Managed scoped viewer tokens and session-generation revocation state."""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from src import config
from src.schema import get_meta_value, set_meta_value
from src.sqlite import connect_db

SESSION_GENERATION_META_KEY = "session_generation"
VIEWER_TOKEN_PREFIX = "nsv_"


class AuthStoreUnavailableError(RuntimeError):
    """Raised when the persistent authentication store cannot be read."""


@dataclass(frozen=True, slots=True)
class ManagedViewerToken:
    """Immutable cached representation of a managed viewer token."""

    id: str
    name: str
    token_hash: str
    token_preview: str
    source_id: str | None
    username: str | None
    created_at: str


_CACHE_GUARD = threading.RLock()
_CACHE_EPOCH = 0
_AUTH_STORE_CACHE: dict[
    str,
    tuple[int, tuple[Any, ...], tuple[ManagedViewerToken, ...], int],
] = {}


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


def hash_viewer_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of a raw managed viewer token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def format_token_preview(raw_token: str) -> str:
    """Return a non-sensitive preview of a generated viewer token."""
    return f"{raw_token[:8]}…{raw_token[-4:]}"


def _file_sig(path: str, *, required: bool = False) -> tuple[int, int] | None:
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if required:
            raise AuthStoreUnavailableError(
                "Authentication store temporarily unavailable"
            ) from exc
        return None
    return (st.st_mtime_ns, st.st_size)


def _db_stat_signature(abs_path: str) -> tuple[Any, ...]:
    return (_file_sig(abs_path, required=True), _file_sig(abs_path + "-wal"))


def invalidate_auth_store_cache(db_path: str | None = None) -> None:
    """Invalidate cached viewer tokens and session generation."""
    global _CACHE_EPOCH
    with _CACHE_GUARD:
        _CACHE_EPOCH += 1
        if db_path is None:
            _AUTH_STORE_CACHE.clear()
        else:
            _AUTH_STORE_CACHE.pop(os.path.abspath(db_path), None)


def _is_missing_table_error(exc: sqlite3.OperationalError) -> bool:
    return "no such table" in str(exc).lower()


def _read_auth_store_sync(abs_path: str) -> tuple[tuple[ManagedViewerToken, ...], int]:
    if not Path(abs_path).is_file():
        return (), 1
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(abs_path, timeout=5.0)
        generation = 1
        try:
            row = conn.execute(
                "SELECT value FROM schema_meta WHERE key = ?",
                (SESSION_GENERATION_META_KEY,),
            ).fetchone()
            if row is not None:
                parsed = int(row[0])
                if parsed >= 1:
                    generation = parsed
        except sqlite3.OperationalError as exc:
            if not _is_missing_table_error(exc):
                raise
            generation = 1
        except (ValueError, TypeError):
            generation = 1

        tokens: list[ManagedViewerToken] = []
        try:
            rows = conn.execute(
                """
                SELECT id, name, token_hash, token_preview, source_id, username, created_at
                FROM viewer_tokens
                ORDER BY created_at ASC, id ASC
                """
            ).fetchall()
            for row in rows:
                tokens.append(
                    ManagedViewerToken(
                        id=str(row[0]),
                        name=str(row[1]),
                        token_hash=str(row[2]),
                        token_preview=str(row[3]),
                        source_id=str(row[4]) if row[4] else None,
                        username=str(row[5]) if row[5] else None,
                        created_at=str(row[6]),
                    )
                )
        except sqlite3.OperationalError as exc:
            if not _is_missing_table_error(exc):
                raise
            tokens = []
        return tuple(tokens), generation
    except FileNotFoundError:
        return (), 1
    except (sqlite3.Error, OSError) as exc:
        if not Path(abs_path).is_file():
            return (), 1
        raise AuthStoreUnavailableError(
            "Authentication store temporarily unavailable"
        ) from exc
    finally:
        if conn is not None:
            conn.close()


def load_auth_store(
    db_path: str | None = None,
) -> tuple[tuple[ManagedViewerToken, ...], int]:
    """Return ``(managed_viewer_tokens, session_generation)`` using a lightweight cache."""
    abs_path = os.path.abspath(_path(db_path))
    stat_sig = _db_stat_signature(abs_path)
    if stat_sig[0] is None:
        return (), 1
    with _CACHE_GUARD:
        cached = _AUTH_STORE_CACHE.get(abs_path)
        if cached is not None and cached[0] == _CACHE_EPOCH and cached[1] == stat_sig:
            return cached[2], cached[3]
        epoch = _CACHE_EPOCH

    tokens, generation = _read_auth_store_sync(abs_path)
    with _CACHE_GUARD:
        if _CACHE_EPOCH == epoch:
            _AUTH_STORE_CACHE[abs_path] = (epoch, _db_stat_signature(abs_path), tokens, generation)
    return tokens, generation


def get_session_generation(db_path: str | None = None) -> int:
    """Return the active browser session generation counter."""
    _, generation = load_auth_store(db_path)
    return generation


async def _ensure_viewer_tokens_table(db: aiosqlite.Connection) -> None:
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS viewer_tokens (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            token_preview TEXT NOT NULL,
            source_id TEXT,
            username TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


async def list_viewer_tokens(db_path: str | None = None) -> list[dict[str, Any]]:
    """Return public metadata for all managed viewer tokens (never secrets or hashes)."""
    path = _path(db_path)
    if not Path(path).is_file():
        return []
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'viewer_tokens'"
        ) as cursor:
            if await cursor.fetchone() is None:
                return []
        async with db.execute(
            """
            SELECT id, name, token_preview, source_id, username, created_at
            FROM viewer_tokens
            ORDER BY created_at ASC, id ASC
            """
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]


def _reserved_tokens() -> set[str]:
    reserved: set[str] = set()
    for env_name in (
        "STATS_API_TOKEN",
        "STATS_READ_ONLY_TOKEN",
        "LISTENBRAINZ_INGEST_TOKEN",
    ):
        val = (os.getenv(env_name) or "").strip()
        if val:
            reserved.add(val)
    return reserved


async def create_viewer_token(
    *,
    name: str,
    source_id: str | None = None,
    username: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Create and persist a new scoped read-only viewer token."""
    cleaned_name = name.strip()
    if not cleaned_name or len(cleaned_name) > 128:
        raise ValueError("name must be between 1 and 128 characters")
    cleaned_source_id = (source_id or "").strip() or None
    cleaned_username = (username or "").strip() or None

    reserved = _reserved_tokens()
    raw_token = f"{VIEWER_TOKEN_PREFIX}{secrets.token_urlsafe(24)}"
    while raw_token in reserved:
        raw_token = f"{VIEWER_TOKEN_PREFIX}{secrets.token_urlsafe(24)}"

    token_id = uuid.uuid4().hex
    digest = hash_viewer_token(raw_token)
    preview = format_token_preview(raw_token)
    created_at = datetime.now(timezone.utc).isoformat()

    path = _path(db_path)
    async with connect_db(path) as db:
        await _ensure_viewer_tokens_table(db)
        await db.execute(
            """
            INSERT INTO viewer_tokens (
                id, name, token_hash, token_preview, source_id, username, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                token_id,
                cleaned_name,
                digest,
                preview,
                cleaned_source_id,
                cleaned_username,
                created_at,
            ),
        )
        await db.commit()
    invalidate_auth_store_cache(path)
    return {
        "id": token_id,
        "name": cleaned_name,
        "token": raw_token,
        "token_preview": preview,
        "source_id": cleaned_source_id,
        "username": cleaned_username,
        "created_at": created_at,
    }


async def delete_viewer_token(token_id: str, db_path: str | None = None) -> bool:
    """Revoke and delete a managed viewer token by ID."""
    path = _path(db_path)
    if not Path(path).is_file():
        return False
    async with connect_db(path) as db:
        async with db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'viewer_tokens'"
        ) as cursor:
            if await cursor.fetchone() is None:
                return False
        cursor = await db.execute("DELETE FROM viewer_tokens WHERE id = ?", (token_id,))
        await db.commit()
        deleted = cursor.rowcount > 0
    if deleted:
        invalidate_auth_store_cache(path)
    return deleted


async def increment_session_generation(db_path: str | None = None) -> int:
    """Bump ``session_generation`` in ``schema_meta`` to revoke all browser sessions."""
    path = _path(db_path)
    async with connect_db(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            raw = await get_meta_value(db, SESSION_GENERATION_META_KEY)
            try:
                current = max(1, int(raw)) if raw is not None else 1
            except ValueError:
                current = 1
            next_gen = current + 1
            await set_meta_value(db, SESSION_GENERATION_META_KEY, str(next_gen))
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
    invalidate_auth_store_cache(path)
    return next_gen
