# Security policy

## Supported versions

Security fixes target the default branch (`main`) and the latest tagged release. Older releases are not maintained separately.

## Reporting a vulnerability

Please report vulnerabilities privately through [GitHub Security Advisories](https://github.com/StepaniaH/navidrome-stat/security/advisories/new).

Do not include vulnerability details, credentials, tokens, `.env` contents, database files, logs, or listening history in a public issue. If private reporting is unavailable, open a public issue asking for a private contact channel without describing the vulnerability.

Include when possible:

- Affected version or image tag
- Security impact
- Redacted reproduction steps or minimal proof of concept
- Suggested mitigation

## Deployment responsibilities

Navidrome Stat stores listening history, server connections (encrypted with `secret.key`), and managed viewer token hashes in SQLite. Protect the application, Docker volume, online hot backups (`.tar.gz`), JSON exports, and `.env` files as sensitive resources.

- **TLS**: The application does not terminate TLS. Place an HTTPS reverse proxy in front of remote deployments and set `SESSION_COOKIE_SECURE=true`.
- **Authentication & viewer scopes**: Configure `STATS_API_TOKEN` whenever the instance is reachable outside a trusted private network. Without `STATS_API_TOKEN`, `STATS_READ_ONLY_TOKEN`, or managed viewer tokens, all dashboard and administrative endpoints are anonymous. `STATS_API_TOKEN` grants administrator access; static (`STATS_READ_ONLY_TOKEN`) and managed (**Settings > Privacy > Read-only viewer tokens**, SHA-256 hashed in SQLite, requires `STATS_API_TOKEN`) viewer tokens grant read-only access to statistics, `/history`, `/review`, and related cover art, with optional backend-enforced server and username scopes.
- **Sessions & CSRF**: Browser logins issue expiring 30-day `HttpOnly`, `SameSite=Lax` `v2` signed cookies tied to a database `session_generation` counter. Revoking a managed viewer token terminates its sessions immediately, and `POST /api/auth/sessions/revoke` revokes all active browser sessions. State-changing cookie-authenticated requests (`POST`, `PUT`, `PATCH`, `DELETE`) enforce `Origin` and `Sec-Fetch-Site` CSRF validation.
- **Public probes & metrics**: `/health` and `/health/ready` are always public; `/metrics` is public unless `STATS_METRICS_AUTH=true`.
- **ListenBrainz receiver**: Authenticates exclusively via the `Authorization: Token` header using `LISTENBRAINZ_INGEST_TOKEN`. Administrator, static viewer, and ListenBrainz ingestion tokens must all be distinct; startup aborts if any two share a value.
- **Retention**: Finite automatic cleanup supports `1–3,650` days; configure an appropriate retention window and inform affected users.

See [`docs/deployment.md`](docs/deployment.md) and [`docs/privacy.md`](docs/privacy.md) for full details.
