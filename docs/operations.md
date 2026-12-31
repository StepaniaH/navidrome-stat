# Operations

[简体中文](operations.zh-CN.md) · [Documentation](README.md)

## Logs

```bash
docker compose logs -f --tail=100 navidrome-stat
```

The published container disables Uvicorn request access logs so dashboard filters, usernames, source identifiers, and shareable detail URLs are not written to container stdout. Application logs also omit playback metadata and upstream request URLs. Review access logging on any reverse proxy or Navidrome instance before sharing logs.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `/health` is healthy but `/health/ready` is degraded or not ready | Inspect the database, collector, upstream, and persistence checks in `/health/ready`. Confirm at least one enabled connection is configured, `/data` is writable, and the container can reach Navidrome. |
| A saved connection does not collect playback | Open **Settings > Connections** and inspect the diagnostic category (authentication, TLS, timeout, network, or collector). Confirm the connection is enabled, then check `docker compose logs`. |
| Login repeats or API requests return `401`/`403` | Enter the active administrator token, static viewer token, or managed viewer token. `403` on settings or out-of-scope server/user filters is expected for viewers. Behind HTTPS, set `SESSION_COOKIE_SECURE=true` (keep `false` on plain HTTP). Cross-site cookie mutations are rejected by CSRF `Origin`/`Sec-Fetch-Site` checks. |
| SQLite cannot be opened or written | Confirm `DATABASE_URL` points inside the mounted `/data` volume and that the container user (`1000:1000` or your `PUID:PGID`) can write `/data`. |
| Layout looks broken or raw translation keys (e.g. `dashboard.topTracks`) appear after an upgrade | Hard-refresh the browser (`Ctrl+F5` on Windows/Linux, `Cmd+Shift+R` on macOS) to reload cached `/static/*` stylesheets and scripts—clearing cookies is not required. If a CDN or reverse proxy (such as Cloudflare or Nginx Proxy Manager) caches static assets in front of the container, purge its `/static/*` cache after upgrading. |

## Update

Back up your data and read the [changelog](../CHANGELOG.md) before upgrading. With `latest`, pull and recreate:

```bash
docker compose pull
docker compose up -d
```

For a pinned deployment, update the tag in `compose.yaml` (on either `stepaniah/navidrome-statistic` or `ghcr.io/stepaniah/navidrome-stat`) before running `docker compose pull && docker compose up -d`.

## Backup and restore

SQLite files, `secret.key`, and backup archives contain listening history and encrypted credentials. Store them securely.

### Online hot backup (zero downtime)

Administrators can download a consistent WAL-safe SQLite snapshot archive (`.tar.gz`) without stopping collection:

- **Web UI**: Open **Settings > Privacy > Online backup** and click **Download backup (.tar.gz)**.
- **API**: `GET /api/privacy/backup?include_secret_key=false` (set `include_secret_key=true` to bundle `secret.key`).

Each archive contains `navidrome_stats.db`, a `manifest.json` recording the application and schema versions, and optionally `secret.key` (omitted by default). Only enable `include_secret_key=true` when saving the archive to an encrypted or tightly restricted backup location.

### Offline volume backup

To archive the entire `/data` volume (database, WAL files, `secret.key`, and cache) cleanly offline:

```bash
mkdir -p backups
docker compose stop navidrome-stat
docker run --rm \
  --volumes-from navidrome-stat:ro \
  -v "$PWD/backups:/backup" \
  alpine:3.20 \
  tar -C /data -czf /backup/navidrome-stat-data.tar.gz .
docker compose start navidrome-stat
```

### Verify and restore a backup

Extract the archive outside production and verify SQLite integrity before restoring:

```bash
mkdir -p restore-test
tar -C restore-test -xzf backups/navidrome-stat-data.tar.gz
test -f restore-test/navidrome_stats.db
test -f restore-test/secret.key || echo "No credential key in this archive"
docker compose run --rm --no-deps \
  -e DATABASE_URL=/restore/navidrome_stats.db \
  -v "$PWD/restore-test:/restore:ro" \
  navidrome-stat \
  python -c "import sqlite3; db = sqlite3.connect('file:/restore/navidrome_stats.db?mode=ro', uri=True); result = db.execute('PRAGMA integrity_check').fetchone()[0]; assert result == 'ok', result; print(result)"
```

To restore production, stop the service, preserve the existing volume, extract the verified archive into an empty replacement volume, and verify ownership (`1000:1000` or your `PUID:PGID`). Start the matching or newer application version, verify `/health/ready`, and test a saved connection. If the archive omitted `secret.key`, re-enter saved server passwords under **Settings > Connections** and reactivate or clear any database-stored Supporter Key under **Settings > Supporter**. Never extract an archive over a running or non-empty data volume.

## Fill missing artist metadata

Older polling, playlist-backfill, native-history, and short-play records may carry a Navidrome track ID without a structured artist list. Backfilling queries `getSong` for one source and fills only missing lists while preserving existing credits, display names, timestamps, play counts, and durations. ListenBrainz records are excluded because their IDs are not Navidrome track IDs.

### Online Web backfill (recommended)

Open **Settings > Connections** and click **Backfill artists** on the target server (or call `GET /api/servers/{id}/artist-backfill` to count missing rows and `POST /api/servers/{id}/artist-backfill` to preview or apply online). No container restart is required and statistics caches refresh automatically.

### CLI backfill

For batched scriptable runs against a saved connection (`source_id` from a server-filtered URL) or `legacy`:

```bash
# Preview only (no writes):
docker compose exec navidrome-stat \
  python -m src.artist_backfill --source-id SOURCE_ID --limit 100

# Back up, stop the container, and apply:
docker compose stop navidrome-stat
docker compose run --rm --no-deps navidrome-stat \
  python -m src.artist_backfill --source-id SOURCE_ID --limit 100 --apply
docker compose start navidrome-stat
```

Each run inspects up to `--limit` distinct tracks (default `100`, maximum `1000`). When `next_after_track_id` is non-null, pass it via `--after-track-id` to inspect and apply subsequent pages. Re-running never duplicates records or overwrites existing artist lists.

## Security and privacy

- Without `STATS_API_TOKEN`, `STATS_READ_ONLY_TOKEN`, or any managed viewer token, dashboard and administrative endpoints are anonymous. Use anonymous mode only on a trusted private network.
- `STATS_API_TOKEN` grants administrator access. Static (`STATS_READ_ONLY_TOKEN`) and managed (**Settings > Privacy > Read-only viewer tokens**) viewer tokens grant read-only access to statistics, `/history`, `/review`, and related cover art; optional server and username scopes are enforced by the backend.
- Revoking a managed viewer token invalidates its sessions immediately. Call `POST /api/auth/sessions/revoke` to invalidate all active browser cookies across the instance.
- Administrator, static viewer, and ListenBrainz ingestion tokens must all use distinct values.
- `/health` and `/health/ready` are public; `/metrics` is public unless `STATS_METRICS_AUTH=true` is configured.
- Listening records are kept indefinitely by default. A finite policy of **1–3,650 days** authorizes automatic cleanup at startup and during background maintenance.

See [privacy](privacy.md) and the [security policy](../SECURITY.md) for full details.
