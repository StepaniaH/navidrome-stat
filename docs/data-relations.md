# Dashboard relationships and drill-downs

[简体中文](data-relations.zh-CN.md) · [Documentation](README.md)

The Cross analysis section aggregates existing `play_history` rows across artists, albums, and clients. Every chart inherits the dashboard's active date range, timezone, server, user, ranking metric, and artist-attribution mode.

## Charts

| Chart | Grouping | Visible items | Time & axis handling |
| --- | --- | --- | --- |
| Taste footprint | Catalog breadth (`unique_tracks`) × depth (`plays` or `listening time`) | Up to 24 entities | Bubble size reflects replay intensity (`plays / track`); colored by dominant daypart with median quadrant crosshairs |
| Listening stream | Artist, album, or client × time (stacked area stream) | Top five plus `Other` at baseline | Daily through 45 days, weekly through 180 days, monthly after that |
| Cross-pivot matrix | `× Time of day` (four 6-hour dayparts) or `× Client` / `× Signal` | Top eight rows | Toggle inline in the card header; daypart buckets follow the selected IANA timezone |
| Period trajectory | Previous → current connected dumbbell shift | Top eight by combined value | Shows previous hollow node, current solid node, connecting stem, and signed delta %; unavailable for all history |

All four views can measure either play count or recorded listening time. When listening time is selected, the header reports the share of plays that carry a recorded duration and the share whose duration was reported directly by the upstream player. Plays with missing durations still count toward play totals and contribute zero seconds to listening time.

Artist series follow the active [artist attribution mode](artist-attribution.md): in separate mode, collaborations can appear in more than one artist series, while `Other` and duration coverage still count each underlying play once. Album identities use `(source_id, album_id)` when an upstream album ID is present and fall back to `(source_id, album, artist)` for older rows. `Other` and unknown-client buckets do not open a detail drawer because they represent aggregated groups rather than a single entity.

## Detail drawers

Clicking an artist, album, track, or client across rankings, cross-analysis charts, Recent Plays, or `/history` opens a scoped detail drawer with totals, average listening time, unique tracks, first/latest plays, rank delta, daily trend, top tracks, and recent plays:

- **Artists, albums, and tracks** are URL-addressable and shareable with the active date, timezone, server, user, metric, and artist-mode scope.
- **Track details** include one-click links in the drawer header to pivot directly to the track's parent artist or album detail view in the same scope.
- **Client details** stay in-page and send the client name in a `POST` request body (`/api/stats/client-detail`) so client names stay out of shareable URLs, browser history, and query-string logs.
- **Duration quality markers** are preserved per row: exact reported durations appear plain, `≈` marks polled estimates, `≥` marks confirmed lower bounds, and `—` marks unrecorded durations.
