"""Focused parity, boundary, cap, checkpoint, and partial-reconstruction tests for R11 / 041."""

from __future__ import annotations

import copy
import json
import random
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Dict, List

import pytest

from v3.rton.baselines.production_adapter import compare_production, to_json_safe as prod_to_json_safe
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import (
    evaluate_matched,
    normalize_for_parity,
    reconstruct_partial_results,
)
from v3.rton.empirical.pipeline_040.fixtures_040 import OWNED_PIPELINE_DIR
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network
from v3.rton.oracle import fixtures as oracle_fx


def _assert_full_parity(
    plans: List[Dict[str, Any]],
    worlds: List[Dict[str, Any]],
    config: Dict[str, Any],
    *,
    max_pair_checks: int | None = None,
    max_block_checks: int | None = None,
) -> Dict[str, Any]:
    """Assert exact raw and normalized semantic JSON parity against frozen evaluators."""
    def _snap(obj: Any) -> Any:
        return [w if isinstance(w, MappingProxyType) else copy.deepcopy(w) for w in obj]

    before_plans = copy.deepcopy(plans)
    before_worlds = _snap(worlds)
    before_config = copy.deepcopy(config)
    opt = evaluate_matched(
        plans,
        worlds,
        config,
        max_pair_checks=max_pair_checks,
        max_block_checks=max_block_checks,
    )
    assert plans == before_plans and worlds == before_worlds and config == before_config  # zero input mutation

    cfg_joint = copy.deepcopy(config)
    if max_pair_checks is not None:
        cfg_joint["max_pair_checks"] = max_pair_checks

    if max_pair_checks == 0:
        # evaluate_network requires config['max_pair_checks'] >= 1; verify baseline directly
        ref_b = compare_production(
            copy.deepcopy(plans),
            _snap(worlds),
            copy.deepcopy(config),
            max_pair_checks=0,
            max_block_checks=max_block_checks,
        )
        assert opt["baseline"] == ref_b
        assert opt["joint"]["pairs_checked"] == 0
        assert opt["joint"]["capped_pairs"] == len(plans) * len(worlds)
        for row in opt["joint"]["plans"]:
            for pair in row["pairs"]:
                assert pair["status"] == "UNKNOWN"
                assert pair["reason"] == "pair cap reached"
        return opt

    ref_j = evaluate_network(copy.deepcopy(plans), _snap(worlds), cfg_joint)
    ref_b = compare_production(
        copy.deepcopy(plans),
        _snap(worlds),
        copy.deepcopy(config),
        max_pair_checks=cfg_joint["max_pair_checks"],
        max_block_checks=max_block_checks,
    )

    assert opt["joint"] == ref_j
    assert opt["baseline"] == ref_b
    assert prod_to_json_safe(opt["baseline"]) == prod_to_json_safe(ref_b)
    assert normalize_for_parity(opt) == normalize_for_parity({"joint": ref_j, "baseline": ref_b})
    # Ensure valid strict JSON serialization
    json.dumps(opt["joint"], allow_nan=False)
    json.dumps(prod_to_json_safe(opt["baseline"]), allow_nan=False)
    return opt


def _load_r10c_bundle(subpath: str, match_id: str, horizon_s: str, max_candidates: int) -> tuple[Any, Any, Any]:
    idx = OWNED_PIPELINE_DIR / "_sample_fixtures" / subpath
    be = SyntheticNpzIndexedBackend(idx, allowed_roots=(OWNED_PIPELINE_DIR,))
    bridge = build_npz_prefix_handoff(
        be,
        match_id=match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030 if "empty" not in subpath else 1050,
        prefix_cutoff_timestamp_s=Fraction(3, 5) if "empty" not in subpath else Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030 if "empty" not in subpath else 1050,
        anchor_timestamp_s=Fraction(3, 5) if "empty" not in subpath else Fraction(100, 1),
        context_decl=ContextDeclaration(),
    )
    prefix = unfreeze_to_json_dict(bridge["prefix_handoff"])
    wb = translate_world_bundle_for_provenance_039(
        build_worlds(prefix, horizon_s=horizon_s), prefix=prefix
    )["normalized_world_bundle"]
    cb = build_candidates(wb, max_candidates=max_candidates)
    return cb["plans"], wb["worlds"], wb["config"]


def _hand_roster() -> Dict[str, str]:
    return {"h1": "home", "h2": "home", "h3": "home", "a1": "away"}


def _hand_config(horizon: str = "1/1", max_pair_checks: int = 50) -> Dict[str, Any]:
    return {
        "horizon": horizon,
        "contact_radius": "1/2",
        "capture_speed_limit": "12/1",
        "min_dwell": "1/5",
        "roster": _hand_roster(),
        "max_pair_checks": max_pair_checks,
    }


def _hand_world(wid: str, a1_path: List[List[str]], *, h1_path: Any = None, complete: Any = True, quality_ok: Any = True) -> Dict[str, Any]:
    return {
        "id": wid,
        "complete": complete,
        "quality_ok": quality_ok,
        "player_paths": {
            "h1": h1_path if h1_path is not None else [["0/1", "0/1", "0/1"], ["1/1", "0/1", "0/1"]],
            "h2": [["0/1", "4/1", "0/1"], ["1/1", "4/1", "0/1"]],
            "h3": [["0/1", "8/1", "0/1"], ["1/1", "8/1", "0/1"]],
            "a1": a1_path,
        },
    }


def test_hand_derived_geometry_tangent_collinear_and_zero_hold() -> None:
    """Parity on hand-derived closed contact, tangent, collinear knots, bend, zero hold, and speed limit."""
    cfg = _hand_config(horizon="1/1")
    plans = [
        # 1. Valid 1-pass with zero initial hold (release=0) and collinear interior knot
        {
            "id": "p_zero_hold_collinear",
            "initial_holder": "h1",
            "ball_path": [["0/1", "0/1", "0/1"], ["1/5", "2/1", "0/1"], ["2/5", "4/1", "0/1"], ["1/1", "4/1", "0/1"]],
            "passes": [{"passer": "h1", "receiver": "h2", "release": "0/1", "receive": "2/5"}],
        },
        # 2. Same first action key as p_zero_hold_collinear? No, 2-pass with non-collinear bend in flight -> INVALID
        {
            "id": "p_bend_flight",
            "initial_holder": "h1",
            "ball_path": [["0/1", "0/1", "0/1"], ["1/5", "2/1", "1/1"], ["2/5", "4/1", "0/1"], ["3/5", "4/1", "0/1"], ["4/5", "8/1", "0/1"], ["1/1", "8/1", "0/1"]],
            "passes": [
                {"passer": "h1", "receiver": "h2", "release": "0/1", "receive": "2/5"},
                {"passer": "h2", "receiver": "h3", "release": "3/5", "receive": "4/5"},
            ],
        },
        # 3. 2-pass valid flight at exact speed limit (dx=12/5 in 1/5 s => speed=12) when clear
        {
            "id": "p_2pass_clean",
            "initial_holder": "h1",
            "ball_path": [["0/1", "0/1", "0/1"], ["1/5", "0/1", "0/1"], ["3/5", "4/1", "0/1"], ["4/5", "4/1", "0/1"], ["1/1", "4/1", "0/1"]],
            "passes": [{"passer": "h1", "receiver": "h2", "release": "1/5", "receive": "3/5"}],
        },
        # 4. Declaration contradiction (final dwell < 1/5)
        {
            "id": "p_bad_final_dwell",
            "initial_holder": "h1",
            "ball_path": [["0/1", "0/1", "0/1"], ["9/10", "4/1", "0/1"], ["1/1", "4/1", "0/1"]],
            "passes": [{"passer": "h1", "receiver": "h2", "release": "1/5", "receive": "9/10"}],
        },
    ]

    worlds = [
        # Clear world
        _hand_world("w_clear", [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]]),
        # Exact tangent closed contact d^2 = (1/2)^2 = 1/4 at (2, 1/2)
        _hand_world("w_tangent_closed", [["0/1", "2/1", "1/2"], ["1/1", "2/1", "1/2"]]),
        # Just outside closed contact: y = 51/100 -> d^2 = 2601/10000 > 1/4
        _hand_world("w_just_clear", [["0/1", "2/1", "51/100"], ["1/1", "2/1", "51/100"]]),
        # Interior collinear knot in h1 path -> preserves exact mismatch_time if mismatched
        _hand_world(
            "w_collinear_holder",
            [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]],
            h1_path=[["0/1", "0/1", "0/1"], ["1/10", "0/1", "0/1"], ["1/1", "0/1", "0/1"]],
        ),
    ]
    _assert_full_parity(plans, worlds, cfg)


def test_unknown_corrupt_quality_flags_world_ids_and_precedence() -> None:
    """Parity on UNKNOWN worlds, quality flags, missing/empty/proxy world IDs, and declaration precedence."""
    cfg = _hand_config(horizon="1/1")
    plans = [
        {
            "id": "p_valid",
            "initial_holder": "h1",
            "ball_path": [["0/1", "0/1", "0/1"], ["1/5", "0/1", "0/1"], ["3/5", "4/1", "0/1"], ["1/1", "4/1", "0/1"]],
            "passes": [{"passer": "h1", "receiver": "h2", "release": "1/5", "receive": "3/5"}],
        },
        {
            "id": "p_chain_invalid",
            "initial_holder": "h1",
            "ball_path": [["0/1", "0/1", "0/1"], ["1/5", "0/1", "0/1"], ["2/5", "4/1", "0/1"], ["3/5", "4/1", "0/1"], ["4/5", "8/1", "0/1"], ["1/1", "8/1", "0/1"]],
            "passes": [
                {"passer": "h1", "receiver": "h2", "release": "1/5", "receive": "2/5"},
                {"passer": "h1", "receiver": "h3", "release": "3/5", "receive": "4/5"},  # wrong passer
            ],
        },
    ]

    valid_paths = _hand_world("tmp", [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]])["player_paths"]
    worlds: List[Any] = [
        _hand_world("w_ok", [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]]),
        _hand_world("w_incomplete", [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]], complete=False),
        _hand_world("w_bad_qual", [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]], quality_ok=False),
        _hand_world("w_changing_vel", [["0/1", "20/1", "20/1"], ["1/2", "21/1", "20/1"], ["1/1", "20/1", "20/1"]]),
        _hand_world("w_bad_rational", [["0/1", "20_0/1", "20/1"], ["1/1", "20/1", "20/1"]]),
        {"id": "", "complete": True, "quality_ok": True, "player_paths": valid_paths},
        {"id": "unknown-world-5", "complete": True, "quality_ok": True, "player_paths": valid_paths},
        None,
        MappingProxyType({"id": "w_proxy", "complete": True, "quality_ok": True, "player_paths": valid_paths}),
    ]
    _assert_full_parity(plans, worlds, cfg)


def test_oracle_fixtures_and_malformed_input_validation() -> None:
    """Parity on frozen oracle latent/hidden-info fixtures, empty plans, and malformed errors."""
    for builder in (oracle_fx.build_latent_incompatibility_fixture, oracle_fx.build_hidden_info_two_plans_fixture):
        f = builder()
        plans = f.get("plans", [f.get("plan")])
        _assert_full_parity(plans, f["worlds"], f["config"])

    # Empty plans allowed
    f0 = oracle_fx.build_latent_incompatibility_fixture()
    _assert_full_parity([], f0["worlds"], f0["config"])

    # Malformed config / duplicate IDs / bad caps raise ValueError identically
    with pytest.raises(ValueError):
        evaluate_matched([], f0["worlds"], {**f0["config"], "horizon": "1_0"})
    with pytest.raises(ValueError):
        evaluate_matched([f0["plan"], f0["plan"]], f0["worlds"], f0["config"])
    with pytest.raises(ValueError):
        evaluate_matched([f0["plan"]], [], f0["config"])
    with pytest.raises(ValueError):
        evaluate_matched([f0["plan"]], f0["worlds"], f0["config"], max_block_checks=-1)
    with pytest.raises(ValueError):
        evaluate_matched([f0["plan"]], f0["worlds"], f0["config"], max_pair_checks=True)  # type: ignore[arg-type]


def test_r10c_reachable_witness_and_empty_parity() -> None:
    """Exact parity on R10-C synthetic reachable subset (H=2/5, H=1/1), full witness, and empty."""
    # H=2/5 reachable
    p04, w04, c04 = _load_r10c_bundle("reachable/reachable_11v11.npz_index.json", "synth_r10c_reachable_01", "2/5", 64)
    _assert_full_parity(p04, w04, c04)

    # H=1/1 reachable subset (16 plans)
    p1, w1, c1 = _load_r10c_bundle("reachable/reachable_11v11.npz_index.json", "synth_r10c_reachable_01", "1/1", 16)
    _assert_full_parity(p1, w1, c1, max_pair_checks=c1["max_pair_checks"], max_block_checks=1152)

    # H=1/1 joint!=relaxed witness (all 18 plans)
    pw, ww, cw = _load_r10c_bundle("witness/joint_vs_relaxed_11v11.npz_index.json", "synth_r10c_witness_01", "1/1", 64)
    opt_w = _assert_full_parity(pw, ww, cw, max_pair_checks=cw["max_pair_checks"], max_block_checks=1152)
    assert any(
        row["joint_E"] == "INVALID"
        and row["relaxed_E"] == "VALID"
        and ("id", "pos_py") in row["block_witnesses"][0]
        and ("id", "pos_ny") in row["block_witnesses"][1]
        for row in opt_w["baseline"]["plans"].values()
    )

    # Empty candidate universe (0 plans)
    pe, we, ce = _load_r10c_bundle("empty/empty_candidates_11v11.npz_index.json", "synth_r10c_empty_01", "1/1", 64)
    assert pe == []
    _assert_full_parity(pe, we, ce)


@pytest.mark.parametrize("pair_cap,block_cap", [(0, None), (1, 1), (5, 7), (9, 4), (None, 0), (None, 3)])
def test_partial_and_zero_caps_parity(pair_cap: int | None, block_cap: int | None) -> None:
    """Pair and block caps preserve exact plan-major/world-minor order, counters, and UNKNOWN reasons."""
    f = oracle_fx.build_hidden_info_two_plans_fixture()
    _assert_full_parity(
        f["plans"],
        f["worlds"],
        f["config"],
        max_pair_checks=pair_cap,
        max_block_checks=block_cap,
    )


@pytest.mark.parametrize("seed", range(8))
def test_random_fixed_seed_small_cases(seed: int) -> None:
    """Seeded random opponent shifts match frozen evaluate_network and compare_production exactly."""
    rng = random.Random(seed)
    f = oracle_fx.build_latent_incompatibility_fixture()
    plans = copy.deepcopy(f["plans"] if "plans" in f else [f["plan"]])
    worlds = copy.deepcopy(f["worlds"])
    cfg = copy.deepcopy(f["config"])
    holder = plans[0]["initial_holder"]
    for w in worlds:
        for actor, path in w["player_paths"].items():
            if cfg["roster"][actor] != cfg["roster"][holder]:
                dx = Fraction(rng.randrange(-5, 6), 10)
                dy = Fraction(rng.randrange(-5, 6), 10)
                w["player_paths"][actor] = [(t, Fraction(x) + dx, Fraction(y) + dy) for t, x, y in path]
    _assert_full_parity(plans, worlds, cfg)


def test_checkpoint_interrupt_emit_and_partial_reconstruction() -> None:
    """Checkpoint interruption stops fail-closed; emit stream independently reconstructs exact partial bounds."""
    f = oracle_fx.build_hidden_info_two_plans_fixture()
    plans, worlds, cfg = f["plans"], f["worlds"], f["config"]

    # 1. Full run via emit -> reconstruct_partial_results equals evaluate_matched
    full_events: List[Dict[str, Any]] = []
    full_res = evaluate_matched(plans, worlds, cfg, emit=full_events.append)
    assert full_events[0]["event_type"] == "matrix_started"
    assert full_events[-1]["event_type"] == "matrix_completed"
    assert full_events[-1]["complete"] is True

    pair_events = [e for e in full_events if e["event_type"] == "pair_completed"]
    assert [(e["plan_index"], e["world_index"]) for e in pair_events] == [
        (pi, wi) for pi in range(len(plans)) for wi in range(len(worlds))
    ]
    reconstructed_full = reconstruct_partial_results(full_events, plans, worlds, cfg)
    assert reconstructed_full["incomplete"] is False
    assert reconstructed_full["joint"] == full_res["joint"]
    assert reconstructed_full["baseline"] == full_res["baseline"]

    # 2. Interruption mid-pair on a 2-pass plan (after pair 0 + block 0 of pair 1)
    f2 = oracle_fx.build_latent_incompatibility_fixture()
    plans2, worlds2, cfg2 = [f2["plan"]], f2["worlds"], f2["config"]
    partial_events: List[Dict[str, Any]] = []
    checks = 0

    class _DeadlineHit(RuntimeError):
        pass

    def _checkpoint() -> None:
        nonlocal checks
        checks += 1
        # call 1: pre-loop; call 2: pair (0,0) b0; call 3: pair (0,0) b1;
        # call 4: pair (0,1) b0; call 5: pair (0,1) b1 -> raise before b1!
        if checks >= 5:
            raise _DeadlineHit("budget exhausted")

    with pytest.raises(_DeadlineHit):
        evaluate_matched(plans2, worlds2, cfg2, checkpoint=_checkpoint, emit=partial_events.append)

    assert not any(e.get("event_type") == "matrix_completed" for e in partial_events)
    assert sum(1 for e in partial_events if e["event_type"] == "pair_completed") == 1
    assert sum(1 for e in partial_events if e["event_type"] == "block_completed") == 3

    partial_rec = reconstruct_partial_results(partial_events, plans2, worlds2, cfg2)
    assert partial_rec["incomplete"] is True
    assert partial_rec["completed_pairs"] == 1
    assert partial_rec["completed_blocks"] == 3
    assert partial_rec["matrix_completed_emitted"] is False
    # Uncomputed pairs must be explicit UNKNOWN (never invented); block 0 of pair 1 preserved
    p0_pairs = partial_rec["joint"]["plans"][0]["pairs"]
    assert p0_pairs[0]["status"] == "INVALID"
    assert p0_pairs[1]["status"] == "UNKNOWN"
    assert p0_pairs[1]["reason"] == "incomplete_checkpoint"
    w1_base = partial_rec["baseline"]["plans"][plans2[0]["id"]]["worlds"][("id", worlds2[1]["id"])]
    assert w1_base["blocks"][0]["status"] == "INVALID"
    assert w1_base["blocks"][1]["status"] == "UNKNOWN"
    assert w1_base["blocks"][1]["reason"] == "incomplete_checkpoint"
    assert w1_base["joint"] == "INVALID"


def test_no_global_cache_and_output_isolation() -> None:
    """Mutating returned outputs or changing config/worlds between runs never leaks across calls."""
    cfg1 = _hand_config(horizon="1/1")
    plan = {
        "id": "p1",
        "initial_holder": "h1",
        "ball_path": [["0/1", "0/1", "0/1"], ["1/5", "0/1", "0/1"], ["3/5", "4/1", "0/1"], ["1/1", "4/1", "0/1"]],
        "passes": [{"passer": "h1", "receiver": "h2", "release": "1/5", "receive": "3/5"}],
    }
    w_far = _hand_world("w1", [["0/1", "20/1", "20/1"], ["1/1", "20/1", "20/1"]])
    w_block = _hand_world("w1", [["0/1", "2/1", "0/1"], ["1/1", "2/1", "0/1"]])

    r1 = evaluate_matched([plan], [w_far], cfg1)
    assert r1["joint"]["plans"][0]["E"] == "VALID"
    # Mutate returned r1 structures aggressively
    r1["joint"]["plans"][0]["pairs"][0]["status"] = "TAMPERED"
    r1["baseline"]["plans"]["p1"]["worlds"][("id", "w1")]["blocks"][0]["status"] = "TAMPERED"

    r2 = evaluate_matched([plan], [w_block], cfg1)
    assert r2["joint"]["plans"][0]["E"] == "INVALID"
    assert r2["baseline"]["plans"]["p1"]["joint_E"] == "INVALID"
    r3 = evaluate_matched([plan], [w_far], {**cfg1, "contact_radius": "100/1"})
    assert r3["joint"]["plans"][0]["E"] == "INVALID"
