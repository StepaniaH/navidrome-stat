"""Requirement-driven black-box tests for v0.10.0 Stage A backend polish fixes."""

from __future__ import annotations

import hashlib
import hmac
import importlib
import io
import sqlite3
import sys
import tarfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path, PosixPath
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

import src.backup as backup_module
import src.collectors as collectors_module
import src.review_queries as review_queries_module
import src.routes.stats as stats_routes
import src.secretbox as secretbox
import src.viewer_tokens as viewer_tokens_module
from src.auth import SESSION_COOKIE_NAME
from src.coverart import CoverArtService
from src.database import (
    get_playback_history,
    get_review_summary,
    get_summary,
    get_time_bucket_stats,
    get_top_artists,
    init_db,
    save_play_session,
)
from src.listenbrainz_ingest import ListenBrainzIngestConfig, parse_submission, playing_now_store
from src.main import app
from src.privacy_ops import IMPORT_MAX_PAYLOAD_BYTES
from src.server_registry import save_server
from src.sessions import PlaybackPersistenceError, PlaybackSessionTracker
from src.stats_service import stats_service
from src.viewer_tokens import create_viewer_token, invalidate_auth_store_cache

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
async def polish_db(isolated_db, monkeypatch):
    for var in (
        "NAVIDROME_URL",
        "NAVIDROME_USER",
        "NAVIDROME_PASS",
        "STATS_API_TOKEN",
        "STATS_READ_ONLY_TOKEN",
        "STATS_READ_ONLY_SOURCE_ID",
        "STATS_READ_ONLY_USERNAME",
        "LISTENBRAINZ_INGEST_TOKEN",
        "LISTENBRAINZ_INGEST_USERNAME",
        "LISTENBRAINZ_INGEST_SOURCE_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    await init_db(isolated_db)
    await stats_service.invalidate()
    invalidate_auth_store_cache()
    collectors_module.session_tracker._sessions.clear()
    monkeypatch.setattr(collectors_module, "_runtime_trackers", [])
    playing_now_store.reset()
    yield isolated_db
    await stats_service.invalidate()
    invalidate_auth_store_cache()
    collectors_module.session_tracker._sessions.clear()
    playing_now_store.reset()


def _play(
    ts: str,
    *,
    session_id: str,
    username: str = "alice",
    client_name: str = "Feishin",
    track_id: str | None = "tr-1",
    title: str = "Track 1",
    artist: str = "Artist 1",
    artist_id: str | None = None,
    artists: list[dict] | None = None,
    album: str | None = "Album 1",
    album_id: str | None = None,
    is_transcoding: int | None = 0,
    duration_sec: int | None = 200,
    source_id: str = "srv-1",
    source_name: str = "Server 1",
) -> dict:
    return {
        "session_id": session_id,
        "last_seen_at": ts,
        "username": username,
        "client_name": client_name,
        "track_id": track_id,
        "title": title,
        "artist": artist,
        "artist_id": artist_id,
        "artists": artists,
        "album": album,
        "album_id": album_id,
        "is_transcoding": is_transcoding,
        "duration_sec": duration_sec,
        "duration_confidence": "reported" if duration_sec is not None else "unknown",
        "finalized": True,
        "source_id": source_id,
        "source_name": source_name,
    }


# ── 1. Year-in-Review: Rollover Year, recorded_years, Provenance, Metric Parity, Cache ──


@pytest.mark.asyncio
async def test_review_implicit_year_rolls_back_to_latest_recorded_year_and_exposes_recorded_years(
    polish_db, monkeypatch
):
    await save_play_session(
        _play("2025-05-10T10:00:00+00:00", session_id="s-2025", track_id="t-25"),
        db_path=polish_db,
    )
    await save_play_session(
        _play("2026-11-20T10:00:00+00:00", session_id="s-2026", track_id="t-26"),
        db_path=polish_db,
    )

    class Jan2027DateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            base = datetime(2027, 1, 1, 0, 5, 0, tzinfo=timezone.utc)
            return base.astimezone(tz) if tz is not None else base.replace(tzinfo=None)

    monkeypatch.setattr(review_queries_module, "datetime", Jan2027DateTime)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        implicit = await client.get("/api/stats/review?timezone=UTC")
        assert implicit.status_code == 200
        body = implicit.json()
        assert body["year"] == 2026
        assert body["recorded_years"] == [2026, 2025]
        assert body["available_years"] == [2027, 2026, 2025]
        assert body["total_plays"] == 1

        # Explicit month without year stays on now_year (2027)
        with_month = await client.get("/api/stats/review?month=1&timezone=UTC")
        assert with_month.status_code == 200
        assert with_month.json()["year"] == 2027
        assert with_month.json()["month"] == 1
        assert with_month.json()["recorded_years"] == [2026, 2025]

        # Explicit empty year 2027 stays 2027 while recorded_years stays [2026, 2025]
        explicit_empty = await client.get("/api/stats/review?year=2027&timezone=UTC")
        assert explicit_empty.status_code == 200
        assert explicit_empty.json()["year"] == 2027
        assert explicit_empty.json()["total_plays"] == 0
        assert explicit_empty.json()["recorded_years"] == [2026, 2025]
        assert explicit_empty.json()["available_years"] == [2027, 2026, 2025]

        # Scoped to a user with zero history -> resolves to now_year (2027) with recorded_years=[]
        empty_user = await client.get("/api/stats/review?username=nobody&timezone=UTC")
        assert empty_user.status_code == 200
        assert empty_user.json()["year"] == 2027
        assert empty_user.json()["recorded_years"] == []
        assert empty_user.json()["available_years"] == [2027]


@pytest.mark.asyncio
async def test_artist_artwork_provenance_pairs_coherent_source_and_cover_art_id(polish_db):
    # Prior year play so Coherent Artist is also rising_artist
    await save_play_session(
        _play(
            "2025-06-01T10:00:00+00:00",
            session_id="prev-coh",
            track_id="tr-prev",
            artist="Coherent Artist",
            artist_id="ar-from-a",
            album_id="alb-from-a",
            source_id="srv-a",
            duration_sec=100,
        ),
        db_path=polish_db,
    )
    # 2026-03: Coherent Artist has plays on srv-z (no artist_id, album_id='alb-from-z')
    # and on srv-a (artist_id='ar-from-a', album_id='alb-from-a').
    # Under All Servers, artist_id='ar-from-a' MUST be paired with source_id='srv-a', never 'srv-z'.
    for idx in range(3):
        await save_play_session(
            _play(
                f"2026-03-0{idx + 1}T10:00:00+00:00",
                session_id=f"coh-z-{idx}",
                track_id=f"tr-cz-{idx}",
                artist="Coherent Artist",
                artist_id=None,
                album="Z Album",
                album_id="alb-from-z",
                source_id="srv-z",
                duration_sec=100,
            ),
            db_path=polish_db,
        )
    await save_play_session(
        _play(
            "2026-03-10T10:00:00+00:00",
            session_id="coh-a-1",
            track_id="tr-ca-1",
            artist="Coherent Artist",
            artist_id="ar-from-a",
            album="A Album",
            album_id="alb-from-a",
            source_id="srv-a",
            duration_sec=400,
        ),
        db_path=polish_db,
    )
    # 2026-04: Fallback Artist has NO artist_id anywhere; srv-b has album_id='alb-only-b',
    # srv-z has neither artist_id nor album_id. cover_art_id='alb-only-b' MUST pair with source_id='srv-b'.
    await save_play_session(
        _play(
            "2026-04-01T10:00:00+00:00",
            session_id="fb-b-1",
            track_id="tr-fb-b",
            artist="Fallback Artist",
            artist_id=None,
            album="B Album",
            album_id="alb-only-b",
            source_id="srv-b",
            duration_sec=200,
        ),
        db_path=polish_db,
    )
    for idx in range(2):
        await save_play_session(
            _play(
                f"2026-04-0{idx + 2}T10:00:00+00:00",
                session_id=f"fb-z-{idx}",
                track_id=f"tr-fb-z-{idx}",
                artist="Fallback Artist",
                artist_id=None,
                album="Z NoArt",
                album_id=None,
                source_id="srv-z",
                duration_sec=100,
            ),
            db_path=polish_db,
        )
    # Collaboration for separate mode provenance check
    await save_play_session(
        _play(
            "2026-05-01T10:00:00+00:00",
            session_id="collab-1",
            track_id="tr-col",
            artist="Solo One feat. Solo Two",
            artists=[{"name": "Solo One", "id": "ar-s1"}, {"name": "Solo Two", "id": None}],
            album="Collab LP",
            album_id="alb-collab",
            source_id="srv-c",
            duration_sec=250,
        ),
        db_path=polish_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for metric in ("plays", "listen_time"):
            dash = (await client.get(f"/api/stats/dashboard?days=0&metric={metric}")).json()
            by_name = {a["artist"]: a for a in dash["top_artists"]}
            assert by_name["Coherent Artist"]["source_id"] == "srv-a"
            assert by_name["Coherent Artist"]["artist_id"] == "ar-from-a"
            assert by_name["Coherent Artist"]["cover_art_id"] == "ar-from-a"
            assert by_name["Fallback Artist"]["source_id"] == "srv-b"
            assert by_name["Fallback Artist"]["artist_id"] is None
            assert by_name["Fallback Artist"]["cover_art_id"] == "alb-only-b"

            rev = (await client.get(f"/api/stats/review?year=2026&metric={metric}")).json()
            rev_artists = {a["name"]: a for a in rev["top_artists"]}
            assert rev_artists["Coherent Artist"]["source_id"] == "srv-a"
            assert rev_artists["Coherent Artist"]["cover_art_id"] == "ar-from-a"
            assert rev_artists["Fallback Artist"]["source_id"] == "srv-b"
            assert rev_artists["Fallback Artist"]["cover_art_id"] == "alb-only-b"

            leaders = {m["month"]: m for m in rev["monthly_leaders"]}
            assert leaders["2026-03"]["source_id"] == "srv-a"
            assert leaders["2026-03"]["artist_id"] == "ar-from-a"
            assert leaders["2026-03"]["cover_art_id"] == "ar-from-a"
            assert leaders["2026-04"]["source_id"] == "srv-b"
            assert leaders["2026-04"]["artist_id"] is None
            assert leaders["2026-04"]["cover_art_id"] == "alb-only-b"

            assert rev["rising_artist"]["name"] == "Coherent Artist"
            assert rev["rising_artist"]["source_id"] == "srv-a"
            assert rev["rising_artist"]["cover_art_id"] == "ar-from-a"

        # Separate mode provenance
        sep_artists = {
            a["artist"]: a
            for a in await get_top_artists(artist_mode="separate", db_path=polish_db)
        }
        assert sep_artists["Solo One"]["source_id"] == "srv-c"
        assert sep_artists["Solo One"]["artist_id"] == "ar-s1"
        assert sep_artists["Solo One"]["cover_art_id"] == "ar-s1"
        assert sep_artists["Solo Two"]["source_id"] == "srv-c"
        assert sep_artists["Solo Two"]["artist_id"] is None
        assert sep_artists["Solo Two"]["cover_art_id"] == "alb-collab"


@pytest.mark.asyncio
async def test_review_metric_parity_biggest_month_and_highlights(polish_db):
    # 2025 baseline for rising_artist and returning_albums (> 90 days before 2026)
    await save_play_session(
        _play(
            "2025-02-01T10:00:00+00:00",
            session_id="ret-short-prev",
            track_id="tr-ret-s",
            title="Ret Short",
            artist="Artist PlayJump",
            album="Returning Short",
            album_id="alb-ret-s",
            duration_sec=300,
        ),
        db_path=polish_db,
    )
    await save_play_session(
        _play(
            "2025-02-02T10:00:00+00:00",
            session_id="ret-long-prev",
            track_id="tr-ret-l",
            title="Ret Long",
            artist="Artist TimeJump",
            album="Returning Long",
            album_id="alb-ret-l",
            duration_sec=100,
        ),
        db_path=polish_db,
    )

    # 2026-02: 4 short plays (4 * 30s = 120s) -> peak month by plays
    # Includes 3 plays of Returning Short (90s) and 3 plays of New Short (90s)
    for idx in range(3):
        await save_play_session(
            _play(
                f"2026-02-0{idx + 1}T10:00:00+00:00",
                session_id=f"feb-ret-s-{idx}",
                track_id="tr-new-short",
                title="New Short",
                artist="Artist PlayJump",
                album="Returning Short",
                album_id="alb-ret-s",
                duration_sec=30,
            ),
            db_path=polish_db,
        )
    await save_play_session(
        _play(
            "2026-02-05T10:00:00+00:00",
            session_id="feb-jump-4",
            track_id="tr-jump-extra",
            title="Jump Extra",
            artist="Artist PlayJump",
            album="Jump Extra Alb",
            album_id="alb-jump",
            duration_sec=30,
        ),
        db_path=polish_db,
    )

    # 2026-05: 2 long plays (2 * 800s = 1600s) -> peak month by listen_time
    await save_play_session(
        _play(
            "2026-05-01T10:00:00+00:00",
            session_id="may-ret-l-1",
            track_id="tr-new-long",
            title="New Long",
            artist="Artist TimeJump",
            album="Returning Long",
            album_id="alb-ret-l",
            duration_sec=800,
        ),
        db_path=polish_db,
    )
    await save_play_session(
        _play(
            "2026-05-02T10:00:00+00:00",
            session_id="may-ret-l-2",
            track_id="tr-time-extra",
            title="Time Extra",
            artist="Artist TimeJump",
            album="Time Extra Alb",
            album_id="alb-time",
            duration_sec=800,
        ),
        db_path=polish_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        plays = (await client.get("/api/stats/review?year=2026&metric=plays")).json()
        assert plays["biggest_month"] == "2026-02"
        assert plays["new_tracks"][0]["name"] == "New Short"
        assert plays["returning_albums"][0]["name"] == "Returning Short"
        assert plays["rising_artist"]["name"] == "Artist PlayJump"
        assert plays["rising_artist"]["previous_count"] == 1

        listen = (await client.get("/api/stats/review?year=2026&metric=listen_time")).json()
        assert listen["biggest_month"] == "2026-05"
        assert listen["new_tracks"][0]["name"] == "New Long"
        assert listen["returning_albums"][0]["name"] == "Returning Long"
        assert listen["rising_artist"]["name"] == "Artist TimeJump"
        assert listen["rising_artist"]["previous_count"] == 1
        assert listen["rising_artist"]["previous_listen_sec"] == 100


@pytest.mark.asyncio
async def test_biggest_month_listen_time_falls_back_to_counts_when_all_durations_zero(polish_db):
    for idx in range(2):
        await save_play_session(
            _play(
                f"2026-02-0{idx + 1}T10:00:00+00:00",
                session_id=f"zero-feb-{idx}",
                track_id=f"tr-zf-{idx}",
                duration_sec=None,
            ),
            db_path=polish_db,
        )
    await save_play_session(
        _play(
            "2026-05-01T10:00:00+00:00",
            session_id="zero-may-1",
            track_id="tr-zm-1",
            duration_sec=None,
        ),
        db_path=polish_db,
    )
    rev = await get_review_summary(2026, "UTC", db_path=polish_db, metric="listen_time")
    assert rev["total_plays"] == 3
    assert rev["total_listen_sec"] == 0
    assert rev["biggest_month"] == "2026-02"


@pytest.mark.asyncio
async def test_record_attempt_invalidates_completion_rate_and_new_year_play_refreshes_historical_review(
    polish_db, monkeypatch
):
    class Fixed2026DateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            base = datetime(2026, 4, 2, 12, 0, 0, tzinfo=timezone.utc)
            return base.astimezone(tz) if tz is not None else base.replace(tzinfo=None)

    monkeypatch.setattr(review_queries_module, "datetime", Fixed2026DateTime)

    await save_play_session(
        _play("2024-04-01T10:00:00+00:00", session_id="s-2024-p"),
        db_path=polish_db,
    )
    await save_play_session(
        _play("2026-04-01T10:00:00+00:00", session_id="s-2026-p"),
        db_path=polish_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Prime caches for dashboard, 2026 review, and 2024 review
        dash_before = (await client.get("/api/stats/dashboard?days=0")).json()
        assert dash_before["summary"]["short_play_count"] == 0
        assert dash_before["summary"]["completion_rate_pct"] == 100.0

        rev26_before = (await client.get("/api/stats/review?year=2026")).json()
        assert rev26_before["signature"]["short_play_count"] == 0
        assert rev26_before["signature"]["completion_rate_pct"] == 100.0

        rev24_before = (await client.get("/api/stats/review?year=2024")).json()
        assert 2027 not in rev24_before["recorded_years"]
        assert 2027 not in rev24_before["available_years"]

        # Record a short-play attempt in 2026 -> must invalidate dashboard and 2026 review
        await stats_service.record_attempt(
            {
                "session_id": "att-2026-1",
                "last_seen_at": "2026-04-02T10:00:00+00:00",
                "username": "alice",
                "track_id": "tr-short",
                "title": "Short",
                "artist": "Artist 1",
                "album": "Album 1",
                "duration_sec": 8,
                "outcome": "short_play",
                "source_id": "srv-1",
            }
        )
        dash_after = (await client.get("/api/stats/dashboard?days=0")).json()
        assert dash_after["summary"]["short_play_count"] == 1
        assert dash_after["summary"]["completion_rate_pct"] == pytest.approx(66.7, abs=0.1)

        rev26_after = (await client.get("/api/stats/review?year=2026")).json()
        assert rev26_after["signature"]["short_play_count"] == 1
        assert rev26_after["signature"]["completion_rate_pct"] == pytest.approx(50.0, abs=0.1)

        # Record a play in newly active year 2027 -> cached 2024 review must not stay stale
        await stats_service.record_session(
            _play("2027-01-05T10:00:00+00:00", session_id="s-2027-new")
        )
        rev24_after = (await client.get("/api/stats/review?year=2024")).json()
        assert 2027 in rev24_after["recorded_years"]
        assert 2027 in rev24_after["available_years"]


# ── 2. SQLite & Cross-Analytics Accuracy ───────────────────────────────────────


@pytest.mark.asyncio
async def test_top5_artist_share_deduplicates_collaborations_in_separate_mode(polish_db):
    # 6 plays total: A+B duet (100s), A (100s), C (100s), D (100s), E (100s), F (50s).
    # Top 5 separate artists: A (2, 200s), B (1, 100s), C (1, 100s), D (1, 100s), E (1, 100s).
    # Distinct plays by Top-5 = 5 of 6 = 83.3% (naive sum would overcount duet as 6/6 = 100.0%).
    # Distinct listen_sec by Top-5 = 500 of 550 = 90.9% (naive sum would overcount as 600/550 = 100%).
    rows = [
        ("p1", "Artist A feat. Artist B", [{"name": "Artist A"}, {"name": "Artist B"}], 100),
        ("p2", "Artist A", [{"name": "Artist A"}], 100),
        ("p3", "Artist C", [{"name": "Artist C"}], 100),
        ("p4", "Artist D", [{"name": "Artist D"}], 100),
        ("p5", "Artist E", [{"name": "Artist E"}], 100),
        ("p6", "Artist F", [{"name": "Artist F"}], 50),
    ]
    for idx, (sid, artist, artists, dur) in enumerate(rows):
        await save_play_session(
            _play(
                f"2026-06-0{idx + 1}T12:00:00+00:00",
                session_id=sid,
                track_id=f"tr-{sid}",
                artist=artist,
                artists=artists,
                duration_sec=dur,
            ),
            db_path=polish_db,
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        dash_plays = (
            await client.get("/api/stats/dashboard?days=0&metric=plays&artist_mode=separate")
        ).json()
        assert dash_plays["summary"]["top5_artist_share_pct"] == pytest.approx(83.3, abs=0.1)

        dash_time = (
            await client.get("/api/stats/dashboard?days=0&metric=listen_time&artist_mode=separate")
        ).json()
        assert dash_time["summary"]["top5_artist_share_pct"] == pytest.approx(90.9, abs=0.1)

        rev_plays = (
            await client.get("/api/stats/review?year=2026&metric=plays&artist_mode=separate")
        ).json()
        assert rev_plays["signature"]["top5_artist_share_pct"] == pytest.approx(83.3, abs=0.1)

        rev_time = (
            await client.get("/api/stats/review?year=2026&metric=listen_time&artist_mode=separate")
        ).json()
        assert rev_time["signature"]["top5_artist_share_pct"] == pytest.approx(90.9, abs=0.1)


@pytest.mark.asyncio
async def test_renamed_album_with_stable_album_id_includes_pre_rename_plays_in_entity_detail(
    polish_db,
):
    await save_play_session(
        _play(
            "2026-01-10T10:00:00+00:00",
            session_id="ren-1",
            track_id="tr-1",
            title="Opening",
            album="Original Title",
            album_id="alb-stable-99",
            duration_sec=180,
        ),
        db_path=polish_db,
    )
    await save_play_session(
        _play(
            "2026-02-10T10:00:00+00:00",
            session_id="ren-2",
            track_id="tr-2",
            title="Finale",
            album="Remastered Title",
            album_id="alb-stable-99",
            duration_sec=220,
        ),
        db_path=polish_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "album",
                "name": "Remastered Title",
                "entity_id": "alb-stable-99",
                "entity_source_id": "srv-1",
                "days": 0,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_plays"] == 2
    assert body["total_listen_sec"] == 400
    assert body["unique_tracks"] == 2


@pytest.mark.asyncio
async def test_idless_tracks_unified_and_entity_detail_disambiguates_by_album(polish_db):
    plays = [
        ("idless-1", "2026-05-01T10:00:00+00:00", None, "Intro", "Artist 1", "Album A", 100),
        ("idless-2", "2026-05-02T10:00:00+00:00", "", "Intro", "Artist 1", "Album A", 120),
        ("idless-3", "2026-05-03T10:00:00+00:00", None, "Intro", "Artist 1", "Album B", 200),
        ("idless-4", "2026-05-04T10:00:00+00:00", None, "Intro", "Artist 2", "Album A", 300),
    ]
    for sid, ts, tid, title, artist, album, dur in plays:
        await save_play_session(
            _play(
                ts,
                session_id=sid,
                track_id=tid,
                title=title,
                artist=artist,
                album=album,
                duration_sec=dur,
            ),
            db_path=polish_db,
        )

    summary = await get_summary(days=0, db_path=polish_db)
    review = await get_review_summary(2026, "UTC", db_path=polish_db)
    history = await get_playback_history(limit=10, days=0, db_path=polish_db)

    assert summary["unique_tracks"] == 3
    assert review["unique_tracks"] == 3
    assert len(history) == 3

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        rel = (
            await client.get("/api/stats/relations?dimension=client&days=0&timezone=UTC")
        ).json()
        assert rel["scatter"][0]["unique_tracks"] == 3

        detail_a = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "track",
                "name": "Intro",
                "artist": "Artist 1",
                "album": "Album A",
                "entity_source_id": "srv-1",
                "days": 0,
            },
        )
        assert detail_a.status_code == 200
        assert detail_a.json()["total_plays"] == 2
        assert detail_a.json()["total_listen_sec"] == 220

        detail_b = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "track",
                "name": "Intro",
                "artist": "Artist 1",
                "album": "Album B",
                "entity_source_id": "srv-1",
                "days": 0,
            },
        )
        assert detail_b.status_code == 200
        assert detail_b.json()["total_plays"] == 1
        assert detail_b.json()["total_listen_sec"] == 200


@pytest.mark.asyncio
async def test_separate_artist_detail_falls_back_to_combined_credit_label(polish_db):
    for idx in range(2):
        await save_play_session(
            _play(
                f"2026-06-0{idx + 1}T10:00:00+00:00",
                session_id=f"comb-fb-{idx}",
                track_id=f"tr-cf-{idx}",
                artist="Alpha feat. Beta",
                artists=[{"name": "Alpha", "id": "ar-a"}, {"name": "Beta", "id": "ar-b"}],
                duration_sec=150,
            ),
            db_path=polish_db,
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "artist",
                "name": "Alpha feat. Beta",
                "artist_mode": "separate",
                "days": 0,
            },
        )
    assert resp.status_code == 200
    assert resp.json()["total_plays"] == 2
    assert resp.json()["total_listen_sec"] == 300


@pytest.mark.asyncio
async def test_review_album_session_runs_merges_null_and_empty_album_id(polish_db):
    base = datetime(2026, 3, 10, 14, 0, 0, tzinfo=timezone.utc)
    for idx, aid in enumerate((None, "", None)):
        await save_play_session(
            _play(
                (base + timedelta(minutes=idx * 5)).isoformat(),
                session_id=f"leg-run-{idx}",
                track_id=f"tr-lr-{idx}",
                artist="Legacy Composer",
                album="Mixed Null Empty LP",
                album_id=aid,
                source_id="legacy",
            ),
            db_path=polish_db,
        )

    review = await get_review_summary(2026, "UTC", db_path=polish_db)
    assert review["signature"]["album_session_runs"] == 1


@pytest.mark.asyncio
async def test_compact_offset_timestamps_parse_and_backfill_on_init_db(polish_db):
    # 1. Written via persistence with compact +0000 offset
    await save_play_session(
        _play(
            "2023-01-01T11:20:00+0000",
            session_id="compact-write",
            track_id="tr-cw",
        ),
        db_path=polish_db,
    )
    # 2. Legacy pre-existing row in DB with compact +0000 offset and NULL played_at_epoch
    with sqlite3.connect(polish_db) as conn:
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, client_name, track_id, title,
                artist, album, is_transcoding, listen_duration_sec, source, source_id, source_name
            ) VALUES (?, NULL, 'alice', 'Feishin', 'tr-raw', 'Raw', 'Artist 1', 'Album 1',
                      0, 180, 'poller', 'srv-1', 'Server 1')
            """,
            ("2023-01-02T11:20:00+0000",),
        )
        conn.commit()

    await init_db(polish_db)

    with sqlite3.connect(polish_db) as conn:
        epochs = conn.execute(
            "SELECT played_at, played_at_epoch FROM play_history ORDER BY played_at ASC"
        ).fetchall()
    assert len(epochs) == 2
    assert all(ep is not None for _, ep in epochs)

    rev = await get_review_summary(2023, "UTC", db_path=polish_db)
    assert rev["total_plays"] == 2


@pytest.mark.asyncio
async def test_sub_quarter_hour_historical_dst_bucket_refinement_st_johns_2010(polish_db):
    # America/St_Johns 2010-11-07 fell back at 02:31:00 UTC (00:01 local time),
    # splitting the 900s bucket [02:30, 02:45) UTC across TWO local dates and TWO hours:
    #   02:30:00 UTC -> 2010-11-07 00:00-02:30 (Sunday, hour 0, night)
    #   02:32:00 UTC -> 2010-11-06 23:02-03:30 (Saturday, hour 23, evening)
    await save_play_session(
        _play("2010-11-07T02:30:00+00:00", session_id="stj-1", track_id="tr-stj-1"),
        db_path=polish_db,
    )
    await save_play_session(
        _play("2010-11-07T02:32:00+00:00", session_id="stj-2", track_id="tr-stj-2"),
        db_path=polish_db,
    )

    tz = "America/St_Johns"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        dash = (
            await client.get(
                "/api/stats/dashboard",
                params={"start_date": "2010-11-06", "end_date": "2010-11-07", "timezone": tz},
            )
        ).json()
        assert dash["summary"]["active_days"] == 2
        assert {d["date"]: d["count"] for d in dash["daily"]} == {
            "2010-11-06": 1,
            "2010-11-07": 1,
        }
        assert {h["hour"]: h["count"] for h in dash["hourly"]} == {0: 1, 23: 1}
        assert dash["client_hourly"]["series"][0]["hourly"][0] == 1
        assert dash["client_hourly"]["series"][0]["hourly"][23] == 1

        rev = (await client.get(f"/api/stats/review?year=2010&timezone={tz}")).json()
        assert rev["active_days"] == 2
        assert {d["date"]: d["count"] for d in rev["calendar_daily"]} == {
            "2010-11-06": 1,
            "2010-11-07": 1,
        }
        rev_hourly = {h["hour"]: h["count"] for h in rev["hourly"] if h["count"]}
        assert rev_hourly == {0: 1, 23: 1}

        rel = (
            await client.get(
                "/api/stats/relations",
                params={
                    "dimension": "artist",
                    "start_date": "2010-11-06",
                    "end_date": "2010-11-07",
                    "timezone": tz,
                },
            )
        ).json()
        pts = {p["daypart"]: p["play_count"] for p in rel["matrix"][0]["points"]}
        assert pts["night"] == 1
        assert pts["evening"] == 1

    plain_buckets = await get_time_bucket_stats(
        days=0,
        timezone_name=tz,
        db_path=polish_db,
        include_client_hourly=False,
    )
    assert {h["hour"]: h["count"] for h in plain_buckets["hourly"]} == {0: 1, 23: 1}
    assert {d["date"]: d["count"] for d in plain_buckets["daily"]} == {
        "2010-11-06": 1,
        "2010-11-07": 1,
    }


# ── 3. Auth, Security, Multi-Server Restore, Backup Streaming, Sessions, LB, Container ──


@pytest.mark.asyncio
async def test_asgi_root_path_handled_in_auth_viewer_redirect_and_import_body_limit(
    polish_db, monkeypatch
):
    monkeypatch.setenv("STATS_API_TOKEN", "admin-rp")
    monkeypatch.setenv("STATS_READ_ONLY_TOKEN", "viewer-rp")
    monkeypatch.setenv("STATS_READ_ONLY_USERNAME", "alice")

    async def raw_call(
        method: str,
        path: str,
        *,
        root_path: str = "/music",
        query_string: bytes = b"",
        headers: list[tuple[bytes, bytes]] | None = None,
        body: bytes = b"",
    ) -> tuple[int, dict[str, str], bytes]:
        status = 0
        resp_headers: dict[str, str] = {}
        chunks: list[bytes] = []
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                resp_headers.update(
                    {k.decode().lower(): v.decode() for k, v in message.get("headers", [])}
                )
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": root_path,
            "query_string": query_string,
            "headers": [(b"host", b"test"), *(headers or [])],
            "client": ("127.0.0.1", 12345),
            "server": ("test", 80),
        }
        await app(scope, receive, send)
        return status, resp_headers, b"".join(chunks)

    # Exempt /music/health stays 200 without auth
    st, _, _ = await raw_call("GET", "/music/health")
    assert st == 200

    # Unauthenticated /music/api/stats/players -> 401
    st, _, _ = await raw_call("GET", "/music/api/stats/players")
    assert st == 401

    viewer_hdr = [(b"authorization", b"Bearer viewer-rp")]
    # Viewer scope escape under root_path -> 403
    st, _, _ = await raw_call(
        "GET", "/music/api/stats/players", query_string=b"username=bob", headers=viewer_hdr
    )
    assert st == 403

    # Viewer navigating to /music/settings redirects preserving /music/ prefix
    st, hdrs, _ = await raw_call("GET", "/music/settings", headers=viewer_hdr)
    assert st == 303
    assert hdrs["location"] == "/music/"

    # Oversized privacy import under /music prefix hits 413 body limit
    admin_hdr = [
        (b"authorization", b"Bearer admin-rp"),
        (b"content-length", str(IMPORT_MAX_PAYLOAD_BYTES + 1).encode()),
        (b"content-type", b"application/json"),
    ]
    st, _, _ = await raw_call("POST", "/music/api/privacy/users/alice/import", headers=admin_hdr)
    assert st == 413


@pytest.mark.asyncio
async def test_auth_store_unavailable_returns_503_and_does_not_cache_failure(
    polish_db, monkeypatch
):
    monkeypatch.setenv("STATS_API_TOKEN", "admin-503")
    await create_viewer_token(name="Reader", username="alice", db_path=polish_db)
    invalidate_auth_store_cache()

    def broken_connect(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    with patch.object(viewer_tokens_module.sqlite3, "connect", side_effect=broken_connect):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res_api = await client.get(
                "/api/stats/players", headers={"Authorization": "Bearer admin-503"}
            )
            res_status = await client.get("/api/auth/status")

    assert res_api.status_code == 503
    assert res_api.json() == {"detail": "Authentication store temporarily unavailable"}
    assert res_status.status_code == 503
    assert res_status.json() == {"detail": "Authentication store temporarily unavailable"}

    # Once SQLite recovers, the failed read must NOT have been cached
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        recovered = await client.get(
            "/api/stats/players", headers={"Authorization": "Bearer admin-503"}
        )
    assert recovered.status_code == 200


@pytest.mark.asyncio
async def test_vt_cookie_forged_from_db_token_hash_alone_is_rejected(polish_db, monkeypatch):
    monkeypatch.setenv("STATS_API_TOKEN", "admin-secret-salt")
    created = await create_viewer_token(name="Mobile", username="alice", db_path=polish_db)
    with sqlite3.connect(polish_db) as conn:
        token_hash = conn.execute(
            "SELECT token_hash FROM viewer_tokens WHERE id = ?", (created["id"],)
        ).fetchone()[0]

    # Attacker with only a keyless DB backup attempts to sign vt:<id> using token_hash directly
    exp = int(time.time()) + 3600
    kind = f"vt:{created['id']}"
    forged_sig = hmac.new(
        token_hash.encode("utf-8"),
        f"v2|{kind}|{exp}|1".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    forged_cookie = f"v2.{kind}.{exp}.1.{forged_sig}"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(SESSION_COOKIE_NAME, forged_cookie)
        assert (await client.get("/api/stats/collection-status")).status_code == 401

        # Real login produces a server-salted cookie that works
        login = await client.post("/api/auth/login", json={"token": created["token"]})
        assert login.status_code == 200
        assert (await client.get("/api/stats/collection-status")).status_code == 200


@pytest.mark.asyncio
async def test_invalid_bearer_does_not_fall_back_to_cookie_or_bypass_csrf(polish_db, monkeypatch):
    monkeypatch.setenv("STATS_API_TOKEN", "admin-strict")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        login = await client.post("/api/auth/login", json={"token": "admin-strict"})
        assert login.status_code == 200

        # Invalid Bearer with valid session cookie MUST return 401, never fall back to cookie
        bad_get = await client.get(
            "/api/privacy/settings",
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert bad_get.status_code == 401

        # Cross-origin mutation with valid cookie + bogus Bearer MUST fail (401), never bypass CSRF
        bad_put = await client.put(
            "/api/privacy/settings",
            json={"retention_days": 90},
            headers={
                "Authorization": "Bearer bogus",
                "Origin": "https://evil.example",
            },
        )
        assert bad_put.status_code == 401


@pytest.mark.asyncio
async def test_coverart_fallback_never_uses_disabled_server_and_scopes_viewer_album_fallback(
    polish_db, tmp_path, monkeypatch
):
    await save_server(
        {
            "id": "disabled-srv",
            "display_name": "Disabled Server",
            "url": "http://disabled.example.invalid:4533",
            "username": "admin",
            "password": "pw",
            "enabled": False,
        },
        db_path=polish_db,
    )
    service = CoverArtService(cache_dir=tmp_path / "covers")
    assert await service._client_for("legacy") is None

    # Username-scoped viewer album text fallback on /api/coverart
    monkeypatch.setenv("STATS_API_TOKEN", "admin-ca")
    monkeypatch.setenv("STATS_READ_ONLY_TOKEN", "viewer-alice")
    monkeypatch.setenv("STATS_READ_ONLY_USERNAME", "alice")

    await save_play_session(
        _play("2026-06-01T10:00:00+00:00", session_id="ca-a", username="alice", album="Alice LP"),
        db_path=polish_db,
    )
    await save_play_session(
        _play("2026-06-01T10:05:00+00:00", session_id="ca-b", username="bob", album="Bob Secret"),
        db_path=polish_db,
    )
    playing_now_store.set(
        {
            "username": "alice",
            "title": "Live Track",
            "artist": "Live Artist",
            "album": "Live Now Album",
            "source_id": "srv-1",
            "source_name": "Server 1",
            "first_seen_at": datetime.now(timezone.utc),
        }
    )

    monkeypatch.setattr(stats_routes.cover_art_service, "load", AsyncMock(return_value=None))
    load_album = AsyncMock(return_value=(b"\x89PNG\r\n\x1a\nfake", "image/png"))
    monkeypatch.setattr(stats_routes.cover_art_service, "load_album", load_album)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = {"Authorization": "Bearer viewer-alice"}

        # Viewer cannot probe another user's album via album text fallback
        denied = await client.get(
            "/api/coverart",
            params={"source_id": "srv-1", "id": "miss", "album": "Bob Secret"},
            headers=headers,
        )
        assert denied.status_code in (403, 404)
        load_album.assert_not_awaited()

        # Viewer CAN resolve an album in their own history
        allowed_hist = await client.get(
            "/api/coverart",
            params={"source_id": "srv-1", "id": "miss", "album": "Alice LP"},
            headers=headers,
        )
        assert allowed_hist.status_code == 200

        # Viewer CAN resolve an album currently in their active now_playing
        allowed_live = await client.get(
            "/api/coverart",
            params={"source_id": "srv-1", "id": "miss", "album": "Live Now Album"},
            headers=headers,
        )
        assert allowed_live.status_code == 200
        assert load_album.await_count == 2


@pytest.mark.asyncio
async def test_now_playing_exposes_album_for_poller_and_listenbrainz(polish_db):
    now = datetime.now(timezone.utc)
    await collectors_module.session_tracker.process_poll(
        [
            {
                "playerId": "p-alb",
                "id": "tr-poller",
                "title": "Poller Song",
                "artist": "Poller Artist",
                "album": "Poller Album",
                "username": "alice",
                "playerName": "Feishin",
                "isPlaying": True,
            }
        ],
        now,
    )
    playing_now_store.set(
        {
            "username": "bob",
            "title": "LB Song",
            "artist": "LB Artist",
            "album": "LB Album",
            "client_name": "Navidrome",
            "track_id": "lb:1",
            "source_id": "listenbrainz",
            "source_name": "ListenBrainz receiver",
            "first_seen_at": now,
        }
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        items = (await client.get("/api/stats/now-playing")).json()

    by_title = {item["title"]: item for item in items}
    assert by_title["Poller Song"]["album"] == "Poller Album"
    assert by_title["LB Song"]["album"] == "LB Album"


@pytest.mark.asyncio
async def test_keyless_multiserver_restore_allows_reentering_one_password_and_preserves_ciphertext_on_rollback(
    polish_db,
):
    for sid, name in (("srv-1", "Server One"), ("srv-2", "Server Two")):
        await save_server(
            {
                "id": sid,
                "display_name": name,
                "url": f"http://{sid}.example.invalid:4533",
                "username": "admin",
                "password": f"pw-{sid}",
                "enabled": True,
            },
            db_path=polish_db,
        )

    with sqlite3.connect(polish_db) as conn:
        orig_cipher_1 = conn.execute(
            "SELECT password FROM servers WHERE id = 'srv-1'"
        ).fetchone()[0]

    # Simulate keyless backup restore: delete secret.key so saved passwords cannot decrypt
    secretbox.key_path(polish_db).unlink()

    # 1. If reconciliation fails during update, rollback MUST restore exact raw ciphertext
    with patch("src.collectors.reconcile_collectors", AsyncMock(side_effect=RuntimeError("boom"))):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            failed = await client.put(
                "/api/servers/srv-1",
                json={
                    "display_name": "Server One Updated",
                    "url": "http://srv-1.example.invalid:4533",
                    "username": "admin",
                    "password": "new-password-1",
                    "enabled": True,
                },
            )
    assert failed.status_code == 503
    with sqlite3.connect(polish_db) as conn:
        restored_cipher_1 = conn.execute(
            "SELECT password FROM servers WHERE id = 'srv-1'"
        ).fetchone()[0]
    assert restored_cipher_1 == orig_cipher_1

    # 2. With real _desired_collector_configs + mocked manager.reconcile, updating srv-1 succeeds
    #    even while srv-2 still has an undecryptable password (srv-2 skipped with warning).
    reconciled_configs: list[list[dict]] = []

    async def fake_reconcile(configs: list[dict]):
        # Mirror CollectorManager._build validation: fail if any empty password slips through
        for cfg in configs:
            if not cfg.get("password"):
                raise ValueError("Incomplete server configuration")
        reconciled_configs.append(configs)

    with patch.object(collectors_module.collector_manager, "reconcile", side_effect=fake_reconcile):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ok = await client.put(
                "/api/servers/srv-1",
                json={
                    "display_name": "Server One",
                    "url": "http://srv-1.example.invalid:4533",
                    "username": "admin",
                    "password": "recovered-password-1",
                    "enabled": True,
                },
            )
    assert ok.status_code == 200
    assert len(reconciled_configs) == 1
    assert [cfg["id"] for cfg in reconciled_configs[0]] == ["srv-1"]


@pytest.mark.asyncio
async def test_backup_streams_from_temp_file_and_cleans_up(polish_db, monkeypatch):
    await save_play_session(
        _play("2026-06-01T10:00:00+00:00", session_id="bk-stream"),
        db_path=polish_db,
    )

    created_paths: list[Path] = []
    assert hasattr(backup_module, "create_online_backup_file"), (
        "Backup should create a private temporary file for streaming"
    )
    orig_create = backup_module.create_online_backup_file

    async def spy_create(*args, **kwargs):
        path, filename = await orig_create(*args, **kwargs)
        created_paths.append(path)
        assert path.is_file()
        return path, filename

    monkeypatch.setattr("src.routes.privacy.create_online_backup_file", spy_create)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/privacy/backup")
    assert resp.status_code == 200
    assert "attachment" in resp.headers.get("content-disposition", "")
    assert len(created_paths) == 1
    assert not created_paths[0].exists(), "Temporary backup archive was not cleaned up"

    with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tar:
        assert {"navidrome_stats.db", "manifest.json"} <= set(tar.getnames())

    # Backwards-compatible bytes helper still works
    raw_bytes, filename = await backup_module.create_online_backup_archive(polish_db)
    assert filename.endswith(".tar.gz")
    assert len(raw_bytes) > 0


@pytest.mark.asyncio
async def test_pause_grace_completion_with_healthy_polls_keeps_reported_confidence():
    saved: list[dict] = []

    async def on_save(payload: dict):
        if payload.get("finalized"):
            saved.append(dict(payload))

    tracker = PlaybackSessionTracker(
        on_save,
        play_threshold_sec=30,
        stale_threshold_sec=30,
        pause_grace_sec=30,
        supports_playback_report=True,
    )
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    base = {
        "playerId": "p1",
        "id": "t1",
        "username": "alice",
        "playerName": "Feishin",
        "title": "Song",
        "artist": "Artist",
        "album": "Album",
        "duration": 180,
    }
    await tracker.process_poll([{**base, "state": "playing", "positionMs": 0}], t0)
    await tracker.process_poll(
        [{**base, "state": "playing", "positionMs": 30_000}], t0 + timedelta(seconds=30)
    )
    # Healthy polls continue every 10s while paused until pause_grace_sec expires
    await tracker.process_poll(
        [{**base, "state": "paused", "positionMs": 30_000}], t0 + timedelta(seconds=40)
    )
    await tracker.process_poll(
        [{**base, "state": "paused", "positionMs": 30_000}], t0 + timedelta(seconds=50)
    )
    await tracker.process_poll(
        [{**base, "state": "paused", "positionMs": 30_000}], t0 + timedelta(seconds=61)
    )

    assert len(saved) == 1
    assert saved[0]["duration_confidence"] == "reported"


@pytest.mark.asyncio
async def test_repeat_wrap_backward_seek_short_track_playback_rate_and_rollback_on_failure():
    # 1. Backward seek 100s -> 5s on 180s track in 10s is a backward seek, NOT a repeat play
    recorded: list[dict] = []

    async def on_save(payload: dict):
        if payload.get("finalized"):
            recorded.append(dict(payload))

    tracker = PlaybackSessionTracker(on_save, supports_playback_report=True)
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    def obs(pos_ms: int, *, duration: int = 180, rate: float = 1.0, state: str = "playing"):
        return [
            {
                "playerId": "p1",
                "id": "tr-1",
                "username": "alice",
                "playerName": "Feishin",
                "title": "Song",
                "artist": "Artist",
                "album": "Album",
                "duration": duration,
                "positionMs": pos_ms,
                "playbackRate": rate,
                "state": state,
            }
        ]

    for step in range(0, 101, 20):
        await tracker.process_poll(obs(step * 1000), t0 + timedelta(seconds=step))
    # Seek backwards from 100s -> 5s in 10s wall time (80s remained on 180s track!)
    await tracker.process_poll(obs(5_000), t0 + timedelta(seconds=110))
    await tracker.process_poll(obs(5_000, state="stopped"), t0 + timedelta(seconds=112))
    assert len(recorded) == 1
    assert recorded[0]["duration_sec"] == 110

    # 2. Short 35s track wrapping 30s -> 5s after 30s active duration splits into 2 plays
    recorded.clear()
    await tracker.process_poll(obs(0, duration=35), t0)
    await tracker.process_poll(obs(15_000, duration=35), t0 + timedelta(seconds=15))
    await tracker.process_poll(obs(30_000, duration=35), t0 + timedelta(seconds=30))
    await tracker.process_poll(obs(5_000, duration=35), t0 + timedelta(seconds=40))
    await tracker.process_poll(obs(30_000, duration=35), t0 + timedelta(seconds=65))
    await tracker.process_poll(obs(30_000, duration=35, state="stopped"), t0 + timedelta(seconds=66))
    assert len(recorded) == 2

    # 3. Playback at rate=2.0 divides head_sec/tail_sec by rate (20s remaining + 10s head = 15s wall)
    recorded.clear()
    await tracker.process_poll(obs(0, duration=120, rate=2.0), t0)
    await tracker.process_poll(obs(40_000, duration=120, rate=2.0), t0 + timedelta(seconds=20))
    await tracker.process_poll(obs(80_000, duration=120, rate=2.0), t0 + timedelta(seconds=40))
    await tracker.process_poll(obs(100_000, duration=120, rate=2.0), t0 + timedelta(seconds=50))
    # Wrap: 20s remaining at 2x = 10s tail; 10s into next loop at 2x = 5s head (total 15s wall)
    await tracker.process_poll(obs(10_000, duration=120, rate=2.0), t0 + timedelta(seconds=65))
    assert len(recorded) == 1
    assert recorded[0]["duration_sec"] == 60
    assert tracker._sessions["p1"]["active_duration_sec"] == pytest.approx(5.0)

    # 4. If finalize_session raises during repeat wrap, live session state is NOT mutated
    fail_next = {"flag": False}

    async def flaky_save(payload: dict):
        if fail_next["flag"] and payload.get("finalized"):
            raise RuntimeError("transient write failure")

    flaky = PlaybackSessionTracker(flaky_save, supports_playback_report=True)
    await flaky.process_poll(obs(0, duration=120), t0)
    await flaky.process_poll(obs(60_000, duration=120), t0 + timedelta(seconds=25))
    await flaky.process_poll(obs(110_000, duration=120), t0 + timedelta(seconds=50))
    dur_before = flaky._sessions["p1"]["active_duration_sec"]
    last_active_before = flaky._sessions["p1"]["last_active_at"]
    fail_next["flag"] = True
    with pytest.raises(PlaybackPersistenceError):
        await flaky.process_poll(obs(5_000, duration=120), t0 + timedelta(seconds=65))
    assert flaky._sessions["p1"]["active_duration_sec"] == dur_before
    assert flaky._sessions["p1"]["last_active_at"] == last_active_before


@pytest.mark.asyncio
async def test_listenbrainz_single_preserves_newer_different_playing_now_and_username_case_in_dedup(
    polish_db, monkeypatch
):
    monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-polish-secret")
    headers = {"Authorization": "Token lb-polish-secret"}
    now_ts = int(datetime.now(timezone.utc).timestamp())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Start playing Track B now
        assert (
            await client.post(
                "/1/submit-listens",
                headers=headers,
                json={
                    "listen_type": "playing_now",
                    "payload": [
                        {
                            "user_name": "alice",
                            "track_metadata": {
                                "artist_name": "Artist B",
                                "track_name": "Track B",
                                "release_name": "Album B",
                            },
                        }
                    ],
                },
            )
        ).status_code == 200

        # Delayed single submission for older Track A MUST NOT clear Track B from playing_now
        assert (
            await client.post(
                "/1/submit-listens",
                headers=headers,
                json={
                    "listen_type": "single",
                    "payload": [
                        {
                            "user_name": "alice",
                            "listened_at": now_ts - 180,
                            "track_metadata": {
                                "artist_name": "Artist A",
                                "track_name": "Track A",
                            },
                        }
                    ],
                },
            )
        ).status_code == 200
        active = playing_now_store.active()
        assert len(active) == 1
        assert active[0]["title"] == "Track B"

        # Matching single submission for Track B DOES clear Track B
        assert (
            await client.post(
                "/1/submit-listens",
                headers=headers,
                json={
                    "listen_type": "single",
                    "payload": [
                        {
                            "user_name": "alice",
                            "listened_at": now_ts - 5,
                            "track_metadata": {
                                "artist_name": "Artist B",
                                "track_name": "Track B",
                            },
                        }
                    ],
                },
            )
        ).status_code == 200
        assert playing_now_store.active() == []

    # 2. Username case is preserved in event_key deduplication ("Alice" != "alice")
    cfg = ListenBrainzIngestConfig(
        token="lb-polish-secret",
        username=None,
        source_id="listenbrainz",
        source_name="ListenBrainz receiver",
    )
    ev_upper = parse_submission(
        {
            "listen_type": "single",
            "payload": [
                {
                    "user_name": "Alice",
                    "listened_at": now_ts - 300,
                    "track_metadata": {"artist_name": "Composer", "track_name": "Prelude"},
                }
            ],
        },
        cfg,
    ).events[0]
    ev_lower = parse_submission(
        {
            "listen_type": "single",
            "payload": [
                {
                    "user_name": "alice",
                    "listened_at": now_ts - 300,
                    "track_metadata": {"artist_name": "Composer", "track_name": "Prelude"},
                }
            ],
        },
        cfg,
    ).events[0]
    assert ev_upper["external_event_key"] != ev_lower["external_event_key"]


def test_dockerfile_sets_database_url_and_instance_lock_supports_windows_branch(
    tmp_path, monkeypatch
):
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    runner_stage = dockerfile.split("AS runner", 1)[1]
    assert "ENV DATABASE_URL=/data/navidrome_stats.db" in runner_stage

    calls: list[tuple[int, int]] = []
    fake_msvcrt = SimpleNamespace(
        LK_NBLCK=1,
        LK_UNLCK=2,
        locking=lambda _fd, mode, nbytes: calls.append((mode, nbytes)),
    )
    monkeypatch.setattr("os.name", "nt")
    monkeypatch.setitem(sys.modules, "msvcrt", fake_msvcrt)
    import src.instance_lock as lock_module

    try:
        reloaded = importlib.reload(lock_module)
        monkeypatch.setattr(reloaded, "Path", PosixPath)
        db_file = str(tmp_path / "win.db")
        with reloaded.database_instance_lock(db_file):
            assert calls == [(1, 1)]
        assert calls == [(1, 1), (2, 1)]

        def busy(_fd, _mode, _nbytes):
            raise OSError(13, "Permission denied")

        fake_msvcrt.locking = busy
        with pytest.raises(RuntimeError, match="Another Navidrome Stat instance"):
            with reloaded.database_instance_lock(db_file):
                pass
    finally:
        monkeypatch.undo()
        importlib.reload(lock_module)


# ── 4. Stage C: 1M-Row Query Plan & Delta-Review Edge-Case Closure ─────────────


@pytest.mark.asyncio
async def test_scan_review_albums_streams_covering_index_without_temp_btree(polish_db):
    await save_play_session(
        _play("2026-04-01T10:00:00+00:00", session_id="plan-1", album="Plan LP"),
        db_path=polish_db,
    )
    with sqlite3.connect(polish_db) as conn:
        plan_rows = conn.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT source_id, album_id, album, artist,
                   COUNT(*), MAX(played_at_epoch)
            FROM play_history INDEXED BY idx_play_history_source_album_id_epoch
            WHERE album IS NOT NULL AND album != ''
              AND (played_at_epoch >= 1767225600 AND played_at_epoch < 1798761600)
            GROUP BY source_id, album_id, album, artist
            """
        ).fetchall()
    details = " ".join(str(row[3]) for row in plan_rows)
    assert "idx_play_history_source_album_id_epoch" in details
    assert "USE TEMP B-TREE FOR GROUP BY" not in details

    # Verify review_queries._scan_review_albums itself uses native index GROUP BY (no COALESCE)
    import inspect

    src = inspect.getsource(review_queries_module._scan_review_albums)
    assert "GROUP BY source_id, album_id, album, artist" in src
    assert "GROUP BY COALESCE(" not in src

    # Verify bucket_straddles_offset_transition fast-returns False for ZoneInfo("UTC")
    from zoneinfo import ZoneInfo

    from src.windows import bucket_straddles_offset_transition

    assert bucket_straddles_offset_transition(1700000000, 3600, ZoneInfo("UTC")) is False


@pytest.mark.asyncio
async def test_listenbrainz_pre_upgrade_case_folded_event_key_retry_compat(
    polish_db, monkeypatch
):
    from src.listenbrainz_ingest import _event_key, _track_identity

    monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-upgrade-secret")
    headers = {"Authorization": "Token lb-upgrade-secret"}
    cfg = ListenBrainzIngestConfig(
        token="lb-upgrade-secret",
        username=None,
        source_id="listenbrainz",
        source_name="ListenBrainz receiver",
    )
    now_ts = int(datetime.now(timezone.utc).timestamp()) - 600
    tid = _track_identity("Composer", "Sonata", {})
    legacy_key_same_user = _event_key(
        config=cfg,
        username="alice",  # pre-upgrade code used username.casefold()
        listened_at=now_ts,
        artist="Composer",
        title="Sonata",
        track_id=tid,
        album="Works",
        album_id=None,
        version="listenbrainz-v1",
    )
    legacy_key_other_user = _event_key(
        config=cfg,
        username="alice",
        listened_at=now_ts + 60,
        artist="Composer",
        title="Sonata",
        track_id=tid,
        album="Works",
        album_id=None,
        version="listenbrainz-v1",
    )
    with sqlite3.connect(polish_db) as conn:
        # Row 1: pre-upgrade Alice stored with case-folded key & username='Alice'
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, track_id, title, artist, album,
                listen_duration_sec, source, source_id, source_name, external_event_key
            ) VALUES (?, ?, 'Alice', ?, 'Sonata', 'Composer', 'Works',
                      200, 'listenbrainz', 'listenbrainz', 'ListenBrainz receiver', ?)
            """,
            (
                datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat(timespec="seconds"),
                now_ts,
                tid,
                legacy_key_same_user,
            ),
        )
        # Row 2: pre-upgrade lowercase 'alice' stored with case-folded key & username='alice'
        conn.execute(
            """
            INSERT INTO play_history (
                played_at, played_at_epoch, username, track_id, title, artist, album,
                listen_duration_sec, source, source_id, source_name, external_event_key
            ) VALUES (?, ?, 'alice', ?, 'Sonata', 'Composer', 'Works',
                      200, 'listenbrainz', 'listenbrainz', 'ListenBrainz receiver', ?)
            """,
            (
                datetime.fromtimestamp(now_ts + 60, tz=timezone.utc).isoformat(timespec="seconds"),
                now_ts + 60,
                tid,
                legacy_key_other_user,
            ),
        )
        conn.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Retry for exact same user 'Alice' -> deduplicated against pre-upgrade key
        retry_same = await client.post(
            "/1/submit-listens",
            headers=headers,
            json={
                "listen_type": "single",
                "payload": [
                    {
                        "user_name": "Alice",
                        "listened_at": now_ts,
                        "track_metadata": {
                            "artist_name": "Composer",
                            "track_name": "Sonata",
                            "release_name": "Works",
                        },
                    }
                ],
            },
        )
        assert retry_same.status_code == 200
        assert retry_same.json()["inserted"] == 0
        assert retry_same.json()["duplicates"] == 1

        # 2. Different user 'Alice' submitting same timestamp/track as existing lowercase 'alice'
        #    MUST NOT be blocked by 'alice''s legacy key
        distinct_user = await client.post(
            "/1/submit-listens",
            headers=headers,
            json={
                "listen_type": "single",
                "payload": [
                    {
                        "user_name": "Alice",
                        "listened_at": now_ts + 60,
                        "track_metadata": {
                            "artist_name": "Composer",
                            "track_name": "Sonata",
                            "release_name": "Works",
                        },
                    }
                ],
            },
        )
        assert distinct_user.status_code == 200
        assert distinct_user.json()["inserted"] == 1
        assert distinct_user.json()["duplicates"] == 0


@pytest.mark.asyncio
async def test_backup_streaming_cleans_up_temp_file_even_on_invalid_range_header(
    polish_db, monkeypatch
):
    await save_play_session(
        _play("2026-06-01T10:00:00+00:00", session_id="bk-range"),
        db_path=polish_db,
    )
    created_paths: list[Path] = []
    orig_create = backup_module.create_online_backup_file

    async def spy_create(*args, **kwargs):
        path, filename = await orig_create(*args, **kwargs)
        created_paths.append(path)
        assert path.is_file()
        return path, filename

    monkeypatch.setattr("src.routes.privacy.create_online_backup_file", spy_create)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Previously FileResponse returned 416 and skipped BackgroundTask, leaking the archive!
        resp = await client.get(
            "/api/privacy/backup?include_secret_key=true",
            headers={"Range": "bytes=999999999-"},
        )
    assert resp.status_code == 200
    assert len(created_paths) == 1
    assert not created_paths[0].exists(), "Temp backup leaked on unsatisfiable Range header!"
    with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tar:
        assert "navidrome_stats.db" in tar.getnames()


@pytest.mark.asyncio
async def test_short_track_four_consecutive_35s_loops_every_10s_finalize_as_four_35s_plays():
    recorded: list[int] = []

    async def on_save(payload: dict):
        if payload.get("finalized"):
            recorded.append(int(payload["duration_sec"]))

    tracker = PlaybackSessionTracker(
        on_save,
        play_threshold_sec=30,
        stale_threshold_sec=30,
        supports_playback_report=True,
    )
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    def obs(pos_ms: int, *, state: str = "playing"):
        return [
            {
                "playerId": "p-short",
                "id": "tr-35",
                "username": "alice",
                "playerName": "Feishin",
                "title": "Short Loop",
                "artist": "Artist",
                "album": "Album",
                "duration": 35,
                "positionMs": pos_ms,
                "playbackRate": 1.0,
                "state": state,
            }
        ]

    # Sample every 10s across 4 full 35-second loops (total 140s):
    # t=0:0, t=10:10, t=20:20, t=30:30,
    # t=40:5 (wrap #1 -> 35s), t=50:15, t=60:25, t=70:0 (wrap #2 -> 35s),
    # t=80:10, t=90:20, t=100:30, t=110:5 (wrap #3 -> 35s),
    # t=120:15, t=130:25, t=140:0 (wrap #4 -> 35s), then stopped.
    for sec in range(0, 141, 10):
        pos_ms = (sec % 35) * 1000
        await tracker.process_poll(obs(pos_ms), t0 + timedelta(seconds=sec))
    await tracker.process_poll(obs(0, state="stopped"), t0 + timedelta(seconds=141))

    assert recorded == [35, 35, 35, 35]


@pytest.mark.asyncio
async def test_sqlite_compact_offset_trigger_updates_played_at_epoch_on_update(polish_db):
    await save_play_session(
        _play("2023-01-01T10:00:00+00:00", session_id="upd-trig", track_id="tr-ut"),
        db_path=polish_db,
    )
    with sqlite3.connect(polish_db) as conn:
        old_epoch = conn.execute(
            "SELECT played_at_epoch FROM play_history WHERE session_id = 'upd-trig'"
        ).fetchone()[0]
        assert old_epoch == 1672567200

        conn.execute(
            "UPDATE play_history SET played_at = '2023-06-15T12:30:00+0000' "
            "WHERE session_id = 'upd-trig'"
        )
        conn.commit()
        new_epoch = conn.execute(
            "SELECT played_at_epoch FROM play_history WHERE session_id = 'upd-trig'"
        ).fetchone()[0]
        assert new_epoch == 1686832200

        # Also test negative non-zero compact offset on play_attempts INSERT and UPDATE
        conn.execute(
            """
            INSERT INTO play_attempts (
                played_at, username, track_id, title, artist, album,
                duration_sec, outcome, source_id, source_name
            ) VALUES ('2023-01-01T11:20:00-0530', 'alice', 'tr-a', 'T', 'A', 'Al',
                      10, 'short_play', 'srv-1', 'Server 1')
            """
        )
        att_id, att_ep1 = conn.execute(
            "SELECT id, played_at_epoch FROM play_attempts ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert att_ep1 == 1672591800

        conn.execute(
            "UPDATE play_attempts SET played_at = '2023-06-15T12:30:00+0200' WHERE id = ?",
            (att_id,),
        )
        conn.commit()
        att_ep2 = conn.execute(
            "SELECT played_at_epoch FROM play_attempts WHERE id = ?", (att_id,)
        ).fetchone()[0]
        assert att_ep2 == 1686825000


@pytest.mark.asyncio
async def test_viewer_coverart_album_text_fallback_checks_artist_in_history_and_now_playing(
    polish_db, monkeypatch
):
    monkeypatch.setenv("STATS_API_TOKEN", "admin-ca-art")
    monkeypatch.setenv("STATS_READ_ONLY_TOKEN", "viewer-alice-art")
    monkeypatch.setenv("STATS_READ_ONLY_USERNAME", "alice")

    await save_play_session(
        _play(
            "2026-06-01T10:00:00+00:00",
            session_id="ca-art-a",
            username="alice",
            album="Greatest Hits",
            artist="Alice Band",
        ),
        db_path=polish_db,
    )
    await save_play_session(
        _play(
            "2026-06-01T10:05:00+00:00",
            session_id="ca-art-b",
            username="bob",
            album="Greatest Hits",
            artist="Bob Secret Band",
        ),
        db_path=polish_db,
    )
    playing_now_store.set(
        {
            "username": "alice",
            "title": "Live Track",
            "artist": "Alice Live",
            "album": "Shared Live LP",
            "source_id": "srv-1",
            "source_name": "Server 1",
            "first_seen_at": datetime.now(timezone.utc),
        }
    )

    monkeypatch.setattr(stats_routes.cover_art_service, "load", AsyncMock(return_value=None))
    load_album = AsyncMock(return_value=(b"\x89PNG\r\n\x1a\nfake", "image/png"))
    monkeypatch.setattr(stats_routes.cover_art_service, "load_album", load_album)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = {"Authorization": "Bearer viewer-alice-art"}

        # Same album title, different artist owned by Bob -> DENIED
        denied_hist = await client.get(
            "/api/coverart",
            params={
                "source_id": "srv-1",
                "id": "miss",
                "album": "Greatest Hits",
                "artist": "Bob Secret Band",
            },
            headers=headers,
        )
        assert denied_hist.status_code == 404
        load_album.assert_not_awaited()

        # Same live album title, different artist -> DENIED
        denied_live = await client.get(
            "/api/coverart",
            params={
                "source_id": "srv-1",
                "id": "miss",
                "album": "Shared Live LP",
                "artist": "Bob Live",
            },
            headers=headers,
        )
        assert denied_live.status_code == 404
        load_album.assert_not_awaited()

        # Matching album + artist in history -> ALLOWED
        ok_hist = await client.get(
            "/api/coverart",
            params={
                "source_id": "srv-1",
                "id": "miss",
                "album": "Greatest Hits",
                "artist": "Alice Band",
            },
            headers=headers,
        )
        assert ok_hist.status_code == 200

        # Matching album + artist in active_now_playing -> ALLOWED
        ok_live = await client.get(
            "/api/coverart",
            params={
                "source_id": "srv-1",
                "id": "miss",
                "album": "Shared Live LP",
                "artist": "Alice Live",
            },
            headers=headers,
        )
        assert ok_live.status_code == 200
        assert load_album.await_count == 2


@pytest.mark.asyncio
async def test_listenbrainz_playing_now_clear_respects_distinct_recording_ids(
    polish_db, monkeypatch
):
    monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-recid-secret")
    headers = {"Authorization": "Token lb-recid-secret"}
    now_ts = int(datetime.now(timezone.utc).timestamp())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Active playing_now is live recording (rec-live) of "Echoes" by "Composer"
        assert (
            await client.post(
                "/1/submit-listens",
                headers=headers,
                json={
                    "listen_type": "playing_now",
                    "payload": [
                        {
                            "user_name": "alice",
                            "track_metadata": {
                                "artist_name": "Composer",
                                "track_name": "Echoes",
                                "additional_info": {"recording_mbid": "rec-live"},
                            },
                        }
                    ],
                },
            )
        ).status_code == 200

        # Delayed single for earlier studio recording (rec-studio) with SAME title & artist
        # MUST NOT clear the active rec-live playing_now entry!
        assert (
            await client.post(
                "/1/submit-listens",
                headers=headers,
                json={
                    "listen_type": "single",
                    "payload": [
                        {
                            "user_name": "alice",
                            "listened_at": now_ts - 240,
                            "track_metadata": {
                                "artist_name": "Composer",
                                "track_name": "Echoes",
                                "additional_info": {"recording_mbid": "rec-studio"},
                            },
                        }
                    ],
                },
            )
        ).status_code == 200
        active = playing_now_store.active()
        assert len(active) == 1
        assert active[0]["track_id"] == "mbid:rec-live"

        # Matching single for rec-live DOES clear it
        assert (
            await client.post(
                "/1/submit-listens",
                headers=headers,
                json={
                    "listen_type": "single",
                    "payload": [
                        {
                            "user_name": "alice",
                            "listened_at": now_ts - 5,
                            "track_metadata": {
                                "artist_name": "Composer",
                                "track_name": "Echoes",
                                "additional_info": {"recording_mbid": "rec-live"},
                            },
                        }
                    ],
                },
            )
        ).status_code == 200
        assert playing_now_store.active() == []


@pytest.mark.asyncio
async def test_idless_track_empty_album_disambiguated_from_named_album_in_entity_detail(polish_db):
    plays = [
        ("ea-1", "2026-05-01T10:00:00+00:00", None, "Intro", "Artist 1", None, 90),
        ("ea-2", "2026-05-02T10:00:00+00:00", "", "Intro", "Artist 1", "", 110),
        ("ea-3", "2026-05-03T10:00:00+00:00", None, "Intro", "Artist 1", "Album A", 300),
    ]
    for sid, ts, tid, title, artist, album, dur in plays:
        await save_play_session(
            _play(
                ts,
                session_id=sid,
                track_id=tid,
                title=title,
                artist=artist,
                album=album,
                duration_sec=dur,
            ),
            db_path=polish_db,
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        empty_album_resp = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "track",
                "name": "Intro",
                "artist": "Artist 1",
                "album": "",
                "entity_source_id": "srv-1",
                "days": 0,
            },
        )
        assert empty_album_resp.status_code == 200
        empty_body = empty_album_resp.json()
        assert empty_body["total_plays"] == 2
        assert empty_body["total_listen_sec"] == 200
        assert empty_body["current_rank"] == 1

        named_album_resp = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "track",
                "name": "Intro",
                "artist": "Artist 1",
                "album": "Album A",
                "entity_source_id": "srv-1",
                "days": 0,
            },
        )
        assert named_album_resp.status_code == 200
        named_body = named_album_resp.json()
        assert named_body["total_plays"] == 1
        assert named_body["total_listen_sec"] == 300
        assert named_body["current_rank"] == 2

        wildcard_resp = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "track",
                "name": "Intro",
                "artist": "Artist 1",
                "entity_source_id": "srv-1",
                "days": 0,
            },
        )
        assert wildcard_resp.status_code == 200
        assert wildcard_resp.json()["total_plays"] == 3


@pytest.mark.asyncio
async def test_review_highlights_include_idless_tracks_for_plays_and_listen_time(polish_db):
    # 2025 ID-less track replayed in 2026 -> NOT a first-recorded track in 2026
    await save_play_session(
        _play(
            "2025-07-01T10:00:00+00:00",
            session_id="hl-old-25",
            track_id=None,
            title="Old Folk",
            artist="Folk Artist",
            album="Old LP",
            duration_sec=200,
        ),
        db_path=polish_db,
    )
    await save_play_session(
        _play(
            "2026-02-01T10:00:00+00:00",
            session_id="hl-old-26",
            track_id="",
            title="Old Folk",
            artist="Folk Artist",
            album="Old LP",
            duration_sec=200,
        ),
        db_path=polish_db,
    )
    # 2026-only ID-less track (2 plays, mixing None and '', 180s each = 360s)
    await save_play_session(
        _play(
            "2026-03-01T10:00:00+00:00",
            session_id="hl-new-1",
            track_id=None,
            title="New Ballad",
            artist="Folk Artist",
            album="New LP",
            duration_sec=180,
        ),
        db_path=polish_db,
    )
    await save_play_session(
        _play(
            "2026-03-02T10:00:00+00:00",
            session_id="hl-new-2",
            track_id="",
            title="New Ballad",
            artist="Folk Artist",
            album="New LP",
            duration_sec=180,
        ),
        db_path=polish_db,
    )
    # 2026-only identified track (1 play, 60s)
    await save_play_session(
        _play(
            "2026-04-01T10:00:00+00:00",
            session_id="hl-id-1",
            track_id="tr-id-26",
            title="Identified",
            artist="Studio Artist",
            album="Studio LP",
            duration_sec=60,
        ),
        db_path=polish_db,
    )

    for metric in ("plays", "listen_time"):
        rev = await get_review_summary(2026, "UTC", db_path=polish_db, metric=metric)
        assert rev["first_recorded_tracks"] == 2
        assert [t["name"] for t in rev["new_tracks"]] == ["New Ballad", "Identified"]
        assert rev["new_tracks"][0]["count"] == 2
        assert rev["new_tracks"][0]["total_listen_sec"] == 360
        assert rev["new_tracks"][0]["track_id"] is None


@pytest.mark.asyncio
async def test_batch_import_timezone_boundary_invalidates_non_utc_recorded_years_cache(polish_db):
    # Seed 2023 and mid-2026 history
    await save_play_session(
        _play("2023-05-10T12:00:00+00:00", session_id="tzc-23", track_id="tr-23"),
        db_path=polish_db,
    )
    await save_play_session(
        _play("2026-06-10T12:00:00+00:00", session_id="tzc-26", track_id="tr-26"),
        db_path=polish_db,
    )

    # Prime cached 2023 review in America/New_York (recorded_years = [2026, 2023])
    before_ny = await stats_service.review(year=2023, timezone_name="America/New_York")
    assert before_ny["recorded_years"] == [2026, 2023]

    # Batch import mid-2026 FIRST, then 2026-01-01T01:00:00Z (which is 2025-12-31 20:00 EST -> 2025!)
    inserted = await stats_service.record_imported_events(
        [
            {
                "external_event_key": "tzb-mid-2026",
                "played_at": "2026-06-20T12:00:00+00:00",
                "username": "alice",
                "track_id": "tr-imp-1",
                "title": "Mid 2026",
                "artist": "Artist 1",
                "album": "Album 1",
                "listen_duration_sec": 180,
                "source": "listenbrainz",
                "source_id": "srv-1",
                "source_name": "Server 1",
            },
            {
                "external_event_key": "tzb-jan1-2026",
                "played_at": "2026-01-01T01:00:00+00:00",
                "username": "alice",
                "track_id": "tr-imp-2",
                "title": "NYE Track",
                "artist": "Artist 1",
                "album": "Album 1",
                "listen_duration_sec": 180,
                "source": "listenbrainz",
                "source_id": "srv-1",
                "source_name": "Server 1",
            },
        ]
    )
    assert inserted == 2

    # Cached 2023 review in America/New_York MUST have been invalidated and now show 2025!
    after_ny = await stats_service.review(year=2023, timezone_name="America/New_York")
    assert after_ny["recorded_years"] == [2026, 2025, 2023]

    # Also test Dec 31 east-of-UTC boundary (2026-12-31T20:00:00Z -> 2027-01-01 05:00 Asia/Tokyo)
    before_tokyo = await stats_service.review(year=2023, timezone_name="Asia/Tokyo")
    assert 2027 not in before_tokyo["recorded_years"]
    await stats_service.record_imported_events(
        [
            {
                "external_event_key": "tzb-mid-2026-b",
                "played_at": "2026-07-01T12:00:00+00:00",
                "username": "alice",
                "track_id": "tr-imp-3",
                "title": "July 2026",
                "artist": "Artist 1",
                "album": "Album 1",
                "listen_duration_sec": 180,
                "source": "listenbrainz",
                "source_id": "srv-1",
                "source_name": "Server 1",
            },
            {
                "external_event_key": "tzb-dec31-2026",
                "played_at": "2026-12-31T20:00:00+00:00",
                "username": "alice",
                "track_id": "tr-imp-4",
                "title": "Tokyo New Year",
                "artist": "Artist 1",
                "album": "Album 1",
                "listen_duration_sec": 180,
                "source": "listenbrainz",
                "source_id": "srv-1",
                "source_name": "Server 1",
            },
        ]
    )
    after_tokyo = await stats_service.review(year=2023, timezone_name="Asia/Tokyo")
    assert 2027 in after_tokyo["recorded_years"]

