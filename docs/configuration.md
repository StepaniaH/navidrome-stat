# Configuration reference

[简体中文](configuration.zh-CN.md) · [Documentation](README.md)

This page lists all runtime environment variables. With Docker Compose, pass optional variables explicitly under `environment:` or `env_file:` in `compose.yaml`; adding a line to an interpolation `.env` file alone does not forward it into the container.

| Variable | Default | Description |
| --- | --- | --- |
| `NAVIDROME_URL` | None | Fallback Navidrome base URL; used only while the saved server list is empty. |
| `NAVIDROME_USER` | None | Username for the fallback Subsonic connection. |
| `NAVIDROME_PASS` | None | Password for the fallback Subsonic connection. |
| `DATABASE_URL` | `.data/navidrome_stats.db` | SQLite file path for new local checkouts; an existing root-level `navidrome_stats.db` is still detected. Container deployments set `/data/navidrome_stats.db`. Only SQLite file paths are supported. |
| `PUID` | `1000` | POSIX user ID used by the container entrypoint to align `/data` ownership and drop privileges when started as `root`. Ignored when already started as a non-root user (such as `user: "1000:1000"`). |
| `PGID` | `1000` | POSIX group ID paired with `PUID` when the container starts as `root`. |
| `STATS_API_TOKEN` | Empty | Administrator token protecting dashboard data, administrative APIs, online backups, managed viewer tokens, and OpenAPI routes. |
| `STATS_READ_ONLY_TOKEN` | Empty | Static read-only viewer token for dashboard, `/history`, and `/review` views. Must differ from every other configured token. Additional scoped viewer tokens can be managed in **Settings > Privacy > Read-only viewer tokens**. |
| `STATS_READ_ONLY_SOURCE_ID` | Empty | Optional backend-enforced server scope for sessions authenticated with `STATS_READ_ONLY_TOKEN`. |
| `STATS_READ_ONLY_USERNAME` | Empty | Optional backend-enforced username scope for sessions authenticated with `STATS_READ_ONLY_TOKEN`. |
| `SESSION_COOKIE_SECURE` | `false` | Marks the 30-day `v2` login cookie `Secure`; enable when serving behind HTTPS. |
| `STATS_METRICS_AUTH` | `false` | Requires administrator authentication for `/metrics` when `true`. |
| `STATS_QUERY_BUDGET_MS` | `250` | Per-section dashboard query budget reported to `/metrics`, clamped to `10–60000` ms. |
| `COVER_ART_RESPONSE_MAX_BYTES` | `10485760` | Maximum upstream cover-art response accepted by the proxy, clamped to `65536–67108864` bytes. |
| `OPENAPI_ENABLED` | `true` | Set to `false` to disable `/docs`, `/redoc`, and `/openapi.json`. |
| `POLL_INTERVAL` | `10` | Navidrome polling interval in seconds, clamped to `5–300`. |
| `PLAY_THRESHOLD_SEC` | `30` | Active playback seconds required to count a play, clamped to `1–3600`. |
| `MAX_INFERRED_INTERVAL_SEC` | `30` | Largest gap between successful active polls counted as continuous listening (`1–3600` seconds; effective floor is `2 × POLL_INTERVAL`). Longer gaps add no duration and mark the saved duration as a lower bound. |
| `PAUSE_GRACE_SEC` | `30` | Seconds to hold a paused or temporarily absent session in memory before finalizing, clamped to `0–3600`. |
| `CHECKPOINT_INTERVAL_SEC` | `60` | Refresh interval for durable active-session checkpoints, clamped to `10–3600` seconds. |
| `SAVE_RETRY_ATTEMPTS` | `3` | SQLite write retry attempts when saving a session, clamped to `1–10`. |
| `MAX_POLL_BACKOFF_SEC` | `60` | Maximum backoff delay after repeated upstream poll failures, clamped to `1–3600` seconds. |
| `BACKFILL_INTERVAL_SEC` | `3600` | How often a configured smart-playlist backfill is re-checked, clamped to `300–86400` seconds. |
| `BACKFILL_CUTOFF_MARGIN_SEC` | `60` | Safety margin subtracted from live-poller coverage before importing pre-install plays, clamped to `0–3600` seconds. |
| `SONG_HISTORY_ENABLED` | `false` | Opt-in flag enabling startup capability probing and native history import for the experimental Navidrome PR #5650 `getSongHistory` endpoint. Disabled by default so standard Navidrome servers are not probed. |
| `SONG_HISTORY_PAGE_SIZE` | `200` | Page size requested per `getSongHistory` call when `SONG_HISTORY_ENABLED=true`, clamped to `1–500`. |
| `SONG_HISTORY_MAX_EVENTS_PER_RUN` | `5000` | Maximum `getSongHistory` events imported per run when `SONG_HISTORY_ENABLED=true`, clamped to `100–100000`. |
| `RETENTION_MAINTENANCE_SEC` | `86400` | Background automatic retention cleanup interval, clamped to `60–604800` seconds. |
| `LISTENBRAINZ_INGEST_TOKEN` | Empty | Enables the ListenBrainz-compatible receiver (`/1/submit-listens`, `/1/validate-token`). Must differ from administrator and viewer tokens. |
| `LISTENBRAINZ_INGEST_USERNAME` | Empty | Optional default/override username for ListenBrainz submissions. When omitted, the receiver reads per-listen `user_name` from each payload for multi-user ingestion; when set, all incoming listens are stored under this username. |
| `LISTENBRAINZ_INGEST_SOURCE_ID` | `listenbrainz` | Stable source identity used for ListenBrainz records and deduplication. |
| `LISTENBRAINZ_INGEST_SOURCE_NAME` | `ListenBrainz receiver` | Display name shown for ListenBrainz receiver records. |
| `STATS_SUPPORTER_KEY` | Empty | Optional offline Ed25519 Supporter Key (`NS1.…`) verified locally via `cryptography` with zero outbound requests. Can also be saved in **Settings > Supporter**. |
| `STATS_SUPPORTER_SHOW_HEADER` | `true` | Default visibility of the Gold Vinyl badge in the dashboard header and Listening Review seal before a preference is saved in SQLite. |

Environment variables are read at startup. The application refuses to start if `STATS_API_TOKEN`, `STATS_READ_ONLY_TOKEN`, and `LISTENBRAINZ_INGEST_TOKEN` share a value. Restart the container after modifying variables.
