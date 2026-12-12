"""Independently derived synthetic fixture bank for RTON empirical acceptance.

Strictly synthetic fixtures only: zero real tracking data reads, zero network,
zero imports from moving R08-B/C modules.
"""

from __future__ import annotations

import copy
from fractions import Fraction
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from v3.rton.empirical.acceptance import ADDITIVE_PREFIX_SCHEMA_VERSION
from v3.rton.empirical.acceptance.validators import (
    EXPECTED_NINE_WORLD_SHIFTS,
    compute_canonical_plan_id,
    format_canonical_rational,
)


def make_11v11_roster() -> Dict[str, str]:
    """Return deterministic synthetic 11v11 roster mapping player_id -> team_id."""
    roster: Dict[str, str] = {}
    for i in range(1, 12):
        roster[f"H{i:02d}"] = "home"
    for i in range(1, 12):
        roster[f"A{i:02d}"] = "away"
    return roster


def make_compact_roster() -> Dict[str, str]:
    """Return compact synthetic 3v2 roster for analytic geometry fixtures."""
    return {
        "H01": "home",
        "H02": "home",
        "H03": "home",
        "A01": "away",
        "A02": "away",
    }


def _rational_str(val: Fraction | int) -> str:
    q = Fraction(val)
    return format_canonical_rational(q)


def _make_clean_8frame_prefix_frames(
    roster: Mapping[str, str],
    *,
    period: str = "1",
    start_frame_id: int = 1243,
    anchor_t: Fraction = Fraction(50, 1),
    dt: Fraction = Fraction(1, 25),
    n_frames: int = 8,
    base_positions: Mapping[str, Tuple[Fraction, Fraction]] | None = None,
    velocities: Mapping[str, Tuple[Fraction, Fraction]] | None = None,
    ball_pos: Tuple[Fraction, Fraction] = (Fraction(0, 1), Fraction(0, 1)),
    ball_z: Fraction = Fraction(2, 25),
    ball_in_play: str = "active",
) -> List[Dict[str, Any]]:
    """Generate n_frames (default 8 at 0.04 s = 0.28 s span) clean synthetic frames."""
    sorted_pids = sorted(roster.keys())
    frames: List[Dict[str, Any]] = []
    t_start = anchor_t - (n_frames - 1) * dt
    for idx in range(n_frames):
        t_cur = t_start + idx * dt
        rel_t = t_cur - anchor_t  # <= 0, 0 at final frame
        players: Dict[str, Dict[str, Any]] = {}
        for p_idx, pid in enumerate(sorted_pids):
            if base_positions and pid in base_positions:
                bx, by = base_positions[pid]
            else:
                team = roster[pid]
                bx = Fraction(p_idx * 3 - 30, 1) if team == "home" else Fraction(p_idx * 3 + 5, 1)
                by = Fraction((p_idx % 5) * 4 - 8, 1)
            vx, vy = velocities[pid] if (velocities and pid in velocities) else (Fraction(1, 1), Fraction(0, 1))
            px = bx + vx * rel_t
            py = by + vy * rel_t
            players[pid] = {
                "x_m": _rational_str(px),
                "y_m": _rational_str(py),
                "xy_valid": True,
            }
        frames.append(
            {
                "source_frame_id": str(start_frame_id + idx),
                "period": period,
                "t_s": _rational_str(t_cur),
                "players": players,
                "ball": {
                    "x_m": _rational_str(ball_pos[0]),
                    "y_m": _rational_str(ball_pos[1]),
                    "z_m": _rational_str(ball_z),
                    "xy_valid": True,
                    "in_play": ball_in_play,
                    "conflict": False,
                },
            }
        )
    return frames


def build_synth_idsse_conditional_11v11() -> Dict[str, Any]:
    """Valid synthetic ``rton.empirical.prefix.v1`` fixture modeling IDSSE conditional tier."""
    roster = make_11v11_roster()
    base_pos = {"H01": (Fraction(0, 1), Fraction(0, 1)), "H02": (Fraction(5, 1), Fraction(0, 1)), "H03": (Fraction(10, 1), Fraction(0, 1))}
    vel = {pid: (Fraction(1, 1), Fraction(0, 1)) if roster[pid] == "home" else (Fraction(0, 1), Fraction(0, 1)) for pid in roster}
    frames = _make_clean_8frame_prefix_frames(
        roster,
        period="1",
        start_frame_id=1243,
        anchor_t=Fraction(50, 1),
        base_positions=base_pos,
        velocities=vel,
        ball_pos=(Fraction(0, 1), Fraction(0, 1)),
        ball_z=Fraction(2, 25),
        ball_in_play="active",
    )
    return {
        "schema_version": ADDITIVE_PREFIX_SCHEMA_VERSION,
        "source_kind": "synthetic_fixture",
        "match_id": "synth_idsse_conditional_01",
        "period": "1",
        "source_frame_id": "1250",
        "cutoff_s": "50/1",
        "roster": roster,
        "holder_id": "H01",
        "cohort": "assumption_conditional_context_unknown",
        "eligibility": "ELIGIBLE",
        "context": {
            "assumption_conditional": True,
            "conditional_tier": "idsse_partial_context_grounded",
            "pitch_status": "provider_documented",
            "pitch_dimensions_m": ["105/1", "68/1"],
            "ball_z_status": "ground_confirmed",
            "ball_z_m": "2/25",
            "ball_in_play_status": "active",
            "roster_membership_status": "unknown",
            "on_pitch_provenance": "explicit_synthetic_declared_11v11",
            "attack_direction_status": "unknown",
            "holder_assumption_status": "explicit_synthetic_hypothetical_holder",
        },
        "frames": frames,
        "source_provenance": {
            "fixture_id": "SYNTH_IDSSE_CONDITIONAL_11V11",
            "future_information_used": False,
            "events_exposed": False,
            "derived_from_real_match": False,
        },
        "reason_codes": [
            "ELIGIBLE_ASSUMPTION_CONDITIONAL_IDSSE_PARTIAL",
            "ROSTER_MEMBERSHIP_UNKNOWN",
            "ATTACK_DIRECTION_UNKNOWN",
        ],
    }


def build_synth_strict_confirmed_11v11() -> Dict[str, Any]:
    """Valid synthetic ``rton.empirical.prefix.v1`` fixture with full confirmed metadata."""
    base = build_synth_idsse_conditional_11v11()
    base["match_id"] = "synth_strict_confirmed_01"
    base["source_frame_id"] = "2507"
    base["cutoff_s"] = "100/1"
    base["cohort"] = "strict_context_confirmed"
    base["frames"] = _make_clean_8frame_prefix_frames(
        base["roster"],
        period="1",
        start_frame_id=2500,
        anchor_t=Fraction(100, 1),
    )
    base["context"] = {
        "assumption_conditional": False,
        "conditional_tier": "none",
        "pitch_status": "provider_documented",
        "pitch_dimensions_m": ["105/1", "68/1"],
        "ball_z_status": "ground_confirmed",
        "ball_z_m": "1/20",
        "ball_in_play_status": "active",
        "roster_membership_status": "provider_documented",
        "on_pitch_provenance": "provider_documented_active_set",
        "attack_direction_status": "provider_documented",
        "holder_assumption_status": "synthetic_confirmed_holder",
    }
    base["source_provenance"]["fixture_id"] = "SYNTH_STRICT_CONFIRMED_11V11"
    base["reason_codes"] = ["ELIGIBLE_STRICT_CONTEXT_CONFIRMED"]
    return base


def get_adversarial_prefix_cases() -> Dict[str, Dict[str, Any]]:
    """Return dictionary of negative/adversarial prefix fixtures keyed by case name."""
    valid = build_synth_idsse_conditional_11v11()

    malformed_source = copy.deepcopy(valid)
    malformed_source["source_kind"] = "real_raw_xml"

    future_frame = copy.deepcopy(valid)
    future_frame["frames"][-1]["t_s"] = "1251/25"  # 50.04 > cutoff 50/1

    dual_cutoff_mismatch = copy.deepcopy(valid)
    dual_cutoff_mismatch["source_frame_id"] = "9999"

    float_coord = copy.deepcopy(valid)
    float_coord["frames"][0]["players"]["H01"]["x_m"] = 0.0  # float forbidden

    unreduced_rational = copy.deepcopy(valid)
    unreduced_rational["cutoff_s"] = "100/2"  # unreduced

    event_leak = copy.deepcopy(valid)
    event_leak["events"] = [{"type": "Pass", "t_s": "51/1"}]

    missing_player = copy.deepcopy(valid)
    del missing_player["frames"][3]["players"]["A11"]

    gross_spike = copy.deepcopy(valid)
    # Move A01 by 1.5 m in 0.04 s on final frame -> 37.5 m/s > 15.0 m/s
    gross_spike["frames"][-1]["players"]["A01"]["x_m"] = "200/1"

    blocked_real = {
        "schema_version": ADDITIVE_PREFIX_SCHEMA_VERSION,
        "source_kind": "real_idsse_xml",
        "match_id": "DFL-MAT-J03WMX",
        "period": "1",
        "source_frame_id": "1250",
        "cutoff_s": "50/1",
        "roster": valid["roster"],
        "holder_id": None,
        "cohort": "excluded_ineligible",
        "eligibility": "BLOCKED",
        "context": {"assumption_conditional": True, "real_source_blocked": True},
        "frames": [],
        "source_provenance": {
            "future_information_used": False,
            "events_exposed": False,
            "admission_status": "BLOCKED_EVALUATION",
        },
        "reason_codes": ["BLOCKED_EVALUATION"],
    }

    return {
        "malformed_source": malformed_source,
        "future_frame": future_frame,
        "dual_cutoff_mismatch": dual_cutoff_mismatch,
        "float_coord": float_coord,
        "unreduced_rational": unreduced_rational,
        "event_leak": event_leak,
        "missing_player": missing_player,
        "gross_spike": gross_spike,
        "blocked_real": blocked_real,
    }


def build_provisional_toy_config(
    roster: Mapping[str, str],
    *,
    horizon: Fraction = Fraction(1, 1),
    max_pair_checks: int = 64,
) -> Dict[str, Any]:
    """Build exact rational frozen RTON-toy.1.1 config dict."""
    return {
        "horizon": format_canonical_rational(horizon),
        "contact_radius": "1/2",
        "capture_speed_limit": "12/1",
        "min_dwell": "1/5",
        "roster": dict(roster),
        "max_pair_checks": max_pair_checks,
    }


def build_nine_sensitivity_worlds(
    nominal_cv_paths: Mapping[str, Tuple[Tuple[Fraction, Fraction], Tuple[Fraction, Fraction]]],
    roster: Mapping[str, str],
    *,
    focal_team: str = "home",
    horizon: Fraction = Fraction(1, 1),
) -> List[Dict[str, Any]]:
    """Build exact 9 ordered CV worlds: shared focal paths + opponent-only shifts.

    nominal_cv_paths maps player_id -> ((x0, y0), (vx, vy)).
    """
    h_str = format_canonical_rational(horizon)
    worlds: List[Dict[str, Any]] = []
    for label, shift_kind, dx_shift, dy_shift in EXPECTED_NINE_WORLD_SHIFTS:
        player_paths: Dict[str, List[List[str]]] = {}
        for pid, team in sorted(roster.items()):
            (x0, y0), (vx, vy) = nominal_cv_paths[pid]
            if team == focal_team or shift_kind == "nominal":
                px0, py0, pvx, pvy = x0, y0, vx, vy
            elif shift_kind == "position":
                px0, py0, pvx, pvy = x0 + dx_shift, y0 + dy_shift, vx, vy
            else:
                px0, py0, pvx, pvy = x0, y0, vx + dx_shift, vy + dy_shift
            px1 = px0 + pvx * horizon
            py1 = py0 + pvy * horizon
            player_paths[pid] = [
                ["0/1", format_canonical_rational(px0), format_canonical_rational(py0)],
                [h_str, format_canonical_rational(px1), format_canonical_rational(py1)],
            ]
        worlds.append(
            {
                "id": f"w_{label}",
                "complete": True,
                "quality_ok": True,
                "player_paths": player_paths,
            }
        )
    return worlds


def _make_plan(
    *,
    initial_holder: str,
    ball_path: Sequence[Sequence[str]],
    passes: Sequence[Mapping[str, str]],
) -> Dict[str, Any]:
    payload = {
        "initial_holder": initial_holder,
        "ball_path": [list(k) for k in ball_path],
        "passes": [dict(p) for p in passes],
    }
    _, plan_id = compute_canonical_plan_id(payload)
    return {"id": plan_id, **payload}


def build_hand_derived_two_pass_case() -> Dict[str, Any]:
    """Hand-derived valid two-pass case A=(0,0) -> B=(1,0) -> C=(2,0) across 9 worlds."""
    roster = make_compact_roster()
    nominal_cv = {
        "H01": ((Fraction(0), Fraction(0)), (Fraction(0), Fraction(0))),
        "H02": ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0))),
        "H03": ((Fraction(2), Fraction(0)), (Fraction(0), Fraction(0))),
        "A01": ((Fraction(100), Fraction(100)), (Fraction(0), Fraction(0))),
        "A02": ((Fraction(100), Fraction(-100)), (Fraction(0), Fraction(0))),
    }
    config = build_provisional_toy_config(roster, horizon=Fraction(1, 1), max_pair_checks=64)
    worlds = build_nine_sensitivity_worlds(nominal_cv, roster, focal_team="home", horizon=Fraction(1, 1))
    plan = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["2/5", "1/1", "0/1"],
            ["3/5", "2/1", "0/1"],
            ["1/1", "2/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H03", "release": "2/5", "receive": "3/5"},
        ],
    )
    return {"roster": roster, "config": config, "worlds": worlds, "plan": plan, "nominal_cv": nominal_cv}


def build_return_pass_c_equals_a_case() -> Dict[str, Any]:
    """Valid 2-pass return chain H01 -> H02 -> H01 (C == A allowed)."""
    base = build_hand_derived_two_pass_case()
    plan = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["2/5", "1/1", "0/1"],
            ["3/5", "0/1", "0/1"],
            ["1/1", "0/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H01", "release": "2/5", "receive": "3/5"},
        ],
    )
    return {**base, "plan": plan}


def build_closed_tangent_contact_case() -> Dict[str, Any]:
    """Opponent at (1/2, 1/2) touches flight y=0 at distance 1/2 == contact_radius -> INVALID."""
    roster = make_compact_roster()
    nominal_cv = {
        "H01": ((Fraction(0), Fraction(0)), (Fraction(0), Fraction(0))),
        "H02": ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0))),
        "H03": ((Fraction(2), Fraction(0)), (Fraction(0), Fraction(0))),
        "A01": ((Fraction(1, 2), Fraction(1, 2)), (Fraction(0), Fraction(0))),
        "A02": ((Fraction(50), Fraction(50)), (Fraction(0), Fraction(0))),
    }
    config = build_provisional_toy_config(roster, horizon=Fraction(1, 1), max_pair_checks=16)
    world = build_nine_sensitivity_worlds(nominal_cv, roster, focal_team="home", horizon=Fraction(1, 1))[0]
    plan = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["1/1", "1/1", "0/1"],
        ],
        passes=[{"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"}],
    )
    return {"roster": roster, "config": config, "world": world, "plan": plan}


def build_capture_speed_boundary_cases() -> Dict[str, Dict[str, Any]]:
    """Exact capture_speed_limit=12 boundary: v_rel=12 (VALID) vs v_rel=12+1/20 (INVALID)."""
    roster = make_compact_roster()
    config = build_provisional_toy_config(roster, horizon=Fraction(1, 1), max_pair_checks=16)

    def _case(dist_x: Fraction) -> Dict[str, Any]:
        nominal_cv = {
            "H01": ((Fraction(0), Fraction(0)), (Fraction(0), Fraction(0))),
            "H02": ((dist_x, Fraction(0)), (Fraction(0), Fraction(0))),
            "H03": ((Fraction(20), Fraction(20)), (Fraction(0), Fraction(0))),
            "A01": ((Fraction(100), Fraction(100)), (Fraction(0), Fraction(0))),
            "A02": ((Fraction(100), Fraction(-100)), (Fraction(0), Fraction(0))),
        }
        world = build_nine_sensitivity_worlds(nominal_cv, roster, focal_team="home", horizon=Fraction(1, 1))[0]
        plan = _make_plan(
            initial_holder="H01",
            ball_path=[
                ["0/1", "0/1", "0/1"],
                ["1/5", _rational_str(dist_x), "0/1"],
                ["1/1", _rational_str(dist_x), "0/1"],
            ],
            passes=[{"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"}],
        )
        return {"roster": roster, "config": config, "world": world, "plan": plan}

    return {
        "exact_12_valid": _case(Fraction(12, 5)),          # 12/5 in 1/5 s => speed 12
        "excess_12_plus_eps_invalid": _case(Fraction(12, 5) + Fraction(1, 100)),  # speed 12.05 > 12
    }


def build_dwell_boundary_cases() -> Dict[str, Dict[str, Any]]:
    """Exact min_dwell=1/5 boundary: mid/final dwell == 1/5 (VALID) vs 1/5 - 1/20 (INVALID)."""
    base = build_hand_derived_two_pass_case()
    # Final dwell exactly 1/5: c2 = 4/5 on H = 1 -> 1 - 4/5 = 1/5 (VALID)
    valid_exact = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["2/5", "1/1", "0/1"],
            ["4/5", "2/1", "0/1"],
            ["1/1", "2/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H03", "release": "2/5", "receive": "4/5"},
        ],
    )
    # Mid dwell 3/20 < 1/5: c1 = 1/5, r2 = 7/20 (INVALID)
    short_mid = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["7/20", "1/1", "0/1"],
            ["3/5", "2/1", "0/1"],
            ["1/1", "2/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H03", "release": "7/20", "receive": "3/5"},
        ],
    )
    # Final dwell 3/20 < 1/5: c2 = 17/20 on H = 1 (INVALID)
    short_final = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["2/5", "1/1", "0/1"],
            ["17/20", "2/1", "0/1"],
            ["1/1", "2/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H03", "release": "2/5", "receive": "17/20"},
        ],
    )
    return {
        "exact_dwell_valid": {**base, "plan": valid_exact},
        "short_mid_dwell_invalid": {**base, "plan": short_mid},
        "short_final_dwell_invalid": {**base, "plan": short_final},
    }


def build_focal_perturbation_collapse_cases() -> Dict[str, Any]:
    """Synthetic regression for 1 cm focal perturbation collapse AND R07-D nuance counterexample."""
    roster = make_compact_roster()
    config = build_provisional_toy_config(roster, horizon=Fraction(1, 1), max_pair_checks=64)

    # Case 1: 1 cm (1/100 m) perturbation of held receiver H02 on positive hold [1/5, 1] -> INVALID
    plan_1pass = _make_plan(
        initial_holder="H01",
        ball_path=[["0/1", "0/1", "0/1"], ["1/5", "1/1", "0/1"], ["1/1", "1/1", "0/1"]],
        passes=[{"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"}],
    )
    nom_cv = {
        "H01": ((Fraction(0), Fraction(0)), (Fraction(0), Fraction(0))),
        "H02": ((Fraction(1), Fraction(0)), (Fraction(0), Fraction(0))),
        "H03": ((Fraction(2), Fraction(0)), (Fraction(0), Fraction(0))),
        "A01": ((Fraction(100), Fraction(100)), (Fraction(0), Fraction(0))),
        "A02": ((Fraction(100), Fraction(-100)), (Fraction(0), Fraction(0))),
    }
    nominal_world = build_nine_sensitivity_worlds(nom_cv, roster, horizon=Fraction(1, 1))[0]

    collapsed_worlds: List[Dict[str, Any]] = [nominal_world]
    for idx in range(1, 9):
        w = copy.deepcopy(nominal_world)
        w["id"] = f"w_focal_1cm_{idx}"
        # Shift H02 x by +/- 1/100 m (1 cm)
        dx = Fraction(1, 100) if idx % 2 == 1 else Fraction(-1, 100)
        x_bad = _rational_str(Fraction(1, 1) + dx)
        w["player_paths"]["H02"] = [["0/1", x_bad, "0/1"], ["1/1", x_bad, "0/1"]]
        collapsed_worlds.append(w)

    # Case 2 (R07-D Nuance Counterexample): release_0 == 0, 1-pass H01 -> H02,
    # H01's VELOCITY varies across all 9 worlds while H01(0)=(0,0) and H02 is unperturbed.
    # Because [0, 0] is a singleton check and H01 is not held on a positive-duration interval,
    # ALL 9 worlds remain VALID (R == VALID)!
    vel_worlds: List[Dict[str, Any]] = []
    for idx in range(9):
        w = copy.deepcopy(nominal_world)
        w["id"] = f"w_h01_vel_only_{idx}"
        vx = Fraction(idx, 10)  # 0, 1/10, ..., 8/10 m/s
        w["player_paths"]["H01"] = [["0/1", "0/1", "0/1"], ["1/1", _rational_str(vx), "0/1"]]
        vel_worlds.append(w)

    return {
        "config": config,
        "plan": plan_1pass,
        "collapse_worlds": collapsed_worlds,      # nominal VALID, 8/9 perturbed INVALID -> E=VALID, R=INVALID
        "all_bad_collapse_worlds": collapsed_worlds[1:],  # 0/8 valid -> E=INVALID, R=INVALID
        "r07d_nuance_vel_worlds": vel_worlds,     # 9/9 VALID -> E=VALID, R=VALID
    }


def build_canonical_key_and_endpoint_dedup_plans() -> Dict[str, Any]:
    """Plans testing collinear knot normalization and endpoint dedup within first-action group."""
    base = build_hand_derived_two_pass_case()
    # Plan A: standard 2-pass c2 = 3/5 -> terminal (2, 0)
    plan_a = base["plan"]
    # Plan B: collinear redundant knot at (1/10, 1/2, 0) on first flight + c2 = 3/5
    plan_b = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/10", "1/2", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["2/5", "1/1", "0/1"],
            ["3/5", "2/1", "0/1"],
            ["1/1", "2/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H03", "release": "2/5", "receive": "3/5"},
        ],
    )
    # Plan C: same first action, DIFFERENT second receive c2 = 4/5, SAME terminal (2, 0)
    plan_c = _make_plan(
        initial_holder="H01",
        ball_path=[
            ["0/1", "0/1", "0/1"],
            ["1/5", "1/1", "0/1"],
            ["2/5", "1/1", "0/1"],
            ["4/5", "2/1", "0/1"],
            ["1/1", "2/1", "0/1"],
        ],
        passes=[
            {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
            {"passer": "H02", "receiver": "H03", "release": "2/5", "receive": "4/5"},
        ],
    )
    return {
        **base,
        "plan_a": plan_a,
        "plan_collinear": plan_b,
        "plan_same_endpoint": plan_c,
    }


def build_matched_schedule_and_cap_case() -> Dict[str, Any]:
    """Matched schedule with 1-pass + 2-pass plans x 9 worlds for cap/UNKNOWN testing."""
    base = build_hand_derived_two_pass_case()
    plan_1pass = _make_plan(
        initial_holder="H01",
        ball_path=[["0/1", "0/1", "0/1"], ["1/5", "1/1", "0/1"], ["1/1", "1/1", "0/1"]],
        passes=[{"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"}],
    )
    plan_2pass = base["plan"]
    return {
        "roster": base["roster"],
        "config": base["config"],
        "worlds": base["worlds"],
        "plans": [plan_1pass, plan_2pass],
    }
