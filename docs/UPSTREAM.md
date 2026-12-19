# 上游项目与数据来源

以下是本次调研的 Git 提交。仓库以浅层、按需获取 Git 对象的方式检查，只读取相关文本与目录。选择本地 atlas 作为主数据源，是为了和本机 1.11.8 内容配对，同时避免依赖公开瓦片端点或下载整个地图仓库。

| 项目 | 检查的 Commit | 根许可证 | 检查内容与用途 |
| --- | --- | --- | --- |
| [RainWorldCompanion](https://github.com/mkiera/RainWorldCompanion) | `f9b40789b175b9cd8f84cf60739599cd4b59b62c` | 未找到明确授权文件 | 查看 `src/RWCompanion.Mod` 的 GameAccess、Plugin、LiveTransport 和 MeadowPlayers。它通过 Companion Hook 采集，维护 TCP 连接并读取 Meadow 玩家所有者信息。本项目独立使用本机程序集与只读 UDP 采集。 |
| [Rain World Modding](https://github.com/Rain-World-Modding/Rain-World-Modding.github.io) | `e45d9ba25a10f265bd5593693289438824ece5e0` | GPL-3.0，按仓库 LICENSE | 检查 BepInPlugins 指南与 Hooking 文档。参考 BepInEx / HookGen 的构建和加载约定，签名以本机 DLL 为准。 |
| [Rain Meadow](https://github.com/henpemaz/Rain-Meadow) | `d6cbc247982689f822e7079cbbd72716157a0ea6` | 未找到明确授权文件 | 检查 OnlineManager、Lobby、OnlinePhysicalObject、OnlineEntity、故事模式和 Mod 同步规则。以本机 Workshop DLL 中的 `lobby / map / owner / isMe` 核对独立反射读取。无需编译引用 Meadow。 |
| [原版交互地图](https://github.com/rain-world-map/rain-world-map.github.io) | `971e8c1c4bda681bb6cd29499cf8c52950ea4b5c` | CC0-1.0 | 检查 `map.html`、`slugcats.json` 与 `L.CRS.Simple`。地图使用 `region.json` 载入房间/连接图层和 256 px 瓦片。 |
| [原版生成器](https://github.com/rain-world-map/generation) | `ed3ce82b95473eef0267d68778b8cbe204b98983` | CC0-1.0 | 检查 `MapExporter/RegionInfo.cs` 与 `generateGeoJSON.py`，对照 devPos、尺寸、相机原点、瓦片行翻转、20 单位地形格与出口格中心。实现基于本机 atlas 的坐标适配。 |
| [NobleCat57 地图](https://github.com/NobleCat57/NobleCat57.github.io) | `54df70e8c16030b2a8a89b2933fef2f0ef6f2d46` | CC0-1.0 | 检查剧情映射和远程数据位置，与扩展 Downpour 地图同一提交。它包含更细的放置物信息，项目保留游戏原生地图与核心 POI。 |
| [扩展 Downpour 地图](https://github.com/Rain-World-Downpour-Map/rain-world-downpour-map.github.io) | `54df70e8c16030b2a8a89b2933fef2f0ef6f2d46` | CC0-1.0 | 检查 `map.html` 的 `region.json`、各剧情相机瓦片和对象图层。其数据适配面向较早游戏布局，当前采用本机 Downpour atlas 与世界文件。 |
| [简体中文地图](https://github.com/rain-world-map-sc/rain-world-map-sc.github.io) | `029846b29f9921d70412eeb811377d136e5d0598` | MIT | 检查 `map.html`、`rw-map.html` 与资源定位。该组织的 [generationPlus](https://github.com/rain-world-map-sc/generationPlus) 在检查时与原生成器同一提交。SlugGPS 界面和中英文 ID 对照独立维护。 |
| [Watcher 地图](https://github.com/alduris/watcher-map) | `dc52c15a632dd2ee45b55bf717dd005ae1e9fa80` | 未找到明确授权文件 | 可选导入器读取 `regions.json` 和 `slugcats/{region}/Watcher/region.json`，在本机缓存房间、轮廓、连接、标签、裂隙和生成点。选定的守望者、生物和裂隙图标也只保存在本机缓存。 |
| [Leaflet](https://github.com/Leaflet/Leaflet) | `d15112c9e8ac339f0f74f563959d0423d291308d`（1.9.4） | BSD-2-Clause | 使用该发行版的 JS、CSS、图标和许可证，网页可离线运行。 |

原版站点的瓦片与 GeoJSON 在 [rain-world-map/vanilla](https://github.com/rain-world-map/vanilla/tree/6bf584f4452e3a630e3fb8156055630d8c19af39) 和 [rain-world-map/msc](https://github.com/rain-world-map/msc/tree/2c54f21e98deca6e80767c83317ba101432daad8)，按 `{campaign}/{region}/region.json` 组织，同目录下为 `{z}/{x}_{y}.png`。扩展前端与中文地图还引用 [NobleCat57 的 vanilla-1.9.07b](https://github.com/NobleCat57/vanilla-1.9.07b) 与 [msc-1.9.07b](https://github.com/NobleCat57/msc-1.9.07b)。公开前端的代码许可不延伸为游戏美术的再分发授权。

实际运行数据来自 Steam app 312520 的 `RainWorld_Data/StreamingAssets`。原版 `world` 目录含 12 张区域 atlas（约 0.53 MiB），Downpour 的 `mods/moreslugcats/world` 含 34 张（约 2.19 MiB，包含剧情变体）。解析同名 `map_image_*.txt`、`map_*.txt` 与 `world_*.txt`。Downpour 优先使用同一目录中的匹配 atlas 与元数据，房间的世界连接优先取本地 `mergedmods`。本机仅安装了 Watcher 的 Remix 占位目录，Steam 清单未列出 Watcher depot。

剧情与可选区域来自本机 1.11.8 的 `SlugcatStats.SlugcatStoryRegions` 和 `SlugcatStats.OptionalRegions`。Watcher 社区预览以该数据源的区域坐标统一绘制轮廓、连接、标签和裂隙，仅在房间 ID 匹配时显示房间级定位。传送目的地取 `warppoint_features` 的显式字段。导入器仅在手动运行时联网，瓦片和社区前端代码均未纳入项目。

## 房间细节对照

扩展地图现网的 `map.html` 和 `global.js` 将瓦片、`geo_features`、`tilenode_features`、`creatures_features`、`placedobject_features`、`roomtag_features` 分开加载。原版交互地图另用 `spawn_features`。SlugGPS 复用扩展站点的符号映射和原图标，并直接读取本机房间的地形、管道路径、世界生成配置和设置文件。

图标导入读取扩展 Downpour 站点部署的名称映射和 PNG 文件。缺少的生物图标及解锁物标记取自 [Rain World Wiki 生物表](https://rainworld.miraheze.org/wiki/Creatures)、[竞技场](https://rainworld.miraheze.org/wiki/Arena)、[广播](https://rainworld.miraheze.org/wiki/Broadcast) 和 [观望者地图](https://github.com/alduris/watcher-map)。具体文件见 `tools/import_map_symbols.py`，图片只保存在本机缓存。其中两个可选源文件未返回图像，即 `Dead_Seed_Cob_icon` 和 `Slugcat_icon`。已有符号保存在忽略的运行缓存。许可证声明见 [第三方声明](../THIRD_PARTY_NOTICES.md)，原有符号由 [扩展 Downpour 站点](https://rain-world-downpour-map.github.io/) 提供。

对照从该站点实际引用的三个数据文件读取，记录了每个文件的 SHA-256，并用出口及地形格重新对齐。选择原版剧情时按原版世界文件显示现行配置，因此某些巢穴与 Downpour 网图不同。[求生者 SU 数据](https://raw.githubusercontent.com/NobleCat57/vanilla-1.9.07b/v1.9.07b/white/su/region.json) · [求生者 HI 数据](https://raw.githubusercontent.com/NobleCat57/vanilla-1.9.07b/v1.9.07b/white/hi/region.json) · [僧侣 SU 数据](https://raw.githubusercontent.com/NobleCat57/vanilla-1.9.07b/v1.9.07b/yellow/su/region.json) · [本机对照结果](../runtime/evidence/phase2-upstream.json)
