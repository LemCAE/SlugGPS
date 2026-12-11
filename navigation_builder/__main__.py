import argparse
import json
from pathlib import Path
import sys
from sqlite3 import Error as SQLiteError

from .compiler import compile_database, lookup_database
from .dataset import Dataset, json_bytes, write_file, write_json
from .debug import ascii_room, svg_room
from .fixtures import build_fixtures
from .envelope import envelope_payload
from .geometry import environment, extract, geometry_report, geometry_svg
from .motion import motion_library
from .portals import audit_dataset, audit_room
from .reachability import Query, analyze_room
from .stats import summarize

DEFAULT_DATA = Path("runtime/navigation-builder/full")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Prepare and inspect offline SlugGPS navigation data")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="extract installed world, terrain and settings data")
    export.add_argument("--game", type=Path)
    export.add_argument("--output", type=Path, default=DEFAULT_DATA)
    export.add_argument("--room", action="append", default=[], help="export only this room name; repeatable")
    fixtures = commands.add_parser("fixtures", help="compile synthetic fixture grids")
    fixtures.add_argument("source", type=Path)
    fixtures.add_argument("output", type=Path)
    for name, help_text in (
        ("check", "verify dataset hashes, references and terrain structure"),
        ("geometry-stats", "report semantic features and anomalies across the dataset"),
        ("geometry", "inspect semantic geometry and instance environment"),
        ("stats", "summarize coverage and tile distributions"),
        ("show", "inspect a room using JSON, ASCII or SVG"),
    ):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("dataset", type=Path)
        if name in ("show", "geometry"):
            cmd.add_argument("room", help="room key: MAP_ID/REGION/ROOM")
            cmd.add_argument("--format", choices=("json", "ascii", "svg") if name == "show" else ("json", "svg"), default="json")
        if name != "check":
            cmd.add_argument("--output", type=Path)
    portals = commands.add_parser("portals", help="classify raw shortcut mouths using room and campaign evidence")
    portals.add_argument("dataset", type=Path)
    portals.add_argument("room", nargs="?", help="inspect one instance, or audit all instances when omitted")
    portals.add_argument("--output", type=Path)
    motions = commands.add_parser("motions", help="generate the reference movement library")
    motions.add_argument("--output", type=Path)
    commands.add_parser("envelope", help="inspect reference landing candidates").add_argument("--output", type=Path)
    reach = commands.add_parser("reach", help="analyze ordered exit pairs in one room")
    reach.add_argument("dataset", type=Path)
    reach.add_argument("room")
    reach.add_argument("--throw-budget", type=int, choices=range(3), default=0)
    reach.add_argument("--allow-hazard", action="store_true")
    reach.add_argument("--output", type=Path)
    calibration = commands.add_parser("calibrate", help="run bounded offline movement calibration")
    calibration.add_argument("dataset", type=Path)
    calibration.add_argument("observations", type=Path)
    calibration.add_argument("--output", type=Path, default=Path("runtime/navigation-builder/calibration/trial.json"))
    compile_cmd = commands.add_parser("compile", help="build a versioned room reachability database")
    compile_cmd.add_argument("dataset", type=Path)
    compile_cmd.add_argument("output", type=Path)
    compile_cmd.add_argument("--report", type=Path)
    compile_cmd.add_argument("--room", action="append", default=[], help="restrict to exact instance key; repeatable")
    compile_cmd.add_argument("--throw-budget", type=int, choices=range(3), default=0)
    compile_cmd.add_argument("--allow-hazard", action="store_true")
    compile_cmd.add_argument("--code-revision")
    batch_cmd = commands.add_parser("batch", help="run parallel calibrated reachability batch analysis")
    batch_cmd.add_argument("dataset", type=Path)
    batch_cmd.add_argument("output", type=Path)
    batch_cmd.add_argument("--actions", type=Path, default=Path("runtime/navigation-builder/calibration/actions.json"))
    batch_cmd.add_argument("--workers", type=int, default=8)
    batch_cmd.add_argument("--region", action="append", default=[])
    batch_cmd.add_argument("--map", action="append", default=[])
    batch_cmd.add_argument("--room", action="append", default=[])
    batch_cmd.add_argument("--allow-hazard", action="store_true")
    batch_cmd.add_argument("--resume", action="store_true")
    batch_cmd.add_argument("--slow-seconds", type=float, default=5.0)
    batch_cmd.add_argument("--report", type=Path)
    batch_cmd.add_argument("--code-revision")
    batch_cmd.add_argument("--quiet", action="store_true")
    hybrid_cmd = commands.add_parser("hybrid", help="run topology + breakpoint hybrid navigation batch")
    hybrid_cmd.add_argument("dataset", type=Path)
    hybrid_cmd.add_argument("output", type=Path)
    hybrid_cmd.add_argument("--actions", type=Path, default=Path("runtime/navigation-builder/calibration/actions.json"))
    hybrid_cmd.add_argument("--workers", type=int, default=8)
    hybrid_cmd.add_argument("--region", action="append", default=[])
    hybrid_cmd.add_argument("--map", action="append", default=[])
    hybrid_cmd.add_argument("--room", action="append", default=[])
    hybrid_cmd.add_argument("--allow-hazard", action="store_true")
    hybrid_cmd.add_argument(
        "--ablation",
        choices=("baseline", "corridor_fix", "plus_chimney", "plus_wall_jump", "plus_ledge_grab", "full"),
        default="full",
        help="select hybrid rule preset for ablation evaluation",
    )
    hybrid_cmd.add_argument("--resume", action="store_true")
    hybrid_cmd.add_argument("--slow-seconds", type=float, default=5.0)
    hybrid_cmd.add_argument("--report", type=Path)
    hybrid_cmd.add_argument("--svg-dir", type=Path)
    hybrid_cmd.add_argument("--code-revision")
    hybrid_cmd.add_argument("--quiet", action="store_true")
    lookup = commands.add_parser("lookup", help="read a room from a compiled database")
    lookup.add_argument("database", type=Path)
    lookup.add_argument("room")
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            from tools.discovery import locate_game
            from .export import export_game

            game = locate_game(args.game)
            if not game:
                raise ValueError("Rain World not found. Specify its installation using --game.")
            export_game(game, args.output, {name.upper() for name in args.room})
            report = summarize(Dataset(args.output))
            write_json(args.output / "report.json", report, pretty=True)
            print(f'{report["exported_room_instances"]} room instances, {report["unique_terrains"]} unique terrains, '
                  f'{len(report["rejected_rooms"])} rejected. Report: {args.output / "report.json"}')
            if not report["exported_room_instances"]:
                return 1
        elif args.command in ("motions", "envelope"):
            if args.command == "motions":
                library = motion_library()
                payload = {**library.payload(), "motion_sha256": library.digest}
            else:
                payload = envelope_payload()
            data = json_bytes(payload) + b"\n"
            if args.output:
                write_file(args.output, data)
            else:
                print(data.decode("utf-8"), end="")
        elif args.command == "lookup":
            print(json_bytes(lookup_database(args.database, args.room)).decode("utf-8"))
        elif args.command == "fixtures":
            build_fixtures(args.source, args.output)
        else:
            dataset = Dataset(args.dataset)
            if args.command == "check":
                dataset.check()
                print(f"Checked {len(dataset.rooms)} room instances.")
            elif args.command == "portals":
                if args.room:
                    room = dataset.room(args.room)
                    report = audit_room(room, extract(room.terrain), dataset.rooms)
                else:
                    report = audit_dataset(dataset)
                if args.output:
                    write_json(args.output, report, pretty=True)
                else:
                    print(json_bytes(report).decode("utf-8"))
            elif args.command == "compile":
                if args.report and args.report.resolve() == args.output.resolve():
                    raise ValueError("Database and report paths must differ")
                query = Query(args.throw_budget, args.allow_hazard)
                result = compile_database(dataset, args.output, query, keys=args.room,
                                          code_revision=args.code_revision)
                if args.report:
                    write_json(args.report, result, pretty=True)
                else:
                    print(json_bytes(result).decode("utf-8"))
            elif args.command == "batch":
                from .calibrated_batch import run_batch

                if args.report and args.report.resolve() == args.output.resolve():
                    raise ValueError("Database and report paths must differ")
                result = run_batch(
                    args.dataset,
                    args.output,
                    actions_path=args.actions,
                    workers=args.workers,
                    regions=args.region,
                    maps=args.map,
                    keys=args.room,
                    allow_hazard=args.allow_hazard,
                    ablation=args.ablation,
                    resume=args.resume,
                    slow_seconds=args.slow_seconds,
                    report_path=args.report,
                    code_revision=args.code_revision,
                    progress=not args.quiet,
                )
                print(json_bytes({
                    "output": str(args.output),
                    "result_content_sha256": result["metadata"]["result_content_sha256"],
                    "rooms": result["counts"]["room_instances_selected"],
                    "terrains": result["counts"]["unique_terrains_selected"],
                    "exported_slot_pairs": result["counts"]["exported_slot_pairs"],
                    "statuses": result["statuses"],
                    "calibrated_classifications": result["calibrated_classifications"],
                    "elapsed_seconds": result["runtime"]["elapsed_seconds"],
                }).decode("utf-8"))
            elif args.command == "hybrid":
                from .hybrid_solver import run_hybrid_batch

                if args.report and args.report.resolve() == args.output.resolve():
                    raise ValueError("Database and report paths must differ")
                result = run_hybrid_batch(
                    args.dataset,
                    args.output,
                    actions_path=args.actions,
                    workers=args.workers,
                    regions=args.region,
                    maps=args.map,
                    keys=args.room,
                    allow_hazard=args.allow_hazard,
                    ablation=args.ablation,
                    resume=args.resume,
                    slow_seconds=args.slow_seconds,
                    report_path=args.report,
                    svg_dir=args.svg_dir,
                    code_revision=args.code_revision,
                    progress=not args.quiet,
                )
                print(json_bytes({
                    "output": str(args.output),
                    "result_content_sha256": result["metadata"]["result_content_sha256"],
                    "rooms": result["counts"]["room_instances_selected"],
                    "terrains": result["counts"]["unique_terrains_selected"],
                    "exported_slot_pairs": result["counts"]["exported_slot_pairs"],
                    "exit_attach_rate": result["counts"]["exit_attach_rate"],
                    "entry_attach_rate": result["counts"]["entry_attach_rate"],
                    "statuses": result["statuses"],
                    "hybrid_tiers": result["hybrid_tiers"],
                    "elapsed_seconds": result["runtime"]["elapsed_seconds"],
                }).decode("utf-8"))
            elif args.command == "calibrate":
                from tools.movement_calibration import local_output
                from .calibration import run_trial

                observations = json.loads(args.observations.read_text(encoding="utf-8"))
                write_json(local_output(args.output), run_trial(dataset, observations), pretty=True)
                print(args.output)
            elif args.command == "reach":
                result = analyze_room(dataset.room(args.room), Query(args.throw_budget, args.allow_hazard))
                if args.output:
                    write_json(args.output, result, pretty=True)
                else:
                    print(json_bytes(result).decode("utf-8"))
            else:
                if args.command in ("stats", "geometry-stats"):
                    report = (summarize(dataset) if args.command == "stats"
                              else geometry_report(dataset))
                    if args.output:
                        write_json(args.output, report, pretty=True)
                        return
                    data = json_bytes(report) + b"\n"
                else:
                    room = dataset.room(args.room)
                    if args.command == "show" and args.format == "json":
                        data = json_bytes(vars(room)) + b"\n"
                    else:
                        geometry = extract(room.terrain)
                        report = audit_room(room, geometry, dataset.rooms)
                        mouths = report["shortcuts"]
                        if args.command == "geometry":
                            data = (geometry_svg(room, geometry, mouths).encode() if args.format == "svg" else
                                    json_bytes({**geometry.payload(), "instance": room.instance,
                                                "environment": environment(room), "portal_audit": report}) + b"\n")
                        else:
                            data = (ascii_room(room, mouths) + "\n" if args.format == "ascii" else
                                    svg_room(room, mouths)).encode()
                if args.output:
                    write_file(args.output, data)
                else:
                    print(data.decode("utf-8"), end="")
    except (OSError, EOFError, KeyError, SQLiteError, TypeError, ValueError) as exc:
        parser.exit(1, f"navigation_builder: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
