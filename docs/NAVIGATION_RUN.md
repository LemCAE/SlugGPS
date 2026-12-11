# Navigation Builder 离线复现记录

从仓库根目录运行。输入为仓库内 Rain World v1.11.8 Phase 0 快照，schema 1，内容哈希 `1844f0dda88a965475f5b1d69621d4734ed7ef50335705ea37a4f4ed4021a50b`。

```sh
snapshot=datasets/navigation/phase0-rw1.11.8-s1-1844f0dd
archive=sluggps-navigation-phase0-rw1.11.8-s1-1844f0dd.zip
(cd "$snapshot" && sha256sum -c "$archive.sha256")
python -m zipfile -e "$snapshot/$archive" runtime/navigation-builder/phase0
python -S -m navigation_builder check runtime/navigation-builder/phase0
```

ZIP SHA-256 匹配。离线加载器校验了全部 19,403 个房间实例。

## P1 自动语义几何

```sh
python -S -m navigation_builder geometry-stats runtime/navigation-builder/phase0 --output runtime/navigation-builder/p1/geometry-report.json
for room in SB/SB_H02 LF/LF_H01 SU/SU_A20; do
  python -S -m navigation_builder geometry runtime/navigation-builder/phase0 "white/$room" --format svg --output "runtime/navigation-builder/p1/${room##*/}.svg"
done
python -S -m unittest tests.test_navigation_geometry tests.test_navigation_builder.PortableNavigationTests -v
```

五个测试通过，三份 SVG 可由 XML 解析器读入，viewBox 分别为 204×78、430×35 和 54×35。默认 JSON 输出含完整原始地形、逐格位掩码、坡面方向、诊断和实例环境。掩码与原始 `cells` 共用索引。SVG 在 Phase 0 地形图上用绿色标支持面、浅蓝标向上净空、橙/紫标横/竖窄道、黄色标坡面。舌草图层沿用原有红色标记。坡面只在邻接实体格唯一约束方向时命名，支持面只表示平顶支撑候选。水位及未解析设置按实例保存。

几何版本 1 扫描 1,631 份唯一地形和 19,403 个实例。唯一地形口径下有 267,633 个平顶支持候选、58,606 个横窄道格、49,733 个竖窄道格、2,653 个舌草格。25,925 个坡格中 2,016 个未定向。956 份地形至少有一类异常，其中 851 份含死路管口、257 份含未定向坡、33 份含无法验证的内部管道，类别有重叠。11,442 个实例引用了这些地形，16,588 个实例有环境或来源诊断。完整清单在本地 JSON 报告，每条记录可回查原始格或实例键。

## P2 动作模板

```sh
python -S -m research.movement.verify_spec
python -S -m navigation_builder motions --output runtime/navigation-builder/p2/motions.json
python -S -m unittest tests.test_navigation_motion -v
```

研究检查通过 27 条轨迹及其汇总。P2 两项测试通过。运动版本 1 使用白猫参数，定义 8 条局部规则与 10 条从静止启动的双体块轨迹。轨迹保存发射前与发射后 tick 0、逐 tick 控制、体块状态及消耗。与研究平地参考的长按站跳、点按站跳和单投掷蓄力跳逐帧比较到首次地面干涉前一致。正式库继续在自由空间计算到第 48 tick，以便后续阶段验证较低的支撑面。助跑、蹬墙、其它角色和水域动作暂未纳入。局部规则此阶段只有接口，房间动作验证留待后续阶段。

## P3 候选包络

```sh
python -S -m navigation_builder envelope --output runtime/navigation-builder/p3/envelope.json
python -S -m unittest tests.test_navigation_motion tests.test_navigation_envelope -v
```

四个测试通过。包络版本 1 含 323 个按姿态、朝向和相对支撑格索引的键，共 352 条下降穿越记录。每条记录指向原始轨迹、结束 tick 及段内比例，测试重算了每个交点并检验不能拼接两条轨迹的极值。这里仅枚举臀块下降时穿越的平面；合法支撑、扫掠以及接续状态由下阶段确认。

## P4 双体块扫掠

```sh
python -S -m unittest tests.test_navigation_collision tests.test_navigation_envelope tests.test_navigation_motion -v
```

八个测试通过。碰撞版本 1 对近似轨迹的直线段连续扫掠两个圆盘，按原生实体方形、可定向斜坡三角形、单向板顶面及运动方向分别检查。验证覆盖静止起步支撑、tick 0 发射位移、下降着地及首次可识别的截停。单向板检测覆盖高速越过多格。相切允许，实体穿透拒绝。舌草曝光记录原始危险格，并保守纳入危险格上方两格。尚未实现斜坡终止、抓杆、抓缘、贴墙终止和受撞后续轨迹；仅验证离线模型的直线插值，未校准游戏的帧内更新或精确舌草范围。

## P5 有向房间运动图

```sh
python -S -m unittest tests.test_navigation_graph tests.test_navigation_collision tests.test_navigation_geometry -v
```

十个测试通过，包含高处落到低处且反向未达、非法悬空起点无边、内部管道的三段见证、两次投掷需要两份资源以及危险政策。图版本 1 按需生成动作，节点以格点、姿态和必要的朝向区分。地面姿态、邻格步行及爬行、连续杆、竖窄道和对齐的横向管口重用扫掠验证。落地后仅允许短距离、扫掠净空且终点有支撑的模型级姿态归一化。短程制动和管口切换仍是近似规则。穿越检查保存具体轨迹前缀和危险格，搜索在剩余投掷资源上扩展状态，未从静态物品点补充资源。管道目前要求可追溯的互连路径和受支持的横向爬行管口，未覆盖竖向管口及其他进入方式。

## P6 有条件的有向出口对

```sh
for room in SB/SB_H02 LF/LF_H01 SU/SU_A20; do
  python -S -m navigation_builder reach runtime/navigation-builder/phase0 "white/$room" --output "runtime/navigation-builder/p6/${room##*/}.json"
done
python -S -m unittest tests.test_navigation_reachability tests.test_navigation_graph -v
```

八个测试通过，包含四类结果、入口或槽位映射异常、静态几何隔离的适用范围和联合资源条件。筛选 `exported` 槽位后，基线扫描 SB_H02 12 对、LF_H01 6 对、SU_A20 12 对。三间房合计 30 个有向出口对，全为 `UNKNOWN`，其中 26 对至少一端的接管超出模型，4 对未找到见证。LF_H01 另有未解析的设置模板和效果。结果只是模型覆盖情况。输出含具体槽位和目标、环境标记、查询参数、四种状态以及相应动作路径、隔离证据或未知原因。可通过 `--throw-budget 1` 或 `2` 评估额外资源，通过 `--allow-hazard` 查找接受舌草曝光的条件路径。

## P7 批量数据库与诊断

```sh
PYTHONHASHSEED=0 python -S -m navigation_builder compile runtime/navigation-builder/phase0 runtime/navigation-builder/p7/full.sqlite --report runtime/navigation-builder/p7/full-report.json
PYTHONHASHSEED=17 python -S -m navigation_builder compile runtime/navigation-builder/phase0 runtime/navigation-builder/p7/repeat.sqlite --report runtime/navigation-builder/p7/repeat-report.json
cmp runtime/navigation-builder/p7/full.sqlite runtime/navigation-builder/p7/repeat.sqlite
sha256sum runtime/navigation-builder/p7/full.sqlite runtime/navigation-builder/p7/repeat.sqlite
python -S -m navigation_builder lookup runtime/navigation-builder/p7/full.sqlite white/SB/SB_H02
python -m unittest discover -s tests -v
```

SQLite schema 1 存储模型版本、数据和代码内容哈希、每个房间的实例信息，以及按入口槽位和出口槽位检索的结果。图按地形及水位复用，出口结果还按环境条件、槽位和管口映射区分。性能数据在独立报告中。两次全量构建逐字节一致，数据库 SHA-256 为 `f72f8938df37f69c0487197b255399821332834b6db336d3e430bc819d794e4e`，结果内容 SHA-256 为 `6d121d34af4618451f9d551d83a5885644f1211b4e2c6238258335186b9466fa`。SQLite 完整性和外键检查通过。三间回归房与所有含 `REACHABLE` 对的实例均比对了 `lookup` 和单房求解结果。

白猫配置以零投掷资源和避险政策扫描全部 19,403 个实例及 1,631 份唯一地形。Phase 0 的 92,286 对以物理管口计数。P7 按世界记录的 `exported` 槽位计数，有 78,726 对，均已唯一映射；这批数据还有 2,104 个断开槽位。已映射出口对仍可能缺少运动接管规则。

| 状态 | 方向对数 |
| --- | ---: |
| REACHABLE | 11 |
| CONDITIONAL | 2 |
| BLOCKED | 80 |
| UNKNOWN | 78,633 |

11 对 `REACHABLE` 均来自 SI_C04 的不同剧情实例，运动计算统一使用白猫能力配置。80 对 `BLOCKED` 具有封闭静态几何的隔离证据。`UNKNOWN` 的主要原因是管口接管动作覆盖不足（61,656 对）和非标准环境（14,244 对）；其余为未找到见证（647）、环境或运动未解析（1,526）和水域模型缺失（560）。完整报告还列出 17,898 个有几何、环境或源数据诊断的实例。

两次全量构建分别耗时约 24.3 和 22.9 秒，进程峰值约 249 MiB，数据库约 22.3 MiB。构建了 1,404 张按需运动图，图缓存命中 384 次，出口对结果缓存命中 17,240 次。全套 Python 测试共执行 62 项，60 项通过，两项因无本地游戏安装跳过。三份 P1 SVG 另以无头 Chromium 渲染并保存到 `runtime/navigation-builder/p1/`。本次验证覆盖离线模型、数据库和调试图。实机动作轨迹、真实成功率和假阳性或假阴性率均无现场测量。

可用 `compile --room MAP_ID/REGION/ROOM` 重复指定若干实例。完整数据库和诊断保留在 Git 忽略的 `runtime/navigation-builder/p7/`。阶段提交可通过 `git log --oneline --grep='Navigation Builder P[1-7]:'` 核对。

## 管口分类复核

```sh
data=runtime/navigation-builder/phase0
out=runtime/navigation-builder/portal-audit
python -S -m navigation_builder portals "$data" white/SU/SU_A20 --output "$out/SU_A20.json"
python -S -m navigation_builder portals "$data" --output "$out/full.json"
python -S -m navigation_builder show "$data" white/SU/SU_A20 --format ascii --output "$out/SU_A20.txt"
python -S -m navigation_builder geometry "$data" white/SU/SU_A20 --format svg --output "$out/SU_A20.svg"
python -S -m navigation_builder compile "$data" "$out/p7.sqlite" --report "$out/p7-report.json"
python -m unittest discover -s tests -v
```

普通白猫的 SU_A20 源房间为 `world/su-rooms/su_a20.txt`，剧情连接来自 `world/su/world_su.txt`。17 个原生管口由下列类别组成。四条跨房间管道的末端均带出口 flag 4，并与剧情槽位、目标及回连槽位对应。

| 剧情槽位 | 入口格 | 出口节点格 | 目标 |
| --- | --- | --- | --- |
| 0 | (47, 28) | (52, 28) | SU_A33 |
| 1 | (5, 20) | (1, 20) | SU_A29 |
| 2 | (49, 12) | (52, 12) | SU_A34 |
| 3 | (3, 2) | (3, 0) | SU_A35 |

- 房内双向快捷管道共一条，连接 (41, 20) 和 (49, 14)。两端均追溯到同一条无分叉路径。
- 生物专用口共七个。巢穴 flag 5 对应 (3, 9)、(25, 1)、(48, 32)。NPC 通行 flag 9 对应 (5, 16)、(9, 25)、(47, 26)、(49, 4)。
- 四个口缺少确定用途的证据。区域交通 flag 12 对应 (6, 28)、(23, 1)。 (5, 32)、(21, 1) 的静态追踪没有识别到终端。四个玩家端点之间仍有 12 个模型路径 `UNKNOWN`，与这四个口的分类未知分别计数。

全量按房间实例计数，原生口共 186,364 个。45,728 个匹配玩家跨房间端点，26,798 个为房内快捷管道口（13,399 条），58,182 个为生物专用口，2,044 个匹配断开的出口，53,612 个无法确认玩家用途。全部原生管口会组成 3,052,586 个有向对，其中仅按原生出口类型计算为 92,286 对。按剧情连接确认的玩家端点组成 78,726 对，与原 P7 全部已导出槽位的结果吻合，无未确认的已导出槽位。重跑 P7 后四类路径状态计数、未知原因和结果内容 SHA-256 均一致。

## 实机动作校准批处理复跑

可选 `batch` 子命令将 `runtime/navigation-builder/calibration/actions.json` 中的白猫实机动作模板（含单矛 `+4/+5`、矛后接石 `+4/+9..+11`、双石 `+4/+10`，排除时序失误样本 `032112`）与起跳位置/出手时序扰动余量检查接入离线可达性分析，按唯一地形哈希多进程并行求解并支持 SQLite 增量断点恢复（`--resume`），产物保留在 Git 忽略的 `runtime/navigation-builder/gemini-batch/`，不覆盖原 P7 数据库或网页默认导航数据。

```powershell
# 小跑（郊区 SU + 工业区 HI，125 份唯一地形 / 1,616 个房间实例 / 6,602 个有向玩家出口对）
python -S -m navigation_builder batch runtime/navigation-builder/phase0 runtime/navigation-builder/gemini-batch/pilot.sqlite --region SU --region HI --workers 8

# 全量（1,631 份唯一地形 / 19,403 个房间实例 / 78,726 个有向玩家出口对，24 核机器使用 16 worker）
python -S -m navigation_builder batch runtime/navigation-builder/phase0 runtime/navigation-builder/gemini-batch/full.sqlite --workers 16 --slow-seconds 5.0
python -S -m unittest tests.test_calibrated_batch tests.test_movement_capture tests.test_movement_calibration -v
```

- **小跑对比（SU + HI）**：`workers=1`（8.24 s）与 `workers=8`（8.70 s）结果哈希同为 `44f3bb468162b332e5685c5d0cd021d0e92cfc6a3ee99f27cc8749e6489e1ef2`；无道具基线 `UNKNOWN 6,602`，带道具扩展后新增 `HI_C04` 跨剧情共 `28` 对 `CONDITIONAL`（`有条件候选`，依赖 `throw_pounce_spear_then_rock`）。合成扰动回归通过 `wide_landing` 9/9（`ROBUST_IN_FIXTURE`，最小余量 27.0 u）、`narrow_landing` 6/9（`CRITICAL`，0.9 u）、`landing_shifted_one_tile` 3/9（`CRITICAL`，4.109 u）、`overhead_collision` 0/9。
- **全量结果与版本**：快照 `1844f0dd...`、动作输入 `actions.json` SHA-256 `93549f55d9b05dd5bf45600eb7fd9546d3c07ff63324d354a8a99733183c93f1`、代码基线 `cc19615`、结果内容 SHA-256 `f60c3e9074c302d91b425fc567258238ce25eb32580dcdca7749c3458eb0515f`，16 worker 总耗时 26.01 s（无超过 5 s 的慢地形，最慢地形 `73270346ec54` 耗时 3.49 s）。
- **无道具 vs 带道具**：无道具基线 `REACHABLE 11 / CONDITIONAL 2 / BLOCKED 80 / UNKNOWN 78,633`；带道具扩展后 `REACHABLE 11 / CONDITIONAL 30 / BLOCKED 80 / UNKNOWN 78,605`。细化五类分布：`有余量的模型候选 0`、`有条件候选 30`（其中 28 对稳健余量、2 对临界）、`临界 11`（`SI_C04` 原 `REACHABLE` 在扰动与 7.0 u 边距检查下标为临界）、`有证据的阻断 80`（`VS_B08` 封闭静几何隔离）、`未知 78,605`（`portal_approach_out_of_model` 61,656、`nonstandard_environment` 14,244、`unresolved_environment_or_motion` 1,526、`no_model_witness` 647、`water_model_missing` 532）。
- **证据保留与阻塞项**：`white/SU/SU_A02`（槽 1 → 槽 0）保留模型 `UNKNOWN / portal_approach_out_of_model` 与 `024742` 实机穿行记录；`white/SU/SU_B07` 保留 4/5 首次下降接触与 5/5 完整落地差异说明。主要阻塞判定缺口：1 格悬唇与竖向管口衔接（61,656 对）、1 格窄隧道掉头与台阶下落、45° 斜坡通行、空中抓杆、水域与非标重力环境。

## 基于地形拓扑与关键断点的混合导航模型

可选 `hybrid` 子命令（`navigation_builder/hybrid_topology.py` 与 `navigation_builder/hybrid_solver.py`）按「普通地形用拓扑，困难地形用物理」执行四阶段离线分析并输出诊断 SVG，产物保留在 Git 忽略目录 `runtime/navigation-builder/hybrid-batch/`，不覆盖严格校准库、原 P7 库或默认网页导航数据。

```powershell
# 小跑（SU + HI 串行与 8 核并行对照）
python -S -m navigation_builder hybrid runtime/navigation-builder/phase0 runtime/navigation-builder/hybrid-batch/pilot.sqlite --region SU --region HI --workers 8

# 全量（16 核并行 + 6 个代表性房间诊断 SVG + 全路径安全审计）
python -S -m navigation_builder hybrid runtime/navigation-builder/phase0 runtime/navigation-builder/hybrid-batch/full.sqlite --workers 16 --slow-seconds 5.0 --svg-dir runtime/navigation-builder/hybrid-batch/diagnostics
python -S -m unittest tests.test_hybrid_navigation tests.test_calibrated_batch tests.test_movement_capture tests.test_movement_calibration -v
```

- **SU + HI 小跑（125 唯一地形 / 1,616 实例 / 6,602 出口对）**：串行（35.08 s）与 8 worker（12.45 s）`result_content_sha256` 一致（`455a1d680c031d68815877c4d83ab616f8263b4fd97adf7688f3e6a019632822`）；进管/出管接入率均达 `99.18%`（3,632 / 3,662），纯几何拓扑可达 `1,817` 对（27.52%）、加入普通跳跃 `2,051` 对（31.07%）、加入投掷扑跳 `2,187` 对（33.13%，其中 `REACHABLE 690`、`CONDITIONAL 1,497`）。
- **全量结果（1,631 唯一地形 / 19,403 实例 / 78,726 玩家有向出口对）**：16 worker 耗时 `83.79 s`（数据库约 `112.3 MiB`，`result_content_sha256` 为 `a8c565e69edb62d7df34a6fe71323880a9076ae92a6a2a1a3714ca610c9c3465`），19 个慢地形（≥ 5 s，最慢 `SB_I01` 耗时 21.47 s）均完整产出且未静默跳过。
  - **管口接入率**：进管 `91.35%`（38,989 / 42,683），出管 `91.35%`（38,989 / 42,683）。
  - **分层累计可达**：纯几何拓扑 `12,596` 对（16.00%）→ 加普通跳跃与空中抓杆 `14,453` 对（18.36%，+1,857）→ 加投掷加速 `15,001` 对（19.05%，+548），共覆盖 `547` 份唯一地形（`REACHABLE 3,544`、`CONDITIONAL 11,457`）。
  - **阻断与安全审计**：`BLOCKED 80`（`VS_B08` 隔离反例 0 误判）；对全部 `15,001` 条可达/条件见证路径执行实体、浸水、舌草与单向下落审计，违规数为 `0`。
  - **剩余 UNKNOWN（63,645 对）**：`no_hybrid_path_with_env_assumptions` 24,779、`no_hybrid_path` 5,330、`nonstandard_environment` 14,244、`water_model_missing` 10,912、`portal_submerged_in_water` 8,380。
- **针对性实机采集需求清单（初版）**：① `white/SU/SU_A02`（竖杆 `x=9` 横跳上左侧 `45°` 斜坡口 `(7, 19)`，补全 `PoleLeap` 与 `SlopeLanding`）；② `white/SU/SU_B07`、`VS_B08`（竖杆横跳上平台 `PoleLeap`）；③ `white/SU/SU_A34`（2–4 格竖井双墙交替蹬墙 `WallJump` 与 3 格高墙 `LedgeGrab`）；④ `white/HI/HI_C04` 底部 / `DS` 区域（水面浮泳与水跃登岸 `WaterSwim`/`WaterLeap`）。

### 基础移动能力清单核查、蹬墙跳扩展与全量消融（`v2`）

依据 `Player.cs` 规格与 [NAVIGATION_MOVEMENT_SPEC.md](NAVIGATION_MOVEMENT_SPEC.md) 系统核查基础动作并补齐 `WallJump`、`Chimney`、`LedgeGrab`、`PoleLeap` 与 `CORRIDOR_V` 修复，对应实现与实验入口为 `navigation_builder hybrid`（`--ablation`）及 [tools/run_hybrid_ablation.py](../tools/run_hybrid_ablation.py)：

- **`CORRIDOR_V` 判定审计（Phase 0 1,631 唯一地形）**：`geometry.py` 原始位标保留不动；拓扑层启用 `strict_corridor_v` 剔除 `319` 处无底部/相邻支撑且悬空跨越深坑的孤立 1 格通道桥，并修补 `888` 处保留至少一侧实体墙的 1 格 T 形旁支断点，使 1 格竖井拓扑保持连续而不新增穿坑误连。
- **单次 `WallJump` 与对墙烟囱（`Chimney`）边界**（White 基准、`evidence_source = "source_sim_approximation"`）：
  - `WallJump(dir)` 初始冲量 `v0=(6*dir, 8)`、`v1=(5*dir, 7)`、`jumpStun=8` ticks，`away` 单跳头块峰值 `+27.43 u`（`+1.37 t`，`t=8`, `dx=+43.04 u`），第 `+4` 格落差回落至 `+10.22 u`；单面平直光墙自蹬返回净高 `-173.2 u`（`-8.66 t`），无法自攀。
  - 双侧连续实墙竖井在净宽 `W ∈ {2, 3, 4}` 格（`40..80 u`）时交替蹬墙每跳净升分别为 `+1.20 t`、`+1.37 t`、`+0.98 t`（`W=5` 格为 `-0.13 t`，不可稳定攀升）。拓扑阶段按连续净空竖井（`>=3` 格高）直接抽象为 `chimney_wall_jump` 通道，接入井内/井底 `<=2` 格站台与井口/壁面管口，仅在到达井壁可转出部位后衔接单次 `WallJump` 或 `LedgeGrab`。
- **基础能力核查与待实机校准清单**：
  - **已建模能力**：`geometric_topology_inference`（平走/匍匐、1 格台阶与 45° 斜坡、`BEAM_V`/`BEAM_H`、`CORRIDOR_V`+T 形分支、房内快捷管道、安全/单向板下落、简化管口）、`calibrated_motion_model`（`stand_tap`/`stand_hold`/`stand_jump`/`stand_run_jump`/`crouch_jump`/`pounce`/空中抓杆/`throw_pounce_*`）、`source_sim_approximation`（`chimney_wall_jump`、`wall_jump` + `CATCH_WALL`、`ledge_grab` 3 格高墙、`pole_leap` 竖杆水平跳）。
  - **暂未纳入标准图谱且待实机校准项**：① `WallJump` 实际贴墙下滑减速与 `jumpStun=8` 连跳窗口/边距扰动；② `PoleLeap`（竖杆 `v=(6/5, 8/7)` 发射与 `noGrabCounter`）；③ `LedgeGrab` 3 格墙顶上拉余量；④ `TurnaroundBackflip`（转身空翻约 `3.8–4.0 t` 高）；⑤ `BellySlide` / `Roll` 接跳与 `45°` 斜坡着地/起跳偏移；⑥ `WaterSwim` / `WaterLeap` 水阻折减；⑦ 高级 `WallPounce` 与插矛落点。

```powershell
# SU + HI 消融对比
python -S tools/run_hybrid_ablation.py --region SU --region HI --output-dir runtime/navigation-builder/hybrid-batch/pilot-ablations --workers 16

# 全量（1,631 唯一地形 / 19,403 实例 / 78,726 玩家有向出口对，16 核）
python -S tools/run_hybrid_ablation.py --output-dir runtime/navigation-builder/hybrid-batch/full-ablations --svg-dir runtime/navigation-builder/hybrid-batch/svg_v2 --workers 16
python -S -m unittest tests.test_hybrid_navigation tests.test_calibrated_batch tests.test_movement_capture tests.test_movement_calibration -v
```

- **SU + HI 消融（125 唯一地形 / 1,616 实例 / 6,602 出口对）**：`baseline` `2,187`（73 地形，15.8 s）→ `corridor_fix` `2,201`（+14，15.6 s）→ `plus_chimney` `2,323`（+122，18.4 s）→ `plus_wall_jump` `2,389`（+66，20.0 s）→ `plus_ledge_grab` `2,629`（+240，23.3 s）→ `full` **`2,895`**（`+266`，较基线 `+708` / `+32.4%`，覆盖 `85/125` 地形，23.9 s；全预设审计均 `0` 违规）。
- **全量消融（1,631 唯一地形 / 19,403 实例 / 78,726 玩家有向出口对；快照 `1844f0dd...`，`actions.json` `93549f55...`）**：

| 消融档位 | 纯几何拓扑 | +Jump 累计 | +Throw 总可达/条件 | 步进增量 | 较基线总增 | 唯一地形有可达路 | 剩余 UNKNOWN | 耗时（16核） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `baseline` | 12,596 (16.00%) | 14,453 (18.36%) | 15,001 (19.05%) | +0 | +0 | 547/1,631 (33.54%) | 63,645 | 88.6 s |
| `corridor_fix` | 12,806 (16.27%) | 14,743 (18.73%) | 15,277 (19.41%) | +276 | +276 | 551/1,631 (33.78%) | 63,369 | 92.1 s |
| `plus_chimney` | 12,806 (16.27%) | 16,064 (20.40%) | 16,618 (21.11%) | +1,341 | +1,617 | 570/1,631 (34.95%) | 62,028 | 95.7 s |
| `plus_wall_jump` | 12,806 (16.27%) | 17,005 (21.60%) | 17,541 (22.28%) | +923 | +2,540 | 598/1,631 (36.66%) | 61,105 | 99.7 s |
| `plus_ledge_grab` | 12,806 (16.27%) | 18,587 (23.61%) | 19,087 (24.24%) | +1,546 | +4,086 | 630/1,631 (38.63%) | 59,559 | 105.6 s |
| `full` (`+pole_leap`) | 12,806 (16.27%) | 21,254 (27.00%) | **21,724 (27.59%)** | +2,637 | **+6,723** | **674/1,631 (41.32%)** | 56,922 | 109.0 s |

- **安全校验与全量变化**：`full` 产物 `result_content_sha256` 为 `a70aba06a116fc90cd293162552b33e20bd45634f818b0e98b2db6f46db3117a`（`154,697,728` B，`REACHABLE 4,843 / CONDITIONAL 16,881 / BLOCKED 80 / UNKNOWN 56,922`，唯一地形首实例代表样本 `6,766` 对中可达/条件由 `1,127` 增至 `1,695`）；6 档消融全部满足 `path_audit` `0` 违规且 `VS_B08` 8 对隔离边 `0` 误连通（同时打通未阻断的 `0 <-> 2` 竖杆跳）；新增路径实例如 `GATE_SU_HI`（`pole_leap_right`）、`HI_B05`（`ledge_grab + pole_leap + wall_jump_ledge_grab + chimney_w2_h6`）、`SU_A31`（`ballistic_wall_catch -> wall_jump -> chimney_w4_h4`）、`UW_A10`（`chimney_w2_h16`）。`SU_A02`（`1 -> 0` 仍需竖杆直接跳入左侧 `45°` 斜坡）与 `SU_B07` 继续如实保留 `UNKNOWN` 与实机采集对照。

合成用例覆盖庇护所目标、断开槽位、错配或重用管口、分叉房内管道、生物口和未解析终端。快照回归覆盖 SU_A20 及 HI_B04 前往庇护所 HI_S03 的连接。全套 Python 测试 64 项通过，两项因缺少本地游戏安装跳过。无头 Chromium 校验了调试 SVG 的分组和目标标签。生产地图的目标映射函数以 SU_A20 快照数据返回 4 个跨房连接与各自类型的其余管口。原生产网页浏览器套件依赖本地游戏地图，当前环境缺少该输入。
