"""Reproducible ablation runner for the hybrid navigation model."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from navigation_builder.calibrated_batch import DEFAULT_ACTIONS_PATH
from navigation_builder.dataset import write_file, write_json
from navigation_builder.hybrid_solver import ABLATION_PRESETS, run_hybrid_batch

DEFAULT_PRESET_ORDER = (
    "baseline",
    "corridor_fix",
    "plus_chimney",
    "plus_wall_jump",
    "plus_ledge_grab",
    "full",
)


def run_ablation_suite(
    dataset_dir,
    output_dir,
    *,
    actions_path=DEFAULT_ACTIONS_PATH,
    workers=16,
    regions=(),
    presets=DEFAULT_PRESET_ORDER,
    resume=False,
    svg_dir=None,
):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    prev_total = None
    base_total = None

    for preset in presets:
        db_path = output_dir / f"{preset}.sqlite"
        report_path = output_dir / f"{preset}-report.json"
        use_svg = Path(svg_dir) if (svg_dir and preset == presets[-1]) else None
        report = run_hybrid_batch(
            dataset_dir,
            db_path,
            actions_path=actions_path,
            workers=workers,
            regions=regions,
            ablation=preset,
            resume=resume,
            report_path=report_path,
            svg_dir=use_svg,
            progress=True,
        )
        cum = report["cumulative_reachability"]
        total_pairs = report["counts"]["exported_slot_pairs"]
        pure = cum["pure_topology"]["pairs"]
        jump_cum = cum["topology_plus_jump"]["pairs"]
        throw_cum = cum["topology_plus_throw"]["pairs"]
        terr_total = report["counts"]["unique_terrains_selected"]
        terr_reach = report["unique_terrain_summary"]["terrains_with_reachable"]
        if base_total is None:
            base_total = throw_cum
        row = {
            "preset": preset,
            "elapsed_seconds": report["runtime"]["elapsed_seconds"],
            "rooms": report["counts"]["room_instances_selected"],
            "unique_terrains": terr_total,
            "terrains_with_reachable": terr_reach,
            "terrains_reachable_rate": round(terr_reach / terr_total, 4) if terr_total else 0.0,
            "exported_slot_pairs": total_pairs,
            "exit_attach_rate": report["counts"]["exit_attach_rate"],
            "entry_attach_rate": report["counts"]["entry_attach_rate"],
            "pure_topology_pairs": pure,
            "pure_topology_rate": cum["pure_topology"]["rate"],
            "plus_jump_pairs": jump_cum,
            "plus_jump_rate": cum["topology_plus_jump"]["rate"],
            "plus_throw_pairs": throw_cum,
            "plus_throw_rate": cum["topology_plus_throw"]["rate"],
            "marginal_delta_pairs": 0 if prev_total is None else throw_cum - prev_total,
            "total_delta_vs_baseline": throw_cum - base_total,
            "blocked_pairs": report["statuses"]["BLOCKED"],
            "unknown_pairs": report["statuses"]["UNKNOWN"],
            "audit_violations": report["validation_checks"]["path_audit"]["violation_count"],
            "vs_b08_false_positives": report["validation_checks"]["vs_b08_isolated_false_positives"],
            "su_a02_slot_1_to_0": report["validation_checks"]["su_a02_slot_1_to_0_hybrid_status"],
            "traversal_types": report["traversal_types"],
            "unknown_reasons": report["unknown_reasons"],
            "result_content_sha256": report["metadata"]["result_content_sha256"],
        }
        rows.append(row)
        prev_total = throw_cum
        print(
            f"[ABLATION {preset}] pure={pure} +jump={jump_cum} +throw={throw_cum} "
            f"(+{row['marginal_delta_pairs']} step / +{row['total_delta_vs_baseline']} vs base) | "
            f"terrains={terr_reach}/{terr_total} | audit_viol={row['audit_violations']} | "
            f"elapsed={row['elapsed_seconds']}s",
            flush=True,
        )

    lines = [
        "| Preset | Pure Topo | +Jump | +Throw (Total) | Step Delta | vs Base | Terrains Reachable | Unknown | Audit | Time |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| `{r['preset']}` | {r['pure_topology_pairs']} ({r['pure_topology_rate']:.2%}) | "
            f"{r['plus_jump_pairs']} ({r['plus_jump_rate']:.2%}) | "
            f"{r['plus_throw_pairs']} ({r['plus_throw_rate']:.2%}) | "
            f"+{r['marginal_delta_pairs']} | +{r['total_delta_vs_baseline']} | "
            f"{r['terrains_with_reachable']}/{r['unique_terrains']} ({r['terrains_reachable_rate']:.2%}) | "
            f"{r['unknown_pairs']} | {r['audit_violations']} | {r['elapsed_seconds']:.1f}s |"
        )
    summary = {"presets": rows}
    write_json(output_dir / "ablation_summary.json", summary, pretty=True)
    write_file(output_dir / "ablation_summary.md", ("\n".join(lines) + "\n").encode("utf-8"))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run progressive ablation experiments on the hybrid solver.")
    parser.add_argument("--dataset", type=Path, default=Path("runtime/navigation-builder/phase0"))
    parser.add_argument("--actions", type=Path, default=DEFAULT_ACTIONS_PATH)
    parser.add_argument("--output-dir", type=Path, default=Path("runtime/navigation-builder/hybrid-batch/ablations"))
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--region", action="append", default=[])
    parser.add_argument("--preset", action="append", choices=list(ABLATION_PRESETS), default=[])
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--svg-dir", type=Path)
    args = parser.parse_args(argv)
    presets = tuple(args.preset) if args.preset else DEFAULT_PRESET_ORDER
    run_ablation_suite(
        args.dataset,
        args.output_dir,
        actions_path=args.actions,
        workers=args.workers,
        regions=args.region,
        presets=presets,
        resume=args.resume,
        svg_dir=args.svg_dir,
    )


if __name__ == "__main__":
    sys.exit(main())
