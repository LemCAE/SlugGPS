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

八个测试通过，包含四类结果、入口或槽位映射异常、静态几何隔离的适用范围和联合资源条件。筛选 `exported` 槽位后，基线扫描 SB_H02 12 对、LF_H01 6 对、SU_A20 12 对。30 对全为 `UNKNOWN`，其中 26 对至少一端的接管超出模型，4 对未找到见证。LF_H01 另有未解析的设置模板和效果。结果只是模型覆盖情况。输出含具体槽位和目标、环境标记、查询参数、四种状态以及相应动作路径、隔离证据或未知原因。可通过 `--throw-budget 1` 或 `2` 评估额外资源，通过 `--allow-hazard` 查找接受舌草曝光的条件路径。
