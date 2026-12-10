# SlugGPS Phase 0 离线导航快照

快照 `phase0-rw1.11.8-s1-1844f0dd` 来自本机 Steam 版 Rain World v1.11.8 的已有全量导出，使用 Navigation Builder 数据格式 v1。导出按 SlugGPS 的原版、Downpour 和 mergedmods 资源优先级读取。实际来源的 StreamingAssets 相对路径和文件 SHA-256 位于 `dataset.json.gz` 的 `sources` 字段。

覆盖原版和 Downpour 的 14 个剧情版别、268 条剧情区域记录、19,403 个房间实例和 1,631 份唯一地形。本机缺少守望者原生房间。快照保留原导出的 8 个 atlas 尺寸冲突、158 个未定位生物刷新节点及其余诊断。完整覆盖和异常清单在 `report.json`。版本、哈希及诊断摘要在 `manifest.json`。

ZIP 根目录内含原样封装的 `dataset.json.gz`、`terrain/*.json.gz` 和 `report.json`，以及本说明和快照清单。ZIP 外的同名 `.sha256` 文件校验传输文件，`manifest.json` 的 `dataset_sha256` 固定数据内容版本。

## 加载

使用 Python 3.11+，从含 Navigation Builder 源码的 SlugGPS 仓库根目录运行。将第一条命令中的路径指向收到的 ZIP 文件。

```powershell
$slugGpsSnapshot = 'datasets/navigation/phase0-rw1.11.8-s1-1844f0dd'
python -m zipfile -e "$slugGpsSnapshot/sluggps-navigation-phase0-rw1.11.8-s1-1844f0dd.zip" "$slugGpsSnapshot/unpacked"
python -S -m navigation_builder check "$slugGpsSnapshot/unpacked"
python -S -m navigation_builder show "$slugGpsSnapshot/unpacked" white/SB/SB_H02 --format ascii
```

`navigation_builder.dataset.Dataset` 接受解包后的目录，`Dataset.rooms` 枚举剧情实例，`Dataset.room(key)` 加载单房，`Dataset.terrain(digest)` 按内容哈希加载地形。使用标准库即可读取，不需要游戏安装目录、Mod 或服务。详细格式、合成测试和全量实验约定见仓库的 `docs/NAVIGATION_BUILDER.md`。

快照 ZIP 与报告是本地交付件。复制 ZIP 即可携带数据、来源说明和报告，传输时可附带同名 SHA-256 校验文件。
