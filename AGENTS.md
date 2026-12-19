# SlugGPS

默认使用中文。先读 README 和 docs/PROGRESS.md。改动跨模块时读 docs/ARCHITECTURE.md，改动坐标时同时读 docs/COORDINATES.md。

- 从仓库根目录运行 Python 模块。后端在 server/app（动态生物管理在 server/app/creatures.py），浏览器代码在 web（实时生物图层在 web/src/creatures.js），采集 Mod 在 mod（生物采集器在 mod/src/CreatureTracker.cs）。
- 测试入口为 `python -m unittest discover -s tests -v`。浏览器验收使用 `python -m tests.browser_fixture`、`tests/browser_check.js`、`tests/browser_details.js` 和 `tests/browser_creatures.js`。上游数据对照见 `tests/compare_upstream.py`。游戏内验证单独记录。
- 保持 UDP 在 127.0.0.1。LAN 模式服务默认由用户显式启动。
- 只读访问游戏数据。构建引用本机程序集，勿提交游戏 DLL、地图原图、运行缓存、配置或存档。
- 切勿以模拟状态标记真实游戏在线。只有被验证过的变换才输出精确标记。
- 更新 docs/PROGRESS.md 时记录实际验证结果与阻塞。
- 开展 Navigation Builder 相关开发前，必须阅读 `docs/NAVIGATION_DESIGN.md`、`docs/NAVIGATION_BUILDER.md` 和 `docs/NAVIGATION_MOVEMENT_SPEC.md`。总体设计文档规定需求、阶段边界与架构决策；Builder 文档规定数据接口；Movement Spec 是运动机制研究参考，不应将未经验证的仿真假设视为实机事实。未经明确要求，不扩大当前阶段的开发范围。

## 文档维护

- 默认使用简体中文；保留必要的英文技术术语、代码标识与原文引用。不要求同步维护英文 README，创意工坊介绍与源码文档独立。
- README 是稳定的项目总览与入口，不是更新日志。功能发生变化时修改所属章节，删除已过时的描述，不在文首连续追加新功能。
- 安装、连接和常见故障写入 `docs/INSTALLATION.md`；地图操作写入 `docs/USER_GUIDE.md`；构建、调试和维护写入 `docs/DEVELOPMENT.md`；架构、协议、导航规范等各归其位。
- 区分已实现、实验性和计划中的能力；不将离线模型、模拟测试或静态地图覆盖描述为实机验证。阶段性数据和测试证据归入 PROGRESS 或专项文档。
- 重构文档时核对代码、命令和相对链接；迁移内容时更新引用，不无故删减历史研究证据。Git 忽略的 runtime 产物应明确标为本地文件。不得虚构截图、发行版本或测试结果。
