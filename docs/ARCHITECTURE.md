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

- Mod 在 `On.RainWorld.Update` 的原方法执行后采样。它从进程管理器识别主菜单、暂停和剧情切换，在 Unity 游戏线程复制所需字段，网络线程独立序列化并发送。位置默认 10 Hz，房间、区域、暂停、死亡等变化触发额外样本。发送队列保留最新快照和一个会话结束通知。
- 服务只监听本机 UDP。按来源保存最新快照，丢弃同一会话的旧序号和已结束会话的数据。收到真实遥测时优先显示真实来源。浏览器 WebSocket 重连后立即收到完整状态。超过 1.5 秒为过期，6 秒为未连接。
- 地图层采用 `InstalledMapProvider`。它为每种使用到的 atlas 生成三张透明分层图，房间元数据和路线分别由本地的 map 与 world 文本提供。地图与世界数据的读取权限由本机安装决定。
- `InstalledDetails` 按浏览视口读取本机房间地形、管道、剧情生成和放置物，地图图层继续使用同一个坐标系。浏览模式返回标签、已定位的交通入口与重要 POI。详细模式补充矢量地形、成对管道、巢穴与放置物。
- 平铺底图从本机房间文件生成一张 SVG，按区域加载。分层和平铺都保留单一底图，放大时叠加透明地形线稿和细节标记。
- 区域内导航使用有向 BFS，拆开房间连接和出口坐标。跨区路线只通过两区均存在的同名业力门节点，地图高亮当前区域内的路线段。业力门的实时可通行状态未知。
- 浏览器分别管理底图和玩家标记。同一房间的身体坐标和管道格之间平滑移动，跟随相机以当帧标记为中心。换房无坐标时保留最后确认的点，恢复位置后切到新房间。暂停和断线会停止插值。
- 每个 WebSocket 可设置刷新上限。普通位置更新只发送期间的最新值，换房、管道状态和连接变化及时推送。
- 局域网监听地址需显式选择。HTTP API 和 WebSocket 可使用令牌，浏览器来源需匹配 Host 与协议。页面只读。

| 接口 | 用途 |
| --- | --- |
| `GET /api/health` | 地图版本、UDP 端口、收包统计 |
| `GET /api/state` | 最新完整状态与定位精度 |
| `GET /api/maps` | 可浏览的剧情与版本 |
| `GET /api/maps/{map_id}/regions` | 区域目录 |
| `GET /api/maps/{map_id}/regions/{code}` | 地图边界、房间、层级、管道与连接 |
| `GET /api/maps/{map_id}/regions/{code}/layers/{layer}.png` | 本地 atlas 的渲染图层 |
| `GET /api/maps/{map_id}/regions/{code}/layers/flat.svg` | 本机房间地形生成的平铺底图 |
| `GET /api/maps/{map_id}/regions/{code}/details?rooms=…&view=browse` | 一批可见房间的标签、入口和重要 POI。使用 `view=detail` 取地形、成对管道、巢穴、生成配置与放置物 |
| `GET /api/map-symbols` / `GET /map-symbols/{name}.png` | 本地缓存的图标目录与图像 |
| `GET /api/maps/{map_id}/search?q=...` | 搜索区域和房间 |
| `GET /api/route?map_id=…&region=…&start=…&target=…&target_region=…` | 路线。最近庇护所传 `@shelter`，跨区使用 `target_region` |
| `WS /ws/live` | 实时完整快照与连接状态 |
