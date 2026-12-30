"""Requirement-driven acceptance tests for Cross-Dimensional Music Analytics (Stage 5A).

Derived from product requirements to surface genuine music-listening cross-insights
instead of isolated 1D bar-chart counts:
1. Dashboard snapshot cross-metrics: catalog breadth (unique_artists, unique_albums),
   Top-5 artist concentration %, Direct Play %, play-attempt completion rate %,
   per-ranking unique_tracks breadth, and 24-hour Client x Hour handoff breakdown.
2. Cross-analysis (/api/stats/relations):
   - Taste Footprint scatter data (unique_tracks x play_count/listen_sec + replay_intensity + dominant_daypart)
   - Entity x Client cross-tabulation matrix (which artists/albums live on which client/device).
3. Listening Review (/api/stats/review):
   - Full-year calendar_daily activity tapestry (active days even in period='year')
   - Unified 7x24 weekday_hourly circadian matrix
   - monthly_leaders (who crowned each active month + share %)
   - Listening signature (unique_artists, unique_albums, top5_artist_share_pct,
     album_session_runs for 3+ consecutive plays of one album, completion_rate_pct, peak_window).
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from src.database import init_db
from src.main import app
from src.persistence import save_play_attempt, save_play_session


async def _seed_cross_dimensional_library(db_path: str) -> None:
    await init_db(db_path)

    # 1. Deep-catalog anchor on Desktop Hi-Fi (Feishin, Direct Play, Evening Fri/Sat):
    #    Antonin Dvorak - 4 distinct tracks on "From the New World" played consecutively
    #    in one sitting (an Album Immersion Run of 4 consecutive album tracks!)
    for idx, title in enumerate(
        ["Adagio - Allegro molto", "Largo", "Scherzo: Molto vivace", "Allegro con fuoco"]
    ):
        await save_play_session(
            {
                "session_id": f"dvorak-run-1-{idx}",
                "last_seen_at": f"2026-02-14T21:{10 + idx * 9:02d}:00+00:00",  # Saturday 21:xx UTC
                "username": "ondrej",
                "client_name": "Feishin",
                "track_id": f"tr-dvorak-{idx + 1}",
                "album_id": "alb-newworld",
                "artist_id": "ar-dvorak",
                "title": title,
                "artist": "Antonín Dvořák",
                "album": "From the New World",
                "is_transcoding": False,
                "duration_sec": 520,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-prague",
                "source_name": "Prague HiFi",
            },
            db_path=db_path,
        )

    # 2. Repeat-obsession single track on Mobile Commute (Symfonium, Transcoded, Morning Tue):
    #    Bedrich Smetana - 1 track ("Vltava") played 5 times across February & May mornings!
    smetana_times = [
        "2026-02-03T07:30:00+00:00",
        "2026-05-05T07:45:00+00:00",
        "2026-05-06T08:05:00+00:00",
        "2026-05-07T07:50:00+00:00",
        "2026-05-08T08:15:00+00:00",
    ]
    for idx, ts in enumerate(smetana_times):
        await save_play_session(
            {
                "session_id": f"smetana-repeat-{idx}",
                "last_seen_at": ts,
                "username": "ondrej",
                "client_name": "Symfonium",
                "track_id": "tr-vltava",
                "album_id": "alb-mavlast",
                "artist_id": "ar-smetana",
                "title": "Vltava",
                "artist": "Bedřich Smetana",
                "album": "Má vlast",
                "is_transcoding": True,
                "duration_sec": 740,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-prague",
                "source_name": "Prague HiFi",
            },
            db_path=db_path,
        )

    # 3. Afternoon desk listening (Navidrome Web, Direct Play): Bill Evans Trio (2 tracks in Feb)
    for idx, title in enumerate(["Waltz for Debby", "My Foolish Heart"]):
        await save_play_session(
            {
                "session_id": f"evans-{idx}",
                "last_seen_at": f"2026-02-18T14:{15 + idx * 10:02d}:00+00:00",
                "username": "ondrej",
                "client_name": "Navidrome Web",
                "track_id": f"tr-evans-{idx + 1}",
                "album_id": "alb-waltz",
                "artist_id": "ar-evans",
                "title": title,
                "artist": "Bill Evans Trio",
                "album": "Waltz for Debby",
                "is_transcoding": False,
                "duration_sec": 410,
                "duration_confidence": "reported",
                "finalized": True,
                "source_id": "srv-prague",
                "source_name": "Prague HiFi",
            },
            db_path=db_path,
        )

    # 4. Two short-play grazing/skip attempts below counting threshold in 2026-02
    for idx in range(2):
        await save_play_attempt(
            {
                "session_id": f"skip-2026-{idx}",
                "last_seen_at": f"2026-02-19T08:{10 + idx * 2:02d}:00+00:00",
                "username": "ondrej",
                "client_name": "Symfonium",
                "track_id": f"tr-skip-{idx}",
                "title": f"Skipped Study {idx}",
                "artist": "Passerby",
                "album": "Sketches",
                "is_transcoding": True,
                "duration_sec": 9,
                "outcome": "short_play",
                "source_id": "srv-prague",
                "source_name": "Prague HiFi",
            },
            db_path=db_path,
        )


@pytest.mark.asyncio
async def test_dashboard_exposes_catalog_breadth_completion_and_client_hourly_handoff(
    tmp_path, monkeypatch
):
    db_path = str(tmp_path / "cross_dashboard.db")
    monkeypatch.setattr("src.config.DATABASE_PATH", db_path)
    await _seed_cross_dimensional_library(db_path)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/stats/dashboard?days=0&timezone=UTC")
        assert res.status_code == 200
        body = res.json()

    summary = body["summary"]
    # 11 counted plays across 7 unique tracks, 3 unique artists, 3 unique albums
    assert summary["total_plays"] == 11
    assert summary["unique_tracks"] == 7
    assert summary["unique_artists"] == 3
    assert summary["unique_albums"] == 3
    assert summary["short_play_count"] == 2
    # 11 counted / (11 counted + 2 short_plays) = 84.6%
    assert summary["completion_rate_pct"] == pytest.approx(84.6, abs=0.2)
    # 6 direct plays out of 11 total = 54.5%
    assert summary["direct_play_pct"] == pytest.approx(54.5, abs=0.2)
    assert summary["top5_artist_share_pct"] == pytest.approx(100.0, abs=0.1)

    # Top Artists include unique_tracks breadth so 1-track repeat obsessions (Smetana: 5 plays, 1 track)
    # are visibly distinguishable from deep-catalog artists (Dvorak: 4 plays, 4 tracks)!
    artists_by_name = {row["artist"]: row for row in body["top_artists"]}
    assert artists_by_name["Bedřich Smetana"]["count"] == 5
    assert artists_by_name["Bedřich Smetana"]["unique_tracks"] == 1
    assert artists_by_name["Antonín Dvořák"]["count"] == 4
    assert artists_by_name["Antonín Dvořák"]["unique_tracks"] == 4

    # 24-hour Client x Hour handoff breakdown exposes which client owns which hours!
    client_hourly = body["client_hourly"]
    assert isinstance(client_hourly["series"], list) and len(client_hourly["series"]) >= 3
    by_client = {item["client_name"]: item["hourly"] for item in client_hourly["series"]}
    assert by_client["Symfonium"][7] + by_client["Symfonium"][8] == 5
    assert by_client["Navidrome Web"][14] == 2
    assert by_client["Feishin"][21] == 4


@pytest.mark.asyncio
async def test_relations_exposes_taste_footprint_scatter_and_entity_client_matrix(
    tmp_path, monkeypatch
):
    db_path = str(tmp_path / "cross_relations.db")
    monkeypatch.setattr("src.config.DATABASE_PATH", db_path)
    await _seed_cross_dimensional_library(db_path)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/stats/relations?days=0&timezone=UTC&dimension=artist")
        assert res.status_code == 200
        payload = res.json()

    # 1. Taste Footprint scatter quadrant data: Breadth (unique_tracks) vs Volume & Replay Intensity
    scatter_by_label = {item["label"]: item for item in payload["scatter"]}
    assert scatter_by_label["Bedřich Smetana"]["unique_tracks"] == 1
    assert scatter_by_label["Bedřich Smetana"]["play_count"] == 5
    assert scatter_by_label["Bedřich Smetana"]["replay_intensity"] == pytest.approx(5.0)
    assert scatter_by_label["Bedřich Smetana"]["dominant_daypart"] == "morning"

    assert scatter_by_label["Antonín Dvořák"]["unique_tracks"] == 4
    assert scatter_by_label["Antonín Dvořák"]["play_count"] == 4
    assert scatter_by_label["Antonín Dvořák"]["replay_intensity"] == pytest.approx(1.0)
    assert scatter_by_label["Antonín Dvořák"]["dominant_daypart"] == "evening"

    # 2. Entity x Client cross-tabulation matrix: reveals Smetana -> Symfonium, Dvorak -> Feishin!
    client_matrix = payload["client_matrix"]
    columns = client_matrix["clients"]
    assert "Symfonium" in columns and "Feishin" in columns and "Navidrome Web" in columns
    rows_by_label = {row["label"]: row for row in client_matrix["rows"]}
    smetana_points = {pt["client_name"]: pt["play_count"] for pt in rows_by_label["Bedřich Smetana"]["points"]}
    dvorak_points = {pt["client_name"]: pt["play_count"] for pt in rows_by_label["Antonín Dvořák"]["points"]}
    assert smetana_points["Symfonium"] == 5
    assert smetana_points.get("Feishin", 0) == 0
    assert dvorak_points["Feishin"] == 4
    assert dvorak_points.get("Symfonium", 0) == 0


@pytest.mark.asyncio
async def test_review_exposes_calendar_tapestry_circadian_matrix_monthly_leaders_and_signature(
    tmp_path, monkeypatch
):
    db_path = str(tmp_path / "cross_review.db")
    monkeypatch.setattr("src.config.DATABASE_PATH", db_path)
    await _seed_cross_dimensional_library(db_path)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/stats/review?year=2026&timezone=UTC")
        assert res.status_code == 200
        review = res.json()

    # Keep backwards-compatible daily == [] for year mode, while exposing calendar_daily!
    assert review["daily"] == []
    assert sum(item["count"] for item in review["calendar_daily"]) == 11
    assert any(item["date"] == "2026-02-14" and item["count"] == 4 for item in review["calendar_daily"])

    # Unified 7x24 circadian matrix (weekday 0..6 x hour 0..23)
    assert sum(cell["count"] for cell in review["weekday_hourly"]) == 11
    sat_21 = next(
        cell for cell in review["weekday_hourly"] if cell["weekday"] == 5 and cell["hour"] == 21
    )
    assert sat_21["count"] == 4

    # Monthly crowned artists: February crowned by Antonin Dvorak (4 of 7 plays), May by Smetana (4 of 4 plays)
    leaders = {item["month"]: item for item in review["monthly_leaders"]}
    assert leaders["2026-02"]["artist"] == "Antonín Dvořák"
    assert leaders["2026-02"]["count"] == 4
    assert leaders["2026-05"]["artist"] == "Bedřich Smetana"
    assert leaders["2026-05"]["count"] == 4
    assert leaders["2026-05"]["share_pct"] == pytest.approx(100.0)

    # Listening signature cross-insights
    sig = review["signature"]
    assert sig["unique_artists"] == 3
    assert sig["unique_albums"] == 3
    assert sig["album_session_runs"] >= 1  # Dvorak's 4 consecutive "From the New World" plays on Feb 14!
    assert sig["completion_rate_pct"] == pytest.approx(84.6, abs=0.2)
    assert sig["peak_window"]["weekday"] == 5
    assert sig["peak_window"]["hour"] == 21
    assert sig["peak_window"]["count"] == 4
