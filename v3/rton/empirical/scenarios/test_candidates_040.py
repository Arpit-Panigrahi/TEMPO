"""Comprehensive synthetic-only tests for R10 candidates_040 (RTON-toy.1.1)."""

from __future__ import annotations

import copy
import hashlib
import json
from fractions import Fraction as F
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Tuple

import pytest

from v3.rton.empirical.acceptance import provenance_039
from v3.rton.empirical.scenarios import candidates_040
from v3.rton.empirical.scenarios.candidates_040 import (
    WORLD_IDS,
    build_candidates,
    flight,
    fmt,
)
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.engine.network_v1_1 import action as engine_action
from v3.rton.integration.certified_v1_1 import evaluate_execution, evaluate_network
from v3.rton.quality_gate.adapter import GATE_REASON_INFERRED_PATH_FORBIDDEN, admit_toy_world

_SCENARIOS_DIR = Path(__file__).resolve().parent
_SAMPLE_WORLD_BUNDLE_PATH = _SCENARIOS_DIR / "trajectory_evidence_039" / "sample_world_bundle.json"
_EXAMPLE_PREFIX_PATH = _SCENARIOS_DIR.parent / "eligibility" / "example_prefix_handoff.json"

_SHIFTS: Dict[str, Tuple[str, F, F]] = {
    "nominal": ("nominal", F(0), F(0)),
    "pos_px": ("position", F(1, 4), F(0)),
    "pos_nx": ("position", F(-1, 4), F(0)),
    "pos_py": ("position", F(0), F(1, 4)),
    "pos_ny": ("position", F(0), F(-1, 4)),
    "vel_px": ("velocity", F(1, 4), F(0)),
    "vel_nx": ("velocity", F(-1, 4), F(0)),
    "vel_py": ("velocity", F(0), F(1, 4)),
    "vel_ny": ("velocity", F(0), F(-1, 4)),
}


def _assert_no_floats(obj: Any, path: str = "root") -> None:
    if isinstance(obj, float):
        raise AssertionError(f"Unexpected float at {path}: {obj!r}")
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert isinstance(k, str)
            _assert_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _assert_no_floats(v, f"{path}[{i}]")


def _make_world_bundle(
    states_q: Dict[str, Tuple[F, F, F, F]],
    roster: Dict[str, str],
    holder_id: str,
    *,
    horizon_s: str = "1/1",
    anchor_key: str = "synth_toy|1|100",
    regime: str = "exact_rational_cv",
    max_pair_checks: int = 576,
    source_prefix_digest: str | None = None,
) -> Dict[str, Any]:
    h = F(horizon_s)
    focal_team = roster[holder_id]
    worlds = []
    for wid in WORLD_IDS:
        kind, dx, dy = _SHIFTS[wid]
        pp: Dict[str, List[List[str]]] = {}
        for pid in sorted(roster):
            x0, y0, vx, vy = states_q[pid]
            if roster[pid] != focal_team:
                if kind == "position":
                    x0, y0 = x0 + dx, y0 + dy
                elif kind == "velocity":
                    vx, vy = vx + dx, vy + dy
            pp[pid] = [
                ["0/1", fmt(x0), fmt(y0)],
                [horizon_s, fmt(x0 + vx * h), fmt(y0 + vy * h)],
            ]
        worlds.append({"id": wid, "complete": True, "quality_ok": True, "player_paths": pp})

    pref_dig = source_prefix_digest or ("a" * 64)
    return {
        "schema_version": "rton.empirical.world_bundle.v1",
        "status": "PROPOSALS_READY",
        "reason_codes": ["PROPOSALS_READY", "SYNTHETIC_CV_WORLDS_BUILT"],
        "anchor_key": anchor_key,
        "horizon_s": horizon_s,
        "holder_id": holder_id,
        "config": {
            "horizon": horizon_s,
            "contact_radius": "1/2",
            "capture_speed_limit": "12/1",
            "min_dwell": "1/5",
            "roster": dict(sorted(roster.items())),
            "max_pair_checks": max_pair_checks,
        },
        "worlds": worlds,
        "nominal_states": {
            pid: {
                "x_m": fmt(vals[0]),
                "y_m": fmt(vals[1]),
                "vx_mps": fmt(vals[2]),
                "vy_mps": fmt(vals[3]),
            }
            for pid, vals in states_q.items()
        },
        "provenance": {
            "schema_version": "rton.empirical.world_bundle.v1",
            "spec_version": "measurement-scenario.0.1",
            "proposal_origin": "prefix_measurement_derived",
            "inferred_from_measurements": True,
            "measurement_exact": False,
            "quantization_only": True,
            "scenario_semantics": "hypothetical_assumption",
            "admission_review": "pending",
            "real_data_certified": False,
            "source_kind": "synthetic_fixture",
            "source_prefix_digest": pref_dig,
            "anchor_key": anchor_key,
            "cohort": "assumption_conditional_context_unknown",
            "estimator_regime": regime,
            "diagnostics": {
                "kinematics_api_version": "rton.kinematics.quality.v1",
                "diagnostic_only": True,
                "certified_trajectory": False,
                "world_complete": True,
                "world_quality_ok": True,
                "gross_step_flagged": False,
                "reasons": ["OK"],
            },
        },
    }


def _small_stationary_bundle(horizon_s: str = "1/1") -> Dict[str, Any]:
    states = {
        "A": (F(0), F(0), F(0), F(0)),
        "B": (F(1), F(0), F(0), F(0)),
        "C": (F(2), F(0), F(0), F(0)),
        "D": (F(100), F(100), F(0), F(0)),
    }
    roster = {"A": "home", "B": "home", "C": "home", "D": "away"}
    return _make_world_bundle(states, roster, "A", horizon_s=horizon_s)


def _small_11v11_bundle(horizon_s: str = "1/1") -> Dict[str, Any]:
    roster: Dict[str, str] = {}
    states: Dict[str, Tuple[F, F, F, F]] = {}
    for idx in range(1, 12):
        pid_h = f"H{idx:02d}"
        pid_a = f"A{idx:02d}"
        roster[pid_h] = "home"
        roster[pid_a] = "away"
        states[pid_h] = (F(idx), F(idx % 3), F(1, 2), F(0))
        states[pid_a] = (F(90 + idx), F(40 + idx), F(0), F(0))
    return _make_world_bundle(states, roster, "H01", horizon_s=horizon_s)


def _make_11v11_prefix_handoff() -> Dict[str, Any]:
    """Build a valid synthetic 11v11 rton.empirical.prefix.v1 with reachable teammates."""
    base = json.loads(_EXAMPLE_PREFIX_PATH.read_text(encoding="utf-8"))
    cutoff_q = F(base["cutoff_s"])
    # Place home_01..home_11 within 1..10m of home_01 so build_worlds -> build_candidates yields >=64 plans
    for fr in base["frames"]:
        t_q = F(fr["t_s"])
        rel = t_q - cutoff_q
        for idx in range(1, 12):
            pid = f"home_{idx:02d}"
            x0 = F(10 + idx - 1)
            y0 = F(20 + (idx % 3))
            vx = F(1, 2) if idx > 1 else F(0)
            fr["players"][pid] = {
                "x_m": fmt(x0 + vx * rel),
                "y_m": fmt(y0),
                "xy_valid": True,
            }
        fr["ball"]["x_m"] = "10/1"
        fr["ball"]["y_m"] = "20/1"
    return base


def test_actual_trajectories_sample_bundle_and_provenance_039_reconciliation() -> None:
    sample_wb = json.loads(_SAMPLE_WORLD_BUNDLE_PATH.read_text(encoding="utf-8"))
    original = copy.deepcopy(sample_wb)
    res = build_candidates(sample_wb)
    assert sample_wb == original
    assert res["status"] == "PROPOSALS_READY", f"Expected PROPOSALS_READY, got {res}"
    assert res["reason_codes"] == []
    # In sample_world_bundle.json, home_01 is at x=49/5 while all teammates are >=55m away (x>=65),
    # so 0 plans pass speed<=15 m/s at H=1/1; all schedules are faithfully accounted in exclusions.
    assert res["plans"] == []
    assert res["ledger"]["considered"] > 0
    assert res["ledger"]["considered"] == res["ledger"]["excluded_count"]
    assert res["ledger"]["exclusions"]["GENERATOR_SPEED"] > 0
    _assert_no_floats(res)

    prov = res["provenance"]
    assert prov["source_kind"] == "synthetic_fixture"
    assert prov["proposal_origin"] == "prefix_measurement_derived"
    assert prov["inferred_from_measurements"] is True
    assert prov["measurement_exact"] is False
    assert prov["evaluation_performed"] is False
    assert prov["admission_review"] == "pending"
    assert prov["real_data_certified"] is False
    assert prov["anchor_key"] == sample_wb["anchor_key"]
    assert prov["horizon_s"] == sample_wb["horizon_s"]
    assert prov["world_bundle_digest_sha256"] == provenance_039.compute_canonical_sha256(sample_wb)
    assert prov["config_digest_sha256"] == provenance_039.compute_canonical_sha256(sample_wb["config"])
    assert prov["source_prefix_digest_sha256"] == sample_wb["provenance"]["source_prefix_digest"]
    assert prov["plans_digest_sha256"] == provenance_039.compute_canonical_sha256(res["plans"])

    # Reconciles cleanly with provenance_039 candidate guard (no forged approval)
    guard_res = provenance_039.validate_candidate_bundle_provenance(res, world_bundle=sample_wb)
    assert guard_res["valid"] is True, guard_res


def test_end_to_end_trajectories_039_on_example_r08b_prefix_all_horizons() -> None:
    prefix = json.loads(_EXAMPLE_PREFIX_PATH.read_text(encoding="utf-8"))
    pref_res = provenance_039.validate_prefix_for_admission(prefix)
    assert pref_res["valid"] is True

    for horizon_s in ("2/5", "1/1", "2/1"):
        wb = build_worlds(prefix, horizon_s=horizon_s)
        assert wb["status"] == "PROPOSALS_READY"
        cb = build_candidates(wb)
        assert cb["status"] == "PROPOSALS_READY"
        assert cb["provenance"]["source_prefix_digest_sha256"] == pref_res["prefix_digest_sha256"]
        guard_res = provenance_039.validate_candidate_bundle_provenance(cb, world_bundle=wb)
        assert guard_res["valid"] is True
        assert cb["ledger"]["considered"] == cb["ledger"]["eligible"] + cb["ledger"]["excluded_count"]

    # Also test reachable 11v11 prefix through build_worlds -> build_candidates across all 3 horizons
    reach_prefix = _make_11v11_prefix_handoff()
    reach_pref_res = provenance_039.validate_prefix_for_admission(reach_prefix, require_full_11v11=True)
    assert reach_pref_res["valid"] is True
    for horizon_s in ("2/5", "1/1", "2/1"):
        wb = build_worlds(reach_prefix, horizon_s=horizon_s)
        assert wb["status"] == "PROPOSALS_READY"
        cb = build_candidates(wb)
        assert cb["status"] == "PROPOSALS_READY"
        assert cb["provenance"]["source_prefix_digest_sha256"] == reach_pref_res["prefix_digest_sha256"]
        assert provenance_039.validate_candidate_bundle_provenance(cb, world_bundle=wb)["valid"] is True
        if horizon_s == "2/5":
            assert len(cb["plans"]) > 0
            assert all(len(p["passes"]) == 1 for p in cb["plans"])
        else:
            assert len(cb["plans"]) == 64


def test_reconciled_world_validation_chain_with_provenance_039() -> None:
    # Build a synthetic world bundle whose provenance satisfies provenance_039.validate_world_bundle_provenance
    wb = _small_stationary_bundle("1/1")
    wb["provenance"]["source_prefix_digest_sha256"] = wb["provenance"]["source_prefix_digest"]
    wb["provenance"]["diagnostics"]["complete"] = True
    wb["provenance"]["diagnostics"]["quality_ok"] = True
    wb_val = provenance_039.validate_world_bundle_provenance(wb)
    assert wb_val["valid"] is True, wb_val

    cb = build_candidates(wb)
    assert cb["status"] == "PROPOSALS_READY"
    cb_val = provenance_039.validate_candidate_bundle_provenance(
        cb, world_bundle=wb, world_validation=wb_val
    )
    assert cb_val["valid"] is True, cb_val


def test_frozen_engine_first_action_key_and_one_pass_vs_two_pass_semantics() -> None:
    wb = _small_stationary_bundle("1/1")
    cb = build_candidates(wb, max_candidates=64)
    assert cb["status"] == "PROPOSALS_READY"
    groups = cb["ledger"]["groups"]

    # Every plan's group key matches frozen network_v1_1.action verbatim
    seen_ids = set()
    for plan in cb["plans"]:
        expected_key_id, expected_key = engine_action(plan, wb["config"])
        assert expected_key_id in groups
        grp = groups[expected_key_id]
        assert grp["first_action_key"] == expected_key
        assert plan["id"] in grp["plan_ids"]
        seen_ids.add(plan["id"])
        if len(plan["passes"]) == 1:
            assert plan["id"] in grp["one_pass_plan_ids"]
            assert plan["id"] not in grp["two_pass_plan_ids"]
        else:
            assert plan["id"] in grp["two_pass_plan_ids"]
            assert plan["id"] not in grp["one_pass_plan_ids"]

    # Two-pass terminal coordinates deduplicated per key; one-pass excluded from two-pass terminal_coordinates
    for key_id, grp in groups.items():
        two_pass_plans = [p for p in cb["plans"] if p["id"] in grp["two_pass_plan_ids"]]
        # Recompute exact terminal coordinate from nominal_states for two-pass plans
        coords = set()
        for p in two_pass_plans:
            last_p = p["passes"][-1]
            st = wb["nominal_states"][last_p["receiver"]]
            t_rec = F(last_p["receive"])
            tx = F(st["x_m"]) + F(st["vx_mps"]) * t_rec
            ty = F(st["y_m"]) + F(st["vy_mps"]) * t_rec
            coords.add((fmt(tx), fmt(ty)))
        assert len(grp["terminal_coordinates"]) == len(coords)
        assert {tuple(c) for c in grp["terminal_coordinates"]} == coords
        assert grp["distinct_terminal_coordinate_count"] == len(coords)

    assert len(seen_ids) == len(cb["plans"])


def test_canonical_plan_id_envelope_and_collinear_knot_normalization() -> None:
    wb1 = _small_stationary_bundle("1/1")
    wb2 = copy.deepcopy(wb1)
    wb2["provenance"]["estimator_regime"] = "exact_rational_stationary"
    wb3 = copy.deepcopy(wb1)
    wb3["config"]["max_pair_checks"] = 288

    cb1 = build_candidates(wb1)
    cb2 = build_candidates(wb2)
    cb3 = build_candidates(wb3)

    ids1 = [p["id"] for p in cb1["plans"]]
    ids2 = [p["id"] for p in cb2["plans"]]
    ids3 = [p["id"] for p in cb3["plans"]]
    assert set(ids1).isdisjoint(set(ids2)), "Regime change must change plan IDs"
    assert set(ids1).isdisjoint(set(ids3)), "Config change must change plan IDs"
    assert all(p["regime"] == "exact_rational_cv" for p in cb1["plans"])
    assert all(p["regime"] == "exact_rational_stationary" for p in cb2["plans"])
    assert all(p["horizon_s"] == "1/1" for p in cb1["plans"])

    # Direct redundant collinear knot equivalence
    knots_with_collinear = [
        ("0/1", "0/1", "0/1"),
        ("1/10", "1/2", "0/1"),  # collinear midpoint
        ("1/5", "1/1", "0/1"),
        ("1/1", "1/1", "0/1"),
    ]
    knots_minimal = [
        ("0/1", "0/1", "0/1"),
        ("1/5", "1/1", "0/1"),
        ("1/1", "1/1", "0/1"),
    ]
    norm_a = candidates_040.normalize_ball_path(knots_with_collinear)
    norm_b = candidates_040.normalize_ball_path(knots_minimal)
    assert norm_a == norm_b
    assert len(norm_a) == 3

    plan_base = {
        "schema_version": "rton.empirical.candidate_plan.v1",
        "regime": "exact_rational_cv",
        "horizon_s": "1/1",
        "config_digest_sha256": cb1["provenance"]["config_digest_sha256"],
        "initial_holder": "A",
        "passes": [{"passer": "A", "receiver": "B", "release": "0/1", "receive": "1/5"}],
    }
    id_a = candidates_040.compute_plan_id({**plan_base, "ball_path": [list(k) for k in knots_with_collinear]})
    id_b = candidates_040.compute_plan_id({**plan_base, "ball_path": [list(k) for k in knots_minimal]})
    assert id_a == id_b

    # Moving receiver collinear flight + hold inside build_candidates:
    # A=(0,0) stationary, B starts at (0,0) with vx=5 m/s -> at t=1/5 B=(1,0), flight v=(5,0)==B's v=(5,0)!
    states_collinear = {
        "A": (F(0), F(0), F(0), F(0)),
        "B": (F(0), F(0), F(5), F(0)),
        "D": (F(100), F(100), F(0), F(0)),
    }
    wb_col = _make_world_bundle(states_collinear, {"A": "home", "B": "home", "D": "away"}, "A", horizon_s="1/1")
    cb_col = build_candidates(wb_col)
    one_pass_plans = [p for p in cb_col["plans"] if len(p["passes"]) == 1]
    assert one_pass_plans
    # Collinear intermediate receive knot at t=receive is normalized out -> 2 knots covering [0, 1]
    assert all(len(p["ball_path"]) == 2 for p in one_pass_plans)
    assert one_pass_plans[0]["ball_path"] == [["0/1", "0/1", "0/1"], ["1/1", "5/1", "0/1"]]
    # Frozen engine still validates and evaluates it identically
    ev = evaluate_execution(one_pass_plans[0], wb_col["worlds"][0], wb_col["config"])
    assert ev["status"] == "VALID"


def test_moving_holder_and_moving_receiver_continuity_and_return_pass() -> None:
    states = {
        "A": (F(0), F(0), F(1), F(0)),
        "B": (F(2), F(0), F(0), F(2)),
        "D": (F(100), F(100), F(0), F(0)),
    }
    wb = _make_world_bundle(states, {"A": "home", "B": "home", "D": "away"}, "A", horizon_s="1/1")
    cb = build_candidates(wb, max_candidates=64)
    assert cb["status"] == "PROPOSALS_READY"
    two_pass_return = [p for p in cb["plans"] if len(p["passes"]) == 2 and p["passes"][-1]["receiver"] == "A"]
    assert two_pass_return, "Expected moving C=A return passes"

    # Evaluate selected moving-holder/receiver plans on frozen engine to confirm full continuity
    net = evaluate_network(cb["plans"][:10], wb["worlds"], wb["config"])
    for p in cb["plans"][:10]:
        assert net["per_plan"][p["id"]]["R_status"] == "VALID"


def test_exact_speed_and_dwell_boundaries_with_rational_epsilon() -> None:
    eps = F(1, 1000)
    # 1. Capture speed boundary (12 m/s): exact 12 accepted, 12 + eps rejected
    states_cap_ok = {"A": (F(0), F(0), F(0), F(0)), "B": (F(12), F(0), F(0), F(0))}
    assert flight(states_cap_ok, "A", "B", F(0), F(1)) is None

    states_cap_over = {"A": (F(0), F(0), F(0), F(0)), "B": (F(12) + eps, F(0), F(0), F(0))}
    assert flight(states_cap_over, "A", "B", F(0), F(1)) == "CAPTURE_SPEED"

    # Moving receiver relative capture speed: ball flies at 14 m/s, receiver moves at +2 m/s -> relative 12 m/s OK!
    states_rel_ok = {"A": (F(0), F(0), F(0), F(0)), "B": (F(12), F(0), F(2), F(0))}
    assert flight(states_rel_ok, "A", "B", F(0), F(1)) is None
    states_rel_over = {"A": (F(0), F(0), F(0), F(0)), "B": (F(12) + eps, F(0), F(2), F(0))}
    assert flight(states_rel_over, "A", "B", F(0), F(1)) == "CAPTURE_SPEED"

    # 2. Generator flight speed boundary (15 m/s): exact 15 accepted (with moving receiver matching speed), 15 + eps rejected
    states_gen_ok = {"A": (F(0), F(0), F(0), F(0)), "B": (F(10), F(0), F(5), F(0))}  # at t=1, B=(15,0), rel=10<=12, v=15<=15
    assert flight(states_gen_ok, "A", "B", F(0), F(1)) is None
    states_gen_over = {"A": (F(0), F(0), F(0), F(0)), "B": (F(10) + eps, F(0), F(5), F(0))}
    assert flight(states_gen_over, "A", "B", F(0), F(1)) == "GENERATOR_SPEED"

    # End-to-end build_candidates at 1/2 s flight (dist 6/1 vs 6/1 + eps/2 -> speed 12 vs 12 + eps)
    wb_ok = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(6), F(0), F(0), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="1/1",
    )
    wb_over = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(6) + F(1, 2000), F(0), F(0), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="1/1",
    )
    stream_over: List[Dict[str, Any]] = []
    cb_ok = build_candidates(wb_ok)
    cb_over = build_candidates(wb_over, exclusion_sink=stream_over.append)
    # At receive = 1/2 (10/20): speed = 12 in wb_ok (included), 12 + 1/1000 in wb_over (excluded by CAPTURE_SPEED)
    assert any(p["passes"][0]["receive"] == "1/2" for p in cb_ok["plans"])
    assert not any(p["passes"][0]["receive"] == "1/2" for p in cb_over["plans"])
    cap_12_wit = [
        r for r in stream_over
        if r["chain"] == ["A", "B"] and r["times"] == [["0/1", "1/2"]]
    ]
    assert len(cap_12_wit) == 1
    assert cap_12_wit[0]["reason"] == "CAPTURE_SPEED"
    assert F(cap_12_wit[0]["witness"]["relative_speed_sq"]) > F(144, 1)

    # 3. Dwell boundary (1/5 s): exact 1/5 accepted, 1/5 - eps rejected
    assert candidates_040.check_dwell(F(1, 5)) is None
    assert candidates_040.check_dwell(F(1, 5) - eps) == "DWELL_VIOLATION"
    # On 0.05s grid for H=1/1: receive=4/5 gives final dwell 1/5 (accepted), receive=17/20 gives 3/20 (FINAL_DWELL)
    assert any(p["passes"][-1]["receive"] == "4/5" for p in cb_ok["plans"])
    assert not any(p["passes"][-1]["receive"] == "17/20" for p in cb_ok["plans"])
    assert cb_ok["ledger"]["exclusions"]["FINAL_DWELL"] > 0


def test_forced_digest_collision_lexical_tie_break_and_cap_eviction() -> None:
    wb = _small_stationary_bundle("1/1")
    # Force every plan to have identical rank digest "0"*64
    colliding_rank = lambda _ak, _serial: "0" * 64
    cb_all = build_candidates(wb, max_candidates=64, rank_fn=colliding_rank)
    cb_cap2 = build_candidates(wb, max_candidates=2, rank_fn=colliding_rank)
    cb_cap0 = build_candidates(wb, max_candidates=0, rank_fn=colliding_rank)

    assert cb_all["status"] == "PROPOSALS_READY"
    assert len(cb_all["plans"]) == 64
    assert len(cb_cap2["plans"]) == 2
    assert len(cb_cap0["plans"]) == 0
    assert cb_cap0["ledger"]["groups"] == {}
    assert cb_cap0["ledger"]["cap_omissions"] == cb_cap0["ledger"]["eligible"]

    # Verify strict lexicographic canonical order of retained plans under forced collision
    serials_all = [candidates_040.canonical({k: v for k, v in p.items() if k != "id"}) for p in cb_all["plans"]]
    assert serials_all == sorted(serials_all)
    serials_cap2 = [candidates_040.canonical({k: v for k, v in p.items() if k != "id"}) for p in cb_cap2["plans"]]
    assert serials_cap2 == serials_all[:2]


def test_exclusion_ledger_witnesses_stream_digest_and_sink() -> None:
    wb = _small_stationary_bundle("1/1")
    streamed: List[Dict[str, Any]] = []
    cb1 = build_candidates(wb, max_candidates=64, exclusion_sink=streamed.append)
    cb2 = build_candidates(wb, max_candidates=64)

    ledger = cb1["ledger"]
    assert ledger["considered"] == ledger["eligible"] + ledger["excluded_count"]
    assert ledger["excluded_count"] == sum(ledger["exclusions"].values())
    assert ledger["eligible"] == len(cb1["plans"]) + ledger["cap_omissions"] + ledger["duplicates"]
    assert len(streamed) == ledger["excluded_count"]

    # Bounded per-reason representative witnesses (<= 3 per reason)
    for reason, count in ledger["exclusions"].items():
        w_list = ledger["exclusion_witnesses"][reason]
        assert 1 <= len(w_list) <= min(3, count)
        for item in w_list:
            assert item["reason"] == reason
            assert "witness" in item and "relation" in item["witness"]

    # Stream digest matches independent SHA-256 over streamed canonical exclusion records
    h = hashlib.sha256()
    for rec in streamed:
        h.update((candidates_040.canonical(rec) + "\n").encode("utf-8"))
    assert ledger["exclusion_stream_digest_sha256"] == h.hexdigest()
    assert cb2["ledger"]["exclusion_stream_digest_sha256"] == ledger["exclusion_stream_digest_sha256"]


def test_deterministic_permutations_defender_invariance_and_11v11() -> None:
    wb = _small_11v11_bundle("1/1")
    cb_orig = build_candidates(wb, max_candidates=64)
    assert cb_orig["status"] == "PROPOSALS_READY"
    assert len(cb_orig["plans"]) == 64

    # Permute dict key orders in roster, nominal_states, and player_paths
    wb_perm = copy.deepcopy(wb)
    wb_perm["config"]["roster"] = dict(reversed(list(wb["config"]["roster"].items())))
    wb_perm["nominal_states"] = dict(reversed(list(wb["nominal_states"].items())))
    for w in wb_perm["worlds"]:
        w["player_paths"] = dict(reversed(list(w["player_paths"].items())))
    cb_perm = build_candidates(wb_perm, max_candidates=64)
    assert cb_perm["plans"] == cb_orig["plans"]
    assert cb_perm["ledger"] == cb_orig["ledger"]

    # Shift all defenders across a valid 9-world bundle -> identical plans & exclusions
    states_shifted = {}
    for pid, team in wb["config"]["roster"].items():
        st = wb["nominal_states"][pid]
        tup = (F(st["x_m"]), F(st["y_m"]), F(st["vx_mps"]), F(st["vy_mps"]))
        if team == "away":
            tup = (tup[0] + F(10), tup[1] - F(5), tup[2] + F(1), tup[3])
        states_shifted[pid] = tup
    wb_def = _make_world_bundle(states_shifted, wb["config"]["roster"], wb["holder_id"], horizon_s="1/1")
    cb_def = build_candidates(wb_def, max_candidates=64)
    assert cb_def["plans"] == cb_orig["plans"]
    assert cb_def["ledger"] == cb_orig["ledger"]

    # Also test MappingProxyType read-only input works without mutation
    wb_ro = MappingProxyType({k: v for k, v in wb.items()})
    cb_ro = build_candidates(wb_ro, max_candidates=64)
    assert cb_ro["plans"] == cb_orig["plans"]


def test_empty_geometry_and_h04_zero_two_pass() -> None:
    # Empty geometry: A and B co-located stationary -> ZERO_DISPLACEMENT for all schedules
    wb_empty = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(0), F(0), F(0), F(0)), "D": (F(50), F(50), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="1/1",
    )
    cb_empty = build_candidates(wb_empty)
    assert cb_empty["status"] == "PROPOSALS_READY"
    assert cb_empty["plans"] == []
    assert cb_empty["ledger"]["groups"] == {}
    assert cb_empty["ledger"]["exclusions"]["ZERO_DISPLACEMENT"] > 0

    # H=2/5: zero two-pass, one-pass valid
    wb_04 = _small_stationary_bundle("2/5")
    cb_04 = build_candidates(wb_04)
    assert cb_04["status"] == "PROPOSALS_READY"
    assert len(cb_04["plans"]) > 0
    assert all(len(p["passes"]) == 1 for p in cb_04["plans"])


@pytest.mark.parametrize(
    "case",
    [
        "non_mapping",
        "real_source_kind",
        "real_match_id",
        "derived_from_real",
        "events_key",
        "events_exposed",
        "future_info_used",
        "relabel_independent_origin",
        "relabel_inferred_false",
        "measurement_exact_true",
        "nonready_blocked",
        "float_nominal",
        "float_world",
        "noncanonical_rational",
        "missing_defender",
        "extra_defender",
        "focal_drift",
        "bad_opponent_shift",
        "world_quality_false",
        "world_complete_false",
        "corrupt_bool_flag",
        "malformed_path",
        "anchor_mismatch",
        "bad_cap",
    ],
)
def test_fail_closed_rejections(case: str) -> None:
    if case == "non_mapping":
        assert build_candidates(None)["status"] == "BLOCKED_EVALUATION"  # type: ignore[arg-type]
        return
    wb = _small_stationary_bundle("1/1")
    cap = 64
    if case == "real_source_kind":
        wb["provenance"]["source_kind"] = "tracking"
    elif case == "real_match_id":
        wb["anchor_key"] = "DFL-MAT-J03WMX|1|100"
        wb["provenance"]["anchor_key"] = wb["anchor_key"]
    elif case == "derived_from_real":
        wb["provenance"]["derived_from_real_match"] = True
    elif case == "events_key":
        wb["provenance"]["events"] = []
    elif case == "events_exposed":
        wb["provenance"]["events_exposed"] = True
    elif case == "future_info_used":
        wb["provenance"]["future_information_used"] = True
    elif case == "relabel_independent_origin":
        wb["provenance"]["proposal_origin"] = "explicit_rational_declaration"
    elif case == "relabel_inferred_false":
        wb["provenance"]["inferred_from_measurements"] = False
    elif case == "measurement_exact_true":
        wb["provenance"]["measurement_exact"] = True
    elif case == "nonready_blocked":
        wb["status"] = "BLOCKED_EVALUATION"
    elif case == "float_nominal":
        wb["nominal_states"]["B"]["x_m"] = 1.0
    elif case == "float_world":
        wb["worlds"][0]["player_paths"]["B"][1][1] = 1.0
    elif case == "noncanonical_rational":
        wb["nominal_states"]["B"]["x_m"] = "2/2"
    elif case == "missing_defender":
        del wb["worlds"][3]["player_paths"]["D"]
    elif case == "extra_defender":
        wb["worlds"][3]["player_paths"]["D2"] = [["0/1", "50/1", "0/1"], ["1/1", "50/1", "0/1"]]
    elif case == "focal_drift":
        wb["worlds"][1]["player_paths"]["B"][1][1] = "101/100"
    elif case == "bad_opponent_shift":
        wb["worlds"][1]["player_paths"]["D"][0][1] = "100/1"  # expected 401/4
    elif case == "world_quality_false":
        wb["worlds"][0]["quality_ok"] = False
    elif case == "world_complete_false":
        wb["worlds"][2]["complete"] = False
    elif case == "corrupt_bool_flag":
        wb["worlds"][0]["quality_ok"] = 1
    elif case == "malformed_path":
        wb["worlds"][0]["player_paths"]["B"] = [["0/1", "1/1", "0/1"]]
    elif case == "anchor_mismatch":
        wb["provenance"]["anchor_key"] = "other|1|100"
    elif case == "bad_cap":
        cap = 65

    res = build_candidates(wb, max_candidates=cap)
    assert res["status"] == "BLOCKED_EVALUATION"
    assert res["plans"] == []


def test_separately_declared_fixture_frozen_engine_distinguishes_structural_vs_opponent_invalid() -> None:
    # Separately declared synthetic fixture with defender D placed at (1, 0) in nominal,
    # directly overlapping receiver B at (1, 0) (so structurally valid plans to B are opponent-contingent INVALID),
    # while C at (10, 0) is clear so A->C one-pass plans are VALID!
    states = {
        "A": (F(0), F(0), F(0), F(0)),
        "B": (F(1), F(0), F(0), F(0)),
        "C": (F(0), F(5), F(0), F(0)),
        "D": (F(1), F(0), F(0), F(0)),
    }
    roster = {"A": "home", "B": "home", "C": "home", "D": "away"}
    wb = _make_world_bundle(states, roster, "A", horizon_s="1/1")

    cb = build_candidates(wb, max_candidates=64)
    assert cb["status"] == "PROPOSALS_READY"
    plans_to_b = [p for p in cb["plans"] if p["passes"][0]["receiver"] == "B"]
    plans_to_c = [p for p in cb["plans"] if p["passes"][0]["receiver"] == "C" and len(p["passes"]) == 1]
    assert plans_to_b and plans_to_c

    # Pass declared scenario plans + worlds + config to frozen certified_v1_1.evaluate_network
    net = evaluate_network(cb["plans"], wb["worlds"], wb["config"])
    # Plans passing to B encounter D at (1,0) -> opponent-contingent INVALID in nominal (R == INVALID)
    assert any(net["per_plan"][p["id"]]["R_status"] == "INVALID" for p in plans_to_b)
    # Plans passing A->C stay clear of D -> VALID across all 9 worlds (R == VALID)
    assert any(net["per_plan"][p["id"]]["R_status"] == "VALID" for p in plans_to_c)
    # Verify frozen network_v1_1 first_action_bounds keys align with candidates_040 groups
    for key_id in cb["ledger"]["groups"]:
        assert key_id in net["first_action_bounds"]

    # Confirm frozen quality_gate.adapter still refuses measurement-derived proposal_origin (no bypass!)
    obs_prefix = {
        pid: [{"timestamp_sec": F(0), "x": s[0], "y": s[1], "period": 1, "xy_valid": True}]
        for pid, s in states.items()
    }
    gate_res = admit_toy_world(
        observed_prefix=obs_prefix,
        scenario_world={"id": "nominal", "player_paths": wb["worlds"][0]["player_paths"]},
        roster=roster,
        horizon="1/1",
        prefix_cutoff_sec=F(0),
        path_origin="prefix_measurement_derived",
    )
    assert gate_res["admitted"] is False
    assert GATE_REASON_INFERRED_PATH_FORBIDDEN in gate_res["reasons"]
