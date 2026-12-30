"""Non-negotiable user-data preservation red-line regression suite.

Locks down every data-safety invariant across upgrades:
1. Populated legacy v14 -> v16 migration, secret decryption, Supporter Key, and API parity.
2. Container legacy /app/.data/navidrome_stats.db path continuity and PUID/PGID ownership.
3. Extreme and malformed legacy timestamps (years 0001..9999, overflow, trailing garbage)
   surviving startup and finite retention without crashes or fabricated epochs.
4. SQLite UPDATE OF played_at trigger invalidating stale epochs on SQLite-unparseable values.
5. ListenBrainz v1 -> v2 case-sensitive deduplication without dropping distinct users.
6. Lossless privacy archive round-trips (is_transcoding=None, ID-less tracks, naive/anomalous
   DB timestamps, migrated NULL -> 'legacy' source_id replays, and 10,001+ record libraries).
7. Undated and empty-source_id legacy rows visible in unbounded /api/stats/listens and
   sub-second compact-offset monotonicity in save_play_session.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest
from httpx import ASGITransport, AsyncClient

from src import docker_entrypoint, supporter
from src.config import resolve_database_path
from src.database import init_db, save_play_session
from src.importers.events import (
    normalize_playlist_entries,
    normalize_song_history_entries,
)
from src.listenbrainz_ingest import (
    ListenBrainzIngestConfig,
    _event_key,
    _track_identity,
    parse_submission,
)
from src.main import app
from src.persistence import save_imported_events
from src.privacy_archive import _record_fingerprint
from src.privacy_ops import (
    apply_retention_purge,
    export_user_data,
    import_user_data,
    set_retention_days,
)
from src.retention import run_startup_retention_purge
from src.schema import LEGACY_SOURCE_ID, SCHEMA_VERSION
from src.secretbox import encrypt, load_or_create_key
from src.server_registry import get_server, get_server_raw_password
from src.source_config import get_saved_source_config
from src.windows import _utc_epoch, utc_instant
from tests.supporter_vectors import PERSONAL_KEY, TEST_PUB1_PEM

ROOT = Path(__file__).resolve().parents[1]


def _seed_v14_database(db_path: str) -> None:
    """Create a populated schema v14 database matching a real v0.9.6 installation."""
    key = load_or_create_key(db_path)
    enc_server_pw = encrypt("server-secret-v14", key)
    enc_fallback_pw = encrypt("fallback-secret-v14", key)
    enc_supporter_key = encrypt(PERSONAL_KEY, key)

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE schema_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE servers (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                url TEXT NOT NULL,
                username TEXT NOT NULL,
                password TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                backfill_playlist_id TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE album_art_map (
                source_id TEXT NOT NULL,
                album_key TEXT NOT NULL,
                album_id TEXT NOT NULL,
                attempted_at TEXT NOT NULL,
                PRIMARY KEY (source_id, album_key)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE play_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                played_at TEXT,
                username TEXT,
                client_name TEXT,
                track_id TEXT,
                title TEXT,
                artist TEXT,
                album TEXT,
                is_transcoding INTEGER,
                listen_duration_sec INTEGER,
                source TEXT NOT NULL DEFAULT 'poller',
                source_id TEXT,
                source_name TEXT,
                session_id TEXT,
                duration_confidence TEXT NOT NULL DEFAULT 'estimated',
                finalized INTEGER NOT NULL DEFAULT 1,
                finalized_at TEXT,
                checkpointed_at TEXT,
                artist_id TEXT,
                external_event_key TEXT,
                album_id TEXT,
                record_id TEXT,
                played_at_epoch INTEGER,
                artists TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE play_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                played_at TEXT,
                username TEXT,
                client_name TEXT,
                track_id TEXT,
                title TEXT,
                artist TEXT,
                album TEXT,
                is_transcoding INTEGER,
                duration_sec INTEGER NOT NULL DEFAULT 0,
                outcome TEXT NOT NULL DEFAULT 'short_play',
                source_id TEXT,
                source_name TEXT,
                attempt_id TEXT,
                duration_confidence TEXT NOT NULL DEFAULT 'estimated',
                artist_id TEXT,
                album_id TEXT,
                record_id TEXT,
                played_at_epoch INTEGER,
                artists TEXT
            )
            """
        )

        conn.executemany(
            "INSERT INTO schema_meta (key, value) VALUES (?, ?)",
            [
                ("schema_version", "14"),
                ("retention_days", "permanent"),
                ("source_url", "https://legacy.example.invalid"),
                ("source_user", "fallback_admin"),
                ("source_password", enc_fallback_pw),
                ("supporter_key", enc_supporter_key),
                ("supporter_show_header", "true"),
                (
                    "song_history_cursor:srv-v14:alice",
                    json.dumps({"next_offset": 42, "complete": False}),
                ),
            ],
        )
        conn.execute(
            """
            INSERT INTO servers (
                id, display_name, url, username, password, enabled,
                created_at, updated_at, backfill_playlist_id
            ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                "srv-v14",
                "Home Navidrome",
                "https://navidrome.example.invalid",
                "alice",
                enc_server_pw,
                "2025-01-01T00:00:00+00:00",
                "2025-01-01T00:00:00+00:00",
                "pl-1",
            ),
        )

        # Play 1: standard ID-based poller play
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, artist_id, artists, album, album_id, is_transcoding,
                listen_duration_sec, source, source_id, source_name, session_id,
                duration_confidence, finalized, finalized_at, record_id
            ) VALUES (
                '2025-05-10T10:00:00+00:00', 1746871200, 'alice', 'Feishin', 'tr-1',
                'Opening Movement', 'Chamber Ensemble', 'art-1',
                '[{"name":"Chamber Ensemble","id":"art-1"}]', 'Spring Suite', 'alb-1',
                0, 240, 'poller', 'srv-v14', 'Home Navidrome', 'sess-v14-1',
                'reported', 1, '2025-05-10T10:04:00+00:00', 'rec-hist-1'
            )
            """
        )
        # Play 2: ID-less historical play (track_id IS NULL) + is_transcoding IS NULL
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (
                '2025-05-11T12:00:00+00:00', 1746964800, 'alice', 'ListenBrainz', NULL,
                'Field Recording', 'Chamber Ensemble', 'Tape Archive', NULL, 180,
                'listenbrainz', 'srv-v14', 'Home Navidrome', 'reported', 1, 'rec-hist-2'
            )
            """
        )
        # Play 3: ID-less historical play (track_id = '') on legacy source
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (
                '2025-05-12T15:00:00+00:00', 1747062000, 'alice', 'Web Player', '',
                'Encore', 'Chamber Ensemble', 'Tape Archive', 1, 120,
                'poller', 'legacy', 'Legacy environment source', 'estimated', 1, 'rec-hist-3'
            )
            """
        )
        # Attempt with NULL source_id (migrated to 'legacy' in schema v15)
        conn.execute(
            """
            INSERT INTO play_attempts (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, duration_sec, outcome,
                source_id, source_name, duration_confidence, record_id
            ) VALUES (
                '2025-05-10T09:55:00+00:00', 1746870900, 'alice', 'Feishin', 'tr-short',
                'Skip Check', 'Chamber Ensemble', 'Spring Suite', NULL, 12, 'short_play',
                NULL, NULL, 'estimated', 'rec-att-1'
            )
            """
        )
        conn.commit()


# ── 1. Populated v14 -> v16 migration & API parity ────────────────────────────


@pytest.mark.asyncio
async def test_v14_to_v16_populated_upgrade_preserves_all_data_and_api_parity(
    isolated_db, monkeypatch
):
    pub1 = supporter.parse_public_key_pem(TEST_PUB1_PEM)
    monkeypatch.setattr(supporter, "TRUSTED_PUBLIC_KEYS_PEM", (TEST_PUB1_PEM,))
    monkeypatch.setattr(supporter, "TRUSTED_PUBLIC_KEYS", (pub1,))
    monkeypatch.delenv("STATS_SUPPORTER_KEY", raising=False)
    monkeypatch.delenv("STATS_API_TOKEN", raising=False)
    monkeypatch.delenv("STATS_READ_ONLY_TOKEN", raising=False)

    _seed_v14_database(isolated_db)

    # Migrate v14 -> v16 and verify repeated init_db() is idempotent.
    await init_db(isolated_db)
    await init_db(isolated_db)

    with sqlite3.connect(isolated_db) as conn:
        meta = dict(conn.execute("SELECT key, value FROM schema_meta").fetchall())
        assert meta["schema_version"] == str(SCHEMA_VERSION)
        assert meta["retention_days"] == "permanent"
        assert meta["session_generation"] == "1"
        assert json.loads(meta["song_history_cursor:srv-v14:alice"]) == {
            "next_offset": 42,
            "complete": False,
        }
        attempt_source = conn.execute(
            "SELECT source_id FROM play_attempts WHERE record_id = 'rec-att-1'"
        ).fetchone()[0]
        assert attempt_source == LEGACY_SOURCE_ID

    # Credentials & Supporter Key remain encrypted at rest, decryptable, and valid.
    raw_server_pw = await get_server_raw_password("srv-v14", db_path=isolated_db)
    assert raw_server_pw is not None and raw_server_pw.startswith("enc:v1:")
    server_row = await get_server("srv-v14", db_path=isolated_db, include_secrets=True)
    assert server_row is not None and server_row["password"] == "server-secret-v14"
    saved_fallback = await get_saved_source_config(db_path=isolated_db)
    assert saved_fallback["password"] == "fallback-secret-v14"

    supporter.invalidate_supporter_cache(isolated_db)
    supporter_state = await supporter.resolve_supporter_state(db_path=isolated_db)
    assert supporter_state["active"] is True
    assert supporter_state["tier"] == "personal"

    # Full API parity across Dashboard, Listens, Review, Entity Detail, Privacy Storage.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        dash = await client.get("/api/stats/dashboard", params={"days": 0})
        assert dash.status_code == 200
        dash_body = dash.json()
        assert dash_body["summary"]["total_plays"] == 3
        assert dash_body["summary"]["total_listen_sec"] == 540

        listens = await client.get("/api/stats/listens", params={"days": 0})
        assert listens.status_code == 200
        listen_items = listens.json()["items"]
        assert len(listen_items) == 3
        assert {item["title"] for item in listen_items} == {
            "Opening Movement",
            "Field Recording",
            "Encore",
        }

        review = await client.get("/api/stats/review", params={"year": 2025})
        assert review.status_code == 200
        assert review.json()["total_plays"] == 3
        assert review.json()["total_listen_sec"] == 540

        detail = await client.get(
            "/api/stats/entity-detail",
            params={"entity_type": "artist", "name": "Chamber Ensemble", "days": 0},
        )
        assert detail.status_code == 200
        assert detail.json()["total_plays"] == 3
        assert detail.json()["total_listen_sec"] == 540

        storage = await client.get("/api/privacy/storage")
        assert storage.status_code == 200
        storage_body = storage.json()
        assert storage_body["history_records"] == 3
        assert storage_body["attempt_records"] == 1
        assert storage_body["total_records"] == 4


# ── 2. Docker legacy /app/.data path continuity & entrypoint ownership ────────


def test_docker_legacy_database_path_continuity_and_entrypoint_ownership(
    tmp_path, monkeypatch, caplog
):
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    runner_stage = dockerfile.split("AS runner", 1)[1]
    assert "ENV DATABASE_URL=/data/navidrome_stats.db" in runner_stage
    assert "ENV APP_CONTAINER_DEFAULT_DB=/data/navidrome_stats.db" in runner_stage

    container_db = tmp_path / "data" / "navidrome_stats.db"
    app_dir = tmp_path / "app"
    app_dir.mkdir()

    # Fresh container without legacy DB uses /data/navidrome_stats.db.
    assert (
        resolve_database_path(
            env_url=str(container_db),
            base_dir=app_dir,
            container_default=str(container_db),
        )
        == str(container_db)
    )

    # Legacy /app/.data/navidrome_stats.db is preserved when /data DB is absent.
    legacy_dot_data = app_dir / ".data"
    legacy_dot_data.mkdir()
    legacy_db = legacy_dot_data / "navidrome_stats.db"
    legacy_db.write_bytes(b"legacy-sqlite")
    (legacy_dot_data / "secret.key").write_bytes(b"legacy-key")

    with caplog.at_level(logging.WARNING, logger="navidrome-stat"):
        resolved = resolve_database_path(
            env_url=str(container_db),
            base_dir=app_dir,
            container_default=str(container_db),
        )
    assert resolved == str(legacy_db)
    assert any("legacy database" in rec.message.lower() for rec in caplog.records)

    # Explicit DATABASE_URL override ignores legacy fallback.
    custom_db = tmp_path / "custom" / "stats.db"
    assert (
        resolve_database_path(
            env_url=str(custom_db),
            base_dir=app_dir,
            container_default=str(container_db),
        )
        == str(custom_db)
    )

    # Once /data/navidrome_stats.db exists, it takes precedence over legacy /app/.data.
    container_db.parent.mkdir(parents=True, exist_ok=True)
    container_db.write_bytes(b"new-sqlite")
    assert (
        resolve_database_path(
            env_url=str(container_db),
            base_dir=app_dir,
            container_default=str(container_db),
        )
        == str(container_db)
    )

    # Legacy root /app/navidrome_stats.db is detected when /data DB is absent.
    container_db.unlink()
    root_legacy_db = app_dir / "navidrome_stats.db"
    root_legacy_db.write_bytes(b"root-legacy-sqlite")
    assert (
        resolve_database_path(
            env_url=str(container_db),
            base_dir=app_dir,
            container_default=str(container_db),
        )
        == str(root_legacy_db)
    )

    # Empty env_url falls back to default_database_path(base_dir).
    assert resolve_database_path(env_url="", base_dir=app_dir, container_default="") == str(
        root_legacy_db
    )

    # Entrypoint aligns PUID/PGID ownership on /data, /app (when root DB exists),
    # /app/.data, /app/navidrome_stats.db*, and /app/secret.key.
    (app_dir / "navidrome_stats.db-wal").write_bytes(b"wal")
    (app_dir / "secret.key").write_bytes(b"root-key")
    monkeypatch.setattr("os.getuid", lambda: 0)
    monkeypatch.setenv("PUID", "99")
    monkeypatch.setenv("PGID", "100")
    chowned: list[Path] = []
    monkeypatch.setattr("os.lchown", lambda p, u, g: chowned.append(Path(p)))
    monkeypatch.setattr("os.setgroups", Mock())
    monkeypatch.setattr("os.setgid", Mock())
    monkeypatch.setattr("os.setuid", Mock())

    docker_entrypoint.drop_privileges_if_root(
        data_dir=tmp_path / "data",
        app_dir=app_dir,
    )
    assert app_dir in chowned  # Required so SQLite can create -wal/-shm/.lock in /app
    assert legacy_dot_data in chowned
    assert legacy_db in chowned
    assert (legacy_dot_data / "secret.key") in chowned
    assert root_legacy_db in chowned
    assert (app_dir / "navidrome_stats.db-wal") in chowned
    assert (app_dir / "secret.key") in chowned

    # When only /app/.data exists (no root /app/navidrome_stats.db), /app itself is not chowned.
    dot_only_app = tmp_path / "dot-only-app"
    (dot_only_app / ".data").mkdir(parents=True)
    (dot_only_app / ".data" / "navidrome_stats.db").write_bytes(b"sqlite")
    chowned.clear()
    docker_entrypoint.drop_privileges_if_root(
        data_dir=tmp_path / "dot-only-data",
        app_dir=dot_only_app,
    )
    assert dot_only_app not in chowned
    assert (dot_only_app / ".data") in chowned
    assert (dot_only_app / ".data" / "navidrome_stats.db") in chowned

    # Fresh app_dir without .data does not get a stray /app/.data created.
    fresh_app = tmp_path / "fresh-app"
    fresh_app.mkdir()
    docker_entrypoint.drop_privileges_if_root(
        data_dir=tmp_path / "fresh-data",
        app_dir=fresh_app,
    )
    assert not (fresh_app / ".data").exists()


# ── 3. Extreme & malformed legacy timestamps survive init & finite retention ──


@pytest.mark.asyncio
async def test_extreme_and_malformed_legacy_timestamps_survive_init_and_finite_retention(
    isolated_db,
):
    assert utc_instant(datetime(1, 1, 1, tzinfo=timezone.utc)) == "0001-01-01 00:00:00"
    assert _utc_epoch("0001-01-01 00:00:00") == -62135596800

    # Build a raw pre-v16 (schema v14) SQLite database WITHOUT v16 triggers so
    # compact offsets (+0000, +0530, 0001...+0000) arrive with played_at_epoch IS NULL,
    # and corrupt rows arrive with previously fabricated non-NULL epochs that MUST be disarmed.
    recent_iso = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with sqlite3.connect(isolated_db) as conn:
        conn.execute("CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO schema_meta VALUES ('schema_version', '14')")
        conn.execute("INSERT INTO schema_meta VALUES ('retention_days', 'permanent')")
        conn.execute(
            """
            CREATE TABLE play_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                played_at TEXT, played_at_epoch INTEGER, username TEXT,
                client_name TEXT, track_id TEXT, title TEXT, artist TEXT,
                artists TEXT, artist_id TEXT, album TEXT, album_id TEXT,
                is_transcoding INTEGER, listen_duration_sec INTEGER,
                source TEXT NOT NULL DEFAULT 'poller', source_id TEXT, source_name TEXT,
                session_id TEXT, duration_confidence TEXT NOT NULL DEFAULT 'estimated',
                finalized INTEGER NOT NULL DEFAULT 1, finalized_at TEXT,
                checkpointed_at TEXT, external_event_key TEXT, record_id TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE play_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                played_at TEXT, played_at_epoch INTEGER, username TEXT,
                client_name TEXT, track_id TEXT, title TEXT, artist TEXT,
                artists TEXT, artist_id TEXT, album TEXT, album_id TEXT,
                is_transcoding INTEGER, duration_sec INTEGER NOT NULL DEFAULT 0,
                outcome TEXT NOT NULL DEFAULT 'short_play', source_id TEXT,
                source_name TEXT, attempt_id TEXT,
                duration_confidence TEXT NOT NULL DEFAULT 'estimated', record_id TEXT
            )
            """
        )

        # (track_id, played_at, pre_upgrade_epoch)
        rows = [
            ("compact-utc", "2025-01-01T00:00:00+0000", None),
            ("compact-ist", "2025-01-01T00:00:00+0530", None),
            ("year-0001", "0001-01-01T00:00:00+0000", None),
            ("basic-iso-ist", "20250131T235959+0530", None),
            ("basic-iso-utc", "20250131T235959Z", None),
            ("comma-fraction", "2025-01-31T23:59:59,5+00:00", None),
            ("year-9999-overflow", "9999-12-31T23:59:59-0800", None),
            # Previously fabricated bogus epochs that init_db() MUST disarm to NULL:
            ("bad-offset-0099", "2020-01-01T00:00:00+00:99", 1577830860),
            ("bad-compact-0099", "2020-01-01T00:00:00+0099", 1577830860),
            ("bad-offset-9999", "2020-01-01T00:00:00+99:99", 1577836800),
            ("garbage-suffix", "2020-01-01T00:00:00GARBAGE", 1577836800),
            ("null-with-stale-ep", None, 1577836800),
            ("recent-valid", recent_iso, None),
        ]
        for idx, (track_id, played_at, pre_epoch) in enumerate(rows, start=1):
            conn.execute(
                """
                INSERT INTO play_history (
                    played_at, played_at_epoch, username, track_id, title, artist,
                    album, listen_duration_sec, source, source_id, source_name, record_id
                ) VALUES (?, ?, 'alice', ?, ?, 'Artist', 'Album', 60, 'poller', 'legacy', 'Legacy', ?)
                """,
                (played_at, pre_epoch, track_id, track_id, f"raw-h-{idx}"),
            )
            conn.execute(
                """
                INSERT INTO play_attempts (
                    played_at, played_at_epoch, username, track_id, title, artist,
                    album, duration_sec, outcome, source_id, source_name, record_id
                ) VALUES (?, ?, 'alice', ?, ?, 'Artist', 'Album', 10, 'short_play', 'legacy', 'Legacy', ?)
                """,
                (played_at, pre_epoch, track_id, track_id, f"raw-a-{idx}"),
            )
        conn.commit()

    # Upgrade v14 -> v16 and run backfill with ZERO prior triggers!
    await init_db(isolated_db)

    with sqlite3.connect(isolated_db) as conn:
        epochs = dict(
            conn.execute("SELECT track_id, played_at_epoch FROM play_history").fetchall()
        )
        attempt_epochs = dict(
            conn.execute("SELECT track_id, played_at_epoch FROM play_attempts").fetchall()
        )
    for table_epochs in (epochs, attempt_epochs):
        assert table_epochs["compact-utc"] == 1735689600
        assert table_epochs["compact-ist"] == 1735669800
        assert table_epochs["year-0001"] == -62135596800
        assert table_epochs["basic-iso-ist"] == 1738348199
        assert table_epochs["basic-iso-utc"] == 1738367999
        assert table_epochs["comma-fraction"] == 1738367999
        assert table_epochs["year-9999-overflow"] is None
        assert table_epochs["bad-offset-0099"] is None
        assert table_epochs["bad-compact-0099"] is None
        assert table_epochs["bad-offset-9999"] is None
        assert table_epochs["garbage-suffix"] is None
        assert table_epochs["null-with-stale-ep"] is None
        assert isinstance(table_epochs["recent-valid"], int)

    # Enable finite retention (30 days) and run startup purge:
    # malformed/overflow/null rows MUST NOT be deleted!
    await set_retention_days(30, isolated_db)
    await run_startup_retention_purge()

    with sqlite3.connect(isolated_db) as conn:
        remaining_history = {
            row[0] for row in conn.execute("SELECT track_id FROM play_history").fetchall()
        }
        remaining_attempts = {
            row[0] for row in conn.execute("SELECT track_id FROM play_attempts").fetchall()
        }

    expected_survivors = {
        "year-9999-overflow",
        "bad-offset-0099",
        "bad-compact-0099",
        "bad-offset-9999",
        "garbage-suffix",
        "null-with-stale-ep",
        "recent-valid",
    }
    assert remaining_history == expected_survivors
    assert remaining_attempts == expected_survivors


# ── 4. SQLite UPDATE trigger invalidates stale epoch ──────────────────────────


@pytest.mark.asyncio
async def test_sqlite_update_played_at_trigger_invalidates_stale_epoch(isolated_db):
    await init_db(isolated_db)
    await save_play_session(
        {
            "last_seen_at": "2020-01-01T00:00:00+00:00",
            "username": "alice",
            "track_id": "tr-trig-hist",
            "title": "Old Then Updated",
            "artist": "Artist",
            "album": "Album",
            "is_transcoding": 0,
            "duration_sec": 90,
            "session_id": "sess-trig-1",
        },
        db_path=isolated_db,
    )
    with sqlite3.connect(isolated_db) as conn:
        conn.execute(
            """
            INSERT INTO play_attempts (
                played_at, username, track_id, title, artist, album,
                duration_sec, outcome, source_id, source_name
            ) VALUES (
                '2020-01-01T00:00:00+00:00', 'alice', 'tr-trig-att', 'Attempt',
                'Artist', 'Album', 12, 'short_play', 'legacy', 'Legacy'
            )
            """
        )
        conn.commit()
        assert (
            conn.execute(
                "SELECT played_at_epoch FROM play_history WHERE track_id = 'tr-trig-hist'"
            ).fetchone()[0]
            == 1577836800
        )

        # Direct SQL UPDATE to a basic-ISO current timestamp (SQLite unixepoch() returns NULL)
        # and an invalid string MUST clear the stale 2020 played_at_epoch to NULL.
        future_basic_iso = (
            datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        )
        conn.execute(
            "UPDATE play_history SET played_at = ? WHERE track_id = 'tr-trig-hist'",
            (future_basic_iso,),
        )
        conn.execute(
            "UPDATE play_attempts SET played_at = 'not-a-timestamp' WHERE track_id = 'tr-trig-att'"
        )
        conn.commit()

        assert (
            conn.execute(
                "SELECT played_at_epoch FROM play_history WHERE track_id = 'tr-trig-hist'"
            ).fetchone()[0]
            is None
        )
        assert (
            conn.execute(
                "SELECT played_at_epoch FROM play_attempts WHERE track_id = 'tr-trig-att'"
            ).fetchone()[0]
            is None
        )

    # Retention purge must NOT falsely delete either updated row.
    await set_retention_days(30, isolated_db)
    purge = await apply_retention_purge(isolated_db)
    assert purge["deleted"] == 0

    # Next init_db() backfills the valid basic-ISO timestamp and leaves the invalid one NULL.
    await init_db(isolated_db)
    with sqlite3.connect(isolated_db) as conn:
        hist_epoch = conn.execute(
            "SELECT played_at_epoch FROM play_history WHERE track_id = 'tr-trig-hist'"
        ).fetchone()[0]
        att_epoch = conn.execute(
            "SELECT played_at_epoch FROM play_attempts WHERE track_id = 'tr-trig-att'"
        ).fetchone()[0]
    assert isinstance(hist_epoch, int)
    assert hist_epoch > 1_700_000_000
    assert att_epoch is None


# ── 5. ListenBrainz v1 -> v2 mixed-case key collision & retry compatibility ───


@pytest.mark.asyncio
async def test_listenbrainz_v1_to_v2_mixed_case_dedup_and_isolation(
    isolated_db, monkeypatch
):
    await init_db(isolated_db)
    monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-redline-secret")
    monkeypatch.delenv("LISTENBRAINZ_INGEST_USERNAME", raising=False)
    monkeypatch.delenv("STATS_API_TOKEN", raising=False)
    headers = {"Authorization": "Token lb-redline-secret"}

    cfg = ListenBrainzIngestConfig(
        token="lb-redline-secret",
        username=None,
        source_id="listenbrainz",
        source_name="ListenBrainz receiver",
    )
    ts1 = int(datetime.now(timezone.utc).timestamp()) - 900
    ts2 = ts1 + 120
    ts3 = ts1 + 240
    ts4 = ts1 + 360
    tid = _track_identity("Composer", "Etude", {})

    v1_key_ts1 = _event_key(
        config=cfg,
        username="alice",
        listened_at=ts1,
        artist="Composer",
        title="Etude",
        track_id=tid,
        album="Studies",
        album_id=None,
        version="listenbrainz-v1",
    )
    v1_key_ts2 = _event_key(
        config=cfg,
        username="alice",
        listened_at=ts2,
        artist="Composer",
        title="Etude",
        track_id=tid,
        album="Studies",
        album_id=None,
        version="listenbrainz-v1",
    )
    # 0ee91d2 delta commit stored case-sensitive 'Alice' under listenbrainz-v1
    v1_delta_exact_ts4 = _event_key(
        config=cfg,
        username="Alice",
        listened_at=ts4,
        artist="Composer",
        title="Etude",
        track_id=tid,
        album="Studies",
        album_id=None,
        version="listenbrainz-v1",
    )

    with sqlite3.connect(isolated_db) as conn:
        # Pre-upgrade v14 mixed-case 'Alice' stored under case-folded v1 key
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, track_id, title, artist, album,
                listen_duration_sec, source, source_id, source_name, external_event_key
            ) VALUES (?, ?, 'Alice', ?, 'Etude', 'Composer', 'Studies',
                      210, 'listenbrainz', 'listenbrainz', 'ListenBrainz receiver', ?)
            """,
            (
                datetime.fromtimestamp(ts1, tz=timezone.utc).isoformat(timespec="seconds"),
                ts1,
                tid,
                v1_key_ts1,
            ),
        )
        # Pre-upgrade v14 lowercase 'alice' stored under v1 key
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, track_id, title, artist, album,
                listen_duration_sec, source, source_id, source_name, external_event_key
            ) VALUES (?, ?, 'alice', ?, 'Etude', 'Composer', 'Studies',
                      210, 'listenbrainz', 'listenbrainz', 'ListenBrainz receiver', ?)
            """,
            (
                datetime.fromtimestamp(ts2, tz=timezone.utc).isoformat(timespec="seconds"),
                ts2,
                tid,
                v1_key_ts2,
            ),
        )
        # Delta 0ee91d2 'Alice' stored under exact-case v1 key
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, track_id, title, artist, album,
                listen_duration_sec, source, source_id, source_name, external_event_key
            ) VALUES (?, ?, 'Alice', ?, 'Etude', 'Composer', 'Studies',
                      210, 'listenbrainz', 'listenbrainz', 'ListenBrainz receiver', ?)
            """,
            (
                datetime.fromtimestamp(ts4, tz=timezone.utc).isoformat(timespec="seconds"),
                ts4,
                tid,
                v1_delta_exact_ts4,
            ),
        )
        conn.commit()

    def _submit_payload(username: str, listened_at: int) -> dict:
        return {
            "listen_type": "single",
            "payload": [
                {
                    "user_name": username,
                    "listened_at": listened_at,
                    "track_metadata": {
                        "artist_name": "Composer",
                        "track_name": "Etude",
                        "release_name": "Studies",
                    },
                }
            ],
        }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Pre-upgrade 'Alice' retry -> 0 duplicates
        r1 = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("Alice", ts1))
        assert r1.status_code == 200
        assert (r1.json()["inserted"], r1.json()["duplicates"]) == (0, 1)

        # 2. Distinct lowercase 'alice' at ts1 (same event as pre-upgrade 'Alice') -> 1 inserted!
        r2 = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("alice", ts1))
        assert r2.status_code == 200
        assert (r2.json()["inserted"], r2.json()["duplicates"]) == (1, 0)

        # 3. Retry lowercase 'alice' at ts1 -> 0 duplicates (v2 key dedup)
        r3 = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("alice", ts1))
        assert r3.status_code == 200
        assert (r3.json()["inserted"], r3.json()["duplicates"]) == (0, 1)

        # 4. Pre-upgrade lowercase 'alice' retry at ts2 -> 0 duplicates (v1 key dedup!)
        r4 = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("alice", ts2))
        assert r4.status_code == 200
        assert (r4.json()["inserted"], r4.json()["duplicates"]) == (0, 1)

        # 5. Distinct mixed-case 'Alice' at ts2 -> 1 inserted!
        r5 = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("Alice", ts2))
        assert r5.status_code == 200
        assert (r5.json()["inserted"], r5.json()["duplicates"]) == (1, 0)

        # 6. Post-upgrade fresh events for 'Alice' and 'alice' at ts3 -> distinct & idempotent
        r6a = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("Alice", ts3))
        r6b = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("alice", ts3))
        r6c = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("Alice", ts3))
        assert (r6a.json()["inserted"], r6a.json()["duplicates"]) == (1, 0)
        assert (r6b.json()["inserted"], r6b.json()["duplicates"]) == (1, 0)
        assert (r6c.json()["inserted"], r6c.json()["duplicates"]) == (0, 1)

        # 7. Delta 0ee91d2 'Alice' retry at ts4 -> 0 duplicates; distinct 'alice' -> 1 inserted
        r7a = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("Alice", ts4))
        r7b = await client.post("/1/submit-listens", headers=headers, json=_submit_payload("alice", ts4))
        assert (r7a.json()["inserted"], r7a.json()["duplicates"]) == (0, 1)
        assert (r7b.json()["inserted"], r7b.json()["duplicates"]) == (1, 0)

    with sqlite3.connect(isolated_db) as conn:
        counts = dict(
            conn.execute(
                "SELECT username, COUNT(*) FROM play_history GROUP BY username"
            ).fetchall()
        )
    assert counts == {"Alice": 4, "alice": 4}


# ── 6. Genuine privacy archive round-trips & 10,001-record restore ────────────


@pytest.mark.asyncio
async def test_genuine_privacy_archive_roundtrip_edge_cases_and_large_library(
    isolated_db, tmp_path, monkeypatch
):
    monkeypatch.delenv("STATS_API_TOKEN", raising=False)
    await init_db(isolated_db)

    with sqlite3.connect(isolated_db) as conn:
        # Row 1: is_transcoding=None (ListenBrainz / playlist / song-history import)
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (
                '2025-04-01T10:00:00+00:00', 1743501600, 'archivist', 'ListenBrainz',
                'mbid:abc', 'Null Transcode', 'Artist A', 'Album A', NULL, 200,
                'listenbrainz', 'listenbrainz', 'ListenBrainz receiver', 'reported', 1,
                'arch-rec-null-tc'
            )
            """
        )
        # Row 2: track_id IS NULL (ID-less play)
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (
                '2025-04-02T10:00:00+00:00', 1743588000, 'archivist', 'Web',
                NULL, 'Untitled Tape', 'Field Rec', 'Vault', NULL, 150,
                'poller', 'legacy', 'Legacy environment source', 'estimated', 1,
                'arch-rec-null-tid'
            )
            """
        )
        # Row 3: track_id = '' (empty track_id) + legacy naive timestamp
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (
                '2025-04-03 10:00:00', 1743674400, 'archivist', 'Web',
                '', 'Naive Legacy Row', 'Field Rec', 'Vault', 0, 95,
                'poller', 'legacy', 'Legacy environment source', 'estimated', 1,
                'arch-rec-naive-empty-tid'
            )
            """
        )
        # Attempt with migrated source_id = 'legacy' & is_transcoding = NULL & track_id = NULL
        conn.execute(
            """
            INSERT INTO play_attempts (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, duration_sec, outcome,
                source_id, source_name, duration_confidence, record_id
            ) VALUES (
                '2025-04-04T10:00:00', 1743760800, 'archivist', 'Web',
                NULL, 'Short Skip', 'Field Rec', 'Vault', NULL, 9, 'short_play',
                'legacy', NULL, 'estimated', 'arch-att-migrated'
            )
            """
        )
        conn.commit()

    # Export over HTTP must return 200 (never 503 on naive timestamps) and normalize timestamps.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/privacy/users/archivist/export")
    assert resp.status_code == 200
    exported = resp.json()
    assert exported["record_count"] == 3
    assert exported["attempt_count"] == 1
    by_id = {r["record_id"]: r for r in exported["records"]}
    assert by_id["arch-rec-null-tc"]["is_transcoding"] is None
    assert by_id["arch-rec-null-tid"]["track_id"] is None
    assert by_id["arch-rec-naive-empty-tid"]["track_id"] == ""
    assert by_id["arch-rec-naive-empty-tid"]["played_at"] == "2025-04-03T10:00:00+00:00"
    assert exported["attempts"][0]["played_at"] == "2025-04-04T10:00:00+00:00"

    # Restore into a fresh DB: 0 conflicts, exact NULL / '' preservation.
    fresh_db = str(tmp_path / "restored.db")
    await init_db(fresh_db)
    restored = await import_user_data("archivist", exported, merge=False, db_path=fresh_db)
    assert restored["imported"] == 3
    assert restored["attempts_imported"] == 1
    assert restored["conflicts"] == 0

    with sqlite3.connect(fresh_db) as conn:
        restored_rows = {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                "SELECT record_id, track_id, is_transcoding FROM play_history"
            ).fetchall()
        }
    assert restored_rows == {
        "arch-rec-null-tc": ("mbid:abc", None),
        "arch-rec-null-tid": (None, None),
        "arch-rec-naive-empty-tid": ("", 0),
    }

    # Pre-v16 archive replay: attempt originally exported with source_id=None and
    # fingerprint computed with source_id=None (and optionally is_transcoding=0)
    # against migrated v16 DB where source_id='legacy' MUST skip with 0 conflicts!
    pre_v16_attempt = dict(exported["attempts"][0])
    pre_v16_attempt["source_id"] = None
    pre_v16_attempt["fingerprint"] = _record_fingerprint(
        "archivist", "attempt", {**pre_v16_attempt, "is_transcoding": 0}
    )
    pre_v16_payload = {
        "format_version": 5,
        "username": "archivist",
        "records": [],
        "attempts": [pre_v16_attempt],
    }
    replay = await import_user_data("archivist", pre_v16_payload, merge=True, db_path=isolated_db)
    assert replay["inserted"] == 0
    assert replay["skipped"] == 1
    assert replay["conflicts"] == 0

    # Exporting a DB containing an unparseable timestamp must not 503.
    with sqlite3.connect(isolated_db) as conn:
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, track_id, title, artist,
                listen_duration_sec, source, source_id, record_id
            ) VALUES (
                '2020-01-01T00:00:00GARBAGE', NULL, 'archivist', 'tr-bad', 'Bad TS',
                'Artist', 60, 'poller', 'legacy', 'arch-rec-garbage'
            )
            """
        )
        conn.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp_garbage = await client.get("/api/privacy/users/archivist/export")
    assert resp_garbage.status_code == 200
    assert resp_garbage.json()["record_count"] == 4

    # External import still strictly rejects naive timestamps and completely empty identities.
    with pytest.raises(ValueError, match="timezone"):
        await import_user_data(
            "archivist",
            {
                "format_version": 2,
                "username": "archivist",
                "records": [{"played_at": "2025-01-01T00:00:00", "track_id": "t1"}],
            },
            db_path=fresh_db,
        )
    with pytest.raises(ValueError, match="track_id"):
        await import_user_data(
            "archivist",
            {
                "format_version": 2,
                "username": "archivist",
                "records": [{"played_at": "2025-01-01T00:00:00+00:00"}],
            },
            db_path=fresh_db,
        )

    # Multi-year library: 10,001 records export + restore into empty DB!
    large_db = str(tmp_path / "large-src.db")
    large_dst = str(tmp_path / "large-dst.db")
    await init_db(large_db)
    await init_db(large_dst)

    base_epoch = 1_700_000_000
    bulk_rows = [
        (
            datetime.fromtimestamp(base_epoch + i * 60, tz=timezone.utc).isoformat(
                timespec="seconds"
            ),
            base_epoch + i * 60,
            "heavy_listener",
            "Feishin",
            f"tr-{i % 500}",
            f"Song {i % 500}",
            f"Artist {i % 50}",
            f"Album {i % 100}",
            0 if i % 2 == 0 else None,
            180,
            "poller",
            "srv-1",
            "Main",
            "estimated",
            1,
            f"rec-large-{i:06d}",
        )
        for i in range(10_001)
    ]
    with sqlite3.connect(large_db) as conn:
        conn.executemany(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            bulk_rows,
        )
        conn.commit()

    large_export = await export_user_data("heavy_listener", db_path=large_db)
    assert large_export["record_count"] == 10_001

    large_import = await import_user_data(
        "heavy_listener",
        large_export,
        merge=False,
        db_path=large_dst,
    )
    assert large_import["imported"] == 10_001
    assert large_import["conflicts"] == 0

    large_replay = await import_user_data(
        "heavy_listener",
        large_export,
        merge=True,
        db_path=large_dst,
    )
    assert large_replay["inserted"] == 0
    assert large_replay["skipped"] == 10_001
    assert large_replay["conflicts"] == 0


# ── 7. Undated & empty-source_id listens + sub-second compact monotonicity ────


@pytest.mark.asyncio
async def test_undated_and_empty_source_id_listens_and_subsecond_compact_monotonicity(
    isolated_db, monkeypatch
):
    monkeypatch.delenv("STATS_API_TOKEN", raising=False)
    await init_db(isolated_db)

    with sqlite3.connect(isolated_db) as conn:
        conn.executemany(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source,
                source_id, source_name, duration_confidence, finalized, record_id
            ) VALUES (?, ?, 'alice', 'Web', ?, ?, 'Artist', 'Album', 0, 100, 'poller', ?, 'Legacy', 'estimated', 1, ?)
            """,
            [
                ("2026-06-01T12:00:00+00:00", 1780315200, "tr-1", "Dated Legacy", "legacy", "ls-1"),
                ("2026-06-01T11:00:00+00:00", 1780311600, "tr-2", "Dated Empty Source", "", "ls-2"),
                ("2020-01-01T00:00:00GARBAGE", None, "tr-3", "Undated Garbage", "", "ls-3"),
                (None, None, "tr-4", "Undated Null", "legacy", "ls-4"),
            ],
        )
        conn.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        dash = await client.get(
            "/api/stats/dashboard",
            params={"days": 0, "source_id": "legacy"},
        )
        assert dash.status_code == 200
        assert dash.json()["summary"]["total_plays"] == 4

        # Paginate all history with limit=2: must return all 4 rows matching Dashboard.
        collected: list[dict] = []
        cursor = None
        pages = 0
        while True:
            params = {"days": 0, "source_id": "legacy", "limit": 2}
            if cursor is not None:
                params["cursor"] = cursor
            resp = await client.get("/api/stats/listens", params=params)
            assert resp.status_code == 200
            body = resp.json()
            collected.extend(body["items"])
            cursor = body["next_cursor"]
            pages += 1
            if cursor is None:
                break
            assert pages < 10

        assert len(collected) == 4
        assert [item["title"] for item in collected] == [
            "Dated Legacy",
            "Dated Empty Source",
            "Undated Null",
            "Undated Garbage",
        ]
        assert all(item["source_id"] == "legacy" for item in collected)

        # Bounded window still excludes undated rows.
        bounded = await client.get(
            "/api/stats/listens",
            params={"days": 30, "source_id": "legacy"},
        )
        assert bounded.status_code == 200
        assert all(item["played_at"] is not None for item in bounded.json()["items"])

    # Sub-second compact-offset monotonicity in save_play_session:
    # .100+0000 must NEVER overwrite .900+0000 within the same second.
    await save_play_session(
        {
            "session_id": "mono-compact-1",
            "last_seen_at": "2026-06-01T12:00:00.900+0000",
            "finalized_at": "2026-06-01T12:00:00.900+0000",
            "checkpointed_at": "2026-06-01T12:00:00.900+0000",
            "username": "alice",
            "track_id": "tr-mono",
            "title": "Monotonic",
            "artist": "Artist",
            "album": "Album",
            "is_transcoding": 0,
            "duration_sec": 120,
            "finalized": True,
        },
        db_path=isolated_db,
    )
    await save_play_session(
        {
            "session_id": "mono-compact-1",
            "last_seen_at": "2026-06-01T12:00:00.100+0000",
            "finalized_at": "2026-06-01T12:00:00.100+0000",
            "checkpointed_at": "2026-06-01T12:00:00.100+0000",
            "username": "alice",
            "track_id": "tr-mono",
            "title": "Monotonic",
            "artist": "Artist",
            "album": "Album",
            "is_transcoding": 0,
            "duration_sec": 90,
            "finalized": False,
        },
        db_path=isolated_db,
    )
    with sqlite3.connect(isolated_db) as conn:
        row = conn.execute(
            """
            SELECT played_at, finalized_at, checkpointed_at, listen_duration_sec, finalized
            FROM play_history
            WHERE session_id = 'mono-compact-1'
            """
        ).fetchone()
    assert row == (
        "2026-06-01T12:00:00.900000+00:00",
        "2026-06-01T12:00:00.900000+00:00",
        "2026-06-01T12:00:00.900000+00:00",
        120,
        1,
    )

    # A strictly newer sub-second compact-offset timestamp advances cleanly.
    await save_play_session(
        {
            "session_id": "mono-compact-1",
            "last_seen_at": "2026-06-01T12:00:00.950+0000",
            "finalized_at": "2026-06-01T12:00:00.950+0000",
            "checkpointed_at": "2026-06-01T12:00:00.950+0000",
            "username": "alice",
            "track_id": "tr-mono",
            "title": "Monotonic",
            "artist": "Artist",
            "album": "Album",
            "is_transcoding": 0,
            "duration_sec": 125,
            "finalized": True,
        },
        db_path=isolated_db,
    )
    with sqlite3.connect(isolated_db) as conn:
        advanced = conn.execute(
            """
            SELECT played_at, finalized_at, checkpointed_at, listen_duration_sec
            FROM play_history
            WHERE session_id = 'mono-compact-1'
            """
        ).fetchone()
    assert advanced == (
        "2026-06-01T12:00:00.950000+00:00",
        "2026-06-01T12:00:00.950000+00:00",
        "2026-06-01T12:00:00.950000+00:00",
        125,
    )

    # Basic-ISO and comma-decimal checkpoint retries preserve .900 and keep played_at_epoch non-NULL.
    for session_id, newer_ts, older_ts in (
        ("mono-basic-iso", "20250131T235959.900Z", "20250131T235959.100Z"),
        ("mono-comma-dec", "2025-01-31T23:59:59,900+00:00", "2025-01-31T23:59:59,100+00:00"),
    ):
        await save_play_session(
            {
                "session_id": session_id,
                "last_seen_at": newer_ts,
                "finalized_at": newer_ts,
                "checkpointed_at": newer_ts,
                "username": "alice",
                "track_id": "tr-mono-2",
                "title": "Subsecond",
                "artist": "Artist",
                "album": "Album",
                "is_transcoding": 0,
                "duration_sec": 80,
                "finalized": True,
            },
            db_path=isolated_db,
        )
        await save_play_session(
            {
                "session_id": session_id,
                "last_seen_at": older_ts,
                "finalized_at": older_ts,
                "checkpointed_at": older_ts,
                "username": "alice",
                "track_id": "tr-mono-2",
                "title": "Subsecond",
                "artist": "Artist",
                "album": "Album",
                "is_transcoding": 0,
                "duration_sec": 50,
                "finalized": False,
            },
            db_path=isolated_db,
        )
        with sqlite3.connect(isolated_db) as conn:
            res = conn.execute(
                """
                SELECT played_at, played_at_epoch, finalized_at, checkpointed_at
                FROM play_history
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()
        assert res == (
            "2025-01-31T23:59:59.900000+00:00",
            1738367999,
            "2025-01-31T23:59:59.900000+00:00",
            "2025-01-31T23:59:59.900000+00:00",
        )


# ── 8. v1/v2 null-transcoding replay & self-exported corrupt timestamp restore


@pytest.mark.asyncio
async def test_v1_v2_null_transcoding_archive_replay_and_corrupt_timestamp_self_export_restore(
    isolated_db, tmp_path
):
    await init_db(isolated_db)

    # Simulate a DB upgraded from v0.9.6 where format v1 & v2 archives with
    # is_transcoding=None were originally stored with is_transcoding=0 and
    # record_id = f"legacy-{fp_with_0}-0".
    for fmt_version, played_at, track_id in (
        (1, "2024-06-01T10:00:00+00:00", "tr-v1-null"),
        (2, "2024-06-02T10:00:00+00:00", "tr-v2-null"),
    ):
        v096_canonical = {
            "played_at": played_at,
            "client_name": None,
            "track_id": track_id,
            "title": f"Legacy v{fmt_version}",
            "artist": "Artist",
            "artist_id": None,
            "album": None,
            "album_id": None,
            "is_transcoding": 0,
            "listen_duration_sec": 120,
            "source_id": None,
            "source_name": None,
            "duration_confidence": "estimated",
        }
        v096_fp = _record_fingerprint("legacy_replayer", "history", v096_canonical)
        v096_record_id = f"legacy-{v096_fp}-0"
        with sqlite3.connect(isolated_db) as conn:
            conn.execute(
                """
                INSERT INTO play_history (
                    played_at, username, track_id, title, artist, is_transcoding,
                    listen_duration_sec, source, duration_confidence, record_id
                ) VALUES (?, 'legacy_replayer', ?, ?, 'Artist', 0, 120, 'import', 'estimated', ?)
                """,
                (played_at, track_id, f"Legacy v{fmt_version}", v096_record_id),
            )
            conn.commit()

        archive = {
            "format_version": fmt_version,
            "username": "legacy_replayer",
            "records": [
                {
                    "played_at": played_at,
                    "track_id": track_id,
                    "title": f"Legacy v{fmt_version}",
                    "artist": "Artist",
                    "is_transcoding": None,
                    "listen_duration_sec": 120,
                }
            ],
        }
        replay = await import_user_data(
            "legacy_replayer", archive, merge=True, db_path=isolated_db
        )
        assert replay["inserted"] == 0
        assert replay["skipped"] == 1
        assert replay["conflicts"] == 0

        # Fresh v0.10.0 DB double-import is also idempotent.
        fresh_v12_db = str(tmp_path / f"fresh-v{fmt_version}.db")
        await init_db(fresh_v12_db)
        first = await import_user_data(
            "legacy_replayer", archive, merge=True, db_path=fresh_v12_db
        )
        second = await import_user_data(
            "legacy_replayer", archive, merge=True, db_path=fresh_v12_db
        )
        assert first["inserted"] == 1 and first["conflicts"] == 0
        assert second["inserted"] == 0 and second["skipped"] == 1 and second["conflicts"] == 0

    # Genuine self-exported archive containing NULL, GARBAGE, +00:99, and 9999-...-0800
    # timestamps MUST restore 100% into an empty DB and skip 100% on replay.
    corrupt_src = str(tmp_path / "corrupt-src.db")
    corrupt_dst = str(tmp_path / "corrupt-dst.db")
    await init_db(corrupt_src)
    await init_db(corrupt_dst)

    anomalous_rows = [
        ("rec-null-ts", None, "tr-null-ts", "Null TS"),
        ("rec-garbage-ts", "2020-01-01T00:00:00GARBAGE", "tr-garb-ts", "Garbage TS"),
        ("rec-0099-ts", "2020-01-01T00:00:00+00:99", "tr-0099-ts", "Bad Offset TS"),
        ("rec-9999-ts", "9999-12-31T23:59:59-0800", "tr-9999-ts", "Overflow TS"),
    ]
    with sqlite3.connect(corrupt_src) as conn:
        for rec_id, played_at, tid, title in anomalous_rows:
            conn.execute(
                """
                INSERT INTO play_history (
                    played_at, played_at_epoch, username, track_id, title, artist,
                    is_transcoding, listen_duration_sec, source, source_id,
                    duration_confidence, finalized, record_id
                ) VALUES (?, NULL, 'corrupt_user', ?, ?, 'Artist', NULL, 60,
                          'poller', 'legacy', 'estimated', 1, ?)
                """,
                (played_at, tid, title, rec_id),
            )
        conn.execute(
            """
            INSERT INTO play_attempts (
                played_at, played_at_epoch, username, track_id, title, artist,
                is_transcoding, duration_sec, outcome, source_id,
                duration_confidence, record_id
            ) VALUES (NULL, NULL, 'corrupt_user', 'tr-att-null', 'Null Attempt',
                      'Artist', NULL, 8, 'short_play', 'legacy', 'estimated', 'att-null-ts')
            """
        )
        conn.commit()

    exported = await export_user_data("corrupt_user", db_path=corrupt_src)
    assert exported["record_count"] == 4
    assert exported["attempt_count"] == 1

    restored = await import_user_data(
        "corrupt_user", exported, merge=False, db_path=corrupt_dst
    )
    assert restored["imported"] == 4
    assert restored["attempts_imported"] == 1
    assert restored["conflicts"] == 0

    replayed = await import_user_data(
        "corrupt_user", exported, merge=True, db_path=corrupt_dst
    )
    assert replayed["inserted"] == 0
    assert replayed["skipped"] == 5
    assert replayed["conflicts"] == 0

    with sqlite3.connect(corrupt_dst) as conn:
        dst_rows = {
            r[0]: (r[1], r[2])
            for r in conn.execute(
                "SELECT record_id, played_at, played_at_epoch FROM play_history"
            ).fetchall()
        }
    assert dst_rows == {
        "rec-null-ts": (None, None),
        "rec-garbage-ts": ("2020-01-01T00:00:00GARBAGE", None),
        "rec-0099-ts": ("2020-01-01T00:00:00+00:99", None),
        "rec-9999-ts": ("9999-12-31T23:59:59-0800", None),
    }

    # Tampered fingerprint on a malformed/naive timestamp MUST still raise ValueError.
    tampered = json.loads(json.dumps(exported))
    tampered["records"][1]["fingerprint"] = "0" * 64
    with pytest.raises(ValueError, match="ISO 8601"):
        await import_user_data("corrupt_user", tampered, merge=True, db_path=corrupt_dst)


# ── 9. Playlist / song-history multi-user & v0.9.6 export->restore->re-ingest ─


@pytest.mark.asyncio
async def test_playlist_song_history_multiuser_and_v096_archive_restore_reingest_dedup(
    tmp_path,
):
    # Part A: Playlist & song-history multi-user Alice vs alice + legacy v0.9.6 key retry.
    multi_db = str(tmp_path / "multi-importers.db")
    await init_db(multi_db)

    pl_ts = "2025-02-01T10:00:00+00:00"
    sh_ts = "2025-02-01T11:00:00+00:00"
    sh_epoch_ms = 1738407600 * 1000
    with sqlite3.connect(multi_db) as conn:
        # Pre-upgrade v0.9.6 rows without username in external_event_key, owned by 'Alice'
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, username, track_id, title, artist, source,
                source_id, source_name, duration_confidence, external_event_key
            ) VALUES (?, 'Alice', 'tr-pl', 'Playlist Song', 'Artist', 'backfill',
                      'srv-1', 'Home', 'unknown', ?)
            """,
            (pl_ts, f"backfill:srv-1:tr-pl:{pl_ts}"),
        )
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, username, track_id, title, artist, source,
                source_id, source_name, duration_confidence, external_event_key
            ) VALUES (?, 'Alice', 'tr-sh', 'History Song', 'Artist', 'song_history',
                      'srv-1', 'Home', 'unknown', ?)
            """,
            (sh_ts, f"gsh:srv-1:tr-sh:{sh_ts}"),
        )
        conn.commit()

    pl_entry = [{"id": "tr-pl", "title": "Playlist Song", "artist": "Artist", "played": pl_ts}]
    sh_entry = [{"id": "tr-sh", "title": "History Song", "artist": "Artist", "playedAt": sh_epoch_ms}]

    alice_upper_pl, _ = normalize_playlist_entries(
        pl_entry, source_id="srv-1", source_name="Home", username="Alice"
    )
    alice_upper_sh, _ = normalize_song_history_entries(
        sh_entry, source_id="srv-1", source_name="Home", username="Alice"
    )
    alice_lower_pl, _ = normalize_playlist_entries(
        pl_entry, source_id="srv-1", source_name="Home", username="alice"
    )
    alice_lower_sh, _ = normalize_song_history_entries(
        sh_entry, source_id="srv-1", source_name="Home", username="alice"
    )

    # Pre-upgrade 'Alice' retries -> 0 duplicates
    assert await save_imported_events(alice_upper_pl + alice_upper_sh, db_path=multi_db) == 0
    # Distinct lowercase 'alice' -> 2 inserted (neither suppressed by 'Alice''s legacy keys!)
    assert await save_imported_events(alice_lower_pl + alice_lower_sh, db_path=multi_db) == 2
    # Retry lowercase 'alice' -> 0 duplicates
    assert await save_imported_events(alice_lower_pl + alice_lower_sh, db_path=multi_db) == 0

    # Part B: Genuine v0.9.6 export (WITHOUT external_event_key in JSON) -> restore into
    # empty v16 DB -> re-ingest all 3 sources (playlist, song-history, ListenBrainz) -> 0 dupes!
    src_db = str(tmp_path / "restore-reingest-src.db")
    dst_v096_db = str(tmp_path / "restore-reingest-v096.db")
    dst_v010_db = str(tmp_path / "restore-reingest-v010.db")
    await init_db(src_db)
    await init_db(dst_v096_db)
    await init_db(dst_v010_db)

    lb_cfg = ListenBrainzIngestConfig(
        token="secret",
        username="reingest_user",
        source_id="listenbrainz",
        source_name="ListenBrainz receiver",
    )
    lb_ts = 1_740_000_000
    lb_events = list(
        parse_submission(
            {
                "listen_type": "single",
                "payload": [
                    {
                        "listened_at": lb_ts,
                        "track_metadata": {
                            "artist_name": "LB Artist",
                            "track_name": "LB Track",
                            "release_name": "LB Album",
                            "additional_info": {
                                "recording_mbid": "mbid-reingest-1",
                                "duration_ms": 180000,
                            },
                        },
                    }
                ],
            },
            lb_cfg,
            now=datetime.fromtimestamp(lb_ts + 60, tz=timezone.utc),
        ).events
    )
    pl_events, _ = normalize_playlist_entries(
        [{"id": "tr-pl-re", "title": "PL Track", "artist": "PL Artist", "played": pl_ts}],
        source_id="srv-1",
        source_name="Home",
        username="reingest_user",
    )
    sh_events, _ = normalize_song_history_entries(
        [{"id": "tr-sh-re", "title": "SH Track", "artist": "SH Artist", "playedAt": sh_epoch_ms}],
        source_id="srv-1",
        source_name="Home",
        username="reingest_user",
    )
    all_three = pl_events + sh_events + lb_events
    assert await save_imported_events(all_three, db_path=src_db) == 3

    v010_export = await export_user_data("reingest_user", db_path=src_db)
    assert v010_export["record_count"] == 3
    assert all(rec.get("external_event_key") for rec in v010_export["records"])

    # Simulate a genuine v0.9.6 (141fae6) export that lacked external_event_key in the JSON.
    v096_export = json.loads(json.dumps(v010_export))
    for rec in v096_export["records"]:
        rec.pop("external_event_key", None)

    res_v096 = await import_user_data(
        "reingest_user", v096_export, merge=False, db_path=dst_v096_db
    )
    assert res_v096["imported"] == 3 and res_v096["conflicts"] == 0

    # Re-ingest all 3 events -> MUST insert 0 new rows (total stays 3, not 6)!
    assert await save_imported_events(all_three, db_path=dst_v096_db) == 0
    with sqlite3.connect(dst_v096_db) as conn:
        total, keyed = conn.execute(
            "SELECT COUNT(*), COUNT(external_event_key) FROM play_history "
            "WHERE username = 'reingest_user'"
        ).fetchone()
    assert (total, keyed) == (3, 3)

    # Also verify v0.10.0 export (with external_event_key) restores keys directly & skips re-ingest.
    res_v010 = await import_user_data(
        "reingest_user", v010_export, merge=False, db_path=dst_v010_db
    )
    assert res_v010["imported"] == 3 and res_v010["conflicts"] == 0
    assert await save_imported_events(all_three, db_path=dst_v010_db) == 0
    with sqlite3.connect(dst_v010_db) as conn:
        total_v010 = conn.execute(
            "SELECT COUNT(*) FROM play_history WHERE username = 'reingest_user'"
        ).fetchone()[0]
    assert total_v010 == 3
