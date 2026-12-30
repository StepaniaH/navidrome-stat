"""Edge-case tests for Stage 5A Cross-Dimensional Music Analytics."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient

from src.dashboard_cache import dashboard_snapshot_cache
from src.database import (
    get_data_relations,
    get_review_summary,
    get_time_bucket_stats,
    get_top_albums,
    get_top_artists,
    init_db,
    save_play_attempt,
    save_play_session,
)
from src.main import app
from src.sqlite import AlbumRunCandidateAgg
from src.stats_scope import StatsScope


def _play(
    ts: str,
    *,
    session_id: str,
    username: str = "alice",
    client_name: str = "Feishin",
    track_id: str = "tr-1",
    title: str = "Track 1",
    artist: str = "Artist 1",
    artist_id: str | None = None,
    artists: list[dict] | None = None,
    album: str | None = "Album 1",
    album_id: str | None = "alb-1",
    is_transcoding: int | None = 0,
    duration_sec: int = 240,
    source_id: str = "srv-1",
    source_name: str = "Main Server",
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
        "duration_confidence": "reported",
        "finalized": True,
        "source_id": source_id,
        "source_name": source_name,
    }


def test_album_run_candidate_agg_detects_close_triplets_and_fails_safe_on_out_of_order():
    # Descending timestamps > 5400s apart across every triplet -> 0
    agg_far = AlbumRunCandidateAgg()
    for ep in (20_000, 15_000, 10_000, 5_000):
        agg_far.step(ep)
    assert agg_far.finalize() == 0

    # Descending triplet within 5400s -> 1
    agg_close = AlbumRunCandidateAgg()
    for ep in (20_000, 17_300, 14_600):
        agg_close.step(ep)
    assert agg_close.finalize() == 1

    # Out-of-order input -> fail-safe 1 so exact scan runs
    agg_unordered = AlbumRunCandidateAgg()
    agg_unordered.step(10_000)
    agg_unordered.step(20_000)
    assert agg_unordered.finalize() == 1


@pytest.mark.asyncio
async def test_client_hourly_groups_overflow_into_other_and_handles_dst_and_quarter_hour(
    tmp_path, monkeypatch
):
    db_path = str(tmp_path / "client_hourly.db")
    monkeypatch.setattr("src.config.DATABASE_PATH", db_path)
    await init_db(db_path)

    # 7 distinct clients: top 5 named, bottom 2 collapsed into "__other__"
    # Played at 2026-03-29T00:30:00Z (01:30 CET before Prague DST) and
    # 2026-03-29T01:30:00Z (03:30 CEST after Prague DST spring-forward, 07:15 Kathmandu +05:45)
    client_counts = [
        ("Client A", 7, 0),
        ("Client B", 6, 0),
        ("Client C", 5, 1),
        ("Client D", 4, 1),
        ("Client E", 3, 0),
        ("Client F", 2, 1),
        ("Client G", 1, 0),
    ]
    idx = 0
    for client_name, count, transcoding in client_counts:
        for i in range(count):
            ts = "2026-03-29T00:30:00+00:00" if i % 2 == 0 else "2026-03-29T01:30:00+00:00"
            await save_play_session(
                _play(
                    ts,
                    session_id=f"c-{idx}",
                    client_name=client_name,
                    track_id=f"tr-{idx}",
                    artist=f"Artist {idx % 7}",
                    is_transcoding=transcoding,
                    duration_sec=100,
                ),
                db_path=db_path,
            )
            idx += 1

    # Default get_time_bucket_stats keeps backwards-compatible keys
    legacy = await get_time_bucket_stats(days=0, timezone_name="UTC", db_path=db_path)
    assert set(legacy) == {"hourly", "daily", "heatmap"}

    # Dashboard in Europe/Prague (DST jump skips local hour 2!)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        prague = (
            await client.get("/api/stats/dashboard?days=0&timezone=Europe/Prague")
        ).json()
        kathmandu = (
            await client.get("/api/stats/dashboard?days=0&timezone=Asia/Kathmandu")
        ).json()

    ch_prague = prague["client_hourly"]
    assert len(ch_prague["series"]) == 6  # top 5 + __other__
    assert [s["client_name"] for s in ch_prague["series"][:5]] == [
        "Client A",
        "Client B",
        "Client C",
        "Client D",
        "Client E",
    ]
    assert all(s["is_other"] is False for s in ch_prague["series"][:5])
    other = ch_prague["series"][5]
    assert other["client_name"] == "__other__"
    assert other["is_other"] is True
    assert other["total_plays"] == 3  # Client F (2) + Client G (1)
    assert other["total_listen_sec"] == 300
    assert sum(ch_prague["direct_hourly"]) == 17  # A(7)+B(6)+E(3)+G(1)
    assert sum(ch_prague["transcoded_hourly"]) == 11  # C(5)+D(4)+F(2)
    # In Prague DST spring-forward, plays land in hour 1 and hour 3 (never hour 2)
    assert ch_prague["direct_hourly"][2] == 0
    assert ch_prague["transcoded_hourly"][2] == 0
    assert sum(s["hourly"][1] for s in ch_prague["series"]) > 0
    assert sum(s["hourly"][3] for s in ch_prague["series"]) > 0

    # In Asia/Kathmandu (+05:45), 00:30Z -> 06:15 (16 even plays) and 01:30Z -> 07:15 (12 odd plays)
    ch_ktm = kathmandu["client_hourly"]
    assert sum(s["hourly"][6] for s in ch_ktm["series"]) == 16
    assert sum(s["hourly"][7] for s in ch_ktm["series"]) == 12

    # Top-5 artist share across 7 equal-ish artists (28 plays, 4 plays each -> 20/28 = 71.4%)
    assert prague["summary"]["unique_artists"] == 7
    assert prague["summary"]["top5_artist_share_pct"] == pytest.approx(71.4, abs=0.1)


@pytest.mark.asyncio
async def test_relations_album_and_client_dimensions_scatter_and_matrix(tmp_path):
    db_path = str(tmp_path / "rel_dims.db")
    await init_db(db_path)

    for i in range(3):
        await save_play_session(
            _play(
                f"2026-04-10T09:{10 + i * 5:02d}:00+00:00",
                session_id=f"a-{i}",
                client_name="Symfonium",
                track_id=f"t-a-{i % 2}",
                artist="Artist A",
                album="Morning Album",
                album_id="alb-morning",
                is_transcoding=1,
                duration_sec=200,
            ),
            db_path=db_path,
        )
    await save_play_session(
        _play(
            "2026-04-10T21:00:00+00:00",
            session_id="b-0",
            client_name="Feishin",
            track_id="t-b-0",
            artist="Artist B",
            album="Evening Album",
            album_id="alb-evening",
            is_transcoding=0,
            duration_sec=500,
        ),
        db_path=db_path,
    )

    scope = StatsScope.create(days=0, timezone_name="UTC", metric="plays")

    album_rel = await get_data_relations(scope, "album", db_path=db_path)
    album_scatter = {item["label"]: item for item in album_rel["scatter"]}
    assert album_scatter["Morning Album"]["unique_tracks"] == 2
    assert album_scatter["Morning Album"]["unique_albums"] == 1
    assert album_scatter["Morning Album"]["replay_intensity"] == pytest.approx(1.5)
    assert album_scatter["Morning Album"]["dominant_daypart"] == "morning"
    assert album_rel["client_matrix"]["mode"] == "client"
    assert album_rel["client_matrix"]["clients"] == ["Symfonium", "Feishin"]

    client_rel = await get_data_relations(scope, "client", db_path=db_path)
    client_scatter = {item["label"]: item for item in client_rel["scatter"]}
    assert client_scatter["Symfonium"]["unique_tracks"] == 2
    assert client_scatter["Symfonium"]["unique_albums"] == 1
    assert client_scatter["Symfonium"]["dominant_daypart"] == "morning"
    assert client_scatter["Feishin"]["unique_tracks"] == 1
    assert client_scatter["Feishin"]["unique_albums"] == 1
    assert client_scatter["Feishin"]["dominant_daypart"] == "evening"
    assert client_rel["client_matrix"]["mode"] == "pipeline"
    assert client_rel["client_matrix"]["clients"] == ["Direct Play", "Transcoded"]
    rows_by_client = {r["label"]: r for r in client_rel["client_matrix"]["rows"]}
    sym_pts = {p["client_name"]: p["play_count"] for p in rows_by_client["Symfonium"]["points"]}
    fei_pts = {p["client_name"]: p["play_count"] for p in rows_by_client["Feishin"]["points"]}
    assert sym_pts == {"Direct Play": 0, "Transcoded": 3}
    assert fei_pts == {"Direct Play": 1, "Transcoded": 0}


@pytest.mark.asyncio
async def test_album_session_runs_boundary_conditions_and_monthly_review(tmp_path):
    db_path = str(tmp_path / "runs.db")
    await init_db(db_path)

    base = datetime(2026, 2, 10, 10, 0, 0, tzinfo=timezone.utc)
    # Run 1 (valid): 3 consecutive plays by alice on alb-1 with EXACT 2700s gaps
    # Interleaved with bob playing alb-other (must NOT break alice's run!)
    await save_play_session(
        _play(base.isoformat(), session_id="r1-0", username="alice", track_id="t1", album="A1", album_id="alb-1"),
        db_path=db_path,
    )
    await save_play_session(
        _play((base + timedelta(seconds=100)).isoformat(), session_id="bob-0", username="bob", track_id="tb", album="BobAlb", album_id="alb-bob"),
        db_path=db_path,
    )
    await save_play_session(
        _play((base + timedelta(seconds=2700)).isoformat(), session_id="r1-1", username="alice", track_id="t2", album="A1", album_id="alb-1"),
        db_path=db_path,
    )
    await save_play_session(
        _play((base + timedelta(seconds=5400)).isoformat(), session_id="r1-2", username="alice", track_id="t3", album="A1", album_id="alb-1"),
        db_path=db_path,
    )

    # Non-run (gap 2701s breaks run): 3 plays where gap between 2nd and 3rd is 2701s
    base2 = datetime(2026, 2, 11, 10, 0, 0, tzinfo=timezone.utc)
    await save_play_session(
        _play(base2.isoformat(), session_id="r2-0", username="alice", track_id="t1", album="A2", album_id="alb-2"),
        db_path=db_path,
    )
    await save_play_session(
        _play((base2 + timedelta(seconds=600)).isoformat(), session_id="r2-1", username="alice", track_id="t2", album="A2", album_id="alb-2"),
        db_path=db_path,
    )
    await save_play_session(
        _play((base2 + timedelta(seconds=600 + 2701)).isoformat(), session_id="r2-2", username="alice", track_id="t3", album="A2", album_id="alb-2"),
        db_path=db_path,
    )

    # Non-run (empty album breaks consecutive run): [A3, A3, "", A3, A3]
    base3 = datetime(2026, 2, 12, 10, 0, 0, tzinfo=timezone.utc)
    for idx, alb in enumerate(("A3", "A3", "", "A3", "A3")):
        await save_play_session(
            _play(
                (base3 + timedelta(minutes=idx * 5)).isoformat(),
                session_id=f"r3-{idx}",
                username="alice",
                track_id=f"t3-{idx}",
                album=alb,
                album_id="alb-3" if alb else None,
            ),
            db_path=db_path,
        )

    # Run 2 (valid legacy album without album_id, 5 plays -> counts as 1 run, not 3!)
    base4 = datetime(2026, 2, 13, 10, 0, 0, tzinfo=timezone.utc)
    for idx in range(5):
        await save_play_session(
            _play(
                (base4 + timedelta(minutes=idx * 4)).isoformat(),
                session_id=f"r4-{idx}",
                username="alice",
                track_id=f"t4-{idx}",
                artist="Legacy Artist",
                album="Legacy LP",
                album_id=None,
                duration_sec=400,
            ),
            db_path=db_path,
        )

    yearly = await get_review_summary(2026, "UTC", db_path=db_path)
    assert yearly["signature"]["album_session_runs"] == 2

    # Monthly review exposes 1 monthly leader & populated daily + calendar_daily
    monthly = await get_review_summary(2026, "UTC", db_path=db_path, month=2, metric="listen_time")
    assert len(monthly["daily"]) == 28
    assert len(monthly["calendar_daily"]) == 4
    assert len(monthly["monthly_leaders"]) == 1
    assert monthly["monthly_leaders"][0]["month"] == "2026-02"
    assert monthly["signature"]["album_session_runs"] == 2

    # Top artists & top albums breadth in listen_time & username-filtered modes
    top_art = await get_top_artists(metric="listen_time", username="alice", db_path=db_path)
    top_alb = await get_top_albums(metric="listen_time", username="alice", db_path=db_path)
    assert all("unique_tracks" in row and row["unique_tracks"] >= 1 for row in top_art)
    assert all("unique_tracks" in row and row["unique_tracks"] >= 1 for row in top_alb)


@pytest.mark.asyncio
async def test_empty_database_and_only_short_plays_cross_metrics(tmp_path, monkeypatch):
    db_path = str(tmp_path / "empty_cross.db")
    monkeypatch.setattr("src.config.DATABASE_PATH", db_path)
    await init_db(db_path)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        dash = (await client.get("/api/stats/dashboard?days=0&timezone=UTC")).json()
        rel = (await client.get("/api/stats/relations?days=0&timezone=UTC&dimension=artist")).json()
        rev = (await client.get("/api/stats/review?year=2026&timezone=UTC")).json()

    assert dash["summary"]["unique_artists"] == 0
    assert dash["summary"]["unique_albums"] == 0
    assert dash["summary"]["short_play_count"] == 0
    assert dash["summary"]["completion_rate_pct"] is None
    assert dash["summary"]["direct_play_pct"] is None
    assert dash["summary"]["top5_artist_share_pct"] is None
    assert dash["client_hourly"] == {
        "series": [],
        "direct_hourly": [0] * 24,
        "transcoded_hourly": [0] * 24,
    }
    assert rel["scatter"] == []
    assert rel["client_matrix"] == {"mode": "client", "clients": [], "rows": []}
    assert rev["calendar_daily"] == []
    assert len(rev["weekday_hourly"]) == 168
    assert all(c["count"] == 0 for c in rev["weekday_hourly"])
    assert rev["monthly_leaders"] == []
    assert rev["signature"]["peak_window"] is None
    assert rev["signature"]["album_session_runs"] == 0

    # Add 1 short play only -> completion_rate_pct becomes 0.0
    await save_play_attempt(
        {
            "session_id": "short-only-1",
            "last_seen_at": "2026-02-10T10:00:00+00:00",
            "username": "alice",
            "client_name": "Feishin",
            "track_id": "tr-skip",
            "title": "Skip",
            "artist": "Artist",
            "album": "Album",
            "is_transcoding": 0,
            "duration_sec": 5,
            "outcome": "short_play",
            "source_id": "srv-1",
            "source_name": "Main",
        },
        db_path=db_path,
    )
    await dashboard_snapshot_cache.invalidate()
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        rev_short = (await client.get("/api/stats/review?year=2026&timezone=UTC")).json()
    assert rev_short["signature"]["short_play_count"] == 1
    assert rev_short["signature"]["completion_rate_pct"] == 0.0
