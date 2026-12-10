# 开发进度

- 已定位本机 Steam Rain World 1.11.8（build 22785462）、Downpour depot、BepInEx、HookGen 和 Rain Meadow Workshop 0.1.16.3。游戏未运行。已通过 Mono.Cecil 检查游戏钩子、房间及地图签名。
- 上游以 Git partial clone 检查源码和目录。地图采用当前安装中已存在的 3 层 atlas 与世界图，Leaflet 1.9.4 本地引入。
- 已实现 UDP 会话存储、HTTP / WebSocket、原版与 Downpour 地图索引、真实本地地图按需缓存、有向房间和门连接导航、中文第二屏。解析 268 条剧情/区域记录，预热 138 张地图层。
- Mod 目标改为与本机 Unity 2020.3 一致的 .NET Standard 2.0。编译无警告或错误，安装包仅含 Mod 自身文件。打包的发送器已在 .NET 中通过真实 UDP 校验。
- 18 项 Python 和 7 组浏览器测试均通过。收包延迟、工作集、浏览器截图以及启动、诊断、安装、卸载均有本机验证。见 [交接](HANDOVER.md)。
- 剩余人工验收为 Remix 加载、独立游戏存档内的真实剧情采集、Rain Meadow 和物理平板网络。原游戏目录与存档保持原样。
