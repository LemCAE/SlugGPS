# 开发进度

## 第三阶段 · 实时生物雷达

- 依据本机 Rain World v1.11.8 `Assembly-CSharp.dll` 反编译结果（保留在 `runtime/research/phase3/`）完成 `CreatureTracker` 与 `Sender` 分片扩展，支持已实体化生物（10 Hz）、当前区域抽象生物（2 Hz）、稳定 `EntityID`、身体主块 `mainBodyChunk` 锚点、快捷管道格、巢穴、速度、变种与可选关系提示，并排除玩家及 Rain Meadow 远端玩家化身。
- 扩展协议至 `creatures_snapshot`（保留 `protocol_version: 1` 与旧版玩家 `snapshot` 完全兼容），更新 `protocol/telemetry.schema.json`、`protocol/examples.json`、`protocol/README.md` 与 `tools/simulator.py`。
- 新增 `server/app/creatures.py`（`CreatureStore`），实现会话隔离、有界分片重组、丢片保护、生命周期追踪、坐标投影复用与 `/api/health` 诊断字段。
- 新增 `web/src/creatures.js`（`LiveCreatureLayer`），默认关闭实时生物雷达并独立于静态巢穴生成图层；支持总览房间数量聚合、细节级 Marker 复用与平滑补间、抽象/死亡/管道/过期样式区分、速度方向箭头、有界不跨房历史轨迹、分类与当前房间过滤及可折叠当前房间统计面板。
- 36 项 Python 自动化测试全部通过；`.NET` `SlugGPS.dll`（0.2.0）编译 0 警告 0 错误，并通过扩展的 `tests/mod_wire.ps1` 环回分片 UDP 实测。5 组浏览器测试（`browser_creatures.js` 及 `browser_check.js`、`browser_details.js`、`browser_tracking.js`、`browser_flat_hud.js`）全部通过，零页面报错或外部请求。
- 10/50/100/300 实体基准测量：Mod 序列化分片保持 <= 6,344 B（300 实体 10 包平均 1.8 ms），本地双 WebSocket 端到端中位延迟 1.34 ms–12.40 ms。真实游戏内主线程采样耗时与游戏内联机实测待用户退出当前运行的 `RainWorld.exe`、执行 `scripts/install_mod.ps1` 更新 `0.2.0` DLL 后按清单验收。

## 追踪与显示设置

- 左栏独立关闭，已选 HUD 排在地图顶部。自动跟随始终围绕玩家标记居中。设置可切换亮墙和暗墙，也可限制每个浏览器的快照刷新频率。
- Mod 从游戏的管道运输对象读取地形格。网页在换房候场缺少坐标时保留最后确认的标记，同房间的身体和管道坐标连续补间。
- 29 项 Python 测试通过。Remix 构建无警告，环回 UDP 实测可发送新增管道格字段。浏览器模拟进管道、候场和出管道，跟随中心偏差小于 1 CSS 像素。真实游戏内验证待安装新包后进行。[顶部 HUD 截图](../runtime/evidence/tracking-top-hud.png)

## 平铺、导航与地图 HUD

- 分层和平铺在各缩放级别复用底图。平铺模式参考本机房间平面坐标，保留实时定位、出口和路线。导航去掉沿途房间色块，普通连接虚线与导航线复用同一条出口曲线。房间内管道虚线默认关闭，可单独开启。
- 当前位置、浏览地图和导航可一起或单独折叠到地图 HUD。设置窗格集中管理 HUD、显示选项和各类管道标记。
- 26 项 Python 测试通过。本机 268 条剧情和区域记录的平铺房间范围均无重叠，44,595 条双端坐标可用的有向连接均有出口朝向。工业区 `HI_C04 → HI_A21 → HI_S02` 的 4 个端点与 Downpour 交互地图一致，浏览器中路线与标记中心偏差小于 1 CSS 像素。
- 通过地图、房间细节及平铺 HUD 的浏览器回归，覆盖横屏、手机竖屏、独立管道开关和设置持久化。[工业区路线](../runtime/evidence/flat-industrial-route.png) · [手机 HUD](../runtime/evidence/flat-map-hud-phone.png)

## DLC 地图补充

- 补充守望者地图与游戏剧情 ID 识别，并按 1.11.8 实际剧情区分各 Downpour 角色的区域列表。守望者社区预览缓存支持离线，含房间轮廓、庇护所和裂隙。当前本机仍缺少守望者原生资源。
- 导入并解析 35 个社区区域的 1,466 间房和 1,111 个有地图坐标的生成点。26 项 Python 测试通过，浏览器验证了圣徒选区、守望者裂隙和静态生成图层。

## 第二阶段

- 从本机房间文件加载分辨率独立的地形矢量、管道路径与巢穴编号，从当前剧情世界、新旧格式的配置和房间设置加载静态生成、Lineage、放置物与标签。保留区域 atlas、遥测协议与导航入口。
- 修正世界文件的 `X-` 剧情排除规则。对照 Downpour 网图，求生者 SU 的 38 个、求生者 HI 的 29 个、僧侣 SU 的 33 个生成节点，其配置与地形格相符。SU_A22 和 HI_B04 的 7 个出口也已对照上游锚点。
- 缓存上游 199 个图标，浏览端使用去掉透明留边的版本。原图、缓存与测试截图保留在 `runtime`。浏览和详图使用同一坐标转换，按视口加载，避免全区绘制图标。
- 24 项 Python 测试已覆盖地形方向、真实管道出口、庇护所、剧情生成、物品过滤、HTTP、遥测和导航。
- 6 组房间细节浏览器用例和 7 组原有用例通过。触屏双击与双指缩放也已验证。原版 SU_B06、HI_C04 的尺寸不一致，在区域图中保留房间并显示细节缺失。截图和详细结果见 [交接](HANDOVER.md)。

## 首次交付

- 已定位本机 Steam Rain World 1.11.8（build 22785462）、Downpour depot、BepInEx、HookGen 和 Rain Meadow Workshop 0.1.16.3。游戏未运行。已通过 Mono.Cecil 检查游戏钩子、房间及地图签名。
- 上游以 Git partial clone 检查源码和目录。地图采用当前安装中已存在的 3 层 atlas 与世界图，Leaflet 1.9.4 本地引入。
- 已实现 UDP 会话存储、HTTP / WebSocket、原版与 Downpour 地图索引、真实本地地图按需缓存、有向房间和门连接导航、中文第二屏。解析 268 条剧情/区域记录，预热 138 张地图层。
- Mod 目标改为与本机 Unity 2020.3 一致的 .NET Standard 2.0。编译无警告或错误，安装包仅含 Mod 自身文件。打包的发送器已在 .NET 中通过真实 UDP 校验。
- 18 项 Python 和 7 组浏览器测试均通过。收包延迟、工作集、浏览器截图以及启动、诊断、安装、卸载均有本机验证。见 [交接](HANDOVER.md)。
- 剩余人工验收为 Remix 加载、独立游戏存档内的真实剧情采集、Rain Meadow 和物理平板网络。原游戏目录与存档保持原样。
