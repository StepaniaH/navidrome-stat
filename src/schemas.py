from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.core_types import DurationQuality

HISTORY_LIMIT_DEFAULT = 10
HISTORY_LIMIT_MIN = 1
HISTORY_LIMIT_MAX = 100

TOP_LIMIT_DEFAULT = 10
TOP_LIMIT_MIN = 1
TOP_LIMIT_MAX = 50

DAILY_DAYS_DEFAULT = 30
DAILY_DAYS_MIN = 7
DAILY_DAYS_MAX = 90

# `days=0` selects all history; finite windows accept 7 through 90 days.
STATS_DAYS_ALL = 0
STATS_DAYS_MIN = 7
STATS_DAYS_MAX = 90
STATS_DAYS_DEFAULT = 30
STATS_DAYS_PRESETS = (7, 30, 90, 0)

# Timezones affect bucket boundaries and finite windows; timestamps remain UTC.
TIMEZONE_DEFAULT = "UTC"
TIMEZONE_VALIDATION_ERROR = "timezone must be a valid IANA timezone name"

# `value` mirrors the selected sort key so one frontend renderer handles both metrics.
RANKING_METRIC_PLAYS = "plays"
RANKING_METRIC_LISTEN_TIME = "listen_time"
RANKING_METRIC_DEFAULT = RANKING_METRIC_PLAYS
RANKING_METRICS = (RANKING_METRIC_PLAYS, RANKING_METRIC_LISTEN_TIME)
RANKING_METRIC_VALIDATION_ERROR = (
    "metric must be one of: plays, listen_time"
)

SUBSONIC_AUTH_ERROR_CODES = frozenset({40, 41, 42, 43, 44, 50})

ConnectionFailureCategory = Literal[
    "auth_failed",
    "tls_error",
    "timeout",
    "network_unreachable",
    "upstream_error",
    "invalid_response",
    "unknown",
]
ConnectionTestCategory = Literal["ok", "incomplete", ConnectionFailureCategory]
ConnectionDiagnosticCategory = Literal[
    "unconfigured",
    "disabled",
    "starting",
    "collector_degraded",
    "connected_no_plays",
    "ready",
    ConnectionFailureCategory,
]


class PlayerStat(BaseModel):
    client_name: Optional[str] = None
    count: int
    total_listen_sec: Optional[int] = None
    average_listen_sec: Optional[float] = None
    transcoded_count: Optional[int] = None
    transcoding_rate_pct: Optional[float] = None


class TranscodingStat(BaseModel):
    is_transcoding: Optional[int] = None
    count: int
    total_listen_sec: Optional[int] = None
    plays_pct: Optional[float] = None
    listen_sec_pct: Optional[float] = None


class SummaryStat(BaseModel):
    total_plays: int
    total_listen_sec: int
    unique_tracks: int
    client_count: int
    active_days: Optional[int] = None
    calendar_days: int = 0
    first_recorded_date: Optional[str] = None
    last_recorded_date: Optional[str] = None
    average_daily_plays: Optional[float] = None
    average_daily_listen_sec: Optional[float] = None
    average_active_daily_plays: float = 0.0
    average_active_daily_listen_sec: float = 0.0
    average_calendar_daily_plays: float = 0.0
    average_calendar_daily_listen_sec: float = 0.0
    previous_total_plays: Optional[int] = None
    previous_total_listen_sec: Optional[int] = None
    # Null when the previous value is zero or all history is selected.
    plays_change_pct: Optional[float] = None
    listen_change_pct: Optional[float] = None
    listen_change_reason: Literal[
        "available", "all_history", "no_previous_data", "incomplete_duration"
    ] = "all_history"
    window_days: Optional[int] = None
    duration_quality: DurationQuality = "unknown"
    duration_coverage_pct: float = 0.0
    duration_quality_counts: dict[DurationQuality, int] = Field(default_factory=dict)
    play_source_counts: dict[str, int] = Field(default_factory=dict)
    previous_duration_quality: Optional[DurationQuality] = None
    previous_duration_coverage_pct: Optional[float] = None
    unique_artists: int = 0
    unique_albums: int = 0
    short_play_count: int = 0
    completion_rate_pct: Optional[float] = None
    direct_play_pct: Optional[float] = None
    top5_artist_share_pct: Optional[float] = None


class HourlyStat(BaseModel):
    hour: int
    count: int


class DailyStat(BaseModel):
    date: str
    count: int


class WeekdayHourStat(BaseModel):
    # Python date.weekday(): Monday=0 through Sunday=6.
    weekday: int
    hour: int
    count: int


class ShortPlayStats(BaseModel):
    short_count: int
    counted_count: int
    attempt_count: int
    short_listen_sec: int
    short_play_rate_pct: float


class SourceStat(BaseModel):
    source: str
    count: int
    total_listen_sec: int


class TopArtistItem(BaseModel):
    artist: str
    count: int
    total_listen_sec: Optional[int] = None
    value: Optional[int] = None
    artist_id: Optional[str] = None
    cover_art_id: Optional[str] = None
    source_id: Optional[str] = None
    unique_tracks: Optional[int] = None


class TopAlbumItem(BaseModel):
    album: str
    artist: Optional[str] = None
    count: int
    total_listen_sec: Optional[int] = None
    value: Optional[int] = None
    album_id: Optional[str] = None
    cover_art_id: Optional[str] = None
    source_id: Optional[str] = None
    unique_tracks: Optional[int] = None


class TopTrackItem(BaseModel):
    track_id: Optional[str] = None
    title: str
    artist: Optional[str] = None
    artist_id: Optional[str] = None
    album: Optional[str] = None
    album_id: Optional[str] = None
    cover_art_id: Optional[str] = None
    source_id: Optional[str] = None
    source_name: Optional[str] = None
    count: int
    total_listen_sec: int = 0
    value: int = 0


class EntityTrendPoint(BaseModel):
    date: str
    play_count: int
    total_listen_sec: int
    duration_quality: DurationQuality = "reported"


class EntityTrackItem(BaseModel):
    track_id: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    play_count: int
    total_listen_sec: int
    duration_quality: DurationQuality = "reported"
    last_played_at: Optional[str] = None
    source_id: Optional[str] = None
    source_name: Optional[str] = None


class EntityRecentPlayItem(BaseModel):
    played_at: Optional[str] = None
    username: Optional[str] = None
    client_name: Optional[str] = None
    track_id: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    listen_duration_sec: Optional[int] = None
    duration_quality: DurationQuality = "reported"
    source_id: Optional[str] = None
    source_name: Optional[str] = None


class ListeningHistoryItem(EntityRecentPlayItem):
    album_id: Optional[str] = None
    source: Optional[str] = None


class ListeningHistoryPage(BaseModel):
    items: list[ListeningHistoryItem]
    next_cursor: Optional[str] = None


class CollectionStatus(BaseModel):
    status: Literal["live", "starting", "degraded", "receiver_enabled", "disabled", "unconfigured"]
    mixed_collection: bool = False


class EntityDetailResponse(BaseModel):
    entity_type: Literal["artist", "album", "client", "track"]
    name: str
    artist: Optional[str] = None
    album: Optional[str] = None
    album_id: Optional[str] = None
    entity_id: Optional[str] = None
    cover_art_id: Optional[str] = None
    entity_source_id: Optional[str] = None
    metric: Literal["plays", "listen_time"]
    total_plays: int
    total_listen_sec: int
    duration_quality: DurationQuality = "reported"
    unique_tracks: int
    average_listen_sec: float
    first_played_at: Optional[str] = None
    last_played_at: Optional[str] = None
    current_rank: Optional[int] = None
    previous_rank: Optional[int] = None
    rank_change: Optional[int] = None
    comparison_available: bool
    trend: list[EntityTrendPoint]
    top_tracks: list[EntityTrackItem]
    recent_plays: list[EntityRecentPlayItem]


class ClientDetailRequest(BaseModel):
    """Scoped client detail request kept out of URL query parameters."""

    name: str = Field(min_length=1, max_length=512)
    days: int = Field(default=STATS_DAYS_DEFAULT, ge=0, le=STATS_DAYS_MAX)
    timezone: str = TIMEZONE_DEFAULT
    metric: Literal["plays", "listen_time"] = RANKING_METRIC_DEFAULT
    source_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    username: Optional[str] = Field(default=None, min_length=1, max_length=128)
    start_date: Optional[date] = None
    end_date: Optional[date] = None


class RelationEntityBase(BaseModel):
    key: str
    label: str
    artist: Optional[str] = None
    entity_id: Optional[str] = None
    source_id: Optional[str] = None
    source_name: Optional[str] = None


class RelationTrendPoint(BaseModel):
    bucket: str
    play_count: int
    total_listen_sec: int


class RelationTrendSeries(RelationEntityBase):
    points: list[RelationTrendPoint]


class RelationDaypartPoint(BaseModel):
    daypart: Literal["night", "morning", "afternoon", "evening"]
    play_count: int
    total_listen_sec: int


class RelationMatrixRow(RelationEntityBase):
    points: list[RelationDaypartPoint]


class RelationComparisonItem(RelationEntityBase):
    current_play_count: int
    previous_play_count: int
    current_total_listen_sec: int
    previous_total_listen_sec: int


class RelationScatterItem(RelationEntityBase):
    play_count: int
    total_listen_sec: int
    unique_tracks: int = 0
    unique_albums: int = 0
    replay_intensity: float = 0.0
    dominant_daypart: Literal["night", "morning", "afternoon", "evening"] = "evening"


class RelationClientPoint(BaseModel):
    client_name: str
    play_count: int
    total_listen_sec: int


class RelationClientMatrixRow(RelationEntityBase):
    points: list[RelationClientPoint]


class RelationClientMatrix(BaseModel):
    mode: Literal["client", "pipeline"] = "client"
    clients: list[str] = Field(default_factory=list)
    rows: list[RelationClientMatrixRow] = Field(default_factory=list)


class DataRelationsResponse(BaseModel):
    dimension: Literal["artist", "album", "client"]
    metric: Literal["plays", "listen_time"]
    grain: Literal["day", "week", "month"]
    comparison_available: bool
    duration_coverage_pct: float
    reported_duration_pct: float
    trend: list[RelationTrendSeries]
    matrix: list[RelationMatrixRow]
    comparison: list[RelationComparisonItem]
    scatter: list[RelationScatterItem] = Field(default_factory=list)
    client_matrix: RelationClientMatrix = Field(default_factory=RelationClientMatrix)


class HistoryItem(BaseModel):
    username: Optional[str] = None
    track_id: Optional[str] = None
    album_id: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    play_count: int
    last_played_at: Optional[str] = None
    total_listen_sec: Optional[int] = None
    source_id: Optional[str] = None
    source_name: Optional[str] = None


class HealthLiveResponse(BaseModel):
    status: str


class ReadinessChecks(BaseModel):
    database: str
    polling_task: str
    upstream: str
    persistence: str


class ReadinessMetrics(BaseModel):
    poll_success_total: int
    poll_failure_total: int
    save_success_total: int
    save_failure_total: int
    active_sessions: int
    seconds_since_last_poll: Optional[int] = None
    last_upstream_error_code: Optional[int] = None
    collector_count: int = 0
    healthy_collector_count: int = 0
    degraded_collector_count: int = 0
    backfill_run_total: int = 0
    backfill_imported_total: int = 0
    backfill_error_total: int = 0


class ReadinessResponse(BaseModel):
    status: str
    checks: ReadinessChecks
    metrics: ReadinessMetrics


class LoginRequest(BaseModel):
    token: str = Field(min_length=1, max_length=4096)


class AuthStatusResponse(BaseModel):
    auth_required: bool
    access_level: Optional[Literal["admin", "viewer"]] = None
    source_id: Optional[str] = None
    username: Optional[str] = None


class ViewerTokenCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    source_id: Optional[str] = Field(default=None, max_length=128)
    username: Optional[str] = Field(default=None, max_length=128)


class ViewerTokenItem(BaseModel):
    id: str
    name: str
    token_preview: str
    source_id: Optional[str] = None
    username: Optional[str] = None
    created_at: str


class ViewerTokenCreatedResponse(ViewerTokenItem):
    token: str


class PrivacySettingsResponse(BaseModel):
    retention_days: Optional[int] = None
    permanent: bool = True


class PrivacySettingsUpdate(BaseModel):
    retention_days: Optional[int] = None


class RetentionPreviewResponse(BaseModel):
    records_to_delete: int
    history_records_to_delete: int = 0
    attempt_records_to_delete: int = 0
    retention_days: Optional[int] = None
    database_bytes: int
    total_records: int
    estimated_data_bytes: int
    bytes_to_delete: int = 0
    estimated_database_bytes_after: int


class StorageStatsResponse(BaseModel):
    database_bytes: int
    total_records: int
    history_records: int = 0
    attempt_records: int = 0
    estimated_data_bytes: int


class RetentionApplyResponse(BaseModel):
    deleted: int
    history_deleted: int = 0
    attempts_deleted: int = 0
    retention_days: Optional[int] = None


class RetentionApplyRequest(BaseModel):
    confirm: bool = False
    expected_retention_days: Optional[int]


class UserSummary(BaseModel):
    username: str
    record_count: int


class UserDeletePreviewResponse(BaseModel):
    records_to_delete: int


class UserDeleteResponse(BaseModel):
    deleted: int


class UserImportRequest(BaseModel):
    payload: dict
    merge: bool = True


class UserImportResponse(BaseModel):
    imported: int
    attempts_imported: int = 0
    inserted: int = 0
    skipped: int = 0
    conflicts: int = 0
    merge: bool


class ConfirmRequest(BaseModel):
    confirm: bool = False


class NowPlayingItem(BaseModel):
    username: Optional[str] = None
    title: Optional[str] = None
    artist: Optional[str] = None
    album: Optional[str] = None
    client_name: Optional[str] = None
    seconds_elapsed: int
    source_name: Optional[str] = None
    source_id: Optional[str] = None
    track_id: Optional[str] = None


class SourceConfigResponse(BaseModel):
    url: Optional[str] = None
    username: Optional[str] = None
    password_configured: bool = False


class SourceConfigUpdate(BaseModel):
    url: Optional[str] = Field(default=None, max_length=2048)
    username: Optional[str] = Field(default=None, max_length=255)
    password: Optional[str] = Field(default=None, max_length=4096)


class SourceTestRequest(BaseModel):
    url: Optional[str] = Field(default=None, max_length=2048)
    username: Optional[str] = Field(default=None, max_length=255)
    password: Optional[str] = Field(default=None, max_length=4096)


class SourceTestResponse(BaseModel):
    ok: bool
    message: str
    category: ConnectionTestCategory = "unknown"
    upstream_code: Optional[int] = None


class ServerResponse(BaseModel):
    id: str
    display_name: str
    url: str
    username: str
    password_configured: bool
    enabled: bool = True
    backfill_playlist_id: Optional[str] = None
    backfill_summary: Optional[dict] = None
    runtime_status: Optional[str] = None
    last_poll_ok: Optional[bool] = None
    seconds_since_last_poll: Optional[int] = None
    seconds_since_last_success: Optional[int] = None
    last_error_category: Optional[ConnectionFailureCategory] = None
    last_upstream_error_code: Optional[int] = None
    retry_in_seconds: Optional[int] = None
    song_history_ready: Optional[bool] = None


class ServerRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=255)
    url: str = Field(min_length=1, max_length=2048)
    username: str = Field(min_length=1, max_length=255)
    password: Optional[str] = Field(default=None, max_length=4096)
    enabled: bool = True
    backfill_playlist_id: Optional[str] = Field(default=None, max_length=64)


class ServerTestResponse(BaseModel):
    ok: bool
    message: str
    category: ConnectionTestCategory = "unknown"
    upstream_code: Optional[int] = None


class ArtistBackfillStatusResponse(BaseModel):
    source_id: str
    missing_track_count: int
    missing_history_rows: int
    missing_attempt_rows: int


class ArtistBackfillRequest(BaseModel):
    apply: bool = False
    limit: int = Field(default=100, ge=1, le=500)
    after_track_id: str = Field(default="", max_length=128)


class ArtistBackfillChange(BaseModel):
    track_id: str
    artists: list[dict[str, Optional[str]]]
    history_rows: int
    attempt_rows: int


class ArtistBackfillUpdated(BaseModel):
    history_rows: int = 0
    attempt_rows: int = 0


class ArtistBackfillRunResponse(BaseModel):
    mode: Literal["preview", "apply"]
    source_id: str
    tracks_checked: int
    tracks_resolved: int
    unresolved_tracks: int
    history_rows: int
    attempt_rows: int
    next_after_track_id: Optional[str] = None
    changes: list[ArtistBackfillChange]
    updated: Optional[ArtistBackfillUpdated] = None


class ConnectionDiagnosticsResponse(BaseModel):
    schema_version: int
    category: ConnectionDiagnosticCategory
    configured_connection_count: int
    enabled_connection_count: int
    history_record_count: int
    healthy_collector_count: int
    degraded_collector_count: int
    last_success_at: Optional[str] = None
    retry_in_seconds: Optional[int] = None


class ServerStat(BaseModel):
    source_id: str
    source_name: str
    count: int
    total_listen_sec: int


class ServerOption(BaseModel):
    id: str
    display_name: str


class UsersResponse(BaseModel):
    users: list[str]


class ClientHourlySeries(BaseModel):
    client_name: str
    is_other: bool = False
    total_plays: int = 0
    total_listen_sec: int = 0
    hourly: list[int] = Field(default_factory=lambda: [0] * 24)
    hourly_listen_sec: list[int] = Field(default_factory=lambda: [0] * 24)


class ClientHourlyBreakdown(BaseModel):
    series: list[ClientHourlySeries] = Field(default_factory=list)
    direct_hourly: list[int] = Field(default_factory=lambda: [0] * 24)
    transcoded_hourly: list[int] = Field(default_factory=lambda: [0] * 24)


class DashboardSnapshot(BaseModel):
    summary: SummaryStat
    players: list[PlayerStat]
    transcoding: list[TranscodingStat]
    hourly: list[HourlyStat]
    daily: list[DailyStat]
    heatmap: list[WeekdayHourStat]
    client_hourly: ClientHourlyBreakdown = Field(default_factory=ClientHourlyBreakdown)
    history: list[HistoryItem]
    servers: list[ServerStat]
    available_servers: list[ServerOption]
    top_artists: list[TopArtistItem]
    top_albums: list[TopAlbumItem]
    top_tracks: list[TopTrackItem] = Field(default_factory=list)


SupporterTier = Literal["personal", "patron"]
SupporterOrigin = Literal["db", "env", "none"]
SupporterStatus = Literal["active", "inactive", "invalid"]


class SupporterSummaryResponse(BaseModel):
    active: bool = False
    tier: Optional[SupporterTier] = None
    issued_at: Optional[str] = None
    show_in_header: bool = True


class SupporterDocumentResponse(BaseModel):
    active: bool = False
    status: SupporterStatus = "inactive"
    tier: Optional[SupporterTier] = None
    issued_at: Optional[str] = None
    key_preview: Optional[str] = None
    order_preview: Optional[str] = None
    origin: SupporterOrigin = "none"
    env_configured: bool = False
    can_edit: bool = True
    can_clear: bool = False
    show_in_header: bool = True


class SupporterEnvelopeResponse(BaseModel):
    supporter: SupporterDocumentResponse


class SupporterPreferencesUpdate(BaseModel):
    show_in_header: bool


class AboutResponse(BaseModel):
    name: str
    version: str
    schema_version: int
    features: list[str]
    license: str
    project_url: Optional[str] = None
    supporter: SupporterSummaryResponse = Field(default_factory=SupporterSummaryResponse)


class ReviewMonthBucket(BaseModel):
    month: str
    count: int
    total_listen_sec: int = 0


class ReviewDayBucket(BaseModel):
    date: str
    count: int
    total_listen_sec: int = 0


class ReviewHourBucket(BaseModel):
    hour: int
    count: int
    total_listen_sec: int = 0


class ReviewWeekdayBucket(BaseModel):
    weekday: int
    count: int
    total_listen_sec: int = 0


class ReviewTopItem(BaseModel):
    artist: Optional[str] = None
    album: Optional[str] = None
    artist_id: Optional[str] = None
    previous_count: Optional[int] = None
    previous_listen_sec: Optional[int] = None
    name: Optional[str] = None
    count: int
    total_listen_sec: Optional[int] = None
    value: Optional[int] = None
    source_id: Optional[str] = None
    album_id: Optional[str] = None
    cover_art_id: Optional[str] = None
    track_id: Optional[str] = None
    unique_tracks: Optional[int] = None


class ReviewWeekdayHourCell(BaseModel):
    weekday: int
    hour: int
    count: int
    total_listen_sec: int = 0


class ReviewMonthlyLeader(BaseModel):
    month: str
    artist: str
    artist_id: Optional[str] = None
    cover_art_id: Optional[str] = None
    source_id: Optional[str] = None
    count: int
    total_listen_sec: int = 0
    month_total_plays: int = 0
    month_total_listen_sec: int = 0
    share_pct: float = 0.0


class ReviewPeakWindow(BaseModel):
    weekday: int
    hour: int
    count: int
    total_listen_sec: int = 0


class ReviewSignature(BaseModel):
    unique_artists: int = 0
    unique_albums: int = 0
    top5_artist_share_pct: Optional[float] = None
    short_play_count: int = 0
    completion_rate_pct: Optional[float] = None
    direct_play_pct: Optional[float] = None
    album_session_runs: int = 0
    peak_window: Optional[ReviewPeakWindow] = None


class ReviewResponse(BaseModel):
    period: Literal["year", "month"] = "year"
    year: int
    month: Optional[int] = None
    metric: Literal["plays", "listen_time"] = "plays"
    available_years: list[int] = Field(default_factory=list)
    recorded_years: list[int] = Field(default_factory=list)
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    timezone: str = TIMEZONE_DEFAULT
    source_id: Optional[str] = None
    username: Optional[str] = None
    total_plays: int
    previous_total_plays: int = 0
    plays_change_pct: Optional[float] = None
    total_listen_sec: int
    duration_quality: DurationQuality = "unknown"
    duration_coverage_pct: float = 0.0
    duration_quality_counts: dict[DurationQuality, int] = Field(default_factory=dict)
    play_source_counts: dict[str, int] = Field(default_factory=dict)
    unique_tracks: int
    first_recorded_tracks: int = 0
    new_tracks: list[ReviewTopItem] = Field(default_factory=list)
    returning_albums: list[ReviewTopItem] = Field(default_factory=list)
    rising_artist: Optional[ReviewTopItem] = None
    active_days: int
    longest_streak_days: int
    first_played_at: Optional[str] = None
    last_played_at: Optional[str] = None
    biggest_month: Optional[str] = None
    monthly: list[ReviewMonthBucket]
    daily: list[ReviewDayBucket] = Field(default_factory=list)
    calendar_daily: list[ReviewDayBucket] = Field(default_factory=list)
    hourly: list[ReviewHourBucket]
    weekday: list[ReviewWeekdayBucket]
    weekday_hourly: list[ReviewWeekdayHourCell] = Field(default_factory=list)
    monthly_leaders: list[ReviewMonthlyLeader] = Field(default_factory=list)
    signature: ReviewSignature = Field(default_factory=ReviewSignature)
    top_artists: list[ReviewTopItem]
    top_albums: list[ReviewTopItem]
    top_tracks: list[ReviewTopItem]
