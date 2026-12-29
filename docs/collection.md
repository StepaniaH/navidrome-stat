# Collection and counting

[简体中文](collection.zh-CN.md) · [Documentation](README.md)

By default, Navidrome Stat polls Navidrome's `getNowPlaying` API for playback reported by connected clients. Coverage reflects what players report to Navidrome; offline or unreported playback is not visible to the poller. Run a single collector instance per set of sources.

## How plays and repeat loops are counted

A track counts as a play once accumulated active playback reaches `PLAY_THRESHOLD_SEC` (default `30` seconds). Paused and absent intervals are excluded. Gaps longer than the effective inference limit (the greater of `MAX_INFERRED_INTERVAL_SEC` and `2 × POLL_INTERVAL`) add no duration and mark the saved total as a lower bound. Reaching the threshold creates a durable checkpoint; subsequent checkpoints and session finalization update that same row rather than adding duplicates.

When a server advertises the OpenSubsonic `playbackReport` extension, reported playback position and terminal states (`stopped`/`expired`) improve duration accuracy and finalize ended tracks immediately.

**Single-track repeat loops**: With `playbackReport` active, when a playing track wraps back near the beginning after already crossing the play threshold (single-track repeat), the tracker finalizes the finished listen and starts a fresh session for the next loop instead of merging consecutive repeats into a single play.

Sessions that end below `PLAY_THRESHOLD_SEC` are recorded separately as short-play attempts and summarized under Recent Plays' info control (excluding pre-install backfill and native history imports, which are not live sessions).

## Collaborating artists

The collector preserves OpenSubsonic structured `artists` arrays (names and IDs). If `getNowPlaying` omits them, it queries `getSong` and caches the lookup per source in memory without interrupting playback tracking. The ListenBrainz receiver preserves submitted `additional_info.artist_names` (paired with `artist_mbids` when lengths match) and falls back to `track_metadata.mbid_mapping.artists` when `artist_names` is absent.

Enable **Settings > Preferences > Collaborating artists > Show separately** to credit each listed artist individually while keeping overall play and listening-time totals unchanged. See [artist attribution](artist-attribution.md) and [filling missing artist metadata](operations.md#fill-missing-artist-metadata).

## Recovering pre-install history

A saved connection can optionally watch a Navidrome smart playlist (an `.nsp` such as "Recently Played"). On each sync (`BACKFILL_INTERVAL_SEC`), the service reads the playlist through `getPlaylist` and imports one timestamped event per track with unknown listened duration and transcoding state. Re-runs are idempotent, plays already covered by live polling (minus `BACKFILL_CUTOFF_MARGIN_SEC`) are skipped, and older play counts are never fabricated.

## Experimental `getSongHistory` importer

Support for Navidrome's proposed native history endpoint ([PR #5650](https://github.com/navidrome/navidrome/pull/5650)) is gated behind `SONG_HISTORY_ENABLED=false` by default so standard Navidrome servers are never probed on startup. Only enable `SONG_HISTORY_ENABLED=true` if you run a Navidrome build that exposes `getSongHistory` (tunable via `SONG_HISTORY_PAGE_SIZE` and `SONG_HISTORY_MAX_EVENTS_PER_RUN`).

## Push collection via ListenBrainz

Set `LISTENBRAINZ_INGEST_TOKEN` (must differ from dashboard tokens) and point Navidrome's [`ListenBrainz.BaseURL`](https://www.navidrome.org/docs/usage/features/scrobbling/) (or `ND_LISTENBRAINZ_BASEURL`) to `http://navidrome-stat:39421/1/` with that token in the user's ListenBrainz settings:

- **Multi-user vs single-user**: Omit `LISTENBRAINZ_INGEST_USERNAME` to attribute each submission to its payload `user_name` (multi-user mode). Set `LISTENBRAINZ_INGEST_USERNAME` to assign or override one fixed username for all submissions.
- **Permanent listens (`single`, `import`)**: Stored with exact retry deduplication (source, username, timestamp, recording, and release identity). Submitted `additional_info.duration_ms` or `duration` values populate reported listening duration; `additional_info.artist_names` (or `mbid_mapping.artists` fallback) populate structured artist credits. Transcoding status stays unset.
- **Live `playing_now`**: Held in a bounded in-memory TTL store to display active tracks in Now Playing and cleared automatically when the matching `single` listen arrives or the TTL expires; `playing_now` is never persisted to `play_history`.
- **Cover art**: When a single Navidrome source is configured alongside the receiver, ListenBrainz album rows can fall back to that connection to resolve cover art.

Polling, playlist backfill, native history import, and ListenBrainz ingestion maintain separate provenance and are not deduplicated against each other; avoid enabling both live polling and ListenBrainz push for the same user unless duplicate records are intended.

## Reading duration values

In detail views and `/history`, reported durations appear plain, `≈` marks polled estimates, `≥` marks confirmed lower bounds, and `—` marks unrecorded durations. Records without duration still count as plays and contribute zero seconds to listening time.
