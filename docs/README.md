# Documentation

[简体中文](README.zh-CN.md) · [Project overview](../README.md)

## Install and run

- [Docker deployment](deployment.md): install from Docker Hub or GHCR, connect servers, and persist data.
- [Unraid installation](unraid.md): install the Docker Manager template, configure `PUID`/`PGID` and tokens, and upgrade cleanly.
- [Configuration reference](configuration.md): environment variables, defaults, bounds, and access tokens.
- [Operations](operations.md): logs, online hot backups, offline volume restore, artist backfill, and troubleshooting.

## Use your listening data

- [Using the dashboard](usage.md): filters, Music-First rankings, detail drawers, Listening Review, Share Cards, and themes.
- [Collection and counting](collection.md): play thresholds, repeat-loop counting, duration quality, backfill, and ListenBrainz push ingestion.
- [Artist attribution](artist-attribution.md): combined and separate collaboration credits.
- [Charts and detail views](data-relations.md): cross-analysis grouping, comparison periods, and scoped drill-downs.
- [Privacy](privacy.md): stored data, retention, managed viewer tokens, session security, backups, and browser behavior.

## Project reference

- [Compatibility policy](compat.md)
- [Changelog](../CHANGELOG.md)
- [Security policy](../SECURITY.md)
- [Contributing](../CONTRIBUTING.md)
- [Adding an interface language](translations.md)

The running application serves its searchable API reference at `/docs` (and `/redoc`) and its OpenAPI schema at `/openapi.json`. These routes require administrator access when authentication is enabled and can be disabled with `OPENAPI_ENABLED=false`.
