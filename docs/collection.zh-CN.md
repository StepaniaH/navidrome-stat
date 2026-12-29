# 采集与统计口径

[English](collection.md) · [文档目录](README.zh-CN.md)

默认情况下，Navidrome Stat 通过轮询 Navidrome 的 `getNowPlaying` 接口收集客户端上报的播放活动。覆盖范围取决于播放器是否向 Navidrome 上报状态，离线播放或未上报的播放不会进入轮询。每组数据源请仅运行一个采集实例。

## 播放与单曲循环计数方式

单首曲目的累计有效播放时长达到 `PLAY_THRESHOLD_SEC`（默认 `30` 秒）时计为一次播放，暂停或暂时消失的时间不计入时长。两次成功活跃轮询之间如果间隔超过有效推断上限（`MAX_INFERRED_INTERVAL_SEC` 与 `2 × POLL_INTERVAL` 中的较大值），该空窗不计入时长，并把保存时长标记为下限。达到阈值后会写入持久化检查点，后续检查点与会话结算只更新同一条记录，不会重复计数。

当服务器声明支持 OpenSubsonic `playbackReport` 扩展时，播放位置与终态（`stopped`/`expired`）可提升时长精度，并在曲目停止后立即结算。

**单曲循环计数**：在支持 `playbackReport` 时，若正在播放的曲目已达到播放阈值、随后播放进度回绕到曲目开头附近（单曲循环），会话追踪器会自动结算上一遍播放并立即开启新会话，不再把连续单曲循环合并为一次播放。

未达到 `PLAY_THRESHOLD_SEC` 即结束的会话会单独记录为短播放尝试，并汇总在“最近播放”的信息弹窗中（安装前回填与原生历史导入不属于实时采集会话，不计入该比例）。

## 合作艺人

采集器会保存 OpenSubsonic 返回的结构化 `artists` 数组（含名称与 ID）。若 `getNowPlaying` 缺少该列表，会调用 `getSong` 补查并按来源缓存在内存中，不阻塞播放采集。ListenBrainz 接收器会优先读取 `additional_info.artist_names`（长度一致时配对 `artist_mbids`），缺失时回退读取负载中的 `track_metadata.mbid_mapping.artists`。

在**设置 > 偏好 > 合作艺人**中选择**分别显示**即可为每位合作艺人各计一次播放，同时保持全局播放次数与总时长不变。详见[艺人归属](artist-attribution.zh-CN.md)与[补齐艺人名单](operations.zh-CN.md#补齐艺人名单)。

## 恢复安装前的收听历史

可在已保存服务器上可选填写一个 Navidrome 智能播放列表 ID（`.nsp`，如“最近播放”）。服务按 `BACKFILL_INTERVAL_SEC` 周期调用 `getPlaylist`，按曲目的最后播放时间导入一条历史记录（收听时长与转码状态保持未知）。重复运行幂等无重复，已被实时轮询覆盖的区间（减去 `BACKFILL_CUTOFF_MARGIN_SEC`）会自动跳过，绝不虚构历史播放次数。

## 实验性 `getSongHistory` 导入器

针对 Navidrome 提案接口 `getSongHistory`（[PR #5650](https://github.com/navidrome/navidrome/pull/5650)）的启动能力探测与原生导入默认由 `SONG_HISTORY_ENABLED=false` 关闭，避免向标准 Navidrome 服务器发出无效探测。仅在运行包含该接口的 Navidrome 构建时开启 `SONG_HISTORY_ENABLED=true`（可通过 `SONG_HISTORY_PAGE_SIZE` 与 `SONG_HISTORY_MAX_EVENTS_PER_RUN` 调整分页与单次上限）。

## 通过 ListenBrainz 推送采集

配置 `LISTENBRAINZ_INGEST_TOKEN`（须与仪表盘令牌不同），将 Navidrome 的 [`ListenBrainz.BaseURL`](https://www.navidrome.org/docs/usage/features/scrobbling/)（或 `ND_LISTENBRAINZ_BASEURL`）指向 `http://navidrome-stat:39421/1/`，并在 Navidrome 用户的 ListenBrainz 设置中填入该令牌：

- **多用户与单用户模式**：留空 `LISTENBRAINZ_INGEST_USERNAME` 时，按每条提交自带的 `user_name` 归属（支持多用户推送）；设置 `LISTENBRAINZ_INGEST_USERNAME` 则统一写入或覆盖为该用户名。
- **持久收听（`single`、`import`）**：按来源、用户名、时间戳、录音与发行标识对完全相同的重试自动去重；提交包含 `additional_info.duration_ms` 或 `duration` 时记为已上报时长，并提取 `additional_info.artist_names`（或回退 `mbid_mapping.artists`）；转码状态保持未知。
- **实时 `playing_now`**：缓存在带容量上限和 TTL 的内存中以驱动仪表盘“正在播放”，收到对应 `single` 提交或到期后自动清除，绝不写入 `play_history`。
- **封面回退**：若同时配置了单个 Navidrome 连接，ListenBrainz 专辑条目会自动借用该连接解析封面。

轮询、智能播放列表回填、原生历史导入与 ListenBrainz 推送彼此独立，跨方式不会自动去重；除非有意保留两份记录，否则不要为同一用户同时开启实时轮询与 ListenBrainz 推送。

## 时长显示口径

在详情抽屉与 `/history` 中，直接上报时长无前缀，`≈` 表示轮询估算，`≥` 表示已确认下限，`—` 表示未记录时长。缺失时长的记录仍计入播放次数，对收听时长贡献为 0 秒。
