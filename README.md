# SlugGPS

面向《雨世界》（Rain World）的实时第二屏地图与导航系统。

在 Windows 游戏电脑上运行 SlugGPS，由 Remix 模组采集游戏状态，通过本地服务在电脑、手机或平板的浏览器中显示地图。无需启动游戏也可以浏览已安装的剧情地图；进入游戏后可实时跟踪位置和规划路线。

项目目前处于持续开发与验证阶段。本仓库主要用于源码、技术文档和导航研究，不等同于已发布的创意工坊模组。

## 主要功能

| 功能 | 当前能力 |
| --- | --- |
| 世界全览 | 按剧情浏览区域关系、业力门及观望者的传送关系 |
| 区域与房间地图 | 原生分层地图、平铺版式、房间地形、管道与连接 |
| 实时定位 | 玩家位置、换房跟随、管道状态、雨眠及遥测连接状态 |
| 路线规划 | 查找目的地和庇护所、跨区域路径、途经房间及下一管提示；不确定路段明确标记为地图估计 |
| 地图标记 | 静态生物生成、物品、回响、独立的实时生物雷达和剧透控制 |
| 第二屏 | 同一局域网内的浏览器访问、Remix 服务管理，以及实验性 Android 客户端 |

支持原版、倾盆大雨（Downpour）和观望者（The Watcher）的剧情地图，具体数据依赖本机游戏安装与剧情版别。平铺图优先使用已匹配的 Wiki 参考版式，未匹配部分自动布局。

## 快速开始

需要 Windows 游戏电脑及本机 Rain World 安装。源码运行需要 Python 3.11 或更新版本，编译模组需要 .NET SDK 8 或更新版本。

### 先看地图与模拟演示

1. 在仓库根目录双击 [start_demo.cmd](start_demo.cmd)，按需安装依赖。
2. 打开 [本机地图](http://127.0.0.1:8765/)，确认页面显示「模拟模式」。
3. 浏览地图或点击「最近庇护所」体验路线规划。

### 接入真实游戏

关闭游戏，在仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
powershell -ExecutionPolicy Bypass -File scripts/build_mod.ps1
powershell -ExecutionPolicy Bypass -File scripts/install_mod.ps1
```

双击 [start.cmd](start.cmd)，在游戏的 Remix 中启用 **SlugGPS Telemetry** 并应用，进入剧情后打开本机地图，确认「真实游戏」「实时」状态。也可通过 Remix 设置启用自动启动服务。

已有 Windows 独立包时可直接使用其中的安装脚本，无需另行配置开发环境。局域网访问须显式启用，默认关闭。独立包、卸载、平板连接、Android 和故障排查详见 [安装与连接](docs/INSTALLATION.md)。

## 系统架构

```mermaid
flowchart LR
    RW["Rain World"] --> MOD["Remix / C# 遥测"]
    MOD -->|"本机 UDP"| S["Python / FastAPI 服务"]
    DATA["本机游戏地图与房间数据"] --> S
    S <-->|"独立寻路进程"| NAV["默认及实验性规划器"]
    S -->|"HTTP / WebSocket"| WEB["Leaflet 网页"]
    WEB --> CLIENT["电脑 / 手机 / 平板"]
```

模组只读采集游戏状态；服务解析地图、管理会话并提供路线与实时数据；网页负责交互显示。导航研究与默认网页导航分离，未验证的模型输出不直接替换现有算法。详见 [架构](docs/ARCHITECTURE.md) 与 [协议](protocol/README.md)。

## 仓库结构

| 路径 | 职责 |
| --- | --- |
| [mod/](mod/) | C# 遥测模组、Remix 设置与服务生命周期 |
| [server/](server/) | FastAPI 服务、地图解析、定位与路线接口 |
| [web/](web/) | Leaflet 地图、交互与实时图层 |
| [android/](android/) | 实验性 Android 第二屏客户端 |
| [navigation_builder/](navigation_builder/) | 离线房间运动图、可达性分析与数据库构建 |
| [datasets/](datasets/) | 版本化的离线导航数据快照 |
| [research/](research/) | 运动机制研究与模型验证 |
| [protocol/](protocol/) | 遥测协议定义 |
| [scripts/](scripts/) · [tools/](tools/) | 安装、构建、诊断、模拟及数据工具 |
| [tests/](tests/) | Python、浏览器及模组协议回归测试 |
| [docs/](docs/) | 使用、设计、验收和研究文档 |

本地运行配置、缓存、构建产物与验收材料位于 Git 忽略的 `runtime/`，不应作为源码提交。

## 开发与验证

从仓库根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1 -Development
.venv/Scripts/python.exe -m unittest discover -s tests -v
```

构建、浏览器回归、模组协议测试、独立包及 Android 构建、热更新等详见 [开发与维护](docs/DEVELOPMENT.md)。游戏内测试须单独执行 [验收清单](docs/ACCEPTANCE.md)。

修改前阅读 [AGENTS.md](AGENTS.md) 和 [开发进度](docs/PROGRESS.md)；涉及房内可达性时，先阅读导航总体设计与接口规范。

## 当前边界

- 默认导航以地图连接和局部地形估计为基础，不能保证任意角色、环境或房内动作的真实可达性。Navigation Builder 的实验性证据不等同于实机成功。
- 世界全览用于浏览，不提供全览寻路；业力门信息为静态参考。观望者动态传送不按存档预测，跨裂隙导航暂未接入。
- 地图尺寸、版本或房间坐标无法核实时降级定位；部分观望者区域与社区预览只有房间级精度。
- 探索记录限当前网页会话，尚未接入真实存档探索状态和自定义区域。Rain Meadow 身份读取已实现，联机仍待实测。
- Android 客户端为测试构建；局域网 HTTP 未加密，仅在可信网络使用。实时生物雷达默认关闭。

最新进度、测试口径与待验证事项以 [PROGRESS.md](docs/PROGRESS.md) 为准。这里不重复记录阶段性测试数字。

## 文档索引

| 主题 | 入口 |
| --- | --- |
| 安装和使用 | [安装与连接](docs/INSTALLATION.md) · [地图使用指南](docs/USER_GUIDE.md) |
| 开发和验收 | [开发与维护](docs/DEVELOPMENT.md) · [架构](docs/ARCHITECTURE.md) · [坐标](docs/COORDINATES.md) · [地图界面验收](docs/MAP_UI.md) · [实机验收](docs/ACCEPTANCE.md) |
| 导航设计 | [总体设计](docs/NAVIGATION_DESIGN.md) · [Builder 规范](docs/NAVIGATION_BUILDER.md) · [运动机制](docs/NAVIGATION_MOVEMENT_SPEC.md) · [阶段规划](docs/NAVIGATION_ROADMAP.md) |
| 导航复现 | [离线复现](docs/NAVIGATION_RUN.md) · [实验路线接口](docs/ROUTE_PLANNER.md) · [运动采集](docs/MOVEMENT_CAPTURE.md) · [运动校准](docs/MOVEMENT_CALIBRATION.md) |
| 进度与历史 | [开发进度](docs/PROGRESS.md) · [地图修订任务](docs/MAP_REVISION_TASKS.md) · [阶段交接](docs/HANDOVER.md) |
| 数据来源 | [上游来源](docs/UPSTREAM.md) · [第三方声明](THIRD_PARTY_NOTICES.md) |

## 许可证与致谢

项目源码采用 [MIT License](LICENSE)。游戏资源、地图参考与第三方库适用各自的权利和许可，详见 [第三方声明](THIRD_PARTY_NOTICES.md) 和 [上游来源](docs/UPSTREAM.md)。本项目运行时优先读取用户本机安装的游戏资源。
