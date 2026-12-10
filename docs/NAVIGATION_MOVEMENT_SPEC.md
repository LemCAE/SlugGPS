# SlugGPS Navigation Builder 运动机制与通用运动模板生成器规范

> **文档定位**：本文档为 SlugGPS Navigation Builder 后续运动可达性分析（对应 [Navigation Builder 开发规范](NAVIGATION_BUILDER.md) 后续任务 1–4）的独立技术研究与工程设计规范。目标使后续 Coding Agent 可直接依据本文档实现通用运动模板生成器（Motion Template Generator），无需重新开展游戏机制调研。
>
> **范围边界**：聚焦基础与常用运动机制（行走、爬行、攀爬、跳跃、蓄力跳、投掷加速、基础蹬墙、下落、抓杆/抓缘与角色差异），以及如何由其生成「起始条件掩码、运动可达包络、运动轨迹扫掠掩码、合法终止状态」。**不包含**全局跨房间规划、高阶速通故障技巧（如 CTV、Frame-perfect 存储跳、下插矛钉墙等）及逐房间 AI 标注。

---

## 1. 证据分级与资料来源

为保证后续算法实现的可信度，本文档所有数值、公式与结论均严格标注证据等级：

| 标签 | 含义 | 主要依据 |
| --- | --- | --- |
| **`[源码确认]`** | 直接提取自本机 Rain World v1.11.8 (`Assembly-CSharp.dll`) 反编译源码（反编译副本仅保留在 Git 忽略的本地 `runtime/research/`，不随仓库分发） | `runtime/research/phase3/api-Player.cs`、`api-BodyChunk.cs`、`api-PhysicalObject.cs`、`api-Creature.cs`、`api-RainWorldGame.cs`；`runtime/research/phase2/api-Room.cs`、`api-SlugcatStats.cs`、`api-ShortcutHandler.cs` |
| **`[数值仿真推导]`** | 严格按源码逐 tick 离散物理方程（双体块 + 弹簧约束 + 地形碰撞）数值积分得到，可在无游戏环境下完整复现 | [research/movement/sim.py](../research/movement/sim.py)、[export_trajectories.py](../research/movement/export_trajectories.py) 及 [summary.json](../research/movement/trajectories/summary.json) |
| **`[社区参考]`** | 来自 Rain World 官方 Wiki (Miraheze)、Rain World Movement Guide 及 RW Tech Wiki 的术语与定性对照 | 在对应条目处显式说明其与源码数值/条件的映射关系 |
| **`[待实测]`** | 静态读码尚无法完全封闭定量的边界项（如特殊曲面房间、水陆阻力折减、未反编译物品子类、Remix 运行时开关） | 汇总于第 7 节验证清单 |

### 1.1 三类模型层级与复现说明（严禁混淆）

1. **真实游戏物理（In-Game Runtime Physics）**：指完整 `Unity` + `RainWorldGame` + `Room` + `TerrainManager` + 生物与动态道具交互的实机运行态。**本阶段尚未开展游戏内实机录包对照，任何标为 `[数值仿真推导]` 的数据均不得称为实机验证结果。**
2. **自由空间 / 单平面双体块离散仿真（Two-Chunk Discrete Idealized Sim）**：由独立研究包 [research/movement/](../research/movement/README.md) 实现，严格按源码 40 Hz 更新管线与参数在平地/阶梯/双墙等理想化几何下求解，产出可逐帧核对的理论轨迹与极限参数。
3. **格域近似运动模板（Grid-Quantized Motion Templates）**：将连续双体块轨迹按 `20 u/tile` 投影为格点起始条件掩码、相对包络、三类扫掠掩码与候选终点，供后续图搜索消费。

**无游戏环境复现命令**（仓库根目录，仅依赖 Python ≥ 3.11 标准库，无需游戏 DLL）：

```sh
python -S -m research.movement.export_trajectories
python -S -m research.movement.verify_spec
```

> **本地源码核查说明**：本仓库遵循项目规则，**不上传游戏 DLL 或完整反编译源码**。具备本地 Rain World 安装与 `runtime/research/` 的开发者可直接按各节标注的类名、方法名与行号核查源码。

---

## 2. 坐标系、时间基准与物理更新管线

### 2.1 与 `navigation_builder` 对齐的坐标与地形约定

`[源码确认]` 与 [dataset.py](../navigation_builder/dataset.py) 及 [room_geometry.py](../server/app/room_geometry.py) 完全一致：

- **房间局部坐标**：原点在房间左下角，`+X` 向右，`+Y` 向上；1 地形格（tile）= `20` 游戏单位（game unit, 记为 `u`），即 `1t = 20u`。
- **格索引与世界位置换算**（`Room.StaticGetTilePosition` / `Room.MiddleOfTile`，`api-Room.cs` L4821–4845）：
  - 格 `(tx, ty)` 覆盖区间 $x \in [20\,tx,\; 20(tx+1))$、$y \in [20\,ty,\; 20(ty+1))$；
  - 格中心为 $(20\,tx + 10,\; 20\,ty + 10)$；
  - 实数坐标转格索引：`tx = int((pos.x + 20) / 20) - 1`（等效向下取整 `floor(pos / 20)`，用于非负及负越界坐标的一致对齐）。
- **统一局部仿真基准（Datum）**：为消除“地格自身高度 vs 地面上方净空”混用造成的歧义，本文与 [research/movement/](../research/movement/README.md) 统一采用以下局部基准：
  - $x = 0.0\,\mathrm{u}$ 为起跳格 `tx = 0` 的左边界（格 `tx = 0` 覆盖 $[0, 20)$，中心 $x = 10.0$）；
  - $y = 0.0\,\mathrm{u}$ 为起跳支持地面的**顶面**：支撑地板格位于 `ty = -1`（$y \in [-20, 0)$），起始站立/匍匐格为 `ty = 0`（$y \in [0, 20)$）。
  - **换算到具体房间网格**：若房间的实体地板格处于 `room_ty = 0`（地板顶面位于 $y_{\text{room}} = 20.0\,\mathrm{u}$），则任一局部高度 $y_{\text{local}}$ 对应的房间坐标为 $y_{\text{room}} = y_{\text{local}} + 20.0\,\mathrm{u}$（格索引平移 `+1`）。
  - **净空与中心高度区分**：`foot_clr = max(p1.y) - r1` 与 `head_clr = max(p0.y) - r0` 均指体块**底缘**距支持地面顶面（$y = 0$）的净空高度；而**头块中心**相对地面的高度为 `max(p0.y) = head_clr + r0`。
- **地形主类型 (`Room.Tile.TerrainType`)**（`api-Room.cs` L58–65；`dataset.py`）：
  - `0 = Air`（空气）
  - `1 = Solid`（实体墙）
  - `2 = Slope`（45° 斜坡，方向由四邻实体格决定，见 §3.3）
  - `3 = Floor`（单向地板/平台，仅从上方阻挡，除非 `goThroughFloors == true`）
  - `4 = ShortcutEntrance`（管道入口）
- **关键地形 flags**（`dataset.py` L21–24）：
  - `1 = vertical_beam`（竖杆）
  - `2 = horizontal_beam`（横杆）
  - `3 = shortcut_path`（管道路径）
  - `7 = hive`（蝠蝇巢）
  - `8 = waterfall`（瀑布）
  - `10 = garbagehole`（垃圾洞）
  - `11 = wormgrass`（舌草，危险格）

### 2.2 物理时间步与全局常数值

| 参数 | 数值 | 单位 | 源码位置 | 证据等级 |
| --- | ---: | --- | --- | --- |
| 物理帧率 (`framesPerSecond`) | `40` | tick/s (`Δt = 0.025 s`) | `api-RainWorldGame.cs` L2018 | `[源码确认]` |
| 默认房间重力系数 (`Room.gravity`) | `1.0` | 无量纲 | `api-Room.cs` L324 | `[源码确认]` |
| 玩家基准重力 (`customPlayerGravity` / `g`) | `0.9` | `u/tick²` | `api-Player.cs` L4622, L4659 | `[源码确认]` |
| 空气阻尼 (`airFriction`) | `0.999` | `/tick` | `api-Player.cs` L4658 | `[源码确认]` |
| 表面摩擦 (`surfaceFriction`, 清醒 / 眩晕) | `0.5` / `0.3` | 无量纲 | `api-Player.cs` L4661, L5378 | `[源码确认]` |
| 弹性系数 (`bounce`) | `0.1` | 无量纲 | `api-Player.cs` L4660 | `[源码确认]` |
| 撞击触发阈值 (`impactTreshhold`) | `1.0` | `u/tick` | `api-PhysicalObject.cs` L181 | `[源码确认]` |
| 水阻尼 (`waterFriction`, 默认基准) | `0.96` | `/tick` | `api-Player.cs` L4663 | `[源码确认]` |
| 浮力系数 (`buoyancy`, 默认 / Rivulet) | `0.95` / `0.90` | 无量纲 | `api-Player.cs` L4664, L5648–5652 | `[源码确认]` |

### 2.3 单 Tick 物理与输入更新管线

`[源码确认]` 每 tick（40 Hz）`Player.Update(eu)`（`api-Player.cs` L4843–5900）按以下严格顺序推进状态（实现轨迹仿真器时必须保持一致）：

```text
Tick t 开始:
  1. [Player.Update 前段]
     - 递减计时器 (wantToJump, canWallJump, noGrabCounter, canJump, slowMovementStun, jumpStun, poleSkipPenalty)
     - Horizontal Pole Skip 检测 (L5433-5470): Default 空中跑过横杆且刚按 Jump 时触发跳杆
     - checkInput() (L5559): 采样输入 input[0]；当 superLaunchJump > 10 且连按 jmp 3 帧时强制清零 input[0].x (L6087-6090)
     - 贴墙下滑摩擦 (L5578-5588): 若非 Swimming 且 chunk.ContactPoint.x != 0 且 input.x == ContactPoint.x 且 vel.y < 0，
       vel.y *= Clamp(1 - surfaceFriction * (standing_order ? 2.0 : 0.5), 0, 1)  [清醒 upright 时为 * 0!]
     - 更新重力与阻尼: gravity = customPlayerGravity (0.9), airFriction = 0.999

  2. [base.Update -> PhysicalObject.Update] (api-PhysicalObject.cs L478-525)
     - 对 i = 0, 1 执行 bodyChunks[i].Update() (api-BodyChunk.cs L187-295):
       a) vel.y -= owner.gravity  (即 vel.y -= 0.9 * room.gravity)
       b) 若在水中 (pos.y - rad <= FloatWaterLevel): 施加浮力 buoyancy * EffectiveRoomGravity * submersion 与水阻尼；否则 vel *= airFriction (0.999)
       c) lastLastPos = lastPos; lastPos = pos; pos += vel
       d) 依次执行: CheckVerticalCollision() -> checkAgainstSlopesVertically() -> CheckHorizontalCollision()
          (碰撞时修正 pos、清零/反弹 vel、更新 ContactPoint 与 onSlope，必要时触发 TerrainImpact)
     - 执行 bodyChunkConnections[0].Update() (api-PhysicalObject.cs L60-77):
       以弹性 1.0、对称权重 0.5 将 chunk0 与 chunk1 间距拉/推回目标 distance，同时修正双方 pos 和 vel

  3. [Player.Update 后段 -> MovementUpdate] (L5809-5812, L12093-12770)
     - 重置 GoThroughFloors = false (L5809)
     - 若清醒且未入管: 调用 MovementUpdate(eu):
       a) DirectIntoHoles(): 1 格宽管道入口自动对准微调
       b) feetStuckPos 静立锁定
       c) CorridorClimb 判定 (goIntoCorridorClimb > 2) 或 Default / Stand / Crawl 判定
       d) 若在空中且 jumpBoost > 0 且持续按住 Jump (或 simulateHoldJumpButton > 0):
          jumpBoost -= 1.5; chunk0.vel.y += (jumpBoost + 1) * 0.3; chunk1.vel.y += (jumpBoost + 1) * 0.3
       e) WallClimb 检测 (chunk0.ContactPoint.x != 0 && chunk0.ContactPoint.x == input.x)
       f) UpdateAnimation() (L12419): 处理 CrawlTurn, StandUp, DownOnFours, LedgeCrawl, LedgeGrab, HangFromBeam, GetUpOnBeam, StandOnBeam, ClimbOnBeam, BeamTip, HangUnderVerticalBeam, Roll, RocketJump, Flip, BellySlide, Swim, ZeroG 等
       g) LedgeGrab 判定 (L12420)
       h) UpdateBodyMode() (L12444): 施加站立偶力、设定 dynamicRunSpeed、WallClimb 滑行补偿与 canWallJump = ±15、CorridorClimb 移动与穿楼
       i) 更新 bodyChunkConnections[0].distance (17 / Pup 12 / Roll 10)
       j) 抓杆检测 (wantToGrab > 0 && noGrabCounter == 0, L12462-12494)
       k) 水平加减速 (L12582-12630): 按 dynamicRunSpeed 与 surfaceFriction 加速或地面制动
       l) 蓄力跳充能 (superLaunchJump 0..20, L12636-12662)
       m) Jump() / WallJump() 触发 (L12676-12692)
       n) GrabUpdate() -> ThrowObject() (投掷加速发生在此步末尾!)
```

---

## 3. 角色身体结构、碰撞体与姿态建模

### 3.1 双刚体-弹簧结构（不可简化为单质点）

`[源码确认]` 蛞蝓猫由两个圆形碰撞体块（`BodyChunk`）及一根刚性弹簧连接（`BodyChunkConnection`）构成（`api-Player.cs` L4640–4645）：

- **`bodyChunks[0]`（头 / 上半身，`mainBodyChunk`）**：
  - 碰撞半径 $r_0 = 9.0\,\mathrm{u}$；
  - 质量 $m_0 = 0.35 \times \text{bodyWeightFac}$；
  - 负责：抓杆（`HangFromBeam` / `GrabVerticalPole`）、抓缘（`LedgeGrab`）、贴墙（`WallClimb` 判定以 `chunk0.ContactPoint.x` 为准）、进入管道的头部导向、拾取物品及承接投掷前向主冲量（$+8\,\mathrm{u/tick}$）。
- **`bodyChunks[1]`（臀 / 下半身）**：
  - 碰撞半径 $r_1 = 8.0\,\mathrm{u}$；
  - 质量 $m_1 = 0.35 \times \text{bodyWeightFac}$；
  - 负责：站立着地支撑（`Stand`、`feetStuckPos`、`onSlope` 脚下斜坡检测）、站立横杆（`StandOnBeam`）及承接投掷反向冲量（$-4\,\mathrm{u/tick}$）。
- **连接约束 `bodyChunkConnections[0]`**（`api-PhysicalObject.cs` L40–77；`api-Player.cs` L4645, L4122, L12445–12461）：
  - 类型：`Normal`（仅在 `CorridorTurn` 时为 `Pull`）；
  - 目标间距 $d_{\text{target}}$：常规成年猫 `17.0 u`；幼崽模式（`isSlugpup && isPup`）`12.0 u`；翻滚中（`rollDirection != 0`）`10.0 u`；
  - 弹性 `elasticity = 1.0`，对称权重 `weightSymmetry = 0.5`（因 $m_0 = m_1$）。
  - **关键物理推论**：当两体块距离为 $d$ 时，设 $\mathbf{u} = \frac{\mathbf{p}_1 - \mathbf{p}_0}{d}$，约束在每 tick 中直接施加修正 $\Delta = \frac{1}{2}(d_{\text{target}} - d)\mathbf{u}$：
    $$\mathbf{p}_0 \leftarrow \mathbf{p}_0 - \Delta,\quad \mathbf{v}_0 \leftarrow \mathbf{v}_0 - \Delta,\quad \mathbf{p}_1 \leftarrow \mathbf{p}_1 + \Delta,\quad \mathbf{v}_1 \leftarrow \mathbf{v}_1 + \Delta$$
    因此，任何只作用于单一体块（或对两体块非对称）的力偶——例如 `standing` 站立力偶（$+4 / -4$）、平躺扑跳抬头（`p0.y += 6`）、投掷反冲（$+8 / -4$）——**会在当帧及下一帧通过弹簧耦合产生俯仰旋转、跨高抬脚/探头、甚至导致落足点提前或延后 1–2 tick 触地**。这是单质点抛体模型无法捕捉的核心物理特性。

### 3.2 关键姿态包络与空间净空要求

| 姿态 (`AnchorPose`) | 体块相对排布 | 最小几何包络（含半径） | 最小格空间需求 | 源码触发与维持条件 |
| --- | --- | --- | --- | --- |
| **`Stand`（站立）** | `chunk0` 在 `chunk1` 正上方，$d=17$ | 宽 $18\,\mathrm{u}$（$0.9\,\mathrm{t}$），高 $8+17+9 = 34\,\mathrm{u}$（$1.7\,\mathrm{t}$） | **1 格宽 × 2 格高** | `chunk0.y > chunk1.y + 3` 且 `!IsTileSolid(1, 0, 1)` 且 `chunk0.ContactPoint.y > -1` (`api-Player.cs` L12179) |
| **`Crawl`（匍匐）** | `chunk0` 与 `chunk1` 水平排布，$d=17$ | 长 $8+17+9 = 34\,\mathrm{u}$（$1.7\,\mathrm{t}$），高 $2\times 9 = 18\,\mathrm{u}$（$0.9\,\mathrm{t}$） | **2 格长 × 1 格高**（局部单格宽可折曲） | `!standing` 或头顶受阻；`standing` 时若 `IsTileSolid(1, 0, 1)` 自动转为非站立 (`L12433`) |
| **`CorridorClimb`（窄道）** | 沿通道轴线串行挤压排布 | 垂直于通道方向直径 $18\,\mathrm{u} < 20\,\mathrm{u}$ | **1 格宽或 1 格高** | 满足对称夹壁或两轴夹角包围，持续 `goIntoCorridorClimb > 2` tick (`L12167-12169, L12254`) |
| **`WallClimb`（贴墙）** | `chunk0` 贴墙且 `chunk0.y > chunk1.y` | 贴墙侧向宽 $18\,\mathrm{u}$，高 $34\,\mathrm{u}$ | **贴墙侧紧邻空列 ≥ 1 格** | `chunk0.ContactPoint.x != 0 && ContactPoint.x == input.x` (`L12198`) |
| **`HangFromBeam`（悬横杆）** | `chunk0` 中心锁定在横杆格 $y$ 中心 | `chunk0` 占用杆格，`chunk1` 下垂于 $(y-1)$ 格 | **杆格及下方 1 格净空** | `chunk0` 穿过 `horizontalBeam` 格且 `wantToGrab > 0` (`L12474-12485`) |
| **`StandOnBeam`（站横杆）** | `chunk1` 中心在杆格中心 $+5\,\mathrm{u}$ | `chunk1` 在杆格上沿，`chunk0` 在杆格 $+1$ 格 | **杆格上方至少 1–2 格净空** | 由 `HangFromBeam` 按上/跳触发 `GetUpOnBeam` 完成翻上 (`L7750-7804`) |
| **`ClimbOnBeam`（攀竖杆）** | 双体块沿竖杆中心线偏移 `±5u` 竖直对齐 | 竖杆格内，左右偏心 $5\,\mathrm{u}$ 处可探出 | **竖杆格非实体** | `GrabVerticalPole()` 抓入 `verticalBeam` (`L13269-13305`) |

### 3.3 斜坡、单向地板与 `goThroughFloors`

`[源码确认]`：

1. **45° 斜坡 (`Slope`)**：
   - `Room.IdentifySlope(x, y)`（`api-Room.cs` L5159–5185）依据邻格 `Solid` 判定斜坡朝向：`UpRight`（左实下实，坡面法线指向右上，向 $+X$ 下坡）、`UpLeft`（右实下实，坡面法线指向左上，向 $+X$ 上坡）、`DownRight`（左实上实）、`DownLeft`（右实上实）。
   - `BodyChunk.checkAgainstSlopesVertically()`（`api-BodyChunk.cs` L582–660）：使用等效直径叠加 `pos.y = slope_y + 2 * slopeRad`（注意是 `+ 2 * slopeRad` 而非 `+ 1 * slopeRad`！），并将 `onSlope` 设为 `-1`（`UpLeft`）或 `+1`（`UpRight`），`ContactPoint.y = -1`。
   - 影响：站在斜坡上时速度受 `1 - surfaceFriction` 阻尼，向斜坡低处产生微滑移；`Stand` 与 `Crawl` 在 `onSlope != 0` 时水平上限分别降至 `0.75×`（`L9223`）和 `0.5× / 0.75×`（`L9106–9110`）。
2. **单向地板 (`Floor`, 类型 `3`)**：
   - `BodyChunk.SolidFloor(X, Y)`（`api-BodyChunk.cs` L662–685）：**仅当** `!goThroughFloors` **且**所有体块上一帧最低点 `min(lastPos.y)` 位于格 `Y` 之上（`GetTilePosition(0, min_lastPos_y).y > Y`）时视为实体地板。
   - 当存在以下任一条件时，`goThroughFloors = true`（`BodyChunk` 穿板而过）：
     - `Default` 或 `Crawl` 状态下按住下键 `input.y < 0`（`L8997, L9125`）；
     - `CorridorClimb` 模式下全程（`L9303`）；
     - `ClimbOnBeam` 状态下未按左右或斜下（`input.x == 0 && input.downDiagonal == 0`，`L7905`）；
     - `Swimming` 或 `ZeroG` 模式下全程（`L9645, L9650`）；
     - `BellySlide` 滑铲穿板（`L8422`）。

---

## 4. 核心运动机制与数值仿真定标

> **说明**：本节所有数值除显式标 `[源码确认]` 的常量外，其余行程、高度与耗时均由第 2–3 节精确双体块+弹簧方程在 `room.gravity = 1.0`、平地（地板顶面 $y = 20\,\mathrm{u}$ 或参考基面 $y = 0$）、成年默认值（`White` 基准：`runspeedFac = 1.0`, `poleClimbSpeedFac = 1.0`, `corridorClimbSpeedFac = 1.0`, `surfaceFriction = 0.5`）下逐 tick 仿真得出，标为 `[数值仿真推导]`。

### 4.1 行走、爬行、1 格自动跨步与窄通道攀爬

`[源码确认]` 水平速度调节（`MovementUpdate` L12582–12630）：
- 每 tick 加速度基数为 $a_{\text{step}} = 2.4 \times \text{surfaceFriction} = 1.2\,\mathrm{u/tick}^2$（在纯空中 `Default` 无接触点时乘 `EffectiveRoomGravity`），将速度向目标 `±dynamicRunSpeed[i]` 逼近，**但若当前速度已超过 `dynamicRunSpeed`（如扑跳或投掷加速后）且在空中，不会被强行减速到 `dynamicRunSpeed`**；仅在地面接触时（`ContactPoint.y != 0`）执行额外制动：
  $$v_x \leftarrow v_x + (\operatorname{clamp}(v_x, -\text{dyn}, +\text{dyn}) - v_x) \cdot \text{surfaceFriction}^{1.5}$$
  其中 $0.5^{1.5} \approx 0.35355$（`L12627`）。

| 运动模式 | `dynamicRunSpeed` (`u/tick`) `[源码确认]` | 稳态质心速度 (`u/tick`) `[数值仿真推导]` | 稳态速度 (`tiles/s`) `[数值仿真推导]` | 特殊规则 `[源码确认]` |
| --- | --- | ---: | ---: | --- |
| **行走 (`Stand`)** | `chunk0 = 4.2 * runspeedFac`, `chunk1 = 4.0 * runspeedFac` (`L9025, L9215`) | `4.100 * runspeedFac` | `8.20 * runspeedFac` | 按上/下键时 `chunk1` 降为 `2.0` (`L9219`)；遭遇 1 格高台阶时自动抬升 `vel.y += 2.0 * g` (`L9237–9242`) |
| **爬行 (`Crawl`)** | 双体块均为 `2.5`（**不受 `runspeedFac` 影响**，`L9084`） | `2.500` | `5.00` | 按上/下键降为 `1.0`；倒退爬行（未转向）乘 `0.75`；触发 `LedgeCrawl` 可无跳跃跨上 1 格台阶 (`L12206, L7582`) |
| **站横杆行走 (`StandOnBeam`)** | `2.1 * runspeedFac` (`L7805`) | `2.100` (Default) / `3.249` (Rivulet) | `4.20` (Default) / `6.50` (Rivulet) | `chunk1.vel.x *= 0.5` (`L7799`) 产生额外步态阻尼 |
| **悬横杆移动 (`HangFromBeam`)** | 不走 `dynamicRunSpeed`；每帧 `chunk0.vel.x *= 0.2; += 1.2 * poleClimbSpeedFac` (`L7636–7642`) | `~1.186` (Default) | `~2.37` (Default) | 速度随 `poleClimbSpeedFac` 呈仿射近似线性增长（含 `chunk1` 平均摆动阻力 `-0.25` 偏置：Hunter `3.12 t/s`，Gourmand `1.77 t/s`，Rivulet `4.77 t/s`） |
| **攀爬竖杆向上 (`ClimbOnBeam`)** | 不走 `dynamicRunSpeed`；`chunk0.vel.y = 0.5*vel + 1.0*poleFac + 1.0 + g`, `chunk1.vel.y -= 1.0 - g` (`L7868–7885`) | `2.894` (Default) | `5.79` (Default) | 向下滑杆：`chunk0.vel.y -= 2.2 * (0.2 + 0.8*g)` (`L7882`)；按住竖杆时可穿单向地板 (`L7905`) |
| **窄通道攀爬 (`CorridorClimb`)** | `num3 = 1.2 * corridorClimbSpeedFac`，双体块受 `0.75` 阻尼与重力抵消 (`L9512–9566`) | `2.632 * corridorFac` | `5.26 * corridorFac` | 双键斜向乘 `0.4`；倒退持续 >10 tick 乘 `0.6`；遇转角按 Jump 触发 `CorridorTurn`；可竖直无杆向上挤爬（含 Chute Jump `vel.y += 15 / 10`） |

> **关键发现（代码易忽略点）**：`Crawl` 状态下 `dynamicRunSpeed = 2.5f` **不乘 `slugcatStats.runspeedFac`**（`api-Player.cs` L9084），因此 Rivulet/Hunter/Slugpup 在平地匍匐爬行的速度上限与普通蛞蝓猫一致（仅在走廊 `CorridorClimb` 中才受 `corridorClimbSpeedFac` 加成）。

### 4.2 抓杆与杆上动作衔接

`[源码确认]`（`MovementUpdate` L12462–12494、`UpdateAnimation` L7631–8038、`GrabVerticalPole` L13269–13305）：

1. **抓杆开关条件**：`wantToGrab > 0`（当 `input.y > 0 && Submersion <= 0.9` 时为 `1`）且 `noGrabCounter == 0`（从杆上起跳/翻上杆后会设为 `15` 或 `2`）。
2. **横杆抓取（含下落途中的连续扫掠抓杆）**：
   - 遍历 `chunk0` 上一帧 `lastPos.y` 到当前帧 `pos.y` 之间同列（`tx = GetTilePosition(chunk0.pos).x`）的每一格 `(tx, y)`；
   - 若存在 `horizontalBeam`，立即吸附至 `chunk0.pos.y = MiddleOfTile(tx, y).y`，`vel.y = 0`，进入 `HangFromBeam` (`L12465–12485`)。
   - **模板意义**：高速下落穿过横杆只要 `input.y > 0` 且 `chunk0` 同列扫掠穿过即可直接安全终止于 `HangFromBeam`！
3. **竖杆抓取 (`GrabVerticalPole`)**：
   - `tx, ty = GetTilePosition(chunk0.pos)`；
   - 通常仅检测当前格 `(tx, ty)` 是否含 `verticalBeam`；**但当双足着地且无水平输入（`chunk1.ContactPoint.y < 0 && input.x == 0`）时，扩展检测左右邻格 `(tx - 1, ty)` 和 `(tx + 1, ty)`**（`L13272–13276`），并将 `chunk0.pos.x` 吸附至杆中心！
4. **竖杆特殊边界衔接**：
   - **竖杆顶端 (`GetUpToBeamTip` → `BeamTip`)**：爬至 `chunk0` 离开竖杆格、但 `(tx, ty - 1)` 为竖杆时进入杆顶站立（`L7931–7995`），获得 `canJump = 5` 可直接从杆顶起跳；
   - **竖杆底端悬吊 (`HangUnderVerticalBeam`)**：若 `chunk0` 离开竖杆底部但上方 `(tx, ty + 1)` 为竖杆且双体块速率均 $\le 10$，自动抓在杆底（`L7936, L8000, L12487–12493`）；
   - **横/竖杆互换**：悬横杆按上可切至重叠竖杆；爬竖杆同向短按水平键可切至重叠横杆；左右间隔 1 格的平行竖杆可直接水平换杆（`L7917–7922`）；
   - **横杆奔跑跳（Pole Skip）**（`Player.Update` L5433–5470）：在 `Default` 空中站姿奔跑穿过横杆格且 `poleSkipPenalty < 1` 时按跳，额外提供 `vel.y = 4.5 / 3.5`（Rivulet `7 / 6`）并设置 `jumpBoost = 6`（Rivulet `7`）。

### 4.3 普通跳跃与蓄力跳跃（Pounce）

`[源码确认]` 触发窗口：**土狼时间（Coyote Time）`canJump = 5` ticks（0.125 s）**（`L12178`），指令缓冲 `wantToJump = 5` ticks（`L5473`）。

- **`jumpBoost` 长按续跳机制**（`L12188–12197`）：跳跃后若离地且持续按住 Jump（或 `simulateHoldJumpButton > 0`），每 tick 消耗 `jumpBoost -= 1.5f` 并向双体块追加 `vel.y += (jumpBoost + 1f) * 0.3f`：
  - `jumpBoost = 8`（站立跳）：连续 5 tick 累计追加 `Δv_y = +6.75 u/tick`（`2.25 + 1.80 + 1.35 + 0.90 + 0.45`）；
  - `jumpBoost = 6`（蹲跳 / 蓄力扑跳）：连续 4 tick 累计追加 `Δv_y = +3.90 u/tick`（`1.65 + 1.20 + 0.75 + 0.30`）。
- **站立普通跳 (`standing == true`)**（`L13155–13168`）：
  - 默认：`chunk0.vel.y = 4f`, `chunk1.vel.y = 3f`, `jumpBoost = 8f`；
  - Rivulet：`chunk0.vel.y = 6f`, `chunk1.vel.y = 5f`, `jumpBoost = 8f`；
  - Slugpup：`chunk0.vel.y = 4f`, `chunk1.vel.y = 3f`, `jumpBoost = 7f`。
- **蹲跳 (`standing == false, superLaunchJump < 20`)**（`L13170–13213`）：
  - `chunk0.pos.y += 6f`；若 `chunk0.ContactPoint.y == -1`，`chunk0.vel.y += 3f`（若水平输入 `num4 == 0` 再 `+3f`）；`chunk1.vel.y += 4f`；`jumpBoost = 6f`；
  - 水平脉冲 `num5 = 1.5f`（仅当方向输入与身体朝向一致时）。
- **蓄力扑跳 (`Super Launch Jump / Charge Pounce`, `superLaunchJump >= 20`)**（`L12636–12662, L13173–13213`）：
  - **蓄力前提**：`bodyMode == Crawl` 且 **双体块均着地**（`chunk0.ContactPoint.y < 0 && chunk1.ContactPoint.y < 0`），无方向输入（`x == 0 && y == 0`），按住 `jmp` 持续 **20 ticks（0.50 s）**（或肾上腺素满时至少从 6 起步，14 ticks）；松开 `jmp` 立即起跳，并激活 `simulateHoldJumpButton = 6`（保证 `jumpBoost = 6` 全额触发）。
  - **水平发射脉冲 `num5`**：默认 `9.0f` | Rivulet `12.0f` | Slugpup `5.5f` | Inv(CC `PainJumps`) `2.5f`。
  - **直立扑跳（Upright Pounce）** `[源码确认 + 社区参考]`：起跳后按下 `Up`（`input.y == 1`）将 `standing` 设为 `true`（`L12227`），`UpdateBodyMode` 立即施加 `+4 / -4` 偶力抬高 `chunk0`，牺牲足部净空与水平距离以换取更高的头部抓杆/抓缘高度。

**平地（支撑地面顶面 $y = 0$）数值仿真标定表** `[数值仿真推导]`（逐 tick 轨迹见 `research/movement/trajectories/`）：

| 动作模板（White 默认基准） | 滞空帧数 (`ticks`) | 足底净空高 `foot_clr` | 头底净空高 `head_clr` | 头块中心峰值（相对地面） | 平地水平射程 `dist_cm` | 说明 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 原地站跳 · 点按 (`StandTap`) | `5` | `5.1 u` (`0.25 t`) | `21.1 u` (`1.05 t`) | `30.1 u` (`1.50 t`) | `0.0 t` | 无 `jumpBoost` 续跳；见 `stand_tap_white.json` |
| 原地站跳 · 长按 (`StandHold`) | `20` | `37.3 u` (`1.87 t`) | `53.3 u` (`2.67 t`) | **`62.3 u` (`3.12 t`)** | `0.0 t` | `62.3 u` 进入相对地面上方第 `+3` 格（若地板为 `room_ty=0`，房间坐标达 `82.3 u` 进入 `room_ty=4`），可抓 +3 格上空横杆与 +3 格墙抓缘；见 `stand_hold_white.json` |
| 助跑站跳 · 长按 (`StandRunJump`) | `20` | `37.3 u` (`1.87 t`) | `53.3 u` (`2.67 t`) | `62.3 u` (`3.12 t`) | `83.7 u` (`4.18 t`) | 初速 `vx = 4.2/4.0`；Hunter 等 (`1.2×`) `5.02 t`；Malnourished `3.66 t`；Slugpup (`0.8×`, `d=12`, `jumpBoost=7`) `2.84 t` (`foot_clr=1.34 t`)；Rivulet `9.15 t` (`foot_clr=3.05 t`, `head_center=86.1 u`) |
| 蹲跳向上 (`CrouchJumpUp`) | `18` | `27.1 u` (`1.36 t`) | `42.7 u` (`2.14 t`) | `51.7 u` (`2.59 t`) | `0.0 t` | 因 `chunk0.vel.y` 获额外 `+3` 共 `+6`，高于普通前蹲跳 |
| 普通蹲跳向前 (`CrouchJumpFwd`) | `15` | `23.2 u` (`1.16 t`) | `21.5 u` (`1.07 t`) | `30.5 u` (`1.53 t`) | `56.7 u` (`2.84 t`) | `num5 = 1.5` |
| 蓄力扑跳 (`Pounce`, 默认) | `15` | `23.3 u` (`1.17 t`) | `21.4 u` (`1.07 t`) | `30.4 u` (`1.52 t`) | `133.9 u` (`6.70 t`) | Rivulet `8.93 t`；Slugpup `4.09 t`；CC 痛跳 (`PainJumps`) `2.95 t` |
| 直立蓄力扑跳 (`PounceUpright`) | `13` | `14.4 u` (`0.72 t`) | `30.1 u` (`1.50 t`) | `39.1 u` (`1.96 t`) | `116.2 u` (`5.81 t`) | 抬高头块 `+8.7 u`，缩短滞空至 `13` ticks |

### 4.4 投掷加速（Throw Boost）

`[源码确认]` 投掷行为位于 `Player.ThrowObject(int grasp, bool eu)`（`api-Player.cs` L11209–11380）及 `GrabUpdate()`（L10440–10497）：

1. **物品触发条件**：
   - 仅当抓握物品 `grasps[grasp].grabbed` 为 **`Weapon` 类**（常见如 `Rock` 石头、`Spear` 矛、`ScavengerBomb` 炸弹、`SporePlant` 蜂窝、`PuffBall` 烟雾弹等）时进入加速分支（`L11228`）；
   - 普通非 `Weapon` 物品（如珍珠、果子、蝠蝇等）走 `TossObject()`（`L11368, L11577`），**对玩家自身不施加任何反冲速度**（`[社区参考]` 与之一致）；
   - **特例**：`Saint` 在常规剧情下投掷 `Spear` 被重定向至 `TossObject()`（`L11254`），因此 Saint 仅能用 `Rock` 等其他 `Weapon` 触发投掷加速；`Gourmand` 投掷 `Spear` 虽会触发 `Roll/Flip` 与 `+9f` 额外前冲（`ThrownSpear` L11539–11564），但同时将 `aerobicLevel = 1.0f` 导致立即精疲力竭（`L11215–11218`），不建议作为通用常规模板的无条件选项。
2. **源码冲量公式**：
   - 投掷方向 `ThrowDirection`（`L2166–2180`）：在 `Default` 状态或水平跨度 `< 15u` 时取 `input.x != 0 ? input.x : flipDirection`；否则取两体块水平朝向 `Sign(chunk0.x - chunk1.x)`。
   - **标准状态 / 空中 / 地面**（`L11315–11318`）：
     $$\Delta \mathbf{v}_0 = +8.0 \cdot \mathbf{d}_{\text{throw}},\qquad \Delta \mathbf{v}_1 = -4.0 \cdot \mathbf{d}_{\text{throw}}$$
     由于 `bodyChunkConnections[0]` 为内力弹簧且 $m_0 = m_1$，在下一物理帧内力抵消后，质心净速度增量为：
     $$\Delta \mathbf{v}_{\text{cm}} = \frac{\Delta \mathbf{v}_0 + \Delta \mathbf{v}_1}{2} = +2.0 \cdot \mathbf{d}_{\text{throw}}\;\mathrm{u/tick}\; (= 4.0\;\mathrm{tiles/s})$$
   - **攀爬竖杆中 (`ClimbOnBeam`) 若开启 `MMF.cfgClimbingGrip.Value`**（`L11309–11313`）：
     $$\Delta \mathbf{v}_0 = +2.0 \cdot \mathbf{d}_{\text{throw}},\qquad \Delta \mathbf{v}_1 = -8.0 \cdot \mathbf{d}_{\text{throw}} \implies \Delta \mathbf{v}_{\text{cm}} = -3.0 \cdot \mathbf{d}_{\text{throw}}$$
     即产生明显向后的反作用力（可能把角色甩离竖杆），该 Remix 选项默认关闭 `[社区参考]`。
3. **为何投掷加速在跳跃/扑跳中显著增距**：
   - `MovementUpdate`（`L12594–12619`）仅在 `vel.x < dynamicRunSpeed` 时加速，**对超过 `dynamicRunSpeed` 的空中速度不施加减速截断**，仅受 `airFriction = 0.999` 极微弱衰减（每 20 tick 仅衰减 2%）；
   - 双手分别持握 `Weapon` 时可连续按两次投掷（`WantToThrow` 每次消耗一手），叠加至 $\Delta v_{\text{cm}} = +4.0\,\mathrm{u/tick}$。
   - **数值仿真对比** `[数值仿真推导]`（White 基准）：
     - `StandRunJump + 1 Throw`（起跳即向前投掷）：平地水平射程从 `4.18 t` 增至 **`6.60 t`**（`+2.42 t`, `+58%`）；
     - `Pounce + 1 Throw`：平地水平射程从 `6.70 t` 增至 **`7.64 t`**（落差 `3.0 t` 平台时质心水平达 **`11.96 t`**，见 `pounce_drop3t_1throw_white.json`）；
     - `Pounce + 2 Throws`（双持连投）：平地达 **`9.03 t`**（落差 `3.0 t` 平台时达 **`14.14 t`**；未投掷对比组 `pounce_drop3t_white.json` 为 `9.35 t`，落地瞬时体块微倾使质心 `cm_dy = -2.76 t`、脚底落于 `y = -60 u`）。
   - **注意（对起跳初始位置姿态的约束）**：当 `Pounce + Throw` 时，`+8 / -4` 会略微拉开两体块水平间距并通过略带倾角的弹簧将部分冲击转化为垂直振动（`foot_clr` 由 `1.17 t` 略升至 `1.52 t`，但 `head_clr` 由 `1.07 t` 降至 `0.73 t`）。模板仿真必须保留双体块！

### 4.5 基础蹬墙、抓缘与下落判定

#### 4.5.1 贴墙与基础蹬墙 (`WallClimb` / `WallJump`)

`[源码确认]`：
- **贴墙进入**：`chunk0.ContactPoint.x != 0 && chunk0.ContactPoint.x == input.x`（`L12198`）。若 `chunk0.y > chunk1.y`（正立），在 `UpdateBodyMode`（`L9601–9613`）设置 `canJump = 1` 且 `canWallJump = input.x * -15`（离墙方向，15 tick = 0.375 s 土狼窗）。
- **贴墙下滑抑制**：按住向墙方向且 `vel.y < 0` 时，每帧先执行 `vel.y *= 0`（`L5580–5587`）；在 `UpdateBodyMode` 若双体块均紧邻实墙，前 30 tick 附带 `pos.y += gravity * LerpMap(wallSlideCounter, 0, 30, 0.8, 0)`（`L9609–9613`）减缓坠落。
- **蹬墙发射 (`WallJump(direction)`, `L12772–12834`)**：
  - 默认：`vel_0 = (6*dir, 8)`, `vel_1 = (5*dir, 7)`, `jumpBoost = 0`, `jumpStun = 8 * dir`；
  - Rivulet：`vel_0 = (9*dir, 10)`, `vel_1 = (7*dir, 9)`, `jumpBoost = 4`, `jumpStun = 8 * dir`；
  - Slugpup：`vel_0 = (5*dir, 6)`, `vel_1 = (4*dir, 5)`, `jumpBoost = 0`, `jumpStun = 8 * dir`；
  - `PainJumps`：`vel_0 = (5*dir, 3)`, `vel_1 = (4*dir, 2)`, `jumpBoost = 0`, `jumpStun = 8 * dir`。
  - **关键机制**：`jumpStun = 8` 强制角色在离墙前 8 ticks（0.20 s）只能向 `direction`（远离墙面）施加水平输入（`L12109–12112`）。

**蹬墙攀爬定量边界** `[数值仿真推导]`：
- **单墙自蹬结论**：因 `jumpStun = 8` 强迫离墙飞行 8 tick 后才可回拉，回到原墙时必定净落差 **`-173.2 u`（`-8.66 t`）**（Rivulet 亦为 `-4.97 t`）。因此**单面垂直光墙无法靠基础蹬墙自升**（需依赖对侧墙、途经杆/抓缘、爆跳、舌钩或已插墙的矛）。
- **双墙烟囱（Chimney）交替蹬墙净爬升（每跳对墙高度增量）**：
  - 默认角色（含 Hunter/Artificer/Spearmaster，因 `5.5 > dyn` 故 `runspeedFac` 不影响跨墙段）：
    - 净宽 **2 格** (`40 u`)：`+23.9 u` (`+1.20 t`) / 跳；
    - 净宽 **3 格** (`60 u`)：**`+27.4 u` (`+1.37 t`) / 跳（最优烟囱宽度）**；
    - 净宽 **4 格** (`80 u`)：`+19.5 u` (`+0.98 t`) / 跳（稳定可爬上限）；
    - 净宽 **5 格** (`100 u`)：**`-2.7 u` (`-0.13 t`) / 跳（无法纯靠基础交替蹬墙稳定上升）**；
  - Rivulet：净宽 **5 格** `+3.09 t`/跳，至 **8 格** (`160 u`) 仍可 `+2.30 t`/跳；
  - Slugpup：净宽 **2 格** `+0.70 t`/跳，**3 格** `+0.27 t`/跳，**4 格及以上不可攀爬**。
  - 注：净宽 **1 格** (`20 u`) 属于 `CorridorClimb`（垂直管道），直接由窄道攀爬规则通过，无需烟囱蹬墙。

#### 4.5.2 抓缘（`LedgeGrab`）与边缘翻越（`LedgeCrawl`）

`[源码确认]` 必须区分两种极易混淆的平台登顶机制：

1. **低阶爬缘 `LedgeCrawl`（1–2 格落差）**（`L12206–12210, L7582–7590`）：
   - 当 `chunk0` 已处于台阶上方空气中（`!IsTileSolid(0, input.x, 0)`）而 `chunk1` 仍抵在台阶立面上（`IsTileSolid(1, input.x, 0) && chunk1.ContactPoint.x == input.x`）且 `chunk0.y > chunk1.y` 时触发，将头部前拉 `2.0 * flipDirection` 拖上台阶。
2. **高阶抓缘 `LedgeGrab`（3 格高壁顶）**（`L12420–12424, L7591–7630`）：
   - 触发条件（全部满足）：
     1. `chunk0.ContactPoint.x == input.x && input.x != 0`（头块正推向墙体）；
     2. `chunk0.pos.y > MiddleOfTile(chunk0).y`（头块中心已进入当前格上半区）；
     3. `bodyMode == Default || bodyMode == WallClimb`；
     4. `!IsTileSolid(0, -input.x, 0)`（背侧格非实墙）；
     5. `!IsTileSolid(0, input.x, 1)`（所抓墙格正上方非实墙，即墙顶边缘）；
     6. **`!IsTileSolid(0, 0, -2)`**（头块下方第 2 格非实墙——说明脚下并非低矮地面，而是处于悬空爬升状态；因此 **2 格高墙（墙顶位于地板上方 `40.0 u`）由 `StandJump + LedgeCrawl` 登顶，而 3 格高墙（墙顶位于地板上方 `60.0 u`）依靠 `StandJump` 将 `chunk0` 中心升至地面上方 `62.3 u`（若地板格为 `room_ty = 0`，即 `y_room = 82.3 u`），完整扫过第 3 格上半区 `[50.0, 60.0) u` 从而触发 `LedgeGrab`**）。
   - 抓缘后每帧按前/上递增 `ledgeGrabCounter` 将 `chunk0` 上拉直至越过顶格转为 `LedgeCrawl` 登顶。

#### 4.5.3 下落、翻滚缓冲、眩晕与致死阈值

`[源码确认]`（`TerrainImpact` `api-Player.cs` L6507–6595；`Creature.Update` `api-Creature.cs` L600–623）：

- **落体翻滚触发（不取消伤害，但可将落地衔接为快速位移）**：
  - `direction.y < 0` 且按住斜下（`input.downDiagonal != 0`）且 `allowRoll > 0`（悬空边缘自动置 `15`）且满足以下之一：`speed > 12f`（且 `consistentDownDiagonal > (speed > 24 ? 1 : 6)`）、或处于 `Flip`、或从 `BellySlide` 转入的 `RocketJump`（`L6513`）。
  - `[数值仿真推导]` 自由落体达到 `speed > 12f` 约需 **14 ticks（`94.0 u ≈ 4.7 t`）**，与 `[社区参考]` 约 4+ 格落差触发翻滚一致。
- **高坠眩晕与致死阈值（`direction.y < 0`, 非抓鹿/未连圣徒舌/未持石榴）**：
  - **眩晕阈值**：`speed > 35f`（Gourmand 为 `40f`），眩晕时长 `LerpMap(speed, 35, 60, 40, 140, 2.5)` ticks（1.0–3.5 s）；
    - `[数值仿真推导]` 从静止自由落体达到 `35 u/tick` 需 **40 ticks（`1.00 s`）**，对应垂直落差 **`727.8 u`（`36.4 t`）**；Gourmand (`40`) 对应 **46 ticks / `957.5 u`（`47.9 t`）**。
  - **致死阈值**：`speed > 60f`（Gourmand 为 `80f`），直接触发 `Die()`；
    - `[数值仿真推导]` 从静止自由落体达到 `60 u/tick` 需 **70 ticks（`1.75 s`）**，对应垂直落差 **`2183.7 u`（`109.2 t`）**；Gourmand (`80`) 对应 **94 ticks / `3892.8 u`（`194.6 t`）**。
- **无水房间底界跌落致死**：当房间无水（`!room.water || waterInverted || defaultWaterLevel < -10`）且 `chunk0.pos.y < -500f`（`WallClimb` 时为 `-250f`）时，直接毁灭死亡（`api-Creature.cs` L601–623）。

### 4.6 水面与水中运动

`[源码确认]`（`MovementUpdate` L12286–12310、`UpdateAnimation` L8039–8259）：

- **进入游泳**：当任一体块 `submersion > 0.2f` 且非 `CorridorClimb` 时进入 `Swimming`：
  - `SurfaceSwim`（浮水）：`chunk0` 浮于水面附近，水平移动上限 `dynamicRunSpeed[0] = 2.7f`（Rivulet `5.0f`）；按跳跃键产生水跃冲量 `vel.y += 6f`（Rivulet `18f`），`waterJumpDelay = 17`（Rivulet `6`）。
  - `DeepSwim`（潜泳）：`chunk0` 深入水面下 `>= 30u`（按住下/斜下时 `>= 10u`），`goThroughFloors = true`，按 `SwimBoost` 耗氧加速（普通角色消耗 `0.18` 肺气、冷却 `20` ticks、推力 `3.0`；Rivulet 消耗 `0.025`、冷却 `10` ticks、且跃出水面具有极大推力）。

---

## 5. 不同蛞蝓猫的基础运动能力差异

`[源码确认]` 下表完整汇总本机 v1.11.8 (`SlugcatStats.cs` L168–325、`Player.cs`) 所有可游玩及常见状态的运动参数：

| 角色 (`SlugcatStats.Name`) | `runspeedFac` | `bodyWeightFac` | `poleClimbSpeedFac` | `corridorClimbSpeedFac` | `throwingSkill` | `lungsFac` | 专属运动/物理差异与导航模板影响 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **`White` (Survivor 求生者)** | `1.00` | `1.00` | `1.00` | `1.00` | `1` | `1.00` | 全标准基准模板。 |
| **`Yellow` (Monk 僧侣)** | `1.00` | `0.95` | `1.00` | `1.00` | `0` | `1.20` (`0.80`*) | 基础位移与求生者完全一致；`throwingSkill=0` 不影响 `ThrowObject` 自身反冲（仍为 `+8/-4`），仅降低矛初速与伤害。 |
| **`Red` (Hunter 猎手)** | `1.20` | `1.12` | `1.25` | `1.20` | `2` | `1.00` | 走/助跑跳/爬杆/走廊全面提速 20%–25%；背矛位 (`SpearOnBack`) 可额外携带 1 矛供 Throw Boost。 |
| **`Gourmand` (饕餮)** | `1.00` | `1.35` | `0.80` | `0.86` | `2` | `1.00` | 爬杆/走廊较慢；抗摔极强（眩晕 `40`/致死 `80`）；极易因跳/投矛触发 `gourmandExhausted`（耗竭期禁用高速扑滑且 `slowMovementStun` 减速）；`BellySlide` 爆发力极高 (`40/45`)；掷矛附带后座翻滚与自身疲劳。 |
| **`Rivulet` (溪流)** | `1.75` | `0.95` | `1.80` | `1.60` | `1` | `0.15` | **全机动特化**：站跳 (`6/5`, `9.15t`)、蹬墙 (`9/10`+`jumpBoost=4`, 8 格烟囱)、扑跳 (`num5=12`, `8.93t`)、杆跳 (`7/6`)、水跃 (`+18`)、深潜 (`swimBoostCooldown=10`, `buoyancy=0.90`) 均大幅高于基准，需独立包络集。 |
| **`Artificer` (工匠)** | `1.20` | `1.12` | `1.25` | `1.20` | `2` | `1.00` | 基础移动同 Hunter；**专属能力**：空中二段爆跳 (`ClassMechanicsArtificer` L3041–3122)，水平按方向 `vel = (15/13, 8/7)`+`jumpBoost=6`，向上 `vel.y = 11/10`+`jumpBoost=8`，受连续过热次数 `cfgArtificerExplosionCapacity` 限制。 |
| **`Spear` (Spearmaster 矛大师)** | `1.20` | `0.85` | `1.25` | `1.20` | `2` | `1.00` | 基础移动同 Hunter；双持矛能力（`Grabability` 视矛为 `OneHand`）+ 尾刺无限产矛（可稳定提供双 Throw Boost 道具来源，无需地图预先刷石头/矛）。 |
| **`Saint` (圣徒)** | `1.00` | `1.00` | `1.00` | `1.00` | `0` | `1.00` | 基础移动同求生者；不能常规掷矛（转向 `TossObject`，无矛 Throw Boost，但石块仍有效）；**专属能力**：长舌抓钩（`Tongue` `maxRopeLength=170`, `totalRope=200`, 自动瞄准 `230`）及满业力上限飞行 (`monkAscension`)。 |
| **`Watcher` (守望者)** | `1.00` | `1.00` | `1.00` | `1.00` | `1` | `0.80` | 基础移动同求生者（肺活量略优）；**专属能力**：`rippleLevel >= 3.0` 激活隐身时触发短时悬浮（重力趋 0、可水平加速 `1.2–2.0×`，`TickLevitation` L13927–14001）。 |
| **`Sofanthiel` (Inv/Enot)** | `1.00` | `1.00` | `1.00` | `1.00` | `0` | `1.00` | 常规区域数值同默认（`throwingSkill=0`）；**在 `CC`（烟囱顶篷）非门/庇护所房间 `PainJumps=true`**：跳跃/蹬墙/扑跳速度大幅削弱（见 §4.3/§4.5）。 |
| **`Slugpup` (幼崽)** | `0.80` | `0.65` | `0.80` | `0.80` | `0` | `0.80` | `isPup=true` 时弹簧距缩为 `12.0 u`；跳/蹬墙/扑跳参数独立下调；`NPCStats` 会按随机种子对各系数施加浮动倍率（`0.85 + ...`）。 |
| **`Malnourished` (饥饿虚弱)** | `0.875` (`Rivulet 1.27`, `Pup 0.7`) | `≤0.90` (`Rivulet 0.91`, `Gourmand 1.15`, `Spear 0.72`, `Pup 0.45`) | `0.80` (`Rivulet 1.1`, `Gourmand 0.75`, `Pup 0.75`) | `0.86` (`Rivulet 1.2`, `Gourmand 0.81`, `Pup 0.7`) | `0` (`Gourmand 2`) | 不变 | `aerobicLevel` 易触及 `1.0` 进入 `exhausted`，触发 `slowMovementStun` 及高疲劳偶发眩晕（`L5000–5038`）。 |

> \* 注：`Yellow` (Monk) 的 `lungsFac` 在开启 `MMF.cfgMonkBreathTime` 时为 `0.80`，否则为 `1.20`（`api-SlugcatStats.cs` L192）。

---

## 6. 通用运动模板生成器设计规范

后续 Coding Agent 应构建一个**条件化的有向状态-动作模板生成器（`MotionTemplateGenerator`）**。图节点不是简单的二维坐标 `(tx, ty)`，而是带姿态的状态锚点：

$$\text{State} = (tx,\; ty,\; \text{pose}), \quad \text{pose} \in \{\texttt{GROUND\_STAND},\; \texttt{GROUND\_CRAWL},\; \texttt{POLE\_V},\; \texttt{BEAM\_H\_HANG},\; \texttt{BEAM\_H\_STAND},\; \texttt{CORRIDOR},\; \texttt{WALL\_L},\; \texttt{WALL\_R},\; \texttt{WATER\_SURF},\; \texttt{SHORTCUT}\}$$

> 注：`WALL_L` 表示墙在左侧（可向右侧 $+X$ 蹬墙），`WALL_R` 表示墙在右侧（可向左侧 $-X$ 蹬墙）；`GROUND_STAND` 与 `GROUND_CRAWL` 可在满足净空条件下零成本互转（蹲/起），用于衔接仅限站姿或仅限匍匐的动作（如 `Pounce` 必须从 `GROUND_CRAWL` 发起，`StandJump` 从 `GROUND_STAND` 发起）。

### 6.1 起始条件掩码（Start Condition Mask）

起始条件掩码回答：**房间内哪些 `(tx, ty, pose)` 是合法的动作起始锚点？**

给定 `navigation_builder.dataset.tiles(room.terrain)` 解码后的网格 `grid[(x, y)]` 及水位 `water_level_tile`（`-1` 为无水），定义辅助几何谓词：

- `is_solid(x, y)`: 越界（除房间出口外）或 `grid[x, y].terrain == SOLID (1)`。
- `is_slope(x, y)`: `grid[x, y].terrain == SLOPE (2)`（进一步按左/右/上/下邻格实墙识别为 `UpLeft` / `UpRight` / `DownLeft` / `DownRight`）。
- `is_oneway(x, y)`: `grid[x, y].terrain == FLOOR (3)`。
- `is_walkable_surface(x, y)`: `is_solid(x, y) or is_oneway(x, y) or is_up_slope(x, y)`（其中 `is_up_slope` 指底实斜坡 `UpLeft` / `UpRight`）。
- `is_passable(x, y)`: `not is_solid(x, y)`（注：此处需考虑斜坡半格占用及单向板穿行规则）。
- `is_lethal_hazard(x, y, cfg)`: 若启用避险且 `11 in grid[x, y].flags`（舌草）；需注意舌草根格上方 1–2 格通常也受触手覆盖（现有 `room_geometry.py` L192 保守标记上方 `0..2` 格）。

**起始锚点判定掩码生成伪代码**：

```python
def compute_start_anchors(grid, width, height, water_tile, hazard_mask):
    anchors = set()
    for x in range(width):
        for y in range(height):
            t = grid[(x, y)]
            if t.terrain == SOLID:
                continue
            # 危险格本身禁止作为安全起始静态锚点（除非显式允许穿险）
            if (x, y) in hazard_mask:
                continue

            # 1. CORRIDOR: 1格宽竖直夹壁 或 1格高水平夹板 (L12167)
            h_corridor = is_solid(x, y - 1) and is_solid(x, y + 1)
            v_corridor = is_solid(x - 1, y) and is_solid(x + 1, y)
            if h_corridor or v_corridor:
                anchors.add((x, y, "CORRIDOR"))

            # 2. GROUND_CRAWL & GROUND_STAND: 脚下 (x, y-1) 为地面/单向板，或当前格本身是向上斜坡
            has_floor_below = is_walkable_surface(x, y - 1) or is_up_slope(x, y)
            if has_floor_below and not h_corridor:
                # CRAWL 需要水平向邻格至少一侧非 Solid 以容纳 34u 身长（或本身处斜坡/角隅）
                if is_passable(x - 1, y) or is_passable(x + 1, y):
                    anchors.add((x, y, "GROUND_CRAWL"))
                # STAND 需要头顶格 (x, y+1) 非 Solid (且若当前格为斜坡则头顶仍须可站)
                if is_passable(x, y + 1):
                    anchors.add((x, y, "GROUND_STAND"))

            # 3. 杆系统: POLE_V, BEAM_H_HANG, BEAM_H_STAND
            if 1 in t.flags:  # vertical_beam
                anchors.add((x, y, "POLE_V"))
            if 2 in t.flags:  # horizontal_beam
                anchors.add((x, y, "BEAM_H_HANG"))
                if is_passable(x, y + 1):
                    anchors.add((x, y, "BEAM_H_STAND"))

            # 4. WALL_L / WALL_R: 侧向存在可贴实墙，且头脚空间允许正立贴墙
            #    注：纯静态起始锚点上，WALL_L/WALL_R 主要作为多跳链中继状态或从高处滑落进入，
            #    不应凭空在半空无源产生，需在入边可达时才激活。
            if is_solid(x - 1, y) and is_passable(x, y + 1):
                anchors.add((x, y, "WALL_L"))   # 仅作合法状态槽位定义，入图需由真实动作边到达
            if is_solid(x + 1, y) and is_passable(x, y + 1):
                anchors.add((x, y, "WALL_R"))

            # 5. WATER_SURF: 水面行 (water_tile >= 0)
            if 0 <= water_tile and y == water_tile and is_passable(x, y):
                anchors.add((x, y, "WATER_SURF"))

            # 6. SHORTCUT: 合法连通入口
            if t.terrain == ENTRANCE:
                anchors.add((x, y, "SHORTCUT"))
    return anchors
```

> **重要设计约束**：`WALL_L` / `WALL_R` 及空中瞬间状态**不能作为无前驱的自发出生点**，必须由地面跳、蹬墙跳、离杆跳或高处落体边抵达后才进入图中激活队列。起始条件掩码对某些特定动作还附加**邻域前提**（例如：蓄力扑跳 `POUNCE` 需要当前及身体延伸方向格均为连续平地且双体块皆可着地；`StandJump` 不要求双格平地，单格支点即可）。

### 6.2 运动可达包络（Reachability Envelope）

运动可达包络回答：**从某起始状态与动作模板出发，在自由空间/参考边界下所有可能到达的相对位移、时间轨迹族与能力参数化域是什么？**

#### 6.2.1 为何严禁使用单质点抛体包络

单质点抛体 $\Delta y = v_{y0} t - \frac{1}{2} g t^2$ 在 SlugGPS 中会系统性误判以下 4 类核心结构：
1. **身体垂直跨度（$17\,\mathrm{u}$）与双高度净空**：`StandJump` 的脚底仅升 `37.3 u`（$1.87\,\mathrm{t}$），但头块 `chunk0` 升至地面上方 `62.3 u`（进入 $+3$ 格），决定其**无法脚踩 3 格高墙却能靠 `LedgeGrab` 抓上 3 格高墙，或抓取 `+3` 格横杆**。
2. **姿态转换偶力**：在 `Pounce` 中抬起上身（按 `Up`）会使 `head_clr` 升至 `30.1 u` 而 `foot_clr` 降至 `14.4 u`，显著改变过杆与撞头行为。
3. **非对称冲量与弹簧耦合**：`ThrowObject` 的 $+8 / -4$ 冲量施加在两体块上，会改变身体倾角与触地时间（`Pounce+Throw` 比纯 `Pounce` 提前 1 tick 触地但水平更远）。
4. **空气阻尼与多段 `jumpBoost`**：前 4–5 tick 并非自由落体，而是持续受非线性递减 `jumpBoost` 推力与 `0.999` 阻尼作用。

#### 6.2.2 基于离散双体块仿真器的模板族生成法

建议将运动模板分为两类生成：

1. **A 类：连续接触步进模板（Deterministic Local Steps）**——直接按几何规则生成相邻 1 格边：
   - `WALK_STEP`: `GROUND_STAND -> GROUND_STAND`，$\Delta x = \pm 1, \Delta y \in \{-1, 0, +1\}$（含 1 格自动跨步与斜坡上下）。
   - `CRAWL_STEP`: `GROUND_CRAWL -> GROUND_CRAWL`，$\Delta x = \pm 1, \Delta y \in \{-1, 0, +1\}$（含钻 1 格矮道入口）。
   - `POSE_SWITCH`: `GROUND_STAND <-> GROUND_CRAWL`（要求站立格上方 1 格非实）。
   - `CORRIDOR_STEP`: `CORRIDOR -> CORRIDOR`，四邻方向 $\Delta \in \{(\pm 1,0),(0,\pm 1)\}$，以及出口进入 `SHORTCUT`。
   - `POLE_CLIMB`: `POLE_V -> POLE_V` ($\Delta x = 0, \Delta y = \pm 1$)、相邻 1 格双竖杆横跳 ($\Delta x = \pm 1, \Delta y = 0$)、杆顶衔接 `POLE_V -> GROUND_STAND`（$\Delta y = +1$ 须满足 `BeamTip` 顶格无实体）、杆上转横杆 `POLE_V <-> BEAM_H_HANG / BEAM_H_STAND`。
   - `BEAM_MOVE`: `BEAM_H_HANG <-> BEAM_H_STAND`（需上方非实），沿横杆左右 $\Delta x = \pm 1$。
   - `WATER_SWIM`: `WATER_SURF -> WATER_SURF` ($\Delta x = \pm 1, \Delta y = 0$) 及登岸 `WATER_SURF -> GROUND_CRAWL/STAND` ($\Delta x = \pm 1, \Delta y \in \{0, +1\}$)。

2. **B 类：弹道/双体块动力学模板（Physics-Simulated Envelopes）**——对给定 `CapabilityProfile`（如 `White`, `Rivulet`, `Hunter`, `Pup` 等），离线调用 **2-BodyChunk 离散积分器** 对参数空间采样生成标准轨迹库 $\mathcal{T}(\text{template\_id}, \text{profile}, \text{controls})$：
   - **`STAND_JUMP`（站跳）**：控制参数 `(hold_jump_ticks ∈ {0..5}, steer_x ∈ {-1, 0, +1}, init_vx ∈ {0, full_run}, throw_boost ∈ {0, 1, 2})`。最大平地水平射程约 `4.18 t`（默认）/ `5.02 t`（Hunter）/ `9.15 t`（Rivulet）；最大头顶触高 `+3 t`（Rivulet `+4 t`）。
   - **`CROUCH_JUMP`（蹲跳）**：控制参数 `(steer_x ∈ {-1, 0, +1}, hold_jump ∈ {True, False})`。
   - **`POUNCE`（蓄力扑跳）**：控制参数 `(upright_after ∈ {False, True}, steer_x ∈ {-1, +1}, throw_boost ∈ {0, 1, 2})`。平地射程 `6.70 t`（+1 Throw `7.64 t`，+2 Throw `9.03 t`；3 格高差落点达 `9.35 t` / `11.96 t` / `14.14 t`）。
   - **`WALL_JUMP`（基础蹬墙）**：起始姿态 `WALL_L` / `WALL_R`，控制参数 `(hold_dir ∈ {away, neutral, back_after_stun})`。覆盖两墙间距 `2..4 t`（Rivulet `2..8 t`）的烟囱交替边及向远侧平台/横杆/竖杆的跃迁包络。
   - **`FALL_DROP`（主动下落 / 走落 / 穿单向板）**：控制参数 `(initial_vx ∈ {0, crawl, walk}, go_through_floors ∈ {False, True}, steer_x ∈ {-1, 0, +1})`。模拟自由落体抛物下落过程，直至触地、抓杆或触及眩晕/致死速度上限（`35 u/tick` 记强警告/禁用，`60 u/tick` 硬裁剪）。
   - **`BEAM_LEAP` / `POLE_LEAP`（离杆跳）**：从 `POLE_V`（`vel = (6/5, 8/7)`）、`BEAM_H_STAND`（按普通跳跃）、`BEAM_H_HANG`（松手下落或 `GetUpOnBeam`）出发的离散弹道包络。
   - **`WATER_LEAP`（水跃登岸）**：从 `WATER_SURF` 按跳跃触发 `vel.y += 6`（Rivulet `+18`）的登岸包络 `[待实测校准水阻折减]`。

**模板离散采样与包络生成伪代码**：

```python
def simulate_template_trajectory(start_pose, profile, template_params, max_ticks=120):
    """
    在局部坐标系中(y=0.0 为支撑地板顶面, 地板格为 ty=-1, 起始站/爬格为 ty=0)
    运行与 Player.cs / BodyChunk.cs / PhysicalObject.cs 同构的 40Hz 离散仿真。
    输出离散帧序列（必须从 tick=0 发射态开始）[TrajectoryFrame(tick=0), ..., TrajectoryFrame(tick=T)]。
    """
    p0, p1, v0, v1, state = init_two_chunk_state(start_pose, profile, template_params)
    frames = [
        TrajectoryFrame(tick=0, p0=p0.copy(), p1=p1.copy(), v0=v0.copy(), v1=v1.copy(),
                        go_through_floors=state.go_through_floors, standing=state.standing)
    ]
    for tick in range(1, max_ticks + 1):
        # 1. 重力与空气阻尼 (BodyChunk.Update)
        for p, v in ((p0, v0), (p1, v1)):
            v.y -= profile.gravity * profile.room_gravity
            v *= profile.air_friction
            p += v

        # 2. 弹簧连接约束 (BodyChunkConnection.Update, 先于下一帧MovementUpdate)
        d = distance(p0, p1)
        if d > 1e-6:
            u = (p1 - p0) / d
            corr = (state.target_dist - d) * 0.5
            p0 -= u * corr; v0 -= u * corr
            p1 += u * corr; v1 += u * corr

        # 3. 姿态控制、jumpBoost、jumpStun 与水平控制 (MovementUpdate)
        apply_movement_controls(tick, p0, p1, v0, v1, state, profile, template_params)

        frames.append(TrajectoryFrame(tick, p0.copy(), p1.copy(), v0.copy(), v1.copy(),
                                      state.go_through_floors, state.standing))

        # 4. 致死落速剪枝: 超过致死下落阈值后无须继续向外生成落点
        if -min(v0.y, v1.y) > profile.fall_death_speed:
            break
    return frames
```

> **性能工程提示**：因为 `frames` 只取决于 `(template_id, profile, controls)`（与具体房间无关！），**整套标准运动轨迹库可以按 `(profile, template_id)` 离线预计算并序列化为相对格偏移与扫掠掩码模板**；实例化到具体房间时只需做 `O(|swept_tiles|)` 的格点查表与终止条件截断，计算复杂度极低。

### 6.3 运动轨迹扫掠掩码（Swept Collision Mask）

运动轨迹扫掠掩码回答：**若角色沿轨迹 $\mathcal{F} = \{(\mathbf{p}_0(t), \mathbf{p}_1(t))\}_{t=0}^{T}$ 运动，房间里哪些地形格绝对不能是实体墙？哪些格会被单向板阻挡？哪些格会触发危险判定？**

#### 6.3.1 连续圆盘扫掠、合法相切接触与非法穿透分离

不能只取质心所在的单个格！每 tick（含 `tick = 0`）需同时检查头块 $\mathbf{p}_0(t)$（$r_0 = 9.0\,\mathrm{u}$）与臀块 $\mathbf{p}_1(t)$（$r_1 = 8.0\,\mathrm{u}$）；当单帧位移 $\|\mathbf{p}_i(t) - \mathbf{p}_i(t-1)\| > 4.0\,\mathrm{u}$ 时，在 $[\mathbf{p}_i(t-1), \mathbf{p}_i(t)]$ 间做亚步长线性插值（`substeps = ceil(dist / 4.0)`）防止高速穿墙漏检（`BodyChunk.CheckVerticalCollision` 在游戏源码中正是扫描 `lastPos` 到 `pos` 经过的所有格）。

圆盘 `(cx, cy, R)` 与格 `(tx, ty)`（正方形 $[20\,tx, 20(tx+1)] \times [20\,ty, 20(ty+1)]$）相交条件为：

$$\text{closest}_x = \operatorname{clamp}(c_x, 20\,tx, 20(tx+1)), \quad \text{closest}_y = \operatorname{clamp}(c_y, 20\,ty, 20(ty+1))$$
$$d^2 = (c_x - \text{closest}_x)^2 + (c_y - \text{closest}_y)^2 < R^2$$

**必须严格区分“合法接触（Tangent Contact）”与“非法穿透（Illegal Penetration）”**：
1. **合法相切接触 ($d = r$)**：角色站地时 $p_1.y = y_{\text{floor}} + r_1$、贴墙时 $p_0.x = x_{\text{wall}} \pm r_0$，此时圆盘与支撑地板/墙体边界精确相切（$d = r$）。
2. **非法实体穿透判定 (`must_be_non_solid_tiles`)**：使用微收缩半径 $R_{\text{pen}} = r - \varepsilon_{\text{tan}}$（$\varepsilon_{\text{tan}} = 10^{-3}\,\mathrm{u}$，数值去噪容差），仅当 $d < r - \varepsilon_{\text{tan}}$ 时才认定体块内部侵入该格；由此将支撑地板与贴墙体（`tangent_contact_tiles`，满足 $r - \varepsilon_{\text{tan}} \le d \le r + \varepsilon_{\text{tan}}$）合法剥离，**避免将起跳地面或贴墙本身误判为穿墙冲突**。
3. **可选飞行安全裕度 (`clearance_padded_tiles`)**：若下游需要保守防刮擦间隙 $\varepsilon_{\text{pad}} > 0$（例如 `0.25 u`），则仅在扩张半径 $R_{\text{pad}} = r + \varepsilon_{\text{pad}}$ 下生成，**且显式剔除 `tangent_contact_tiles`**，确保安全裕度只约束自由飞行空间而不反噬合法支点。

#### 6.3.2 掩码输出结构与完整伪代码（含 `tick = 0` 与全部声明类别）

每条候选模板在时刻 $T_{\text{end}}$ 截断后必须输出以下掩码集合（对应 [sim.py](../research/movement/sim.py) 中的 `SweptMasks`）：

1. **`must_be_non_solid_tiles`**：`frames[0..end_tick]` 中被头/臀块按 $r - \varepsilon_{\text{tan}}$ 穿透的格集合（在目标房间中必须全为非 `SOLID`；对于 `SLOPE` 格，需进一步校验圆盘中心与 45° 斜面的有向距离）。
2. **`oneway_floor_sensitive_tiles`**：在 `vy < 0` 且 `not go_through_floors` 阶段，身体最低点跨越格顶边且水平覆盖 `[floor((p.x - r + 1)/20) .. floor((p.x + r - 1)/20)]`（与 `BodyChunk.CheckVerticalCollision` L511–517 一致）的格列表；**在目标房间中，若这些格存在 `FLOOR (3)`，轨迹将在该处被提前拦截落地**。
3. **`hazard_exposure_tiles`**：按 $r + \varepsilon_{\text{tan}}$ 扫掠接触的全部格集合（涵盖 `must_be_non_solid_tiles` 与接触边缘格，用于检测是否暴露于 `wormgrass`、`waterfall`、`garbagehole` 等危险标记）。
4. **`tangent_contact_tiles`**（诊断/支持分离集）与 **`clearance_padded_tiles`**（可选自由飞行扩张集）。

```python
def build_swept_masks(frames, end_tick, r0=9.0, r1=8.0, tangent_eps=1e-3, clearance_pad=0.0):
    """为轨迹前缀 frames[0..end_tick]（含 tick=0）生成全部声明类别的相对格掩码。"""
    solid_clear = set()
    hazard_tiles = set()
    shell_tiles = set()
    padded_raw = set()
    floor_cross_check = []   # [{"tx": tx, "ty": ty, "tick": tick}, ...]
    seen_floor_keys = set()

    prev_p0, prev_p1 = frames[0].p0, frames[0].p1

    for idx in range(0, end_tick + 1):
        f = frames[idx]
        for prev_p, cur_p, rad in ((prev_p0, f.p0, r0), (prev_p1, f.p1, r1)):
            dist = hypot(cur_p.x - prev_p.x, cur_p.y - prev_p.y)
            steps = 1 if idx == 0 else max(1, ceil(dist / 4.0))
            for s in range(1, steps + 1):
                alpha = 1.0 if idx == 0 else (s / steps)
                cx = prev_p.x + (cur_p.x - prev_p.x) * alpha
                cy = prev_p.y + (cur_p.y - prev_p.y) * alpha
                for tile in disk_intersecting_tiles(cx, cy, rad - tangent_eps):
                    solid_clear.add(tile)
                for tile in disk_intersecting_tiles(cx, cy, rad + tangent_eps):
                    hazard_tiles.add(tile)
                    shell_tiles.add(tile)
                if clearance_pad > 0.0:
                    for tile in disk_intersecting_tiles(cx, cy, rad + clearance_pad):
                        padded_raw.add(tile)

        # 仅在 tick >= 1 下降阶段且未激活 goThroughFloors 时检测单向板顶面跨过
        if idx > 0 and not f.go_through_floors and (f.v0.y < 0 or f.v1.y < 0):
            prev_ty = floor(min(prev_p0.y, prev_p1.y) / 20.0)
            for p, rad in ((f.p0, r0), (f.p1, r1)):
                ty_bottom = floor((p.y - rad) / 20.0)
                if prev_ty > ty_bottom:
                    tx_min = floor((p.x - rad + 1.0) / 20.0)
                    tx_max = floor((p.x + rad - 1.0) / 20.0)
                    for tx in range(tx_min, tx_max + 1):
                        key = (tx, ty_bottom, f.tick)
                        if key not in seen_floor_keys:
                            seen_floor_keys.add(key)
                            floor_cross_check.append({"tx": tx, "ty": ty_bottom, "tick": f.tick})

        prev_p0, prev_p1 = f.p0, f.p1

    tangent_only = sorted(shell_tiles - solid_clear)
    padded_tiles = sorted(padded_raw - set(tangent_only)) if clearance_pad > 0.0 else []
    return SweptMasks(
        must_be_non_solid_tiles=sorted(solid_clear),
        oneway_floor_sensitive_tiles=floor_cross_check,
        hazard_exposure_tiles=sorted(hazard_tiles),
        tangent_contact_tiles=tangent_only,
        clearance_padded_tiles=padded_tiles,
    )
```

### 6.4 合法终止状态（Valid Termination States）

合法终止状态回答：**运动模板在何种帧与房间几何条件下合法结束，并映射到哪个目标节点 `(end_tx, end_ty, end_pose)`？**

在将预计算轨迹族实例化到目标房间时，按时间步 $t = 1 \dots T_{\max}$ 推进检查以下 **6 类终止/截断条件**（任意合法终止产生一条边，遇到实墙碰撞则终止当前分支或转入贴墙/抓缘判定）：

| 终止类别 | 触发几何与物理条件 `[源码确认]` | 目标锚点与姿态 | 安全/代价校验 |
| --- | --- | --- | --- |
| **1. 安全着地 (`LAND_GROUND`)** | `chunk0` 或 `chunk1` 底部触及 `is_walkable_surface(tx, ty-1)`（`Solid`、`UpSlope` 或满足 `SolidFloor` 的 `Floor`），且撞击竖直速度 $v_{\text{impact}} \le v_{\text{death}}$ | `(tx, ty, GROUND_STAND)`（若上方非实且 `standing`）或 `GROUND_CRAWL` | 若 $v_{\text{impact}} > v_{\text{stun}}$（35/40）标高风险惩罚；$> v_{\text{death}}$（60/80）**非法（禁止生成边）** |
| **2. 空中抓杆 (`CATCH_BEAM`)** | `wantToGrab` 策略开启时，`chunk0` 扫掠穿过 `horizontalBeam` 格 → `BEAM_H_HANG`；或穿过 `verticalBeam` 格 → `POLE_V` | `(tx_head, ty_head, BEAM_H_HANG / POLE_V)` | 允许任意合法下降或上升速度捕获（只要头块掠过杆格且之前未撞墙） |
| **3. 抓缘登顶 (`CATCH_LEDGE`)** | `chunk0` 向运动方向 `dir` 触及墙格 `(tx+dir, ty)` 上半区，且 `(tx+dir, ty+1)` 非实、`!solid(tx-dir, ty)`、`!solid(tx, ty-2)`（`LedgeGrab`）；或 `chunk0` 已过顶格而 `chunk1` 抵壁（`LedgeCrawl`） | `(tx+dir, ty+1, GROUND_CRAWL / STAND)` | 需确认目标平台顶面 `(tx+dir, ty+1)` 及其后继格非实且安全 |
| **4. 贴墙转入 (`CATCH_WALL`)** | `chunk0` 侧向触及 `SOLID` 墙面 `(tx+dir, ty)` 且 `chunk0.y > chunk1.y`、`is_passable(tx, ty+1)` | `(tx, ty, WALL_R if dir>0 else WALL_L)` | 作为烟囱蹬墙或多段跳的中继节点；若落地速度过快则仅限可续接向壁贴滑的边 |
| **5. 落水 (`ENTER_WATER`)** | 房间有水且任一体块到达 `water_tile` 行（`submersion > 0.2`） | `(tx, water_tile, WATER_SURF)` | 仅在无致命环境时允许 |
| **6. 进洞/入管 (`ENTER_CORRIDOR`)** | 轨迹对齐并进入 1 格宽/高通道（`h_corridor` 或 `v_corridor`）或直接撞入 `ENTRANCE` (`L6539`) | `(tx, ty, CORRIDOR / SHORTCUT)` | 需注意双向通道的通过性及后续内部路径 |

### 6.5 候选终点绑定数据结构与总控流程（Coding Agent 参考入口）

为保证每个候选终点与其生成轨迹、控制条件和扫掠掩码之间具有不可拆分的 1-to-1 绑定关系，每条模板记录必须采用如下自包含结构（[research/movement/trajectories/](../research/movement/trajectories/summary.json) 中的 27 个 JSON 文件均按此 schema 导出）：

```jsonc
{
  "model_tier": "two_chunk_discrete_idealized_sim",
  "template_id": "pounce_1throw_white",
  "profile_id": "white",
  "environment": { "name": "flat_floor", "kind": "flat_floor" },
  "initial_state": { "datum": "local_floor_top_y0", "start_pose": "GROUND_CRAWL", "pre_impulse_p0": [...], "pre_impulse_p1": [...] },
  "control_sequence": [ { "tick": 0, "x": 1, "y": 0, "jmp": true, "throw_count": 1 }, ... ],
  "frames": [ { "tick": 0, "p0": [...], "p1": [...], "v0": [...], "v1": [...], "cp0": [...], "cp1": [...] }, ... ],
  "candidate_endpoint": {
    "template_id": "pounce_1throw_white",
    "end_tick": 14, "end_tx": 8, "end_ty": 0, "end_pose": "GROUND_CRAWL",
    "termination_type": "LAND_GROUND",
    "impact_speed_u": 4.8955, "stun_risk": false, "lethal": false,
    "swept_masks": {
      "must_be_non_solid_tiles": [...],
      "oneway_floor_sensitive_tiles": [...],
      "hazard_exposure_tiles": [...],
      "tangent_contact_tiles": [...],
      "clearance_padded_tiles": [...]
    }
  }
}
```

```python
class MotionTemplateGenerator:
    """
    1. 离线阶段 (按 CapabilityProfile 缓存):
       - 生成全套 B 类双体块轨迹库 (frames[0..T] + control_sequence)
       - 对每个合法候选截断 tick 绑定唯一的 SweptMasks 与 CandidateEndpoint
    2. 房间实例化阶段 (build_room_graph(room, profile, options)):
       Step A: anchors = compute_start_anchors(grid, width, height, water_tile, hazard_mask)
       Step B: 生成 A 类连续接触边 (WALK_STEP, CRAWL_STEP, POSE_SWITCH, CORRIDOR_STEP, POLE_CLIMB, BEAM_MOVE, WATER_SWIM)
       Step C: 对每个激活的起始锚点 u = (sx, sy, pose):
               遍历匹配该 pose 的 B 类模板记录 record:
                 - 检查起始邻域条件 (如 POUNCE 需前后延伸净空及双块支点; THROW_BOOST 需携带可用投掷物配额)
                 - 校验 record.candidate_endpoint.swept_masks.must_be_non_solid_tiles 在房间内全非 SOLID
                 - 用 oneway_floor_sensitive_tiles 检测途中是否被单向板提前拦截
                 - 用 hazard_exposure_tiles 标注舌草/瀑布/垃圾洞暴露风险
                 - 检验 termination_type (LAND_GROUND / CATCH_BEAM / CATCH_LEDGE / CATCH_WALL / ENTER_WATER)
                 - 过滤 lethal == True 边，输出带 end_tick/template_id 引用的有向转移边
       Step D: 仅保留从已知起点（如房内所有出口/实体锚点）正向可达激活的 WALL_L / WALL_R 边，剪除孤立悬空墙节点
    """
```

---

## 7. 已知局限性与待进一步实测项目清单 (`Verification Backlog`)

以下项目在本阶段仅通过静态源码阅读或数值仿真处理，后续 Coding Agent 或实机验证阶段需按优先级补充标定：

| 编号 | 待实测/核查项目 | 当前假设/处理口径 | 建议核查方式 |
| --- | --- | --- | --- |
| **V1** | **`Weapon` 子类完整清单与 `ThrowPowerFactor`** | 目前基于 `api-Player.cs` L11228 确认 `obj is Weapon` 触发 `+8/-4` 加速；未直接反编译 `Weapon.cs`、`Rock.cs`、`Spear.cs`、`ScavengerBomb.cs` 等子类检查是否存在特殊 `ThrowObject` 钩子。 | 使用 `runtime/research/phase2/ilspy` 反编译本机 `Assembly-CSharp.dll` 的 `Weapon`、`Spear`、`Rock`、`WaterNut` 核对继承树。 |
| **V2** | **斜坡起跳与滑铲接跳的局部几何修正** | 源码已确认 `onSlope != 0` 在 `Jump()` 时附加 `onSlope * 8f` 或 `1.8f / 1.2f` 脉冲（`L13214–13223`），但斜坡半格与 `2 * slopeRad` 高度偏移下的模板起点离散化尚未在真实多斜坡房间实测校准。 | 在含斜坡房间（如 `SU_A20`、`HI_C04`）实机录制遥测轨迹，比对离散仿真器与真实 `BodyChunk` 坐标偏差。 |
| **V3** | **`TerrainCurve` 平滑曲面房间覆盖率** | `BodyChunk.Update` 与 `BellySlide` 均检查 `room.terrain != null`（疑似 Watcher/新地形曲线特性）。需核对原生 14 剧情 1,631 份地形中是否存在非空 `TerrainCurve`。 | 扫描本机关卡元数据与反编译 `TerrainManager` 调用点。 |
| **V4** | **水面跃出 (`SurfaceSwim` / `DeepSwim`) 的水阻折减系数** | 本文仅在无水阻近似下仿真了 `+6` / `+18` 跃出高度；实际跃出前 1–2 tick 仍受 `submersion` 渐变与 `waterFriction = 0.96` 衰减。 | 补充含 `submersion` 与浮力随水位变化的完整水-空交界仿真，并用游戏内遥测实测跃上岸最大高度。 |
| **V5** | **Remix (`MMF`) 运行时选项默认配置对齐** | 文档依据 `[社区参考]` 标注 `cfgWallpounce`、`cfgClimbingGrip` 默认关闭；`cfgUpwardsSpearThrow`、`cfgMonkBreathTime` 等需从本机 `MMF` 类静态初始化值确认。 | 反编译 `MoreSlugcats.MMF` 类字段初始值，确定模板生成器的标准规则配置（`standard_mmf_profile`）。 |
| **V6** | **投掷加速实用道具可用性前提** | `ThrowBoost` 模板依赖玩家手部/背部持有 `Weapon`；房间静态图只能提供地面刷新点（如 `level_items` 里的 `Rock`/`Spear`）而非无限持有。 | 在后续阶段 6（带环境/条件可达性分析）中把 `throw_charges ∈ {0, 1, 2}` 建模为条件状态或带道具预算的可达查询。 |
| **V7** | **低重力 / 零重力房间 (`SS`, `RM`, `UW`) 运动模板** | 本文重点覆盖 `room.gravity = 1.0` 标准重力；低重力下 `ZeroGSwim` / `ZeroGPoleGrab` 及高空跳跃包络需在通用生成器中按 `EffectiveRoomGravity` 参数化重采样。 | 基于本文第 6.2 节 `simulate_template_trajectory` 传入房间 `room.gravity` 参数族生成低重力子库并抽样验证。 |
