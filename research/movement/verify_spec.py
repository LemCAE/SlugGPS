"""Self-contained verification script for research/movement artifacts.

Run from repository root without third-party dependencies:
    python -S -m research.movement.verify_spec
"""

import json
from pathlib import Path

from .export_trajectories import OUT_DIR, build_all_artifacts

REQUIRED_MASK_KEYS = {
    "must_be_non_solid_tiles",
    "oneway_floor_sensitive_tiles",
    "hazard_exposure_tiles",
    "tangent_contact_tiles",
    "clearance_padded_tiles",
}


def verify() -> None:
    bundle = build_all_artifacts()
    summary_path = OUT_DIR / "summary.json"
    assert summary_path.exists(), f"Missing {summary_path}"
    committed_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    expected_summary = json.loads(json.dumps(bundle["summary"]))
    assert committed_summary == expected_summary, "summary.json is out of sync with export_trajectories.py"

    for case_id, expected_payload in bundle["records"].items():
        case_path = OUT_DIR / f"{case_id}.json"
        assert case_path.exists(), f"Missing {case_path}"
        committed = json.loads(case_path.read_text(encoding="utf-8"))
        expected_json = json.loads(json.dumps(expected_payload))
        assert committed == expected_json, f"{case_id}.json differs from deterministic simulation"

        frames = committed["frames"]
        controls = committed["control_sequence"]
        ep = committed["candidate_endpoint"]

        # 1. Tick 0 and contiguous sequence
        assert frames, f"{case_id}: empty frames"
        assert frames[0]["tick"] == 0, f"{case_id}: missing tick 0"
        assert [f["tick"] for f in frames] == list(range(len(frames))), f"{case_id}: non-contiguous ticks"
        assert len(controls) == len(frames), f"{case_id}: control_sequence length mismatch"
        assert ep["end_tick"] == frames[-1]["tick"], f"{case_id}: endpoint end_tick mismatch"
        assert ep["template_id"] == case_id
        assert ep["profile_id"] == committed["profile_id"]

        # 2. All declared mask categories present
        masks = ep["swept_masks"]
        assert REQUIRED_MASK_KEYS.issubset(masks.keys()), f"{case_id}: missing mask keys"

        solid_clear = {tuple(t) for t in masks["must_be_non_solid_tiles"]}
        tangent = {tuple(t) for t in masks["tangent_contact_tiles"]}
        hazard = {tuple(t) for t in masks["hazard_exposure_tiles"]}
        padded = {tuple(t) for t in masks["clearance_padded_tiles"]}

        # 3. Tangent contacts must NOT appear in must_be_non_solid_tiles or clearance_padded_tiles
        assert not (solid_clear & tangent), f"{case_id}: tangent contact flagged as solid penetration: {solid_clear & tangent}"
        assert not (padded & tangent), f"{case_id}: tangent contact flagged in clearance padding: {padded & tangent}"
        assert solid_clear.issubset(hazard), f"{case_id}: hazard_exposure_tiles must cover solid_clear"

        # 4. Flat-floor cases must classify supporting floor (0, -1) as tangent contact, not penetration
        if committed["environment"]["kind"] == "flat_floor":
            assert (0, -1) in tangent, f"{case_id}: expected supporting floor (0,-1) in tangent_contact_tiles"
            assert not any(t[1] < 0 for t in solid_clear), f"{case_id}: flat_floor must not flag floor ty<0 in must_be_non_solid_tiles"

    print(f"Verified {len(bundle['records'])} trajectory files, summary.json, tick-0 alignment, and all mask invariants.")


if __name__ == "__main__":
    verify()
