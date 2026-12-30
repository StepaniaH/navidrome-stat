"""Container entrypoint supporting optional PUID/PGID privilege dropping.

When the container starts as ``root`` (for example on Unraid with ``PUID`` /
``PGID`` environment variables), ensures ``/data`` is owned by ``PUID:PGID``
(default ``1000:1000``) and drops privileges before ``exec``-ing the target
command. When already started as a non-root user (for example ``docker compose``
with ``user: "1000:1000"``), executes the command directly.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

DEFAULT_UID = 1000
DEFAULT_GID = 1000
DEFAULT_CMD = [
    "uvicorn",
    "src.main:app",
    "--host",
    "0.0.0.0",
    "--port",
    "39421",
    "--no-access-log",
]


def _parse_posix_id(raw: str | None, *, default: int) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    if value < 0 or value > 2_147_483_647:
        return default
    return value


def _chown_if_needed(path: Path, uid: int, gid: int) -> None:
    try:
        st = os.lstat(path)
    except OSError:
        return
    if st.st_uid != uid or st.st_gid != gid:
        try:
            os.lchown(path, uid, gid)
        except OSError:
            return


def _prepare_data_directory(data_dir: Path, uid: int, gid: int) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    _chown_if_needed(data_dir, uid, gid)
    for root, dirs, files in os.walk(data_dir):
        root_path = Path(root)
        for name in dirs:
            _chown_if_needed(root_path / name, uid, gid)
        for name in files:
            _chown_if_needed(root_path / name, uid, gid)


def drop_privileges_if_root(
    *,
    data_dir: Path = Path("/data"),
    app_dir: Path = Path("/app"),
) -> None:
    """When running as UID 0, align ``data_dir`` ownership and drop to PUID/PGID."""
    if os.getuid() != 0:
        return
    uid = _parse_posix_id(os.getenv("PUID"), default=DEFAULT_UID)
    gid = _parse_posix_id(os.getenv("PGID"), default=DEFAULT_GID)
    _prepare_data_directory(data_dir, uid, gid)
    legacy_data_dir = app_dir / ".data"
    if legacy_data_dir.exists():
        _prepare_data_directory(legacy_data_dir, uid, gid)
    if app_dir.exists():
        if (app_dir / "navidrome_stats.db").exists():
            _chown_if_needed(app_dir, uid, gid)
        for candidate in app_dir.glob("navidrome_stats.db*"):
            _chown_if_needed(candidate, uid, gid)
        legacy_key = app_dir / "secret.key"
        if legacy_key.exists():
            _chown_if_needed(legacy_key, uid, gid)
    if gid != 0 or uid != 0:
        os.setgroups([])
        os.setgid(gid)
        os.setuid(uid)


def main(argv: list[str] | None = None) -> None:
    cmd = list(sys.argv[1:] if argv is None else argv)
    if not cmd:
        cmd = list(DEFAULT_CMD)
    drop_privileges_if_root()
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
