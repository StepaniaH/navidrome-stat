# Privacy

[简体中文](privacy.zh-CN.md) · [Documentation](README.md)

Navidrome Stat stores listening activity locally in SQLite to build a unified dashboard across your Navidrome servers, clients, and devices. This page documents what is stored, how credentials and sessions are protected, and what stays on the operator's side.

## Data stored

The SQLite database can contain:

- Navidrome usernames;
- track, artist, and album IDs alongside titles, artist names, structured artist lists, and album names;
- client names and transcoding status;
- playback timestamps and recorded listening duration;
- Navidrome server identifiers and display names;
- counted plays and below-threshold playback attempts;
- retention settings, internal session checkpoints, managed viewer token hashes (`SHA-256`) and previews, session generation counters, and stable record identifiers for idempotent imports.

Cover art fetched through the application is stored in a size-capped disk cache directory inside the data volume. It holds only artwork requested by the dashboard and can be cleared safely at any time; it is excluded from SQLite backups.

Combined together, playback history and metadata reflect personal listening habits and should be protected accordingly.

## Navidrome credentials

Credentials passed through `NAVIDROME_URL`, `NAVIDROME_USER`, and `NAVIDROME_PASS` stay in process environment and memory. Credentials saved via **Settings > Connections** (or `/api/source/config`) and any database-stored Supporter Key are encrypted at rest with AES-256-GCM using a per-installation key file (`secret.key`) generated beside the SQLite database. Back up `secret.key` together with the database if you want encrypted secrets to survive migration to a new host; restoring a database without `secret.key` keeps all listening history intact, and only requires re-entering saved server passwords and reactivating or clearing a database-stored Supporter Key.

Settings APIs return configured URLs and usernames to administrators but never return saved passwords. Connection tests and `/api/diagnostics` report stable error categories instead of raw upstream exception text, and `/api/diagnostics` omits URLs, usernames, passwords, source IDs, and playback metadata.

On Unraid, environment variables entered in Docker Manager (such as `STATS_API_TOKEN`) are stored in Unraid's saved container XML and Docker config; password masking hides input on screen only. Protect saved templates and flash backups as credentials.

Subsonic API calls pass authentication parameters (`u`, `t`, `s`) in query strings. Navidrome Stat never logs upstream request URLs, but reverse proxies and Navidrome itself may have access logs—configure them so authentication query parameters are not kept or shared.

## Authentication, viewer tokens, and sessions

- **`STATS_API_TOKEN`** grants full administrator access to all data, connections, backups, viewer token management, retention, export/import, deletion, OpenAPI, and protected metrics.
- **`STATS_READ_ONLY_TOKEN`** grants static read-only access to the dashboard, `/history`, `/review`, and related cover art, with optional backend-enforced `STATS_READ_ONLY_SOURCE_ID` and `STATS_READ_ONLY_USERNAME` scope.
- **Managed viewer tokens** (**Settings > Privacy > Read-only viewer tokens**, `/api/auth/viewer-tokens`): Once `STATS_API_TOKEN` is configured, administrators can create multiple labeled read-only tokens (`nsv_…`), each optionally scoped to a server ID and/or username. The full secret is displayed once on creation; only a SHA-256 hash and a masked preview are stored in SQLite. Revoking a token immediately invalidates any active sessions issued from it.
- **Expiring, revocable `v2` session cookies & CSRF protection**: Browser logins set an `HttpOnly`, `SameSite=Lax` signed `v2` session cookie valid for 30 days (mark `SESSION_COOKIE_SECURE=true` behind HTTPS). Cookies include a database-backed `session_generation` counter so `POST /api/auth/sessions/revoke` invalidates all active browser sessions immediately. Cookie-authenticated state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) also check `Origin` and `Sec-Fetch-Site` headers to block cross-site request forgery; `Authorization: Bearer` requests are unaffected.
- **Token separation**: Administrator, static viewer, and ListenBrainz ingestion tokens must all use distinct values; startup aborts if any two match.
- **Anonymous mode**: If no admin token, static viewer token, or managed viewer token exists, all dashboard and administrative endpoints are open without login. Use anonymous mode only on a trusted private network.

## Retention, backups, and per-user data controls

Listening records are retained indefinitely by default. Saving a finite policy of **1–3,650 days** (up to 10 years, with presets for 90 days, 1 year, 2 years, and 3 years) authorizes automatic cleanup at startup and during background maintenance. The settings UI previews affected records before saving, and **Apply now** binds to the previewed policy so concurrent policy changes abort safely (`409`). Cleanup deletes rows without running `VACUUM`; SQLite reuses freed pages internally without shrinking the file automatically.

**Online hot backups** (**Settings > Privacy > Online backup** / `GET /api/privacy/backup?include_secret_key=false|true`) stream a consistent WAL-safe SQLite snapshot archive (`.tar.gz`) using SQLite's online backup API without stopping collection. By default, `secret.key` is omitted from the archive; check **Include encryption key (`secret.key`)** only when storing the archive in an appropriately protected location. See [operations](operations.md#backup-and-restore) for offline volume backup and restore verification steps.

**Per-user JSON export, import, and deletion**: Format v5 exports include stable record IDs, normalized SHA-256 fingerprints, duration-quality claims, and structured artist credits when available. Formats v1–v4 remain importable. Deleting a user discards active in-memory sessions (including ListenBrainz `playing_now` entries), suppresses queued writes, and records SHA-256-keyed history/deletion cutoffs (containing no cleartext username or track metadata) so backfills cannot resurrect deleted listens.

## ListenBrainz push ingestion

Setting `LISTENBRAINZ_INGEST_TOKEN` enables the ListenBrainz-compatible endpoints (`/1/validate-token`, `/1/submit-listens`), authenticated via `Authorization: Token` before reading the request body:

- **Multi-user or single-user mode**: When `LISTENBRAINZ_INGEST_USERNAME` is omitted, each listen's `user_name` field determines the stored username. When set, `LISTENBRAINZ_INGEST_USERNAME` assigns or overrides the username for all incoming listens.
- **Permanent listens (`single`, `import`)**: Store track metadata, timestamps, submitted `duration_ms` / `duration` (marked as reported duration when present), and artist lists from `additional_info.artist_names` (falling back to `track_metadata.mbid_mapping.artists`). Transcoding status remains unset. Exact retries are deduplicated by source, username, timestamp, recording, and release identity.
- **Ephemeral `playing_now`**: Updates are held strictly in a bounded in-memory TTL store to display live Now Playing status and are never written to `play_history`. Entries expire automatically or clear when the matching `single` listen arrives.

## Browser behavior and offline Share Card

- **Browser-local storage**: Language, theme mode/palette, custom theme colors, timezone, artist attribution mode (`navidrome-artist-mode`), daily-average mode (`navidrome-daily-average-mode`), Recent Plays columns, and reduced-motion preferences stay in `localStorage`. Theme JSON import/export happens locally in the browser without uploading files. System mode reads the browser's `prefers-color-scheme` media query.
- **Offline Listening Review Share Card**: The `1080×1350` PNG poster on `/review` is rendered 100% locally in the browser using HTML5 `<canvas>` with zero server uploads or third-party requests. By default, it hides your username, server ID, timezone, and host URL; an explicit opt-in checkbox adds only the username if you want it shown.
- **Zero telemetry and local assets**: All JavaScript, CSS, and charts are bundled locally with no public CDN requests or analytics. The published container disables Uvicorn access logs so filters, usernames, and shareable detail URLs are not written to container stdout. Client detail requests use `POST` bodies to keep client names out of URLs and browser history.

## Optional Supporter Key

Activating an optional offline Supporter Key (`NS1.…`) verifies its Ed25519 signature locally using `cryptography` (OpenSSL-backed) against embedded public keys with zero outbound network requests. Keys saved in **Settings > Supporter** are encrypted at rest in `schema_meta` with `secret.key`. `/api/about` exposes only a non-sensitive active/tier/date/display summary; masked previews (`key_preview`, `order_preview`) are restricted to administrator-only `/api/supporter*` endpoints, and raw keys are never returned or written to browser storage.

## Operator checklist

- Inform household or server users what playback activity is collected and how long it is kept.
- Configure `STATS_API_TOKEN` whenever the instance is reachable outside a trusted private network, and use scoped managed viewer tokens for shared displays or individual viewers.
- Protect `.env`, SQLite files, `secret.key`, Docker volumes, online backups, and JSON exports as sensitive data.
- Place an HTTPS reverse proxy in front of remote deployments and set `SESSION_COOKIE_SECURE=true`.
- Use synthetic or redacted data in issues, screenshots, and bug reports.
