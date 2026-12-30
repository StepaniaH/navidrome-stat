# 隐私与数据安全

[English](privacy.md) · [文档目录](README.zh-CN.md)

Navidrome Stat 将收听活动保存在本地 SQLite 数据库中，用于汇总不同 Navidrome 服务器、客户端和设备的播放记录。本页说明应用存储了哪些数据、如何保护凭据与会话，以及部署者需要关注的隐私边界。

## 存储的数据

SQLite 数据库可能包含：

- Navidrome 用户名；
- 曲目、艺人、专辑 ID，以及标题、艺人署名、结构化艺人列表与专辑名；
- 客户端名称与转码状态；
- 播放时间戳与已记录的收听时长；
- Navidrome 服务器标识与显示名称；
- 计入统计的播放记录以及未达阈值的短播放尝试；
- 保留策略、活跃会话检查点、托管只读令牌的 `SHA-256` 哈希与脱敏预览、会话代次计数器，以及用于幂等导入的稳定记录标识。

通过应用代理加载的封面图会缓存在数据卷内带容量上限的缓存目录中。该目录仅保存界面请求过的封面，可随时安全清空，不包含在 SQLite 备份内。

上述字段组合在一起能够反映个人收听习惯，应作为敏感数据妥善保管。

## Navidrome 凭据

通过 `NAVIDROME_URL`、`NAVIDROME_USER`、`NAVIDROME_PASS` 传入的凭据仅驻留在进程环境与内存中。通过**设置 > 连接**（或 `/api/source/config`）保存的密码及存入数据库的支持者密钥均会使用 AES-256-GCM 静态加密，密钥存放在数据库旁的每实例独立文件 `secret.key` 中。迁移主机时请将 `secret.key` 与数据库一并备份；如果仅恢复数据库文件，全部收听历史仍完整可用，只需在设置页重新输入已保存服务器的密码并重新激活或清除数据库中保存的支持者密钥。

设置接口会向管理员返回已配置的 URL 与用户名，但绝不返回已保存密码。连接测试与 `/api/diagnostics` 只返回稳定故障分类而非上游原始异常文本；`/api/diagnostics` 仅包含聚合计数，不包含 URL、用户名、密码、来源 ID 或播放元数据。

在 Unraid 上，Docker Manager 中填写的环境变量（如 `STATS_API_TOKEN`）会明文保存在容器 XML 模板与 Docker 配置中，输入遮罩仅在屏幕上隐藏字符，请妥善保护模板与启动盘备份。

Subsonic API 认证依赖 URL 查询参数（`u`、`t`、`s`）。Navidrome Stat 不会记录上游请求 URL，但反向代理与 Navidrome 本身可能开启访问日志，请确保这些系统不保留或外泄认证参数。

## 认证、只读令牌与会话安全

- **`STATS_API_TOKEN`**：授予完整管理员权限，可访问所有数据、连接管理、在线备份、只读令牌管理、保留策略、导入导出、删除、OpenAPI 文档及受保护的 `/metrics`。
- **`STATS_READ_ONLY_TOKEN`**：静态只读查看令牌，仅可浏览仪表盘、`/history`、`/review` 及相关封面，可选配后端强制生效的 `STATS_READ_ONLY_SOURCE_ID` 与 `STATS_READ_ONLY_USERNAME` 范围限制。
- **托管只读访问令牌**（**设置 > 隐私 > 只读访问令牌**，`/api/auth/viewer-tokens`）：配置 `STATS_API_TOKEN` 后，管理员可在界面中创建多个带名称标签的只读令牌（`nsv_…`），并按需限定服务器 ID 和/或用户名。完整密钥仅在创建时展示一次，数据库中仅存储 `SHA-256` 哈希与脱敏预览。撤销令牌后，基于该令牌建立的所有会话会立即失效。
- **可过期、可撤销的 `v2` 签名会话与 CSRF 防护**：浏览器登录会签发有效期 30 天的 `HttpOnly`、`SameSite=Lax` 的 `v2` 签名 Cookie（HTTPS 环境下请设置 `SESSION_COOKIE_SECURE=true`）。Cookie 绑定数据库中的 `session_generation` 代次，调用 `POST /api/auth/sessions/revoke` 可立即吊销全部活跃浏览器会话。对通过 Cookie 认证的状态变更请求（`POST`、`PUT`、`PATCH`、`DELETE`），服务端会校验 `Origin` 与 `Sec-Fetch-Site` 请求头以拦截跨站请求伪造（`Authorization: Bearer` 请求不受影响）。
- **令牌隔离**：管理员、静态查看者与 ListenBrainz 采集令牌必须各不相同，检测到重复值时应用会在启动阶段拒绝运行。
- **匿名模式**：未配置管理员令牌、静态查看者令牌且未创建任何托管只读令牌时，所有仪表盘与管理接口均无需登录即可访问，仅适用于完全可信的私密内网。

## 保留期、在线热备份与按用户管理

收听记录默认永久保留。保存 **1–3,650 天**（最长 10 年，界面提供 90 天、1 年、2 年、3 年快捷预设）的有限保留策略后，服务会在启动与后台维护时自动清理超期记录。保存前和点击**立即应用**前均会预览影响条数并要求确认；若期间其他会话修改了策略，清理会安全中止（`409`）。清理删除行后不自动执行 SQLite `VACUUM`，空闲页由 SQLite 内部复用，文件体积不会自动缩小。

**零停机在线热备份**（**设置 > 隐私 > 在线备份** / `GET /api/privacy/backup?include_secret_key=false|true`）利用 SQLite 在线备份 API 生成一致、WAL 安全的 `.tar.gz` 快照归档，无需停止采集服务。默认不包含 `secret.key`，仅在归档存放位置足够安全时勾选**包含加密密钥（`secret.key`）**。离线卷备份与恢复完整性验证步骤见[运维指南](operations.zh-CN.md#备份与恢复)。

**按用户导出、导入与删除**：格式 v5 导出包含稳定记录 ID、归一化 `SHA-256` 指纹、时长质量标记与结构化艺人列表（如有）；v1–v4 归档仍可正常导入。删除用户数据时，会立即丢弃该用户在内存中的活跃会话（含 ListenBrainz `playing_now` 条目）、拦截排队中的写入，并写入按 `SHA-256` 摘要索引的删除截止位点（不含明文用户名或曲目信息），防止后续回填把已删记录重新导入。

## ListenBrainz 推送接收

配置 `LISTENBRAINZ_INGEST_TOKEN` 即可启用 ListenBrainz 兼容接口（`/1/validate-token`、`/1/submit-listens`），服务端会在读取请求体之前校验 `Authorization: Token` 请求头：

- **多用户与单用户模式**：省略 `LISTENBRAINZ_INGEST_USERNAME` 时，接收器按每条记录自带的 `user_name` 归属用户；若配置了 `LISTENBRAINZ_INGEST_USERNAME`，则统一作为默认/覆盖用户名写入。
- **持久收听（`single`、`import`）**：保存曲目元数据、时间戳、提交的 `duration_ms` / `duration`（存在时记为已上报时长），以及 `additional_info.artist_names`（缺失时回退至 `track_metadata.mbid_mapping.artists`）；转码状态保持未知。完全相同的重试会按来源、用户名、时间戳、录音与发行标识去重。
- **临时 `playing_now` 状态**：仅缓存在带容量上限和 TTL 的内存存储中，用于驱动仪表盘实时“正在播放”，绝不写入 `play_history`。条目到期或收到对应的 `single` 提交后会自动清除。

## 浏览器行为与离线分享海报

- **纯本地浏览器偏好**：界面语言、主题模式与配色、自定义主题色、时区、合作艺人归属（`navidrome-artist-mode`）、日均计算方式（`navidrome-daily-average-mode`）、最近播放列显示以及减少动效均保存在 `localStorage` 中。主题 JSON 导入导出在浏览器本地完成，不上传服务器；“跟随系统”模式仅读取浏览器的 `prefers-color-scheme` 媒体查询。
- **离线收听回顾分享图**：`/review` 生成的 `1080×1350` PNG 分享海报完全在浏览器本地通过 HTML5 `<canvas>` 绘制，零上传、零外部请求。默认隐藏用户名、服务器 ID、时区与访问域名；仅在手动勾选“在卡片上显示用户名”后才会绘制用户名。
- **零遥测与本地资源**：所有脚本、样式和图表库均随应用本地分发，不加载公网 CDN，不含任何分析统计或遥测代码。发布容器默认关闭 Uvicorn 访问日志，避免将筛选参数、用户名和分享链接写入容器日志；客户端详情通过 `POST` 请求体提交，不会出现在 URL 或浏览器历史中。

## 可选支持者密钥

激活可选的离线支持者密钥（`NS1.…`）时，应用会调用基于 OpenSSL 的 `cryptography` 库与内置公钥在本地完成 Ed25519 验签，全程零出站网络请求。在**设置 > 支持者**中保存的密钥使用 `secret.key` 加密存于 `schema_meta`。`/api/about` 仅暴露不含敏感信息的激活状态/档位/日期/展示开关摘要；脱敏预览（`key_preview`、`order_preview`）仅限管理员访问 `/api/supporter*`，原始密钥绝不会通过接口返回或写入浏览器存储。

## 部署检查清单

- 告知家庭或服务器成员正在收集哪些播放活动以及保留周期。
- 只要实例可能暴露在私密内网之外，就应配置 `STATS_API_TOKEN`，并为共享屏幕或只读用户签发限定范围的托管只读令牌。
- 将 `.env`、SQLite 文件、`secret.key`、Docker 数据卷、在线备份和 JSON 导出文件视为敏感凭据妥善保管。
- 远程访问请部署 HTTPS 反向代理并开启 `SESSION_COOKIE_SECURE=true`。
- 提交 Issue、截图和故障报告时务必使用合成或脱敏数据。
