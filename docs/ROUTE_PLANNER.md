# 跨房间路线试验接口

现有网页和 `GET /api/route` 默认继续使用地图连接和局部地形提示。新入口通过 `mode=experimental` 启用。两种模式共用 Dijkstra，搜索的状态和边分别由各自的导航数据提供。试验接口使用 Phase 0 剧情拓扑，可选只读 P7 数据库，无须启动游戏或接收遥测。

## 启动和查询

从仓库根目录准备 [Phase 0 快照](NAVIGATION_RUN.md)。以下第一条命令也可省略 `--route-database`，以便在尚无房内可达性数据时测试接口。需要重新生成 P7 时可运行：

```sh
python -S -m navigation_builder compile runtime/navigation-builder/phase0 runtime/navigation-builder/p7/full.sqlite
```

```sh
python -m server.app.main --port 18776 --udp-port 18777 \
  --route-snapshot runtime/navigation-builder/phase0 \
  --route-database runtime/navigation-builder/p7/full.sqlite
```

从 SI_C04 的 0 号槽进入，规划到 SI_B10 房间：

```sh
curl 'http://127.0.0.1:18776/api/route?mode=experimental&map_id=white&region=SI&start=SI_C04&start_slot=0&target=SI_B10'
```

P7 白猫基线返回 `found`，房内段为 `SI_C04/0 → SI_C04/2`，跨房段抵达 `SI_B10/1`。房内证据级别是 `offline_model`，跨房段来自 `declared_topology`。两段均未提供实测距离和耗时。

指定房间级起点及显式预览：

```sh
curl 'http://127.0.0.1:18776/api/route?mode=experimental&map_id=white&region=SU&start=SU_A20&target=SU_A35'
curl 'http://127.0.0.1:18776/api/route?mode=experimental&map_id=white&region=SU&start=SU_A20&target=SU_A35&allow_unknown=true'
```

前者返回 `unconfirmed` 和阻碍说明，后者返回带未知段的 `preview`。请求参数如下。

| 参数 | 含义 |
| --- | --- |
| `map_id`、`region`、`start`、`target` | 剧情版别、起始区域、起始和目标房间 |
| `target_region` | 省略时沿用起始区域，跨区须明确指定。目标是 `@shelter` 时选指定区域内的庇护所 |
| `start_slot`、`target_slot` | 指定剧情出入口槽位。起始槽位表示从该管口进入，目标槽位表示抵达该管口。任一参数省略时，默认使用房间级位置 |
| `start_tile_x/y`、`target_tile_x/y` | 使用房间原生格坐标，两个分量须一起提供。同一端由一组格坐标或一个槽位指定 |
| `start_pose`、`target_pose` | 传给房内接口的姿态。管口默认 `portal`。P7 当前仅支持管口状态 |
| `condition` | 可重复提供本次显式接受的前提。跨区业力门使用 `allow_region_gates`，P7 可返回 `assume_standard_environment` 和 `accept_wormgrass_exposure` |
| `throwables` | 初始可用投掷资源，范围 0–2。每段按证据扣减，后续段继承余额 |
| `allow_unknown` | 默认关闭。确认路线搜索失败时，可显式启用带未知段的预览 |
| `per_game_unit`、`per_second`、`per_risk_point` | 默认 0.05、1、4，将供应者提供的游戏单位、秒、风险分转为无量纲代价 |
| `crossing_cost`、`missing_metrics_cost`、`estimated_cost`、`unknown_cost` | 默认 1、2、1、25。权重均为有限非负数 |

返回 `schema_version=1`、适用拓扑、起终点、权重、每段状态和证据、代价构成、资源余量。结果类型如下。

| `status` | 语义 |
| --- | --- |
| `found` | 存在模型见证或拓扑声明支持的路线 |
| `conditional` | 找到路线，全部前提由请求明确接受且初始资源足够 |
| `preview` | 路线含 `UNKNOWN`，请求明确允许预览。所有已知前提仍须满足 |
| `unconfirmed` | 拓扑中存在候选路线，缺证据或前提不足。响应返回 `blockers` |
| `no_route` | 在输入拓扑和模型范围内找不到候选路线 |

`BLOCKED` 边始终排除。缺失或断开的跨房连接不会加入拓扑。已声明方向但缺少唯一到达槽位的连接保留目标房间，后续房内查询收到 `unmapped_arrival` 状态。房间目标在进入房间时完成。到达房内某一格或某一管口需要相应的定位或连接证据。位置点使用原生格尺寸做边界校验。

`cost` 是搜索评分。`metrics` 分别保存可用数值的合计和缺失段数，因此部分合计的覆盖可追溯。房间数、管口数和动作步数只能作为各自的计数。默认权重可调整，估算段设置 `estimated`。等分时优先段数少的路线，再按稳定的槽位顺序选择。

## 替换房内证据

在 Python 中将 `Planner(topology, provider)` 通过 `create_app(..., route_planner=planner)` 注入 HTTP 入口。供应者实现 `check(start: Location, target: Location) -> Traversal | None`。两端含相同的规范剧情房间键及各自槽位、坐标和姿态。供应者可批量加载房间记录，规划器在一次请求中复用相同的有向位置查询。`None` 表示缺少证据，并转成该段的 `UNKNOWN`。

`Traversal` 提供四态结果、证据来源与引用、原因、可选距离或时间、风险、估算标志、命名前提以及所需和消耗的投掷资源。前提应是可由调用方共同满足的明确声明。供应者按请求的起止姿态验证动作，规划器只在同一规范位置和姿态上衔接动作。`Topology` 提供独立的有向跨房连接，同名门房在不同区域各有独立身份。

P7 适配器在 SQLite 只读模式下打开数据库，要求与 Phase 0 数据哈希匹配。当前支持 `white` 和 `downpour-white` 的管口对。房间级起步、任意格点接回、稀疏覆盖和其它角色会返回具体未知原因。业力门前提需要调用方自行判断；试验拓扑与模型不会读取实时门开闭、雨鹿、物品或玩家位置。网页默认路线、实时遥测和已有保存目的地行为仍走现有代码。

## 验证记录

```sh
python -m unittest tests.test_route_planner -v
python -m unittest discover -s tests -v
```

合成用例覆盖距离与跨管代价改变首选、未知段绕行、明确预览、两次资源使用、不同进管槽位与姿态、房间与指定位置、跨区同名房间、庇护所、有向边、阻断和确定性。真实快照验证了 SU/HI 业力门按相对侧槽位着陆，以及 SI_C04 的 P7 见证接上真实跨房连接。分别使用带 P7 和仅拓扑的配置启动进程，经环回 HTTP 验证上述三个请求、仅拓扑的严格查询与预览，以及 SU→HI 的条件门预览。生产浏览器套件要求本机 Rain World 地图，当前环境缺少该输入。

本轮全套 Python 测试 76 项，74 项通过，2 项因缺少本地游戏安装跳过。十项规划器测试通过。
