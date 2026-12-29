"""Listening Review aggregation."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
from httpx import ASGITransport, AsyncClient

import src.stats_service as stats_service_module
from src.database import get_review_summary, init_db, save_play_session
from src.main import app

FIXTURE_NOW = datetime(2024, 7, 15, 12, tzinfo=timezone.utc)


class FakeCache:
    async def invalidate(self):
        pass

    async def get_or_create(self, _key, factory):
        return await factory()


def session(days_ago, hour, *, track="t-1", title="Song", artist="Artist", album="Album",
            duration=200, tz_offset_hours=0):
    played = FIXTURE_NOW.replace(
        hour=hour, minute=0, second=0, microsecond=0
    ) - timedelta(days=days_ago)
    played -= timedelta(hours=tz_offset_hours)
    return {
        "last_seen_at": played.isoformat(),
        "username": "synthetic-user",
        "client_name": "Synthetic Client",
        "track_id": track,
        "title": title,
        "artist": artist,
        "album": album,
        "is_transcoding": 0,
        "duration_sec": duration,
        "source": "poller",
        "source_id": "legacy",
        "source_name": "Legacy",
        "session_id": f"sess-{days_ago}-{hour}-{track}",
        "duration_confidence": "estimated",
        "finalized": True,
        "finalized_at": played.isoformat(),
        "checkpointed_at": played.isoformat(),
    }


@pytest.fixture
async def seeded_db(isolated_db):
    await init_db(isolated_db)
    year = FIXTURE_NOW.year
    # Three consecutive days, two tracks, two hours.
    for offset in (0, 1, 2):
        await save_play_session(session(offset, 8, track="t-1", title="Morning Song"), isolated_db)
    await save_play_session(session(5, 22, track="t-2", title="Night Song",
                                    artist="Other Artist", album="Other Album"), isolated_db)
    return year


@pytest.mark.asyncio
async def test_review_totals_and_buckets(seeded_db, isolated_db):
    year = seeded_db
    review = await get_review_summary(year, "UTC", db_path=isolated_db)
    assert review["year"] == year
    assert review["total_plays"] == 4
    assert review["total_listen_sec"] == 4 * 200
    assert review["duration_quality"] == "estimated"
    assert review["duration_coverage_pct"] == 100.0
    assert review["duration_quality_counts"]["estimated"] == 4
    assert review["play_source_counts"] == {"poller": 4}
    assert review["unique_tracks"] == 2
    assert review["active_days"] == 4
    assert review["longest_streak_days"] == 3
    assert review["first_played_at"] is not None
    assert review["last_played_at"] is not None
    assert review["biggest_month"] == FIXTURE_NOW.strftime("%Y-%m")

    this_month = FIXTURE_NOW.strftime("%Y-%m")
    monthly = {entry["month"]: entry["count"] for entry in review["monthly"]}
    assert len(review["monthly"]) == 12
    assert monthly[this_month] == 4

    hourly = {entry["hour"]: entry["count"] for entry in review["hourly"]}
    assert hourly[8] == 3
    assert hourly[22] == 1
    assert sum(entry["count"] for entry in review["hourly"]) == 4

    weekday_counts = sum(entry["count"] for entry in review["weekday"])
    assert weekday_counts == 4


@pytest.mark.asyncio
async def test_review_buckets_carry_listen_seconds(seeded_db, isolated_db):
    year = seeded_db
    review = await get_review_summary(year, "UTC", db_path=isolated_db)
    hourly = {entry["hour"]: entry["total_listen_sec"] for entry in review["hourly"]}
    assert hourly[8] == 600
    assert hourly[22] == 200
    month_key = FIXTURE_NOW.strftime("%Y-%m")
    monthly = {entry["month"]: entry["total_listen_sec"] for entry in review["monthly"]}
    assert monthly[month_key] == 800
    assert sum(entry["total_listen_sec"] for entry in review["weekday"]) == 800


@pytest.mark.asyncio
async def test_review_top_lists(seeded_db, isolated_db):
    year = seeded_db
    review = await get_review_summary(year, "UTC", db_path=isolated_db)
    assert review["top_artists"][0]["name"] == "Artist"
    assert review["top_artists"][0]["count"] == 3
    assert review["top_albums"][0]["name"] == "Album"
    top_track = review["top_tracks"][0]
    assert top_track["name"] == "Morning Song"
    assert top_track["track_id"] == "t-1"
    assert top_track["count"] == 3


@pytest.mark.asyncio
async def test_review_respects_timezone_day_buckets(seeded_db, isolated_db):
    # 22:00 UTC is already the next day in UTC+2, moving that play out of hour 22.
    review = await get_review_summary(seeded_db, "Europe/Kyiv", db_path=isolated_db)
    hourly = {entry["hour"]: entry["count"] for entry in review["hourly"]}
    assert hourly.get(22, 0) <= 1


@pytest.mark.asyncio
@pytest.mark.parametrize("old,current", [
    ("Europe/Kiev", "Europe/Kyiv"),
    ("Asia/Calcutta", "Asia/Kolkata"),
    ("Asia/Saigon", "Asia/Ho_Chi_Minh"),
    ("Asia/Rangoon", "Asia/Yangon"),
    ("Asia/Katmandu", "Asia/Kathmandu"),
    ("Asia/Ulan_Bator", "Asia/Ulaanbaatar"),
    ("Asia/Macao", "Asia/Macau"),
])
async def test_review_renamed_timezone_matches_all_buckets(
    seeded_db, isolated_db, monkeypatch, old, current,
):
    def without_legacy_link(name):
        if name == old:
            raise ZoneInfoNotFoundError(name)
        return ZoneInfo(name)

    monkeypatch.setattr("src.windows.ZoneInfo", without_legacy_link)
    legacy = await get_review_summary(seeded_db, old, db_path=isolated_db)
    canonical = await get_review_summary(seeded_db, current, db_path=isolated_db)
    # The response keeps the requested name; every actual statistic must agree.
    assert legacy.pop("timezone") == old
    assert canonical.pop("timezone") == current
    assert legacy["total_plays"] > 0
    assert legacy == canonical


@pytest.mark.asyncio
async def test_review_empty_year(isolated_db):
    await init_db(isolated_db)
    review = await get_review_summary(1971, "UTC", db_path=isolated_db)
    assert review["total_plays"] == 0
    assert review["active_days"] == 0
    assert review["longest_streak_days"] == 0
    assert review["first_played_at"] is None
    assert review["top_tracks"] == []


@pytest.mark.asyncio
async def test_month_review_uses_calendar_bounds_and_previous_month(
    seeded_db,
    isolated_db,
):
    await save_play_session(
        session(35, 12, track="june-track", title="June Song"),
        isolated_db,
    )
    review = await get_review_summary(
        seeded_db,
        "UTC",
        db_path=isolated_db,
        month=7,
    )
    assert review["period"] == "month"
    assert review["month"] == 7
    assert review["period_start"] == "2024-07-01"
    assert review["period_end"] == "2024-07-31"
    assert review["total_plays"] == 4
    assert review["previous_total_plays"] == 1
    assert review["plays_change_pct"] == 300.0
    assert len(review["daily"]) == 31
    assert sum(day["count"] for day in review["daily"]) == 4
    assert review["first_recorded_tracks"] == 2


@pytest.mark.asyncio
async def test_review_endpoint_accepts_month(seeded_db, isolated_db):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/stats/review",
            params={"year": seeded_db, "month": 7, "timezone": "UTC"},
        )
    assert response.status_code == 200
    assert response.json()["period"] == "month"
    assert response.json()["month"] == 7


@pytest.mark.asyncio
async def test_review_endpoint_is_cached(seeded_db, isolated_db, monkeypatch):
    from src.dashboard_cache import DashboardSnapshotCache
    from src.stats_service import StatsService

    cache = DashboardSnapshotCache(ttl_sec=60)
    service = StatsService(cache=cache)
    builds = {"n": 0}

    original = get_review_summary

    async def counting(*args, **kwargs):
        builds["n"] += 1
        return await original(*args, **kwargs)

    import src.stats_service as stats_module
    monkeypatch.setattr(stats_module, "get_review_summary", counting)
    await service.review(year=seeded_db, timezone_name="UTC", source_id=None, username="alice")
    await service.review(year=seeded_db, timezone_name="UTC", source_id=None, username="alice")
    await service.review(year=seeded_db, timezone_name="UTC", source_id=None, username="bob")
    assert builds["n"] == 2


@pytest.mark.asyncio
async def test_review_filters_every_aggregate_by_username(seeded_db, isolated_db):
    year = seeded_db
    await save_play_session(
        {
            **session(0, 12, track="other-track", title="Other Song"),
            "username": "other-user",
            "session_id": "other-user-session",
        },
        isolated_db,
    )

    review = await get_review_summary(
        year,
        "UTC",
        db_path=isolated_db,
        username="synthetic-user",
    )

    assert review["username"] == "synthetic-user"
    assert review["total_plays"] == 4
    assert {entry["name"] for entry in review["top_tracks"]} == {
        "Morning Song",
        "Night Song",
    }


@pytest.mark.asyncio
async def test_review_endpoint_forwards_and_returns_visible_username_scope(
    seeded_db,
    isolated_db,
):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/stats/review",
            params={
                "year": seeded_db,
                "timezone": "UTC",
                "username": "synthetic-user",
            },
        )

    assert response.status_code == 200
    assert response.json()["username"] == "synthetic-user"
    assert response.json()["total_plays"] == 4


@pytest.mark.asyncio
async def test_review_top_tracks_carry_source_id(seeded_db, isolated_db):
    year = seeded_db
    review = await get_review_summary(year, "UTC", db_path=isolated_db)
    tracks = {entry["name"]: entry for entry in review["top_tracks"]}
    assert tracks["Morning Song"]["source_id"] == "legacy"
    assert tracks["Morning Song"]["track_id"] == "t-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("server_count", [0, 1, 2])
async def test_review_preserves_recorded_album_source(seeded_db, isolated_db, server_count):
    from src.sqlite import connect_db
    async with connect_db(isolated_db) as db:
        for index in range(server_count):
            await db.execute(
                "INSERT INTO servers (id, display_name, url, username, password, enabled, created_at, updated_at) "
                "VALUES (?, ?, 'https://example.invalid', 'synthetic', '', 0, '', '')",
                (f'server-{index}', f'Server {index}'),
            )
        await db.commit()
    service = stats_service_module.StatsService(cache=FakeCache(), retry_attempts=1)
    review = await service.review(year=seeded_db, timezone_name="UTC")
    assert review["top_albums"]
    assert all(entry["source_id"] == "legacy" for entry in review["top_albums"])
    assert all(entry["album_id"] is None for entry in review["top_albums"])


@pytest.mark.asyncio
async def test_review_uses_one_read_snapshot_records_timing_and_validates_metric(
    seeded_db, isolated_db, monkeypatch
):
    import src.review_queries as review_module
    import src.sqlite as sqlite_module
    from src.runtime_state import RuntimeState

    state = RuntimeState()
    monkeypatch.setattr(review_module, "runtime_state", state)
    connect_calls = 0
    original_connect = sqlite_module.aiosqlite.connect

    def counting_connect(*args, **kwargs):
        nonlocal connect_calls
        connect_calls += 1
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite_module.aiosqlite, "connect", counting_connect)
    review = await get_review_summary(seeded_db, "UTC", db_path=isolated_db)
    assert connect_calls == 1
    assert review["total_plays"] == 4
    assert state.stats_query_timings["review"].count == 1

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        bad_metric = await client.get(
            "/api/stats/review",
            params={"year": seeded_db, "metric": "invalid"},
        )
    assert bad_metric.status_code == 422
