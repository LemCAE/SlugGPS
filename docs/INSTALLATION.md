# 安装与连接

返回 [项目首页](../README.md)。以下操作默认在 Windows 游戏电脑执行，源码命令从仓库根目录运行。

## Windows 独立包

解压 `SlugGPS-Windows-x64-<版本>.zip` 到可写且长期保留的目录，关闭游戏后双击 `install.cmd`。启动游戏，在 Remix 启用 SlugGPS Telemetry，按需保存自动启动和局域网选项。升级时关闭服务与游戏后解压新版并重新安装，原位更新保留 runtime 配置。卸载时关闭游戏并执行 `uninstall.cmd`，解压目录保留。首次安装联网准备图标，独立包不含游戏资源和社区预览缓存。

独立包构建方法见 [开发与维护](DEVELOPMENT.md#独立包构建)。独立包目前可在本地构建；尚无 GitHub Releases 发行包。若手头没有独立包，可按下文从源码安装。

## 先看演示

1. 在 Windows 游戏电脑双击 [start_demo.cmd](../start_demo.cmd)。
2. 打开 [本机地图](http://127.0.0.1:8765/)。页面会显示「模拟模式」。地图读取本机 Rain World 安装中的资源。
3. 点击「最近庇护所」查看走法。也可以拖动地图，或点击「定位」恢复跟随。

需要 Python 3.11 或更新版本。首次启动缺少依赖时会自动运行 setup，或可先执行 `powershell -ExecutionPolicy Bypass -File scripts/setup.ps1`。使用 [诊断脚本](../scripts/doctor.ps1) 核对游戏、地图、Mod、端口与遥测状态。

## 从源码接入游戏

需要 Python 3.11+ 和 .NET SDK 8+。首次安装或更新模组时，关闭游戏，在项目根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
powershell -ExecutionPolicy Bypass -File scripts/build_mod.ps1
powershell -ExecutionPolicy Bypass -File scripts/install_mod.ps1
```

安装脚本只安装 SlugGPS 的独立 Remix 目录，使用当前构建包。随后：

1. 双击 [start.cmd](../start.cmd)，打开 [本机地图](http://127.0.0.1:8765/)。
2. 启动 Rain World，在 Remix 启用 **SlugGPS Telemetry** 并应用。需要重启时按游戏提示重启。进入用于验收的独立剧情存档。
3. 检查网页显示「真实游戏」「实时」，并随移动刷新。首次游戏内验收请按 [验收清单](ACCEPTANCE.md) 操作。

重新编译后须重新运行安装脚本。如果自动发现失败，给脚本加 `-GameDirectory "你的 Rain World 目录"`，或在 `runtime/config.json` 填写 `game_directory`。

卸载前可在 Remix 关闭 SlugGPS，退出游戏后执行 `scripts/uninstall_mod.ps1`。脚本核对已记录的文件哈希，再移除自己的安装文件。

## 游戏内管理服务

源码首次安装或升级按上一节操作；独立包用户无需自行构建。安装记录会保存项目路径，移动项目后请重新安装。Remix 的 SlugGPS 设置可以启用「启动游戏时自动启动」和「允许局域网访问」，两项默认关闭。应用网络设置后，Mod 管理的运行中服务自动重启。仅局域网模式显示二维码。地址可填 auto 或指定本机私有 IPv4。HTTP 端口以 Remix 设置为准，UDP 沿用 Mod 的 Telemetry.Port。服务只会管理自己启动的进程，手动服务仍由原终端管理。二维码不含访问令牌。

## 平板连接

无需启动游戏即可浏览区域地图和世界全览。手动启动的服务直接读取本机游戏安装目录，实时定位才需要游戏运行并启用采集模组。

让平板和游戏电脑连进同一个局域网。独立包用户在 Remix 设置中启用自动启动与局域网访问，使用显示的二维码或地址连接。源码用户也可手动启动服务：双击 [start_lan.cmd](../start_lan.cmd)，把终端打印的 `http://局域网地址:8765` 输入平板浏览器。多网卡时可执行 `scripts/start.ps1 -Lan -Address 192.168.x.x` 指定游戏电脑的私有 IPv4。若本机服务可用而平板无法打开，确认 Windows 当前网络类型和路由器客户端隔离。确需开放端口时，可用管理员 PowerShell 单独运行 [防火墙脚本](../scripts/enable_lan_firewall.ps1)。它会确认一次，只开放指定 IP、TCP 端口、专用网络和本地子网。

可以在 `runtime/config.json` 设置 `access_token`，使用 12 至 128 个字母、数字、下划线或连字符。浏览器会要求输入令牌。页面和遥测 WebSocket 使用同一个 HTTP 地址。Mod 的 UDP 始终发送到本机。

## Android 平板客户端

在可信局域网内启用 Remix 的局域网访问，安装测试 APK 后扫码、选择发现的电脑或输入私有 IPv4 地址（默认 8765）。只支持 HTTP，数据未加密。地图页按系统返回键调整常亮、全屏、方向、亮度或切换电脑。默认自动连接上次使用的地址，连接失败时返回键可取消重试。

Windows 服务仅在 LAN 模式通过系统 DNS-SD 发布 `_sluggps._tcp`，在 `runtime/config.json` 设置 `"discovery": false` 并重启可关闭。路由器屏蔽组播时用扫码或手动输入。遥测 UDP 仍只监听回环。

客户端构建与测试签名见 [开发与维护](DEVELOPMENT.md#android-客户端构建)。

## 排查连接问题

| 情况 | 检查 |
| --- | --- |
| 服务无法启动 | 确认 Python 依赖已安装、游戏目录可读取、端口未被占用 |
| 有地图但无实时定位 | 确认 Remix 已启用 SlugGPS Telemetry，已进入剧情，UDP 端口一致 |
| 本机可访问而平板无法访问 | 确认局域网模式、私有 IPv4 地址、Windows 网络类型及路由器客户端隔离 |
| 升级后仍使用旧模组 | 关闭游戏重新构建、安装，并检查 DLL 哈希 |
| Android 未发现电脑 | 尝试扫码或手动输入私有 IPv4 地址 |

使用 [scripts/doctor.ps1](../scripts/doctor.ps1) 检查游戏、地图、Mod、端口和遥测状态。使用体验见 [地图使用指南](USER_GUIDE.md)，实机验证见 [验收清单](ACCEPTANCE.md)。
