"""Unit, negative, and frozen-oracle integration tests for v3.rton.quality_gate."""

from __future__ import annotations

import copy
import json
import math
import random
from decimal import Decimal
from fractions import Fraction
from typing import Any, Dict, List, Mapping

import pytest

from v3.rton.kinematics.quality import (
    QUALITY_API_VERSION,
    PositionSample,
    assess_toy_world_flags,
    evaluate_player_prefix,
    evaluate_posthoc_horizon_quality,
)
from v3.rton.oracle.reference import (
    STATUS_INVALID,
    STATUS_UNKNOWN,
    STATUS_VALID,
    oracle_evaluate_execution,
    oracle_evaluate_network,
)
from v3.rton.quality_gate import (
    ADAPTER_CONTRACT,
    GATE_REASON_ADMITTED,
    GATE_REASON_CORRUPT_SCENARIO_PATH,
    GATE_REASON_CORRUPT_STATE_FLAG,
    GATE_REASON_EXISTING_FALSE_FLAG,
    GATE_REASON_EXTRA_STATE_FLAG,
    GATE_REASON_FUTURE_INPUT_DETECTED,
    GATE_REASON_IDENTITY_MISMATCH,
    GATE_REASON_INFERRED_PATH_FORBIDDEN,
    GATE_REASON_INVALID_ROSTER,
    GATE_REASON_INVALID_TIMESTAMP,
    GATE_REASON_INVALID_WORLD_ID,
    GATE_REASON_MISSING_OBSERVED_PREFIX,
    GATE_REASON_MISSING_ROSTER,
    GATE_REASON_MISSING_STATE_FLAG,
    GATE_REASON_NON_CV_SCENARIO_PATH,
    GATE_REASON_QUALITY_NOT_OK,
    GATE_REASON_STALE_QUALITY_FLAGS,
    GATE_REASON_UNSUPPORTED_FLOAT_PATH,
    GATE_REASON_WORLD_INCOMPLETE,
    QUALITY_GATE_CONTRACT_VERSION,
    admit_toy_world,
    admit_toy_worlds,
    slice_observed_prefix,
    to_json_safe_admission,
    validate_exact_scenario_world,
)


def _cv_prefix(
    n: int = 8,
    *,
    dt: float = 0.04,
    t0: float = 0.0,
    x0: float = 0.0,
    y0: float = 0.0,
    vx: float = 2.0,
    vy: float = 0.0,
    noise_std: float = 0.0,
    seed: int = 1,
) -> List[PositionSample]:
    rng = random.Random(seed)
    out: List[PositionSample] = []
    for i in range(n):
        t = t0 + i * dt
        nx = rng.gauss(0.0, noise_std) if noise_std > 0.0 else 0.0
        ny = rng.gauss(0.0, noise_std) if noise_std > 0.0 else 0.0
        out.append(PositionSample(timestamp_sec=t, x=x0 + vx * t + nx, y=y0 + vy * t + ny, period=1))
    return out


def _clean_fixture_inputs() -> Dict[str, Any]:
    roster = {"a1": "A", "a2": "A", "b1": "B"}
    horizon = 4
    observed_prefix = {
        "a1": _cv_prefix(8, x0=0.0, y0=0.0, vx=0.0, vy=0.0),
        "a2": _cv_prefix(8, x0=10.0, y0=0.0, vx=0.0, vy=0.0),
        "b1": _cv_prefix(8, x0=0.0, y0=20.0, vx=0.0, vy=0.0),
    }
    scenario_world = {
        "id": "w_clean_syn",
        "player_paths": {
            "a1": [[0, 0, 0], [4, 0, 0]],
            "a2": [[0, 10, 0], [4, 10, 0]],
            "b1": [[0, 0, 20], [4, 0, 20]],
        },
    }
    plan = {
        "id": "p_1pass",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    config = {
        "horizon": horizon,
        "roster": roster,
        "contact_radius": 1,
        "capture_speed_limit": 15,
        "min_dwell": "1/2",
        "max_pair_checks": 10,
    }
    return {
        "roster": roster,
        "horizon": horizon,
        "observed_prefix": observed_prefix,
        "scenario_world": scenario_world,
        "plan": plan,
        "config": config,
    }


def _stub_engine_evaluate(world: Mapping[str, Any], roster: Mapping[str, str]) -> Dict[str, Any]:
    """Minimal stub engine enforcing RTON-toy.1 world admission & no-float rules."""
    if not isinstance(world.get("id"), str) or not world["id"]:
        return {"status": STATUS_UNKNOWN, "reason": "invalid_world_id"}
    if world.get("complete") is not True or world.get("quality_ok") is not True:
        return {"status": STATUS_UNKNOWN, "reason": "world_not_admitted"}
    paths = world.get("player_paths")
    if not isinstance(paths, Mapping) or set(paths.keys()) != set(roster.keys()):
        return {"status": STATUS_UNKNOWN, "reason": "identity_mismatch"}
    for path in paths.values():
        if not isinstance(path, (list, tuple)) or len(path) < 2:
            return {"status": STATUS_UNKNOWN, "reason": "bad_path"}
        for knot in path:
            if any(isinstance(c, (float, bool)) for c in knot):
                return {"status": STATUS_UNKNOWN, "reason": "unsupported_float_or_bool"}
    return {"status": STATUS_VALID, "reason": "stub_ok"}


def test_admit_valid_world_and_preserve_inputs_with_oracle_and_stub() -> None:
    fx = _clean_fixture_inputs()
    obs_snapshot = copy.deepcopy(fx["observed_prefix"])
    world_snapshot = copy.deepcopy(fx["scenario_world"])
    roster_snapshot = copy.deepcopy(fx["roster"])

    adm = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )

    assert fx["observed_prefix"] == obs_snapshot
    assert fx["scenario_world"] == world_snapshot
    assert fx["roster"] == roster_snapshot

    assert adm["contract_version"] == QUALITY_GATE_CONTRACT_VERSION
    assert adm["admitted"] is True
    assert adm["complete"] is True
    assert adm["quality_ok"] is True
    assert adm["reasons"] == [GATE_REASON_ADMITTED]
    assert adm["world"]["id"] == "w_clean_syn"
    assert adm["world"]["complete"] is True
    assert adm["world"]["quality_ok"] is True

    # Separated diagnostics vs eligibility & provenance
    assert adm["diagnostics"]["diagnostic_only"] is True
    assert adm["diagnostics"]["certified_trajectory"] is False
    assert adm["eligibility"]["admitted"] is True
    assert adm["provenance"]["inferred_from_measurements"] is False
    assert adm["provenance"]["auto_float_to_fraction_conversion"] is False
    assert adm["provenance"]["hypothetical_path_distinct_from_observed_future"] is True
    assert adm["provenance"]["future_ground_truth_used"] is False

    # JSON-safe serialization & contract exposure
    json_safe = to_json_safe_admission(adm)
    json.dumps(json_safe, allow_nan=False)
    json.dumps(ADAPTER_CONTRACT, allow_nan=False)

    # Stub engine & frozen oracle both accept the emitted world and certify VALID
    assert _stub_engine_evaluate(adm["world"], fx["roster"])["status"] == STATUS_VALID
    oracle_res = oracle_evaluate_execution(fx["plan"], adm["world"], fx["config"])
    assert oracle_res["status"] == STATUS_VALID


def test_negative_empty_and_incomplete_roster_rejected() -> None:
    fx = _clean_fixture_inputs()
    bad_rosters: List[Any] = [
        {},
        None,
        {"a1": "A", "a2": "A"},  # single team only
        {"a1": "A", "a2": "B", "b1": "C"},  # three teams
        {"": "A", "b1": "B"},  # empty player id
        {"a1": "", "b1": "B"},  # empty team id
    ]
    for bad_roster in bad_rosters:
        adm = admit_toy_world(
            observed_prefix=fx["observed_prefix"],
            scenario_world=fx["scenario_world"],
            roster=bad_roster,
            horizon=fx["horizon"],
        )
        assert adm["admitted"] is False
        assert adm["complete"] is False
        assert adm["quality_ok"] is False
        assert adm["world"]["complete"] is False
        assert adm["world"]["quality_ok"] is False
        assert any(r in adm["reasons"] for r in (GATE_REASON_MISSING_ROSTER, GATE_REASON_INVALID_ROSTER))
        assert _stub_engine_evaluate(adm["world"], fx["roster"])["status"] == STATUS_UNKNOWN


def test_negative_stale_quality_flag_reuse_and_cannot_override_false() -> None:
    fx = _clean_fixture_inputs()
    fresh_flags = assess_toy_world_flags(
        fx["observed_prefix"], roster=fx["roster"], world_id="other_world_id"
    )

    # 1. Stale world_id in precomputed flags
    adm_stale_id = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        precomputed_quality_flags=fresh_flags,
    )
    assert adm_stale_id["admitted"] is False
    assert adm_stale_id["quality_ok"] is False
    assert GATE_REASON_STALE_QUALITY_FLAGS in adm_stale_id["reasons"]

    # 2. Stale optimistic flags from clean run reused on corrupt observed prefix
    clean_flags = assess_toy_world_flags(
        fx["observed_prefix"], roster=fx["roster"], world_id="w_clean_syn"
    )
    corrupt_obs = copy.deepcopy(fx["observed_prefix"])
    corrupt_obs["b1"][-1] = PositionSample(timestamp_sec=0.28, x=None, y=20.0, period=1)
    adm_stale_opt = admit_toy_world(
        observed_prefix=corrupt_obs,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        precomputed_quality_flags=clean_flags,
    )
    assert adm_stale_opt["admitted"] is False
    assert adm_stale_opt["complete"] is False
    assert adm_stale_opt["quality_ok"] is False
    assert GATE_REASON_STALE_QUALITY_FLAGS in adm_stale_opt["reasons"]

    # 3. Cannot override existing False complete or quality_ok on scenario_world
    for existing_flags in (
        {"complete": False, "quality_ok": True},
        {"complete": True, "quality_ok": False},
        {"complete": False, "quality_ok": False},
    ):
        sw = {**fx["scenario_world"], **existing_flags}
        adm_false = admit_toy_world(
            observed_prefix=fx["observed_prefix"],
            scenario_world=sw,
            roster=fx["roster"],
            horizon=fx["horizon"],
        )
        assert adm_false["admitted"] is False
        assert adm_false["quality_ok"] is False
        assert adm_false["world"]["quality_ok"] is False
        if existing_flags["complete"] is False:
            assert adm_false["complete"] is False
            assert adm_false["world"]["complete"] is False
        assert GATE_REASON_EXISTING_FALSE_FLAG in adm_false["reasons"]
        assert oracle_evaluate_execution(fx["plan"], adm_false["world"], fx["config"])["status"] == STATUS_UNKNOWN


def test_negative_identity_mismatch_and_no_opponent_drop() -> None:
    fx = _clean_fixture_inputs()

    # Missing opponent b1 in observed_prefix
    obs_no_opp = {"a1": fx["observed_prefix"]["a1"], "a2": fx["observed_prefix"]["a2"]}
    adm1 = admit_toy_world(
        observed_prefix=obs_no_opp,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm1["admitted"] is False
    assert GATE_REASON_IDENTITY_MISMATCH in adm1["reasons"]
    assert oracle_evaluate_execution(fx["plan"], adm1["world"], fx["config"])["status"] == STATUS_UNKNOWN

    # Missing opponent b1 in scenario_world player_paths
    sw_no_opp = {
        "id": "w_no_opp",
        "player_paths": {
            "a1": fx["scenario_world"]["player_paths"]["a1"],
            "a2": fx["scenario_world"]["player_paths"]["a2"],
        },
    }
    adm2 = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=sw_no_opp,
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm2["admitted"] is False
    assert GATE_REASON_IDENTITY_MISMATCH in adm2["reasons"]
    assert oracle_evaluate_execution(fx["plan"], adm2["world"], fx["config"])["status"] == STATUS_UNKNOWN

    # Extra ghost player in observed_prefix
    obs_extra = {**fx["observed_prefix"], "ghost": _cv_prefix(8)}
    adm3 = admit_toy_world(
        observed_prefix=obs_extra,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm3["admitted"] is False
    assert GATE_REASON_IDENTITY_MISMATCH in adm3["reasons"]


def test_negative_corrupt_missing_extra_and_non_bool_state_flags() -> None:
    fx = _clean_fixture_inputs()

    # Non-bool flags (1, "true", None) rejected strictly
    for bad_flag in (1, 0, "true", "false", None):
        sw_bad_q = {**fx["scenario_world"], "complete": True, "quality_ok": bad_flag}
        adm = admit_toy_world(
            observed_prefix=fx["observed_prefix"],
            scenario_world=sw_bad_q,
            roster=fx["roster"],
            horizon=fx["horizon"],
        )
        assert adm["admitted"] is False
        assert adm["quality_ok"] is False
        assert GATE_REASON_CORRUPT_STATE_FLAG in adm["reasons"]

    # Partial state flags (missing quality_ok when complete provided) or require_explicit_world_flags=True
    adm_partial = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world={**fx["scenario_world"], "complete": True},
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_partial["admitted"] is False
    assert GATE_REASON_MISSING_STATE_FLAG in adm_partial["reasons"]

    adm_req = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        require_explicit_world_flags=True,
    )
    assert adm_req["admitted"] is False
    assert GATE_REASON_MISSING_STATE_FLAG in adm_req["reasons"]

    # Extra unexpected state flags
    adm_extra = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world={**fx["scenario_world"], "complete": True, "quality_ok": True, "override_gate": True},
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_extra["admitted"] is False
    assert GATE_REASON_EXTRA_STATE_FLAG in adm_extra["reasons"]

    # Invalid world ID
    adm_bad_id = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world={**fx["scenario_world"], "id": ""},
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_bad_id["admitted"] is False
    assert GATE_REASON_INVALID_WORLD_ID in adm_bad_id["reasons"]
    assert oracle_evaluate_execution(fx["plan"], adm_bad_id["world"], fx["config"])["status"] == STATUS_UNKNOWN


def test_negative_37_27_and_557_025_gross_step_abstains_and_recovers_post_spike() -> None:
    fx = _clean_fixture_inputs()

    for spike_speed in (37.27, 557.025):
        obs_spike = copy.deepcopy(fx["observed_prefix"])
        # Inject gross step on opponent b1 at final frame t=0.28
        last_t = obs_spike["b1"][-1].timestamp_sec
        prev_x = obs_spike["b1"][-2].x
        obs_spike["b1"][-1] = PositionSample(
            timestamp_sec=last_t,
            x=prev_x + spike_speed * 0.04,
            y=20.0,
            period=1,
        )
        adm = admit_toy_world(
            observed_prefix=obs_spike,
            scenario_world=fx["scenario_world"],
            roster=fx["roster"],
            horizon=fx["horizon"],
        )
        assert adm["admitted"] is False
        assert adm["quality_ok"] is False
        assert GATE_REASON_QUALITY_NOT_OK in adm["reasons"]
        assert adm["diagnostics"]["player_flags"]["b1"]["eligible"] is False
        assert oracle_evaluate_execution(fx["plan"], adm["world"], fx["config"])["status"] == STATUS_UNKNOWN

    # Isolated 1-frame 557.025 m/s spike at index 6 followed by recovery frames 7, 8, 9 -> recovers at index 9
    obs_rec = {
        "a1": _cv_prefix(10, x0=0.0, y0=0.0, vx=0.0, vy=0.0),
        "a2": _cv_prefix(10, x0=10.0, y0=0.0, vx=0.0, vy=0.0),
        "b1": _cv_prefix(10, x0=0.0, y0=20.0, vx=2.0, vy=0.0),
    }
    obs_rec["b1"][6] = PositionSample(
        timestamp_sec=obs_rec["b1"][6].timestamp_sec,
        x=obs_rec["b1"][5].x + 557.025 * 0.04,
        y=20.0,
        period=1,
    )
    adm_rec = admit_toy_world(
        observed_prefix=obs_rec,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_rec["admitted"] is True
    assert adm_rec["quality_ok"] is True


def test_negative_future_scrambling_prefix_cutoff_and_posthoc_isolation() -> None:
    fx = _clean_fixture_inputs()
    full_obs = {
        "a1": _cv_prefix(12, x0=0.0, y0=0.0, vx=0.0, vy=0.0),
        "a2": _cv_prefix(12, x0=10.0, y0=0.0, vx=0.0, vy=0.0),
        "b1": _cv_prefix(12, x0=0.0, y0=20.0, vx=2.0, vy=0.0),
    }
    # Slice prefix up to t=0.28 (8 frames)
    sliced_clean = slice_observed_prefix(full_obs, max_timestamp_sec=0.28)
    adm_clean = admit_toy_world(
        observed_prefix=sliced_clean,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
    )
    assert adm_clean["admitted"] is True

    # Scramble future frames > 0.28, then slice -> identical admission
    scrambled_full = copy.deepcopy(full_obs)
    for pid in scrambled_full:
        scrambled_full[pid][8:] = [
            PositionSample(timestamp_sec=0.32, x=9999.0, y=-9999.0, period=1),
            PositionSample(timestamp_sec=0.30, x=None, y=float("nan"), period=1),
            PositionSample(timestamp_sec=0.40, x=float("inf"), y=0.0, period=2),
        ]
    sliced_scrambled = slice_observed_prefix(scrambled_full, max_timestamp_sec=0.28)
    adm_from_sliced_scrambled = admit_toy_world(
        observed_prefix=sliced_scrambled,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
    )
    assert adm_from_sliced_scrambled == adm_clean

    # Passing future samples beyond prefix_cutoff_sec directly to admit_toy_world fails closed
    adm_future_leak = admit_toy_world(
        observed_prefix=full_obs,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
    )
    assert adm_future_leak["admitted"] is False
    assert adm_future_leak["complete"] is False
    assert adm_future_leak["quality_ok"] is False
    assert GATE_REASON_FUTURE_INPUT_DETECTED in adm_future_leak["reasons"]

    # Posthoc ground-truth isolation: paired synthetic evaluation with corrupted GT does not touch admission
    preds = evaluate_player_prefix("b1", sliced_clean["b1"])
    gt_corrupted = [
        {"timestamp_sec": s.timestamp_sec, "x": 2.0 * s.timestamp_sec, "y": 20.0, "vx": 2.0, "vy": 0.0, "period": 1}
        for s in sliced_clean["b1"]
    ]
    gt_corrupted[-1]["x"] = None
    posthoc = evaluate_posthoc_horizon_quality(preds, gt_corrupted)
    assert posthoc["posthoc_only"] is True
    assert posthoc["used_by_predictor"] is False
    assert posthoc["ground_truth_isolated"] is True
    assert posthoc["calibrated_error_radius"] is None
    assert admit_toy_world(
        observed_prefix=sliced_clean,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
    ) == adm_clean


def test_negative_unsupported_float_scenario_path_and_no_auto_inference() -> None:
    fx = _clean_fixture_inputs()

    # 1. Float in scenario_world player_paths -> rejected, NO float->Fraction conversion, engine/oracle returns UNKNOWN
    sw_float = copy.deepcopy(fx["scenario_world"])
    sw_float["player_paths"]["b1"] = [[0, 0.0, 20], [4, 0, 20]]
    adm_float = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=sw_float,
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_float["admitted"] is False
    assert adm_float["quality_ok"] is False
    assert GATE_REASON_UNSUPPORTED_FLOAT_PATH in adm_float["reasons"]
    # Original float value preserved (not converted to Fraction)
    assert isinstance(adm_float["world"]["player_paths"]["b1"][0][1], float)
    assert _stub_engine_evaluate(adm_float["world"], fx["roster"])["status"] == STATUS_UNKNOWN
    assert oracle_evaluate_execution(fx["plan"], adm_float["world"], fx["config"])["status"] == STATUS_UNKNOWN

    # 2. Piecewise non-CV bend in scenario_world -> rejected & oracle returns UNKNOWN
    sw_bend = copy.deepcopy(fx["scenario_world"])
    sw_bend["player_paths"]["b1"] = [[0, 0, 20], [2, 2, 20], [4, 2, 25]]
    adm_bend = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=sw_bend,
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_bend["admitted"] is False
    assert GATE_REASON_NON_CV_SCENARIO_PATH in adm_bend["reasons"]
    assert oracle_evaluate_execution(fx["plan"], adm_bend["world"], fx["config"])["status"] == STATUS_UNKNOWN

    # 3. Forbid path inference from measurements
    adm_inferred = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        path_origin="inferred_from_measurements",
    )
    assert adm_inferred["admitted"] is False
    assert GATE_REASON_INFERRED_PATH_FORBIDDEN in adm_inferred["reasons"]

    # 4. Missing observed_prefix or missing scenario_world paths -> fail closed
    adm_no_obs = admit_toy_world(
        observed_prefix={},
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert adm_no_obs["admitted"] is False
    assert GATE_REASON_MISSING_OBSERVED_PREFIX in adm_no_obs["reasons"]

    sw_missing_paths = {"id": "w_no_paths"}
    val_check = validate_exact_scenario_world(sw_missing_paths, roster=fx["roster"], horizon=fx["horizon"])
    assert val_check["valid"] is False
    assert GATE_REASON_CORRUPT_SCENARIO_PATH in val_check["reasons"]


def test_batch_admission_duplicate_ids_and_frozen_oracle_network_semantics() -> None:
    fx = _clean_fixture_inputs()

    # World 1: clean & valid for plan
    w1_obs = fx["observed_prefix"]
    w1_sw = {
        "id": "w_valid_1",
        "player_paths": {
            "a1": [[0, 0, 0], [4, 0, 0]],
            "a2": [[0, 10, 0], [4, 10, 0]],
            "b1": [[0, 0, 20], [4, 0, 20]],
        },
    }

    # World 2: opponent b1 has missing observation -> rejected -> oracle treats as UNKNOWN
    w2_obs = copy.deepcopy(fx["observed_prefix"])
    w2_obs["b1"][-1] = PositionSample(timestamp_sec=0.28, x=None, y=20.0, period=1)
    w2_sw = {
        "id": "w_unknown_2",
        "player_paths": {
            "a1": [[0, 0, 0], [4, 0, 0]],
            "a2": [[0, 10, 0], [4, 10, 0]],
            "b1": [[0, "1/2", 0], [4, "1/2", 0]],
        },
    }

    batch = admit_toy_worlds(
        observed_prefixes={"w_valid_1": w1_obs, "w_unknown_2": w2_obs},
        scenario_worlds=[w1_sw, w2_sw],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert batch["world_order"] == ["w_valid_1", "w_unknown_2"]
    assert batch["admitted_count"] == 1
    assert batch["rejected_count"] == 1
    assert batch["all_admitted"] is False
    assert batch["admissions"][0]["admitted"] is True
    assert batch["admissions"][1]["admitted"] is False

    # Feed admitted/rejected worlds into frozen oracle_evaluate_network
    net = oracle_evaluate_network([fx["plan"]], batch["worlds"], fx["config"])
    p_res = net["per_plan"]["p_1pass"]
    assert p_res["E_status"] == STATUS_VALID
    assert p_res["R_status"] == STATUS_UNKNOWN

    # Duplicate world_id rejected fail-closed across both entries
    dup_batch = admit_toy_worlds(
        observed_prefixes=[w1_obs, w1_obs],
        scenario_worlds=[w1_sw, copy.deepcopy(w1_sw)],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert dup_batch["all_admitted"] is False
    assert dup_batch["duplicate_world_ids"] == ["w_valid_1"]
    assert dup_batch["admitted_count"] == 0
    assert all(a["admitted"] is False for a in dup_batch["admissions"])


def test_paired_synthetic_measurement_with_exact_rational_world() -> None:
    """Verify paired synthetic kinematics diagnostics alongside exact Fraction scenario paths."""
    roster = {"a1": "A", "a2": "A", "b1": "B"}
    horizon = Fraction(4, 1)
    noisy_obs = {
        "a1": _cv_prefix(12, x0=0.0, y0=0.0, vx=0.0, vy=0.0, noise_std=0.02, seed=10),
        "a2": _cv_prefix(12, x0=10.0, y0=0.0, vx=0.0, vy=2.0, noise_std=0.02, seed=11),
        "b1": _cv_prefix(12, x0=30.0, y0=30.0, vx=0.0, vy=0.0, noise_std=0.02, seed=12),
    }
    scenario_world = {
        "id": "w_paired_syn",
        "player_paths": {
            "a1": [[0, 0, 0], [horizon, 0, 0]],
            "a2": [[0, 10, 0], [horizon, 10, 8]],
            "b1": [[0, 30, 30], [horizon, 30, 30]],
        },
    }
    adm = admit_toy_world(
        observed_prefix=noisy_obs,
        scenario_world=scenario_world,
        roster=roster,
        horizon=horizon,
    )
    assert adm["admitted"] is True
    assert isinstance(adm["world"]["player_paths"]["a2"][1][0], Fraction)

    # Paired synthetic posthoc metrics on a2 (isolated from admission)
    preds_a2 = evaluate_player_prefix("a2", noisy_obs["a2"])
    gt_a2 = [
        {"timestamp_sec": s.timestamp_sec, "x": 10.0, "y": 2.0 * s.timestamp_sec, "vx": 0.0, "vy": 2.0, "period": 1}
        for s in noisy_obs["a2"]
    ]
    posthoc = evaluate_posthoc_horizon_quality(preds_a2, gt_a2)
    assert posthoc["gt_quality"]["gt_complete"] is True
    assert posthoc["theil_sen_metrics"]["rmse_pos_vector_m"] < 0.05
    assert posthoc["theil_sen_metrics"]["rmse_vel_vector_mps"] < 0.25
    assert posthoc["theil_sen_metrics"]["rmse_vel_vector_mps"] < posthoc["backward_diff_metrics"]["rmse_vel_vector_mps"]
    json.dumps(to_json_safe_admission(adm), allow_nan=False)
    json.dumps(posthoc, allow_nan=False)


def _moving_clean_fixture(n: int = 8, *, dt: float = 0.04) -> Dict[str, Any]:
    """Positive-control fixture with >=8 frames at dt=0.04 and moving players."""
    fx = _clean_fixture_inputs()
    fx["observed_prefix"] = {
        "a1": _cv_prefix(n, dt=dt, x0=0.0, y0=0.0, vx=1.5, vy=0.0),
        "a2": _cv_prefix(n, dt=dt, x0=10.0, y0=0.0, vx=0.0, vy=2.0),
        "b1": _cv_prefix(n, dt=dt, x0=0.0, y0=20.0, vx=-1.0, vy=0.5),
    }
    return fx


def test_decimal_timestamp_cutoff_bypass_rejected_from_clean_baseline() -> None:
    fx = _moving_clean_fixture(8, dt=0.04)  # 0.00 .. 0.28
    adm_clean = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
        evaluation_frame_index=7,
    )
    assert adm_clean["admitted"] is True
    assert adm_clean["complete"] is True
    assert adm_clean["quality_ok"] is True
    assert adm_clean["reasons"] == [GATE_REASON_ADMITTED]

    # Reproduced bypass: future Decimal('0.32') vs cutoff 0.28 in both PositionSample and Mapping forms
    for form_name, future_sample in (
        ("PositionSample", PositionSample(timestamp_sec=Decimal("0.32"), x=-0.32, y=20.16, period=1)),
        ("Mapping_timestamp_sec", {"timestamp_sec": Decimal("0.32"), "x": -0.32, "y": 20.16, "period": 1}),
        ("Mapping_t", {"t": Decimal("0.32"), "x": -0.32, "y": 20.16, "period": 1}),
    ):
        obs_future = copy.deepcopy(fx["observed_prefix"])
        obs_future["b1"].append(future_sample)
        obs_future["a1"].append(PositionSample(timestamp_sec=Decimal("0.32"), x=0.48, y=0.0, period=1))
        obs_future["a2"].append(PositionSample(timestamp_sec=Decimal("0.32"), x=10.0, y=0.64, period=1))

        # Direct admission must reject with explicit FUTURE_INPUT_DETECTED (even with evaluation_frame_index=7)
        adm_future = admit_toy_world(
            observed_prefix=obs_future,
            scenario_world=fx["scenario_world"],
            roster=fx["roster"],
            horizon=fx["horizon"],
            prefix_cutoff_sec=0.28,
            evaluation_frame_index=7,
        )
        assert adm_future["admitted"] is False, form_name
        assert adm_future["complete"] is False, form_name
        assert adm_future["quality_ok"] is False, form_name
        assert adm_future["eligibility"]["future_input_detected"] is True, form_name
        assert GATE_REASON_FUTURE_INPUT_DETECTED in adm_future["reasons"], form_name
        assert oracle_evaluate_execution(fx["plan"], adm_future["world"], fx["config"])["status"] == STATUS_UNKNOWN

        # slice_observed_prefix must strip the Decimal('0.32') future frame at cutoff 0.28
        sliced = slice_observed_prefix(obs_future, max_timestamp_sec=0.28)
        assert all(len(seq) == 8 for seq in sliced.values()), form_name


def test_exact_boundary_tiny_excess_fraction_and_invalid_timestamps() -> None:
    fx = _moving_clean_fixture(8, dt=0.04)

    # 1. Exact boundary representations (Decimal('0.28'), Fraction(7, 25)) are admitted
    for boundary_ts in (0.28, Decimal("0.28"), Fraction(7, 25)):
        obs_b = copy.deepcopy(fx["observed_prefix"])
        obs_b["b1"][-1] = PositionSample(timestamp_sec=boundary_ts, x=-0.28, y=20.14, period=1)
        obs_b["a1"][-1] = {"timestamp_sec": boundary_ts, "x": 0.42, "y": 0.0, "period": 1}
        obs_b["a2"][-1] = {"t": boundary_ts, "x": 10.0, "y": 0.56, "period": 1}
        cutoff_val = boundary_ts if not isinstance(boundary_ts, Decimal) else boundary_ts
        adm_b = admit_toy_world(
            observed_prefix=obs_b,
            scenario_world=fx["scenario_world"],
            roster=fx["roster"],
            horizon=fx["horizon"],
            prefix_cutoff_sec=cutoff_val,
        )
        assert adm_b["admitted"] is True, repr(boundary_ts)

    # Full Fraction prefix + Fraction cutoff
    obs_frac = {
        "a1": [PositionSample(timestamp_sec=Fraction(i, 25), x=1.5 * i * 0.04, y=0.0, period=1) for i in range(8)],
        "a2": [PositionSample(timestamp_sec=Fraction(i, 25), x=10.0, y=2.0 * i * 0.04, period=1) for i in range(8)],
        "b1": [PositionSample(timestamp_sec=Fraction(i, 25), x=-1.0 * i * 0.04, y=20.0 + 0.5 * i * 0.04, period=1) for i in range(8)],
    }
    adm_frac = admit_toy_world(
        observed_prefix=obs_frac,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=Fraction(7, 25),
    )
    assert adm_frac["admitted"] is True

    # 2. Tiny excess past cutoff (must NOT round into past via float conversion!)
    tiny_excess_cases = [
        (0.28, math.nextafter(0.28, math.inf)),
        (0.28, Decimal("0.28000000000000002664535259100375697016717")),  # float(x) == 0.28!
        (Decimal("0.28"), Decimal("0.28000000000000000001")),  # float(x) == float(cutoff) == 0.28!
        (Fraction(7, 25), Fraction(7, 25) + Fraction(1, 10**20)),
        (0.28, Fraction(8, 25)),
    ]
    for cutoff_v, excess_ts in tiny_excess_cases:
        obs_ex = copy.deepcopy(obs_frac if isinstance(cutoff_v, (Decimal, Fraction)) else fx["observed_prefix"])
        obs_ex["b1"].append(PositionSample(timestamp_sec=excess_ts, x=0.0, y=20.0, period=1))
        adm_ex = admit_toy_world(
            observed_prefix=obs_ex,
            scenario_world=fx["scenario_world"],
            roster=fx["roster"],
            horizon=fx["horizon"],
            prefix_cutoff_sec=cutoff_v,
        )
        assert adm_ex["admitted"] is False, (cutoff_v, excess_ts)
        assert adm_ex["eligibility"]["future_input_detected"] is True, (cutoff_v, excess_ts)
        assert GATE_REASON_FUTURE_INPUT_DETECTED in adm_ex["reasons"], (cutoff_v, excess_ts)

        sliced_ex = slice_observed_prefix(obs_ex, max_timestamp_sec=cutoff_v)
        assert len(sliced_ex["b1"]) == 8, (cutoff_v, excess_ts)

    # 3. Invalid / nonfinite / bool / str / conflicting dual-key timestamps fail closed
    invalid_timestamps: List[Any] = [
        None,
        True,
        False,
        "0.32",
        float("nan"),
        float("inf"),
        float("-inf"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("1e500"),
        10**500,
    ]
    for bad_ts in invalid_timestamps:
        for make_sample in (
            lambda ts: PositionSample(timestamp_sec=ts, x=0.0, y=20.0, period=1),
            lambda ts: {"timestamp_sec": ts, "x": 0.0, "y": 20.0, "period": 1},
            lambda ts: {"t": ts, "x": 0.0, "y": 20.0, "period": 1},
        ):
            obs_bad = copy.deepcopy(fx["observed_prefix"])
            obs_bad["b1"].append(make_sample(bad_ts))
            adm_bad = admit_toy_world(
                observed_prefix=obs_bad,
                scenario_world=fx["scenario_world"],
                roster=fx["roster"],
                horizon=fx["horizon"],
                prefix_cutoff_sec=0.28,
            )
            assert adm_bad["admitted"] is False, repr(bad_ts)
            assert adm_bad["complete"] is False, repr(bad_ts)
            assert adm_bad["quality_ok"] is False, repr(bad_ts)
            assert "INVALID_TIMESTAMP" in adm_bad["reasons"], repr(bad_ts)
            assert GATE_REASON_INVALID_TIMESTAMP in adm_bad["reasons"], repr(bad_ts)
            json.dumps(to_json_safe_admission(adm_bad), allow_nan=False)

            sliced_bad = slice_observed_prefix(obs_bad, max_timestamp_sec=0.28)
            assert len(sliced_bad["b1"]) == 8, repr(bad_ts)

    # Dual-key conflicting mapping fails closed and flags future leak if either key exceeds cutoff
    obs_dual = copy.deepcopy(fx["observed_prefix"])
    obs_dual["b1"].append({"timestamp_sec": 0.28, "t": Decimal("0.32"), "x": 0.0, "y": 20.0, "period": 1})
    adm_dual = admit_toy_world(
        observed_prefix=obs_dual,
        scenario_world=fx["scenario_world"],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
    )
    assert adm_dual["admitted"] is False
    assert adm_dual["complete"] is False
    assert adm_dual["quality_ok"] is False
    assert GATE_REASON_FUTURE_INPUT_DETECTED in adm_dual["reasons"]
    assert len(slice_observed_prefix(obs_dual, max_timestamp_sec=0.28)["b1"]) == 8

    # Invalid cutoff values raise ValueError
    for bad_cutoff in (True, False, "0.28", float("nan"), float("inf"), Decimal("NaN"), Decimal("Infinity"), Decimal("1e500")):
        with pytest.raises(ValueError):
            slice_observed_prefix(fx["observed_prefix"], max_timestamp_sec=bad_cutoff)  # type: ignore[arg-type]
        with pytest.raises(ValueError):
            admit_toy_world(
                observed_prefix=fx["observed_prefix"],
                scenario_world=fx["scenario_world"],
                roster=fx["roster"],
                horizon=fx["horizon"],
                prefix_cutoff_sec=bad_cutoff,  # type: ignore[arg-type]
            )


def test_clean_baseline_future_append_scramble_predictor_output_invariance_and_index_consistency() -> None:
    fx_base = _moving_clean_fixture(8, dt=0.04)  # 8 clean frames: 0.00 .. 0.28
    adm_base = admit_toy_world(
        observed_prefix=fx_base["observed_prefix"],
        scenario_world=fx_base["scenario_world"],
        roster=fx_base["roster"],
        horizon=fx_base["horizon"],
        prefix_cutoff_sec=0.28,
        evaluation_frame_index=7,
    )
    assert adm_base["admitted"] is True
    assert adm_base["complete"] is True
    assert adm_base["quality_ok"] is True

    # Predictor outputs on clean baseline (must be valid, eligible, non-zero velocity)
    base_preds = {
        pid: [r.to_dict() for r in evaluate_player_prefix(pid, seq)]
        for pid, seq in fx_base["observed_prefix"].items()
    }
    assert base_preds["a1"][-1]["eligible"] is True
    assert base_preds["a1"][-1]["theil_sen"]["vx_mps"] == pytest.approx(1.5, abs=1e-12)
    assert base_preds["a2"][-1]["theil_sen"]["vy_mps"] == pytest.approx(2.0, abs=1e-12)
    assert base_preds["b1"][-1]["theil_sen"]["vx_mps"] == pytest.approx(-1.0, abs=1e-12)

    # Append clean future frames + scrambled future frames (including Decimal('0.32') and non-finite)
    fx_ext = _moving_clean_fixture(12, dt=0.04)
    sliced_ext = slice_observed_prefix(fx_ext["observed_prefix"], max_timestamp_sec=0.28, max_frames=12)
    adm_ext = admit_toy_world(
        observed_prefix=sliced_ext,
        scenario_world=fx_base["scenario_world"],
        roster=fx_base["roster"],
        horizon=fx_base["horizon"],
        prefix_cutoff_sec=0.28,
        evaluation_frame_index=7,
    )
    assert adm_ext == adm_base

    scrambled = copy.deepcopy(fx_base["observed_prefix"])
    for pid in scrambled:
        scrambled[pid].extend([
            PositionSample(timestamp_sec=Decimal("0.32"), x=5000.0, y=-5000.0, period=1),
            {"t": Decimal("0.36"), "x": None, "y": float("nan"), "period": 1},
            PositionSample(timestamp_sec=float("inf"), x=0.0, y=0.0, period=2),
        ])
    sliced_scrambled = slice_observed_prefix(scrambled, max_timestamp_sec=0.28)
    assert all(len(seq) == 8 for seq in sliced_scrambled.values())
    adm_scrambled = admit_toy_world(
        observed_prefix=sliced_scrambled,
        scenario_world=fx_base["scenario_world"],
        roster=fx_base["roster"],
        horizon=fx_base["horizon"],
        prefix_cutoff_sec=0.28,
        evaluation_frame_index=7,
    )
    assert adm_scrambled == adm_base

    # Compare actual predictor outputs (never False == False)
    scrambled_preds = {
        pid: [r.to_dict() for r in evaluate_player_prefix(pid, seq)]
        for pid, seq in sliced_scrambled.items()
    }
    assert scrambled_preds == base_preds

    # Also verify evaluate_player_prefix on full un-sliced scrambled stream does not alter frames 0..7
    full_scrambled_preds = {
        pid: [r.to_dict() for r in evaluate_player_prefix(pid, seq)[:8]]
        for pid, seq in scrambled.items()
    }
    assert full_scrambled_preds == base_preds

    # Index vs time cutoff consistency:
    # 1) evaluation_frame_index=5 with cutoff=0.20 rejects 0.24/0.28 frames in observed_prefix
    adm_tight_cutoff = admit_toy_world(
        observed_prefix=fx_base["observed_prefix"],
        scenario_world=fx_base["scenario_world"],
        roster=fx_base["roster"],
        horizon=fx_base["horizon"],
        prefix_cutoff_sec=0.20,
        evaluation_frame_index=5,
    )
    assert adm_tight_cutoff["admitted"] is False
    assert GATE_REASON_FUTURE_INPUT_DETECTED in adm_tight_cutoff["reasons"]

    # 2) Out-of-range evaluation_frame_index fails closed even with valid cutoff
    adm_oob = admit_toy_world(
        observed_prefix=fx_base["observed_prefix"],
        scenario_world=fx_base["scenario_world"],
        roster=fx_base["roster"],
        horizon=fx_base["horizon"],
        prefix_cutoff_sec=0.28,
        evaluation_frame_index=8,
    )
    assert adm_oob["admitted"] is False
    assert adm_oob["complete"] is False
    assert adm_oob["quality_ok"] is False

    # 3) No implicit scenario certification: admitted clean world still evaluates INVALID on intercepted plan
    intercepted_plan = {
        "id": "p_intercepted",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 0, 20], [4, 0, 20]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    assert adm_base["diagnostics"]["certified_trajectory"] is False
    assert oracle_evaluate_execution(intercepted_plan, adm_base["world"], fx_base["config"])["status"] == STATUS_INVALID


def test_strict_rational_scenario_parsing_and_duplicate_id_reason_cleanup() -> None:
    fx = _moving_clean_fixture(8, dt=0.04)

    # External whitespace trimmed -> admitted
    sw_trimmed = copy.deepcopy(fx["scenario_world"])
    sw_trimmed["player_paths"]["a2"] = [[" 0 ", " 10 ", " 0 "], [" 4 ", " 10 ", " 0 "]]
    adm_trimmed = admit_toy_world(
        observed_prefix=fx["observed_prefix"],
        scenario_world=sw_trimmed,
        roster=fx["roster"],
        horizon=" 4 ",
    )
    assert adm_trimmed["admitted"] is True

    # Underscores, internal whitespace, Decimal, nonfinite strings rejected fail-closed
    for bad_num in ("1_0", "1_0/2", "1 / 2", "1/ 2", "1 /2", "1.5_0", Decimal("4"), "nan", "inf"):
        sw_bad = copy.deepcopy(fx["scenario_world"])
        sw_bad["player_paths"]["a2"] = [[0, 10, 0], [4, bad_num, 0]]
        adm_bad = admit_toy_world(
            observed_prefix=fx["observed_prefix"],
            scenario_world=sw_bad,
            roster=fx["roster"],
            horizon=fx["horizon"],
        )
        assert adm_bad["admitted"] is False, repr(bad_num)
        assert adm_bad["complete"] is False, repr(bad_num)
        assert adm_bad["quality_ok"] is False, repr(bad_num)
        assert GATE_REASON_CORRUPT_SCENARIO_PATH in adm_bad["reasons"], repr(bad_num)
        json.dumps(to_json_safe_admission(adm_bad), allow_nan=False)

    # Duplicate world IDs: ADMITTED must not remain in reasons, and batch fails closed before network call
    w1_sw = copy.deepcopy(fx["scenario_world"])
    w2_sw = copy.deepcopy(fx["scenario_world"])
    dup_batch = admit_toy_worlds(
        observed_prefixes=[fx["observed_prefix"], fx["observed_prefix"]],
        scenario_worlds=[w1_sw, w2_sw],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert dup_batch["all_admitted"] is False
    assert dup_batch["admitted_count"] == 0
    for adm_item in dup_batch["admissions"]:
        assert adm_item["admitted"] is False
        assert adm_item["complete"] is False
        assert adm_item["quality_ok"] is False
        assert GATE_REASON_ADMITTED not in adm_item["reasons"]
        assert GATE_REASON_ADMITTED not in adm_item["eligibility"]["reasons"]
        assert GATE_REASON_INVALID_WORLD_ID in adm_item["reasons"]
        assert oracle_evaluate_execution(fx["plan"], adm_item["world"], fx["config"])["status"] == STATUS_UNKNOWN

    # Unhashable world id in Mapping observed_prefixes must not raise TypeError
    bad_id_batch = admit_toy_worlds(
        observed_prefixes={"w_clean_syn": fx["observed_prefix"]},
        scenario_worlds=[{**w1_sw, "id": ["unhashable"]}],
        roster=fx["roster"],
        horizon=fx["horizon"],
    )
    assert bad_id_batch["all_admitted"] is False
    assert GATE_REASON_INVALID_WORLD_ID in bad_id_batch["admissions"][0]["reasons"]

    # Batch admission rejects world containing Decimal('0.32') past cutoff 0.28 while admitting clean world
    obs_dec_future = copy.deepcopy(fx["observed_prefix"])
    obs_dec_future["b1"].append(PositionSample(timestamp_sec=Decimal("0.32"), x=0.0, y=20.0, period=1))
    sw_clean_2 = {**w1_sw, "id": "w_clean_2"}
    sw_future_2 = {**w1_sw, "id": "w_future_2"}
    cutoff_batch = admit_toy_worlds(
        observed_prefixes={"w_clean_2": fx["observed_prefix"], "w_future_2": obs_dec_future},
        scenario_worlds=[sw_clean_2, sw_future_2],
        roster=fx["roster"],
        horizon=fx["horizon"],
        prefix_cutoff_sec=0.28,
    )
    assert cutoff_batch["admitted_count"] == 1
    assert cutoff_batch["rejected_count"] == 1
    assert cutoff_batch["all_admitted"] is False
    assert cutoff_batch["admissions"][0]["admitted"] is True
    assert cutoff_batch["admissions"][1]["admitted"] is False
    assert GATE_REASON_FUTURE_INPUT_DETECTED in cutoff_batch["admissions"][1]["reasons"]

