# 开发与维护

从项目根目录执行。Windows PowerShell 需要临时允许本地脚本时，可在单条命令上用 `powershell -ExecutionPolicy Bypass -File …`。

```powershell
scripts/setup.ps1 -Development
scripts/build_mod.ps1
python -m unittest discover -s tests -v
pwsh -NoProfile -File tests/mod_wire.ps1
```

第一次安装开发依赖会创建 `.venv`。使用默认 Python 时，确认它就是已安装依赖的解释器。也可执行 `.venv/Scripts/python.exe`。

## 模拟与浏览器回归

- `scripts/start.ps1 -Demo tour` 运行完整固定轨迹。或者分别运行 `scripts/start.ps1` 和 `python -m tools.simulator --scenario tour --multi --drop-every 7 --reorder-every 11`。重启服务时模拟器可继续发包。真实输入的优先级高于模拟器。
- 浏览器回归先启动 `python -m tests.browser_fixture`，再把 `tests/browser_check.js` 作为接受 Playwright `page` 的异步函数执行。该夹具会把测试状态通过真实 UDP 发给服务，只在本机测试端口注册场景切换；普通启动不含测试路由。
- 房间细节回归在同一夹具上执行 `tests/browser_details.js`。先运行 `python -m tools.import_map_symbols` 准备图标。执行 `python -m tests.compare_upstream` 可重做求生者 SU、求生者 HI 和僧侣 SU 的出口与生成数据对照。
- `tests/mod_wire.ps1` 直接从最终包加载 Mod 发送器，验证三种消息在 .NET 中实际序列化并经 UDP 发出。其中 `game` 标签来自被测二进制，测试不启动游戏。
- `python -m tests.measure_live --host <private-ip>` 向指定服务发 10 Hz UDP 模拟数据，记录两个 WebSocket 接收之间较慢一方的延迟。只对单独的测试实例运行，以免覆盖演示会话。

## 数据与 Mod

- 地图索引按 `map_id / region / room` 区分，文件变动后重启服务。图层按源路径、大小和修改时间确定缓存键。停止服务后可删除 `runtime/map-cache`，下次访问会重新生成。
- 房间详细数据在服务端和浏览器均有有界缓存。浏览器只发出当前可见房间的请求，每次最多请求 18 间浏览数据或 10 间完整细节。符号文件在 `runtime/map-symbols`，导入时记录上游文件的 SHA-256 并裁掉透明留边。
- PowerShell 构建用本机 SDK 和 HookGen 程序集。目标为 .NET Standard 2.0，对应本机 Unity 2020.3 随附的 netstandard.dll。Remix 安装副本是 ZIP 中的 `sluggps`，文件从 `runtime/dist/sluggps` 安装。重新构建后应再运行安装脚本更新副本。
- BepInEx 配置文件为 `BepInEx/config/slug.gps.cfg`。可改 `Frequency`（1–30 Hz）与 `Port`，服务端 UDP 端口须一致。Rain Meadow 默认只发已确认的本地角色数据。得到同意后可通过 `ShareMeadowPeers` 使用本机已可见的同伴位置；不含账号、昵称或远程控制。
- 游戏版本更新后重新构建，并检查 Hook 签名、地图尺寸与出口标定。见 [坐标](COORDINATES.md)。

## 独立包构建

开发者先用 Windows x64 Python 3.14 在项目虚拟环境安装 requirements.txt，运行 `scripts/build_mod.ps1`，将 [官方嵌入式运行时](https://www.python.org/ftp/python/3.14.5/python-3.14.5-embed-amd64.zip) 放进 runtime，再运行 `python -m tools.build_portable`。构建脚本校验运行时 SHA-256，结果位于 runtime/dist。

独立包以 `mod/package/modinfo.json` 中的版本命名，输出到 `runtime/dist/`；是否公开发布与本地构建是两件事。安装方式见 [安装与连接](INSTALLATION.md)。

## Android 客户端构建

在 Windows 使用 JDK 21、SDK Platform 35、Build Tools 36.0.0，配置 JAVA_HOME 和 ANDROID_HOME 后执行 `python android/build.py`。首次构建下载 ZXing Core 3.5.3，APK 输出到 runtime/dist。runtime/android/debug.jks 为本机测试签名，请保留以便覆盖升级，不用于正式发布。

## 界面热更新

网页连接期间每 30 秒检查版本。开发时在 `runtime/config.json` 加入 `"watch_ui": true` 并重启服务，检查间隔缩短为 2 秒。样式表就地替换，网页脚本、HTML 或服务实例变化时刷新页面。浏览器沿用已保存的地图视角、图层、跟随设置及本标签页的导航目的地。刷新会退出浏览器全屏。

## 热替换寻路服务

正常启动的服务在独立进程执行两种寻路。更新寻路实现后，在项目根目录执行 `'{}' | Set-Content runtime/route-reload.json -Encoding utf8` 请求重新加载。也可以写入 `{"snapshot":"runtime/navigation-builder/phase0","database":"runtime/navigation-builder/p7/full.sqlite"}` 指定现有数据，省略字段沿用启动参数。配置文件保留时，下次启动也会尝试加载。请使用新路径替换数据，不要原地改写运行中的数据库。

新进程完成导入和数据初始化后接手新请求，旧请求继续完成。初始化失败保留现有进程。可从 `/api/versions` 查看 planner 是否变化。HTTP 和进程之间的请求结构变更仍需重启服务，网页默认使用原有寻路算法。

实验性路线接口见 [ROUTE_PLANNER.md](ROUTE_PLANNER.md)，离线数据与复现见 [NAVIGATION_RUN.md](NAVIGATION_RUN.md)。

## 地图缓存预热

离线地图首次浏览时生成本地缓存。从仓库根目录运行 `python -m tools.map_cache --prewarm SU HI DS` 可提前处理常用区域。

## 文档维护

- README 保持为当前项目总览；用户操作写入 [地图使用指南](USER_GUIDE.md)，安装与连接写入 [安装指南](INSTALLATION.md)，构建与调试写入本文件。
- 架构、协议、坐标和导航模型分别维护于对应规范。测试证据、阶段性指标与已知阻塞写入 [开发进度](PROGRESS.md) 或专项验收、复现文档。
- 本地证据文件位于 Git 忽略的 `runtime/`，引用时明确为本地路径，不假设 GitHub 可访问。
