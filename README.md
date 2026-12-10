# SlugGPS

雨世界的局域网第二屏地图。Windows 游戏电脑运行服务，手机、平板和其他电脑通过浏览器查看剧情地图、实时房间与玩家位置。

## 先看演示

1. 在 Windows 游戏电脑双击 [start_demo.cmd](start_demo.cmd)。
2. 打开 [本机地图](http://127.0.0.1:8765/)。页面会显示「模拟模式」。地图读取本机 Rain World 安装中的资源。
3. 点击「最近庇护所」查看走法。也可以拖动地图，或点击「定位」恢复跟随。

需要 Python 3.11 或更新版本。首次启动缺少依赖时会自动运行 setup，或可先执行 `powershell -ExecutionPolicy Bypass -File scripts/setup.ps1`。使用 [诊断脚本](scripts/doctor.ps1) 核对游戏、地图、Mod、端口与遥测状态。

## 接入游戏

1. 关闭游戏。从仓库根目录运行下面的安装命令。脚本使用当前构建包，只安装 SlugGPS 的独立 Remix 目录。

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/install_mod.ps1
   ```

2. 双击 [start.cmd](start.cmd)，打开 [本机地图](http://127.0.0.1:8765/)。
3. 启动 Rain World，在 Remix 启用 **SlugGPS Telemetry** 并应用。需要重启时按游戏提示重启。进入用于验收的独立剧情存档。
4. 检查网页显示「真实游戏」「实时」，并随移动刷新。首次游戏内验收请按 [验收清单](docs/ACCEPTANCE.md) 操作。

如需重编译，安装 .NET SDK 8 或更新版本，执行 `powershell -ExecutionPolicy Bypass -File scripts/build_mod.ps1`。如果自动发现失败，给脚本加 `-GameDirectory "你的 Rain World 目录"`，或在 `runtime/config.json` 填写 `game_directory`。

卸载前可在 Remix 关闭 SlugGPS，退出游戏后执行 `scripts/uninstall_mod.ps1`。脚本核对已记录的文件哈希，再移除自己的安装文件。

## 平板连接

让平板和游戏电脑连进同一个局域网。双击 [start_lan.cmd](start_lan.cmd)，把终端打印的 `http://局域网地址:8765` 输入平板浏览器。多网卡时可执行 `scripts/start.ps1 -Lan -Address 192.168.x.x` 指定游戏电脑的私有 IPv4。若本机服务可用而平板无法打开，确认 Windows 当前网络类型和路由器客户端隔离。确需开放端口时，可用管理员 PowerShell 单独运行 [防火墙脚本](scripts/enable_lan_firewall.ps1)。它会确认一次，只开放指定 IP、TCP 端口、专用网络和本地子网。

可以在 `runtime/config.json` 设置 `access_token`，使用 12 至 128 个字母、数字、下划线或连字符。浏览器会要求输入令牌。页面和遥测 WebSocket 使用同一个 HTTP 地址。Mod 的 UDP 始终发送到本机。

## 地图和定位

- 「蛞蝓猫剧情」按原版、倾盆大雨和守望者分组。剧情区域和可选区域按角色区分，例如饕餮去外缘、工匠去大都会、矛大师看对应时代的仰望皓月。下拉菜单也保留其他可浏览地图。
- 原版与倾盆大雨读取本机地图。可按房间 ID、区域中文名或英文名搜索，也可切换层级和标记。
- 右下角可切换「平铺地图」。它按房间平面坐标排列房间，同时保留出口、路线和玩家位置。缩放时底色保持一致。
- 版本与房间尺寸匹配时显示精确位置。管道内按游戏报告的地形格移动，等换房加载时保留最后确认的点。自动跟随把玩家保持在地图中央。
- 导航按房间数规划，可查看庇护所、业力门或目标房间。门的通行条件需在游戏内确认。
- 可显示当前网页会话的探索房间与轨迹。「只显示本次探索」会隐藏原图和未探索房间，防止地图背景泄露未探索地形。
- 自定义区域和游戏内真实探索状态暂未接入。Rain Meadow 身份读取已实现，仍待联机实测。

### 守望者地图

服务优先读取本机可匹配的守望者地图。如果找不到本机 atlas，可在仓库根目录导入社区地图并重启服务。

```powershell
.venv\Scripts\python.exe -m tools.import_watcher_map
```

也可以在命令末尾指定区域，例如 `WAUA WARA`。导入完成后可离线浏览。标有「社区预览」的区域提供房间轮廓、连接、庇护所、裂隙和静态生物生成。裂隙弹窗显示来源中已登记的目的地。网页放大到房间细节后显示巢穴、生成数量和已登记的 Lineage。社区预览支持房间级定位。精确定位和普通连接导航使用本机资源，跨裂隙路线暂未接入。

### 房间细节

滚轮或双指缩放会从区域总览过渡到房间浏览和细节。双击房间或点右侧「房间」可聚焦，点「返回区域总览」可复位。点选管道可查看类型和目标，点击跳转后会圈出另一端。
演示时可搜索 `SU_A20`，同时查看真实管道和该房间的静态生成图层。

- 右下角「设置」集中管理显示选项。快捷管道、跨房间出口、封闭管道、死路、巢穴等标记都可单独开关。房间内管道虚线默认关闭，可独立开启。生成图层按当前剧情显示计数、Lineage 和可用条件，无可靠坐标的生成信息放在设置窗格的列表里。
- 当前位置、浏览地图和导航可分别放到地图顶部 HUD，点击即可展开。关闭左栏会保留已选好的 HUD。浏览器保存布局、地图视角和显示偏好。「跟随换房」可选择保持缩放或适配新房间。
- 设置里的「墙壁明暗」适用于本机分层和平铺地图。「刷新上限」可选 2、5、10、20 或 30 Hz。实际刷新受采集频率限制，Mod 的 `Telemetry.Frequency` 默认 10 Hz，可在 BepInEx 配置中调整。
- 设置里的「实时生物雷达」默认关闭，与「静态生物生成」完全独立。开启后可分别控制实体化生物、抽象生物、死亡生物、仅当前房间、生物类别、生物名称、运动方向和短时轨迹；左侧「当前位置」下方可折叠查看当前房间的实时生物统计。Mod 侧的 `[Creatures]` 配置支持调整启停、实体化/抽象采集频率（默认 10 Hz / 2 Hz）、房间距离和单帧实体预算。升级 Mod 后可用 `scripts/doctor.ps1` 检查游戏目录中的 `SlugGPS.dll` 是否与最新构建包一致。
- 地形、管道、巢穴与物品读取游戏安装目录。首次准备原版风格图标可运行 `powershell -ExecutionPolicy Bypass -File scripts/setup.ps1 -MapSymbols`，也可以用 `python -m tools.import_map_symbols`。导入完成后同一份缓存供局域网客户端离线使用。

离线地图在第一次浏览时生成本地浏览缓存。`python -m tools.map_cache --prewarm SU HI DS` 可提前处理常用区域。详见 [技术架构](docs/ARCHITECTURE.md)、[坐标说明](docs/COORDINATES.md)、[协议](protocol/README.md)、[上游来源](docs/UPSTREAM.md) 和 [交接](docs/HANDOVER.md)。
