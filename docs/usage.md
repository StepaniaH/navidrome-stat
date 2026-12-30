# Using the dashboard

[简体中文](usage.zh-CN.md) · [Documentation](README.md)

## Filters, Music-First overview, and history

Choose a date range (7/30/90 days, all history, or custom dates), timezone, server, and user to scope the dashboard. All filters persist in the URL so reloading or sharing keeps the exact view (when authentication is enabled, visitors still need a valid credential).

Time zones accept standard IANA names (including legacy aliases such as `Europe/Kiev`). All time-bucket charts—hourly, daily, weekday × hour, cross-analysis, and Listening Review—aggregate directly in SQLite across every IANA timezone, including half-hour/quarter-hour offsets and DST transitions.

The dashboard puts your music first:

1. **Now Playing**: Live sessions reported by Navidrome polling and ephemeral ListenBrainz `playing_now` updates, with cached cover art.
2. **4-Column Overview Ledger**: Total plays, listening time, catalog heard (unique tracks alongside unique artists, unique albums, active days, and daily average), and listening character (completion rate, direct-play share, and Top-5 artist concentration).
3. **Top Music**: Side-by-side **Top Artists** (showing unique track breadth to distinguish deep-catalog anchors from single-track loops), **Top Albums** (artist + track breadth), and **Top Tracks** (artist + album), each led by a featured `#1` sleeve row and toggled between **Plays** and **Listening time**.
4. **Clients, signal path, device handoff & Cross analysis**: Compact **Clients & Signal Path** breakdown (`Direct Play` vs `Transcoded` signal meter + per-client stacked breakdown), **24-Hour Device Handoff** multi-client stream, Daily Trend, Weekday × Hour heatmap, 2×2 Cross analysis observatory, Server Sources, and Recent Plays.

**Recent Plays** lets you customize visible columns separately for desktop and mobile (stored locally in the browser). Its info button shows sessions that ended below the counting threshold. Click **View all** to open `/history`, which inherits the dashboard's date, timezone, server, and user filters, supports track/artist/album search with cursor pagination, and links every track, artist, and album straight into its scoped detail view.

The header stays quiet during healthy collection and surfaces alerts only when collection is starting, interrupted, disabled, unconfigured, or dual-configured (polling plus ListenBrainz simultaneously).

## Daily average

In **Settings > Preferences > Daily average**, choose **Calendar days** (default, includes days without plays across the selected window or first-to-last span) or **Active days** (counts only dates with at least one recorded play). This browser-local setting changes display only and does not alter stored data or shared URLs.

## Cross analysis and universal detail drawers

The **Cross analysis** 2×2 observatory compares top artists, albums, or clients across four cross-dimensional views using either plays or listening time: **Taste footprint** (catalog breadth vs depth quadrant scatter), **Listening stream** (stacked smooth area flow), **Cross-pivot matrix** (toggleable between four 6-hour dayparts and `× Client` or `× Signal`), and **Period trajectory** (previous → current connected dumbbell shift).

Clicking any **artist**, **album**, **track**, or **client** opens a scoped detail drawer showing totals, average time per play, unique tracks, first and latest plays, prior-period rank change, daily trend chart, top tracks, and recent plays:

- **Track details** display artist and album buttons in the drawer header so you can pivot straight into the parent artist or album in the same scope.
- **Artist, album, and track** detail drawers update the URL for easy sharing.
- **Client details** remain in-page via `POST` so client names never enter shared URLs or browser history.

Use **Settings > Preferences > Collaborating artists** to keep multi-artist credits combined or credit each artist separately. See [artist attribution](artist-attribution.md) and [data relations](data-relations.md).

## Listening Review and offline Share Card

Open **Listening Review** (`/review`) to explore any calendar **year** or **month** across your recorded history:

- **Header filters**: Switch between Year and Month mode, pick from dynamically populated `available_years`, and filter by **Server** or **User** directly in the review header. Opening `/review` without an explicit `?year=` automatically lands on the latest year with recorded plays (and offers a 1-click prior-year shortcut early in a new calendar year).
- **Listening signature**: Summarizes Top-5 artist share across unique artists and albums, album immersion runs (3+ consecutive plays from the same album), play completion rate vs skipped attempts, and peak circadian window.
- **Visualizations**: Includes a **365-day listening tapestry** calendar heatmap (Year mode), a smooth seasonal/daily horizon wave paired with **Crowned artist by month** liner notes, and a unified **7 × 24 circadian rhythm** heatmap with weekday vs weekend share.
- **Metric toggle**: Switch between **Plays** and **Listening time** to update the tapestry, seasonal wave, circadian matrix, and top lists.
- **Highlights**: Includes up to 10 **New discoveries** (tracks first appearing in stored history during that period), up to 5 **Returning albums** (played again after a gap of 90+ days), and the **Fastest-rising artist** among the current top 10 compared to the prior period.
- **Offline Gatefold Share Poster**: Click **Share card** to render a crisp `1080×1350` Gatefold Liner-Note PNG poster locally in your browser using HTML5 `<canvas>`—styled to match your active theme, complete with an overlapping Top-3 album sleeve triptych & peeking vinyl disc, Side A / Side B tracklists with track breadth, native `7 × 24` circadian matrix, Listening Signature specs, and Gold Vinyl seal (when active). Personal details (username, server ID, timezone, and host URL) are hidden by default; check **Include username on card** if you want your username shown. Copy to clipboard or download the PNG directly.

## Appearance and language

Choose **System**, **Light**, or **Dark** mode independently of nine palette families (Built-in, Gruvbox, Catppuccin, Solarized, Nord, Dracula, Tokyo Night, Catppuccin Macchiato, and Catppuccin Mocha) for 18 built-in themes. **Advanced theme** supports browser-local overrides of six core colors with live preview, contrast verification, HEX copy, and JSON import/export.

Eight interface languages are supported and loaded lazily on demand: English, Simplified Chinese, Traditional Chinese, Japanese, German, Spanish, French, and Russian.

## Connections, access, and data controls

Administrators manage Navidrome servers under **Settings > Connections** (including connection diagnostics, smart-playlist pre-install backfill, and online **Backfill artists**).

Under **Settings > Privacy**, administrators can configure automatic retention (**1–3,650 days** or permanent), export/import/delete records per user, download zero-downtime **Online backups** (`.tar.gz`), and create or revoke scoped **Read-only viewer tokens** (when `STATS_API_TOKEN` is set). See [privacy](privacy.md) and [operations](operations.md).
