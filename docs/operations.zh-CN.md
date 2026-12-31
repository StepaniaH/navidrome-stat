# 运维指南

[English](operations.md) · [文档目录](README.zh-CN.md)

## 日志

```bash
docker compose logs -f --tail=100 navidrome-stat
```

发布容器默认关闭 Uvicorn 访问日志，避免将筛选条件、用户名、服务器标识与可分享详情链接写入容器标准输出；应用日志同样不输出播放元数据与上游请求 URL。分享排障日志前，请同步检查反向代理与 Navidrome 的日志配置。

## 故障排查

| 现象 | 检查项 |
| --- | --- |
| `/health` 正常，但 `/health/ready` 显示降级或未就绪 | 查看 `/health/ready` 返回的数据库、采集器、上游与持久化状态；确认至少启用了一个配置完整的连接、`/data` 可写，且容器能够连通 Navidrome。 |
| 已保存连接未采集播放记录 | 打开**设置 > 连接**查看诊断分类（认证、TLS、超时、网络或采集器），确认连接已启用，必要时再检查 `docker compose logs`。 |
| 反复回到登录页或 API 返回 `401`/`403` | 核对管理员令牌、静态只读令牌或托管只读令牌；只读会话访问设置页或越界服务器/用户返回 `403` 属正常行为。通过 HTTPS 访问时请开启 `SESSION_COOKIE_SECURE=true`（纯 HTTP 保持 `false`）。跨站 Cookie 写请求会被 CSRF `Origin`/`Sec-Fetch-Site` 校验拦截。 |
| SQLite 无法打开或写入 | 确认 `DATABASE_URL` 指向已挂载的 `/data` 卷，且容器运行身份（`1000:1000` 或自定义 `PUID:PGID`）对 `/data` 具备读写权限。 |
| 升级后界面排版错乱或显示原始翻译键名（如 `dashboard.topTracks`） | 在浏览器执行强制刷新（Windows/Linux 按 `Ctrl+F5`，macOS 按 `Cmd+Shift+R`）重新加载缓存的 `/static/*` 样式与脚本，无需清除 Cookie。若容器前置了开启静态资源缓存的 CDN 或反向代理（如 Cloudflare、Nginx Proxy Manager），升级后请同步清理其 `/static/*` 缓存。 |

## 更新

升级前先做好备份并阅读[变更记录](../CHANGELOG.md)。使用 `latest` 时直接拉取并重建即可：

```bash
docker compose pull
docker compose up -d
```

若固定了具体版本标签，先在 `compose.yaml` 中更新镜像标签（Docker Hub 的 `stepaniah/navidrome-statistic` 或 GHCR 的 `ghcr.io/stepaniah/navidrome-stat`），再执行 `docker compose pull && docker compose up -d`。

## 备份与恢复

SQLite 数据库、`secret.key` 及备份归档包含收听历史和加密凭据，请按敏感文件妥善保管。

### 零停机在线热备份

管理员无需停止采集，即可随时下载一致、WAL 安全的 SQLite 快照归档（`.tar.gz`）：

- **Web 界面**：进入**设置 > 隐私 > 在线备份**，点击**下载备份 (.tar.gz)**。
- **API**：`GET /api/privacy/backup?include_secret_key=false`（如需附带 `secret.key`，传 `include_secret_key=true`）。

归档包含 `navidrome_stats.db`、记录应用与数据库架构版本的 `manifest.json`，以及可选的 `secret.key`（默认不包含）。仅在备份存放位置受妥善保护时勾选包含 `secret.key`。

### 离线卷备份

如需在停机状态下完整归档整个 `/data` 卷（含数据库、WAL 文件、`secret.key` 与封面缓存）：

```bash
mkdir -p backups
docker compose stop navidrome-stat
docker run --rm \
  --volumes-from navidrome-stat:ro \
  -v "$PWD/backups:/backup" \
  alpine:3.20 \
  tar -C /data -czf /backup/navidrome-stat-data.tar.gz .
docker compose start navidrome-stat
```

### 校验与恢复备份

恢复到生产环境前，先在临时目录解压并验证 SQLite 完整性：

```bash
mkdir -p restore-test
tar -C restore-test -xzf backups/navidrome-stat-data.tar.gz
test -f restore-test/navidrome_stats.db
test -f restore-test/secret.key || echo "此备份不包含凭据密钥"
docker compose run --rm --no-deps \
  -e DATABASE_URL=/restore/navidrome_stats.db \
  -v "$PWD/restore-test:/restore:ro" \
  navidrome-stat \
  python -c "import sqlite3; db = sqlite3.connect('file:/restore/navidrome_stats.db?mode=ro', uri=True); result = db.execute('PRAGMA integrity_check').fetchone()[0]; assert result == 'ok', result; print(result)"
```

正式恢复时，请先停止服务、保留现有数据卷、将校验通过的归档解压到全新的空数据卷，并确保文件归属匹配 `1000:1000` 或自定义 `PUID:PGID`。启动匹配或更新版本的应用后，检查 `/health/ready` 并测试已保存连接。如果归档未包含 `secret.key`，在**设置 > 连接**中重新填入密码，并在**设置 > 支持者**中重新激活或清除数据库中保存的支持者密钥即可。切勿把归档直接解压覆盖到运行中或非空的数据卷。

## 补齐艺人名单

旧版轮询、智能播放列表回填、原生历史导入与短播放记录可能带有 Navidrome 曲目 ID 但缺少独立艺人列表。补齐功能会按来源调用 `getSong`，仅补全缺失的艺人列表，不改动已有名单、完整署名、时间戳、播放次数与收听时长。ListenBrainz 记录不使用 Navidrome 曲目 ID，因此不参与补齐。

### 在线 Web 补齐（推荐）

打开**设置 > 连接**，在对应服务器卡片上点击**补齐艺人**（也可调用 `GET /api/servers/{id}/artist-backfill` 查询缺失数量，或调用 `POST /api/servers/{id}/artist-backfill` 在线预览与写入）。整个过程无需停机重启，统计缓存会自动刷新。

### 命令行补齐

如需对已保存连接（`source_id` 可从按服务器筛选后的仪表盘 URL 获取）或 `legacy` 执行分批脚本化补齐：

```bash
# 仅预览（不写入数据库）：
docker compose exec navidrome-stat \
  python -m src.artist_backfill --source-id SOURCE_ID --limit 100

# 备份并停机后执行写入：
docker compose stop navidrome-stat
docker compose run --rm --no-deps navidrome-stat \
  python -m src.artist_backfill --source-id SOURCE_ID --limit 100 --apply
docker compose start navidrome-stat
```

单次最多检查 `--limit` 首不同曲目（默认 `100`，上限 `1000`）。当输出的 `next_after_track_id` 非空时，将其传给下一页的 `--after-track-id` 继续预览与写入。重复执行不会产生重复行或覆盖已有艺人列表。

## 安全与隐私

- 未配置 `STATS_API_TOKEN`、`STATS_READ_ONLY_TOKEN` 且未创建任何托管只读令牌时，仪表盘和管理接口均允许匿名访问，仅限可信内网使用。
- `STATS_API_TOKEN` 拥有管理员权限；静态只读令牌（`STATS_READ_ONLY_TOKEN`）与托管只读令牌（**设置 > 隐私 > 只读访问令牌**）仅可查看统计、`/history`、`/review` 与相关封面，可选的服务器/用户名范围由后端强制校验。
- 撤销托管只读令牌会立即踢出关联会话；调用 `POST /api/auth/sessions/revoke` 可立即吊销全站所有活跃浏览器 Cookie。
- 管理员、静态查看者与 ListenBrainz 采集令牌必须各不相同。
- `/health` 与 `/health/ready` 始终公开；`/metrics` 默认公开，设为 `STATS_METRICS_AUTH=true` 后要求管理员认证。
- 播放记录默认永久保留；设置 **1–3,650 天**的有限策略会授权服务在启动和后台维护时自动清理超期记录。

完整隐私边界见[隐私与数据安全](privacy.zh-CN.md)与[安全政策（英文）](../SECURITY.md)。
