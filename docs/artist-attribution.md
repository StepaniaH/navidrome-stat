# Artist attribution

[简体中文](artist-attribution.zh-CN.md) · [Documentation](README.md)

**Settings > Preferences > Collaborating artists** controls how multi-artist tracks are credited across rankings, artist details, cross-analysis charts, and Listening Review. The choice stays in the browser, while shared dashboard and review URLs carry `artist_mode=combined` or `artist_mode=separate` (an explicit URL value takes precedence over the browser preference).

| Mode | One play credited to Alpha and Beta |
| --- | --- |
| Combined (default) | The full stored artist credit receives one play. |
| Separate | Alpha receives one play and Beta receives one play. |

In separate mode, each credited artist receives the play and its recorded listening duration. Because artist totals overlap, their sum can exceed the dashboard total. Overall plays, total listening time, unique tracks, albums, clients, and playback history still count each recording once, and a duplicate artist entry within a single track counts only once.

Cross-analysis charts use the same attribution mode as artist rankings and details. `Other` counts each recording involving an artist outside the top five once, even when multiple non-top-five artists appear on the track. A track shared by a top-five artist and another artist appears in both relevant series. Duration coverage is calculated from distinct recording rows.

## Metadata sources

New playback sessions and supported history imports preserve the [OpenSubsonic `artists` array](https://opensubsonic.netlify.app/docs/responses/child/), including individual artist names and IDs. Structured metadata takes precedence over display-name separators, while the original artist string remains stored for combined mode and track labels.

When `getNowPlaying` omits a structured artist list, the collector looks it up through `getSong` using the track ID and caches results per source in memory (six hours for hits, five minutes for missing metadata, and 30 seconds for failed requests). Each poll starts at most four concurrent lookups with a two-second timeout, so failed lookups never interrupt playback collection. Valid metadata received later updates the active session, including an existing checkpoint or short-play attempt.

The ListenBrainz-compatible receiver reads `additional_info.artist_names` and pairs entries with `artist_mbids` when both arrays have the same length. When `artist_names` is absent, it falls back to `track_metadata.mbid_mapping.artists` if present in the payload. The receiver never makes outbound MusicBrainz or ListenBrainz lookups.

For older records without structured metadata, separate mode splits on semicolons, spaced slashes (`Alpha / Beta`), and `feat.` / `ft.` credits. Commas, ampersands, and unspaced slashes stay intact so names like `Earth, Wind & Fire`, `Simon & Garfunkel`, and `AC/DC` are not broken apart. Switching attribution modes never rewrites stored history.

To populate missing artist lists for older Navidrome records that have a saved track ID, use **Settings > Connections > Backfill artists** (online, no restart needed) or the [CLI artist backfill command](operations.md#fill-missing-artist-metadata).

## Storage and API

Structured artist credits are stored alongside history and short-play rows (since schema v14) without altering session IDs, import IDs, or deduplication rules. Privacy archive v5 includes structured artist lists in each record's fingerprint so export and restore preserve attribution; formats v1–v4 remain importable.

The dashboard, top-artists, entity-detail, relations, and review endpoints accept `artist_mode` (`combined` by default; unsupported values return HTTP 422), and snapshot/review cache keys include it.
