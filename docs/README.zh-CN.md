# 文档目录

[English](README.md) · [项目简介](../README.zh-CN.md)

## 安装与运行

- [Docker 部署](deployment.zh-CN.md)：从 Docker Hub 或 GHCR 部署镜像、连接服务器与持久化数据。
- [Unraid 安装](unraid.zh-CN.md)：安装 Docker Manager 模板、配置 `PUID`/`PGID` 与访问令牌，以及升级回滚。
- [配置参考](configuration.zh-CN.md)：环境变量、默认值、取值范围与访问控制。
- [运维指南](operations.zh-CN.md)：日志、零停机在线热备份、离线卷恢复、补齐艺人元数据与故障排查。

## 查看与管理收听数据

- [使用指南](usage.zh-CN.md)：筛选、音乐优先榜单、实体详情抽屉、收听回顾、离线分享海报与主题外观。
- [采集与统计口径](collection.zh-CN.md)：播放阈值、单曲循环计数、时长质量、历史回填与 ListenBrainz 推送采集。
- [艺人归属](artist-attribution.zh-CN.md)：合作艺人的合并与分别计数规则。
- [交叉分析与详情视图](data-relations.zh-CN.md)：交叉分析分组、周期对比与详情抽屉联动。
- [隐私与数据安全](privacy.zh-CN.md)：存储数据、保留期、托管只读令牌、会话安全、在线备份与浏览器行为。

## 项目参考

- [兼容性政策（英文）](compat.md)
- [变更记录（英文）](../CHANGELOG.md)
- [安全政策（英文）](../SECURITY.md)
- [贡献指南（英文）](../CONTRIBUTING.md)
- [添加界面语言（英文）](translations.md)

应用运行后可通过 `/docs`（英文，或 `/redoc`）查看可搜索的 API 文档，`/openapi.json` 提供接口结构。启用认证时需要管理员权限；设置 `OPENAPI_ENABLED=false` 可关闭这些路由。
