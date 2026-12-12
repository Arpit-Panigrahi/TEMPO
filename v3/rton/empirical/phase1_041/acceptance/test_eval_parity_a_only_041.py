"""Independent semantic parity tests for Sibling A (evaluation.optimized_041) ONLY.

Does NOT import Sibling B (candidates.optimized_041), which remains BLOCKED without READY_041.json.
Uses frozen candidates_040 and direct world_bundle fixtures.
"""

from __future__ import annotations

import copy
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import (
    build_independent_empty_11v11_npz,
    build_independent_reachable_11v11_npz,
    build_independent_witness_11v11_npz,
    build_synthetic_world_bundle,
)
from v3.rton.empirical.phase1_041.acceptance.parity_041 import (
    assert_baseline_parity,
    assert_joint_parity,
)
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import (
    evaluate_matched,
    reconstruct_partial_results,
)
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import build_candidates as frozen_build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network as frozen_evaluate_network


def _load_norm_world_bundle(tmp_path: Path, builder_fn: Any, horizon_s: str) -> Dict[str, Any]:
    b = builder_fn(tmp_path / f"fx_{horizon_s.replace('/', '_')}", allowed_roots=(tmp_path,))
    be = SyntheticNpzIndexedBackend(b.index_path, allowed_roots=(tmp_path,))
    br = build_npz_prefix_handoff(
        be,
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    pref = unfreeze_to_json_dict(br["prefix_handoff"])
    raw_wb = build_worlds(pref, horizon_s=horizon_s)
    return translate_world_bundle_for_provenance_039(raw_wb, prefix=pref)["normalized_world_bundle"]


def _small_roster() -> Dict[str, str]:
    return {
        "home_01": "home",
        "home_02": "home",
        "home_03": "home",
        "away_01": "away",
    }


def _small_nominal_states() -> Dict[str, Dict[str, str]]:
    return {
        "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
        "home_02": {"x_m": "3/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
        "home_03": {"x_m": "6/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
        "away_01": {"x_m": "50/1", "y_m": "50/1", "vx_mps": "0/1", "vy_mps": "0/1"},
    }


@pytest.mark.parametrize("horizon_s", ["2/5", "1/1", "2/1"])
def test_eval_matched_full_3_horizons_parity(tmp_path: Path, horizon_s: str) -> None:
    """Exact dual-evaluator parity on independent 11v11 reachable fixture across all 3 horizons (max64)."""
    wb = _load_norm_world_bundle(tmp_path, build_independent_reachable_11v11_npz, horizon_s)
    cb = frozen_build_candidates(copy.deepcopy(wb), max_candidates=64)
    plans = copy.deepcopy(cb["plans"])
    worlds = copy.deepcopy(wb["worlds"])
    config = copy.deepcopy(wb["config"])

    if horizon_s == "2/5":
        assert all(len(p["passes"]) == 1 for p in plans)
    else:
        assert len(plans) == 64

    exp_joint = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
    exp_base = compare_production(
        copy.deepcopy(plans),
        copy.deepcopy(worlds),
        copy.deepcopy(config),
        max_pair_checks=config["max_pair_checks"],
        max_block_checks=1152,
    )
    act_res = evaluate_matched(
        copy.deepcopy(plans),
        copy.deepcopy(worlds),
        copy.deepcopy(config),
        max_pair_checks=config["max_pair_checks"],
        max_block_checks=1152,
    )
    assert_joint_parity(exp_joint, act_res["joint"])
    assert_baseline_parity(exp_base, act_res["baseline"])


def test_eval_matched_witness_closed_contact_and_block_partition(tmp_path: Path) -> None:
    """R10-C witness: joint_E='INVALID', relaxed_E='VALID', full block partition, d^2=1/4 contact."""
    wb = _load_norm_world_bundle(tmp_path, build_independent_witness_11v11_npz, "1/1")
    cb = frozen_build_candidates(copy.deepcopy(wb), max_candidates=64)
    plans = copy.deepcopy(cb["plans"])
    worlds = copy.deepcopy(wb["worlds"])
    config = copy.deepcopy(wb["config"])

    exp_joint = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
    exp_base = compare_production(
        copy.deepcopy(plans),
        copy.deepcopy(worlds),
        copy.deepcopy(config),
        max_pair_checks=config["max_pair_checks"],
        max_block_checks=1152,
    )
    act_res = evaluate_matched(
        copy.deepcopy(plans),
        copy.deepcopy(worlds),
        copy.deepcopy(config),
        max_pair_checks=config["max_pair_checks"],
        max_block_checks=1152,
    )
    assert_joint_parity(exp_joint, act_res["joint"])
    assert_baseline_parity(exp_base, act_res["baseline"])

    diffs = [
        pid
        for pid, row in act_res["baseline"]["plans"].items()
        if row["joint_E"] == "INVALID" and row["relaxed_E"] == "VALID"
    ]
    assert len(diffs) >= 1

    found_closed = False
    for prow in act_res["joint"]["plans"]:
        nom = prow["pairs"][0]
        for chk in nom.get("evidence", {}).get("checks", []):
            opp = chk.get("evidence", {}).get("opponents", {}).get("away_03")
            if opp and opp.get("distance_squared") == "1/4" and opp.get("contact") is True:
                found_closed = True
    assert found_closed is True


def test_eval_matched_empty_and_caps_and_monotonicity(tmp_path: Path) -> None:
    """Empty candidate set, matched pair/block caps, and world-set monotonicity exact parity."""
    wb_emp = _load_norm_world_bundle(tmp_path / "emp", build_independent_empty_11v11_npz, "1/1")
    exp_j0 = frozen_evaluate_network([], copy.deepcopy(wb_emp["worlds"]), copy.deepcopy(wb_emp["config"]))
    exp_b0 = compare_production([], copy.deepcopy(wb_emp["worlds"]), copy.deepcopy(wb_emp["config"]), max_pair_checks=576, max_block_checks=1152)
    act_0 = evaluate_matched([], copy.deepcopy(wb_emp["worlds"]), copy.deepcopy(wb_emp["config"]), max_pair_checks=576, max_block_checks=1152)
    assert_joint_parity(exp_j0, act_0["joint"])
    assert_baseline_parity(exp_b0, act_0["baseline"])

    wb = _load_norm_world_bundle(tmp_path / "wit", build_independent_witness_11v11_npz, "1/1")
    cb = frozen_build_candidates(wb, max_candidates=64)
    plans = cb["plans"]
    worlds = wb["worlds"]
    config = wb["config"]

    for mpc, mbc in [(1, 0), (1, 1), (5, 7), (10, 5), (len(plans) * 9, len(plans) * 9 * 2)]:
        cfg = {**config, "max_pair_checks": mpc}
        exp_j = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg))
        exp_b = compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=mpc, max_block_checks=mbc)
        act = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=mpc, max_block_checks=mbc)
        assert_joint_parity(exp_j, act["joint"])
        assert_baseline_parity(exp_b, act["baseline"])

    exp_bz = compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config), max_pair_checks=0, max_block_checks=0)
    act_z = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config), max_pair_checks=0, max_block_checks=0)
    assert_baseline_parity(exp_bz, act_z["baseline"])
    assert act_z["joint"]["pairs_checked"] == 0

    res_nom = evaluate_matched(copy.deepcopy(plans), [copy.deepcopy(worlds[0])], copy.deepcopy(config))
    res_full = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
    for p_nom, p_full in zip(res_nom["joint"]["plans"], res_full["joint"]["plans"]):
        if p_nom["E"] == "VALID":
            assert p_full["E"] == "VALID"
        if p_full["R"] == "VALID":
            assert p_nom["R"] == "VALID"
        if p_nom["R"] == "INVALID":
            assert p_full["R"] == "INVALID"


def test_eval_matched_malformed_fail_closed_and_callbacks() -> None:
    """Malformed inputs fail closed identically; corrupt worlds give UNKNOWN; emit & reconstruct_partial_results match."""
    wb = build_synthetic_world_bundle(
        anchor_key="synth_malformed|1|100",
        horizon_s="1/1",
        nominal_states=_small_nominal_states(),
        roster=_small_roster(),
    )
    cb = frozen_build_candidates(wb, max_candidates=8)
    plans = cb["plans"]
    worlds = wb["worlds"]
    config = wb["config"]

    with pytest.raises(ValueError):
        evaluate_matched(plans, worlds, {**config, "horizon": "0/1"})
    with pytest.raises(ValueError):
        evaluate_matched(plans, [], config)
    with pytest.raises(ValueError):
        evaluate_matched(plans, worlds, config, max_pair_checks=-1)
    with pytest.raises(ValueError):
        evaluate_matched(plans, worlds, config, max_block_checks=-1)
    with pytest.raises(TypeError):
        evaluate_matched(plans, worlds, config, checkpoint="bad")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        evaluate_matched(plans, worlds, config, emit="bad")  # type: ignore[arg-type]

    corrupt_worlds = copy.deepcopy(worlds)
    corrupt_worlds[2]["complete"] = False
    corrupt_worlds[3]["player_paths"]["away_01"][0][1] = "not_a_rational"
    corrupt_worlds[4]["id"] = ""

    exp_j = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(corrupt_worlds), copy.deepcopy(config))
    exp_b = compare_production(copy.deepcopy(plans), copy.deepcopy(corrupt_worlds), copy.deepcopy(config), max_pair_checks=config["max_pair_checks"], max_block_checks=512)
    events: List[Dict[str, Any]] = []
    act = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(corrupt_worlds), copy.deepcopy(config), max_pair_checks=config["max_pair_checks"], max_block_checks=512, emit=events.append)
    assert_joint_parity(exp_j, act["joint"])
    assert_baseline_parity(exp_b, act["baseline"])

    # Truncated event stream -> partial reconstruction marks unfinished pairs UNKNOWN
    partial = reconstruct_partial_results(events[:6], plans, corrupt_worlds, config)
    assert partial["incomplete"] is True
    assert partial["completed_pairs"] < partial["total_pairs"]
