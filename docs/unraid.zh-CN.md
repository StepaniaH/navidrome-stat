# Unraid 安装

[English](unraid.md) · [文档目录](README.zh-CN.md)

[Docker Manager 模板](../deploy/unraid/navidrome-stat.xml)默认使用 Docker Hub 上的 `stepaniah/navidrome-statistic:latest`（相同的多架构镜像也同步发布于 `ghcr.io/stepaniah/navidrome-stat:latest`）。Navidrome Stat 通过 HTTP/Subsonic API 连接 Navidrome，不需要挂载音乐库、Navidrome 数据库或 Docker socket。界面需要支持 Tailwind CSS 4 的现代浏览器（Chrome 111+、Safari 16.4+ 或 Firefox 128+）。

## 准备 appdata 与 `PUID`/`PGID`

在 Unraid 本机存储上指定独立目录（如 `/mnt/user/appdata/navidrome-stat`）。请勿将 SQLite 放在 SMB/NFS 共享目录中，也不要让两个实例共用同一目录。

当容器以 `root` 启动（Unraid 未覆盖 `--user` 时的默认行为）时，入口脚本会自动创建 `/data`、将目录所有权对齐至 `PUID:PGID`（默认 `1000:1000`，也可改为 Unraid 常用的 `99`/`100` 即 `nobody:users`），并在降权后启动服务。手动迁移 appdata 或 Unraid mover 移动目录前，请先停止容器。

## 从 Community Applications 安装

1. 打开 Unraid 的 **Apps** 标签页，搜索 **Navidrome Stat**（或打开 [Community Applications 页面](https://ca.unraid.net/apps/navidrome-stat-0xfttrp0mywwfl)）。
2. 点击 **Install**，核对下表字段，为 **Administrator token** 填入足够长的随机令牌后应用。
3. 如需随主机开机自启，在 Docker 页面为该容器打开 **Autostart**。

| 字段 | 默认值或操作 |
| --- | --- |
| Repository | `stepaniah/navidrome-statistic:latest`（也可改用 `ghcr.io/stepaniah/navidrome-stat:latest`） |
| Network | `bridge`；保持关闭特权模式 |
| WebUI | 主机端口 `39421` → 容器端口 `39421/tcp` |
| Appdata | `/mnt/user/appdata/navidrome-stat` → `/data`（读写） |
| Administrator token | 应用前为 `STATS_API_TOKEN` 填入足够长的随机值 |
| Database path | `/data/navidrome_stats.db`（Advanced View） |
| `PUID` / `PGID` | `1000` / `1000`（Advanced View；可按需改为 Unraid 的 `99` / `100`） |
| `LISTENBRAINZ_INGEST_TOKEN` | 可选，用于启用 `/1/submit-listens` 推送接收（Advanced View） |

若主机 `39421` 端口已被占用，只需修改主机端口，WebUI 快捷入口会自动跟随映射端口。留空 `STATS_API_TOKEN` 会关闭管理员登录校验。

### 手动安装模板

1. 从本仓库下载 [`navidrome-stat.xml`](../deploy/unraid/navidrome-stat.xml)。
2. 保存至 `/boot/config/plugins/dockerMan/templates-user/my-navidrome-stat.xml`（若已存在同名文件请另取文件名）。
3. 打开 **Docker > Add Container**，选择该模板，填入 **Administrator token** 并应用。
4. 按需启用 **Autostart**。

## 连接 Navidrome

打开容器 **WebUI**，使用 `STATS_API_TOKEN` 登录，进入**设置 > 连接**添加服务器，测试通过后启用保存。

请使用容器内可连通的地址（`localhost` 指向 Navidrome Stat 自身）。若 Navidrome 运行在同一台 Unraid 主机上，可填写主机局域网 IP 与 Navidrome 映射端口，或把两个容器加入同一个自定义 Docker 网络后使用容器名与内部端口（`4533`）。

模板不配置 `NAVIDROME_*` 环境变量回退，推荐统一通过设置页管理连接。每组来源仅运行一个实例。播放与单曲循环计数规则见[采集与统计口径](collection.zh-CN.md)。

## 访问控制、备份与存储

- **只读查看**：可在 Advanced View 中设置静态 **Viewer token**（`STATS_READ_ONLY_TOKEN`），或在**设置 > 隐私 > 只读访问令牌**中创建多个可单独撤销、可限定服务器或用户的托管只读令牌。
- **保护指标**：模板默认将 **Protect metrics** 设为 `true`，访问 `/metrics` 需要管理员认证。
- **HTTPS**：远程访问请配置 HTTPS 反向代理，并将 **Secure session cookie**（`SESSION_COOKIE_SECURE`）设为 `true`；纯 HTTP 访问保持 `false`。
- **支持者密钥**：可选的离线 Ed25519 支持者密钥（`NS1.…`）既可在 Advanced View 中填写，也可在**设置 > 支持者**中激活。
- **备份**：可随时在**设置 > 隐私 > 在线备份**中零停机下载一致的 `.tar.gz` 快照归档（按需包含 `secret.key`），或停止容器后归档整个 appdata 目录。详见[运维指南](operations.zh-CN.md#备份与恢复)与[隐私与数据安全](privacy.zh-CN.md)。
- **模板安全**：Unraid 会将填写的环境变量保存在容器 XML 模板与 Docker 配置中，请妥善保管启动盘备份。

## 更新与恢复

1. 查看[发布说明](https://github.com/StepaniaH/navidrome-stat/releases)并先执行在线备份（或停机归档 appdata）。
2. 在 Unraid Docker 页面更新容器，保留原有 appdata 映射与令牌配置。
3. 登录后在页脚或**设置 > 关于**核对版本，确认采集恢复正常。

如需固定版本，可将 **Repository** 改为具体版本标签（如 `stepaniah/navidrome-statistic:v0.10.0`）。跨数据库结构迁移回滚时，请先停止容器，同时恢复旧镜像标签及更新前的备份。

## 验证安装

| 检查项 | 预期结果 |
| --- | --- |
| 在无痕窗口打开 WebUI | 弹出登录框；使用 `STATS_API_TOKEN` 可进入仪表盘与设置 |
| `GET /health` | 返回 `{"status":"ok"}`（镜像内置 `HEALTHCHECK` 同步监控） |
| `GET /health/ready` | 数据库为 `ok`；添加启用的服务器并轮询成功后整体转为 `ok` |
| 添加连接并播放音乐 | 正在播放实时更新，达到阈值后记录播放 |
| 保留 appdata 重建容器 | 已保存连接与历史统计完好保留 |
