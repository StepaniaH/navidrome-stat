"""Behavioral tests for Stage 1B operations, security controls, and coverage gaps."""

from __future__ import annotations

import asyncio
import errno
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import Request
from httpx import ASGITransport, AsyncClient

import src.docker_entrypoint as docker_entrypoint
import src.retention as retention_module
import src.routes.listenbrainz as lb_routes
from src.auth import (
    SESSION_COOKIE_NAME,
    LoginRateLimiter,
    is_auth_enabled,
    session_cookie_value,
    verify_login_access,
)
from src.database import init_db
from src.instance_lock import database_instance_lock
from src.main import app
from src.persistence import save_play_session
from src.server_registry import save_server
from src.source_config import set_saved_source_config
from src.stats_service import stats_service
from src.viewer_tokens import (
    create_viewer_token,
    delete_viewer_token,
    list_viewer_tokens,
)


def _fake_request(host: str = "127.0.0.1") -> Request:
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/auth/login",
        "raw_path": b"/api/auth/login",
        "query_string": b"",
        "headers": [],
        "client": (host, 12345),
        "server": ("test", 80),
        "root_path": "",
    }
    return Request(scope)


# ── instance_lock ─────────────────────────────────────────────────────────────


def test_instance_lock_rejects_in_process_contention_and_reraises_unexpected_oserror(
    tmp_path, monkeypatch
):
    db_file = str(tmp_path / "contended.db")
    with database_instance_lock(db_file):
        with pytest.raises(RuntimeError, match="Another Navidrome Stat instance"):
            with database_instance_lock(db_file):
                pass

    def boom(_fd, _op):
        raise OSError(errno.EIO, "disk I/O error")

    monkeypatch.setattr("src.instance_lock.fcntl.flock", boom)
    with pytest.raises(OSError) as exc_info:
        with database_instance_lock(db_file):
            pass
    assert exc_info.value.errno == errno.EIO


# ── retention ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_startup_retention_purge_logs_deleted_and_handles_errors(
    monkeypatch, caplog
):
    monkeypatch.setattr(
        retention_module.stats_service,
        "purge_retention",
        AsyncMock(return_value={"deleted": 4}),
    )
    with caplog.at_level("INFO", logger="src.retention"):
        await retention_module.run_startup_retention_purge()
    assert "removed 4 records" in caplog.text

    caplog.clear()
    monkeypatch.setattr(
        retention_module.stats_service,
        "purge_retention",
        AsyncMock(side_effect=RuntimeError("db locked")),
    )
    with caplog.at_level("ERROR", logger="src.retention"):
        await retention_module.run_startup_retention_purge()
    assert "Startup retention purge failed" in caplog.text
    assert "db locked" not in caplog.text


@pytest.mark.asyncio
async def test_retention_maintenance_loop_purges_recovers_from_errors_and_cancels(
    monkeypatch, caplog
):
    ticks = 0

    async def fake_sleep(_seconds):
        nonlocal ticks
        ticks += 1
        if ticks > 2:
            raise asyncio.CancelledError()

    purge = AsyncMock(
        side_effect=[
            {"deleted": 3},
            RuntimeError("transient error"),
        ]
    )
    monkeypatch.setattr(retention_module.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(retention_module.stats_service, "purge_retention", purge)

    with caplog.at_level("INFO", logger="src.retention"):
        with pytest.raises(asyncio.CancelledError):
            await retention_module.retention_maintenance_loop()

    assert purge.await_count == 2
    assert "removed 3 records" in caplog.text
    assert "Retention maintenance failed" in caplog.text


# ── ListenBrainz route edge cases ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_listenbrainz_routes_disabled_invalid_config_and_error_responses(
    isolated_db, monkeypatch
):
    await init_db(isolated_db)
    monkeypatch.delenv("LISTENBRAINZ_INGEST_TOKEN", raising=False)
    monkeypatch.delenv("LISTENBRAINZ_INGEST_USERNAME", raising=False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 404 when disabled
        assert (await ac.get("/1/validate-token")).status_code == 404
        assert (await ac.post("/1/submit-listens", json={})).status_code == 404

        # 503 when ingest configuration is invalid
        with patch.object(
            lb_routes,
            "load_ingest_config",
            side_effect=RuntimeError("invalid config"),
        ):
            assert (await ac.get("/1/validate-token")).status_code == 503

        # Enabled receiver checks
        monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-token-test")
        monkeypatch.setenv("LISTENBRAINZ_INGEST_USERNAME", "listener")
        headers = {"Authorization": "Token lb-token-test"}

        # Invalid token on validate-token returns 200 with valid=False
        invalid_tok = await ac.get(
            "/1/validate-token",
            headers={"Authorization": "Token wrong-secret"},
        )
        assert invalid_tok.status_code == 200
        assert invalid_tok.json()["valid"] is False

        # Bad JSON returns 400
        bad_json = await ac.post(
            "/1/submit-listens",
            headers={**headers, "Content-Type": "application/json"},
            content=b"{not-valid-json",
        )
        assert bad_json.status_code == 400

        # Non-numeric Content-Length returns 400
        bad_cl = await ac.post(
            "/1/submit-listens",
            headers={**headers, "Content-Length": "not-a-number"},
            content=b"{}",
        )
        assert bad_cl.status_code == 400

        # Oversized Content-Length returns 413 before reading body
        too_big = await ac.post(
            "/1/submit-listens",
            headers={**headers, "Content-Length": str(lb_routes.LISTENBRAINZ_MAX_PAYLOAD_BYTES + 1)},
            content=b"{}",
        )
        assert too_big.status_code == 413

        # Persistence failure returns 503 without leaking exception text
        valid_payload = {
            "listen_type": "single",
            "payload": [
                {
                    "listened_at": 1_788_937_200,
                    "track_metadata": {
                        "artist_name": "Artist",
                        "track_name": "Track",
                    },
                }
            ],
        }
        with patch.object(
            lb_routes.stats_service,
            "record_imported_events",
            AsyncMock(side_effect=RuntimeError("sensitive-db-detail")),
        ):
            failed = await ac.post("/1/submit-listens", headers=headers, json=valid_payload)
        assert failed.status_code == 503
        assert "sensitive-db-detail" not in failed.text


# ── Auth: managed viewer tokens, cookie expiry, CSRF, rate-limiter hygiene ────


def test_login_rate_limiter_evicts_expired_and_caps_keys(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("src.auth.time.monotonic", lambda: clock[0])
    limiter = LoginRateLimiter(max_attempts=2, window_sec=10, max_keys=3)

    # Clean check never allocates an entry
    assert limiter.check(_fake_request("10.0.0.1")) is None
    assert len(limiter._attempts) == 0

    for idx in range(5):
        limiter.record_failure(_fake_request(f"10.0.0.{idx}"))
    assert len(limiter._attempts) <= 3

    # After window expires, check prunes key cleanly
    clock[0] += 20.0
    assert limiter.check(_fake_request("10.0.0.4")) is None
    assert limiter._key(_fake_request("10.0.0.4")) not in limiter._attempts


@pytest.mark.asyncio
async def test_session_cookie_expiry_and_csrf_edge_cases(isolated_db, monkeypatch):
    for var in (
        "STATS_API_TOKEN",
        "STATS_READ_ONLY_TOKEN",
        "STATS_READ_ONLY_SOURCE_ID",
        "STATS_READ_ONLY_USERNAME",
        "LISTENBRAINZ_INGEST_TOKEN",
    ):
        monkeypatch.delenv(var, raising=False)
    await init_db(isolated_db)
    await stats_service.invalidate()

    # Auth becomes enabled when only a managed viewer token exists
    assert is_auth_enabled() is False
    created = await create_viewer_token(name="Solo Viewer", username="eva", db_path=isolated_db)
    assert is_auth_enabled() is True
    assert verify_login_access(created["token"]).username == "eva"

    # Deleting missing token returns False / 404
    assert await delete_viewer_token("nonexistent-id", db_path=isolated_db) is False
    assert await delete_viewer_token(created["id"], db_path=isolated_db) is True
    assert await list_viewer_tokens(db_path=isolated_db) == []
    assert is_auth_enabled() is False

    monkeypatch.setenv("STATS_API_TOKEN", "admin-sec-tok")
    monkeypatch.setenv("STATS_READ_ONLY_TOKEN", "env-viewer-tok")

    # Expired cookie is rejected
    expired_cookie = session_cookie_value("admin", max_age=-10)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        ac.cookies.set(SESSION_COOKIE_NAME, expired_cookie)
        assert (await ac.get("/api/privacy/settings")).status_code == 401

        # Malformed cookie is rejected
        ac.cookies.set(SESSION_COOKIE_NAME, "v2.admin.notanint.1.deadbeef")
        assert (await ac.get("/api/privacy/settings")).status_code == 401

        # Valid admin cookie
        valid_cookie = session_cookie_value("admin")
        ac.cookies.set(SESSION_COOKIE_NAME, valid_cookie)

        # Sec-Fetch-Site: cross-site blocked
        r_sfs = await ac.put(
            "/api/privacy/settings",
            json={"retention_days": 90},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert r_sfs.status_code == 403

        # Origin: null blocked
        r_null = await ac.put(
            "/api/privacy/settings",
            json={"retention_days": 90},
            headers={"Origin": "null"},
        )
        assert r_null.status_code == 403

        # X-Forwarded-Host match allowed
        r_xfh = await ac.put(
            "/api/privacy/settings",
            json={"retention_days": 90},
            headers={
                "Origin": "https://stats.example.com",
                "X-Forwarded-Host": "stats.example.com, proxy.internal",
            },
        )
        assert r_xfh.status_code == 200

        # Bearer token bypasses cookie CSRF guard even with cross-origin header
        r_bearer = await ac.put(
            "/api/privacy/settings",
            json={"retention_days": 180},
            headers={
                "Authorization": "Bearer admin-sec-tok",
                "Origin": "https://another.example",
            },
        )
        assert r_bearer.status_code == 200

        # Admin DELETE missing viewer token -> 404
        assert (
            await ac.delete(
                "/api/auth/viewer-tokens/missing",
                headers={"Authorization": "Bearer admin-sec-tok"},
            )
        ).status_code == 404

        # Env viewer cookie works too
        env_viewer_cookie = session_cookie_value("viewer")
        ac.cookies.set(SESSION_COOKIE_NAME, env_viewer_cookie)
        assert (await ac.get("/api/stats/collection-status")).status_code == 200
        assert (await ac.get("/settings/", follow_redirects=False)).status_code == 303


# ── Online backup & Web artist-backfill error/edge paths ──────────────────────


@pytest.mark.asyncio
async def test_backup_returns_503_when_database_missing(tmp_path, monkeypatch):
    missing_db = str(tmp_path / "does-not-exist.db")
    monkeypatch.setattr("src.config.DATABASE_PATH", missing_db)
    for var in ("STATS_API_TOKEN", "STATS_READ_ONLY_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/privacy/backup")
    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_web_artist_backfill_edge_cases_and_legacy_db_fallback(isolated_db, monkeypatch):
    for var in (
        "STATS_API_TOKEN",
        "STATS_READ_ONLY_TOKEN",
        "NAVIDROME_URL",
        "NAVIDROME_USER",
        "NAVIDROME_PASS",
    ):
        monkeypatch.delenv(var, raising=False)
    await init_db(isolated_db)
    await stats_service.invalidate()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Unknown server -> 404
        assert (await ac.get("/api/servers/unknown/artist-backfill")).status_code == 404
        assert (
            await ac.post("/api/servers/unknown/artist-backfill", json={"apply": False})
        ).status_code == 404

        # Legacy without credentials -> status works (0), run returns 409
        leg_status = await ac.get("/api/servers/legacy/artist-backfill")
        assert leg_status.status_code == 200
        assert leg_status.json()["missing_track_count"] == 0
        assert (
            await ac.post("/api/servers/legacy/artist-backfill", json={"apply": False})
        ).status_code == 409

        # Save fallback DB credentials for legacy -> POST preview & apply with 0 changes
        await set_saved_source_config(
            url="http://navidrome.example.invalid:4533",
            user="admin",
            password="fallback-password",
            db_path=isolated_db,
        )
        preview = await ac.post(
            "/api/servers/legacy/artist-backfill",
            json={"apply": False, "limit": 10},
        )
        assert preview.status_code == 200
        assert preview.json()["mode"] == "preview"
        assert preview.json()["updated"] is None

        applied_empty = await ac.post(
            "/api/servers/legacy/artist-backfill",
            json={"apply": True, "limit": 10},
        )
        assert applied_empty.status_code == 200
        assert applied_empty.json()["updated"] == {"history_rows": 0, "attempt_rows": 0}

        # Upstream error maps to 502 without leaking exception text
        await save_server(
            {
                "id": "srv-err",
                "display_name": "Error Server",
                "url": "http://navidrome.example.invalid:4533",
                "username": "admin",
                "password": "pw",
                "enabled": True,
            },
            db_path=isolated_db,
        )
        await save_play_session(
            {
                "session_id": "s-err-1",
                "last_seen_at": "2026-07-02T12:00:00+00:00",
                "username": "listener",
                "track_id": "song-err-1",
                "title": "Song",
                "artist": "Artist",
                "artists": None,
                "duration_sec": 120,
                "finalized": True,
                "source_id": "srv-err",
            },
            db_path=isolated_db,
        )
        with patch(
            "src.routes.servers.preview_artist_backfill",
            AsyncMock(side_effect=RuntimeError("upstream-secret-url")),
        ):
            err_resp = await ac.post(
                "/api/servers/srv-err/artist-backfill",
                json={"apply": False},
            )
        assert err_resp.status_code == 502
        assert "upstream-secret-url" not in err_resp.text


# ── Docker entrypoint PUID/PGID behavior ──────────────────────────────────────


def test_docker_entrypoint_parse_and_privilege_drop(tmp_path, monkeypatch):
    assert docker_entrypoint._parse_posix_id(None, default=1000) == 1000
    assert docker_entrypoint._parse_posix_id("  ", default=1000) == 1000
    assert docker_entrypoint._parse_posix_id("abc", default=1000) == 1000
    assert docker_entrypoint._parse_posix_id("-5", default=1000) == 1000
    assert docker_entrypoint._parse_posix_id("99", default=1000) == 99

    # Non-root skips privilege drop
    monkeypatch.setattr("os.getuid", lambda: 1000)
    setuid_mock = Mock()
    monkeypatch.setattr("os.setuid", setuid_mock)
    docker_entrypoint.drop_privileges_if_root(data_dir=tmp_path / "data")
    setuid_mock.assert_not_called()

    # Root prepares /data, chowns mismatched files, and drops privileges to PUID/PGID
    data_dir = tmp_path / "root-data"
    sub_dir = data_dir / "nested"
    sub_dir.mkdir(parents=True)
    db_file = sub_dir / "navidrome_stats.db"
    db_file.write_bytes(b"sqlite")

    monkeypatch.setattr("os.getuid", lambda: 0)
    monkeypatch.setenv("PUID", "99")
    monkeypatch.setenv("PGID", "100")
    chown_calls = []
    monkeypatch.setattr("os.lchown", lambda p, u, g: chown_calls.append((Path(p), u, g)))
    setgroups_mock = Mock()
    setgid_mock = Mock()
    setuid_mock = Mock()
    monkeypatch.setattr("os.setgroups", setgroups_mock)
    monkeypatch.setattr("os.setgid", setgid_mock)
    monkeypatch.setattr("os.setuid", setuid_mock)

    docker_entrypoint.drop_privileges_if_root(data_dir=data_dir)
    assert any(u == 99 and g == 100 for _, u, g in chown_calls)
    setgroups_mock.assert_called_once_with([])
    setgid_mock.assert_called_once_with(100)
    setuid_mock.assert_called_once_with(99)

    # main() invokes execvp with default command when argv is empty
    exec_mock = Mock()
    monkeypatch.setattr("os.execvp", exec_mock)
    monkeypatch.setattr("os.getuid", lambda: 1000)
    docker_entrypoint.main([])
    exec_mock.assert_called_once_with(
        docker_entrypoint.DEFAULT_CMD[0],
        docker_entrypoint.DEFAULT_CMD,
    )
