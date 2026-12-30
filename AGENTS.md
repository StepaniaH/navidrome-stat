# Navidrome Stat Engineering Charter

Instructions for maintainers and AI coding agents working in this repository.

## Non-negotiable red line: Existing user data is inviolable

Listening history, playback attempts, saved server connections, encryption keys, supporter activations, and sync cursors accumulated by existing users must never be lost, hidden, corrupted, duplicated, or silently pruned across upgrades.

1. **Lossless, idempotent forward-only migrations (`v1..CURRENT_SCHEMA_VERSION`)**
   - Every schema migration in [`src/schema.py`](src/schema.py) moves strictly forward, preserves all existing rows and metadata, and remains idempotent across repeated `init_db()` calls.
   - Startup initialization and backfills must never crash on legacy, extreme (`0001..9999`), compact-offset, basic-ISO, comma-decimal, or malformed timestamps, nor on nullable fields (`track_id`, `is_transcoding`, `source_id`, `artists`, `listen_duration_sec`).
   - Database schemas newer than the running application (`version > SCHEMA_VERSION`) must fail fast without modifying any tables.

2. **Database and `secret.key` path continuity**
   - Local checkouts auto-detect an existing root `./navidrome_stats.db` before defaulting to `./.data/navidrome_stats.db`.
   - Container upgrades default to `/data/navidrome_stats.db`, and when that file is absent, [`src/config.py`](src/config.py) auto-detects legacy `/app/navidrome_stats.db` or `/app/.data/navidrome_stats.db` so existing bind mounts keep their database and adjacent `secret.key`.
   - [`src/docker_entrypoint.py`](src/docker_entrypoint.py) aligns `PUID`/`PGID` ownership on `/data` as well as any existing legacy `/app/.data`, `/app/navidrome_stats.db*`, and `/app/secret.key`.

3. **Opt-in-only deletion and truthful timestamps**
   - Retention defaults to `permanent`. Upgrades must never enable or run pruning without explicit user configuration.
   - Unparseable or out-of-range timestamps must stay `played_at_epoch IS NULL` and must never be fabricated into synthetic dates via prefix slicing. Direct `UPDATE OF played_at` statements that SQLite cannot parse must clear stale `played_at_epoch` values to `NULL` so retention never purges rows based on outdated epochs.
   - Unbounded ("All history") `/api/stats/listens` queries must expose undated (`played_at_epoch IS NULL`) and empty-`source_id` legacy rows consistently with dashboard totals.

4. **Lossless archive round-trips and non-colliding deduplication**
   - Privacy export/import in [`src/privacy_archive.py`](src/privacy_archive.py) must support every version in `SUPPORTED_IMPORT_FORMAT_VERSIONS` (`1..5`), preserve nullable `is_transcoding`, support ID-less historical rows (`track_id` `None` or `""` when `title` or `artist` is present), normalize legacy naive timestamps on export without failing, allow idempotent replays across migrated `NULL -> 'legacy'` `source_id` values, and support multi-year libraries (`IMPORT_MAX_RECORDS` / `IMPORT_MAX_PAYLOAD_BYTES`).
   - External ingest deduplication keys (ListenBrainz, playlist/song-history importers, playback session checkpoints) must remain collision-free across distinct case-sensitive usernames while preserving retry deduplication for pre-upgrade rows.

5. **Required verification before landing changes**
   ```bash
   .venv/bin/ruff check .
   .venv/bin/python -m pytest -q tests/test_user_data_redline.py
   .venv/bin/python -m pytest -q --cov=src --cov-fail-under=85
   npm run test:unit
   npx playwright test
   .venv/bin/python scripts/check_md_links.py
   ```

## Working conventions

- Target Python 3.11 and Node.js 20+. Keep changes focused and add synthetic-fixture tests for every behavior change or bug fix.
- Update matching English and Simplified Chinese docs under [`docs/`](docs/README.md) whenever user-facing setup, configuration, privacy, or runtime behavior changes.
- Never commit real server URLs, credentials, tokens, cookies, `.env` files, databases, backups, logs, or real listening history.
- See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/compat.md`](docs/compat.md) for contributor workflow and compatibility policy.
