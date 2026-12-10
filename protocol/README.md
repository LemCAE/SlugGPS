# Telemetry v1

UDP 接收地址默认为 `127.0.0.1:8766`。每个数据报都是 UTF-8 JSON，限制 8 KiB 和 8 名玩家。见 [JSON Schema](telemetry.schema.json) 与 [示例](examples.json)。

| 字段 | 含义 |
| --- | --- |
| `protocol_version` | 整数 1。不同版本拒绝，新增可选字段可忽略 |
| `type` | `hello`、`snapshot`、`creatures_snapshot` 或 `session_end` |
| `source` | `game` 或 `simulator` |
| `session_id` / `sequence` | 每次游戏会话使用唯一 ID。玩家流与生物流各自按严格递增序号传输 |
| `session_started_ms` | 会话开始的 Unix 毫秒数，发送者进程中严格递增。用于识别此前没收到过的更老会话 |
| `status` | `loading`、`playing`、`paused`、`hibernating`、`menu`、`ended`。`hibernating` 仅用于玩家快照 |
| `game_version`、`game_mode`、`campaign`、`region` | 游戏版本、模式、剧情和区域。不可知时为空 |
| `map_variant` | 已确认的地图变体 `base` 或 `downpour` |
| `cycle`、`rain_remaining_seconds`、`rain_state`、`karma`、`karma_cap`、`shelter` | 可用的游戏状态。业力沿用游戏内部从 0 开始的值，界面显示时加 1 |
| `players` | 每条快照包含完整列表。玩家局部坐标为游戏单位，宽高为地形格 |
| `players[].is_local` | 本地身份为 true，已确认的联机同伴为 false，无法确认时可为空 |
| `players[].shortcut_tile_x` / `shortcut_tile_y` | 当前房间内管道运输格。换房候场期间省略 |
| `frame_id` / `scope` | `creatures_snapshot` 的作用域帧号与作用域（`realized`、`abstract` 或 `all`） |
| `part_index` / `part_count` / `complete` / `truncated` | 分片索引与总片数（上限 32）、是否完整帧、是否因采集预算截断 |
| `creatures` | 动态生物列表。`x/y` 为游戏单位，`vx/vy` 为游戏单位/秒，`precision` 为 `precise`、`tile`、`room` 或 `unavailable` |

每条玩家快照可独立恢复最新位置，因此服务重启或丢失 `hello` 后无需等待新游戏会话。`creatures_snapshot` 独立于玩家快照，按 `(source, session_id, scope, frame_id)` 重组分片，不会覆盖玩家位置或触发新会话；单个分片丢失时不删除上一完整帧的存活生物，空列表代表该作用域当前无生物。未知可选字段忽略。管道格与身体的 `x/y` 分开传输。

HTTP 和 WebSocket 输出为 `{connection, age_seconds, telemetry, map_id, creatures_state}`。单个玩家可含 `mapping.precision` 为 `position`、`shortcut`、`held`、`room` 或 `unavailable`，有定位时附 `[y,x]` 点和层号。雨眠和梦境界面沿用上次玩家快照，可信的地图坐标标为 `held`，此时没有实时降雨或生物数据。每个生物含 `mapping.precision`（`precise`、`tile`、`room` 或 `unavailable`），仅当坐标可信时附带 `point`、`layer` 与 `vx/vy`。WebSocket 可通过 `?hz=2` 至 `?hz=30` 限制普通位置更新频率，状态切换即时推送。

配置令牌时，HTTP 使用 `Authorization: Bearer <token>`。WebSocket 握手可传 `sluggps.v1` 与 `token.<token>` 两个子协议。服务只回选 `sluggps.v1`。
