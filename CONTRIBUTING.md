# Contributing

Contributions are welcome. Before opening an issue or pull request, search existing issues to avoid duplicates.

English is used for issues, pull requests, and commit messages. The README and every user guide under `docs/` are bilingual (English and Simplified Chinese). Update both language versions whenever setup, configuration, or runtime behavior changes, and keep the READMEs focused on the overview and quick start.

## Development setup

Navidrome Stat targets Python 3.11.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
```

Run the backend checks from the repository root:

```bash
ruff check .
pytest -q --cov=src --cov-report=term-missing --cov-fail-under=85
```

Frontend assets and browser tests require Node.js 20 or newer:

```bash
npm ci
npm run test:unit
npm run build:assets
npx playwright install chromium
npm run test:e2e
```

`npm run test:e2e` rebuilds bundled assets before running Playwright. Commit updated files under `src/static/vendor/` whenever a frontend dependency, `assets/tailwind.input.css`, or utility classes in HTML/JS change.

To regenerate the synthetic documentation screenshots under `assets/screenshots/` after UI changes:

```bash
node scripts/capture_screenshots.mjs
```

Run the development server after setting local connection and authentication variables:

```bash
uvicorn src.main:app --host 127.0.0.1 --port 39421 --no-access-log
```

New local checkouts store the database, credential key, and cover-art cache in the Git-ignored `.data/` directory. An existing root-level `navidrome_stats.db` remains active until moved with its `secret.key` or overridden via `DATABASE_URL`.

The repository's [docker-compose.yml](docker-compose.yml) builds the current checkout with `docker compose up -d --build`. For published images, follow the [deployment guide](docs/deployment.md). Automated tests use temporary databases and synthetic data and never require a live Navidrome server.

## Repository workflow

`main` is the only long-lived branch on the upstream remote. The maintainer develops on a local `dev` branch, integrates completed work into `main`, and cuts releases with semantic-version tags. Contributors can open pull requests directly against `main` from their forks.

Keep personal scratchpads, checklists, and unpublished drafts outside the repository or under the Git-ignored `.local/` directory. Public documentation should cover supported usage or contributor workflows.

## Maintenance tools

Run the synthetic statistics benchmark after changing aggregate queries, indexes, or dashboard caching:

```bash
python3 scripts/benchmark_stats.py --sizes 100000,1000000
```

The report measures all-history time buckets, all three cross-analysis dimensions, and source/user-filtered finite-window queries, and verifies index usage. Use `--json` for machine-readable output and `--max-query-ms <budget>` to enforce a ceiling. Add `--write-samples 3` to measure full dashboard snapshots and relations queries alongside concurrent playback writes and cache invalidations.

Run the container smoke test after changing the Dockerfile, entrypoint, runtime dependencies, startup flow, or health endpoints (uses an ephemeral loopback port by default; override with `SMOKE_HOST_PORT` if needed):

```bash
scripts/docker_smoke_test.sh
```

Runtime dependency changes must update both `requirements.txt` and `requirements.lock` using the lock refresh script:

```bash
scripts/refresh_requirements_lock.sh
```

Pass `PYTHON_BIN=/path/to/python3.11` if `python3.11` is not on `PATH`. Review the full lock diff and rerun backend checks afterwards.

## Making changes

- Keep each change focused and add tests covering new or fixed behavior.
- Update the matching bilingual [user guides](docs/README.md) whenever setup, configuration, collection, or dashboard behavior changes, and both READMEs when the overview or quick start changes.
- Update [`docs/privacy.md`](docs/privacy.md) and [`docs/privacy.zh-CN.md`](docs/privacy.zh-CN.md) when stored data, logging, retention, backups, authentication, or browser behavior changes.
- Follow [`docs/translations.md`](docs/translations.md) when adding a locale or editing interface copy.
- Run `python3 scripts/check_md_links.py` after editing Markdown files.

## Data preservation red line

Existing user data is inviolable. Changes that touch schema migrations, database or `secret.key` paths, timestamp parsing, retention, ingest deduplication, or privacy export/import must keep upgrades lossless and idempotent without silently hiding or deleting legacy records. See [`AGENTS.md`](AGENTS.md) for the full checklist and run the regression suite before opening a pull request:

```bash
pytest -q tests/test_user_data_redline.py
```

## Privacy

Do not include real server URLs, usernames, passwords, tokens, cookies, `.env` files, databases, backups, logs, or listening history in issues, tests, documentation, or pull requests. Subsonic URLs can contain authentication parameters (`u=`, `t=`, `s=`) and must always be redacted.

Use fictional values such as `https://navidrome.example.invalid` and `example_user`. Report security vulnerabilities privately following [`SECURITY.md`](SECURITY.md).

## Pull requests

Include in your pull request:

- A concise description of the problem and solution
- Tests using synthetic fixtures
- Verification commands run and their results
- Matching documentation updates

Before submitting, run:

```bash
python3 scripts/check_md_links.py
git diff --check
```

## Unraid template

The Docker Manager template lives at `deploy/unraid/navidrome-stat.xml` and Community Applications repository metadata lives at `ca_profile.xml`. Keep both [Unraid guides](docs/unraid.md) in sync whenever ports, paths, environment variables, or installation steps change.

Before updating the Community Applications listing, run **Validate** and **Scan** in the [submission portal](https://ca.unraid.net/submit/new) and ensure linked assets are publicly reachable.

## Maintainer releases

Releases are tag-driven: pushing a strict SemVer tag (`vX.Y.Z`) runs the release workflow, validates metadata and changelog notes, runs the full test suite and container smoke test, dual-publishes multi-architecture (`linux/amd64`, `linux/arm64`) images to both Docker Hub (`stepaniah/navidrome-statistic:<tag>`) and GitHub Container Registry (`ghcr.io/stepaniah/navidrome-stat:<tag>`), and creates a GitHub Release with release notes, digests, and rollback instructions. Stable tags update `:latest` on both registries; prereleases do not.

Before tagging:

1. Move release notes from `[Unreleased]` to a versioned, dated section in `CHANGELOG.md`.
2. Match the version string in `src/version.py` and `Dockerfile`, then run backend checks, unit & E2E tests, Markdown link checks, and the container smoke test on a clean `main` checkout.
3. Confirm `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets are valid (`GITHUB_TOKEN` authenticates GHCR automatically).
4. Create and push an annotated SemVer tag on `main`:

   ```bash
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

5. Verify both the Docker Hub and GHCR manifests contain `linux/amd64` and `linux/arm64`, confirm the GitHub Release digest matches, and verify `/api/about` reports the release version.

Never move or reuse a published tag. Roll back by pinning a prior version tag and restoring its matching pre-migration backup if the database schema advanced.
