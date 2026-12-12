"""Focused synthetic-only tests for R09 trajectories_039 (RTON-toy.1.1)."""

from __future__ import annotations

import copy
import json
import re
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Tuple

import pytest

from v3.rton.empirical.acceptance.fixtures import (
    build_synth_idsse_conditional_11v11,
    build_synth_strict_confirmed_11v11,
)
from v3.rton.empirical.acceptance.validators import validate_sensitivity_worlds
from v3.rton.empirical.scenarios.trajectories_039 import (
    PREFIX_SCHEMA_VERSION,
    STATUS_BLOCKED,
    STATUS_READY,
    WORLD_BUNDLE_SCHEMA_VERSION,
    build_worlds,
    compute_prefix_digest,
    encode_anchor_key,
    parse_canonical_rational,
    quantize_lattice,
    round_ties_even,
)
from v3.rton.physics import certified_v1_1 as phys_certified
from v3.rton.physics import exact_v1_1 as phys_exact

_EXAMPLE_HANDOFF_PATH = (
    Path(__file__).resolve().parents[1] / "eligibility" / "example_prefix_handoff.json"
)
_CANONICAL_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)/[1-9][0-9]*$", re.ASCII)


def _fmt(q: Fraction) -> str:
    return f"{q.numerator}/{q.denominator}"


def _make_roster_3v2() -> Dict[str, str]:
    return {
        "home_1": "home",
        "home_2": "home",
        "home_3": "home",
        "away_1": "away",
        "away_2": "away",
    }


def _make_synthetic_prefix(
    *,
    timestamps: List[Fraction] | None = None,
    cutoff_s: Fraction = Fraction(100, 1),
    velocities: Dict[str, Tuple[Fraction, Fraction]] | None = None,
    anchor_positions: Dict[str, Tuple[Fraction, Fraction]] | None = None,
    holder_id: str = "home_1",
    cohort: str = "assumption_conditional_context_unknown",
) -> Dict[str, Any]:
    """Build a valid literal synthetic rton.empirical.prefix.v1 fixture."""
    roster = _make_roster_3v2()
    if timestamps is None:
        # 8 frames at 0.04 s spacing ending at 100/1
        timestamps = [cutoff_s - Fraction(7 - i, 25) for i in range(8)]
    if anchor_positions is None:
        anchor_positions = {
            "home_1": (Fraction(10, 1), Fraction(20, 1)),
            "home_2": (Fraction(15, 1), Fraction(20, 1)),
            "home_3": (Fraction(20, 1), Fraction(25, 1)),
            "away_1": (Fraction(30, 1), Fraction(20, 1)),
            "away_2": (Fraction(35, 1), Fraction(25, 1)),
        }
    if velocities is None:
        velocities = {
            "home_1": (Fraction(0, 1), Fraction(0, 1)),
            "home_2": (Fraction(2, 1), Fraction(0, 1)),
            "home_3": (Fraction(0, 1), Fraction(-1, 1)),
            "away_1": (Fraction(1, 2), Fraction(0, 1)),
            "away_2": (Fraction(-1, 1), Fraction(1, 2)),
        }

    t_ref = timestamps[-1]
    frames: List[Dict[str, Any]] = []
    for idx, t_cur in enumerate(timestamps):
        rel = t_cur - t_ref
        players = {}
        for pid in sorted(roster.keys()):
            ax, ay = anchor_positions[pid]
            vx, vy = velocities[pid]
            players[pid] = {
                "x_m": _fmt(ax + vx * rel),
                "y_m": _fmt(ay + vy * rel),
                "xy_valid": True,
            }
        frames.append(
            {
                "source_frame_id": str(1000 + idx),
                "period": "1",
                "t_s": _fmt(t_cur),
                "players": players,
                "ball": {
                    "x_m": _fmt(anchor_positions[holder_id][0]),
                    "y_m": _fmt(anchor_positions[holder_id][1]),
                    "z_m": "3/25",
                    "xy_valid": True,
                    "z_valid": True,
                    "in_play": True,
                    "conflict": False,
                },
            }
        )

    is_strict = cohort == "strict_context_confirmed"
    return {
        "schema_version": PREFIX_SCHEMA_VERSION,
        "source_kind": "synthetic_fixture",
        "match_id": "synth_test_039",
        "period": "1",
        "source_frame_id": frames[-1]["source_frame_id"],
        "cutoff_s": _fmt(cutoff_s),
        "roster": roster,
        "holder_id": holder_id,
        "cohort": cohort,
        "eligibility": "ELIGIBLE",
        "context": {
            "conditional_tier": "none" if is_strict else "idsse_partial_context_grounded",
            "explicit_assumptions": {
                "assumption_conditional": not is_strict,
                "holder_assumption_status": "synthetic_confirmed_holder"
                if is_strict
                else "authoritative_control_absent_hypothetical_only",
            },
            "holder_evidence": {
                "candidate_player_id": holder_id,
                "candidate_team_id": roster[holder_id],
                "assumption_status": "synthetic_confirmed_holder"
                if is_strict
                else "authoritative_control_absent_hypothetical_only",
                "leakage_free": True,
            },
            "prefix_quality": {
                "diagnostic_only": True,
                "certified_trajectory": False,
                "prefix_complete": True,
                "prefix_quality_ok": True,
                "gross_step_flagged": False,
                "silent_opponent_drop_occurred": False,
            },
            "state": {
                "pitch_status": "provider_documented",
                "ball_in_play_status": "active",
                "ball_z_status": "ground_confirmed",
                "ball_xy_valid": True,
                "prefix_identity_stable": True,
                "substitution_or_overlap_flag": False,
                "roster_membership_status": "provider_documented" if is_strict else "unknown",
                "attack_direction_status": "provider_documented" if is_strict else "unknown",
            },
        },
        "frames": frames,
        "source_provenance": {
            "source_kind": "synthetic_fixture",
            "future_information_used": False,
            "events_exposed": False,
            "observation_encoding_is_physical_truth": False,
        },
        "reason_codes": ["ELIGIBLE_SYNTHETIC_TEST"],
    }


def _assert_no_floats(obj: Any, path: str = "$") -> None:
    assert type(obj) is not float, f"Unexpected float at {path}: {obj!r}"
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            _assert_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            _assert_no_floats(v, f"{path}[{i}]")


def _assert_canonical_str(val: Any) -> None:
    assert type(val) is str and _CANONICAL_RE.fullmatch(val), f"Non-canonical rational string: {val!r}"
    q = Fraction(val)
    assert val == f"{q.numerator}/{q.denominator}"


def test_actual_r08b_example_handoff_valid() -> None:
    handoff = json.loads(_EXAMPLE_HANDOFF_PATH.read_text(encoding="utf-8"))
    bundle = build_worlds(handoff, "1/1")
    assert bundle["schema_version"] == WORLD_BUNDLE_SCHEMA_VERSION
    assert bundle["status"] == STATUS_READY
    assert bundle["anchor_key"] == "synth_idsse_like_01|1|12500"
    assert bundle["horizon_s"] == "1/1"
    assert bundle["holder_id"] == "home_01"
    assert bundle["config"] == {
        "horizon": "1/1",
        "contact_radius": "1/2",
        "capture_speed_limit": "12/1",
        "min_dwell": "1/5",
        "roster": dict(sorted(handoff["roster"].items())),
        "max_pair_checks": 576,
    }
    assert len(bundle["worlds"]) == 9
    assert [w["id"] for w in bundle["worlds"]] == [
        "nominal",
        "pos_px",
        "pos_nx",
        "pos_py",
        "pos_ny",
        "vel_px",
        "vel_nx",
        "vel_py",
        "vel_ny",
    ]
    assert bundle["nominal_states"]["home_01"] == {
        "x_m": "49/5",
        "y_m": "20/1",
        "vx_mps": "0/1",
        "vy_mps": "0/1",
    }
    assert bundle["nominal_states"]["away_01"] == {
        "x_m": "115/1",
        "y_m": "21/1",
        "vx_mps": "1/2",
        "vy_mps": "0/1",
    }
    assert bundle["provenance"]["inferred_from_measurements"] is True
    assert bundle["provenance"]["proposal_origin"] == "prefix_measurement_derived"
    assert bundle["provenance"]["measurement_exact"] is False
    _assert_no_floats(bundle)

    # Verify compatibility with frozen RTON-toy.1.1 strict parsers
    phys_exact.config(bundle["config"])
    for w in bundle["worlds"]:
        phys_exact.world(w)


def test_frozen_mapping_proxy_input_supported() -> None:
    raw = _make_synthetic_prefix()
    frozen = MappingProxyType({k: v for k, v in raw.items()})
    bundle = build_worlds(frozen, "2/5")
    assert bundle["status"] == STATUS_READY
    assert bundle["horizon_s"] == "2/5"
    assert bundle["provenance"]["quantization"]["propagated_horizon_bound_m"] == "7/1000"
    _assert_no_floats(bundle)


@pytest.mark.parametrize(
    "z,expected",
    [
        (Fraction(1, 200), Fraction(0, 1)),
        (Fraction(3, 200), Fraction(1, 50)),
        (Fraction(-1, 200), Fraction(0, 1)),
        (Fraction(-3, 200), Fraction(-1, 50)),
        (Fraction(-5, 200), Fraction(-1, 50)),
        (Fraction(-7, 200), Fraction(-1, 25)),
        (Fraction(5, 200), Fraction(1, 50)),
    ],
)
def test_negative_and_positive_half_ties(z: Fraction, expected: Fraction) -> None:
    assert quantize_lattice(z, Fraction(1, 100)) == expected
    assert round_ties_even(Fraction(-1, 2)) == 0
    assert round_ties_even(Fraction(-3, 2)) == -2
    assert round_ties_even(Fraction(-5, 2)) == -2


def test_negative_half_ties_end_to_end_in_build_worlds() -> None:
    # Position x = -1/200 -> rounds ties-to-even to 0/1; x = -3/200 -> -1/50.
    # Velocity vx = -5/200 -> -1/50; vy = -7/200 -> -1/25.
    prefix = _make_synthetic_prefix(
        anchor_positions={
            "home_1": (Fraction(-1, 200), Fraction(-3, 200)),
            "home_2": (Fraction(15, 1), Fraction(20, 1)),
            "home_3": (Fraction(20, 1), Fraction(25, 1)),
            "away_1": (Fraction(30, 1), Fraction(20, 1)),
            "away_2": (Fraction(35, 1), Fraction(25, 1)),
        },
        velocities={
            "home_1": (Fraction(-5, 200), Fraction(-7, 200)),
            "home_2": (Fraction(0, 1), Fraction(0, 1)),
            "home_3": (Fraction(0, 1), Fraction(0, 1)),
            "away_1": (Fraction(0, 1), Fraction(0, 1)),
            "away_2": (Fraction(0, 1), Fraction(0, 1)),
        },
    )
    bundle = build_worlds(prefix, "1/1")
    assert bundle["status"] == STATUS_READY
    assert bundle["nominal_states"]["home_1"] == {
        "x_m": "0/1",
        "y_m": "-1/50",
        "vx_mps": "-1/50",
        "vy_mps": "-1/25",
    }
    res = bundle["provenance"]["quantization"]["per_player_residuals"]["home_1"]
    assert res == {
        "dx_m": "1/200",
        "dy_m": "-1/200",
        "dvx_mps": "1/200",
        "dvy_mps": "-1/200",
    }


def test_irregular_actual_dt_cv_extraction() -> None:
    # Irregular timestamps <= 100/1; target_t0 = 499/5 = 99.80.
    # Latest <= 99.80 is 9979/100 (lag 1/100 <= 1/25); latest <= 100 is 100/1.
    # Actual dt = 100/1 - 9979/100 = 21/100 (NOT rounded to 1/5!).
    # Velocity (105/100, 0) / (21/100) = (5/1, 0). If erroneously divided by 1/5, would be 21/4 = 5.25!
    ts = [
        Fraction(9972, 100),
        Fraction(9975, 100),
        Fraction(9979, 100),
        Fraction(9984, 100),
        Fraction(9991, 100),
        Fraction(9996, 100),
        Fraction(100, 1),
    ]
    prefix = _make_synthetic_prefix(
        timestamps=ts,
        velocities={
            "home_1": (Fraction(5, 1), Fraction(0, 1)),
            "home_2": (Fraction(0, 1), Fraction(0, 1)),
            "home_3": (Fraction(0, 1), Fraction(0, 1)),
            "away_1": (Fraction(0, 1), Fraction(0, 1)),
            "away_2": (Fraction(0, 1), Fraction(0, 1)),
        },
    )
    bundle = build_worlds(prefix, "2/1")
    assert bundle["status"] == STATUS_READY
    times_info = bundle["provenance"]["estimator_sample_times"]
    assert times_info == {
        "t0_s": "9979/100",
        "t1_s": "100/1",
        "dt_s": "21/100",
        "target_t0_s": "499/5",
        "lag_t1_s": "0/1",
        "lag_t0_s": "1/100",
    }
    assert bundle["nominal_states"]["home_1"]["vx_mps"] == "5/1"
    assert bundle["worlds"][0]["player_paths"]["home_1"] == [["0/1", "10/1", "20/1"], ["2/1", "20/1", "20/1"]]


def test_exact_nine_worlds_ordering_focal_shared_and_opponent_shifts() -> None:
    prefix = _make_synthetic_prefix()
    bundle = build_worlds(prefix, "2/1")
    assert bundle["status"] == STATUS_READY
    worlds = bundle["worlds"]
    expected_shifts = [
        ("nominal", Fraction(0), Fraction(0), Fraction(0), Fraction(0)),
        ("pos_px", Fraction(1, 4), Fraction(0), Fraction(0), Fraction(0)),
        ("pos_nx", Fraction(-1, 4), Fraction(0), Fraction(0), Fraction(0)),
        ("pos_py", Fraction(0), Fraction(1, 4), Fraction(0), Fraction(0)),
        ("pos_ny", Fraction(0), Fraction(-1, 4), Fraction(0), Fraction(0)),
        ("vel_px", Fraction(0), Fraction(0), Fraction(1, 4), Fraction(0)),
        ("vel_nx", Fraction(0), Fraction(0), Fraction(-1, 4), Fraction(0)),
        ("vel_py", Fraction(0), Fraction(0), Fraction(0), Fraction(1, 4)),
        ("vel_ny", Fraction(0), Fraction(0), Fraction(0), Fraction(-1, 4)),
    ]
    assert [w["id"] for w in worlds] == [s[0] for s in expected_shifts]

    nom_paths = worlds[0]["player_paths"]
    for w, (wid, dx, dy, dvx, dvy) in zip(worlds, expected_shifts):
        assert w["id"] == wid
        assert w["complete"] is True
        assert w["quality_ok"] is True
        for pid, team in prefix["roster"].items():
            path = w["player_paths"][pid]
            assert len(path) == 2
            for knot in path:
                assert len(knot) == 3
                for coord in knot:
                    _assert_canonical_str(coord)
            assert path[0][0] == "0/1"
            assert path[1][0] == "2/1"
            if team == "home":
                assert path == nom_paths[pid]
            else:
                st = bundle["nominal_states"][pid]
                x0 = Fraction(st["x_m"]) + dx
                y0 = Fraction(st["y_m"]) + dy
                vx = Fraction(st["vx_mps"]) + dvx
                vy = Fraction(st["vy_mps"]) + dvy
                assert path[0] == ["0/1", _fmt(x0), _fmt(y0)]
                assert path[1] == ["2/1", _fmt(x0 + 2 * vx), _fmt(y0 + 2 * vy)]


def test_stale_data_rejected() -> None:
    # Case 1: Latest sample lags cutoff by 2/25 > 1/25
    stale_anchor = _make_synthetic_prefix(
        timestamps=[Fraction(9964, 100) + Fraction(i, 25) for i in range(8)],
        cutoff_s=Fraction(100, 1),
    )
    res1 = build_worlds(stale_anchor, "1/1")
    assert res1["status"] == STATUS_BLOCKED
    assert "ANCHOR_SAMPLE_LAG_EXCEEDED" in res1["reason_codes"]
    assert res1["worlds"] == []

    # Case 2: Prior sample <= cutoff - 1/5 lags target by > 1/25
    # cutoff = 100, target_t0 = 99.80. Place samples at [99.75, 99.81, 99.85, 99.90, 99.95, 100.00]
    # Latest <= 99.80 is 99.75 (lag 0.05 = 1/20 > 1/25)
    stale_prior = _make_synthetic_prefix(
        timestamps=[
            Fraction(9975, 100),
            Fraction(9981, 100),
            Fraction(9985, 100),
            Fraction(9990, 100),
            Fraction(9995, 100),
            Fraction(100, 1),
        ],
        cutoff_s=Fraction(100, 1),
    )
    res2 = build_worlds(stale_prior, "1/1")
    assert res2["status"] == STATUS_BLOCKED
    assert "PRIOR_SAMPLE_LAG_EXCEEDED" in res2["reason_codes"]


def test_blocked_real_sources_and_invalid_inputs() -> None:
    # Real source kinds / match IDs blocked
    for bad_kind in ("idsse", "metrica", "real_idsse_xml", "real_raw_xml"):
        p = _make_synthetic_prefix()
        p["source_kind"] = bad_kind
        res = build_worlds(p, "1/1")
        assert res["status"] == STATUS_BLOCKED
        assert res["worlds"] == []

    p_real_id = _make_synthetic_prefix()
    p_real_id["match_id"] = "DFL-MAT-J03WMX"
    assert build_worlds(p_real_id, "1/1")["status"] == STATUS_BLOCKED

    p_real_prov = _make_synthetic_prefix()
    p_real_prov["source_provenance"]["derived_from_real_match"] = True
    assert build_worlds(p_real_prov, "1/1")["status"] == STATUS_BLOCKED

    # Invalid horizon / float / bool / noncanonical
    valid = _make_synthetic_prefix()
    for bad_h in (1.0, True, "2/4", "0/1", "-1/1", "1", None):
        assert build_worlds(valid, bad_h)["status"] == STATUS_BLOCKED

    # Invalid roster: single team, missing player in frame, missing holder
    p_one_team = _make_synthetic_prefix()
    p_one_team["roster"] = {k: "home" for k in p_one_team["roster"]}
    assert build_worlds(p_one_team, "1/1")["status"] == STATUS_BLOCKED

    p_missing_opp = _make_synthetic_prefix()
    del p_missing_opp["frames"][2]["players"]["away_2"]
    assert build_worlds(p_missing_opp, "1/1")["status"] == STATUS_BLOCKED

    p_no_holder = _make_synthetic_prefix()
    p_no_holder["holder_id"] = None
    assert build_worlds(p_no_holder, "1/1")["status"] == STATUS_BLOCKED

    # Invalid cutoff / future frame / event leakage / non-chronological / period mismatch
    p_bad_cutoff = _make_synthetic_prefix()
    p_bad_cutoff["cutoff_s"] = "200/2"
    assert build_worlds(p_bad_cutoff, "1/1")["status"] == STATUS_BLOCKED

    p_future = _make_synthetic_prefix()
    p_future["frames"][-1]["t_s"] = "2501/25"
    res_fut = build_worlds(p_future, "1/1")
    assert res_fut["status"] == STATUS_BLOCKED
    assert "FUTURE_INPUT_DETECTED" in res_fut["reason_codes"]

    p_events = _make_synthetic_prefix()
    p_events["events"] = [{"t_s": "101/1"}]
    assert build_worlds(p_events, "1/1")["status"] == STATUS_BLOCKED

    p_period = _make_synthetic_prefix()
    p_period["frames"][1]["period"] = "2"
    assert build_worlds(p_period, "1/1")["status"] == STATUS_BLOCKED

    # Quality / context false flags cannot be forced
    p_bad_qual = _make_synthetic_prefix()
    p_bad_qual["context"]["prefix_quality"]["prefix_quality_ok"] = False
    assert build_worlds(p_bad_qual, "1/1")["status"] == STATUS_BLOCKED

    # Gross step spike (> 15 m/s) caught by frozen kinematics diagnostics even if flag spoofed True
    p_spike = _make_synthetic_prefix()
    p_spike["frames"][-1]["players"]["away_1"]["x_m"] = "80/1"  # 50 m in 0.04 s
    assert build_worlds(p_spike, "1/1")["status"] == STATUS_BLOCKED

    # Delimiter rejection in anchor_key
    p_delim = _make_synthetic_prefix()
    p_delim["match_id"] = "bad|match"
    assert build_worlds(p_delim, "1/1")["status"] == STATUS_BLOCKED
    with pytest.raises(ValueError):
        encode_anchor_key("a|b", "1", "100")

    # Rational parser rejects floats, bools, -0/1, noncanonical
    for bad_tok in (0.5, True, "-0/1", "2/4", "+1/2", "1", "0.5"):
        with pytest.raises(ValueError):
            parse_canonical_rational(bad_tok)


def test_permutation_invariance_source_digest_and_non_mutation() -> None:
    p1 = _make_synthetic_prefix()
    p1_snapshot = copy.deepcopy(p1)

    # Permute dictionary key orders across roster, players, context, source_provenance
    p2 = copy.deepcopy(p1)
    p2["roster"] = dict(reversed(list(p1["roster"].items())))
    p2["context"] = dict(reversed(list(p1["context"].items())))
    p2["source_provenance"] = dict(reversed(list(p1["source_provenance"].items())))
    for fr in p2["frames"]:
        fr["players"] = dict(reversed(list(fr["players"].items())))

    assert compute_prefix_digest(p1) == compute_prefix_digest(p2)

    b1 = build_worlds(p1, "1/1")
    b2 = build_worlds(p2, "1/1")
    assert p1 == p1_snapshot  # input never mutated
    assert json.dumps(b1, sort_keys=True) == json.dumps(b2, sort_keys=True)


def test_1cm_focal_perturbation_collapse_limitation() -> None:
    """Verify why focal-team paths are fixed across worlds (1 cm perturbation collapses positive holds)."""
    bundle = build_worlds(_make_synthetic_prefix(), "1/1")
    assert bundle["status"] == STATUS_READY
    # Simulate a held path for home_2 over [1/5, 2/5] using nominal ball path vs 1/100 m shifted holder
    nom_path = bundle["worlds"][0]["player_paths"]["home_2"]
    x0 = Fraction(nom_path[0][1])
    y0 = Fraction(nom_path[0][2])
    x1 = Fraction(nom_path[1][1])
    y1 = Fraction(nom_path[1][2])
    ball_knots = [(Fraction(0), x0, y0), (Fraction(1), x1, y1)]

    # Unperturbed focal path holds exact equality on [1/5, 2/5]
    ok_res = phys_certified.check_control(
        ball_knots,
        [(Fraction(0), x0, y0), (Fraction(1), x1, y1)],
        {"away_1": [(Fraction(0), Fraction(30), Fraction(20)), (Fraction(1), Fraction(30), Fraction(20))]},
        Fraction(1, 5),
        Fraction(2, 5),
        Fraction(1, 2),
    )
    assert ok_res["status"] == "VALID"

    # Perturb held focal player by 1 cm (1/100 m): positive hold fails exact ball==holder equality
    collapsed_res = phys_certified.check_control(
        ball_knots,
        [(Fraction(0), x0 + Fraction(1, 100), y0), (Fraction(1), x1 + Fraction(1, 100), y1)],
        {"away_1": [(Fraction(0), Fraction(30), Fraction(20)), (Fraction(1), Fraction(30), Fraction(20))]},
        Fraction(1, 5),
        Fraction(2, 5),
        Fraction(1, 2),
    )
    assert collapsed_res["status"] == "INVALID"
    assert "1cm_focal_perturbation_collapse_avoided_by_focal_sharing_not_empirical_robustness" in (
        bundle["provenance"]["sensitivity_design"]["limitations"]
    )


def test_r08d_acceptance_fixtures_and_sensitivity_validator() -> None:
    """Verify both R08-D 11v11 fixtures produce valid bundles passing validate_sensitivity_worlds."""
    for builder in (build_synth_idsse_conditional_11v11, build_synth_strict_confirmed_11v11):
        prefix = builder()
        bundle = build_worlds(prefix, "1/1")
        assert bundle["status"] == STATUS_READY
        _assert_no_floats(bundle)
        ok, errs = validate_sensitivity_worlds(
            bundle["worlds"],
            roster=bundle["config"]["roster"],
            focal_team=bundle["config"]["roster"][bundle["holder_id"]],
            horizon=Fraction(1, 1),
        )
        assert ok, f"validate_sensitivity_worlds failed: {errs}"

