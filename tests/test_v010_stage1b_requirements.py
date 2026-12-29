"""Requirement-driven black-box acceptance tests for v0.10.0 Stage 1B."""

from __future__ import annotations

import io
import json
import sqlite3
import tarfile
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

import src.supporter as supporter_module
from src.database import init_db
from src.main import app
from src.persistence import save_play_session
from src.server_registry import save_server
from src.stats_service import stats_service


@pytest.fixture
async def stage1b_db(isolated_db, monkeypatch):
    for name in (
        "NAVIDROME_URL",
        "NAVIDROME_USER",
        "NAVIDROME_PASS",
        "STATS_API_TOKEN",
        "STATS_READ_ONLY_TOKEN",
        "STATS_READ_ONLY_SOURCE_ID",
        "STATS_READ_ONLY_USERNAME",
        "LISTENBRAINZ_INGEST_TOKEN",
        "LISTENBRAINZ_INGEST_USERNAME",
    ):
        monkeypatch.delenv(name, raising=False)
    await init_db(isolated_db)
    await stats_service.invalidate()
    yield isolated_db
    await stats_service.invalidate()


@pytest.mark.asyncio
async def test_online_backup_produces_consistent_sqlite_snapshot_and_controls_secret_key(
    stage1b_db, monkeypatch
):
    monkeypatch.setenv("STATS_API_TOKEN", "admin-token-stage1b")
    monkeypatch.setenv("STATS_READ_ONLY_TOKEN", "viewer-token-stage1b")

    await save_server(
        {
            "id": "srv-backup",
            "display_name": "Backup Server",
            "url": "http://navidrome.example.invalid:4533",
            "username": "admin",
            "password": "super-secret-password",
            "enabled": False,
        },
        db_path=stage1b_db,
    )
    await save_play_session(
        {
            "session_id": "s-backup-1",
            "last_seen_at": "2026-07-01T12:00:00+00:00",
            "username": "ondrej",
            "track_id": "tr-b1",
            "title": "Moldau",
            "artist": "Smetana",
            "album": "Ma vlast",
            "duration_sec": 720,
            "finalized": True,
            "source_id": "srv-backup",
        },
        db_path=stage1b_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Viewer forbidden
        denied = await client.get(
            "/api/privacy/backup",
            headers={"Authorization": "Bearer viewer-token-stage1b"},
        )
        assert denied.status_code == 403

        # Default backup excludes secret.key
        resp = await client.get(
            "/api/privacy/backup",
            headers={"Authorization": "Bearer admin-token-stage1b"},
        )
        assert resp.status_code == 200
        assert "attachment" in resp.headers.get("content-disposition", "")

        with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tar:
            names = set(tar.getnames())
            assert "navidrome_stats.db" in names
            assert "manifest.json" in names
            assert "secret.key" not in names
            manifest = json.loads(tar.extractfile("manifest.json").read().decode("utf-8"))
            assert manifest["includes_secret_key"] is False
            db_bytes = tar.extractfile("navidrome_stats.db").read()

        with tempfile.TemporaryDirectory() as tmpdir:
            restored_db = Path(tmpdir) / "restored.db"
            restored_db.write_bytes(db_bytes)
            with sqlite3.connect(restored_db) as conn:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                count = conn.execute("SELECT COUNT(*) FROM play_history").fetchone()[0]
            assert integrity == "ok"
            assert count == 1

        # Opt-in backup includes secret.key
        resp_with_key = await client.get(
            "/api/privacy/backup?include_secret_key=true",
            headers={"Authorization": "Bearer admin-token-stage1b"},
        )
        assert resp_with_key.status_code == 200
        with tarfile.open(fileobj=io.BytesIO(resp_with_key.content), mode="r:gz") as tar:
            assert "secret.key" in set(tar.getnames())


@pytest.mark.asyncio
async def test_web_artist_backfill_and_listenbrainz_cover_fallback_work_online(
    stage1b_db, monkeypatch
):
    await save_server(
        {
            "id": "srv-collab",
            "display_name": "Main Navidrome",
            "url": "http://navidrome.example.invalid:4533",
            "username": "admin",
            "password": "secret-password",
            "enabled": True,
        },
        db_path=stage1b_db,
    )
    await save_play_session(
        {
            "session_id": "s-missing-artists",
            "last_seen_at": "2026-07-02T12:00:00+00:00",
            "username": "listener",
            "track_id": "song-collab-1",
            "title": "Piggies (Live)",
            "artist": "George Harrison, Eric Clapton",
            "artists": None,
            "album": "Live in Japan",
            "album_id": "alb-live",
            "duration_sec": 176,
            "finalized": True,
            "source_id": "srv-collab",
        },
        db_path=stage1b_db,
    )

    fake_song_response = {
        "subsonic-response": {
            "status": "ok",
            "song": {
                "id": "song-collab-1",
                "artists": [
                    {"id": "ar-1", "name": "George Harrison"},
                    {"id": "ar-2", "name": "Eric Clapton"},
                ],
            },
        }
    }

    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    with (
        patch("src.client.NavidromeClient.get_song", new=AsyncMock(return_value=fake_song_response)),
        patch(
            "src.client.NavidromeClient.search3",
            new=AsyncMock(
                return_value={
                    "subsonic-response": {
                        "status": "ok",
                        "searchResult3": {
                            "album": [
                                {
                                    "id": "nd-alb-99",
                                    "name": "Live in Japan",
                                    "artist": "George Harrison",
                                }
                            ]
                        },
                    }
                }
            ),
        ),
        patch(
            "src.client.NavidromeClient.get_cover_art",
            new=AsyncMock(
                side_effect=lambda item_id, size=300: (
                    (png_bytes, "image/png") if item_id == "nd-alb-99" else None
                )
            ),
        ),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            status_resp = await client.get("/api/servers/srv-collab/artist-backfill")
            assert status_resp.status_code == 200
            assert status_resp.json()["missing_track_count"] == 1
            assert status_resp.json()["missing_history_rows"] == 1

            apply_resp = await client.post(
                "/api/servers/srv-collab/artist-backfill",
                json={"apply": True, "limit": 100},
            )
            assert apply_resp.status_code == 200
            assert apply_resp.json()["updated"]["history_rows"] == 1

            dash = (
                await client.get("/api/stats/dashboard?days=0&artist_mode=separate")
            ).json()
            names = [a["artist"] for a in dash["top_artists"]]
            assert "George Harrison" in names and "Eric Clapton" in names

            # ListenBrainz source_id cover art fallback to configured single Navidrome server + ETag 304
            monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-cover-token")
            cover_resp = await client.get(
                "/api/coverart",
                params={
                    "source_id": "listenbrainz",
                    "id": "06482680-7502-4c8f-b737-58a2fe977968",
                    "album": "Live in Japan",
                    "artist": "George Harrison",
                },
            )
            assert cover_resp.status_code == 200
            etag = cover_resp.headers.get("etag")
            assert etag
            not_mod = await client.get(
                "/api/coverart",
                params={
                    "source_id": "listenbrainz",
                    "id": "06482680-7502-4c8f-b737-58a2fe977968",
                    "album": "Live in Japan",
                    "artist": "George Harrison",
                },
                headers={"If-None-Match": etag},
            )
            assert not_mod.status_code == 304


@pytest.mark.asyncio
async def test_session_revocation_csrf_origin_guard_and_managed_viewer_tokens(
    stage1b_db, monkeypatch
):
    # Creating a viewer token without STATS_API_TOKEN configured must fail with 409
    # so an unauthenticated instance cannot accidentally lock out administrator access!
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as unauth_client:
        lockout_attempt = await unauth_client.post(
            "/api/auth/viewer-tokens",
            json={"name": "Accidental Lockout", "username": "klara"},
        )
        assert lockout_attempt.status_code == 409

    monkeypatch.setenv("STATS_API_TOKEN", "admin-secret-token")

    await save_play_session(
        {
            "session_id": "s-klara",
            "last_seen_at": "2026-07-05T10:00:00+00:00",
            "username": "klara",
            "track_id": "tr-k1",
            "title": "Klara Song",
            "artist": "Klara Artist",
            "album": "Klara Album",
            "duration_sec": 200,
            "finalized": True,
            "source_id": "srv-1",
        },
        db_path=stage1b_db,
    )
    await save_play_session(
        {
            "session_id": "s-ondrej",
            "last_seen_at": "2026-07-05T11:00:00+00:00",
            "username": "ondrej",
            "track_id": "tr-o1",
            "title": "Ondrej Song",
            "artist": "Ondrej Artist",
            "album": "Ondrej Album",
            "duration_sec": 200,
            "finalized": True,
            "source_id": "srv-1",
        },
        db_path=stage1b_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as admin_client:
        # Unauthenticated /docs stays protected (401), and authenticated /docs serves HTML
        assert (await admin_client.get("/docs")).status_code == 401

        login = await admin_client.post("/api/auth/login", json={"token": "admin-secret-token"})
        assert login.status_code == 200
        docs_page = await admin_client.get("/docs")
        assert docs_page.status_code == 200
        assert "text/html" in docs_page.headers.get("content-type", "")

        # Cross-origin cookie mutation is blocked with 403
        csrf_blocked = await admin_client.put(
            "/api/privacy/settings",
            json={"retention_days": 365},
            headers={"Origin": "https://evil.example"},
        )
        assert csrf_blocked.status_code == 403

        # Same-origin cookie mutation succeeds
        same_origin = await admin_client.put(
            "/api/privacy/settings",
            json={"retention_days": 365},
            headers={"Origin": "http://test"},
        )
        assert same_origin.status_code == 200

        # OpenAPI schema excludes HTML page routes and marks legacy granular stats endpoints deprecated
        openapi = (await admin_client.get("/openapi.json")).json()
        assert "/" not in openapi["paths"]
        assert "/settings" not in openapi["paths"]
        assert "/review" not in openapi["paths"]
        assert "/history" not in openapi["paths"]
        assert openapi["paths"]["/api/stats/summary"]["get"].get("deprecated") is True

        # Create managed viewer token scoped to username="klara"
        created = await admin_client.post(
            "/api/auth/viewer-tokens",
            json={"name": "Klara Mobile", "username": "klara"},
        )
        assert created.status_code in (200, 201)
        token_payload = created.json()
        klara_secret = token_payload["token"]
        token_id = token_payload["id"]
        assert klara_secret and len(klara_secret) >= 24

        listed = (await admin_client.get("/api/auth/viewer-tokens")).json()
        assert len(listed) == 1
        assert "token" not in listed[0] or listed[0].get("token") is None
        assert listed[0]["username"] == "klara"

        # Use Klara's viewer token in a separate browser client
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as viewer_client:
            v_login = await viewer_client.post("/api/auth/login", json={"token": klara_secret})
            assert v_login.status_code == 200
            assert v_login.json()["access_level"] == "viewer"
            assert v_login.json()["username"] == "klara"

            # Viewer only sees Klara's 1 play, never Ondrej's play
            v_dash = (await viewer_client.get("/api/stats/dashboard?days=0")).json()
            assert v_dash["summary"]["total_plays"] == 1
            assert (await viewer_client.get("/api/stats/dashboard?days=0&username=ondrej")).status_code == 403

            # Viewer navigating to /settings gets redirected cleanly instead of raw JSON 403
            v_settings = await viewer_client.get("/settings", follow_redirects=False)
            assert v_settings.status_code in (302, 303, 307)

            # Admin revoking Klara's viewer token immediately invalidates Klara's session cookie
            rev = await admin_client.delete(f"/api/auth/viewer-tokens/{token_id}")
            assert rev.status_code == 200
            after_rev = await viewer_client.get("/api/stats/dashboard?days=0")
            assert after_rev.status_code == 401

        # Admin revoking all sessions invalidates admin's own cookie
        revoke_all = await admin_client.post("/api/auth/sessions/revoke")
        assert revoke_all.status_code == 200
        assert (await admin_client.get("/api/privacy/settings")).status_code == 401


@pytest.mark.asyncio
async def test_supporter_uses_cryptography_english_about_secret_free_status_and_lock_sync(
    stage1b_db,
):
    # 1. Custom pure-Python BigInt curve helpers removed in favor of cryptography
    assert not hasattr(supporter_module, "_scalar_mul")
    assert not hasattr(supporter_module, "_point_add")

    # 2. /api/about returns English canonical feature metadata
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        about = (await client.get("/api/about")).json()
        assert about["features"]
        assert all(all(ord(ch) < 128 or ch in "·—" for ch in item) for item in about["features"])

    # 3. Read-only server list / collection-status / diagnostics do not decrypt saved passwords
    await save_server(
        {
            "id": "srv-enc",
            "display_name": "Encrypted Server",
            "url": "http://navidrome.example.invalid:4533",
            "username": "admin",
            "password": "encrypted-password",
            "enabled": True,
        },
        db_path=stage1b_db,
    )
    with patch("src.secretbox.decrypt", side_effect=AssertionError("Should not decrypt on read-only status")):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/api/servers")).status_code == 200
            assert (await client.get("/api/stats/collection-status")).status_code == 200
            assert (await client.get("/api/diagnostics")).status_code == 200

    # 4. Every direct pin in requirements.txt matches requirements.lock
    root = Path(__file__).resolve().parent.parent
    direct = {}
    for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "==" in stripped:
            pkg, ver = stripped.split("==", 1)
            direct[pkg.strip().lower()] = ver.strip()
    locked = {}
    for line in (root / "requirements.lock").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "==" in stripped:
            pkg, ver = stripped.split("==", 1)
            locked[pkg.strip().lower()] = ver.strip()
    for pkg, ver in direct.items():
        assert locked.get(pkg) == ver, f"requirements.lock drift for {pkg}: {locked.get(pkg)} != {ver}"
