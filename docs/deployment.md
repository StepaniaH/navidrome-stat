# Docker deployment

[简体中文](deployment.zh-CN.md) · [Documentation](README.md)

For Unraid's Docker Manager, use the [Unraid installation guide](unraid.md).

## Container images

Published multi-architecture (`linux/amd64`, `linux/arm64`) images are mirrored to two registries on every release:

- **Docker Hub**: `stepaniah/navidrome-statistic:latest`
- **GitHub Container Registry (GHCR)**: `ghcr.io/stepaniah/navidrome-stat:latest`

`latest` tracks stable releases. Pin a [release tag](https://github.com/StepaniaH/navidrome-stat/releases) (e.g. `:v0.10.1`) or image digest for reproducible upgrades. The container image ships with a built-in Docker `HEALTHCHECK` against `/health` and supports optional `PUID`/`PGID` privilege dropping when started as `root`.

## Requirements

- Docker Engine with Docker Compose v2
- Network access from the container to each Navidrome server
- A Navidrome account able to call the Subsonic API
- A modern browser supported by Tailwind CSS 4: Chrome 111+, Safari 16.4+, or Firefox 128+

## 1. Create a deployment directory

```bash
mkdir navidrome-stat
cd navidrome-stat
```

## 2. Create `.env`

Use a long, random value for `STATS_API_TOKEN`. Keep `.env` private and out of version control or support logs.

```dotenv
NAVIDROME_URL=https://navidrome.example.invalid
NAVIDROME_USER=example_user
NAVIDROME_PASS=<navidrome-password>
STATS_API_TOKEN=<long-random-token>

# Optional static read-only viewer token & scope (managed tokens can also be created in Settings > Privacy):
# STATS_READ_ONLY_TOKEN=<different-long-random-token>
# STATS_READ_ONLY_SOURCE_ID=server-id
# STATS_READ_ONLY_USERNAME=example_user

# Optional ListenBrainz push receiver (omit LISTENBRAINZ_INGEST_USERNAME for multi-user mode):
# LISTENBRAINZ_INGEST_TOKEN=<another-different-random-token>
# LISTENBRAINZ_INGEST_USERNAME=

POLL_INTERVAL=10
PLAY_THRESHOLD_SEC=30
MAX_INFERRED_INTERVAL_SEC=30
PAUSE_GRACE_SEC=30
```

The `NAVIDROME_*` variables configure a single fallback connection while no servers have been saved in the UI. Once any connection is saved under **Settings > Connections**, only enabled saved connections are collected and the fallback is ignored.

Saved server passwords and any database-stored Supporter Key are encrypted at rest with AES-256-GCM using a per-installation key file (`secret.key`) generated beside the SQLite database. Include `secret.key` in protected backups if you want encrypted secrets to transfer across hosts; restoring a database without it keeps all listening history intact and only requires re-entering saved server passwords and reactivating or clearing any database-stored Supporter Key.

## 3. Create `compose.yaml`

You may use either `stepaniah/navidrome-statistic:latest` or `ghcr.io/stepaniah/navidrome-stat:latest`. Pass any extra `.env` variables explicitly under `environment:` (or load them via `env_file:`):

```yaml
services:
  navidrome-stat:
    image: stepaniah/navidrome-statistic:latest
    # Alternative mirror: ghcr.io/stepaniah/navidrome-stat:latest
    container_name: navidrome-stat
    user: "1000:1000"
    ports:
      - "39421:39421"
    volumes:
      - navidrome-stat-data:/data
    environment:
      NAVIDROME_URL: ${NAVIDROME_URL:-}
      NAVIDROME_USER: ${NAVIDROME_USER:-}
      NAVIDROME_PASS: ${NAVIDROME_PASS:-}
      STATS_API_TOKEN: ${STATS_API_TOKEN}
      STATS_READ_ONLY_TOKEN: ${STATS_READ_ONLY_TOKEN:-}
      STATS_READ_ONLY_SOURCE_ID: ${STATS_READ_ONLY_SOURCE_ID:-}
      STATS_READ_ONLY_USERNAME: ${STATS_READ_ONLY_USERNAME:-}
      LISTENBRAINZ_INGEST_TOKEN: ${LISTENBRAINZ_INGEST_TOKEN:-}
      LISTENBRAINZ_INGEST_USERNAME: ${LISTENBRAINZ_INGEST_USERNAME:-}
      DATABASE_URL: /data/navidrome_stats.db
      POLL_INTERVAL: ${POLL_INTERVAL:-10}
      PLAY_THRESHOLD_SEC: ${PLAY_THRESHOLD_SEC:-30}
      MAX_INFERRED_INTERVAL_SEC: ${MAX_INFERRED_INTERVAL_SEC:-30}
      PAUSE_GRACE_SEC: ${PAUSE_GRACE_SEC:-30}
      CHECKPOINT_INTERVAL_SEC: ${CHECKPOINT_INTERVAL_SEC:-60}
      SAVE_RETRY_ATTEMPTS: ${SAVE_RETRY_ATTEMPTS:-3}
      MAX_POLL_BACKOFF_SEC: ${MAX_POLL_BACKOFF_SEC:-60}
      BACKFILL_INTERVAL_SEC: ${BACKFILL_INTERVAL_SEC:-3600}
      BACKFILL_CUTOFF_MARGIN_SEC: ${BACKFILL_CUTOFF_MARGIN_SEC:-60}
      SONG_HISTORY_ENABLED: ${SONG_HISTORY_ENABLED:-false}
      RETENTION_MAINTENANCE_SEC: ${RETENTION_MAINTENANCE_SEC:-86400}
      SESSION_COOKIE_SECURE: ${SESSION_COOKIE_SECURE:-false}
      STATS_METRICS_AUTH: ${STATS_METRICS_AUTH:-false}
      OPENAPI_ENABLED: ${OPENAPI_ENABLED:-true}
    restart: unless-stopped

volumes:
  navidrome-stat-data:
```

> **Host bind mounts & `PUID`/`PGID`**: If you mount a host directory instead of a named volume and want automatic ownership alignment, omit `user: "1000:1000"` and set `PUID` and `PGID` in `environment:`. When started as `root`, the entrypoint aligns `/data` ownership to `PUID:PGID` (default `1000:1000`) and drops privileges before launching Uvicorn. When started with an explicit non-root `user:`, the entrypoint launches Uvicorn directly.

## 4. Start the service

```bash
docker compose up -d
docker compose ps
```

Open `http://localhost:39421` and sign in with `STATS_API_TOKEN` (or a viewer token). The browser stores an `HttpOnly`, expiring, revocable `v2` signed session cookie rather than the raw token.

Optional supporter recognition: set `STATS_SUPPORTER_KEY` (an offline Ed25519 `NS1.…` key) or activate it under **Settings > Supporter** to light the Gold Vinyl plaque, header badge, and Listening Review seal. Verification runs locally with zero outbound requests; set `STATS_SUPPORTER_SHOW_HEADER=false` (or toggle the switch in Settings) to keep the header and review footer plain while keeping the plaque active.

`/health` reports process liveness (used by the built-in Docker `HEALTHCHECK`). `/health/ready` checks SQLite reachability, collectors, upstream polling, and durable playback writes.

## Runtime requirements

- Run a single Navidrome Stat instance per set of sources; running multiple instances against the same server can double-count plays.
- Multi-worker Uvicorn is not supported because active playback sessions live in memory. A database `.lock` file rejects a second process before recovery or polling starts; do not delete or replace `.lock` while the service runs.
- Keep SQLite on local non-network storage; SMB/NFS mounts are not supported.
- The container does not terminate TLS. Place an HTTPS reverse proxy in front for remote access and set `SESSION_COOKIE_SECURE=true`.

See the [configuration reference](configuration.md) for all environment variables and [operations](operations.md) for online hot backups, offline volume restores, and troubleshooting.
