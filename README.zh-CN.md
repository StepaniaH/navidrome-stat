<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/icon-dark.svg">
    <img src="assets/icon.svg" width="96" height="96" alt="Navidrome Stat">
  </picture>
</p>

# Navidrome Stat

自托管的 Navidrome 收听统计面板，将不同 Subsonic 兼容客户端与服务器的播放活动沉淀到本地 SQLite，提供音乐优先排行、交叉分析图表、月度/年度收听回顾与纯本地离线分享海报。

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/StepaniaH/navidrome-stat)](https://github.com/StepaniaH/navidrome-stat/releases)
[![Tests](https://github.com/StepaniaH/navidrome-stat/actions/workflows/tests.yml/badge.svg)](https://github.com/StepaniaH/navidrome-stat/actions/workflows/tests.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/stepaniah/navidrome-statistic)](https://hub.docker.com/r/stepaniah/navidrome-statistic)
[![Unraid Community Apps](https://img.shields.io/badge/Unraid-Community_Apps-F15A2C?logo=unraid&logoColor=white)](https://ca.unraid.net/apps/navidrome-stat-0xfttrp0mywwfl)

[English](README.md) · [简体中文](README.zh-CN.md)

[项目官网](https://navidrome-stat.stepaniah.me/?lang=zh-CN) · [快速开始](#快速开始) · [文档中心](docs/README.zh-CN.md) · [配置参考](docs/configuration.zh-CN.md) · [支持者与赞助](#支持者与赞助)

<p align="center">
  <img src="assets/screenshots/dashboard-frappe-top.png" alt="Navidrome Stat 仪表盘：正在播放、总览指标、热门艺人/专辑/曲目排行与客户端统计">
</p>

## 核心特性

- **音乐优先仪表盘与全实体下钻**：汇总实时正在播放、四栏细线总览台账（总播放、累计收听、曲库涉猎广度与收听完整率/直出特征），并排展示带首名封套阶梯与曲目广度的**热门艺人**、**热门专辑**与**热门曲目**；点击艺人、专辑、曲目（支持一键跳转所属艺人/专辑）或客户端均可打开带范围的详情抽屉（[使用指南](docs/usage.zh-CN.md)）。
- **音频链路、设备接力与 2×2 交叉观测**：集成紧凑**客户端与音频链路**分布、**24 小时设备接力**多客户端面积流、每日趋势、周时热力图，以及 2×2 **交叉分析**视图（**品味象限**散点图、**收听潮汐**堆叠流、支持切换 `× 时段` / `× 客户端` / `× 音频链路` 的交叉矩阵，与**周期迁徙**哑铃图）（[交叉分析与详情视图](docs/data-relations.zh-CN.md)）。
- **收听回顾与双折黑胶分享海报**：支持按自然月或自然年回顾并自动定位至最近有记录的年份，内置服务器/用户筛选、次数/时长切换、收听特征志（前五集中度、同专辑连播 3 首以上的专辑连听、收听完整率、峰值作息时段）、**全年 365 天收听织锦**、月度趋势与**月度榜首艺人**、统一 **7 × 24 周时作息矩阵**，以及纯浏览器本地渲染的 `1080×1350` 双折内页风 PNG 分享海报（[使用指南](docs/usage.zh-CN.md)）。
- **精准采集与合作艺人归属**：借助 OpenSubsonic `playbackReport` 精准拆分单曲循环，支持合作艺人合并或分别计数（[艺人归属](docs/artist-attribution.zh-CN.md)），并内置多用户 ListenBrainz 推送与实时 `playing_now`（[采集与统计口径](docs/collection.zh-CN.md)）。
- **隐私安全与零停机运维**：可过期可撤销会话与 CSRF 防护、可限定范围的托管只读令牌、1–3,650 天自动保留策略、按用户 JSON 导出/导入/删除、零停机在线 `.tar.gz` 热备份及 Web 在线补齐艺人（[隐私与数据安全](docs/privacy.zh-CN.md) · [运维指南](docs/operations.zh-CN.md)）。
- **100% 本地分发与高度定制**：8 种按需懒加载界面语言、18 套深浅色预设主题（9 套配色家族 + 自定义色值），全程零公网 CDN、零遥测。

<details>
<summary>更多界面截图（合成示例数据）</summary>

<br>

| | |
| --- | --- |
| <img src="assets/screenshots/listening-review.png" alt="年度收听回顾：特征志台账、365 天收听织锦、月度趋势与榜首艺人、7×24 周时作息矩阵及热门榜单"> | <img src="assets/screenshots/review-share-card.png" alt="纯本地生成的 1080×1350 双折黑胶内页风收听回顾 PNG 分享海报"> |
| <img src="assets/screenshots/dashboard-frappe-rankings.png" alt="服务器来源分布与带封面的最近播放记录表"> | <img src="assets/screenshots/dashboard-frappe-charts.png" alt="客户端与音频链路、24 小时设备接力面积流、每日趋势与周时热力图"> |
| <img src="assets/screenshots/data-relations.png" alt="2×2 交叉分析：品味象限散点、收听潮汐流、时段/客户端切换矩阵与周期迁徙哑铃图"> | <img src="assets/screenshots/client-detail.png" alt="实体详情抽屉：趋势图、排名变化、热门曲目与最近播放"> |
| <img src="assets/screenshots/theme-settings.png" alt="主题模式、配色家族与高级自定义颜色"> | |

</details>

## 快速开始

多架构（`linux/amd64`、`linux/arm64`）容器镜像同步发布至两大仓库：

- **Docker Hub**：[`stepaniah/navidrome-statistic`](https://hub.docker.com/r/stepaniah/navidrome-statistic)
- **GitHub Container Registry (GHCR)**：[`ghcr.io/stepaniah/navidrome-stat`](https://github.com/StepaniaH/navidrome-stat/pkgs/container/navidrome-stat)

`latest` 跟随稳定版更新；如需固定版本，可使用具体[版本标签](https://github.com/StepaniaH/navidrome-stat/releases)或镜像摘要。

新建目录并创建 `.env`，填入 Navidrome 账户与足够长的随机管理员令牌：

```dotenv
NAVIDROME_URL=https://navidrome.example.invalid
NAVIDROME_USER=example_user
NAVIDROME_PASS=replace-with-your-navidrome-password
STATS_API_TOKEN=replace-with-a-long-random-token
```

在同一目录保存 `compose.yaml`：

```yaml
services:
  navidrome-stat:
    image: stepaniah/navidrome-statistic:latest
    # 或使用 GHCR 镜像：ghcr.io/stepaniah/navidrome-stat:latest
    container_name: navidrome-stat
    restart: unless-stopped
    ports:
      - "39421:39421"
    volumes:
      - navidrome-stat-data:/data
    environment:
      DATABASE_URL: /data/navidrome_stats.db
      NAVIDROME_URL: ${NAVIDROME_URL:?Set NAVIDROME_URL in .env}
      NAVIDROME_USER: ${NAVIDROME_USER:?Set NAVIDROME_USER in .env}
      NAVIDROME_PASS: ${NAVIDROME_PASS:?Set NAVIDROME_PASS in .env}
      STATS_API_TOKEN: ${STATS_API_TOKEN:?Set STATS_API_TOKEN in .env}

volumes:
  navidrome-stat-data:
```

```bash
docker compose up -d
```

访问 `http://localhost:39421` 并使用 `STATS_API_TOKEN` 登录。可在**设置 > 连接**中添加更多服务器（存在已保存服务器后，将自动接管环境变量回退配置）。若挂载宿主机目录，可省略 `user:` 并通过 `PUID`/`PGID` 自动对齐 `/data` 权限。

每组数据源仅运行单实例，SQLite 请存放于本机存储，远程访问请前置 HTTPS 反向代理（[部署指南](docs/deployment.zh-CN.md) · [采集与统计口径](docs/collection.zh-CN.md)）。

### Unraid

已上架 [Unraid Community Applications](https://ca.unraid.net/apps/navidrome-stat-0xfttrp0mywwfl)（在 **Apps（应用）** 中搜索 `navidrome-stat` → **StepaniaH's Repository**）。`PUID`/`PGID`、存储路径、令牌与升级步骤见 [Unraid 安装指南](docs/unraid.zh-CN.md)。

## 文档

查看完整[文档中心](docs/README.zh-CN.md)，或直接阅读对应指南：

| 主题 | 文档 |
| --- | --- |
| 部署与运维 | [部署指南](docs/deployment.zh-CN.md) · [Unraid 安装指南](docs/unraid.zh-CN.md) · [配置参考](docs/configuration.zh-CN.md) · [运维指南](docs/operations.zh-CN.md) |
| 统计与口径 | [使用指南](docs/usage.zh-CN.md) · [采集与统计口径](docs/collection.zh-CN.md) · [艺人归属](docs/artist-attribution.zh-CN.md) · [交叉分析与详情视图](docs/data-relations.zh-CN.md) |
| 兼容与多语言 | [兼容性政策（英文）](docs/compat.md) · [多语言贡献（英文）](docs/translations.md) |
| 安全与协作 | [隐私与数据安全](docs/privacy.zh-CN.md) · [安全政策（英文）](SECURITY.md) · [贡献指南（英文）](CONTRIBUTING.md) · [GitHub Issues](https://github.com/StepaniaH/navidrome-stat/issues) |

## 支持者与赞助

衷心感谢来自**捷克**的首位海外支持者——这份跨越国界的认可直接促成并推动了整个 `v0.10.0` 的全面打磨与升级！

Navidrome Stat 的全部功能永久保持 MIT 开源、无功能锁、零遥测。如果它让你的自托管音乐库更有乐趣，你可以通过以下方式支持独立维护：

- 可选的一次性离线[**支持者密钥（Supporter Key，`NS1.…`）**](https://navidrome-stat.stepaniah.me/?lang=zh-CN#support)：纯本地 Ed25519 离线验签、零出站请求，点亮后将在全部 18 套主题与自定义配色中呈现黑胶金唱片典藏铭牌、顶栏徽章与收听回顾纪念封章。
- 在 [**Ko-fi**](https://ko-fi.com/stepaniah) 请作者喝杯咖啡。

如果你希望在自愿展示的**社区支持者致谢墙**留下自己的代号或主页，或希望以团队/产品身份赞助 Navidrome Stat，欢迎随时来信：<a href="mailto:StepaniaH0907@gmail.com?subject=Supporting%20Navidrome%20Stat">StepaniaH0907@gmail.com</a>。

## 许可证

[MIT](LICENSE) © 2026 StepaniaH。随应用分发的 Tailwind CSS 与 Apache ECharts 在 `src/static/vendor/` 中保留各自的许可证与声明。

[项目官网](https://navidrome-stat.stepaniah.me/?lang=zh-CN) · [变更记录](CHANGELOG.md) · [安全政策（英文）](SECURITY.md) · [贡献指南（英文）](CONTRIBUTING.md) · [支持项目](https://navidrome-stat.stepaniah.me/?lang=zh-CN#support) · [Ko-fi](https://ko-fi.com/stepaniah)
