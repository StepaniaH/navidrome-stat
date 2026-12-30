"""CRUD helpers for configured Navidrome servers."""

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import aiosqlite

from src import config
from src.core_types import ServerConfig
from src.secretbox import encrypt, is_encrypted, read_key_if_present, unwrap
from src.sqlite import connect_db

logger = logging.getLogger(__name__)


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


def _decrypt_credential(value: str | None, key: bytes | None, path: str) -> str:
    """Open a stored credential, degrading to empty on any failure."""
    if not value:
        return ""
    if not is_encrypted(value):
        logger.error("Saved credential is not encrypted (type=%s)", type(value).__name__)
        return ""
    if key is None:
        return ""
    decrypted = unwrap(value, key, db_path=path)
    if not decrypted:
        logger.error("Saved credential decryption failed")
    return decrypted


def _read_key_safely(path: str) -> bytes | None:
    try:
        return read_key_if_present(path)
    except Exception:
        return None


async def list_servers(
    db_path: str | None = None,
    *,
    include_secrets: bool = True,
):
    path = _path(db_path)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, display_name, url, username, password, enabled, "
            "backfill_playlist_id FROM servers ORDER BY created_at, id"
        ) as cursor:
            rows = [dict(row) for row in await cursor.fetchall()]
    key = _read_key_safely(path) if (include_secrets and any(r["password"] for r in rows)) else None
    for row in rows:
        raw_password = row["password"]
        row["password_configured"] = bool(raw_password)
        row["password"] = (
            _decrypt_credential(raw_password, key, path) if include_secrets else ""
        )
    return rows


async def list_server_options(db_path: str | None = None) -> list[dict[str, str]]:
    """Return the non-sensitive server identity used by statistics views."""
    path = _path(db_path)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, display_name FROM servers ORDER BY created_at, id"
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]


async def get_server(
    server_id: str,
    db_path: str | None = None,
    *,
    include_secrets: bool = True,
):
    path = _path(db_path)
    async with connect_db(path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, display_name, url, username, password, enabled, "
            "backfill_playlist_id FROM servers WHERE id = ?",
            (server_id,),
        ) as cursor:
            row = await cursor.fetchone()
    if row is None:
        return None
    record = dict(row)
    raw_password = record["password"]
    record["password_configured"] = bool(raw_password)
    if include_secrets and raw_password:
        key = _read_key_safely(path)
        record["password"] = _decrypt_credential(raw_password, key, path)
    else:
        record["password"] = ""
    return record


async def get_server_raw_password(
    server_id: str,
    db_path: str | None = None,
) -> str | None:
    """Return the raw stored password column without decrypting, or None if absent."""
    path = _path(db_path)
    if not Path(path).is_file():
        return None
    try:
        async with connect_db(path) as db:
            async with db.execute(
                "SELECT password FROM servers WHERE id = ?",
                (server_id,),
            ) as cursor:
                row = await cursor.fetchone()
    except Exception:
        return None
    return str(row[0]) if row and row[0] is not None else None


async def save_server(
    server: ServerConfig | Mapping[str, Any],
    db_path: str | None = None,
    *,
    raw_password: str | None = None,
) -> None:
    server = server if isinstance(server, ServerConfig) else ServerConfig.from_mapping(server)
    path = _path(db_path)
    now = datetime.now(timezone.utc).isoformat()
    stored_password = (
        raw_password
        if raw_password is not None
        else encrypt(server.password, db_path=path)
    )
    async with connect_db(path) as db:
        await db.execute(
            """
            INSERT INTO servers (id, display_name, url, username, password, enabled, backfill_playlist_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET display_name=excluded.display_name,
                url=excluded.url, username=excluded.username, password=excluded.password,
                enabled=excluded.enabled, backfill_playlist_id=excluded.backfill_playlist_id,
                updated_at=excluded.updated_at
        """,
            (
                server.id,
                server.display_name,
                server.url,
                server.username,
                stored_password,
                int(server.enabled),
                server.backfill_playlist_id,
                now,
                now,
            ),
        )
        await db.commit()


async def delete_server(server_id: str, db_path: str | None = None) -> bool:
    path = _path(db_path)
    async with connect_db(path) as db:
        cursor = await db.execute("DELETE FROM servers WHERE id = ?", (server_id,))
        await db.commit()
        return cursor.rowcount > 0
