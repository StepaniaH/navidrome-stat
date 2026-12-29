"""Zero-downtime online SQLite backup archive builder."""

from __future__ import annotations

import asyncio
import io
import json
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from src import config, secretbox
from src.schema import SCHEMA_VERSION
from src.version import APP_VERSION, PROJECT_NAME


def _normalize_tarinfo(info: tarfile.TarInfo, *, mode: int, mtime: int) -> tarfile.TarInfo:
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mode = mode
    info.mtime = mtime
    return info


def _build_backup_sync(db_path: str, *, include_secret_key: bool) -> tuple[bytes, str]:
    source_path = Path(db_path)
    if not source_path.is_file():
        raise FileNotFoundError("Database file does not exist")

    now = datetime.now(timezone.utc)
    created_at = now.isoformat()
    mtime = int(now.timestamp())
    timestamp = now.strftime("%Y%m%dT%H%M%SZ")

    sec_path = secretbox.key_path(str(source_path))
    key_bytes: bytes | None = None
    if include_secret_key and sec_path.is_file():
        key_bytes = sec_path.read_bytes()
    key_included = key_bytes is not None

    manifest = {
        "project": PROJECT_NAME,
        "version": APP_VERSION,
        "schema_version": SCHEMA_VERSION,
        "created_at": created_at,
        "includes_secret_key": key_included,
    }
    manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")

    with tempfile.TemporaryDirectory(prefix="navidrome-stat-backup-") as tmpdir:
        snapshot_path = Path(tmpdir) / "navidrome_stats.db"
        src_conn = sqlite3.connect(str(source_path), timeout=30.0)
        dst_conn = sqlite3.connect(str(snapshot_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(
                str(snapshot_path),
                arcname="navidrome_stats.db",
                filter=lambda info: _normalize_tarinfo(info, mode=0o600, mtime=mtime),
            )

            manifest_info = _normalize_tarinfo(
                tarfile.TarInfo(name="manifest.json"),
                mode=0o644,
                mtime=mtime,
            )
            manifest_info.size = len(manifest_bytes)
            tar.addfile(manifest_info, io.BytesIO(manifest_bytes))

            if key_bytes is not None:
                key_info = _normalize_tarinfo(
                    tarfile.TarInfo(name="secret.key"),
                    mode=0o600,
                    mtime=mtime,
                )
                key_info.size = len(key_bytes)
                tar.addfile(key_info, io.BytesIO(key_bytes))

    filename = f"navidrome-stat-backup-{timestamp}.tar.gz"
    return buf.getvalue(), filename


async def create_online_backup_archive(
    db_path: str | None = None,
    *,
    include_secret_key: bool = False,
) -> tuple[bytes, str]:
    """Create a consistent WAL-safe ``.tar.gz`` backup archive without stopping writes."""
    target = config.DATABASE_PATH if db_path is None else db_path
    return await asyncio.to_thread(
        _build_backup_sync,
        target,
        include_secret_key=include_secret_key,
    )
