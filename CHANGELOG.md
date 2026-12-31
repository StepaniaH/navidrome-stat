# Changelog

All notable user-facing changes are documented in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.10.1] - 2026-12-31

### Fixed

- **Static asset cache revalidation across container upgrades**: HTML entry routes (`/`, `/history`, `/review`, `/settings`, `/docs`, `/redoc`) and `/static/*` assets (including on-demand ES module locale bundles) now emit `Cache-Control: no-cache` alongside `ETag` revalidation (`304 Not Modified`), preventing browsers and caching proxies from mixing pre-upgrade stylesheets, scripts, or locale catalogs with upgraded HTML.
- **DOM translation fallback resilience**: When a cached or partial locale catalog lacks a newly added `data-i18n` or `data-i18n-attr` key, `translate()` now preserves non-empty authored HTML fallback copy instead of overwriting labels with raw dotted key identifiers.
- **Upgrade cache troubleshooting documentation**: Added bilingual browser hard-refresh and reverse-proxy `/static/*` cache purge guidance to `docs/operations.md` and `docs/operations.zh-CN.md`.

## [0.10.0] - 2026-12-31

### Added

- **Cross-dimensional analytics & dashboard UI redesign**:
  - Replaced separate KPI boxes and twin pie charts on `/` with a unified 4-column summary strip (including catalog breadth, play completion rate, direct-play share, and Top-5 artist concentration), featured `#1` sleeve rows with artist/album track breadth, a compact `Clients & Signal Path` breakdown, and a multi-client **24-Hour Device Handoff** stacked area chart.
  - Upgraded **Cross analysis** into a 2×2 grid featuring **Taste footprint** (catalog breadth vs depth scatter), **Listening stream** (stacked area chart over time), **Cross-pivot matrix** (inline `× Time of day` vs `× Client`/`× Signal` toggle), and **Period trajectory** (previous → current period comparison).
  - Upgraded `/review` with a **Listening signature** strip (Top-5 share, album immersion runs of 3+ consecutive album plays, completion rate, peak listening hour), **Daily listening calendar** heatmap, monthly/daily trend line with **Top artist by month** cards, and a unified **7 × 24** weekday-by-hour heatmap (retiring redundant 1D hourly/weekday bar charts).
  - Redesigned the offline `1080×1350` PNG Share Card with eager cover preloading, top album cover art & peeking vinyl disc, split Side A / Side B artist and track lists with track breadth, a `7 × 24` activity heatmap, and Listening Signature specs (including peak day on monthly cards).
- **Top Tracks and Music-First dashboard**: `Top Tracks` joins `Top Artists` and `Top Albums` directly beneath the overview ledger, with artist subtitles on album and track rows and shared play-count / listening-time sorting.
- **Track detail drawer with pivots**: Selecting a track from `Top Tracks`, Recent Plays, or `/history` opens a scoped detail drawer with totals, rank change, listening trend, and recent plays, plus direct links to pivot into the track's artist or album detail view.
- **Listening Review rollover, filters, metric toggle, and offline Share Card**: `/review` adds a labeled header Review action across pages, implicit latest-recorded-year rollover on year boundaries (with an early-year prior-year shortcut and actionable empty states), header server and user filters (including viewer-accessible server display names), a persistent `Plays` / `Listening time` toggle across charts and top lists, dynamic `available_years` / `recorded_years` derived from recorded history, and an offline `1080×1350` HTML5 `<canvas>` PNG Share Card that adapts to the active theme and hides username, server ID, timezone, and host URL by default (with an opt-in checkbox for username only).
- **Zero-downtime online hot backup**: Download a consistent WAL-safe `.tar.gz` SQLite snapshot archive (optionally including `secret.key`) from **Settings > Privacy > Online backup** or `GET /api/privacy/backup` without stopping collection.
- **Online Web artist backfill**: Preview and fill missing structured artist credits per server directly from **Settings > Connections > Backfill artists** (`GET`/`POST /api/servers/{id}/artist-backfill`, automatically paginating via `next_after_track_id` and reporting unresolved tracks accurately) without restarting the service, alongside the existing CLI tool.
- **Managed scoped viewer tokens**: Create, list, and revoke SHA-256-hashed read-only viewer tokens (`nsv_…`) with optional server and/or username scope from **Settings > Privacy > Read-only viewer tokens** (`GET`/`POST /api/auth/viewer-tokens` and `DELETE /api/auth/viewer-tokens/{token_id}`, requires `STATS_API_TOKEN`).
- **Multi-user ListenBrainz ingestion and live `playing_now`**: Omitting `LISTENBRAINZ_INGEST_USERNAME` reads per-listen `user_name` from incoming payloads; `playing_now` updates appear in live Now Playing via an in-memory TTL store without persisting to `play_history`; submitted `duration_ms` / `duration` values store reported duration, and `mbid_mapping.artists` acts as a fallback when `artist_names` is absent.
- **GHCR dual-publishing, `PUID`/`PGID`, and built-in `HEALTHCHECK`**: Container releases now publish to both Docker Hub (`stepaniah/navidrome-statistic`) and GitHub Container Registry (`ghcr.io/stepaniah/navidrome-stat`), include a built-in Docker `HEALTHCHECK`, and support optional `PUID`/`PGID` privilege dropping when started as root.
- **Full bilingual user guides**: Added Simplified Chinese guides for artist attribution, data relations, and privacy so every user guide has English and Simplified Chinese parity.

### Changed

- **All-timezone 15-minute SQL aggregation engine**: Hourly, daily, weekday×hour, Listening Review, and cross-analysis queries now aggregate directly in SQLite across all IANA timezones (including half-hour/quarter-hour offsets and DST transitions) instead of scanning non-UTC rows into Python, backed by composite schema v15 indexes.
- **10-year finite retention range**: Automatic retention policies now accept `1–3,650` days (up from `1–360`) with quick presets for 90 days, 1 year, 2 years, and 3 years.
- **Opt-in experimental `getSongHistory` probing**: Startup capability probing for Navidrome PR #5650 is now gated behind `SONG_HISTORY_ENABLED=false` by default to avoid probing servers that do not expose the endpoint.
- **Native Tailwind CSS v4 tokens, lazy locales, and GZip**: Migrated dashboard styles to native Tailwind v4 semantic tokens, switched interface locales to on-demand lazy loading, and enabled HTTP GZip compression (`GZipMiddleware`).
- **ListenBrainz cover art fallback**: ListenBrainz records now fall back to a configured Navidrome connection when resolving album artwork.

### Deprecated

- Marked 12 legacy granular statistics endpoints (`/api/stats/summary`, `/api/stats/players`, `/api/stats/transcoding`, `/api/stats/sources`, `/api/stats/servers`, `/api/stats/hourly`, `/api/stats/heatmap`, `/api/stats/daily`, `/api/stats/top-artists`, `/api/stats/top-albums`, `/api/stats/top-tracks`, and `/api/stats/history`) as `deprecated` in OpenAPI in favor of `/api/stats/dashboard` and `/api/stats/listens`. They remain supported throughout `0.x`.

### Fixed

- **Single-track repeat loop counting**: With OpenSubsonic `playbackReport`, playback wrapping back near track start during a repeat loop now finalizes the finished listen and begins a new session instead of merging consecutive repeats into a single play.
- **OpenAPI 3.1 `/docs` parameter rendering**: Fixed nullable `anyOf` / `oneOf` parameter types displaying as `value` in `/docs`, and grouped Supporter and ListenBrainz routes under dedicated sections.
- **Redundant initial dashboard fetch**: Removed a duplicate `/api/stats/dashboard` request on initial page load.
- **Upgrade path and archive compatibility**: Container upgrades now auto-detect legacy `/app/.data/navidrome_stats.db` and `/app/navidrome_stats.db` mounts when `/data/navidrome_stats.db` is absent, preserve case-sensitive ListenBrainz username deduplication across upgrades, and support lossless `v1`–`v5` privacy archive imports up to `250,000` records.

### Security

- **Expiring, revocable `v2` session cookies and CSRF guard**: Browser sessions now use expiring 30-day `v2` signed cookies tied to a revocable database `session_generation` counter (`POST /api/auth/sessions/revoke`), honor reverse-proxy `root_path` prefixes across authenticated routes, and enforce `Origin` / `Sec-Fetch-Site` validation on cookie-authenticated mutations.
- **OpenSSL-backed Ed25519 verification**: Replaced the pure-Python Ed25519 verifier for offline Supporter Keys with `cryptography`'s OpenSSL-backed Ed25519 implementation.

## [0.9.6] - 2026-11-27

### Added

- Optional offline Ed25519 Supporter Key (`NS1.`) verification, collector's pressed vinyl plaque in **Settings > Supporter**, optional dashboard badge and Listening Review seal adapted to all 18 themes and custom palettes, and `STATS_SUPPORTER_KEY` / `STATS_SUPPORTER_SHOW_HEADER` environment configuration, with zero locked features and zero outbound requests.
- Unraid Docker Manager template, Community Applications repository metadata, and English and Simplified Chinese installation guides.
- Russian interface language, bringing the interface to eight languages.

### Changed

- Streamlined the dashboard header by moving the version label to the footer and the `Last updated` timestamp to the refresh control, keeping collection status quiet unless degraded or dual-configured, linking active collection alerts to connection settings, and adapting filter layouts across tablet and mobile viewports.
- Bundled styles are built with Tailwind CSS 4, which supports Chrome 111, Safari 16.4 and Firefox 128 or later; older browsers may render the dashboard without styling.
- A request with a null body for a required JSON payload reports the validation error type as `model_attributes_type` instead of `missing`. Required-field errors still return HTTP 422; the detail payload is shaped differently.

### Fixed

- A few older time zone spellings, such as Europe/Kiev, are accepted again instead of returning a validation error.
- Client details opened while the dashboard is still loading stay open when the first data arrives.

## [0.9.5] - 2026-10-03

### Added

- Settings can choose calendar-day or active-day averages. Calendar days are the default; the dashboard labels both choices as a daily average, and existing API average fields retain their earlier definitions.
- Individual listening history supports track, artist, and album search with stable pagination, inherited filters, and duration-quality labels.
- Listening Review shows albums heard again after a gap of at least 90 days and the largest play-count increase among the current top ten artists.

### Changed

- Summary, ranking, relationship, and UTC time-bucket queries aggregate in SQLite before loading results.
- Missing album artwork resolves when requested, with bounded upstream concurrency and timeouts. Statistics responses no longer wait for cover lookup.
- The header reports collection health independently of statistics requests, distinguishes enabled ingestion from active polling, and warns when both collection methods are enabled.

### Fixed

- A process lock prevents a second instance from recovering or collecting into the same database. Background tasks and collectors are stopped when application lifespan exits.
- Selected server filters remain in effect when the current window has no matching server options.
- First-recorded track counts and review metadata use the same authorized history and source-qualified track identities.

### Security

- Individual-history and legacy album-cover requests enforce the existing viewer source and username restrictions.
- Git and container build exclusions cover SQLite databases, sidecars, lock files, logs, and local agent configuration directories.

## [0.9.4] - 2026-10-02

### Added

- A maintenance command previews and fills missing artist credits in older Navidrome records using song details from the original source.

### Fixed

- Polling retrieves missing artist lists from song details and updates existing sessions when artist metadata arrives later, so separate artist attribution can use the full list without duplicating plays ([#40](https://github.com/StepaniaH/navidrome-stat/issues/40)).
- ListenBrainz submissions preserve separate artist names and corresponding IDs instead of discarding collaboration metadata.

### Changed

- Updated Uvicorn to 0.54.0 and Ruff to 0.16.9.
- Documentation screenshots now use synthetic listening data.

### Security

- Excluded local development screenshots, coverage reports, and lint caches from the container build context.

## [0.9.3] - 2026-09-11

### Added

- Listening Review can show a calendar month or year, compare play counts with the previous period, and list tracks first recorded in the selected period.
- An optional read-only token can be restricted to one server, one username, or both.
- An optional ListenBrainz-compatible endpoint can receive scrobbles from Navidrome.

### Changed

- The experimental `getSongHistory` importer follows [upstream PR #5650](https://github.com/navidrome/navidrome/pull/5650)'s current `count`/`offset` and `songHistory.song` contract and treats unknown response shapes as retryable import failures.
- Imported history leaves listening duration and transcoding status unset when the source does not provide them.
- Dashboard and Listening Review totals use the stored duration without estimate or minimum prefixes. Non-zero seconds are retained, missing duration uses an em dash, and unavailable duration comparisons are omitted.

### Fixed

- Successful playback observations separated by an outage no longer turn the unobserved interval into continuous listening time. Recovered sessions retain a lower-bound quality marker through later checkpoints.
- Username-scoped viewers no longer receive unrelated server options or cover art from sources with no matching history. Protected operational metrics require an administrator token.
- ListenBrainz submissions with different recording or release identifiers are no longer treated as duplicate retries.

### Security

- Administrator, viewer, and ListenBrainz ingestion tokens must use different values. Invalid combinations stop the application during startup.

## [0.9.2] - 2026-09-02

### Added

- Collaborating artists can be displayed together or separately in Settings. Separate mode credits each artist once per play across rankings, detail views, relationship charts, and year-in-review, while preserving recording totals.
- Structured OpenSubsonic artist credits are stored with recordings and preserved by privacy archive v5. Archive formats v1–v4 remain importable.

### Fixed

- Changing the settings language immediately updates theme-mode cards, palette labels, and theme-editor status messages while preserving unsaved color changes.

### Changed

- Updated the English and Chinese README screenshots for the dashboard, client details, relationship charts, rankings, and theme settings.

## [0.9.1] - 2026-09-02

### Changed

- Detail track rows consistently show play count and total recorded listening time. Estimated values use `≈`, older incomplete checkpoint values use `≥`, and missing durations remain unknown instead of appearing as zero seconds.
- Privacy exports use format v4 to preserve duration-quality semantics across restore. Formats v1 through v3 remain importable, and existing v3 fingerprints keep their original duplicate/conflict behavior.

### Fixed

- Album cover lookup no longer replaces the stored album identity. Details for pre-album-ID history now use the original server, album, and artist identity instead of opening an empty ID-scoped view.
- Interrupted durable checkpoints retain their lower-bound duration marker after startup recovery. Privacy export/import preserves derived duration quality, including missing durations.

## [0.9.0] - 2026-09-01

### Added

- A relationship section compares the top artists, albums, or clients over time, across four local-time dayparts, and against the immediately preceding equal-length period. Charts can use play count or recorded listening time and preserve the dashboard date, timezone, server, and user scope.
- Client rows and relationship chart values open scoped client details with totals, trend, top tracks, recent plays, and current/previous-period rank.

### Changed

- Relationship charts report duration-field coverage when listening time is selected and keep missing durations distinguishable from recorded values.
- Dashboard controls and detail layouts remain contained across all seven interface languages at desktop, tablet, mobile, and 320-pixel viewport widths.
- The synthetic statistics benchmark now includes all three relationship dimensions at 100,000 and 1,000,000-row scales.

### Security

- Client detail names are sent in POST request bodies and are not stored in shareable URLs, browser history, copied links, or query-string access logs.

## [0.8.9] - 2026-08-31

### Added

- Artist and album rankings now open a scoped detail drawer with playback and listening-time trends, first and latest play times, top tracks, recent plays, prior-period rank changes, and a stable shareable URL.

### Changed

- Client averages now include seconds, making similar minute-level values easier to compare.
- Detail summaries now include unique-track count and average time per play. Track rows show album, server, playback time, user, and client metadata on separate lines.

### Fixed

- OpenSubsonic sessions no longer lose the playing intervals between sparse position reports, which could pin multi-minute client averages near the 30-second counting threshold.

## [0.8.8] - 2026-08-31

### Added

- Prometheus metrics now cover dashboard builds and cache outcomes, SQLite busy retries, imports, cover-art caching, and fixed-section query budgets.
- Recent Plays now offers on-demand details for attempts below the configured counting threshold. The details follow the current date, server, user, and timezone filters without labeling short sessions as intentional skips.
- Privacy export format v3 adds stable record IDs and fingerprints. Merge imports now report inserted, skipped, and conflicting rows; formats v1 and v2 remain importable and gain deterministic repeat-import deduplication.
- Readiness reports durable playback-write health separately from upstream polling health.

### Changed

- First-use dashboards keep connection guidance, current collection status, and playback-accounting details available while collapsing empty historical charts and tables. Filtered empty results still show section-specific guidance.
- Dashboard cache misses now read all local sections from one consistent SQLite snapshot. IANA-timezone bucket scans stream rows to reduce peak memory use.
- The product display name is consistently "Navidrome Stat" across the interface, documentation, API metadata, and releases. Existing repository and Docker image names remain unchanged.
- New local checkouts keep runtime data under `.data/`, while existing root-level databases remain automatically discoverable and Docker deployments continue using `/data`.
- Tag releases now require strict SemVer, matching source and Docker versions, release notes, the complete test workflow, and a container smoke test. Stable releases publish `latest`; prereleases do not. Successful image builds create a GitHub Release with the image digest and rollback guidance.
- Backup guidance archives the complete data volume and includes a restore integrity check before production recovery.
- Advanced theme settings summarize contrast by text role without exposing raw ratios, while retaining validation across every editable background.

### Fixed

- Cover-art caching preserves validated WebP and AVIF content types instead of defaulting unrecognized images to JPEG. The cache no longer writes unused MIME sidecar files.
- Cover-art proxy responses enforce a streaming size limit, verify the image signature, perform file operations off the event loop, and release per-key request locks after use.
- Retention previews no longer claim that `DELETE` shrinks the SQLite database file; they report deleted record payload while explaining that SQLite reuses freed pages internally.
- Older application versions now refuse databases with a newer schema before creating or changing schema objects and provide upgrade-or-restore guidance.
- Finite date-window queries now use schema v13 UTC epoch columns and source/user/time indexes instead of wrapping `played_at` in `datetime()`, allowing SQLite to use the time index while preserving local-calendar and DST boundaries.
- The Settings header distinguishes browser-only display preferences from connections and data controls saved by the service.
- Recent playback metadata is selected by playback time rather than insertion order, so importing older history cannot replace the latest title or timestamp.
- Album rankings persist upstream album IDs and keep same-named albums separate by source and artist; multi-server cover art uses each ranking row's source.
- Native `getSongHistory` imports commit and checkpoint each page, resume after limited batches or restarts, and retry failures with persisted exponential backoff.
- Deleting a user's data discards active in-memory sessions and suppresses their already queued writes while allowing future plays to start fresh sessions.
- Year-in-review links, requests, responses, cache entries, aggregates, and visible labels preserve year, server, user, and timezone scope; the page reports loading and retry states, prevents outdated responses from replacing the selected year, and provides text summaries for charts.
- The review login dialog keeps keyboard focus within the dialog, the dashboard localizes its review link, and recent-play column preferences apply on mobile.
- The recent-play column menu remains visible outside short empty-state cards and stays open while multiple columns are changed.
- Playback-attempt rates now exclude backfill and native-history imports because those records do not represent live sessions collected by the application. Privacy-archive restores remain included.
- A cache invalidation error after a successful playback write is logged separately and no longer marks durable playback persistence as unhealthy.

### Security

- Docker build contexts exclude local credential keys, databases, cover-art caches, backups, and `.data/` contents.
- Metrics use fixed section labels and do not include users, servers, tracks, or other high-cardinality identifiers.

## [0.8.7] - 2026-08-29

### Added

- The connection settings page now gives first-use guidance and authenticated, redacted diagnostic states for unconfigured, disabled, starting, authentication, TLS, timeout, network, upstream, collector, and connected-without-history conditions.
- Advanced theme settings now show each contrast pair, copy individual HEX values, guard unsaved previews, and import or export a strict versioned JSON document for the selected preset.
- The synthetic statistics benchmark supports multiple history sizes, filtered summary and history scenarios, query-plan checks, JSON output, and optional per-query time budgets.

### Changed

- Connection and appearance behavior now live in dedicated frontend modules; the settings entry point retains authentication, tabs, privacy composition, and page-level localization.
- Dashboard empty states distinguish an installation with no history from a date, server, or user filter that has no matches.

### Security

- Connection test and collector failures expose stable diagnostic categories instead of raw upstream exception text. The aggregate diagnostics endpoint requires the same authentication as the dashboard API and omits connection identities and credentials.
- The published container disables Uvicorn request access logs so dashboard filters, source identifiers, and usernames in application URLs are not written to container logs.

## [0.8.6] - 2026-08-29

### Added

- Every palette family now has matching light and dark variants. Advanced theme settings support browser-local overrides for six core colors per concrete preset, with preview, cancel, preset restoration, and 4.5:1 contrast validation.

### Fixed

- Pie-chart seams now blend with the active surface, while chart tooltips use theme-aware soft borders and ambient shadows instead of ECharts' fixed black shadow.
- Historical dashboard and year-in-review data remain available when optional album-art enrichment cannot reach or authenticate to a saved server.

## [0.8.5] - 2026-08-29

### Changed

- Theme selection now separates system, dark, and light modes from nine palette families. Thirteen concrete variants share one resolver and one set of theme tokens across the dashboard, year-in-review, settings, and API reference.
- Built-in, Gruvbox, Catppuccin, and Solarized include matching light and dark variants; dark-only palettes are clearly unavailable in light mode instead of applying an unsuitable color scheme.
- Existing browser theme preferences remain compatible, while new mode and palette choices continue to stay in the browser. Theme surfaces, text, controls, and charts now use the same semantic colors on every page.

## [0.8.4] - 2026-08-27

### Added

- Optional backfill bridge: point any saved server at a Navidrome smart playlist and its watched contents are imported as estimated pre-install listens through the public `getPlaylist` API only. One estimated event per track derives from the exact last-played timestamp; re-runs never double count, and events inside live-poller coverage are excluded. Configure per connection on the settings page, watch continuously, or trigger a one-off sync from the API.
- A `getSongHistory` importer is wired end to end: once upstream Navidrome ships the proposed endpoint (PR #5650), an initial native-history import runs automatically when the server advertises it.
- Top-artist lists now show cover art when Navidrome provides an artist image: collected sessions persist the upstream artist ID, and the dashboard and year-in-review rankings resolve artwork through the authenticated cover-art proxy with the usual letter-tile fallback.
- Spanish and French interface localization across the dashboard, review, and settings pages; all languages now label one another in the settings picker.

### Changed

- With the OpenSubsonic `playbackReport` extension, a terminal `stopped` or `expired` entry finalizes its session immediately instead of lingering through the pause grace window, so ended tracks no longer inflate active-session counts.
- Reconciling collectors logs a single warning when `NAVIDROME_*` environment variables are set but ignored because saved server connections exist.
- Review-page aggregation moved to a dedicated query module and year-in-review restore paths are covered by repeatable migration fixtures and export/import round-trip checks (internal test coverage; no behavior change).

### Security

- Saved Navidrome credentials (server connections and the saved fallback password) are encrypted at rest with AES-256-GCM using a per-installation key file, `secret.key`, generated beside the SQLite database. Startup migration re-wraps previously stored plaintext once. Back up the key file together with the database; restoring a database without it leaves saved passwords unrecoverable by design.

## [0.8.3] - 2026-08-26

### Added

- Filter the dashboard by user alongside the server filter; the selection is shareable through the URL and also narrows the now-playing list.
- Year-in-review distribution charts can switch between play counts and listening time.

### Fixed

- Chart update animations play in full instead of being cut short by the post-render resize pass.
- The year-in-review top lists render inside cards consistent with the chart panels.

## [0.8.2] - 2026-08-26

### Changed

- Interface translations live in one module per language with a shared registry; adding a language no longer requires touching page code.
- Dashboard ranking rows always reserve a cover slot: album tiles fall back to a letter block when artwork is unavailable, and rows keep their layout when covers load.
- Switching servers or date ranges now animates chart transitions instead of replacing them abruptly.
- The weekday-by-hour heatmap orders rows Monday-first, rounds cells with gutters, and derives its color ramp from the active color scheme.

### Fixed

- Selecting Deutsch on the settings page now applies immediately instead of silently falling back to English; the dashboard also gains the missing Traditional Chinese and Japanese catalogs.
- The heatmap color slider no longer overlaps the hour axis labels.

## [0.8.1] - 2026-08-25

### Added

- Configurable column visibility for the recent-plays table, persisted per browser with at least one column always enabled.
- The dashboard header shows the application version beside the brand, and the About panel lists it; both read `/api/about` instead of hardcoded strings.

### Changed

- The dashboard header shows the project brand name instead of a generic localized title.
- The year-in-review year picker uses the same popover style as the dashboard filters.
- The recent-plays server label appears under the username instead of beside the track title.

### Fixed

- Year-in-review charts render at full size on first load and no longer collide axis labels.
- Year-in-review top albums and tracks resolve cover art per source and fall back to letter tiles when unavailable.
- Server connection test results render in their own row instead of the connection form.
- The brand icon matches the reference artwork: circular note head, sound arcs clear of the outer ring, and a flush flag.

## [0.8.0] - 2026-08-24

### Added

- Cover art for play history, album rankings, and now-playing through an authenticated proxy with a size-capped disk cache; album names are resolved to Navidrome album IDs via `search3` with a 24-hour negative cache.
- A year-in-review page at `/review` with totals, streaks, monthly/hourly/weekday charts, and top artists, albums, and tracks.
- A `getSongHistory` capability probe per server, surfaced through the connections API ahead of an upstream read API.
- A pre-1.0 compatibility policy ([docs/compat.md](docs/compat.md)).
- German interface localization.
- Dashboard filters persist across reloads and are shareable through URL parameters.
- Dashboard charts recolor immediately when the theme preference changes in another tab.
- Dashboard filters, custom date ranges, localized settings, and independent loading, empty, and error states.
- Cross-server source labels, keyboard-complete filters, accessible login dialogs, and a first-run dashboard guide.
- Optional authentication for `/metrics` through `STATS_METRICS_AUTH`.
- Optional OpenAPI route disabling through `OPENAPI_ENABLED`.
- Project identity and version metadata through `/api/about`.
- A concise project roadmap plus reproducible benchmark, dependency-lock, browser-test, and release guidance.

### Changed

- The brand icon is now line art that adapts to the active theme; the favicon uses the same drawing.
- Ten themes ship out of the box: Catppuccin (Latte, Frappé, Macchiato, Mocha), Nord, Dracula, Tokyo Night, Gruvbox, and Solarized (dark and light), with a `data-scheme` attribute for light-specific rules.
- The language picker shows each language in its own script with a translated subtitle, and Traditional Chinese plus Japanese join Simplified Chinese and English.
- Internal layout: application assembly, collectors, retention, statistics routes, privacy routes, and connection routes now live in dedicated modules; the SQLite layer is split into schema, time-window, persistence, query, and server-registry modules with one shared database-path setting.
- Every playback write path goes through a single stats service that also invalidates the dashboard snapshot cache, so stale dashboard responses after writes are structurally prevented.
- Domain validation failures surface as HTTP 422 through one shared handler instead of per-route translations.
- Frontend pages load as ES modules sharing common HTTP, login-dialog, and preference modules; dashboard UI strings live in a catalog module guarded by Node unit tests against duplicate or missing translation keys.
- Pure frontend helpers (formatting, query building, custom-range validation) run under `npm run test:unit`.
- Release automation now runs only for `v*` tags and publishes the corresponding Docker image to Docker Hub.
- Documentation was consolidated around deployment, architecture, privacy, contributing, and security guidance.
- Dashboard styles and scripts are split into maintainable local assets; executable inline scripts are no longer permitted by the Content Security Policy.
- The API reference at `/docs` and `/redoc` is now rendered entirely from same-origin assets instead of CDN scripts blocked by the application policy.
- `POST /api/privacy/retention/apply` now requires `expected_retention_days` and returns `409` when the saved policy no longer matches the preview.
- Dashboard requests use latest-selection semantics, so changing the date, source, or ranking metric cancels stale work instead of rendering it under a newer filter.
- Connection settings now distinguish create and edit modes, display and edit each server's collection state, preserve saved passwords, and show the environment-backed fallback as read-only information.
- Finite retention policies are described and confirmed as automatic cleanup policies; “Apply now” remains a separate, policy-bound destructive action.
- The bundled Tailwind stylesheet was rebuilt from the current dashboard and settings templates.
- Import requests without a `Content-Length` header are limited while streaming and stop being consumed as soon as they exceed 5 MiB.

### Fixed

- Cancelling a server change while collectors were reconciling could leave the saved row in place; the rollback now completes before the cancellation propagates.
- Authentication handles non-ASCII token input as an authorization failure instead of a server error, and login forms clear submitted tokens after success.
- Unauthorized API responses retain security headers, and unauthorized imports are rejected before their request body is read.
- Logging in from the dashboard starts periodic refreshes, while an expired session stops refreshes and freezes the now-playing timer.
- Out-of-order statistics and now-playing responses can no longer overwrite results for newer filters.
- Destructive retention and per-user previews ignore stale responses; retention cleanup is rejected if the saved policy changed after preview.
- Source configuration fields are read and written atomically, and failed or cancelled collector reconciliation restores the previous saved fallback or server configuration.
- Late session checkpoints cannot reduce finalized state, listening duration, confidence, or session timestamps.
- Retention maintenance continues when collector initialization is degraded and is serialized with policy changes and manual cleanup.
- Server edits no longer silently create a duplicate connection, reactivate a disabled source, or misrepresent fallback credentials.
- Privacy imports are keyboard-accessible, reject files larger than 5 MiB before reading, and report both counted plays and short-play attempts.
- Collector teardown always closes clients and removes runtime state, including when a polling task has already failed.
- Persistence failures remain isolated from successful upstream polls, while tracker failures trigger the normal poll backoff.
- Empty replacement imports invalidate cached statistics, and malformed playback attempts return a validation error.
- Retention cleanup, daylight-saving-time date ranges, task health metrics, and client-name rendering are handled more reliably.
- The frontend build lockfile uses the patched `nanoid` release required by the current security advisory.
- A successful upstream response with no `nowPlaying` payload is treated as idle playback.
- The container smoke test uses an ephemeral loopback port by default instead of competing with a running service on port `39421`.

## [0.7.0] - 2026-07-28

### Added

- Idempotent play checkpoints, OpenSubsonic playback-report support, and duration-confidence tracking.
- Multi-server identity, per-source health, and dashboard snapshot caching.
- Privacy export format version 2, bounded imports, and upstream log redaction.
- Self-hosted Tailwind CSS and ECharts assets.

### Changed

- Content Security Policy no longer permits public CDN origins.

## [0.6.0] - 2026-07-27

### Added

- Server changes hot-reload collectors without restarting the process.

## [0.5.4] - 2026-07-27

### Added

- Complete frontend localization for dashboard and settings text.

## [0.5.3] - 2026-07-27

The retired tag pointed to the same source revision as `v0.5.0` and contained no additional changes. The Git tag has been removed; use `v0.5.4` or later when pinning an image.

## [0.5.2] - 2026-07-26

### Fixed

- Ranking rows no longer overflow the page layout.

## [0.5.1] - 2026-07-26

### Added

- Multi-server dashboard settings.
- Tagged Docker images published through CI.

## [0.5.0] - 2026-07-16

### Added

- Initial tagged release of the polling statistics service with optional `STATS_API_TOKEN` authentication.

[Unreleased]: https://github.com/StepaniaH/navidrome-stat/compare/v0.10.1...HEAD
[0.10.1]: https://github.com/StepaniaH/navidrome-stat/compare/v0.10.0...v0.10.1
[0.10.0]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.6...v0.10.0
[0.9.6]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.5...v0.9.6
[0.9.5]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.4...v0.9.5
[0.9.4]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.3...v0.9.4
[0.9.3]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/StepaniaH/navidrome-stat/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.9...v0.9.0
[0.8.9]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.8...v0.8.9
[0.8.8]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.7...v0.8.8
[0.8.7]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.6...v0.8.7
[0.8.6]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.5...v0.8.6
[0.8.5]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.4...v0.8.5
[0.8.4]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.3...v0.8.4
[0.8.3]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.2...v0.8.3
[0.8.2]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/StepaniaH/navidrome-stat/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/StepaniaH/navidrome-stat/tree/v0.8.0
[0.7.0]: https://github.com/StepaniaH/navidrome-stat/tree/v0.7.0
[0.6.0]: https://github.com/StepaniaH/navidrome-stat/tree/v0.6.0
[0.5.4]: https://github.com/StepaniaH/navidrome-stat/tree/v0.5.4
[0.5.2]: https://github.com/StepaniaH/navidrome-stat/tree/v0.5.2
[0.5.1]: https://github.com/StepaniaH/navidrome-stat/tree/v0.5.1
[0.5.0]: https://github.com/StepaniaH/navidrome-stat/tree/v0.5.0
