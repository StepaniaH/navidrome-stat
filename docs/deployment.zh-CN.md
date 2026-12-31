# Docker 部署

[English](deployment.md) · [文档目录](README.zh-CN.md)

使用 Unraid Docker Manager 时，请参考 [Unraid 安装指南](unraid.zh-CN.md)。

## 容器镜像

每个正式版本均会同步发布多架构（`linux/amd64`、`linux/arm64`）镜像至两个镜像仓库：

- **Docker Hub**：`stepaniah/navidrome-statistic:latest`
- **GitHub Container Registry (GHCR)**：`ghcr.io/stepaniah/navidrome-stat:latest`

`latest` 跟随稳定版更新；如需固定版本，可使用具体[版本标签](https://github.com/StepaniaH/navidrome-stat/releases)（如 `:v0.10.1`）或镜像摘要。镜像内置基于 `/health` 的 Docker `HEALTHCHECK`，并在以 `root` 启动时支持可选的 `PUID`/`PGID` 权限对齐与降权。

## 前置条件

- Docker Engine 与 Docker Compose v2
- 容器能够访问目标 Navidrome 服务器
- 拥有可调用 Subsonic API 的 Navidrome 账户
- 支持 Tailwind CSS 4 的现代浏览器：Chrome 111+、Safari 16.4+ 或 Firefox 128+

## 1. 创建部署目录

```bash
mkdir navidrome-stat
cd navidrome-stat
```

## 2. 创建 `.env`

请为 `STATS_API_TOKEN` 设置足够长的随机值，妥善保管 `.env`，不要提交至版本库或贴入排障日志。

```dotenv
NAVIDROME_URL=https://navidrome.example.invalid
NAVIDROME_USER=example_user
NAVIDROME_PASS=<navidrome-password>
STATS_API_TOKEN=<long-random-token>

# 可选静态只读查看令牌与范围（也可在“设置 > 隐私 > 只读访问令牌”中创建托管令牌）：
# STATS_READ_ONLY_TOKEN=<different-long-random-token>
# STATS_READ_ONLY_SOURCE_ID=server-id
# STATS_READ_ONLY_USERNAME=example_user

# 可选 ListenBrainz 推送接收器（省略 LISTENBRAINZ_INGEST_USERNAME 即启用多用户模式）：
# LISTENBRAINZ_INGEST_TOKEN=<another-different-random-token>
# LISTENBRAINZ_INGEST_USERNAME=

POLL_INTERVAL=10
PLAY_THRESHOLD_SEC=30
MAX_INFERRED_INTERVAL_SEC=30
PAUSE_GRACE_SEC=30
```

在界面尚未保存任何服务器时，三个 `NAVIDROME_*` 变量提供一个回退连接。一旦在**设置 > 连接**中保存了任何条目，应用只采集已启用的已保存连接，不再使用环境变量回退。

通过设置页保存的服务器密码以及存入数据库的支持者密钥均使用 AES-256-GCM 静态加密，密钥存放在数据库旁的每实例文件 `secret.key`。迁移主机时将 `secret.key` 一并妥善备份即可保留加密凭据；仅恢复数据库文件时全部收听历史仍完好无损，重新输入服务器密码并重新激活或清除数据库中保存的支持者密钥即可。

## 3. 创建 `compose.yaml`

镜像可任选 `stepaniah/navidrome-statistic:latest` 或 `ghcr.io/stepaniah/navidrome-stat:latest`。额外的 `.env` 变量须在 `environment:` 中显式映射，或通过 `env_file:` 传入：

```yaml
services:
  navidrome-stat:
    image: stepaniah/navidrome-statistic:latest
    # 备用镜像源：ghcr.io/stepaniah/navidrome-stat:latest
    container_name: navidrome-stat
    user: "1000:1000"
    ports:
      - "39421:39421"
    volumes:
      - navidrome-stat-data:/data
    environment:
      NAVIDROME_URL: ${NAVIDROME_URL:-}
      NAVIDROME_USER: ${NAVIDROME_USER:-}
      NAVIDROME_PASS: ${NAVIDROME_PASS:-}
      STATS_API_TOKEN: ${STATS_API_TOKEN}
      STATS_READ_ONLY_TOKEN: ${STATS_READ_ONLY_TOKEN:-}
      STATS_READ_ONLY_SOURCE_ID: ${STATS_READ_ONLY_SOURCE_ID:-}
      STATS_READ_ONLY_USERNAME: ${STATS_READ_ONLY_USERNAME:-}
      LISTENBRAINZ_INGEST_TOKEN: ${LISTENBRAINZ_INGEST_TOKEN:-}
      LISTENBRAINZ_INGEST_USERNAME: ${LISTENBRAINZ_INGEST_USERNAME:-}
      DATABASE_URL: /data/navidrome_stats.db
      POLL_INTERVAL: ${POLL_INTERVAL:-10}
      PLAY_THRESHOLD_SEC: ${PLAY_THRESHOLD_SEC:-30}
      MAX_INFERRED_INTERVAL_SEC: ${MAX_INFERRED_INTERVAL_SEC:-30}
      PAUSE_GRACE_SEC: ${PAUSE_GRACE_SEC:-30}
      CHECKPOINT_INTERVAL_SEC: ${CHECKPOINT_INTERVAL_SEC:-60}
      SAVE_RETRY_ATTEMPTS: ${SAVE_RETRY_ATTEMPTS:-3}
      MAX_POLL_BACKOFF_SEC: ${MAX_POLL_BACKOFF_SEC:-60}
      BACKFILL_INTERVAL_SEC: ${BACKFILL_INTERVAL_SEC:-3600}
      BACKFILL_CUTOFF_MARGIN_SEC: ${BACKFILL_CUTOFF_MARGIN_SEC:-60}
      SONG_HISTORY_ENABLED: ${SONG_HISTORY_ENABLED:-false}
      RETENTION_MAINTENANCE_SEC: ${RETENTION_MAINTENANCE_SEC:-86400}
      SESSION_COOKIE_SECURE: ${SESSION_COOKIE_SECURE:-false}
      STATS_METRICS_AUTH: ${STATS_METRICS_AUTH:-false}
      OPENAPI_ENABLED: ${OPENAPI_ENABLED:-true}
    restart: unless-stopped

volumes:
  navidrome-stat-data:
```

> **宿主机目录挂载与 `PUID`/`PGID`**：如果挂载宿主机目录并希望自动对齐权限，请移除 `user: "1000:1000"` 并在 `environment:` 中设置 `PUID` 和 `PGID`。容器以 `root` 启动时，入口脚本会自动将 `/data` 归属调整为 `PUID:PGID`（默认 `1000:1000`）并降权运行 Uvicorn；指定非 root 的 `user:` 时则直接以该用户运行。

## 4. 启动服务

```bash
docker compose up -d
docker compose ps
```

打开 `http://localhost:39421` 并使用 `STATS_API_TOKEN`（或只读令牌）登录。浏览器存储的是可过期、可撤销的 `HttpOnly` `v2` 签名会话 Cookie，而非原始令牌。

可选支持者识别：可配置 `STATS_SUPPORTER_KEY`（离线 Ed25519 `NS1.…` 密钥）或在**设置 > 支持者**中激活，以点亮黑胶金唱片铭牌、顶栏徽章与收听回顾纪念封章。验签完全在本地完成、零出站请求；如需保持顶栏与回顾页脚简洁而仅保留设置页铭牌，可设 `STATS_SUPPORTER_SHOW_HEADER=false` 或在设置页关闭对应开关。

`/health` 用于存活检查（也是镜像内置 `HEALTHCHECK` 的探针）；`/health/ready` 会综合检查 SQLite、采集器、上游轮询与持久化写入健康状态。

## 运行要求

- 同一组数据源仅运行一个 Navidrome Stat 实例，多实例同时轮询会导致重复计数。
- 活跃会话保存在进程内存中，不支持多 worker 的 Uvicorn 部署。数据库旁的 `.lock` 锁文件会阻止第二个实例并发启动，运行期间切勿删除或替换该文件。
- SQLite 数据目录必须放在本机存储上，不支持 SMB/NFS 等网络文件系统。
- 应用本身不终结 TLS；远程访问请前置 HTTPS 反向代理并开启 `SESSION_COOKIE_SECURE=true`。

完整变量见[配置参考](configuration.zh-CN.md)，在线热备份、离线卷恢复与排障见[运维指南](operations.zh-CN.md)。
