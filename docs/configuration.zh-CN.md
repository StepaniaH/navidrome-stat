# 配置参考

[English](configuration.md) · [文档目录](README.zh-CN.md)

本页列出所有运行时环境变量。使用 Docker Compose 时，需在 `compose.yaml` 的 `environment:` 或 `env_file:` 中显式传入所需变量；仅写入插值 `.env` 文件不会自动注入容器。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `NAVIDROME_URL` | 无 | 回退连接使用的 Navidrome 基础 URL；仅在已保存服务器列表为空时生效。 |
| `NAVIDROME_USER` | 无 | 回退 Subsonic 连接用户名。 |
| `NAVIDROME_PASS` | 无 | 回退 Subsonic 连接密码。 |
| `DATABASE_URL` | `.data/navidrome_stats.db` | 新本地检出默认 SQLite 路径；根目录已有 `navidrome_stats.db` 时仍会自动沿用。容器部署默认设为 `/data/navidrome_stats.db`。仅支持本地 SQLite 文件路径。 |
| `PUID` | `1000` | 容器以 `root` 启动时，入口脚本将 `/data` 归属调整为该 POSIX UID 并降权运行；若容器本就以非 root 用户启动（例如 `user: "1000:1000"`），则忽略此变量。 |
| `PGID` | `1000` | 容器以 `root` 启动时与 `PUID` 配合使用的 POSIX GID。 |
| `STATS_API_TOKEN` | 空 | 管理员令牌，保护仪表盘数据、管理接口、在线备份、托管只读令牌与 OpenAPI 文档。 |
| `STATS_READ_ONLY_TOKEN` | 空 | 静态只读查看令牌，仅可浏览仪表盘、`/history` 与 `/review`；必须与其他已配置令牌不同。更多按范围隔离的只读令牌可在**设置 > 隐私 > 只读访问令牌**中创建。 |
| `STATS_READ_ONLY_SOURCE_ID` | 空 | 限制 `STATS_READ_ONLY_TOKEN` 会话仅查看指定服务器 ID，由后端强制执行。 |
| `STATS_READ_ONLY_USERNAME` | 空 | 限制 `STATS_READ_ONLY_TOKEN` 会话仅查看指定用户名，由后端强制执行。 |
| `SESSION_COOKIE_SECURE` | `false` | 为有效期 30 天的 `v2` 登录 Cookie 添加 `Secure` 标记；通过 HTTPS 访问时请设为 `true`。 |
| `STATS_METRICS_AUTH` | `false` | 设为 `true` 后，`/metrics` 需要管理员认证。 |
| `STATS_QUERY_BUDGET_MS` | `250` | `/metrics` 报告的单分区仪表盘查询耗时预算，限制在 `10–60000` 毫秒。 |
| `COVER_ART_RESPONSE_MAX_BYTES` | `10485760` | 封面代理允许的上游单次响应体积上限，限制在 `65536–67108864` 字节。 |
| `OPENAPI_ENABLED` | `true` | 设为 `false` 时关闭 `/docs`、`/redoc` 与 `/openapi.json`。 |
| `POLL_INTERVAL` | `10` | Navidrome 轮询间隔（秒），限制在 `5–300`。 |
| `PLAY_THRESHOLD_SEC` | `30` | 计为一次正式播放所需的有效播放秒数，限制在 `1–3600`。 |
| `MAX_INFERRED_INTERVAL_SEC` | `30` | 两次成功活跃轮询之间可计为连续收听的最大间隔（`1–3600` 秒，实际下限为 `2 × POLL_INTERVAL`）。超过上限的空窗不计入时长，并将保存时长标记为下限。 |
| `PAUSE_GRACE_SEC` | `30` | 暂停或暂时消失的会话在内存中保留的宽限秒数，限制在 `0–3600`。 |
| `CHECKPOINT_INTERVAL_SEC` | `60` | 活跃会话持久化检查点的刷新间隔（秒），限制在 `10–3600`。 |
| `SAVE_RETRY_ATTEMPTS` | `3` | 会话写入 SQLite 的重试次数，限制在 `1–10`。 |
| `MAX_POLL_BACKOFF_SEC` | `60` | 上游连续失败时的最大退避间隔（秒），限制在 `1–3600`。 |
| `BACKFILL_INTERVAL_SEC` | `3600` | 已配置智能播放列表回填的复查间隔（秒），限制在 `300–86400`。 |
| `BACKFILL_CUTOFF_MARGIN_SEC` | `60` | 导入安装前播放记录时，从实时轮询覆盖起点回退的安全边距（秒），限制在 `0–3600`。 |
| `SONG_HISTORY_ENABLED` | `false` | 实验性开关：启用对 Navidrome PR #5650 `getSongHistory` 接口的启动探测与原生历史导入。默认关闭，避免向标准 Navidrome 服务器发起无效探测。 |
| `SONG_HISTORY_PAGE_SIZE` | `200` | 开启 `SONG_HISTORY_ENABLED=true` 时，每次 `getSongHistory` 分页拉取条数，限制在 `1–500`。 |
| `SONG_HISTORY_MAX_EVENTS_PER_RUN` | `5000` | 开启 `SONG_HISTORY_ENABLED=true` 时，单次运行最多导入的 `getSongHistory` 事件数，限制在 `100–100000`。 |
| `RETENTION_MAINTENANCE_SEC` | `86400` | 后台自动执行保留期清理的间隔（秒），限制在 `60–604800`。 |
| `LISTENBRAINZ_INGEST_TOKEN` | 空 | 设置后即启用 ListenBrainz 兼容接收器（`/1/submit-listens`、`/1/validate-token`）；必须与管理员和查看者令牌不同。 |
| `LISTENBRAINZ_INGEST_USERNAME` | 空 | ListenBrainz 提交的可选默认/覆盖用户名。留空时按每条提交自带的 `user_name` 归属（支持多用户推送）；设置后则统一记入该用户名。 |
| `LISTENBRAINZ_INGEST_SOURCE_ID` | `listenbrainz` | ListenBrainz 接收记录及去重使用的稳定来源标识。 |
| `LISTENBRAINZ_INGEST_SOURCE_NAME` | `ListenBrainz receiver` | ListenBrainz 接收记录的展示名称。 |
| `STATS_SUPPORTER_KEY` | 空 | 可选的离线 Ed25519 支持者密钥（`NS1.…`），通过 `cryptography` 纯本地验签、零出站请求；也可在**设置 > 支持者**中保存。 |
| `STATS_SUPPORTER_SHOW_HEADER` | `true` | 在数据库尚未保存显示偏好前，顶栏金唱片徽章与收听回顾纪念封章的默认开关状态。 |

环境变量在应用启动时解析。若 `STATS_API_TOKEN`、`STATS_READ_ONLY_TOKEN` 与 `LISTENBRAINZ_INGEST_TOKEN` 存在重复值，应用将拒绝启动。修改环境变量后请重启容器。
