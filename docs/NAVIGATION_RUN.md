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
