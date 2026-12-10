# Navigation Builder 开发规范

Phase 0 将本机 Rain World 静态资源转换为可离线加载的数据集。房间内算法以单个房间实例和房间局部格坐标为输入。世界连接仅作为出口对接的输入。

## 加载版本化快照

无游戏环境下做全量实验时，使用 [Phase 0 快照目录](../datasets/navigation/phase0-rw1.11.8-s1-1844f0dd/README.md)。快照基于 Rain World v1.11.8、数据格式 v1，包含原版和 Downpour 的 14 个剧情版别。检出仓库即可取得 ZIP 和同名 `.sha256`。从仓库根目录核对 SHA-256、解包并校验。数据集目录是直接包含 `dataset.json.gz` 和 `terrain/` 的目录。

```powershell
$slugGpsSnapshot = 'datasets/navigation/phase0-rw1.11.8-s1-1844f0dd'
$slugGpsArchive = "$slugGpsSnapshot/sluggps-navigation-phase0-rw1.11.8-s1-1844f0dd.zip"
$slugGpsExpectedHash = ((Get-Content -Raw "$slugGpsArchive.sha256") -split '\s+')[0]
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $slugGpsArchive).Hash -ne $slugGpsExpectedHash) {
    throw 'SlugGPS 快照 ZIP 校验失败'
}
python -m zipfile -e "$slugGpsArchive" "$slugGpsSnapshot/unpacked"
python -S -m navigation_builder check "$slugGpsSnapshot/unpacked"
python -S -m navigation_builder stats "$slugGpsSnapshot/unpacked" --output runtime/navigation-builder/experiment-stats.json
```

Linux 云端可从仓库根目录运行以下命令。

```sh
snapshot=datasets/navigation/phase0-rw1.11.8-s1-1844f0dd
archive=sluggps-navigation-phase0-rw1.11.8-s1-1844f0dd.zip
(cd "$snapshot" && sha256sum -c "$archive.sha256")
python -m zipfile -e "$snapshot/$archive" "$snapshot/unpacked"
python -S -m navigation_builder check "$snapshot/unpacked"
```

先跑下节的合成房间测试，再用 `show` 检查 `white/SB/SB_H02` 等真实房间。全量实验遍历 `Dataset.rooms` 的实例键。纯地形计算可按 `terrain` 哈希复用，涉及生物、环境和连接时按剧情实例处理。记录 `manifest.json` 中的 `dataset_sha256`，同时保留报告中的异常计数与实验自行排除的条目。原有 8 个 atlas 尺寸冲突和 158 个未定位的生物刷新节点均随包保留。实验结果写入 `runtime/`，独立报告和解包数据由 Git 忽略。

交付时在仅复制离线加载器的临时目录中用 `python -I -S` 校验全量解包数据，并成功读取 `SB_H02` 的 204 × 78 格。原清单、地形压缩文件和统计报告已逐字节比对。

## 运行命令

从仓库根目录运行，需 Python 3.11 或更新版本。

```powershell
# 无游戏、无第三方 Python 包
python -S -m navigation_builder fixtures tests/fixtures/navigation/rooms.json runtime/navigation-builder/fixtures
python -S -m navigation_builder check runtime/navigation-builder/fixtures
python -S -m navigation_builder show runtime/navigation-builder/fixtures fixture/TEST/TUNNEL_AND_HAZARDS --format ascii
python -S -m unittest tests.test_navigation_builder.PortableNavigationTests -v

# 本机读取已安装资源。导出会复用依赖 Pillow 的地图目录模块
python -m navigation_builder export
python -m navigation_builder check runtime/navigation-builder/full
python -m navigation_builder export --room SB_H02 --room LF_H01 --room SU_A20 --output runtime/navigation-builder/regression
python -S -m navigation_builder show runtime/navigation-builder/regression white/SB/SB_H02 --format svg --output runtime/navigation-builder/sb_h02.svg
python -S -m navigation_builder stats runtime/navigation-builder/full
```

`export` 按 `--game`、`SLUGGPS_GAME`、Steam 自动发现的顺序确定安装目录。默认全量输出到 `runtime/navigation-builder/full`，包含 `report.json`。`--room` 可重复指定，在所有版别和剧情中筛选同名房。可以把整个数据集目录移到另一台机器，继续用 `check`、`stats` 和 `show`。默认 `runtime/` 已加入 Git 忽略规则。用自定义输出路径时，把包含游戏数据的输出保留在 `runtime/` 或仓库外。重复导出同一批输入的内容哈希一致。复用输出目录时，清单引用当前数据，旧的未引用地形文件可能仍在目录中。统计体积只包含清单及其引用文件。

`show` 的默认格式是 JSON，同时输出实例、地形、房间文件元数据和放置设置。ASCII 适合快速检查，`#` 为实体墙、`=` 为单向地板、`|` 与 `-` 为杆、`:` 为管道、`!` 为舌草。`@` 表示剧情连接的玩家端点，`o` 表示房内快捷管道口，`c` 表示巢穴或 NPC 通行口，`x` 表示断开的出口槽位，`?` 表示无法分类的口或未知格码。每个格只显示一个符号，原始编码见 JSON。SVG 使用绿、蓝、紫、灰、橙对应这五类，悬停管口可查类型和目标。

## 数据约定

- `dataset.json.gz` 是 UTF-8 JSON 的 gzip 文件。顶层提供 `schema_version`、`game_version`、坐标说明、原文件相对路径与 SHA-256、世界记录、房间实例、环境资料和失败诊断。`content_sha256` 对移除该字段后的规范 JSON 计算。规范序列化见 `dataset.json_bytes`。
- `rooms` 的键为 `map_id/REGION/ROOM`，例如 `white/SB/SB_H02`。原版与 Downpour 的同名角色、跨区共享的门房间和不同剧情的同名房间仍有各自的实例键。旧版地图 atlas 的尺寸冲突会标记 `atlas_size_mismatch`，关卡自身尺寸和格数必须一致才会收入。
- `terrain/<sha256>.json.gz` 含原生宽高、完整地形格调色板、管口、逐格管道路径及可定位的抽象节点。每个调色板值为 `[terrain_id, flag, ...]`，原样保留数值、顺序与重复项。0–4 分别表示空气、实体墙、斜坡、单向地板、快捷管口。地形哈希覆盖尺寸、格点原始编码和由地形导出的快捷管道及节点。同地形可跨房间或剧情共享。危险和特殊格可按 flag 精确查找，例如舌草为 11，瀑布为 8，蝠蝇巢为 7，垃圾孔为 10。
- 格坐标原点在房间左下。X 向右、Y 向上，格索引从零开始。每格 20 游戏单位，中心为 `[20*x+10, 20*y+10]`。`cells` 按原生列顺序存储，先左到右，每列由顶到底。`i = x * height + (height - 1 - y)`。物品的 `position` 是本地游戏单位。SVG 输出原点在左上。
- `room_asset` 引用房间文件的水位、渲染前后标志、原始头、预烘焙抽象节点行及可解出的节点头、开场物品候选点。水位 `-1` 表示干燥。头部物品保存 Rock、Spear 的位置和基础生成概率。实例的 `settings` 引用所选房间设置的原始文本与已识别的放置对象，包含对象原始参数。`excluded_placed_object_indices` 记录当前剧情被已知过滤器排除的对象下标。
- `worlds` 保存对应剧情筛选后的房间、条件连接和生物生成文本，包括无法放进房间列表的生成，如 `OFFSCREEN`。实例的 `spawns` 保存解析出的配置及可定位的抽象节点，找不到对应地形节点时 `tile` 为空。`links` 按原生世界出口槽位排列，保留 `DISCONNECTED`、源端节点格、入口格和反向候选槽位。门连接指向同剧情另一侧的门房间，`next_room` 保留另一侧声明。检查 `status`，`outside_selection` 仅在筛选导出时出现。槽位对应使用地形节点顺序，回连候选可能有多个。

## 独立开发与验证

```python
from navigation_builder.dataset import Dataset, tiles

dataset = Dataset("runtime/navigation-builder/fixtures")
room = dataset.room("fixture/TEST/TUNNEL_AND_HAZARDS")
grid = tiles(room.terrain)  # dict[(x, y), Tile]
assert 11 in grid[12, 1].flags
```

新增测试房间时，编辑 [rooms.json](../tests/fixtures/navigation/rooms.json)。给图例增加字符到原生格编码的映射，在 `rooms` 里加入命名矩形，按从顶到底的顺序写等长行。可选 `water_level_tile`，默认 `-1`。重新生成，先跑 `check`，再用 ASCII 检查，然后为预期格、管道路径或尺寸补充断言。当前 fixture 覆盖连续地面、双向杆、间隙与高差、单向地板、窄通道、独立空间、内部快捷管道和特殊格。

`dataset.py` 管理格式、坐标和加载验证，`export.py` 负责安装源提取，`fixtures.py` 准备合成数据，`stats.py` 汇总数据覆盖率，`debug.py` 提供单房可视化。开发可直接使用导出的数据或合成 fixture。版本不兼容时提升 `schema_version`，同步调整加载器及 fixture。可以用 `rejected_rooms` 跟踪丢失或坏关卡。`world_room_instances` 是所选有效世界文件里进入导出范围的房间数，等于已导出与已拒绝之和。重复率为 `1 - unique_terrains / exported_room_instances`。`stats.directed_exit_pairs` 按地形中终止于房间出口节点的原始管口计算 `n*(n-1)`，其中包含剧情断开槽位对应的管口。`portals` 另外统计与有目标的剧情出口槽位匹配的玩家端点。原生管口角色按地形与剧情来源分类，端点间路径由 `reach` 单独求解。

## 限制和后续任务

- 守望者的社区预览无原生格点，排除在导出外。守望者原生数据的实际安装覆盖见全量报告。
- 设置模板继承、放置物激活脚本、天气和水位动态变化尚待解析。原始行及放置对象参数保留，常规区域过滤使用现有实现。
- 预烘焙节点代码和完整连接行已保留，另一个预烘焙 AI 地图行未纳入格式。边界交通节点的格坐标、预烘焙连接矩阵语义、NPC 与区域交通的运行时目的地、动态业力门和裂隙规则尚待解析。生物静态配置沿用 SlugGPS 的解析口径，游戏脚本、随机刷新状态和未映射节点需要独立核查。
- 游戏安装源按现有 SlugGPS 的基础、Downpour 及 mergedmods 优先级读取。导出会记录实际使用的文件。任意自定义 Mod 的补丁顺序和自定义区域尚未做兼容验收。

P1 到 P7 的命令、覆盖口径、模型限制和验收数据见 [离线复现记录](NAVIGATION_RUN.md)。使用 `geometry` 检查单房语义、`geometry-stats` 检查全量提取、`portals` 检查管口分类、`reach` 检查单房有向出口对、`compile` 生成版本化 SQLite 数据库、`lookup` 查询数据库中的房间结果。当前模型使用普通白猫配置，保留条件路径、静态隔离和未知三类诊断，以及带动作见证的可达路径。

全局规划器消费房间可达性结果和跨房间连接。房间分析层只依赖当前房间数据与显式条件。
