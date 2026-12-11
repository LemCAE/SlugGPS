# 本地动作录包（实机校准）

范围：Rain World v1.11.8，单人白猫剧情；不在 Rain Meadow 联机房间、暂停或加载中采样。不会注入动作、修改存档、上传记录或改变现有 UDP 数据。安装本版插件后默认关闭。

1. 手动到要测的房间附近。用 PowerShell 在仓库根目录执行 `powershell -ExecutionPolicy Bypass -File scripts/movement_capture.ps1 -Action Arm`。
2. 人手走一小段（初次可走、跳并进一个管口）。记录由下一次有效玩家更新开始；一个标记只录一段，至多 1800 个采到的玩家更新（通常约 45 秒），标记 15 分钟过期。不要把计数当作跨管/暂停仍连续的全局游戏时间。
3. 执行同一命令并把 `Arm` 换成 `Stop`，等一秒写完。用 `Status` 找最新文件。数据只保存在 `%LOCALAPPDATA%\SlugGPS\movement` 下；以本机路径分享时只选所需那份 JSONL。
4. `python -m tools.movement_capture <文件>` 可离线查看动作样本数、换房和进出管事件。缺 `end` 表示记录未确认正常结束，不应误认为完整。

记录 `tick` 是 `Player.Update` 后有效样本的序号，每条记录包含实际游戏输入（不是物理按键）、两个体块的位置和速度。进出管和换房由玩家更新及游戏外层更新观察，记录关联最近样本；不保证记录每个管内物理步，管口坐标仅在原生对象仍提供时才可信。对照模型时以实际观测输入和初始状态为准，能复现一条实机轨迹也不能证明某房间的其他路径可达。

0.2.2 起分别记 throw_button（游戏过滤前的映射输入）、throw_item（游戏处理输入）、throw_occurred 与 thrown_type（游戏实际使物品进入投掷状态）。旧包只有 throw_item：为 false 不能排除实际投掷。
