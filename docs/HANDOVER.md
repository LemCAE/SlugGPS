# SlugGPS 0.2.0 交接

## 第三阶段 · 实时生物雷达

- 协议与采集：新增 `creatures_snapshot` 消息与 `mod/src/CreatureTracker.cs`，支持已实体化生物（默认 10 Hz）与当前区域抽象生物（默认 2 Hz）。`Sender` 在保留玩家快照高优先级的同时，按 6,400 字节上限自动分片（最多 32 片）发送生物数据。`SlugNPC`（蛞蝓猫幼崽）作为生物保留；`game.Players` 与 `Slugcat` 玩家实体已过滤，避免与玩家图层重复。
- 服务端与诊断：`server/app/creatures.py` 实现独立 `CreatureStore`，支持会话与来源隔离、分片乱序重组、单分片丢失不删活生物、状态新鲜度与精确/地形格/房间级精度划分，并在 `/api/health` 暴露接收、拒绝、丢片、超时与截断指标。`tools/doctor.py` 新增游戏目录 `SlugGPS.dll` 哈希比对，可提示旧版 DLL 更新。
- 前端与交互：`web/src/creatures.js` 实现独立的 `LiveCreatureLayer`（默认关闭，偏好持久化），支持总览房间数量聚合、小生物群浏览折叠、细节级 Marker 复用、同房连续坐标补间、速度方向箭头、有界轨迹、实体弹窗与左侧可折叠「当前房间生物统计」。
- 验证与证据：36 项 Python 测试通过（[测试日志](../runtime/evidence/phase3-tests.txt)）；`SlugGPS-Remix-0.2.0.zip` 编译 0 警告 0 错误且通过 `tests/mod_wire.ps1`；5 组 Playwright 浏览器测试通过（[浏览器结果](../runtime/evidence/phase3-browser.json)）；性能测量见 [性能样本](../runtime/evidence/phase3-performance.json)。
- 阶段三截图：[区域生物统计](../runtime/evidence/phase3-region-creature-stats.png) · [单房间实时生物](../runtime/evidence/phase3-room-live-creatures.png) · [实体化与抽象对比](../runtime/evidence/phase3-realized-vs-abstract.png) · [静态与实时图层对比](../runtime/evidence/phase3-static-vs-live.png)。
- 待用户操作：检测到本机 `RainWorld.exe` 正在运行且游戏目录中仍为旧版 DLL，请退出游戏后执行 `powershell -ExecutionPolicy Bypass -File scripts/install_mod.ps1` 安装 `0.2.0` 安装包，并用 `python -m tools.doctor` 确认状态为 `up to date`，随后按 [验收清单](ACCEPTANCE.md) 执行游戏内实测。

## DLC 地图与蛞蝓猫

- 按 1.11.8 的故事与可选区域列表整理剧情选择器。游戏发送的 `Sofanthiel`、`Watcher` 等 ID 可直接识别。
- 守望者优先使用匹配的本机资源，也可用 `python -m tools.import_watcher_map` 准备社区预览。预览缓存位于 `runtime/watcher-preview`，重启服务后可离线浏览。已检查 35 个区域的数据解析，预览包括轮廓、裂隙和静态生物生成。
- 本机尚无守望者 atlas。原生资源优先级及坐标精度限制通过测试夹具验证，仍待在真实 DLC 中核验定位。社区预览按房间定位，裂隙可查看已标记目的地。
- 26 项 Python 测试通过。1280 × 800 浏览器验收确认圣徒 HR 的选区与跨剧情记忆，以及守望者 WAUA 的裂隙目标和 `WAUA_B04B` 巢穴 4 的两只 SmallMoth。[裂隙截图](../runtime/evidence/dlc-watcher-preview.png) · [静态生成截图](../runtime/evidence/dlc-watcher-spawns.png)

## 第二阶段地图增强

[SU 区域总览](../runtime/evidence/phase2-su-overview.png) · [SU_A20 房间细节](../runtime/evidence/phase2-su-room.png) · [SU_A20 生物生成](../runtime/evidence/phase2-su-spawns.png) · [HI 房间交叉检查](../runtime/evidence/phase2-hi-room.png)

本次保留原有分层 atlas 和遥测链路，放大后按视口读取本机原始房间数据。地形以矢量显示。管道、出口、巢穴和放置物都由游戏局部位置转换到已有地图坐标。实时定位、跟随和导航继续使用上一阶段的协议与服务。

- 原厂风格的符号保存在本机缓存，运行时同源加载。首次准备可执行 `python -m tools.import_map_symbols`。其中两枚可选图标的上游地址未返回图像，相关名称仍可用文字查看。
- Downpour 求生者 SU、求生者 HI、僧侣 SU 分别对照了 38、29、33 个有位置的生成节点，当前本机配置和位置全部相符。另核实 SU_A22、HI_B04 的 7 个出口。关闭 Downpour 时使用本机原版配置，差异逐条列在 [对照记录](../runtime/evidence/phase2-upstream.json)。
- 对当前安装的全部剧情地图核对了 19,281 条房间记录，其中 19,273 条与原始房间尺寸一致。原版 SU_B06 和 HI_C04 在四个剧情中与区域 atlas 尺寸不一致，保留区域地图并标记细节缺失。Downpour 地图中这两间房的尺寸一致。[本机覆盖检查](../runtime/evidence/phase2-native-coverage.json)
- 生物图层显示静态剧情配置。日夜和重生成活状态由游戏决定。物品图层读取房间设置，解析可确认的剧情过滤，特殊运行时触发与战利品状态需在游戏内查看。
- Python 回归 24 项通过。批量请求 10 间 SU 房间，浏览数据约 4.2 KB、完整细节约 68.6 KB。热缓存下在本机分别测得约 15.7 ms 与 15.4 ms 的请求中位时间。[Python 日志](../runtime/evidence/phase2-tests.txt) · [性能样本](../runtime/evidence/phase2-detail-performance.json)
- Edge 通过 6 组阶段二浏览器用例、7 组原有回归，另外验证了触屏双击聚焦。1280 × 800 横屏用例包含双指缩放、管道跳转、剧情切换、缩放保持和新的图层开关。阶段二用例未观察到页面错误或外部请求。[浏览器验收](../runtime/evidence/phase2-browser.json)
- 真实游戏加载、Rain Meadow 联机和物理平板网络仍按 [验收清单](ACCEPTANCE.md) 中的人工步骤验证。

## 首次交付

项目位于 `D:\Project\SlugGPS`。双击 [start_demo.cmd](../start_demo.cmd)，再打开 [本机地图](http://127.0.0.1:8765/) 即可查看演示。正式模式双击 [start.cmd](../start.cmd)。平板模式双击 [start_lan.cmd](../start_lan.cmd)，在同一网络上打开终端打印的地址。

## 功能与验收

| 功能 | 状态与证据 |
| --- | --- |
| Remix 采集 | 用本机 Rain World v1.11.8、BepInEx 5.4.17、实际 HookGen 和 Unity 程序集编译，目标 .NET Standard 2.0。打包后的发送器已通过三种 UDP 消息测试。实际游戏内加载和剧情采集待验收。 |
| UDP、HTTP、WebSocket | 已验证模拟数据、重启后接收正在运行的会话、乱序与重复、超时、多客户端、同源与令牌。UDP 的监听地址为回环地址。 |
| 本地真实地图 | 本机原版和 Downpour 的 268 条剧情/区域记录完成解析，46 个图集可生成 138 张缓存图层。三间原版房间通过关卡尺寸、出口和 atlas 像素校准。 |
| 地图交互 | 实时标记、精度提示、换房换区、拖动时停用跟随、定位、搜索、层级、POI、主题、轨迹和本次探索筛选均已实现。 |
| 导航 | 支持最近庇护所、指定房间与业力门、偏离后重算，以及两区均存在的门连接。实测 SU_A22 到 HI_B04 可经 GATE_SU_HI 生成路线。实际门状态待在游戏内确认。 |
| Rain Meadow | 已核对本机 0.1.16.3 的所有者字段，代码可选读取。尚需实测本地角色身份。默认不发同伴位置。 |
| 启动与部署 | setup、启动、诊断与地图预热已执行。安装、覆盖更新、卸载脚本已在项目内的替身目录验证，并保留用户额外文件。 |
| 扩展 | 第三方区域、游戏内已探索状态、跨浏览器持久探索和书签暂未实现。 |

## 产物

- [Remix 安装包](../runtime/dist/SlugGPS-Remix-0.1.0.zip)
- [桌面 1920 × 1080](../runtime/evidence/desktop-1920x1080.png)
- [平板横屏 1280 × 800](../runtime/evidence/tablet-1280x800.png)
- [手机竖屏 390 × 844](../runtime/evidence/phone-390x844.png)
- [测试日志](../runtime/evidence/python-venv-tests.txt)、[浏览器测试结果](../runtime/evidence/browser-check.json)、[Mod 发送样本](../runtime/evidence/mod-wire.jsonl) 和 [服务端性能采样](../runtime/evidence/lan-benchmark.json)

安装时关闭游戏，在仓库根目录执行 `powershell -ExecutionPolicy Bypass -File scripts/install_mod.ps1`。在 Remix 中启用 **SlugGPS Telemetry** 并应用。ZIP 内含独立的 `sluggps` 目录和插件。安装与验收步骤见 [README](../README.md) 与 [人工验收](ACCEPTANCE.md)。

## 实测与待验收

- 18 项 Python 自动化测试通过，包含真实地图标定和独立模拟器的协议集成。Edge 158 通过 7 组浏览器用例，覆盖触控双指、跨区跟随和重连，测试期间无页面错误或外部资源请求。模拟地图活动时测得约 1 秒的 153 次绘制回调，物理平板的交互帧率待验收。
- 游戏环境为 Steam build 22785462、Rain World v1.11.8、Unity 2020.3.45 和 Downpour depot。Workshop 目录包含 Rain Meadow 0.1.16.3、Health Bars、Warp Menu、Sharpener、SBCameraScroll 与 Dress My Slugcat。测试中使用 Python 3.14.5、.NET SDK 8.0.428、Git 2.50.1 和 Node 24.16.0。
- 在本机 Windows x64 NT 10.0.26300.0，通过同一台电脑的 WLAN 私有地址验证 LAN 绑定。两个 WebSocket 客户端接收 120 条 10 Hz 模拟样本，UDP 发送至较慢客户端的中位延迟 0.80 ms，p95 为 1.48 ms，最大 10.02 ms；服务进程工作集 60.16 MiB。该测量不含 Wi-Fi 物理设备链路、游戏采样间隔和浏览器绘屏。
- 本机三种防火墙配置的启用标志均为 1。未修改系统规则。实际平板访问仍需在用户的网络环境确认。
- 游戏通过 Unity `Application.persistentDataPath` 读取和保存现有用户状态。本机未找到可直接使用的隔离 Windows Sandbox，本次保留现有游戏目录、存档和 Remix 启用列表，真实游戏加载待按清单操作。
- 主要决策是直接读取本机地图 atlas、使用 Leaflet 1.9.4、以只读 UDP 连接 Mod 与 FastAPI。同一仓库内保留每层的独立测试入口。上游提交和许可见 [UPSTREAM](UPSTREAM.md)。
