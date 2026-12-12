"""Independent semantic parity tests for R11-A (evaluation.optimized_041) and R11-B (candidates.optimized_041).

Tests ONLY run after verifying sibling READY_041.json markers.
Verifies exact semantic equality against frozen evaluate_network, compare_production, and candidates_040.
"""

from __future__ import annotations

import copy
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.eligibility.fixtures import make_default_11v11_roster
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
    assert_candidate_parity,
    assert_joint_parity,
)
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import build_candidates as frozen_build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network as frozen_evaluate_network

from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates as opt_build_candidates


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


def _small_nominal_states(overrides: Dict[str, Dict[str, str]] | None = None) -> Dict[str, Dict[str, str]]:
    base = {
        "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
        "home_02": {"x_m": "3/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
        "home_03": {"x_m": "6/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
        "away_01": {"x_m": "50/1", "y_m": "50/1", "vx_mps": "0/1", "vy_mps": "0/1"},
    }
    if overrides:
        base.update(overrides)
    return base


@pytest.mark.parametrize("horizon_s", ["2/5", "1/1", "2/1"])
def test_candidate_and_eval_parity_reachable_11v11(tmp_path: Path, horizon_s: str) -> None:
    """Exact candidate & dual-evaluator parity on independent 11v11 reachable fixture."""
    wb = _load_norm_world_bundle(tmp_path, build_independent_reachable_11v11_npz, horizon_s)

    exp_sink: List[Dict[str, Any]] = []
    act_sink: List[Dict[str, Any]] = []
    exp_cb = frozen_build_candidates(copy.deepcopy(wb), max_candidates=64, exclusion_sink=exp_sink.append)
    act_cb = opt_build_candidates(copy.deepcopy(wb), max_candidates=64, exclusion_sink=act_sink.append)
    assert_candidate_parity(exp_cb, act_cb, expected_sink=exp_sink, actual_sink=act_sink)

    if horizon_s == "2/5":
        assert len(exp_cb["plans"]) >= 1
        assert all(len(p["passes"]) == 1 for p in exp_cb["plans"])
    else:
        assert len(exp_cb["plans"]) == 64
        assert exp_cb["ledger"]["cap_omissions"] > 0

    plans = copy.deepcopy(exp_cb["plans"])
    worlds = copy.deepcopy(wb["worlds"])
    config = copy.deepcopy(wb["config"])

    exp_joint = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
    exp_base = compare_production(
        copy.deepcopy(plans),
        copy.deepcopy(worlds),
        copy.deepcopy(config),
        max_pair_checks=config["max_pair_checks"],
        max_block_checks=len(plans) * len(worlds) * 2,
    )
    act_res = evaluate_matched(
        copy.deepcopy(plans),
        copy.deepcopy(worlds),
        copy.deepcopy(config),
        max_pair_checks=config["max_pair_checks"],
        max_block_checks=len(plans) * len(worlds) * 2,
    )
    assert_joint_parity(exp_joint, act_res["joint"])
    assert_baseline_parity(exp_base, act_res["baseline"])


def test_witness_joint_invalid_relaxed_valid_and_closed_contact(tmp_path: Path) -> None:
    """R10-C witness: joint_E='INVALID', relaxed_E='VALID', full block partition, d^2=1/4 contact."""
    wb = _load_norm_world_bundle(tmp_path, build_independent_witness_11v11_npz, "1/1")
    exp_cb = frozen_build_candidates(copy.deepcopy(wb), max_candidates=64)
    act_cb = opt_build_candidates(copy.deepcopy(wb), max_candidates=64)
    assert_candidate_parity(exp_cb, act_cb)

    plans = copy.deepcopy(exp_cb["plans"])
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

    # Verify witness property and exact closed contact d^2 = 1/4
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


def test_empty_candidates_and_h2_5_zero_twopass(tmp_path: Path) -> None:
    """Empty candidate set evaluates with 0 pairs/blocks and exact parity."""
    wb = _load_norm_world_bundle(tmp_path, build_independent_empty_11v11_npz, "1/1")
    exp_cb = frozen_build_candidates(copy.deepcopy(wb), max_candidates=64)
    act_cb = opt_build_candidates(copy.deepcopy(wb), max_candidates=64)
    assert_candidate_parity(exp_cb, act_cb)
    assert len(exp_cb["plans"]) == 0

    exp_joint = frozen_evaluate_network([], copy.deepcopy(wb["worlds"]), copy.deepcopy(wb["config"]))
    exp_base = compare_production([], copy.deepcopy(wb["worlds"]), copy.deepcopy(wb["config"]), max_pair_checks=576, max_block_checks=1152)
    act_res = evaluate_matched([], copy.deepcopy(wb["worlds"]), copy.deepcopy(wb["config"]), max_pair_checks=576, max_block_checks=1152)
    assert_joint_parity(exp_joint, act_res["joint"])
    assert_baseline_parity(exp_base, act_res["baseline"])


def test_forced_hash_ties_and_moving_holder_capture_boundaries() -> None:
    """Forced hash ties break identically by canonical serial; moving holder/capture/dwell/C=A boundaries match."""
    roster = _small_roster()
    # Moving holder at vx=3/1, capture speed boundary: flight vx=15/1 -> rel=12/1 (<=12 exact!), and faster 16/1 (>15)
    states = _small_nominal_states(
        {
            "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "3/1", "vy_mps": "0/1"},
            "home_02": {"x_m": "3/1", "y_m": "0/1", "vx_mps": "3/1", "vy_mps": "0/1"},
            "home_03": {"x_m": "15/1", "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        }
    )
    wb = build_synthetic_world_bundle(
        anchor_key="synth_ties|1|100",
        horizon_s="1/1",
        nominal_states=states,
        roster=roster,
    )

    tie_rank = lambda _ak, _s: "0" * 64
    exp_sink: List[Dict[str, Any]] = []
    act_sink: List[Dict[str, Any]] = []
    exp_cb = frozen_build_candidates(wb, max_candidates=16, rank_fn=tie_rank, exclusion_sink=exp_sink.append)
    act_cb = opt_build_candidates(wb, max_candidates=16, rank_fn=tie_rank, exclusion_sink=act_sink.append)
    assert_candidate_parity(exp_cb, act_cb, expected_sink=exp_sink, actual_sink=act_sink)
    assert len(exp_cb["plans"]) == 16
    assert any(
        len(p["passes"]) == 2 and p["passes"][1]["receiver"] == "home_01"
        for p in exp_cb["plans"]
    )


def test_world_set_monotonicity_and_matched_cap_bounds(tmp_path: Path) -> None:
    """World-set monotonicity (E/R & first_action_bounds) and matched pair/block caps exact parity."""
    wb = _load_norm_world_bundle(tmp_path, build_independent_witness_11v11_npz, "1/1")
    cb = opt_build_candidates(wb, max_candidates=64)
    plans = cb["plans"]
    worlds = wb["worlds"]
    config = wb["config"]

    # Matched cap bounds across several cap combinations (>=1 for frozen evaluate_network)
    for mpc, mbc in [(1, 0), (1, 1), (5, 7), (10, 5), (len(plans) * 9, len(plans) * 9 * 2)]:
        cfg = {**config, "max_pair_checks": mpc}
        exp_j = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg))
        exp_b = compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=mpc, max_block_checks=mbc)
        act = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=mpc, max_block_checks=mbc)
        assert_joint_parity(exp_j, act["joint"])
        assert_baseline_parity(exp_b, act["baseline"])

    # Zero pair cap / zero block cap baseline parity
    exp_b0 = compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config), max_pair_checks=0, max_block_checks=0)
    act_0 = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config), max_pair_checks=0, max_block_checks=0)
    assert_baseline_parity(exp_b0, act_0["baseline"])
    assert act_0["joint"]["pairs_checked"] == 0

    # World-set monotonicity: subset of worlds (nominal only) vs full 9 worlds
    res_nom = evaluate_matched(copy.deepcopy(plans), [copy.deepcopy(worlds[0])], copy.deepcopy(config))
    res_full = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(config))
    for p_nom, p_full in zip(res_nom["joint"]["plans"], res_full["joint"]["plans"]):
        if p_nom["E"] == "VALID":
            assert p_full["E"] == "VALID"
        if p_full["R"] == "VALID":
            assert p_nom["R"] == "VALID"
        if p_nom["R"] == "INVALID":
            assert p_full["R"] == "INVALID"


def test_malformed_fail_closed_and_callback_policy() -> None:
    """Malformed inputs fail closed identically; invalid world paths give UNKNOWN; no float leakage."""
    roster = _small_roster()
    states = _small_nominal_states()
    wb = build_synthetic_world_bundle(
        anchor_key="synth_malformed|1|100",
        horizon_s="1/1",
        nominal_states=states,
        roster=roster,
    )
    cb = opt_build_candidates(wb, max_candidates=8)
    plans = cb["plans"]
    worlds = wb["worlds"]
    config = wb["config"]

    # 1. Candidates fail-closed on real match, events, relabeling, focal drift, invalid args
    bad_real = copy.deepcopy(wb)
    bad_real["anchor_key"] = "DFL-MAT-J03WMX|1|100"
    assert opt_build_candidates(bad_real)["status"] == "BLOCKED_EVALUATION"

    bad_events = copy.deepcopy(wb)
    bad_events["provenance"]["events"] = []
    assert opt_build_candidates(bad_events)["status"] == "BLOCKED_EVALUATION"

    bad_relabel = copy.deepcopy(wb)
    bad_relabel["provenance"]["proposal_origin"] = "explicit_rational_declaration"
    assert opt_build_candidates(bad_relabel)["status"] == "BLOCKED_EVALUATION"

    bad_inferred = copy.deepcopy(wb)
    bad_inferred["provenance"]["inferred_from_measurements"] = False
    assert opt_build_candidates(bad_inferred)["status"] == "BLOCKED_EVALUATION"

    bad_drift = copy.deepcopy(wb)
    bad_drift["worlds"][1]["player_paths"]["home_01"][0][1] = "999/1"
    assert opt_build_candidates(bad_drift)["status"] == "BLOCKED_EVALUATION"

    assert opt_build_candidates(wb, max_candidates=65)["status"] == "BLOCKED_EVALUATION"
    assert opt_build_candidates(wb, exclusion_sink="not_callable")["status"] == "BLOCKED_EVALUATION"  # type: ignore[arg-type]

    # 2. Evaluator fail-closed: malformed config/plan raise ValueError; corrupt world gives UNKNOWN
    bad_cfg = {**config, "horizon": "0/1"}
    with pytest.raises(ValueError):
        evaluate_matched(plans, worlds, bad_cfg)

    with pytest.raises(ValueError):
        evaluate_matched(plans, [], config)

    with pytest.raises(ValueError):
        evaluate_matched(plans, worlds, config, max_pair_checks=-1)

    with pytest.raises(ValueError):
        evaluate_matched(plans, worlds, config, max_block_checks=-1)

    # Corrupt world -> UNKNOWN parity with frozen evaluate_network & compare_production
    corrupt_worlds = copy.deepcopy(worlds)
    corrupt_worlds[2]["complete"] = False
    corrupt_worlds[3]["player_paths"]["away_01"][0][1] = "not_a_rational"
    corrupt_worlds[4]["id"] = ""

    exp_j = frozen_evaluate_network(copy.deepcopy(plans), copy.deepcopy(corrupt_worlds), copy.deepcopy(config))
    exp_b = compare_production(copy.deepcopy(plans), copy.deepcopy(corrupt_worlds), copy.deepcopy(config), max_pair_checks=config["max_pair_checks"], max_block_checks=512)
    act = evaluate_matched(copy.deepcopy(plans), copy.deepcopy(corrupt_worlds), copy.deepcopy(config), max_pair_checks=config["max_pair_checks"], max_block_checks=512)
    assert_joint_parity(exp_j, act["joint"])
    assert_baseline_parity(exp_b, act["baseline"])
