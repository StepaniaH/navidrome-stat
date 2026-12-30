"""Validate runtime values read from environment variables."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Support local .env configuration before reading DATABASE_URL or other env vars.
load_dotenv()

LOCAL_DATA_DIR = ".data"
DATABASE_FILENAME = "navidrome_stats.db"


def default_database_path(base_dir: str | Path = ".") -> str:
    """Use the organized local data directory without hiding legacy data."""
    base = Path(base_dir)
    legacy_path = base / DATABASE_FILENAME
    if legacy_path.exists():
        return str(legacy_path)
    return str(base / LOCAL_DATA_DIR / DATABASE_FILENAME)


def resolve_database_path(
    env_url: str | None = None,
    base_dir: str | Path = ".",
    container_default: str | None = None,
) -> str:
    """Resolve the SQLite path while preserving legacy container bind mounts."""
    raw_env = os.getenv("DATABASE_URL") if env_url is None else env_url
    img_default = (
        os.getenv("APP_CONTAINER_DEFAULT_DB")
        if container_default is None
        else container_default
    )
    raw_env_clean = raw_env.strip() if isinstance(raw_env, str) else ""
    img_default_clean = img_default.strip() if isinstance(img_default, str) else ""

    if not raw_env_clean:
        return default_database_path(base_dir)

    if (
        img_default_clean
        and raw_env_clean == img_default_clean
        and not Path(raw_env_clean).exists()
    ):
        base = Path(base_dir)
        for candidate in (
            base / DATABASE_FILENAME,
            base / LOCAL_DATA_DIR / DATABASE_FILENAME,
        ):
            if candidate.exists():
                logging.getLogger("navidrome-stat").warning(
                    "Found existing legacy database at %s while %s is absent; "
                    "using legacy path to preserve existing listening history and "
                    "adjacent secret.key.",
                    candidate,
                    raw_env_clean,
                )
                return str(candidate)

    return raw_env_clean


# Single source of truth for the SQLite file location. Modules resolve this
# attribute at call time so tests can patch it in one place.
DATABASE_PATH = resolve_database_path()


def parse_clamped_int(
    raw: Optional[str],
    *,
    default: int,
    min_value: int,
    max_value: int,
) -> int:
    """Parse an integer, using the default for invalid input and clamping bounds."""
    if raw is None:
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    if value < min_value:
        return min_value
    if value > max_value:
        return max_value
    return value


def env_int(name: str, *, default: int, min_value: int, max_value: int) -> int:
    """Read ``name`` from the environment, clamped to the given bounds."""
    return parse_clamped_int(
        os.getenv(name),
        default=default,
        min_value=min_value,
        max_value=max_value,
    )


def env_flag(name: str, *, default: bool = False) -> bool:
    """Read a flag accepting 1, true, yes, or on; blank values use the default."""
    raw = os.getenv(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}
