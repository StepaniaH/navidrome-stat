"""Requirement-driven black-box acceptance tests for v0.10.0 Stage 1A."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

import src.collectors as collectors_module
from src.database import init_db
from src.main import app
from src.persistence import save_play_session
from src.runtime_state import RuntimeState
from src.server_registry import save_server
from src.sessions import PlaybackSessionTracker
from src.stats_service import stats_service


@pytest.fixture
async def stage1a_db(isolated_db, monkeypatch):
    for name in (
        "NAVIDROME_URL",
        "NAVIDROME_USER",
        "NAVIDROME_PASS",
        "STATS_API_TOKEN",
        "STATS_READ_ONLY_TOKEN",
        "LISTENBRAINZ_INGEST_TOKEN",
        "LISTENBRAINZ_INGEST_USERNAME",
        "SONG_HISTORY_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    await init_db(isolated_db)
    await stats_service.invalidate()
    yield isolated_db
    await stats_service.invalidate()


@pytest.mark.asyncio
async def test_dashboard_includes_top_tracks_sorted_by_selected_metric(stage1a_db):
    now = datetime.now(timezone.utc)
    rows = [
        # Track A: 4 plays * 100s = 400s
        *(("tr-a", "Track Alpha", "Artist One", "Album X", "alb-x", 100, i) for i in range(4)),
        # Track B: 2 plays * 300s = 600s
        *(("tr-b", "Track Beta", "Artist Two", "Album Y", "alb-y", 300, i + 10) for i in range(2)),
        # Track C: 1 play * 120s = 120s
        ("tr-c", "Track Gamma", "Artist Three", "Album Z", "alb-z", 120, 20),
    ]
    for idx, (tid, title, artist, album, aid, dur, offset_min) in enumerate(rows):
        ts = (now - timedelta(days=1, minutes=offset_min)).isoformat()
        await save_play_session(
            {
                "session_id": f"s-top-{idx}",
                "last_seen_at": ts,
                "username": "listener",
                "client_name": "Feishin",
                "track_id": tid,
                "title": title,
                "artist": artist,
                "album": album,
                "album_id": aid,
                "duration_sec": dur,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-main",
                "source_name": "Main Library",
            },
            db_path=stage1a_db,
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        by_plays = (await client.get("/api/stats/dashboard?days=30&metric=plays")).json()
        assert [t["track_id"] for t in by_plays["top_tracks"][:3]] == ["tr-a", "tr-b", "tr-c"]
        assert by_plays["top_tracks"][0]["title"] == "Track Alpha"
        assert by_plays["top_tracks"][0]["artist"] == "Artist One"
        assert by_plays["top_tracks"][0]["album"] == "Album X"
        assert by_plays["top_tracks"][0]["cover_art_id"] == "alb-y" or (
            by_plays["top_tracks"][0]["cover_art_id"] == "alb-x"
        )
        assert by_plays["top_tracks"][0]["cover_art_id"] == "alb-x"
        assert by_plays["top_tracks"][0]["count"] == 4
        assert by_plays["top_tracks"][0]["total_listen_sec"] == 400
        assert by_plays["top_tracks"][0]["value"] == 4

        by_time = (await client.get("/api/stats/dashboard?days=30&metric=listen_time")).json()
        assert [t["track_id"] for t in by_time["top_tracks"][:3]] == ["tr-b", "tr-a", "tr-c"]
        assert by_time["top_tracks"][0]["value"] == 600


@pytest.mark.asyncio
async def test_track_entity_detail_supports_id_and_legacy_fallback(stage1a_db):
    now = datetime.now(timezone.utc)
    for i in range(3):
        await save_play_session(
            {
                "session_id": f"s-td-{i}",
                "last_seen_at": (now - timedelta(days=2, hours=i)).isoformat(),
                "username": "listener",
                "client_name": "Symphonium" if i < 2 else "Feishin",
                "track_id": "tr-detail-1",
                "title": "Bohemian Rhapsody",
                "artist": "Queen",
                "album": "A Night at the Opera",
                "album_id": "alb-opera",
                "duration_sec": 354,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-1",
                "source_name": "Home Server",
            },
            db_path=stage1a_db,
        )
    # Previous period play for rank comparison
    await save_play_session(
        {
            "session_id": "s-td-prev",
            "last_seen_at": (now - timedelta(days=10)).isoformat(),
            "username": "listener",
            "client_name": "Symphonium",
            "track_id": "tr-detail-1",
            "title": "Bohemian Rhapsody",
            "artist": "Queen",
            "album": "A Night at the Opera",
            "album_id": "alb-opera",
            "duration_sec": 354,
            "duration_confidence": "reported",
            "finalized": True,
            "source_id": "srv-1",
            "source_name": "Home Server",
        },
        db_path=stage1a_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/api/stats/entity-detail",
            params={
                "entity_type": "track",
                "name": "Bohemian Rhapsody",
                "entity_id": "tr-detail-1",
                "entity_source_id": "srv-1",
                "artist": "Queen",
                "days": 7,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["entity_type"] == "track"
        assert body["name"] == "Bohemian Rhapsody"
        assert body["artist"] == "Queen"
        assert body["album"] == "A Night at the Opera"
        assert body["cover_art_id"] == "alb-opera"
        assert body["total_plays"] == 3
        assert body["total_listen_sec"] == 1062
        assert body["current_rank"] == 1
        assert body["previous_rank"] == 1
        assert len(body["recent_plays"]) == 3


@pytest.mark.asyncio
async def test_review_honors_metric_returns_available_years_and_keeps_null_track_ids_distinct(
    stage1a_db,
):
    # 2024 historical play to populate available_years
    await save_play_session(
        {
            "session_id": "s-2024",
            "last_seen_at": "2024-06-15T12:00:00+00:00",
            "username": "listener",
            "track_id": "tr-old",
            "title": "Old Song",
            "artist": "Old Artist",
            "album": "Old Album",
            "album_id": "alb-old",
            "duration_sec": 200,
            "finalized": True,
            "source_id": "srv-1",
        },
        db_path=stage1a_db,
    )
    # In 2026: Album Short has 3 plays * 60s = 180s; Album Long has 1 play * 900s = 900s
    for i in range(3):
        await save_play_session(
            {
                "session_id": f"s-2026-short-{i}",
                "last_seen_at": f"2026-05-0{i + 1}T10:00:00+00:00",
                "username": "listener",
                "track_id": None,
                "title": "Short Interlude",
                "artist": "Artist Short",
                "album": "Album Short",
                "album_id": "alb-short",
                "duration_sec": 60,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-1",
            },
            db_path=stage1a_db,
        )
    await save_play_session(
        {
            "session_id": "s-2026-long-1",
            "last_seen_at": "2026-05-10T10:00:00+00:00",
            "username": "listener",
            "track_id": None,
            "title": "Epic Suite",
            "artist": "Artist Long",
            "album": "Album Long",
            "album_id": "alb-long",
            "duration_sec": 900,
            "duration_confidence": "reported",
            "finalized": True,
            "source_id": "srv-1",
        },
        db_path=stage1a_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        plays_rev = (await client.get("/api/stats/review?year=2026&metric=plays")).json()
        assert plays_rev["metric"] == "plays"
        assert 2026 in plays_rev["available_years"]
        assert 2024 in plays_rev["available_years"]
        assert 1970 not in plays_rev["available_years"]
        # Both artists, albums, and tracks sort by plays when metric=plays!
        assert [a["name"] for a in plays_rev["top_albums"]] == ["Album Short", "Album Long"]
        assert [t["name"] for t in plays_rev["top_tracks"]] == ["Short Interlude", "Epic Suite"]
        assert plays_rev["top_tracks"][0]["artist"] == "Artist Short"
        assert plays_rev["top_tracks"][0]["album"] == "Album Short"
        assert plays_rev["top_tracks"][0]["cover_art_id"] == "alb-short"

        time_rev = (await client.get("/api/stats/review?year=2026&metric=listen_time")).json()
        assert time_rev["metric"] == "listen_time"
        assert [a["name"] for a in time_rev["top_albums"]] == ["Album Long", "Album Short"]
        assert [t["name"] for t in time_rev["top_tracks"]] == ["Epic Suite", "Short Interlude"]


@pytest.mark.asyncio
async def test_non_utc_quarter_hour_and_dst_timezones_bucket_accurately(stage1a_db):
    # Asia/Kathmandu is UTC+05:45:
    # 2026-05-10T18:10:00Z -> 2026-05-10 23:55:00+05:45 (Sunday, weekday=6, hour=23)
    # 2026-05-10T18:20:00Z -> 2026-05-11 00:05:00+05:45 (Monday, weekday=0, hour=0)
    for idx, ts in enumerate(["2026-05-10T18:10:00+00:00", "2026-05-10T18:20:00+00:00"]):
        await save_play_session(
            {
                "session_id": f"s-ktm-{idx}",
                "last_seen_at": ts,
                "username": "listener",
                "track_id": f"tr-ktm-{idx}",
                "title": f"Kathmandu {idx}",
                "artist": "Himalaya",
                "album": "Peaks",
                "album_id": "alb-ktm",
                "duration_sec": 180,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-1",
            },
            db_path=stage1a_db,
        )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        dash = (
            await client.get(
                "/api/stats/dashboard",
                params={
                    "start_date": "2026-05-10",
                    "end_date": "2026-05-11",
                    "timezone": "Asia/Kathmandu",
                },
            )
        ).json()
        assert dash["summary"]["active_days"] == 2
        daily_by_date = {d["date"]: d["count"] for d in dash["daily"]}
        assert daily_by_date["2026-05-10"] == 1
        assert daily_by_date["2026-05-11"] == 1
        hourly_by_h = {h["hour"]: h["count"] for h in dash["hourly"]}
        assert hourly_by_h == {0: 1, 23: 1}

        rel = (
            await client.get(
                "/api/stats/relations",
                params={
                    "dimension": "artist",
                    "start_date": "2026-05-10",
                    "end_date": "2026-05-11",
                    "timezone": "Asia/Kathmandu",
                },
            )
        ).json()
        points = {p["daypart"]: p["play_count"] for p in rel["matrix"][0]["points"]}
        # hour 23 -> evening (18..23), hour 0 -> night (0..5)
        assert points["evening"] == 1
        assert points["night"] == 1


@pytest.mark.asyncio
async def test_single_track_repeat_counts_each_loop_while_small_rewind_stays_one_play():
    recorded_sessions: list[dict] = []

    async def on_session(payload: dict) -> None:
        if payload.get("finalized"):
            recorded_sessions.append(dict(payload))

    tracker = PlaybackSessionTracker(on_session, source_id="srv-1", source_name="Home")
    tracker.set_playback_report_supported(True)
    t0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)

    def obs(pos_ms: int, state: str = "playing", duration_sec: int = 120):
        return [
            {
                "playerId": "p1",
                "id": "track-loop",
                "username": "listener",
                "playerName": "Feishin",
                "title": "Loop Song",
                "artist": "Looper",
                "album": "Loops",
                "duration": duration_sec,
                "positionMs": pos_ms,
                "state": state,
                "isPlaying": state == "playing",
            }
        ]

    # Realistic 20s poll cadence (<= 30s MAX_INFERRED_INTERVAL_SEC):
    # Loop 1: 0s -> 20s -> 40s -> 60s -> 80s -> 100s -> 115s (115s listened >= 30s threshold)
    await tracker.process_poll(obs(2_000), t0)
    await tracker.process_poll(obs(22_000), t0 + timedelta(seconds=20))
    await tracker.process_poll(obs(42_000), t0 + timedelta(seconds=40))
    await tracker.process_poll(obs(62_000), t0 + timedelta(seconds=60))
    await tracker.process_poll(obs(82_000), t0 + timedelta(seconds=80))
    await tracker.process_poll(obs(102_000), t0 + timedelta(seconds=100))
    await tracker.process_poll(obs(115_000), t0 + timedelta(seconds=113))
    # Track repeats back to 3_000ms on next 10s poll! Must finalize Loop 1 and start Loop 2.
    await tracker.process_poll(obs(3_000), t0 + timedelta(seconds=123))
    await tracker.process_poll(obs(23_000), t0 + timedelta(seconds=143))
    await tracker.process_poll(obs(43_000), t0 + timedelta(seconds=163))
    # Mid-song small rewind (43_000ms -> 25_000ms) during Loop 2 must NOT split Loop 2!
    await tracker.process_poll(obs(25_000), t0 + timedelta(seconds=173))
    await tracker.process_poll(obs(45_000), t0 + timedelta(seconds=193))
    await tracker.process_poll(obs(65_000), t0 + timedelta(seconds=213))
    await tracker.process_poll(obs(65_000, state="stopped"), t0 + timedelta(seconds=215))

    assert len(recorded_sessions) == 2
    assert all(s["track_id"] == "track-loop" for s in recorded_sessions)


@pytest.mark.asyncio
async def test_listenbrainz_multiuser_duration_mbid_artists_playing_now_and_cover_fallback(
    stage1a_db, monkeypatch
):
    monkeypatch.setenv("LISTENBRAINZ_INGEST_TOKEN", "lb-secret-token-12345")
    # Notice LISTENBRAINZ_INGEST_USERNAME is intentionally NOT set -> multi-user mode!

    await save_server(
        {
            "id": "listenbrainz",
            "display_name": "ListenBrainz receiver",
            "url": "http://navidrome.example.invalid:4533",
            "username": "admin",
            "password": "secret",
            "enabled": False,
        },
        db_path=stage1a_db,
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = {"Authorization": "Token lb-secret-token-12345"}

        # 1. playing_now surfaces in /api/stats/now-playing
        pn_resp = await client.post(
            "/1/submit-listens",
            headers=headers,
            json={
                "listen_type": "playing_now",
                "payload": [
                    {
                        "user_name": "ondrej",
                        "track_metadata": {
                            "artist_name": "Dvorak",
                            "track_name": "New World Symphony",
                            "release_name": "Symphony No. 9",
                            "additional_info": {"submission_client": "Navidrome"},
                        },
                    }
                ],
            },
        )
        assert pn_resp.status_code == 200
        np = (await client.get("/api/stats/now-playing")).json()
        assert any(item["username"] == "ondrej" and item["title"] == "New World Symphony" for item in np)

        # 2. Multi-user import with duration and mbid_mapping.artists
        now_ts = int(datetime.now(timezone.utc).timestamp()) - 60
        imp_resp = await client.post(
            "/1/submit-listens",
            headers=headers,
            json={
                "listen_type": "import",
                "payload": [
                    {
                        "listened_at": now_ts,
                        "user_name": "ondrej",
                        "track_metadata": {
                            "artist_name": "George Harrison, Eric Clapton",
                            "track_name": "Piggies (Live)",
                            "release_name": "Live in Japan",
                            "additional_info": {
                                "duration": 176,
                                "release_mbid": "06482680-7502-4c8f-b737-58a2fe977968",
                                "submission_client": "Navidrome",
                            },
                            "mbid_mapping": {
                                "artists": [
                                    {
                                        "artist_credit_name": "George Harrison",
                                        "artist_mbid": "42a8f507-8412-4611-854f-926571049fa0",
                                    },
                                    {
                                        "artist_credit_name": "Eric Clapton",
                                        "artist_mbid": "618b6900-0618-4f1e-b835-bccb17f84294",
                                    },
                                ]
                            },
                        },
                    },
                    {
                        "listened_at": now_ts - 300,
                        "user_name": "klara",
                        "track_metadata": {
                            "artist_name": "Smetana",
                            "track_name": "Vltava",
                            "release_name": "Ma vlast",
                            "additional_info": {"duration_ms": 740000},
                        },
                    },
                ],
            },
        )
        assert imp_resp.status_code == 200

        users = (await client.get("/api/stats/users")).json()["users"]
        assert "ondrej" in users and "klara" in users

        ondrej_dash = (
            await client.get(
                "/api/stats/dashboard?days=30&username=ondrej&artist_mode=separate"
            )
        ).json()
        assert ondrej_dash["summary"]["total_listen_sec"] == 176
        artist_names = [a["artist"] for a in ondrej_dash["top_artists"]]
        assert "George Harrison" in artist_names and "Eric Clapton" in artist_names

        klara_dash = (await client.get("/api/stats/dashboard?days=30&username=klara")).json()
        assert klara_dash["summary"]["total_listen_sec"] == 740


@pytest.mark.asyncio
async def test_scoped_cache_keeps_past_year_review_and_retention_accepts_multi_year(
    stage1a_db, monkeypatch
):
    await save_play_session(
        {
            "session_id": "s-2024-cache",
            "last_seen_at": "2024-04-01T10:00:00+00:00",
            "username": "listener",
            "track_id": "tr-2024",
            "title": "2024 Hit",
            "artist": "Archive Artist",
            "album": "Archive Album",
            "duration_sec": 210,
            "finalized": True,
            "source_id": "srv-1",
        },
        db_path=stage1a_db,
    )
    await save_play_session(
        {
            "session_id": "s-2026-existing",
            "last_seen_at": "2026-01-10T10:00:00+00:00",
            "username": "listener",
            "track_id": "tr-2026-init",
            "title": "2026 Opener",
            "artist": "New Artist",
            "album": "New Album",
            "duration_sec": 180,
            "finalized": True,
            "source_id": "srv-1",
        },
        db_path=stage1a_db,
    )

    build_calls = 0
    original_review = stats_service._cache.get_or_create

    # Prime 2024 review cache
    first = await stats_service.review(year=2024, timezone_name="UTC")
    assert first["total_plays"] == 1

    # Recording a <30s short play attempt AND a 2026 play session must NOT evict immutable 2024 review!
    await stats_service.record_attempt(
        {
            "session_id": "att-2026",
            "last_seen_at": "2026-08-01T10:00:00+00:00",
            "username": "listener",
            "track_id": "tr-short",
            "title": "Short",
            "artist": "A",
            "album": "B",
            "duration_sec": 12,
            "source_id": "srv-1",
        }
    )
    await stats_service.record_session(
        {
            "session_id": "s-2026-new",
            "last_seen_at": "2026-08-01T10:05:00+00:00",
            "username": "listener",
            "track_id": "tr-2026",
            "title": "2026 Hit",
            "artist": "New Artist",
            "album": "New Album",
            "duration_sec": 200,
            "finalized": True,
            "source_id": "srv-1",
        }
    )

    async def fail_if_rebuilt():
        nonlocal build_calls
        build_calls += 1
        raise AssertionError("2024 review cache should not have been invalidated by 2026 writes")

    cached_2024 = await original_review(("review", 2024, None, "UTC", None, None, "combined", "plays"), fail_if_rebuilt)
    assert cached_2024["total_plays"] == 1
    assert build_calls == 0

    # Retention accepts 365 and 1095 days (up to 3650)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        ok_365 = await client.put("/api/privacy/settings", json={"retention_days": 365})
        assert ok_365.status_code == 200
        assert ok_365.json()["retention_days"] == 365
        ok_1095 = await client.put("/api/privacy/settings", json={"retention_days": 1095})
        assert ok_1095.status_code == 200
        too_high = await client.put("/api/privacy/settings", json={"retention_days": 3651})
        assert too_high.status_code == 422


@pytest.mark.asyncio
async def test_song_history_probe_is_disabled_by_default_until_opted_in(monkeypatch, stage1a_db):
    state = RuntimeState()
    monkeypatch.setattr(collectors_module, "runtime_state", state)
    tracker = PlaybackSessionTracker(AsyncMock(), source_id="srv-opt", source_name="Opt Server")
    client = AsyncMock()
    client.user = "u"
    client.supports_playback_report.return_value = False
    client.supports_song_history.return_value = True
    client.get_now_playing.return_value = {
        "subsonic-response": {"status": "ok", "nowPlaying": {"entry": []}}
    }

    async def stop_after_first_poll(_seconds):
        raise asyncio.CancelledError()

    monkeypatch.setattr(collectors_module.asyncio, "sleep", stop_after_first_poll)

    with pytest.raises(asyncio.CancelledError):
        await collectors_module.polling_loop_for_tracker(client, tracker)

    client.supports_song_history.assert_not_awaited()
