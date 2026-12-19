# SlugGPS

## 地图标记

在「图层与设置 → 静态生成与物品」选择自定义、只看食物、只看蓝果或全部隐藏。物品随房间细节显示，独立于实时雷达。自定义模式可单独选择静态生物类别，默认跟随实时类别。回响按本机剧情房间的 GhostSpot 标记，可点选导航，位置不代表当前可触发。隐藏回响与收集物剧透会关闭回响标记。

## Android 平板客户端

在可信局域网内启用 Remix 的局域网访问，安装测试 APK 后扫码、选择发现的电脑或输入私有 IPv4 地址（默认 8765）。只支持 HTTP，数据未加密。地图页按系统返回键调整常亮、全屏、方向、亮度或切换电脑。默认自动连接上次使用的地址，连接失败时返回键可取消重试。

Windows 服务仅在 LAN 模式通过系统 DNS-SD 发布 _sluggps._tcp，runtime/config.json 设置 `"discovery": false` 并重启可关闭。路由器屏蔽组播时用扫码或手动输入。遥测 UDP 仍只监听回环。

在 Windows 使用 JDK 21、SDK Platform 35、Build Tools 36.0.0，配置 JAVA_HOME 和 ANDROID_HOME 后执行 `python android/build.py`。首次构建下载 ZXing Core 3.5.3，APK 输出到 runtime/dist。runtime/android/debug.jks 为本机测试签名，请保留以便覆盖升级，不用于正式发布。

雨世界的局域网第二屏地图。Windows 游戏电脑运行服务，手机、平板和其他电脑通过浏览器查看剧情地图、实时房间与玩家位置。

## Windows 独立包

解压 `SlugGPS-Windows-x64-0.3.2.zip` 到可写且长期保留的目录，关闭游戏后双击 `install.cmd`。启动游戏，在 Remix 启用 SlugGPS 并保存自动启动和局域网选项。升级时关闭服务与游戏后解压新版并重新安装，原位更新保留 runtime 配置。卸载时关闭游戏并执行 `uninstall.cmd`，解压目录保留。首次安装联网准备图标，独立包不含游戏资源和社区预览缓存。

开发者先用 Windows x64 Python 3.14 在项目虚拟环境安装 requirements.txt，运行 `scripts/build_mod.ps1`，将 [官方嵌入式运行时](https://www.python.org/ftp/python/3.14.5/python-3.14.5-embed-amd64.zip) 放进 runtime，再运行 `python -m tools.build_portable`。构建脚本校验运行时 SHA-256，结果位于 runtime/dist。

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

## 游戏内管理服务

首次安装或升级时先运行 `scripts/setup.ps1`，再构建并执行 `scripts/install_mod.ps1`。安装记录会保存项目路径，移动项目后请重新安装。Remix 的 SlugGPS 设置可以启用「启动游戏时自动启动」和「允许局域网访问」，两项默认关闭。应用网络设置后，Mod 管理的运行中服务自动重启。仅局域网模式显示二维码。地址可填 auto 或指定本机私有 IPv4。HTTP 端口以 Remix 设置为准，UDP 沿用 Mod 的 Telemetry.Port。服务只会管理自己启动的进程，手动服务仍由原终端管理。二维码不含访问令牌。

## 平板连接

让平板和游戏电脑连进同一个局域网。双击 [start_lan.cmd](start_lan.cmd)，把终端打印的 `http://局域网地址:8765` 输入平板浏览器。多网卡时可执行 `scripts/start.ps1 -Lan -Address 192.168.x.x` 指定游戏电脑的私有 IPv4。若本机服务可用而平板无法打开，确认 Windows 当前网络类型和路由器客户端隔离。确需开放端口时，可用管理员 PowerShell 单独运行 [防火墙脚本](scripts/enable_lan_firewall.ps1)。它会确认一次，只开放指定 IP、TCP 端口、专用网络和本地子网。

可以在 `runtime/config.json` 设置 `access_token`，使用 12 至 128 个字母、数字、下划线或连字符。浏览器会要求输入令牌。页面和遥测 WebSocket 使用同一个 HTTP 地址。Mod 的 UDP 始终发送到本机。

## 界面更新

网页连接期间每 30 秒检查版本。开发时在 `runtime/config.json` 加入 `"watch_ui": true` 并重启服务，检查间隔缩短为 2 秒。样式表就地替换，网页脚本、HTML 或服务实例变化时刷新页面。浏览器沿用已保存的地图视角、图层、跟随设置及本标签页的导航目的地。刷新会退出浏览器全屏。

## 热替换寻路服务

正常启动的服务在独立进程执行两种寻路。更新寻路实现后，在项目根目录执行 `'{}' | Set-Content runtime/route-reload.json -Encoding utf8` 请求重新加载。也可以写入 `{"snapshot":"runtime/navigation-builder/phase0","database":"runtime/navigation-builder/p7/full.sqlite"}` 指定现有数据，省略字段沿用启动参数。配置文件保留时，下次启动也会尝试加载。请使用新路径替换数据，不要原地改写运行中的数据库。

新进程完成导入和数据初始化后接手新请求，旧请求继续完成。初始化失败保留现有进程。可从 `/api/versions` 查看 planner 是否变化。HTTP 和进程之间的请求结构变更仍需重启服务，网页默认使用原有寻路算法。

## 地图和定位

- 「蛞蝓猫剧情」按原版、倾盆大雨和守望者分组。剧情区域和可选区域按角色区分，例如饕餮去外缘、工匠去大都会、矛大师看对应时代的仰望皓月。下拉菜单也保留其他可浏览地图。
- 原版与倾盆大雨读取本机地图。可按房间 ID、区域中文名或英文名搜索，也可切换层级和标记。
- 顶栏显示当前位置和连接状态，宽屏还会显示降雨信息。点击「查房」或按 `/` 搜索，用上下键选择结果，回车预览房间，再按回车可设为目的地。
- 点击左下角的导航提示可展开途经房间。点选任一站会暂停跟随并查看该房间，保留原目的地。点击「定位」回到玩家位置。手机竖屏可下滑面板标题栏收起抽屉。
- 右下角可切换「平铺地图」。郊区、工业区、排水系统分别参考 [Wiki 区域地图](https://rainworld.miraheze.org/wiki/Regions/zh-hans) 的原版和倾盆大雨版排布。其他区域或房间清单、尺寸不匹配时，按游戏位置与管口朝向自动排列。
- 版本与房间尺寸匹配时显示精确位置。管道内按游戏报告的地形格移动，等换房加载时保留最后确认的点。跟随开启后，角色走出画面中央的缓冲区时，地图才平滑移动。点击「定位」立即回到角色位置。
- 导航区分同一房间的独立通路，并在路线长度与攀爬、落差、舌草等条件之间权衡。下一根管和「地图估计」会贴地图边缘显示，估计路线使用虚线。管口移出画面或被工具遮住时，可点边缘箭头或「管口」定位。雨眠用最后确认的位置规划，下一轮继续跟踪原目的地。
- 跟随默认适配完整房间，当前房间内可手动拉近。设置里也可选择「平移并保持缩放」。场景里的舌草、蝠蝇巢按相邻区域显示，实时蝠蝇按群显示数量。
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

- 右下角「图层与设置」集中管理显示选项。快捷管道、跨房间出口、封闭管道、死路、巢穴等标记都可单独开关。房间内管道虚线默认关闭，可独立开启。生成图层按当前剧情显示计数、Lineage 和可用条件，无可靠坐标的生成信息放在设置窗格的列表里。
- 当前位置、浏览地图和导航可分别放到地图顶部 HUD，点击即可展开。关闭面板会保留已选好的 HUD。窄屏使用底部抽屉。浏览器保存布局、地图视角和显示偏好。「跟随换房」可选择保持缩放或适配新房间。
- 设置里的「墙壁明暗」适用于本机分层和平铺地图。「刷新上限」可选 2、5、10、20 或 30 Hz。实际刷新受采集频率限制，Mod 的 `Telemetry.Frequency` 默认 10 Hz，可在 BepInEx 配置中调整。
- 设置里的「实时生物雷达」默认关闭，与「静态生物生成」完全独立。开启后可分别控制实体化生物、抽象生物、死亡生物、仅当前房间、生物类别、生物名称、运动方向和短时轨迹；顶栏「当前位置」面板内可折叠查看当前房间的实时生物统计。Mod 侧的 `[Creatures]` 配置支持调整启停、实体化/抽象采集频率（默认 10 Hz / 2 Hz）、房间距离和单帧实体预算。升级 Mod 后可用 `scripts/doctor.ps1` 检查游戏目录中的 `SlugGPS.dll` 是否与最新构建包一致。
- 地形、管道、巢穴与物品读取游戏安装目录。首次准备原版风格图标可运行 `powershell -ExecutionPolicy Bypass -File scripts/setup.ps1 -MapSymbols`，也可以用 `python -m tools.import_map_symbols`。导入完成后同一份缓存供局域网客户端离线使用。

离线地图在第一次浏览时生成本地浏览缓存。`python -m tools.map_cache --prewarm SU HI DS` 可提前处理常用区域。详见 [地图界面与验收](docs/MAP_UI.md)、[技术架构](docs/ARCHITECTURE.md)、[坐标说明](docs/COORDINATES.md)、[协议](protocol/README.md)、[上游来源](docs/UPSTREAM.md) 和 [交接](docs/HANDOVER.md)。

房间导航算法的离线数据、合成测试房间和本机导出命令见 [Navigation Builder 开发规范](docs/NAVIGATION_BUILDER.md)。
