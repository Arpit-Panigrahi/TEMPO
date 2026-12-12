"""Focused synthetic-only tests for Phase 1 R11/041 optimized candidate generator."""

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
from v3.rton.empirical.phase1_041.candidates import optimized_041
from v3.rton.empirical.phase1_041.candidates.optimized_041 import (
    METRICS_SCHEMA_VERSION_041,
    build_candidates,
    build_candidates_with_metrics,
    build_incomplete_candidate_bundle,
)
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios import candidates_040
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.integration.certified_v1_1 import evaluate_network

_EMPIRICAL_DIR = Path(__file__).resolve().parents[2]
_SAMPLE_WORLD_BUNDLE_PATH = _EMPIRICAL_DIR / "scenarios" / "trajectory_evidence_039" / "sample_world_bundle.json"
_EXAMPLE_PREFIX_PATH = _EMPIRICAL_DIR / "eligibility" / "example_prefix_handoff.json"
_EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"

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


def _fmt(v: F) -> str:
    return f"{v.numerator}/{v.denominator}"


def _make_world_bundle(
    states_q: Dict[str, Tuple[F, F, F, F]],
    roster: Dict[str, str],
    holder_id: str,
    *,
    horizon_s: str = "1/1",
    anchor_key: str = "synth_041|1|100",
    regime: str = "exact_rational_cv",
    max_pair_checks: int = 576,
) -> Dict[str, Any]:
    h = F(horizon_s)
    focal_team = roster[holder_id]
    worlds = []
    for wid in optimized_041.WORLD_IDS:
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
                ["0/1", _fmt(x0), _fmt(y0)],
                [horizon_s, _fmt(x0 + vx * h), _fmt(y0 + vy * h)],
            ]
        worlds.append({"id": wid, "complete": True, "quality_ok": True, "player_paths": pp})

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
                "x_m": _fmt(vals[0]),
                "y_m": _fmt(vals[1]),
                "vx_mps": _fmt(vals[2]),
                "vy_mps": _fmt(vals[3]),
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
            "source_prefix_digest": "a" * 64,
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


def _reachable_11v11_bundle(horizon_s: str = "1/1") -> Dict[str, Any]:
    roster: Dict[str, str] = {}
    states: Dict[str, Tuple[F, F, F, F]] = {}
    for idx in range(1, 12):
        pid_h = f"home_{idx:02d}"
        pid_a = f"away_{idx:02d}"
        roster[pid_h] = "home"
        roster[pid_a] = "away"
        if pid_h == "home_01":
            states[pid_h] = (F(20), F(20), F(1, 5), F(0))
        elif pid_h == "home_02":
            states[pid_h] = (F(224, 10), F(20), F(1, 5), F(0))
        elif pid_h == "home_03":
            states[pid_h] = (F(254, 10), F(20), F(1, 5), F(0))
        else:
            states[pid_h] = (F(75 + (idx - 1) * 2), F(10 + ((idx - 1) % 4) * 4), F(0), F(0))
        states[pid_a] = (F(85) + F(idx - 1) * F(3, 2), F(42 + ((idx - 1) % 4) * 4), F(0), F(0))
    return _make_world_bundle(states, roster, "home_01", horizon_s=horizon_s, anchor_key="synth_r11_reach|1|1030")


def _empty_11v11_bundle(horizon_s: str = "1/1") -> Dict[str, Any]:
    roster: Dict[str, str] = {}
    states: Dict[str, Tuple[F, F, F, F]] = {}
    for idx in range(1, 12):
        pid_h = f"home_{idx:02d}"
        pid_a = f"away_{idx:02d}"
        roster[pid_h] = "home"
        roster[pid_a] = "away"
        states[pid_h] = (F(10 + idx * 60) if idx > 1 else F(10), F(20 + (idx % 3)), F(0), F(0))
        states[pid_a] = (F(90 + idx), F(40 + idx), F(0), F(0))
    return _make_world_bundle(states, roster, "home_01", horizon_s=horizon_s, anchor_key="synth_r11_empty|1|1050")


def _witness_11v11_bundle(horizon_s: str = "1/1") -> Dict[str, Any]:
    roster: Dict[str, str] = {}
    states: Dict[str, Tuple[F, F, F, F]] = {}
    for idx in range(1, 12):
        pid_h = f"home_{idx:02d}"
        pid_a = f"away_{idx:02d}"
        roster[pid_h] = "home"
        roster[pid_a] = "away"
        if pid_h == "home_01":
            states[pid_h] = (F(20), F(20), F(0), F(0))
        elif pid_h == "home_02":
            states[pid_h] = (F(236, 10), F(20), F(0), F(0))
        elif pid_h == "home_03":
            states[pid_h] = (F(272, 10), F(20), F(0), F(0))
        else:
            states[pid_h] = (F(80 + (idx - 1) * 2), F(10 + ((idx - 1) % 4) * 4), F(0), F(0))
        if pid_a == "away_01":
            states[pid_a] = (F(218, 10), F(2037, 100), F(0), F(0))
        elif pid_a == "away_02":
            states[pid_a] = (F(272, 10), F(1974, 100), F(0), F(0))
        elif pid_a == "away_03":
            states[pid_a] = (F(226, 10), F(2050, 100), F(0), F(0))
        else:
            states[pid_a] = (F(92) + F(idx - 1) * F(6, 5), F(44 + ((idx - 1) % 4) * 4), F(0), F(0))
    return _make_world_bundle(states, roster, "home_01", horizon_s=horizon_s, anchor_key="synth_r11_wit|1|1030")


def _assert_bytewise_parity(wb: Dict[str, Any], *, max_candidates: int = 64, rank_fn: Any = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    snap = copy.deepcopy(wb)
    r40 = candidates_040.build_candidates(wb, max_candidates=max_candidates, rank_fn=rank_fn)
    r41 = build_candidates(wb, max_candidates=max_candidates, rank_fn=rank_fn)
    assert wb == snap
    c40 = candidates_040.canonical(r40)
    c41 = optimized_041.canonical(r41)
    assert c41 == c40
    assert r41 == r40
    return r40, r41


def test_bytewise_canonical_parity_all_horizons_small_and_r09_r10_artifacts() -> None:
    for h in ("2/5", "1/1", "2/1"):
        _assert_bytewise_parity(_small_stationary_bundle(h), max_candidates=64)

    # Read-only R09 sample_world_bundle.json (0 eligible 11v11 H=1/1)
    sample_wb = json.loads(_SAMPLE_WORLD_BUNDLE_PATH.read_text(encoding="utf-8"))
    _, r41 = _assert_bytewise_parity(sample_wb, max_candidates=64)
    assert r41["plans"] == []
    assert provenance_039.validate_candidate_bundle_provenance(r41, world_bundle=sample_wb)["valid"] is True

    # Read-only example_prefix_handoff.json across all 3 horizons + translation_040 normalized bundle
    prefix = json.loads(_EXAMPLE_PREFIX_PATH.read_text(encoding="utf-8"))
    for h in ("2/5", "1/1", "2/1"):
        raw_wb = build_worlds(prefix, horizon_s=h)
        _assert_bytewise_parity(raw_wb, max_candidates=64)
        norm_wb = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix)["normalized_world_bundle"]
        _, r41_norm = _assert_bytewise_parity(norm_wb, max_candidates=64)
        assert provenance_039.validate_candidate_bundle_provenance(r41_norm, world_bundle=norm_wb)["valid"] is True


def test_bytewise_canonical_parity_11v11_all_horizons_reachable_empty_and_witness() -> None:
    for h in ("2/5", "1/1", "2/1"):
        _, r_reach = _assert_bytewise_parity(_reachable_11v11_bundle(h), max_candidates=64)
        assert r_reach["status"] == "PROPOSALS_READY"
        assert len(r_reach["plans"]) > 0
        _, r_empty = _assert_bytewise_parity(_empty_11v11_bundle(h), max_candidates=64)
        assert r_empty["plans"] == []
        assert r_empty["ledger"]["eligible"] == 0

    _, r_wit = _assert_bytewise_parity(_witness_11v11_bundle("1/1"), max_candidates=64)
    assert r_wit["ledger"]["retained_count"] == 18


def test_moving_holder_return_pass_collinear_and_near_boundary_parity() -> None:
    # Moving holder + moving receiver + return pass (C=A) across all H
    states_ret = {
        "A": (F(0), F(0), F(1), F(0)),
        "B": (F(2), F(0), F(0), F(2)),
        "D": (F(100), F(100), F(0), F(0)),
    }
    for h in ("2/5", "1/1", "2/1"):
        wb = _make_world_bundle(states_ret, {"A": "home", "B": "home", "D": "away"}, "A", horizon_s=h)
        _, r41 = _assert_bytewise_parity(wb, max_candidates=64)
        if h != "2/5":
            ret_plans = [p for p in r41["plans"] if len(p["passes"]) == 2 and p["passes"][-1]["receiver"] == "A"]
            assert ret_plans
            net = evaluate_network(ret_plans[:5], wb["worlds"], wb["config"])
            for p in ret_plans[:5]:
                assert net["per_plan"][p["id"]]["R_status"] == "VALID"

    # Collinear moving receiver (intermediate knot dropped -> len(ball_path) == 2)
    states_col = {
        "A": (F(0), F(0), F(0), F(0)),
        "B": (F(0), F(0), F(5), F(0)),
        "D": (F(100), F(100), F(0), F(0)),
    }
    wb_col = _make_world_bundle(states_col, {"A": "home", "B": "home", "D": "away"}, "A", horizon_s="1/1")
    _, r41_col = _assert_bytewise_parity(wb_col, max_candidates=64)
    one_pass = [p for p in r41_col["plans"] if len(p["passes"]) == 1]
    assert one_pass and all(len(p["ball_path"]) == 2 for p in one_pass)

    # Exact rational speed/capture/dwell boundaries (exact limit vs +eps)
    eps = F(1, 2000)
    wb_cap_ok = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(6), F(0), F(0), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="1/1",
    )
    wb_cap_over = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(6) + eps, F(0), F(0), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="1/1",
    )
    _, r_ok = _assert_bytewise_parity(wb_cap_ok, max_candidates=64)
    _, r_over = _assert_bytewise_parity(wb_cap_over, max_candidates=64)
    assert any(p["passes"][0]["receive"] == "1/2" for p in r_ok["plans"])
    assert not any(p["passes"][0]["receive"] == "1/2" for p in r_over["plans"])

    # Generator speed exact 15 vs 15 + eps with moving receiver
    wb_gen_ok = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(10), F(0), F(5), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="2/1",
    )
    wb_gen_over = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(10) + F(1, 1000), F(0), F(5), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="2/1",
    )
    _assert_bytewise_parity(wb_gen_ok, max_candidates=64)
    _assert_bytewise_parity(wb_gen_over, max_candidates=64)


def test_permutation_defender_invariance_and_readonly_bundle() -> None:
    wb = _small_stationary_bundle("1/1")
    _, r_orig = _assert_bytewise_parity(wb, max_candidates=64)

    wb_perm = copy.deepcopy(wb)
    wb_perm["config"]["roster"] = dict(reversed(list(wb["config"]["roster"].items())))
    wb_perm["nominal_states"] = dict(reversed(list(wb["nominal_states"].items())))
    for w in wb_perm["worlds"]:
        w["player_paths"] = dict(reversed(list(w["player_paths"].items())))
    _, r_perm = _assert_bytewise_parity(wb_perm, max_candidates=64)
    assert r_perm["plans"] == r_orig["plans"]
    assert r_perm["ledger"] == r_orig["ledger"]

    wb_ro = MappingProxyType({k: v for k, v in wb.items()})
    r40_ro = candidates_040.build_candidates(wb_ro, max_candidates=64)
    r41_ro = build_candidates(wb_ro, max_candidates=64)
    assert optimized_041.canonical(r41_ro) == candidates_040.canonical(r40_ro)


def test_forced_hash_collisions_max64_caps_and_duplicate_id_collision(monkeypatch: pytest.MonkeyPatch) -> None:
    wb = _small_stationary_bundle("1/1")
    collide_rank = lambda _ak, _serial: "0" * 64
    for cap in (0, 1, 2, 16, 64):
        _, r41 = _assert_bytewise_parity(wb, max_candidates=cap, rank_fn=collide_rank)
        assert len(r41["plans"]) == cap
        assert r41["ledger"]["cap_omissions"] == r41["ledger"]["eligible"] - cap

    # Forced SHA-256 plan ID collision on a tiny fixture verifying identical duplicate accounting
    wb_2p = _make_world_bundle(
        {"A": (F(0), F(0), F(0), F(0)), "B": (F(1), F(0), F(0), F(0)), "D": (F(100), F(100), F(0), F(0))},
        {"A": "home", "B": "home", "D": "away"},
        "A",
        horizon_s="2/5",
    )
    real_sha256 = hashlib.sha256

    class _CollidingDigest:
        def __init__(self, data: bytes = b"") -> None:
            self._inner = real_sha256(data)
            self._is_plan = data.startswith(b'{"ball_path":')

        def update(self, data: bytes) -> None:
            self._inner.update(data)

        def copy(self) -> "_CollidingDigest":
            c = _CollidingDigest()
            c._inner = self._inner.copy()
            c._is_plan = self._is_plan
            return c

        def digest(self) -> bytes:
            return b"\x00" * 32 if self._is_plan else self._inner.digest()

        def hexdigest(self) -> str:
            return ("00" * 32) if self._is_plan else self._inner.hexdigest()

    monkeypatch.setattr(candidates_040.hashlib, "sha256", lambda data=b"": _CollidingDigest(data))
    monkeypatch.setattr(optimized_041.hashlib, "sha256", lambda data=b"": _CollidingDigest(data))
    monkeypatch.setattr(optimized_041, "digest", lambda s: _CollidingDigest(s.encode("utf-8")).hexdigest())

    r40_dup = candidates_040.build_candidates(wb_2p, max_candidates=64)
    r41_dup = build_candidates(wb_2p, max_candidates=64)
    assert r41_dup["ledger"]["eligible"] == 3
    assert r41_dup["ledger"]["duplicates"] == 2
    assert len(r41_dup["plans"]) == 1
    assert optimized_041.canonical(r41_dup) == candidates_040.canonical(r40_dup)


def test_exclusion_sink_exact_stream_parity_all_horizons_small() -> None:
    fixtures = [
        ("stationary_04", _small_stationary_bundle("2/5")),
        ("stationary_10", _small_stationary_bundle("1/1")),
        ("stationary_20", _small_stationary_bundle("2/1")),
        (
            "empty_zero_disp_10",
            _make_world_bundle(
                {"A": (F(0), F(0), F(0), F(0)), "B": (F(0), F(0), F(0), F(0)), "D": (F(50), F(50), F(0), F(0))},
                {"A": "home", "B": "home", "D": "away"},
                "A",
                horizon_s="1/1",
            ),
        ),
        (
            "boundary_cap_10",
            _make_world_bundle(
                {"A": (F(0), F(0), F(0), F(0)), "B": (F(6) + F(1, 2000), F(0), F(0), F(0)), "D": (F(100), F(100), F(0), F(0))},
                {"A": "home", "B": "home", "D": "away"},
                "A",
                horizon_s="1/1",
            ),
        ),
    ]
    for label, wb in fixtures:
        s40: List[Dict[str, Any]] = []
        s41: List[Dict[str, Any]] = []
        r40 = candidates_040.build_candidates(wb, max_candidates=64, exclusion_sink=s40.append)
        r41 = build_candidates(wb, max_candidates=64, exclusion_sink=s41.append)
        assert s41 == s40, f"Exclusion sink mismatch on {label}"
        assert optimized_041.canonical(r41) == candidates_040.canonical(r40), f"Bundle mismatch on {label}"
        h = hashlib.sha256()
        for rec in s41:
            h.update((optimized_041.canonical(rec) + "\n").encode("utf-8"))
        assert r41["ledger"]["exclusion_stream_digest_sha256"] == h.hexdigest()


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
        "bad_cap_high",
        "bad_cap_neg",
        "bad_horizon",
        "bad_sink",
        "bad_rank_fn",
        "bad_checkpoint_not_callable",
        "bad_checkpoint_arity",
    ],
)
def test_fail_closed_tamper_and_real_source_rejections(case: str) -> None:
    if case == "non_mapping":
        r40 = candidates_040.build_candidates(None)  # type: ignore[arg-type]
        r41 = build_candidates(None)  # type: ignore[arg-type]
        assert r41["status"] == "BLOCKED_EVALUATION"
        assert r41 == r40
        return

    wb = _small_stationary_bundle("1/1")
    cap = 64
    sink: Any = None
    rank_fn: Any = None
    checkpoint: Any = None
    compare_040 = True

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
        wb["worlds"][1]["player_paths"]["D"][0][1] = "100/1"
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
    elif case == "bad_cap_high":
        cap = 65
    elif case == "bad_cap_neg":
        cap = -1
    elif case == "bad_horizon":
        wb["horizon_s"] = "3/1"
        wb["config"]["horizon"] = "3/1"
    elif case == "bad_sink":
        sink = "not_callable"
    elif case == "bad_rank_fn":
        rank_fn = 123
    elif case == "bad_checkpoint_not_callable":
        checkpoint = "not_callable"
        compare_040 = False
    elif case == "bad_checkpoint_arity":
        checkpoint = lambda a, b: None
        compare_040 = False

    r41 = build_candidates(wb, max_candidates=cap, exclusion_sink=sink, rank_fn=rank_fn, checkpoint=checkpoint)
    assert r41["status"] == "BLOCKED_EVALUATION"
    assert r41["plans"] == []
    if compare_040:
        r40 = candidates_040.build_candidates(wb, max_candidates=cap, exclusion_sink=sink, rank_fn=rank_fn)
        assert r41 == r40


def test_deterministic_checkpoints_and_incomplete_abort_semantics() -> None:
    wb = _small_stationary_bundle("1/1")
    events_1: List[Dict[str, Any]] = []
    events_2: List[Dict[str, Any]] = []

    r1 = build_candidates(wb, max_candidates=64, checkpoint=events_1.append)
    r2 = build_candidates(wb, max_candidates=64, checkpoint=events_2.append)
    assert events_1 == events_2
    assert r1 == r2

    stages = [ev["stage"] for ev in events_1]
    assert stages[0] == "post_validate"
    assert "pre_enumeration" in stages
    assert "pre_pass1_precompute" in stages
    assert "enumeration_loop" in stages
    assert "post_enumeration" in stages
    assert "pre_first_action_grouping" in stages
    assert stages[-1] == "pre_final_digest"

    # Zero-arg checkpoint callable also works
    zero_arg_calls = 0

    def _cp_zero() -> None:
        nonlocal zero_arg_calls
        zero_arg_calls += 1

    r_zero = build_candidates(wb, max_candidates=64, checkpoint=_cp_zero)
    assert zero_arg_calls == len(events_1)
    assert r_zero == r1

    # Raising in checkpoint at any stage propagates and never returns partial top-64
    class _CheckpointAbort(RuntimeError):
        pass

    for abort_stage in (
        "post_validate",
        "pre_enumeration",
        "pre_pass1_precompute",
        "enumeration_loop",
        "post_enumeration",
        "pre_first_action_grouping",
        "pre_final_digest",
    ):
        def _failing_cp(info: Dict[str, Any], target: str = abort_stage) -> None:
            if info["stage"] == target:
                raise _CheckpointAbort(f"aborted at {target}")

        with pytest.raises(_CheckpointAbort):
            build_candidates(wb, max_candidates=64, checkpoint=_failing_cp)

    # Incomplete bundle builder labels incomplete explicitly & is rejected by provenance_039
    inc = build_incomplete_candidate_bundle(
        anchor_key=wb["anchor_key"],
        horizon_s="1/1",
        reason_codes=["PER_ANCHOR_WALLTIME_CAP_EXCEEDED"],
        considered=2048,
        eligible=120,
        excluded_count=1928,
        stage="enumeration_loop",
    )
    assert inc["status"] == "INCOMPLETE_ENUMERATION"
    assert inc["incomplete"] is True
    assert inc["enumeration_complete"] is False
    assert inc["candidate_universe_frozen"] is False
    assert inc["partial_plans_discarded"] is True
    assert inc["plans"] == []
    prov_check = provenance_039.validate_candidate_bundle_provenance(inc, world_bundle=wb)
    assert prov_check["valid"] is False


def test_additive_metrics_outside_hashed_payload_and_admission_reconciliation() -> None:
    prefix = json.loads(_EXAMPLE_PREFIX_PATH.read_text(encoding="utf-8"))
    raw_wb = build_worlds(prefix, horizon_s="1/1")
    norm_wb = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix)["normalized_world_bundle"]

    wrapped = build_candidates_with_metrics(norm_wb, max_candidates=64)
    cb_41 = wrapped["candidate_bundle"]
    metrics = wrapped["metrics_041"]
    cb_40 = candidates_040.build_candidates(norm_wb, max_candidates=64)

    assert cb_41 == cb_40
    assert metrics["schema_version"] == METRICS_SCHEMA_VERSION_041
    assert metrics["outside_hashed_payload"] is True
    assert metrics["considered"] == cb_41["ledger"]["considered"]
    assert metrics["eligible"] == cb_41["ledger"]["eligible"]
    assert "metrics_041" not in cb_41

    approval = provenance_039.build_synthetic_admission_approval(
        prefix=prefix,
        world_bundle=norm_wb,
        candidate_bundle=cb_41,
        approved_by="test_041",
        approved_git_head=_EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        assumption_conditional=True,
    )
    adm = provenance_039.admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=norm_wb,
        candidate_bundle=cb_41,
        approval=approval,
        expected_horizon_s="1/1",
        max_candidates=64,
        expected_git_head=_EXPECTED_GIT_HEAD,
        evaluation_utc="2026-12-10T10:00:00Z",
    )
    assert adm["admitted"] is True
    assert adm["status"] == "ADMITTED_SYNTHETIC_SCENARIO_ONLY"
    assert adm["digests"]["candidate_bundle_digest_sha256"] == provenance_039.compute_canonical_sha256(cb_40)
