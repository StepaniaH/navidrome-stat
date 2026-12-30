"""Statistics API endpoints."""

import hashlib
import logging
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from src import config
from src.auth import current_access_context, enforce_stats_scope
from src.collection_status import collection_status
from src.collectors import active_now_playing
from src.coverart import cover_art_service
from src.database import (
    get_daily_stats,
    get_hourly_stats,
    get_playback_history,
    get_player_stats,
    get_server_stats,
    get_short_play_stats,
    get_source_stats,
    get_summary,
    get_top_albums,
    get_top_artists,
    get_top_tracks,
    get_transcoding_stats,
    get_weekday_hour_stats,
    list_usernames,
    resolve_timezone,
)
from src.listening_history import decode_cursor, get_listening_history
from src.schema import LEGACY_SOURCE_ID
from src.schemas import (
    DAILY_DAYS_DEFAULT,
    DAILY_DAYS_MAX,
    HISTORY_LIMIT_DEFAULT,
    HISTORY_LIMIT_MAX,
    HISTORY_LIMIT_MIN,
    RANKING_METRIC_DEFAULT,
    RANKING_METRIC_VALIDATION_ERROR,
    RANKING_METRICS,
    STATS_DAYS_ALL,
    STATS_DAYS_DEFAULT,
    STATS_DAYS_MAX,
    STATS_DAYS_MIN,
    TIMEZONE_DEFAULT,
    TIMEZONE_VALIDATION_ERROR,
    TOP_LIMIT_DEFAULT,
    TOP_LIMIT_MAX,
    TOP_LIMIT_MIN,
    ClientDetailRequest,
    CollectionStatus,
    DailyStat,
    DashboardSnapshot,
    DataRelationsResponse,
    EntityDetailResponse,
    HistoryItem,
    HourlyStat,
    ListeningHistoryPage,
    NowPlayingItem,
    PlayerStat,
    ReviewResponse,
    ServerStat,
    ShortPlayStats,
    SourceStat,
    SummaryStat,
    TopAlbumItem,
    TopArtistItem,
    TopTrackItem,
    TranscodingStat,
    UsersResponse,
    WeekdayHourStat,
)
from src.sqlite import connect_db
from src.stats_query_entities import EntityIdentity
from src.stats_query_relations import RelationDimension
from src.stats_scope import StatsScope
from src.stats_service import stats_service

logger = logging.getLogger(__name__)
router = APIRouter()


async def _query_stats(fetch):
    try:
        return await fetch()
    except Exception:
        logger.error("Database query failed")
        raise HTTPException(status_code=503, detail="Stats temporarily unavailable")


def _validate_stats_days(days: int) -> int:
    """Accept all history or a supported finite statistics window."""
    if days == STATS_DAYS_ALL:
        return STATS_DAYS_ALL
    if STATS_DAYS_MIN <= days <= STATS_DAYS_MAX:
        return days
    raise HTTPException(
        status_code=422,
        detail=f"days must be {STATS_DAYS_ALL} (all history) or between "
        f"{STATS_DAYS_MIN} and {STATS_DAYS_MAX}",
    )


def _validate_stats_timezone(timezone_name: str) -> str:
    """Validate an IANA timezone name."""
    try:
        resolve_timezone(timezone_name)
    except ValueError:
        raise HTTPException(status_code=422, detail=TIMEZONE_VALIDATION_ERROR)
    return timezone_name


def _validate_ranking_metric(metric: str) -> str:
    """Validate a ranking metric shared by artist and album endpoints."""
    if metric not in RANKING_METRICS:
        raise HTTPException(status_code=422, detail=RANKING_METRIC_VALIDATION_ERROR)
    return metric


def _validate_custom_date_range(
    start_date: date | None,
    end_date: date | None,
) -> tuple[date | None, date | None]:
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status_code=422,
            detail="start_date and end_date must be provided together",
        )
    if start_date is not None and end_date is not None:
        if start_date > end_date:
            raise HTTPException(
                status_code=422,
                detail="start_date must not be after end_date",
            )
        if (end_date - start_date).days + 1 > 366:
            raise HTTPException(
                status_code=422,
                detail="custom date range must not exceed 366 days",
            )
    return start_date, end_date


def _source_kwargs(source_id: str | None) -> dict:
    return {"source_id": source_id} if source_id else {}


def _user_kwargs(username: str | None) -> dict:
    return {"username": username} if username else {}


def _date_range_kwargs(
    start_date: date | None,
    end_date: date | None,
) -> dict:
    if start_date is None or end_date is None:
        return {}
    return {"start_date": start_date, "end_date": end_date}


@router.get("/api/stats/users", response_model=UsersResponse)
async def api_stat_users(
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return usernames present in listening history for filtering."""
    async def fetch() -> UsersResponse:
        users = await list_usernames(source_id=source_id)
        access = current_access_context()
        if access.level == "viewer" and access.username is not None:
            users = [name for name in users if name == access.username]
        return UsersResponse(users=users)

    return await _query_stats(fetch)


def _cover_art_response(
    request: Request,
    data: bytes,
    content_type: str,
) -> Response:
    etag = f'"{hashlib.sha256(data).hexdigest()[:32]}"'
    headers = {
        "Cache-Control": "private, max-age=86400",
        "ETag": etag,
    }
    if_none_match = request.headers.get("if-none-match")
    if if_none_match:
        candidates = [part.strip() for part in if_none_match.split(",")]
        if "*" in candidates or etag in candidates or f"W/{etag}" in candidates:
            return Response(status_code=304, headers=headers)
    return Response(content=data, media_type=content_type, headers=headers)


async def _viewer_album_permitted(
    source_id: str,
    album: str,
    username: str,
    artist: str | None = None,
) -> bool:
    album_folded = album.strip().casefold()
    artist_clean = artist.strip() if isinstance(artist, str) and artist.strip() else None
    artist_folded = artist_clean.casefold() if artist_clean is not None else None
    for session in active_now_playing():
        if (
            (session.get("source_id") or LEGACY_SOURCE_ID) == source_id
            and session.get("username") == username
            and isinstance(session.get("album"), str)
            and session["album"].strip().casefold() == album_folded
            and (
                artist_folded is None
                or (
                    isinstance(session.get("artist"), str)
                    and session["artist"].strip().casefold() == artist_folded
                )
            )
        ):
            return True
    async with connect_db(config.DATABASE_PATH) as db:
        async with db.execute(
            "SELECT 1 FROM play_history "
            "WHERE COALESCE(source_id, ?) = ? AND album = ? "
            "AND (? IS NULL OR artist = ?) AND username = ? "
            "LIMIT 1",
            (LEGACY_SOURCE_ID, source_id, album.strip(), artist_clean, artist_clean, username),
        ) as cursor:
            return await cursor.fetchone() is not None


@router.get("/api/coverart")
async def api_cover_art(
    request: Request,
    source_id: str = Query(min_length=1, max_length=128),
    id: str = Query(min_length=1, max_length=128),
    size: int = Query(default=300, ge=32, le=600),
    album: str | None = Query(default=None, max_length=512),
    artist: str | None = Query(default=None, max_length=512),
):
    """Proxy one cover art image from the owning Navidrome server."""
    access = current_access_context()
    if access.level == "viewer" and access.username is not None:
        try:
            users = await list_usernames(source_id=source_id)
        except Exception as exc:
            logger.error("Cover art authorization query failed")
            raise HTTPException(
                status_code=503,
                detail="Stats temporarily unavailable",
            ) from exc
        in_live = any(
            (s.get("source_id") or LEGACY_SOURCE_ID) == source_id
            and s.get("username") == access.username
            for s in active_now_playing()
        )
        if access.username not in users and not in_live:
            raise HTTPException(status_code=403, detail="Forbidden")
    result = await cover_art_service.load(source_id, id, size)
    if result is None and album and album.strip():
        album_clean = album.strip()
        artist_clean = artist.strip() if artist and artist.strip() else None
        if access.level == "viewer" and access.username is not None:
            permitted = await _query_stats(
                lambda: _viewer_album_permitted(
                    source_id, album_clean, access.username, artist=artist_clean
                )
            )
            if not permitted:
                raise HTTPException(status_code=404, detail="Cover art not available")
        result = await cover_art_service.load_album(source_id, album_clean, artist_clean, size)
    if result is None:
        raise HTTPException(status_code=404, detail="Cover art not available")
    data, content_type = result
    return _cover_art_response(request, data, content_type)


@router.get("/api/stats/album-cover")
async def api_album_cover(
    request: Request,
    source_id: str = Query(min_length=1, max_length=128),
    album: str = Query(min_length=1, max_length=1024),
    artist: str | None = Query(default=None, max_length=1024),
    username: str | None = Query(default=None, max_length=128),
    size: int = Query(default=300, ge=32, le=600),
):
    """Resolve a legacy album cover outside the statistics response path."""
    async def permitted():
        async with connect_db(config.DATABASE_PATH) as db:
            async with db.execute(
                "SELECT 1 FROM play_history WHERE COALESCE(source_id, 'legacy') = ? "
                "AND album = ? AND (? IS NULL OR artist = ?) "
                "AND (? IS NULL OR username = ?) LIMIT 1",
                (source_id, album, artist, artist, username, username),
            ) as cursor:
                return await cursor.fetchone() is not None
    if not await _query_stats(permitted):
        raise HTTPException(status_code=404, detail="Cover art not available")
    result = await cover_art_service.load_album(source_id, album, artist, size)
    if result is None:
        raise HTTPException(status_code=404, detail="Cover art not available")
    data, content_type = result
    return _cover_art_response(request, data, content_type)


@router.get("/api/stats/collection-status", response_model=CollectionStatus)
async def api_collection_status(
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
):
    return await _query_stats(lambda: collection_status(source_id))


@router.get("/api/stats/listens", response_model=ListeningHistoryPage)
async def api_listening_history(
    days: int = Query(default=STATS_DAYS_DEFAULT, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    search: str = Query(default="", max_length=256),
    cursor: str | None = Query(default=None, min_length=1, max_length=128),
    limit: int = Query(default=50, ge=1, le=100),
):
    try:
        scope = StatsScope.create(days=days, timezone_name=timezone, source_id=source_id,
                                  username=username, start_date=start_date, end_date=end_date)
        decode_cursor(cursor)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _query_stats(lambda: get_listening_history(
        scope, search=search, cursor=cursor, limit=limit,
    ))


@router.get("/api/stats/dashboard", response_model=DashboardSnapshot)
async def api_dashboard_snapshot(
    days: int = Query(default=STATS_DAYS_DEFAULT, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    artist_mode: Literal["combined", "separate"] = Query(default="combined"),
):
    """Return one cached historical payload; now-playing remains real-time."""
    try:
        scope = StatsScope.create(
            days=days,
            timezone_name=timezone,
            metric=metric,
            source_id=source_id,
            start_date=start_date,
            end_date=end_date,
            username=username,
            artist_mode=artist_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _query_stats(lambda: stats_service.dashboard(scope))


@router.get("/api/stats/summary", response_model=SummaryStat, deprecated=True)
async def api_summary_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return aggregate listening totals and period comparisons."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_summary(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/players", response_model=list[PlayerStat], deprecated=True)
async def api_player_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Endpoint for player usage distribution over the selected window."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_player_stats(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/transcoding", response_model=list[TranscodingStat], deprecated=True)
async def api_transcoding_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Endpoint for transcoding ratio over the selected window."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_transcoding_stats(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/short-plays", response_model=ShortPlayStats)
async def api_short_play_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
):
    """Return short-play rate; it does not claim intentional skips."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    start_date, end_date = _validate_custom_date_range(start_date, end_date)
    return await _query_stats(
        lambda: get_short_play_stats(
            days=window,
            timezone_name=tz,
            **_date_range_kwargs(start_date, end_date),
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/sources", response_model=list[SourceStat], deprecated=True)
async def api_source_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return formal play counts grouped by provenance source."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_source_stats(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/servers", response_model=list[ServerStat], deprecated=True)
async def api_server_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return formal play totals grouped by configured server identity."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_server_stats(
            days=window,
            timezone_name=tz,
            source_id=source_id,
            username=username,
        )
    )


@router.get("/api/stats/hourly", response_model=list[HourlyStat], deprecated=True)
async def api_hourly_stats(
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return play counts grouped by local hour."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_hourly_stats(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/heatmap", response_model=list[WeekdayHourStat], deprecated=True)
async def api_weekday_hour_stats(
    days: int = Query(default=STATS_DAYS_DEFAULT, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return a zero-filled 7-by-24 local-time listening heatmap."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_weekday_hour_stats(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/daily", response_model=list[DailyStat], deprecated=True)
async def api_daily_stats(
    days: int = Query(
        default=DAILY_DAYS_DEFAULT,
        ge=0,
        le=DAILY_DAYS_MAX,
    ),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return zero-filled play counts grouped by local calendar day."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_daily_stats(
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/top-artists", response_model=list[TopArtistItem], deprecated=True)
async def api_top_artists(
    limit: int = Query(
        default=TOP_LIMIT_DEFAULT,
        ge=TOP_LIMIT_MIN,
        le=TOP_LIMIT_MAX,
    ),
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    artist_mode: Literal["combined", "separate"] = Query(default="combined"),
):
    """Return top artists ranked by plays or listening time."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    m = _validate_ranking_metric(metric)
    return await _query_stats(
        lambda: get_top_artists(
            artist_mode=artist_mode,
            limit=limit,
            days=window,
            timezone_name=tz,
            metric=m,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/top-albums", response_model=list[TopAlbumItem], deprecated=True)
async def api_top_albums(
    limit: int = Query(
        default=TOP_LIMIT_DEFAULT,
        ge=TOP_LIMIT_MIN,
        le=TOP_LIMIT_MAX,
    ),
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return top albums ranked by plays or listening time."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    m = _validate_ranking_metric(metric)
    return await _query_stats(
        lambda: get_top_albums(
            limit=limit,
            days=window,
            timezone_name=tz,
            metric=m,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/top-tracks", response_model=list[TopTrackItem], deprecated=True)
async def api_top_tracks(
    limit: int = Query(
        default=TOP_LIMIT_DEFAULT,
        ge=TOP_LIMIT_MIN,
        le=TOP_LIMIT_MAX,
    ),
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Return top tracks ranked by plays or listening time."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    m = _validate_ranking_metric(metric)
    return await _query_stats(
        lambda: get_top_tracks(
            limit=limit,
            days=window,
            timezone_name=tz,
            metric=m,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/entity-detail", response_model=EntityDetailResponse)
async def api_entity_detail(
    entity_type: Literal["artist", "album", "track"] = Query(),
    name: str = Query(min_length=1, max_length=512),
    entity_id: str | None = Query(default=None, min_length=1, max_length=128),
    entity_source_id: str | None = Query(
        default=None,
        min_length=1,
        max_length=128,
    ),
    artist: str | None = Query(default=None, min_length=1, max_length=512),
    album: str | None = Query(default=None, max_length=1024),
    days: int = Query(default=STATS_DAYS_DEFAULT, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    artist_mode: Literal["combined", "separate"] = Query(default="combined"),
):
    """Return a scoped artist or album drill-down payload."""
    try:
        scope = StatsScope.create(
            days=days,
            timezone_name=timezone,
            metric=metric,
            source_id=source_id,
            start_date=start_date,
            end_date=end_date,
            username=username,
            artist_mode=artist_mode,
        )
        identity = EntityIdentity.create(
            entity_type=entity_type,
            name=name,
            entity_id=entity_id,
            source_id=entity_source_id,
            artist=artist,
            album=album,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _query_stats(lambda: stats_service.entity_detail(scope, identity))


@router.post("/api/stats/client-detail", response_model=EntityDetailResponse)
async def api_client_detail(payload: ClientDetailRequest):
    """Return client drill-down data without placing its name in the URL."""
    try:
        source_id, username = enforce_stats_scope(payload.source_id, payload.username)
        scope = StatsScope.create(
            days=payload.days,
            timezone_name=payload.timezone,
            metric=payload.metric,
            source_id=source_id,
            start_date=payload.start_date,
            end_date=payload.end_date,
            username=username,
        )
        identity = EntityIdentity.create(entity_type="client", name=payload.name)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Forbidden") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _query_stats(lambda: stats_service.entity_detail(scope, identity))


@router.get("/api/stats/relations", response_model=DataRelationsResponse)
async def api_data_relations(
    dimension: RelationDimension = Query(),
    days: int = Query(default=STATS_DAYS_DEFAULT, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    artist_mode: Literal["combined", "separate"] = Query(default="combined"),
):
    """Return time, daypart, and prior-period values for one dimension."""
    try:
        scope = StatsScope.create(
            days=days,
            timezone_name=timezone,
            metric=metric,
            source_id=source_id,
            start_date=start_date,
            end_date=end_date,
            username=username,
            artist_mode=artist_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return await _query_stats(lambda: stats_service.data_relations(scope, dimension))


@router.get("/api/stats/now-playing", response_model=list[NowPlayingItem])
async def api_now_playing(
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Endpoint for currently active playback sessions (in-memory, no DB access)."""
    try:
        now = datetime.now(timezone.utc)
        items: list[NowPlayingItem] = []
        for session in active_now_playing():
            if source_id and session.get("source_id") != source_id:
                continue
            if username and session.get("username") != username:
                continue
            first_seen_at = session.get("first_seen_at")
            seconds_elapsed = 0
            if first_seen_at is not None:
                seconds_elapsed = int((now - first_seen_at).total_seconds())
                if seconds_elapsed < 0:
                    seconds_elapsed = 0
            items.append(
                NowPlayingItem(
                    username=session.get("username"),
                    title=session.get("title"),
                    artist=session.get("artist"),
                    album=session.get("album"),
                    client_name=session.get("client_name"),
                    seconds_elapsed=seconds_elapsed,
                    source_name=session.get("source_name"),
                    source_id=session.get("source_id"),
                    track_id=session.get("track_id"),
                )
            )
        return items
    except Exception:
        logger.error("Now playing query failed")
        raise HTTPException(status_code=503, detail="Stats temporarily unavailable")


@router.get("/api/stats/history", response_model=list[HistoryItem], deprecated=True)
async def api_playback_history(
    limit: int = Query(
        default=HISTORY_LIMIT_DEFAULT,
        ge=HISTORY_LIMIT_MIN,
        le=HISTORY_LIMIT_MAX,
    ),
    days: int = Query(default=STATS_DAYS_ALL, ge=0, le=STATS_DAYS_MAX),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
):
    """Endpoint for recent playback history over the selected window."""
    window = _validate_stats_days(days)
    tz = _validate_stats_timezone(timezone)
    return await _query_stats(
        lambda: get_playback_history(
            limit=limit,
            days=window,
            timezone_name=tz,
            **_source_kwargs(source_id),
            **_user_kwargs(username),
        )
    )


@router.get("/api/stats/review", response_model=ReviewResponse)
async def api_review(
    year: int | None = Query(default=None, ge=1970, le=2075),
    month: int | None = Query(default=None, ge=1, le=12),
    timezone: str = Query(default=TIMEZONE_DEFAULT),
    metric: str = Query(default=RANKING_METRIC_DEFAULT),
    source_id: str | None = Query(default=None, min_length=1, max_length=128),
    username: str | None = Query(default=None, min_length=1, max_length=128),
    artist_mode: Literal["combined", "separate"] = Query(default="combined"),
):
    """Return a calendar-year or calendar-month listening review."""
    tz = _validate_stats_timezone(timezone)
    m = _validate_ranking_metric(metric)
    return await _query_stats(
        lambda: stats_service.review(
            year=year,
            timezone_name=tz,
            source_id=source_id,
            username=username,
            artist_mode=artist_mode,
            month=month,
            metric=m,
        )
    )
