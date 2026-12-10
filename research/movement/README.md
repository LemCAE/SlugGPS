# SlugGPS 运动机制离线研究仿真包 (`research/movement`)

本目录保存用于编制与校验 [NAVIGATION_MOVEMENT_SPEC.md](../../docs/NAVIGATION_MOVEMENT_SPEC.md) 的独立可移植研究脚本、角色参数表及逐 tick 导出数据，**不修改 `navigation_builder/` 正式算法与 `server/`、`mod/`、`web/` 运行时代码**，也不包含任何游戏 DLL 或反编译源码文件。

## 模型层级声明（务必区分）

1. **自由空间 / 单平面双体块离散仿真（本包所实现）**：严格按 Rain World v1.11.8 源码中的 40 Hz 物理更新顺序、常数与双 `BodyChunk` + `BodyChunkConnection` 弹簧约束方程进行数值积分。它是可复现的**理论仿真结果**，用于导出轨迹与校准极限，**不等同于真实游戏内实机验证**。
2. **近似运动模板**：将上述连续轨迹按 `20 u/tile` 离散投影为格域起始锚点、相对可达偏移、三类扫掠掩码与候选终点。
3. **真实游戏物理**：包含完整 Unity 运行时、房间级动态物体、斜坡半格与 `TerrainCurve` 曲面、水下实时浮力渐变、输入抖动及生物碰撞，需在后续阶段通过 Mod 遥测实机比对标定。

## 统一坐标基准（Datum）

所有导出轨迹均采用统一的局部参考系：
- $x = 0.0\,\mathrm{u}$ 为起始格 `tx = 0` 的左边界（`tx = 0` 覆盖 $[0, 20)$，中心 $x = 10.0$）。
- $y = 0.0\,\mathrm{u}$ 为起跳支持地面（或 `WALL_L` 参考基面）的**顶面**：
  - 支撑地板格位于 `ty = -1`（覆盖 $y \in [-20, 0)$）；
  - 起始站立/匍匐所在格为 `ty = 0`（覆盖 $y \in [0, 20)$）。
  - 若将此局部模板放置到房间中顶面位于 $y_{\text{room}} = 20\,\mathrm{u}$ 的地板格（即房间地板格 `room_ty = 0`），只需全体 $y$ 加上 `20.0 u` 即可（例如：白猫长按站跳头块中心在地面上方 `62.3 u` $\leftrightarrow$ 落在地板格 `ty=0` 上方的房间坐标 `82.3 u`，进入第 `floor(82.3/20) = 4` 格）。

## 文件说明

- `profiles.py`：各蛞蝓猫角色与状态（`White`、`Yellow`、`Red`、`Gourmand`、`Rivulet`、`Artificer`、`Spear`、`Saint`、`Watcher`、`Sofanthiel`、`sofanthiel_cc_pain`、`Slugpup`、`Malnourished`）的源码参数配置。
- `sim.py`：零第三方依赖的 40 Hz 双体块离散积分器、环境碰撞模型（`FreeSpaceEnv` / `FlatFloorEnv` / `StepDropEnv` / `ChimneyEnv`）、稳态速度与坠落阈值求解器、以及完整的扫掠碰撞掩码生成器（`build_swept_masks`）。
- `export_trajectories.py`：生成 `trajectories/*.json`（包含 `tick = 0` 的初始发射状态及逐 tick 位置/速度/控制序列/终止状态/扫掠掩码）与汇总表 `trajectories/summary.json`。
- `verify_spec.py`：无游戏环境下の一致性自检脚本，校验导出 JSON 与代码复现完全一致，且验证 `tick = 0`、合法相切接触与非法穿透分离、全部扫掠掩码类别完整性。

## 运行命令（仓库根目录，仅需 Python >= 3.11 标准库）

```sh
# 1. 重新生成并导出全部 27 组代表性动作逐 tick 轨迹与汇总数据
python -S -m research.movement.export_trajectories

# 2. 校验轨迹、控制序列、候选终点与扫掠掩码全部不变量
python -S -m research.movement.verify_spec
```

## 关键参数说明

- `tangent_eps = 1e-3 u`：判定非法实体穿透（$d < r - \varepsilon$）与合法相切支撑/贴墙接触（$r - \varepsilon \le d \le r + \varepsilon$）的容差，避免将站立踩地、贴墙下滑误判为穿墙。
- `clearance_pad = 0.25 u`：可选的自由飞行安全裕度（仅作用于非相切接触格，排除 `tangent_contact_tiles`）。
- `substeps = ceil(dist / 4.0)`：当单帧位移超过 `4.0 u` 时进行线性亚步长插值采样，防止高速下坠或投掷瞬时穿格漏检。
