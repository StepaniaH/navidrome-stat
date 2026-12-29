"""Persist and resolve Navidrome source configuration.

Non-empty request values override environment variables, which override saved
SQLite values. Saved passwords are never returned by GET endpoints or logged.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional
from urllib.parse import urlparse

from src import config
from src.schema import LEGACY_SOURCE_ID, set_meta_value
from src.secretbox import decrypt, encrypt, is_encrypted, read_key_if_present
from src.sqlite import connect_db

logger = logging.getLogger(__name__)

SOURCE_URL_KEY = "source_url"
SOURCE_USER_KEY = "source_user"
SOURCE_PASSWORD_KEY = "source_password"

ENV_URL = "NAVIDROME_URL"
ENV_USER = "NAVIDROME_USER"
ENV_PASS = "NAVIDROME_PASS"


def _path(db_path: str | None = None) -> str:
    return config.DATABASE_PATH if db_path is None else db_path


def _decrypt_saved_password(value: Optional[str], key: Optional[bytes]) -> Optional[str]:
    if not value:
        return None
    if not is_encrypted(value):
        logger.error("Saved credential is not encrypted (key=%s)", SOURCE_PASSWORD_KEY)
        return None
    try:
        return decrypt(value, key)
    except Exception as exc:
        logger.error("Saved credential decryption failed (type=%s)", type(exc).__name__)
        return None


async def get_saved_source_config(
    db_path: str | None = None,
) -> dict[str, Optional[str]]:
    """Return saved source config from the DB; keys are None when unsaved."""
    path = _path(db_path)
    async with connect_db(path) as db:
        async with db.execute(
            "SELECT key, value FROM schema_meta WHERE key IN (?, ?, ?)",
            (SOURCE_URL_KEY, SOURCE_USER_KEY, SOURCE_PASSWORD_KEY),
        ) as cursor:
            saved = dict(await cursor.fetchall())
    try:
        key = read_key_if_present(path)
    except Exception:
        key = None
    return {
        "url": saved.get(SOURCE_URL_KEY),
        "user": saved.get(SOURCE_USER_KEY),
        "password": _decrypt_saved_password(saved.get(SOURCE_PASSWORD_KEY), key),
    }


async def set_saved_source_config(
    url: str,
    user: str,
    password: Optional[str] = None,
    db_path: str | None = None,
) -> None:
    """Persist url and user; password only updates when a non-empty value is supplied."""
    path = _path(db_path)
    async with connect_db(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            await set_meta_value(db, SOURCE_URL_KEY, url)
            await set_meta_value(db, SOURCE_USER_KEY, user)
            if password:
                await set_meta_value(db, SOURCE_PASSWORD_KEY, encrypt(password, db_path=path))
            await db.commit()
        except BaseException:
            await db.rollback()
            raise


async def replace_saved_source_config(
    *,
    url: Optional[str],
    user: Optional[str],
    password: Optional[str],
    db_path: str | None = None,
) -> None:
    """Atomically replace the saved tuple, deleting fields set to None."""
    path = _path(db_path)
    stored_password = encrypt(password, db_path=path) if password else None
    values = {
        SOURCE_URL_KEY: url,
        SOURCE_USER_KEY: user,
        SOURCE_PASSWORD_KEY: stored_password,
    }
    async with connect_db(path) as db:
        await db.execute("BEGIN IMMEDIATE")
        try:
            for key, value in values.items():
                if value is None:
                    await db.execute("DELETE FROM schema_meta WHERE key = ?", (key,))
                else:
                    await set_meta_value(db, key, value)
            await db.commit()
        except BaseException:
            await db.rollback()
            raise


async def credentials_for_source(
    source_id: str,
    db_path: str | None = None,
) -> Optional[dict[str, str]]:
    """Resolve upstream credentials for a saved server or the legacy fallback."""
    from src.server_registry import get_server

    server = await get_server(source_id, db_path=db_path)
    if server is not None:
        if not all((server.get("url"), server.get("username"), server.get("password"))):
            return None
        return {
            "url": server["url"],
            "user": server["username"],
            "password": server["password"],
        }
    if source_id == LEGACY_SOURCE_ID:
        effective = await resolve_effective_source_config(db_path=db_path)
        if has_full_config(effective):
            return {
                "url": effective["url"] or "",
                "user": effective["user"] or "",
                "password": effective["password"] or "",
            }
    return None


def validate_source_url(url: Optional[str]) -> str:
    """Validate URL scheme is http/https and return normalized URL."""
    if not url or not url.strip():
        raise ValueError("url is required")
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("url must use http or https scheme")
    if not parsed.netloc:
        raise ValueError("url must include a host")
    return url.rstrip("/")


def resolve_source_config(
    overrides: Optional[dict[str, Optional[str]]] = None,
    saved: Optional[dict[str, Optional[str]]] = None,
) -> dict[str, Optional[str]]:
    """Resolve effective source config. Request overrides > env > saved DB.

    `overrides` values are only considered when non-empty (truthy). Empty
    string or None falls back to env, then saved DB.
    """
    overrides = overrides or {}
    saved = saved or {}

    def pick(key: str, env_name: str) -> Optional[str]:
        override = overrides.get(key)
        if override:
            return override
        env = os.getenv(env_name)
        if env:
            return env
        return saved.get(key)

    return {
        "url": pick("url", ENV_URL),
        "user": pick("user", ENV_USER),
        "password": pick("password", ENV_PASS),
    }


async def resolve_effective_source_config(
    db_path: str | None = None,
) -> dict[str, Optional[str]]:
    """Resolve the configuration used by the live polling client (env > saved)."""
    saved = await get_saved_source_config(db_path)
    return resolve_source_config(overrides=None, saved=saved)


def has_full_config(config: dict[str, Optional[str]]) -> bool:
    return all([config.get("url"), config.get("user"), config.get("password")])


def redacted_view(config: dict[str, Optional[str]]) -> dict[str, Any]:
    """Return a non-sensitive view for the GET endpoint."""
    return {
        "url": config.get("url"),
        "username": config.get("user"),
        "password_configured": bool(config.get("password")),
    }
