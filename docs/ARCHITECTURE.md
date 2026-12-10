# 架构

```mermaid
flowchart LR
    RW["Rain World"] --> MOD["Remix / SlugGPS Telemetry"]
    MOD -->|"UDP 127.0.0.1:8766"| S["FastAPI 会话与定位"]
    A["已安装的地图 atlas · 房间与世界文件"] --> M["InstalledMapProvider"]
    M --> S
    S -->|"同源 HTTP / WebSocket"| B["Leaflet 地图"]
    T["独立模拟器"] -->|"相同 UDP 协议"| S
```

- Mod 在 `On.RainWorld.Update` 的原方法执行后采样。`Plugin` 从进程管理器识别主菜单、暂停和剧情切换，在 Unity 游戏线程复制玩家字段；`CreatureTracker` 独立采集已实体化生物（默认 10 Hz）与当前区域抽象生物（默认 2 Hz），仅在游戏线程读取房间、体块、快捷管道与抽象世界状态，不强制加载房间。后台 `Sender` 优先发送玩家快照，并将生物数据按 6400 字节上限分片为 `creatures_snapshot` 发送（支持最多 32 片），较旧的未发送生物批次会被新帧直接替换。
- 服务只监听本机 UDP。`Sessions` 按来源保存最新玩家快照，丢弃同一会话的旧序号和已结束会话的数据；`CreatureStore` 独立按 `(source, session_id, scope, frame_id)` 重组生物分片，不覆盖玩家状态也不触发新会话。丢失单个分片时保留上一完整帧的存活生物，过期或超时分片仅计入诊断统计；实体坐标复用 `InstalledMapProvider` 缓存元数据投影，区域、剧情、版本或房间尺寸不匹配时不绘制虚假位置。
- 浏览器分别管理底图、玩家标记、静态细节和 `LiveCreatureLayer`。实时生物图层默认关闭，复用原生生物图标并区分实体化、抽象、管道、死亡与过期状态；区域总览显示房间数量徽章，房间细节按实体 ID 复用 Leaflet Marker，同房间内连续物理位置平滑补间，暂停、换房或管道期停止插值，支持速度方向箭头、有界分房轨迹与可折叠的当前房间生物统计。
- 每个 WebSocket 可设置刷新上限。普通位置更新只发送期间的最新值，换房、管道状态和连接变化及时推送。
- 局域网监听地址需显式选择。HTTP API 和 WebSocket 可使用令牌，浏览器来源需匹配 Host 与协议。页面只读。

| 接口 | 用途 |
| --- | --- |
| `GET /api/health` | 地图版本、UDP 端口、收包统计及 `creatures` 接收/分片/截断诊断 |
| `GET /api/state` | 最新完整玩家状态、定位精度与 `creatures_state` 动态生物状态 |
| `GET /api/maps` | 可浏览的剧情与版本 |
| `GET /api/maps/{map_id}/regions` | 区域目录 |
| `GET /api/maps/{map_id}/regions/{code}` | 地图边界、房间、层级、管道与连接 |
| `GET /api/maps/{map_id}/regions/{code}/layers/{layer}.png` | 本地 atlas 的渲染图层 |
| `GET /api/maps/{map_id}/regions/{code}/layers/flat.svg` | 本机房间地形生成的平铺底图 |
| `GET /api/maps/{map_id}/regions/{code}/details?rooms=…&view=browse` | 一批可见房间的标签、入口和重要 POI。使用 `view=detail` 取地形、成对管道、巢穴、生成配置与放置物 |
| `GET /api/map-symbols` / `GET /map-symbols/{name}.png` | 本地缓存的图标目录与图像 |
| `GET /api/maps/{map_id}/search?q=...` | 搜索区域和房间 |
| `GET /api/route?map_id=…&region=…&start=…&target=…&target_region=…` | 路线。最近庇护所传 `@shelter`，跨区使用 `target_region` |
| `GET /api/route?mode=experimental&…` | 可选的 [证据式跨房间规划](ROUTE_PLANNER.md)，支持房间、槽位和位置目标 |
| `WS /ws/live` | 实时完整快照与连接状态 |
