# Compatibility policy (pre-1.0)

[Documentation](README.md)

Navidrome Stat has not reached 1.0. This page records what you can rely on between `0.x` releases today, what is deprecated, and what stabilizes at 1.0.

Removals and breaking changes are announced in the [changelog](../CHANGELOG.md) at least one minor release before they take effect; entries under **Deprecated** remain supported while scheduled for future replacement.

## Stable today

- **SQLite schema migrations** move strictly forward, run automatically at startup, and preserve existing listening data. Downgrades across schema versions are unsupported; back up before upgrading a pinned version.
- **Privacy export formats** `format_version: 1` through `4` remain importable. New exports use format v5 with stable record IDs, SHA-256 fingerprints, duration-quality semantics, and structured artist credits. Importers accept every format in `SUPPORTED_IMPORT_FORMAT_VERSIONS`.
- **Environment variables** documented in the [configuration reference](configuration.md) retain their names and clamping bounds. New local checkouts default to `.data/navidrome_stats.db`, existing root-level `navidrome_stats.db` files remain auto-detected, and container deployments default to `/data/navidrome_stats.db` while auto-detecting existing legacy `/app/navidrome_stats.db` or `/app/.data/navidrome_stats.db` bind mounts when `/data/navidrome_stats.db` is absent.
- **Fallback `NAVIDROME_*` connection** keeps its precedence rules: request overrides take precedence over environment variables, which take precedence over saved fallback values, and the fallback runs only when no saved server exists.
- **Saved credentials encryption** uses AES-256-GCM with `secret.key` beside the SQLite database. Losing `secret.key` preserves all listening history and only requires re-entering saved server passwords and reactivating or clearing any database-stored Supporter Key.
- **Current dashboard, review, privacy, and server APIs** (`/api/stats/dashboard`, `/api/stats/listens`, `/api/stats/entity-detail`, `/api/stats/client-detail`, `/api/stats/relations`, `/api/stats/review`, `/api/privacy/*`, `/api/servers/*`, `/api/auth/*`) evolve additively: new response fields are optional or nullable, and existing fields are not removed or repurposed without a changelog notice.
- **Health endpoints** (`/health`, `/health/ready`) keep their top-level `status` values (`ok`, `degraded`, `not_ready`) and existing check names.
- **Prometheus metrics** on `/metrics` keep existing metric names and types.

## Deprecated in `v0.10.0` (supported throughout `0.x`)

To reduce duplicated query contracts and keep snapshot reads consistent, the following 12 legacy granular statistics endpoints are marked `deprecated` in OpenAPI starting in `v0.10.0`:

- `/api/stats/summary`
- `/api/stats/players`
- `/api/stats/transcoding`
- `/api/stats/sources`
- `/api/stats/servers`
- `/api/stats/hourly`
- `/api/stats/heatmap`
- `/api/stats/daily`
- `/api/stats/top-artists`
- `/api/stats/top-albums`
- `/api/stats/top-tracks`
- `/api/stats/history`

Prefer `/api/stats/dashboard` for snapshot analytics and `/api/stats/listens` for paginated individual listening history. All 12 endpoints continue to work throughout the `0.x` series and will not be removed before `1.0.0`.

## Not yet stable

- Endpoints may add query parameters only behind documented defaults (for example, `year` defaulting to the latest year with recorded plays, or the current year when none exist, on `/api/stats/review`).
- Internal frontend module layout under `src/static/js/` may change between releases; the page routes (`/`, `/history`, `/review`, `/settings`, `/docs`) are the supported UI surface.
- The cover-art disk cache layout is internal and disposable.
- The `secret.key` envelope format may be re-versioned in a minor release with an automatic migration.

## At 1.0

All non-deprecated `/api/*` request and response schemas in `/openapi.json`, the privacy export format, SQLite migration history, and environment contract become SemVer-stable. Breaking changes will then require a major release and a documented migration path.
