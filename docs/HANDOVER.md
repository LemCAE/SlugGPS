# SlugGPS 0.1.0 交接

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
| 扩展 | Watcher、第三方区域、游戏内已探索状态、跨浏览器持久探索和书签暂未实现。 |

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
