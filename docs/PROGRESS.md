# 开发进度

## 世界全览

- 观望者改为编号联动和单条曲线。按本机房间配置及 OverWorld、WarpPoint、SpinningTop 的处理规则，分开显示回响、涟漪、区域级条件去向和动态落点。35 区均有跨区关系，89 条已知房间记录按方向统计，另有业力门与未确定目标房间的连接。未按存档推演动态传送，未实机验证。Python 128 项中 112 通过、16 跳过。

- 复查后补充圣徒九处剧情地名。夜猫兼容 ID 保留，常规选择隐藏。索凡希尔使用独立 VS。入口移至浏览面板标题栏，悬停覆盖区域内空隙。
- 观望者 SU、HI、CC、SH、LF 从本机 consolefiles/watcher 和房间文件重建平铺底图，优先沿用原版 Wiki 共用房间锚点。未校准实时坐标，仅房间级定位。Edge 验证五区底图、手机面板及 HI 空隙悬停。Python 127 项中 111 通过、16 跳过，管道测试 5 项通过。

- 「查房 → 浏览地图」进入当前剧情全览，关闭后保留原地图。原版与倾盆大雨按剧情及可选区生成，门槛按实际入口侧匹配本机 locks.txt，仅作静态参考。观望者的传送数据见上方复查。全览无导航。墙壁配色共用区域地图偏好，新用户默认暗墙、亮空地。
- 按 [中文 Wiki 区域表](https://rainworld.miraheze.org/wiki/Regions/zh-hans) 统一 52 个区域名。Edge 已逐一打开 15 套剧情全览，中文名更新后复查观望者、倾盆大雨求生者和圣徒。Python 126 项中 110 通过、16 跳过，管道连线测试 5 项通过。未逐门或逐传送实机验证。

## 管道虚线与导航路径

- 细节图层将可核实的出口格序列接入跨房间连线。房内快捷、跨房间、生物、封闭与死路虚线独立控制。Edge 模拟复核 CC_F01 ↔ CC_C03 在平铺与分层下的两端及分类开关，`browser_flat_hud.js` 通过，导航端点最大偏差约 0.2 CSS 像素。
- 本机 1.11.8 的 298 张区域图按有向连接检查，47,583 个可绘制出发端中 47,545 个能按管口格与出口槽核对，其中 11,482 个会拐弯。34 个缺可信尺寸或文件，另 4 个为原版各剧情 LF_E01 → LF_D01 的一格偏差。批量模拟完整路迹时未发现缺路径、穿第三间房或反向不一致。未实机过房。

## Wiki 平铺版式复核

- 对 66 套新增版式分别比较原版式、Wiki 匹配位置及按邻接关系调整后的候选。对重复命中的房间按相邻管口距离判别归属，用调整前的自动布局估算局部偏移，再按前端实际路径检查绕行、交叉和共线。更新 64 套，保留 WRFB、WSKC 和原有 SU、HI、DS 六套。独立包构建清单已加入版式 JSON，尚未重新打包。
- 以本机 1.11.8 的 `runtime/evidence/map-revision/final/` 为基线，298 张中 250 张房间坐标有变化，连接数据逐图相同。23,797 条完整通路中直线 17,680 → 18,025，折点 11,990 → 10,634，交叉 2,076 → 1,329，共线重叠 114 → 20。158 张交叉减少，其余持平。房间重叠、越界、穿第三间房和端点错位均为零。WARF 仍有 32 处交叉。
- 本地[版式对照](../runtime/evidence/map-revision/review/compare.html)含 66 套新旧示意图及 9 张 Edge 模拟截图。几何检查用 `export_regions.py` 和 `geometry_audit.mjs`，输出到同目录的 `review/`。地图相关 Python 32 项、Node 4 项通过。未实机过房。

## 地图通路修复与 D0 版式样例

- **A（可重复核对）**：新增 `runtime/evidence/map-revision/` 核对与几何检查工具（`audit.py`、`export_regions.py`、`geometry_audit.mjs`、`fetch_wiki_index.py`、`d0_fetch_and_match.py`、`d0_solve.py`），基线（`baseline`）与旧报告逐项一致：298 张区域图（含 5 张仅预览）、295 组门中 `198` 直连 / `82` 缺门房间 / `15` 不直连、103 条缺失门连线、世界文件遗漏 158 对门和 2 对 `WAUA_A11B`。
- **B（门节点恢复与跨区寻路）**：在 [maps.py](server/app/maps.py) 恢复世界文件中有效但缺 `map_image_*.txt` 矩形的 122 个逻辑门节点（`geometry_status: "logical_only"`），保留邻房真实出口格并标记 `gate_target_region`，不影响既有平铺版式与房间级定位；`maps.py`、`details.py`、`main.py` 共用基于当前剧情 `story | optional` 区域的 `resolve_gate_partner`。修复后（`after-d0`）：**295/295 组跨区门（590/590 方向）一步直达**，缺失门连线 `103 → 0`，遗漏门对 `158 → 0`；原版及倾盆大雨 `HI_A19 ↔ GW_B01`、`SH_C11 ↔ SL_C11`、`UW_C07 ↔ SS_D08` 均在纯图和房内通行模式下连通，圣徒 `GATE_HI_SH`（HI↔CL）与 `GATE_GW_SH`（GW↔CL）由 54–77 步绕行恢复为 1 步直达。
- **C（多管口与差异核对）**：`maps.py`、`details.py`、`flat-links.js`、`chart.js` 改按 `exit_slot` 与 `(source, exit, target, arrival)` 区分并行管口并仅在物理通道完全一致时倒序复用。`downpour-*/RM`（`RM_LCUPSIDE ↔ RM_CONSTRUCT`）与 `watcher/WRSA`（`WRSA_WEAVER02 ↔ WRSA_WEAVER03`）均保留 2 个独立出口（`parallel_pairs=11`）。已复核 `HI_C04`/`SU_B06` 原版底图宽度偏移、`WARG_G12`（本机 `x=38`）、`WTDA_Z11`（高度 35 vs 39）、27 条仅参考图连线（中转房隔开）、圣徒 `SL_A06 ↔ SL_C06SAINT` 及 `WAUA_A11B` 事件房，均保持原状或单列记录。
- **D0–D5（全区域 Wiki 平铺版式）**：[flat_guides.py](server/app/flat_guides.py) 新增剧情级 `CAMPAIGN_GUIDES`、`apply_guide_with_status` 及 `flat_guides_data.json` 外部数据表；`flat.svg` 地址纳入平铺坐标哈希以刷新缓存。排查并修复两类匹配缺陷：① 灰阶区域（`SH`/`SS`）在旧 `ptp > 28` 掩码下丢失灰阶房间，改为 `alpha > 32 & max(RGB) > 28`；② 相同尺寸的庇护所/业力门（如 `CC_S01`/`S06`/`S07`、`GATE_UW_LC`/`UW_SS`/`DS_SB`/`SU_DS`/`LF_SU`）易跨区误匹配，在 `d0_solve.py` 加入基于邻接关系与全局 `auto` 偏移的图拓扑一致性剔除与多轮重锚，全部 67 套求解中 `gate`/`shelter` 最大边长降至 `<= 125` 格。共注册 **72 套** Wiki 专用版式（原 6 套 `SU/HI/DS` + D0 四套 `GW/MS` + D1–D5 六十二套，含守望者 26 区），**`guide_matched` 从 `42 → 294 / 298`**；余 4 张保持自动排布：`watcher/WMPA`、`watcher/WPGA`、`watcher/WVWB`（Wiki 区域汇总页无对应静态图）与 `watcher/WRSA`（Wiki 仅绘制 6/16 房，匹配率 37.5%）。`SU/HI/DS` 六套保持 `294/361` 直线无回落。
- **E（验证与边界）**：全量 298 张几何审计（`runtime/evidence/map-revision/final/geometry.json`）：`0` 重叠、`0` 越界、`0` 穿第三间房、`0` 缺路径、`0` 反向不一致、`0` 端点错位；总直线 **`4,592 → 17,680 / 23,797`**（`19.3% → 74.3%`），折点 **`34,859 → 11,990`**（`-65.6%`），交叉 `2,987 → 2,076`、共线重叠 `167 → 114`，`flat_links` p50 `0.94 ms` / p95 `17.62 ms`。Python 全量测试 **122 项通过（16 项因缺离线快照/P7 库跳过）**，`node --test tests/flat_links.mjs` **4/4 通过**，`compare_upstream` 全项匹配。Edge 浏览器实渲染抽检 `SU`/`CC`/`GW`/`MS`/`SH`/`CL`/`WARF` 全部 0 报错通过，[对照索引](runtime/evidence/map-revision/index.html)已更新。**待验**：`browser_ui.py` 中 `tablet_route` 的 `#route-edge` 断言在无显式等待时偶发超时（单独复测正常可见）、`browser_check.js`/`browser_details.js`/`browser_creatures.js`/`browser_flat_hud.js` 独立脚本全量回放及游戏内实机过房。

## 白猫管口判图试验

从 Phase 0 快照 `1844f0dd` 选取 60 间房，按普通重力、普通白猫、无初始道具独立读图。Luna 6、Terra 6.1、Sol 6.2 各判 354 个方向，合并难度后 190 个方向三者一致。图内格网与房内管道显示隔离的 52 个方向中，三组分别放行 52、12、8 个。仅 8 个方向另有封闭静态地形隔离证据。三组均未给出「有条件」。模型输出不接入正式导航。角色、特殊重力、辅助生物和动态能力仍需分条件验证。

在空的 `runtime/navigation-builder/portal-pilot` 目录运行 `python -m tools.portal_pilot` 准备输入。按 `prompt.txt` 分组独立读图，首轮和 `repeat` 各保存 `luna.txt`、`terra.txt`、`sol.txt`，再用 `python -m tools.portal_review` 生成 `results.json` 与离线 `review.html`。七间复判共 46 个方向，状态重合数依次为 44、32、37。72 个输入文件在临时目录重建后逐字节一致。Edge 三种视口已测方向切换、筛选、保存和导入导出。未实机验证，不将一致率当作准确率。

## Wiki 平铺试排与剧情连接

- 平铺连线优先走直线，错位时沿房间间隙走带小圆角的折线。SU、HI、DS 六张参考图微调房间位置，完全对齐的连接从 81/361 增至 294/361。浏览器确认三个区域的原版和倾盆大雨版均按此显示。268 份本机剧情区域图的 22,327 条双端完整连接均生成路径，未穿过第三个房间。反向路径和端点一致，仍有十字交叉。用 `node --test tests/flat_links.mjs` 验证直线、反向、缺端点与多次绕行。
- SU、HI、DS 按 [Wiki 区域地图](https://rainworld.miraheze.org/wiki/Regions/zh-hans) 分原版和倾盆大雨版排布。为保留完整房间矩形，错开了部分支线和庇护所。HI_B05 依 Wiki 位于 HI_A16 左上方，与 devPos 左右关系相反。本机 1.11.8 共检查 42 份区域图、2,296 个房间、2,602 条去重连接，无房间重叠或连线穿过第三个房间，工业区和倾盆大雨排水系统仍有连线相交。
- 剧情条件中的数字从 1 起计，指原始 DISCONNECTED 槽的序号。修复后，圣徒 MS 与[动态地图](https://rain-world-downpour-map.github.io/map.html?slugcat=saint&region=MS) 的 162 对跨房间连接及两端出口格全部一致。SU_B14 与 SU_B14SAINT 共用地图矩形，只显示当前连通的版本。缺少地图端点的圣徒 SU、SL 连接由本机房间文件核实。
- Python 94 项通过，1 项因未编译 P7 数据库跳过。浏览器模拟验证工业区和 MS_ARTERY12 的导航端点，最大偏差约 0.2 CSS 像素。0.3.2 Windows 预览包解压后已验证读取 SU 布局和 MS 寻路，未安装或实机过房。

## Android 0.1.1 与地图标记

模拟器覆盖安装并检查连接和设置页。浏览器已验证图标缩放、蓝果筛选、实时雷达开关保留及回响剧透开关。回响按 1.11.8 原版与 Downpour 的 11 个候选房间读取剧情放置数据，限制在剧情和可选区域并核对房间尺寸。未验证实际触发条件，新增区域需要补充候选。

## Android 0.1.0 测试版

Android 36.1 模拟器连接 10.0.2.2:18782 的本机测试服务，SU_A22 模拟地图显示、WebSocket、退出后台释放常亮、关闭常亮和重启自动连接通过。Windows DNS-SD 本机注册返回 0。Python 89 项通过，1 项因缺 P7 数据库跳过。实际平板扫码、跨设备发现、长时间运行和真机方向锁定仍待测。

## 阶段 5 · 构建 Windows x64 独立包并验证安装流程

0.3.0 独立包解压后使用内置 Python 启动回环服务，首页、版本、SU 平铺和 SU_A22 到 SU_A23 寻路均返回 200，退出码 0。临时模拟游戏目录首次安装、重复安装和卸载通过。未改真实游戏目录，未验证实际加载和局域网平板访问。

## 阶段 4 · 隔离寻路计算并支持本机切换进程与数据

正式入口用独立进程执行寻路。测试已覆盖旧请求类型的结果一致性、替换及初始化失败保留旧进程。校验并解包版本化快照后 Python 89 项通过、1 项缺 P7 数据库跳过。初始化检查无法证明新算法正确。

## 阶段 3 · 热替换样式并在服务和脚本更新后恢复页面

Edge 模拟遥测回归和模拟版本变更通过，CSS 更新保留页面，脚本更新触发页面刷新并恢复连接。Python 82 项通过、7 项因快照跳过。浏览器全屏不能自动恢复。

## 阶段 2 · Remix 管理地图服务和局域网访问

0.3.0 用本机游戏程序集构建通过。测试实际启动回环子进程，验证二维码输出、已有实例识别和父管道断开退出。需用新版安装脚本写入项目路径。未在游戏内验证 Remix、二维码扫描、退出与重启。连接数按 WebSocket 计。

## 阶段 1 · 持久化布局和地形并改善地图加载恢复

同一基准重建应用后 SB 双请求 22/21 ms，SU 17 ms，HI 20 ms。冷生成 SB 约 2 秒。按实时区域后台预热默认配色及相邻区域。前端图层逐个显示，读取超时 12 秒、重试一次。Python 81 项通过、7 项跳过，Edge 模拟遥测桌面、平板、手机 UI 通过。真实局域网 P95、后台预热对实际游戏的影响仍待测。

## 阶段 0 · 增加地图加载计时和并发基准

运行 `python -m tools.map_benchmark`，本机 TestClient 双请求 SB 冷加载 3584 ms，重建应用后 2855 ms。SU、HI 冷加载 763、774 ms。浏览器用 `console.table(window.slugGPSLoads)` 查看最近请求及覆盖层绘制帧，服务端看 Server-Timing 和 `/api/health`。Python 80 项通过、7 项跳过。尚无真实局域网平板和游戏运行时数据。

## 基于地形拓扑与关键断点的混合导航模型

- 新增可选 `navigation_builder hybrid`（[hybrid_topology.py](navigation_builder/hybrid_topology.py)、[hybrid_solver.py](navigation_builder/hybrid_solver.py)），落实「普通地形用拓扑，困难地形用物理」：阶段 1 压缩双向普通通行区域（地面、1 格台阶与 `45°` 斜坡、竖/横杆、竖窄道与房内快捷管道）并保留单向受控下落边；阶段 2 独立锚定进/出管口（含 1 格悬唇、紧邻斜坡、竖向管口与单向板盖口）；阶段 3 仅跨不同区域或未接顶管口调用校准跳跃、助跑跳、空中抓杆与投掷扑跳验证；阶段 4 输出分层证据并生成代表性房间诊断 SVG。原有严格模型与网页默认导航保持不变。
- `SU + HI` 小跑（125 唯一地形 / 1,616 实例 / 6,602 出口对）串行（35.08 s）与 8 核（12.45 s）结果哈希一致（`455a1d68...`），进出管口接入率达 `99.18%`，累计可达 `2,187` 对（33.13%，较严格基线 28 对显著提升）。
- 16 核全量运行（1,631 唯一地形 / 19,403 实例 / 78,726 玩家出口对）耗时 `83.79 s`（数据库约 `112.3 MiB`，`result_content_sha256`：`a8c565e6...`）：进/出管口接入率 `91.35%`，累计可达 `15,001` 对（`19.05%`，覆盖 `547` 份唯一地形；纯拓扑 `12,596` → 加跳跃 `14,453` → 加投掷 `15,001`），`BLOCKED 80`（`VS_B08` 零误判），全部 `15,001` 条路径自动审计 `0` 违规。
- 新增 `WallJump`、`Chimney`、`LedgeGrab`、`PoleLeap` 与 `CORRIDOR_V` 严格判定及全量消融（[hybrid_topology.py](navigation_builder/hybrid_topology.py)、[hybrid_solver.py](navigation_builder/hybrid_solver.py)、[run_hybrid_ablation.py](tools/run_hybrid_ablation.py)）：剔除 `319` 处孤立 1 格悬坑通道并补通 `888` 处单壁 T 形分支；按源码双体块模型接入 2–4 格宽连续对墙烟囱通道、单次 `WallJump` 与 `CATCH_WALL`、3 格 `LedgeGrab` 及竖杆 `PoleLeap`（均显式标为 `source_sim_approximation`，并更新待实机校准清单）。16 核全量 6 档消融在 `baseline`（`15,001` 对 / `19.05%`）基础上依次递增至 `corridor_fix` `15,277`（+276）、`plus_chimney` `16,618`（+1,341）、`plus_wall_jump` `17,541`（+923）、`plus_ledge_grab` `19,087`（+1,546）、`full` **`21,724` 对**（`+2,637`，总增 `+6,723`，达 `27.59%`，覆盖 `674/1,631` 唯一地形，单次耗时 `109.0 s`）；全路径安全审计 `0` 违规，`VS_B08` 隔离反例 `0` 误判。
- 49 项离线导航与动作校准单元测试全部通过（`tests.test_hybrid_navigation`、`tests.test_calibrated_batch`、`tests.test_movement_*`、`tests.test_navigation_*`），详细消融结果与待校准项见 [NAVIGATION_RUN.md](NAVIGATION_RUN.md)。

## 实机动作校准批处理与全量离线分析

- 新增可选 `navigation_builder batch`（`navigation_builder/calibrated_batch.py`），将 `actions.json` 实机白猫动作模板（含单矛 `+4/+5`、矛后接石 `+4/+9..+11`、双石 `+4/+10`，排除时序异常 `032112`）及 ±0.15 格起跳 / ±1 tick 出手扰动余量评估接入离线可达性图，支持按唯一地形哈希多进程并行与 SQLite `--resume` 增量恢复。原有 `compile` / `reach` / `calibrate` 与默认网页导航保持不变。
- `SU + HI` 小跑（125 唯一地形 / 1,616 实例 / 6,602 出口对）串行（8.24 s）与 8 worker（8.70 s）结果 SHA-256 一致（`44f3bb46...`），合成扰动回归 `9/9` / `6/9` / `3/9` / `0/9` 对齐。
- 16 worker 全量扫描（1,631 唯一地形 / 19,403 实例 / 78,726 玩家有向出口对）耗时 26.01 s（`result_content_sha256`：`f60c3e90...`）：无道具基线 `REACHABLE 11 / CONDITIONAL 2 / BLOCKED 80 / UNKNOWN 78,633`；带道具后 `CONDITIONAL` 增至 `30`（新增 `HI_C04` 跨剧情 28 对稳健 `throw_pounce_spear_then_rock` 候选，`water_model_missing` 由 560 降至 532），原 `SI_C04` 11 对标记为 `临界`（7.0 u 边距与 1/3 扰动通过）。`white/SU/SU_A02` 与 `white/SU/SU_B07` 双轨保留实机录包与模型结果，未硬编码通过。
- 离线新增及原有测试运行结果：`python -S -m unittest tests.test_calibrated_batch tests.test_movement_capture tests.test_movement_calibration` 16 项通过；全套 `python -m unittest discover -s tests -v` 共 94 项中 91 项通过、1 项跳过（无 P7 库）、2 项因沙盒禁止读取工作区外 `D:\Steam\steamapps\libraryfolders.vdf` 报错。剩余主要模型阻塞：管口 1 格悬唇与竖向管口衔接（61,656 对）、1 格隧道掉头与跌落、斜坡、空中抓杆及非标/水域环境（14,776 对）。

## Navigation Builder Phase 0

- 已从本机 Rain World v1.11.8 导出原版和 Downpour 的 14 个剧情版别、268 个剧情区域记录。19,403 个房间实例通过结构与哈希校验，合计 1,631 份唯一地形，重复率 91.59%，有向出口组合 92,286。压缩数据约 6.73 MiB，报告见 `runtime/navigation-builder/full/report.json`。
- 本机无守望者原生世界和房间。全量导出没有因缺失或坏地形文件拒绝实例，报告仍列出 8 个 atlas 尺寸冲突、122 个无 atlas 矩形的实例和 158 个未定位至地形格的生物刷新节点。另有出口槽位不匹配等诊断，详见报告。有效地形按关卡文件自身的尺寸与格数确认。
- 本地回归集保留 `SB_H02`、`LF_H01` 和 `SU_A20` 的 42 个剧情实例，逐格与安装文件对照一致。合成数据和真实导出均通过 `python -S` 的独立加载校验。44 项 Python 测试通过。模拟游戏发现失败时，41 项测试通过，2 组依赖实际安装的测试跳过。
- 6 组浏览器回归通过，覆盖地图导航、房间细节、静态和实时生物、平铺 HUD、跟随和跨循环导航。浏览器测试使用模拟遥测。
- 格式、再导出命令、已知限制和后续任务见 [Navigation Builder 开发规范](NAVIGATION_BUILDER.md)。

## 房间通路、路线提示与平铺布局

- 舌草与蝠蝇巢按相邻地形格合并；实时蝠蝇在房间细节也按群显示数量。农场阵列 `LF_H01` 的 154 个舌草地形格显示为 33 处。
- 导航按具体的进入和离开管口搜索，避开被实体墙分隔的通路。代价和提示参考上行落脚、攀爬、落差和舌草，区域存在雨鹿生成时提示可能需要雨鹿。路线中的动态通行条件仍需实机确认。实测 `LF_A13 → LF_D04` 会绕经 `LF_A12`，经过 `LF_H01` 的路线会显示雨鹿提示。
- 268 份本机剧情区域的平铺范围无房间重叠。39,318 条原有左右方位明确的有向连接中，方位反转从 435 条减至 0。房内和区域出口仍共用原有坐标转换。
- 40 项 Python 测试和六组浏览器回归通过，覆盖桌面及手机整房间跟随、视野外管口定位、雨眠期间刷新页面、下一循环保留目的地。局域网服务已重启并接回真实游戏遥测，已在 `SB_S06` 实机雨眠时创建并显示前往 `SB_GOR01` 的路线。跨循环保留目的地使用模拟遥测验证。

## 平稳跟随与管道候场

- 角色在画面中央的缓冲区内移动时，镜头保持原位。走出缓冲区后，地图平滑移回可视范围。「定位」可立即居中，「适配新房间尺寸」在出管后执行。
- 暂缺可靠位置时保留当前会话内最后确认的管道或身体位置。玩家坐标插值使用玩家快照序号，生物雷达增量不会改变插值节奏。
- 浏览器回归测得小范围走动和无管道标志的候场期间底图位移均为 0 CSS 像素，越界触发的 109 像素平移分多帧完成。局域网页面已连接真实游戏遥测，新镜头的受控测试使用模拟遥测。

## 雨眠定位与庇护所入口

- 地图区域标题与已启用的 HUD 共用顶部一排。庇护所图标显示在相邻房间通往庇护所的管口，房间保留编号、点选和导航。只有房内位置已知的社区预览仍使用其原标记。
- Mod 在雨眠与梦境界面继续发送最后一帧可靠的剧情定位，地图显示「最后确认位置」并保留本轮轨迹。浏览器也兼容旧版在过渡时发送的空快照。返回游戏后恢复实时定位。
- 37 项 Python 测试及五组浏览器回归通过。浏览器覆盖模拟雨眠、雨眠期间重新开页、恢复精确定位、320–1280 像素视口，以及工业区分层和平铺地图的庇护所入口。新版 0.2.0 已安装到本机，实际局域网遥测已确认 `HI_S01` 雨眠期间保留位置，醒来后恢复精确定位。

## 第三阶段 · 实时生物雷达

- 依据本机 Rain World v1.11.8 `Assembly-CSharp.dll` 反编译结果（保留在 `runtime/research/phase3/`）完成 `CreatureTracker` 与 `Sender` 分片扩展，支持已实体化生物（10 Hz）、当前区域抽象生物（2 Hz）、稳定 `EntityID`、身体主块 `mainBodyChunk` 锚点、快捷管道格、巢穴、速度、变种与可选关系提示，并排除玩家及 Rain Meadow 远端玩家化身。
- 扩展协议至 `creatures_snapshot`（保留 `protocol_version: 1` 与旧版玩家 `snapshot` 完全兼容），更新 `protocol/telemetry.schema.json`、`protocol/examples.json`、`protocol/README.md` 与 `tools/simulator.py`。
- 新增 `server/app/creatures.py`（`CreatureStore`），实现会话隔离、有界分片重组、丢片保护、生命周期追踪、坐标投影复用与 `/api/health` 诊断字段。
- 新增 `web/src/creatures.js`（`LiveCreatureLayer`），默认关闭实时生物雷达并独立于静态巢穴生成图层；支持总览房间数量聚合、细节级 Marker 复用与平滑补间、抽象/死亡/管道/过期样式区分、速度方向箭头、有界不跨房历史轨迹、分类与当前房间过滤及可折叠当前房间统计面板。
- 36 项 Python 自动化测试全部通过；`.NET` `SlugGPS.dll`（0.2.0）编译 0 警告 0 错误，并通过扩展的 `tests/mod_wire.ps1` 环回分片 UDP 实测。5 组浏览器测试（`browser_creatures.js` 及 `browser_check.js`、`browser_details.js`、`browser_tracking.js`、`browser_flat_hud.js`）全部通过，零页面报错或外部请求。
- 10/50/100/300 实体基准测量：Mod 序列化分片保持 <= 6,344 B（300 实体 10 包平均 1.8 ms），本地双 WebSocket 端到端中位延迟 1.34 ms–12.40 ms。真实游戏内主线程采样耗时与游戏内联机实测待用户退出当前运行的 `RainWorld.exe`、执行 `scripts/install_mod.ps1` 更新 `0.2.0` DLL 后按清单验收。

## 追踪与显示设置

- 左栏独立关闭，已选 HUD 排在地图顶部。自动跟随始终围绕玩家标记居中。设置可切换亮墙和暗墙，也可限制每个浏览器的快照刷新频率。
- Mod 从游戏的管道运输对象读取地形格。网页在换房候场缺少坐标时保留最后确认的标记，同房间的身体和管道坐标连续补间。
- 29 项 Python 测试通过。Remix 构建无警告，环回 UDP 实测可发送新增管道格字段。浏览器模拟进管道、候场和出管道，跟随中心偏差小于 1 CSS 像素。真实游戏内验证待安装新包后进行。[顶部 HUD 截图](../runtime/evidence/tracking-top-hud.png)

## 平铺、导航与地图 HUD

- 分层和平铺在各缩放级别复用底图。平铺模式参考本机房间平面坐标，保留实时定位、出口和路线。导航去掉沿途房间色块，普通连接虚线与导航线复用同一条出口曲线。房间内管道虚线默认关闭，可单独开启。
- 当前位置、浏览地图和导航可一起或单独折叠到地图 HUD。设置窗格集中管理 HUD、显示选项和各类管道标记。
- 26 项 Python 测试通过。本机 268 条剧情和区域记录的平铺房间范围均无重叠，44,595 条双端坐标可用的有向连接均有出口朝向。工业区 `HI_C04 → HI_A21 → HI_S02` 的 4 个端点与 Downpour 交互地图一致，浏览器中路线与标记中心偏差小于 1 CSS 像素。
- 通过地图、房间细节及平铺 HUD 的浏览器回归，覆盖横屏、手机竖屏、独立管道开关和设置持久化。[工业区路线](../runtime/evidence/flat-industrial-route.png) · [手机 HUD](../runtime/evidence/flat-map-hud-phone.png)

## DLC 地图补充

- 补充守望者地图与游戏剧情 ID 识别，并按 1.11.8 实际剧情区分各 Downpour 角色的区域列表。守望者社区预览缓存支持离线，含房间轮廓、庇护所和裂隙。当前本机仍缺少守望者原生资源。
- 导入并解析 35 个社区区域的 1,466 间房和 1,111 个有地图坐标的生成点。26 项 Python 测试通过，浏览器验证了圣徒选区、守望者裂隙和静态生成图层。

## 第二阶段

- 从本机房间文件加载分辨率独立的地形矢量、管道路径与巢穴编号，从当前剧情世界、新旧格式的配置和房间设置加载静态生成、Lineage、放置物与标签。保留区域 atlas、遥测协议与导航入口。
- 修正世界文件的 `X-` 剧情排除规则。对照 Downpour 网图，求生者 SU 的 38 个、求生者 HI 的 29 个、僧侣 SU 的 33 个生成节点，其配置与地形格相符。SU_A22 和 HI_B04 的 7 个出口也已对照上游锚点。
- 缓存上游 199 个图标，浏览端使用去掉透明留边的版本。原图、缓存与测试截图保留在 `runtime`。浏览和详图使用同一坐标转换，按视口加载，避免全区绘制图标。
- 24 项 Python 测试已覆盖地形方向、真实管道出口、庇护所、剧情生成、物品过滤、HTTP、遥测和导航。
- 6 组房间细节浏览器用例和 7 组原有用例通过。触屏双击与双指缩放也已验证。原版 SU_B06、HI_C04 的尺寸不一致，在区域图中保留房间并显示细节缺失。截图和详细结果见 [交接](HANDOVER.md)。

## 首次交付

- 已定位本机 Steam Rain World 1.11.8（build 22785462）、Downpour depot、BepInEx、HookGen 和 Rain Meadow Workshop 0.1.16.3。游戏未运行。已通过 Mono.Cecil 检查游戏钩子、房间及地图签名。
- 上游以 Git partial clone 检查源码和目录。地图采用当前安装中已存在的 3 层 atlas 与世界图，Leaflet 1.9.4 本地引入。
- 已实现 UDP 会话存储、HTTP / WebSocket、原版与 Downpour 地图索引、真实本地地图按需缓存、有向房间和门连接导航、中文第二屏。解析 268 条剧情/区域记录，预热 138 张地图层。
- Mod 目标改为与本机 Unity 2020.3 一致的 .NET Standard 2.0。编译无警告或错误，安装包仅含 Mod 自身文件。打包的发送器已在 .NET 中通过真实 UDP 校验。
- 18 项 Python 和 7 组浏览器测试均通过。收包延迟、工作集、浏览器截图以及启动、诊断、安装、卸载均有本机验证。见 [交接](HANDOVER.md)。
- 剩余人工验收为 Remix 加载、独立游戏存档内的真实剧情采集、Rain Meadow 和物理平板网络。原游戏目录与存档保持原样。
