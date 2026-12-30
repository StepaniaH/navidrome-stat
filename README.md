<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/icon-dark.svg">
    <img src="assets/icon.svg" width="96" height="96" alt="Navidrome Stat">
  </picture>
</p>

# Navidrome Stat

A self-hosted listening statistics dashboard for Navidrome. It collects playback across Subsonic-compatible clients and servers into local SQLite history, Music-First rankings, cross-analysis charts, monthly and yearly Listening Reviews, and offline share cards.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/StepaniaH/navidrome-stat)](https://github.com/StepaniaH/navidrome-stat/releases)
[![Tests](https://github.com/StepaniaH/navidrome-stat/actions/workflows/tests.yml/badge.svg)](https://github.com/StepaniaH/navidrome-stat/actions/workflows/tests.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/stepaniah/navidrome-statistic)](https://hub.docker.com/r/stepaniah/navidrome-statistic)
[![Unraid Community Apps](https://img.shields.io/badge/Unraid-Community_Apps-F15A2C?logo=unraid&logoColor=white)](https://ca.unraid.net/apps/navidrome-stat-0xfttrp0mywwfl)

[English](README.md) · [简体中文](README.zh-CN.md)

[Website](https://navidrome-stat.stepaniah.me) · [Quick start](#quick-start) · [Documentation](docs/README.md) · [Configuration](docs/configuration.md) · [Supporters & Sponsors](#supporters--sponsors)

<p align="center">
  <img src="assets/screenshots/demo.webp" alt="Navidrome Stat interactive walkthrough: live dashboard, track detail drawer, 24-hour device handoff and cross analysis, yearly Listening Review, 1080×1350 offline Share Card, and instant light theme and multilingual switching">
</p>

<details>
<summary>Static full-resolution screenshots (synthetic demo data)</summary>

<br>

| | |
| --- | --- |
| <img src="assets/screenshots/dashboard-frappe-top.png" alt="Navidrome Stat dashboard showing Now Playing, overview totals, Top Artists, Top Albums, and Top Tracks"> | <img src="assets/screenshots/listening-review.png" alt="Yearly Listening Review with summary stats, daily listening calendar, monthly trend and top artists, 7x24 activity heatmap, and top rankings"> |
| <img src="assets/screenshots/review-share-card.png" alt="Offline 1080x1350 Listening Review PNG share card rendered locally in the browser"> | <img src="assets/screenshots/dashboard-frappe-charts.png" alt="Clients and Signal Path, 24-Hour Device Handoff, Daily Trend, and Weekday by Hour heatmap"> |
| <img src="assets/screenshots/data-relations.png" alt="Cross analysis charts: Taste footprint scatter, Listening stream, Daypart and Client pivot matrix, and Period trajectory"> | <img src="assets/screenshots/dashboard-frappe-rankings.png" alt="Server Sources breakdown and Recent Plays table with cover art"> |
| <img src="assets/screenshots/client-detail.png" alt="Scoped detail drawer with trend chart, rank change, top tracks, and recent plays"> | <img src="assets/screenshots/theme-settings.png" alt="Theme mode cards, palette families, and custom color controls"> |

</details>

## Features

- **Dashboard & entity drill-downs**: Live Now Playing, summary totals with catalog breadth and completion metrics, **Top Artists**, **Top Albums**, and **Top Tracks**, plus scoped detail drawers for artists, albums, tracks, and clients ([using the dashboard](docs/usage.md)).
- **Playback charts & cross analysis**: Client and transcoding breakdowns, 24-hour device handoff, daily trends, weekday × hour heatmap, and 4 cross-analysis charts covering catalog breadth vs depth, trends over time, daypart/client matrices, and period-over-period shifts ([data relations](docs/data-relations.md)).
- **Listening Review & offline share cards**: Monthly and yearly summaries with server/user filters, plays/time toggles, daily listening calendar, monthly top artists, 7 × 24 activity heatmap, and local `1080×1350` PNG share cards rendered in the browser ([using the dashboard](docs/usage.md)).
- **Accurate collection & multi-artist credits**: Splits single-track repeat loops via OpenSubsonic `playbackReport`, credits collaborating artists together or separately ([artist attribution](docs/artist-attribution.md)), and supports multi-user ListenBrainz ingestion with live `playing_now` ([collection & counting](docs/collection.md)).
- **Privacy, access control & hot backups**: Expiring revocable sessions, scoped read-only viewer tokens, 1–3,650 day retention policies, per-user JSON export/import/delete, online `.tar.gz` backups, and in-app artist backfill ([privacy](docs/privacy.md) · [operations](docs/operations.md)).
- **Local-only & customizable**: 8 on-demand UI languages and 18 dark/light themes across 9 palette families plus custom color overrides, with zero CDN requests and zero telemetry.

## Quick start

Multi-architecture (`linux/amd64`, `linux/arm64`) images are published to both registries:

- **Docker Hub**: [`stepaniah/navidrome-statistic`](https://hub.docker.com/r/stepaniah/navidrome-statistic)
- **GitHub Container Registry (GHCR)**: [`ghcr.io/stepaniah/navidrome-stat`](https://github.com/StepaniaH/navidrome-stat/pkgs/container/navidrome-stat)

`latest` follows stable releases; pin a [release tag](https://github.com/StepaniaH/navidrome-stat/releases) or digest for manual upgrades.

Create `.env` with your Navidrome account and a long random administrator token:

```dotenv
NAVIDROME_URL=https://navidrome.example.invalid
NAVIDROME_USER=example_user
NAVIDROME_PASS=replace-with-your-navidrome-password
STATS_API_TOKEN=replace-with-a-long-random-token
```

Save `compose.yaml` in the same directory:

```yaml
services:
  navidrome-stat:
    image: stepaniah/navidrome-statistic:latest
    # Or mirror from GHCR: ghcr.io/stepaniah/navidrome-stat:latest
    container_name: navidrome-stat
    restart: unless-stopped
    ports:
      - "39421:39421"
    volumes:
      - navidrome-stat-data:/data
    environment:
      DATABASE_URL: /data/navidrome_stats.db
      NAVIDROME_URL: ${NAVIDROME_URL:?Set NAVIDROME_URL in .env}
      NAVIDROME_USER: ${NAVIDROME_USER:?Set NAVIDROME_USER in .env}
      NAVIDROME_PASS: ${NAVIDROME_PASS:?Set NAVIDROME_PASS in .env}
      STATS_API_TOKEN: ${STATS_API_TOKEN:?Set STATS_API_TOKEN in .env}

volumes:
  navidrome-stat-data:
```

```bash
docker compose up -d
```

Open `http://localhost:39421` and sign in with `STATS_API_TOKEN`. Add more servers in **Settings > Connections** (once a saved connection exists, saved servers replace the environment fallback). For host bind mounts, you can omit `user:` and pass `PUID` / `PGID` to align `/data` ownership automatically.

Run a single instance per set of sources, keep SQLite on local storage, and use an HTTPS reverse proxy for remote access ([deployment](docs/deployment.md) · [collection & counting](docs/collection.md)).

### Unraid

Install from [Unraid Community Applications](https://ca.unraid.net/apps/navidrome-stat-0xfttrp0mywwfl) (**Apps → search `navidrome-stat` → StepaniaH's Repository**). See the [Unraid guide](docs/unraid.md) for `PUID`/`PGID`, appdata paths, tokens, and upgrades.

## Documentation

Browse the full [Documentation index](docs/README.md) or jump straight to a guide:

| Topic | Guides |
| --- | --- |
| Setup & operations | [Deployment](docs/deployment.md) · [Unraid](docs/unraid.md) · [Configuration & env vars](docs/configuration.md) · [Operations & backups](docs/operations.md) |
| Analytics & counting | [Using the dashboard](docs/usage.md) · [Collection & counting](docs/collection.md) · [Artist attribution](docs/artist-attribution.md) · [Data relations](docs/data-relations.md) |
| Compatibility & locales | [Compatibility](docs/compat.md) · [Translations](docs/translations.md) |
| Trust & contributing | [Privacy](docs/privacy.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [GitHub Issues](https://github.com/StepaniaH/navidrome-stat/issues) |

## Supporters & Sponsors

Thanks to our first supporter from **Czechia**, whose feedback and support kicked off the v0.10.0 release.

Every feature in Navidrome Stat stays 100% free and unlocked under MIT with zero telemetry. If Navidrome Stat makes your self-hosted music library more rewarding to explore, you can support independent maintenance with:

- An optional one-time offline [**Supporter Key** (`NS1.…`)](https://navidrome-stat.stepaniah.me/#support) — verified locally via Ed25519 with zero outbound requests, lighting a collector's Gold Vinyl plaque, header badge, and Listening Review seal across all 18 themes and custom palettes.
- A tip on [**Ko-fi**](https://ko-fi.com/stepaniah).

Would you like your handle or site credited on an opt-in **Community Supporter Wall**, or are you interested in sponsoring Navidrome Stat as a team or product? Reach out anytime at <a href="mailto:StepaniaH0907@gmail.com?subject=Supporting%20Navidrome%20Stat">StepaniaH0907@gmail.com</a>.

## License

[MIT](LICENSE) © 2026 StepaniaH. Bundled Tailwind CSS and Apache ECharts retain their licenses and notices in `src/static/vendor/`.

[Website](https://navidrome-stat.stepaniah.me) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Support](https://navidrome-stat.stepaniah.me/#support) · [Ko-fi](https://ko-fi.com/stepaniah)
