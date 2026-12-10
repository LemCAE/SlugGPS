"""Export deterministic per-tick movement trajectories and swept masks for study verification.

Run from repository root (no third-party dependencies required):
    python -I -S -m research.movement.export_trajectories
"""

from pathlib import Path
import json

from .profiles import PROFILES
from .sim import (
    ChimneyEnv,
    FlatFloorEnv,
    StepDropEnv,
    simulate_action,
    solve_fall_thresholds,
    solve_steady_speeds,
)

OUT_DIR = Path(__file__).resolve().parent / "trajectories"

CASES = [
    ("stand_tap_white", "white", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=False, hold_x=0)),
    ("stand_hold_white", "white", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=0)),
    ("stand_run_jump_white", "white", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=1, init_run=True)),
    ("stand_run_jump_red", "red", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=1, init_run=True)),
    ("stand_run_jump_rivulet", "rivulet", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=1, init_run=True)),
    ("stand_run_jump_malnourished", "malnourished", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=1, init_run=True)),
    ("stand_run_jump_slugpup", "slugpup", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=1, init_run=True)),
    ("crouch_jump_up_white", "white", FlatFloorEnv(), dict(action_kind="crouch_jump", hold_jump=True, hold_x=0, pounce=False)),
    ("crouch_jump_fwd_white", "white", FlatFloorEnv(), dict(action_kind="crouch_jump", hold_jump=True, hold_x=1, pounce=False)),
    ("pounce_white", "white", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True)),
    ("pounce_rivulet", "rivulet", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True)),
    ("pounce_slugpup", "slugpup", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True)),
    ("pounce_pain_cc", "sofanthiel_cc_pain", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True)),
    ("pounce_upright_white", "white", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True, upright_after=True)),
    ("pounce_1throw_white", "white", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True, throw_boost=1)),
    ("pounce_2throw_white", "white", FlatFloorEnv(), dict(action_kind="pounce", hold_jump=True, hold_x=1, pounce=True, throw_boost=2)),
    ("stand_run_1throw_white", "white", FlatFloorEnv(), dict(action_kind="stand_jump", hold_jump=True, hold_x=1, init_run=True, throw_boost=1)),
    ("pounce_drop3t_white", "white", StepDropEnv(ledge_end_x=20.0, drop_floor_y=-60.0), dict(action_kind="pounce", start_x=3.0, hold_jump=True, hold_x=1, pounce=True)),
    ("pounce_drop3t_1throw_white", "white", StepDropEnv(ledge_end_x=20.0, drop_floor_y=-60.0), dict(action_kind="pounce", start_x=3.0, hold_jump=True, hold_x=1, pounce=True, throw_boost=1)),
    ("pounce_drop3t_2throw_white", "white", StepDropEnv(ledge_end_x=20.0, drop_floor_y=-60.0), dict(action_kind="pounce", start_x=3.0, hold_jump=True, hold_x=1, pounce=True, throw_boost=2)),
    ("wall_jump_chimney_2t_white", "white", ChimneyEnv(right_wall_x=40.0), dict(action_kind="wall_jump", hold_jump=True)),
    ("wall_jump_chimney_3t_white", "white", ChimneyEnv(right_wall_x=60.0), dict(action_kind="wall_jump", hold_jump=True)),
    ("wall_jump_chimney_4t_white", "white", ChimneyEnv(right_wall_x=80.0), dict(action_kind="wall_jump", hold_jump=True)),
    ("wall_jump_chimney_5t_white", "white", ChimneyEnv(right_wall_x=100.0), dict(action_kind="wall_jump", hold_jump=True)),
    ("wall_jump_chimney_5t_rivulet", "rivulet", ChimneyEnv(right_wall_x=100.0), dict(action_kind="wall_jump", hold_jump=True)),
    ("wall_jump_chimney_8t_rivulet", "rivulet", ChimneyEnv(right_wall_x=160.0), dict(action_kind="wall_jump", hold_jump=True)),
    ("wall_jump_single_holdback_white", "white", ChimneyEnv(right_wall_x=1000.0, allow_right_wall=False), dict(action_kind="wall_jump", hold_jump=True, hold_back_after_stun=True)),
]


def build_all_artifacts() -> dict:
    records = {}
    summary_cases = []
    for case_id, profile_id, env, kwargs in CASES:
        result = simulate_action(
            template_id=case_id,
            profile=PROFILES[profile_id],
            env=env,
            clearance_pad=0.25,
            **kwargs,
        )
        records[case_id] = result
        ep = result["candidate_endpoint"]
        masks = ep["swept_masks"]
        summary_cases.append(
            {
                "template_id": case_id,
                "profile_id": profile_id,
                "environment": env.name,
                "end_tick": ep["end_tick"],
                "termination_type": ep["termination_type"],
                "end_pose": ep["end_pose"],
                "end_tile": [ep["end_tx"], ep["end_ty"]],
                "peak_foot_clr_u": ep["peak_foot_clr_u"],
                "peak_head_clr_u": ep["peak_head_clr_u"],
                "peak_head_center_u": ep["peak_head_center_u"],
                "cm_dx_u": ep["cm_dx_u"],
                "cm_dx_tiles": ep["cm_dx_tiles"],
                "cm_dy_u": ep["cm_dy_u"],
                "cm_dy_tiles": ep["cm_dy_tiles"],
                "impact_speed_u": ep["impact_speed_u"],
                "stun_risk": ep["stun_risk"],
                "lethal": ep["lethal"],
                "mask_counts": {
                    "must_be_non_solid_tiles": len(masks["must_be_non_solid_tiles"]),
                    "oneway_floor_sensitive_tiles": len(masks["oneway_floor_sensitive_tiles"]),
                    "hazard_exposure_tiles": len(masks["hazard_exposure_tiles"]),
                    "tangent_contact_tiles": len(masks["tangent_contact_tiles"]),
                    "clearance_padded_tiles": len(masks["clearance_padded_tiles"]),
                },
                "file": f"{case_id}.json",
            }
        )

    summary = {
        "model_tier": "two_chunk_discrete_idealized_sim",
        "datum": "local_floor_top_y0 (floor tile at ty=-1 spanning [-20,0), start tile ty=0 spanning [0,20))",
        "steady_speeds": {pid: solve_steady_speeds(p) for pid, p in PROFILES.items()},
        "fall_thresholds": {
            "white": solve_fall_thresholds(PROFILES["white"]),
            "gourmand": solve_fall_thresholds(PROFILES["gourmand"]),
        },
        "cases": summary_cases,
    }
    return {"summary": summary, "records": records}


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bundle = build_all_artifacts()
    for case_id, payload in bundle["records"].items():
        (OUT_DIR / f"{case_id}.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    (OUT_DIR / "summary.json").write_text(
        json.dumps(bundle["summary"], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Exported {len(bundle['records'])} trajectories + summary.json to {OUT_DIR}")
    for c in bundle["summary"]["cases"]:
        print(
            f"{c['template_id']:32s} | t={c['end_tick']:2d} | "
            f"foot={c['peak_foot_clr_u']:5.1f}u | head={c['peak_head_clr_u']:5.1f}u (c={c['peak_head_center_u']:5.1f}u) | "
            f"dx={c['cm_dx_u']:6.1f}u ({c['cm_dx_tiles']:5.2f}t) | dy={c['cm_dy_u']:+6.1f}u ({c['cm_dy_tiles']:+5.2f}t)"
        )


if __name__ == "__main__":
    main()
