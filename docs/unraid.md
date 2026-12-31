# Unraid installation

[简体中文](unraid.zh-CN.md) · [Documentation](README.md)

The [Docker Manager template](../deploy/unraid/navidrome-stat.xml) defaults to `stepaniah/navidrome-statistic:latest` on Docker Hub (the identical multi-architecture image is also mirrored to `ghcr.io/stepaniah/navidrome-stat:latest`). Navidrome Stat connects to Navidrome over its HTTP/Subsonic API and does not need a music-library mount, the Navidrome database, or the Docker socket. The dashboard requires a browser supported by Tailwind CSS 4 (Chrome 111+, Safari 16.4+, or Firefox 128+).

## Appdata and `PUID`/`PGID`

Use a dedicated directory on local Unraid storage (such as `/mnt/user/appdata/navidrome-stat`). Do not store SQLite on SMB/NFS shares or point two instances at the same directory.

When the container starts as `root` (Unraid's default when no explicit `--user` override is set), the entrypoint automatically creates `/data` if needed, aligns its ownership to `PUID:PGID` (defaults `1000:1000`; you can set `99`/`100` for Unraid's `nobody:users`), and drops privileges before starting the server. Keep the container stopped whenever moving appdata manually or via Unraid's mover.

## Install from Community Applications

1. Open Unraid's **Apps** tab and search for **Navidrome Stat** (or visit the [Community Applications listing](https://ca.unraid.net/apps/navidrome-stat-0xfttrp0mywwfl)).
2. Click **Install**, review the fields below, enter a long random **Administrator token**, and apply.
3. Enable **Autostart** on the Docker page if you want the container to launch on boot.

| Field | Default or action |
| --- | --- |
| Repository | `stepaniah/navidrome-statistic:latest` (or `ghcr.io/stepaniah/navidrome-stat:latest`) |
| Network | `bridge`; keep privileged mode off |
| WebUI | Host port `39421` → container port `39421/tcp` |
| Appdata | `/mnt/user/appdata/navidrome-stat` → `/data`, read-write |
| Administrator token | Set `STATS_API_TOKEN` to a long random value before applying |
| Database path | `/data/navidrome_stats.db` (Advanced View) |
| `PUID` / `PGID` | `1000` / `1000` (Advanced View; set `99` / `100` to match Unraid `nobody:users`) |
| `LISTENBRAINZ_INGEST_TOKEN` | Optional token for `/1/submit-listens` push ingestion (Advanced View) |

If host port `39421` is already in use, change only the host port; the WebUI link tracks the mapped port. Leaving `STATS_API_TOKEN` empty disables administrator login.

### Install the template manually

1. Download [`navidrome-stat.xml`](../deploy/unraid/navidrome-stat.xml) from this repository.
2. Place it at `/boot/config/plugins/dockerMan/templates-user/my-navidrome-stat.xml` (choose another filename if one already exists).
3. Open **Docker > Add Container**, select the template, set **Administrator token**, and apply.
4. Enable **Autostart** if desired.

## Connect Navidrome

Open the container **WebUI**, sign in with `STATS_API_TOKEN`, and add your server under **Settings > Connections**. Test the connection, then save it enabled.

Use a host address reachable from inside the container (`localhost` refers to Navidrome Stat itself). For Navidrome on the same Unraid host, either use the host LAN IP plus Navidrome's mapped port, or place both containers on the same custom Docker bridge network and use Navidrome's container name and internal port (`4533`).

The template leaves `NAVIDROME_*` fallback variables unset because saved UI connections are the standard setup. Run one instance per set of sources. See [collection and counting](collection.md) for how plays and repeat loops are counted.

## Access, backups, and storage

- **Viewer access**: Use **Viewer token** (`STATS_READ_ONLY_TOKEN`) in Advanced View for a static viewer credential, or create multiple individually revocable scoped tokens under **Settings > Privacy > Read-only viewer tokens**.
- **Protect metrics**: Defaults to `true` in the template so `/metrics` requires administrator authentication.
- **HTTPS**: Place an HTTPS reverse proxy in front for remote access and set **Secure session cookie** (`SESSION_COOKIE_SECURE`) to `true`. Leave it `false` for plain HTTP access.
- **Supporter key**: Optional offline Ed25519 Supporter Key (`NS1.…`) can be set in Advanced View or activated under **Settings > Supporter**.
- **Backups**: Download a consistent zero-downtime snapshot anytime from **Settings > Privacy > Online backup** (`.tar.gz`, optionally including `secret.key`), or stop the container and archive the full appdata directory. See [operations](operations.md#backup-and-restore) and [privacy](privacy.md).
- **Template privacy**: Unraid saves container environment values in its XML template and Docker config; keep flash backups private.

## Update and recover

1. Review the [release notes](https://github.com/StepaniaH/navidrome-stat/releases) and download a backup (or stop and archive appdata).
2. Run Unraid's container update action to pull the newest image, preserving appdata and tokens.
3. Sign in, check the version in the footer or **Settings > About**, and confirm collection resumes.

To pin a specific release, set **Repository** to a tagged image such as `stepaniah/navidrome-statistic:v0.10.1`. For a rollback across schema migrations, stop the container and restore both the previous image tag and its pre-update backup.

## Verify the installation

| Check | Expected result |
| --- | --- |
| Open WebUI in a private window | Login prompt appears; `STATS_API_TOKEN` opens the dashboard and Settings |
| `GET /health` | `{"status":"ok"}` (also monitored by the built-in Docker `HEALTHCHECK`) |
| `GET /health/ready` | Database is `ok`; readiness becomes `ok` once an enabled server polls cleanly |
| Add a connection and play a track | Live Now Playing updates and plays count once the threshold is reached |
| Recreate container with same appdata | Saved connections and listening history remain intact |
