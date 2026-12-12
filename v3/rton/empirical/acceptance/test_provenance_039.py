"""Independent synthetic-only tests for R09 provenance & admission guard (provenance_039).

Uses only self-contained literal fixtures and frozen RTON-toy.1.1 APIs.
Zero imports from concurrent/moving R08-B or R09-A/B modules; zero real tracking
file reads; zero network or cache usage.
"""

from __future__ import annotations

import copy
from fractions import Fraction
import pytest

from v3.rton.integration.certified_v1_1 import evaluate_network
from v3.rton.quality_gate.adapter import (
    GATE_REASON_INFERRED_PATH_FORBIDDEN,
    admit_toy_world,
)
from v3.rton.empirical.acceptance.provenance_039 import (
    EXPECTED_WORLD_IDS,
    PROPOSAL_ORIGIN_EXPLICIT_DECLARATION,
    PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
    admit_synthetic_pipeline_bundles,
    build_canonical_anchor_key,
    build_synthetic_admission_approval,
    compute_canonical_plan_id,
    compute_canonical_sha256,
    guard_frozen_quality_gate_handoff,
    load_json_no_duplicate_keys,
    parse_canonical_anchor_key,
    run_post_freeze_lazy_pipeline_gate,
    validate_candidate_bundle_provenance,
    validate_prefix_for_admission,
    validate_world_bundle_provenance,
)

FIXED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"
ISSUED_UTC = "2026-12-09T00:00:00Z"
EVAL_UTC = "2026-12-09T12:00:00Z"
EXPIRES_UTC = "2026-12-10T00:00:00Z"


def _fmt_q(q: Fraction) -> str:
    return f"{q.numerator}/{q.denominator}"


def _make_literal_roster() -> dict:
    return {
        "H01": "home",
        "H02": "home",
        "H03": "home",
        "A01": "away",
        "A02": "away",
    }


def _make_literal_prefix(
    *,
    match_id: str = "synth_r09_01",
    period: str = "1",
    source_frame_id: str = "1250",
    cutoff_s: str = "50/1",
) -> dict:
    """Self-contained literal rton.empirical.prefix.v1 fixture matching R08-B nested context."""
    roster = _make_literal_roster()
    # 8 clean frames at 0.04 s spacing ending at t=50/1, all stationary:
    # H01=(0,0), H02=(1,0), H03=(2,0), A01=(100,100), A02=(100,-100)
    base_coords = {
        "H01": ("0/1", "0/1"),
        "H02": ("1/1", "0/1"),
        "H03": ("2/1", "0/1"),
        "A01": ("100/1", "100/1"),
        "A02": ("100/1", "-100/1"),
    }
    anchor_fid_int = int(source_frame_id) if source_frame_id.isdigit() else 1250
    cutoff_q = Fraction(cutoff_s)
    frames = []
    for idx in range(8):
        t_q = cutoff_q - Fraction(7 - idx, 25)
        fid = str(anchor_fid_int - (7 - idx)) if idx < 7 else source_frame_id
        frames.append(
            {
                "source_frame_id": fid,
                "period": period,
                "t_s": _fmt_q(t_q),
                "players": {
                    pid: {"x_m": xy[0], "y_m": xy[1], "xy_valid": True}
                    for pid, xy in base_coords.items()
                },
                "ball": {
                    "x_m": "0/1",
                    "y_m": "0/1",
                    "z_m": "3/25",
                    "xy_valid": True,
                    "z_valid": True,
                    "in_play": True,
                    "conflict": False,
                },
            }
        )
    return {
        "schema_version": "rton.empirical.prefix.v1",
        "source_kind": "synthetic_fixture",
        "match_id": match_id,
        "period": period,
        "source_frame_id": source_frame_id,
        "cutoff_s": cutoff_s,
        "roster": roster,
        "holder_id": "H01",
        "cohort": "assumption_conditional_context_unknown",
        "eligibility": "ELIGIBLE",
        "context": {
            "conditional_tier": "idsse_partial_context_grounded",
            "explicit_assumptions": {
                "assumption_conditional": True,
                "direction_neutral_euclidean": True,
                "holder_assumption_status": "authoritative_control_absent_hypothetical_only",
            },
            "observed_evidence": {
                "ball_in_play_status": "active",
                "ball_xy_valid": True,
                "ball_z_status": "ground_confirmed",
                "kinematics_api_version": "rton.kinematics.quality.v1",
                "kinematics_certified_trajectory": False,
                "kinematics_diagnostic_only": True,
                "pitch_status": "provider_documented",
            },
            "holder_evidence": {
                "candidate_player_id": "H01",
                "candidate_team_id": "home",
                "exact_distance_sq_m2": "0/1",
                "leakage_free": True,
            },
            "prefix_quality": {
                "certified_trajectory": False,
                "diagnostic_only": True,
                "gross_step_flagged": False,
                "prefix_complete": True,
                "prefix_quality_ok": True,
                "quality_reason_codes": ["OK"],
            },
            "state": {
                "attack_direction_status": "unknown",
                "ball_in_play_status": "active",
                "ball_z_status": "ground_confirmed",
                "pitch_status": "provider_documented",
                "roster_membership_status": "unknown",
            },
        },
        "frames": frames,
        "source_provenance": {
            "source_kind": "synthetic_fixture",
            "derived_from_real_match": False,
            "future_information_used": False,
            "events_exposed": False,
            "observation_encoding_is_physical_truth": False,
            "fixture_id": "LITERAL_SYNTH_R09_01",
        },
        "reason_codes": ["ELIGIBLE_ASSUMPTION_CONDITIONAL_IDSSE_PARTIAL"],
    }


def _make_literal_world_bundle(prefix: dict, horizon_s: str = "1/1") -> dict:
    roster = dict(prefix["roster"])
    anchor_key = build_canonical_anchor_key(
        prefix["match_id"], prefix["period"], prefix["source_frame_id"]
    )
    h_q = Fraction(horizon_s)
    nom_coords = {
        "H01": (Fraction(0), Fraction(0), Fraction(0), Fraction(0)),
        "H02": (Fraction(1), Fraction(0), Fraction(0), Fraction(0)),
        "H03": (Fraction(2), Fraction(0), Fraction(0), Fraction(0)),
        "A01": (Fraction(100), Fraction(100), Fraction(0), Fraction(0)),
        "A02": (Fraction(100), Fraction(-100), Fraction(0), Fraction(0)),
    }
    shifts = {
        "nominal": ("nominal", Fraction(0), Fraction(0)),
        "pos_px": ("position", Fraction(1, 4), Fraction(0)),
        "pos_nx": ("position", Fraction(-1, 4), Fraction(0)),
        "pos_py": ("position", Fraction(0), Fraction(1, 4)),
        "pos_ny": ("position", Fraction(0), Fraction(-1, 4)),
        "vel_px": ("velocity", Fraction(1, 4), Fraction(0)),
        "vel_nx": ("velocity", Fraction(-1, 4), Fraction(0)),
        "vel_py": ("velocity", Fraction(0), Fraction(1, 4)),
        "vel_ny": ("velocity", Fraction(0), Fraction(-1, 4)),
    }
    worlds = []
    for wid in EXPECTED_WORLD_IDS:
        kind, dx, dy = shifts[wid]
        pp = {}
        for pid, team in roster.items():
            x0, y0, vx, vy = nom_coords[pid]
            if team == "away" and kind == "position":
                x0, y0 = x0 + dx, y0 + dy
            elif team == "away" and kind == "velocity":
                vx, vy = vx + dx, vy + dy
            pp[pid] = [
                ["0/1", _fmt_q(x0), _fmt_q(y0)],
                [horizon_s, _fmt_q(x0 + vx * h_q), _fmt_q(y0 + vy * h_q)],
            ]
        worlds.append(
            {
                "id": wid,
                "complete": True,
                "quality_ok": True,
                "player_paths": pp,
            }
        )
    return {
        "schema_version": "rton.empirical.world_bundle.v1",
        "status": "PROPOSALS_READY",
        "reason_codes": ["PROPOSALS_READY"],
        "anchor_key": anchor_key,
        "horizon_s": horizon_s,
        "holder_id": prefix["holder_id"],
        "config": {
            "horizon": horizon_s,
            "contact_radius": "1/2",
            "capture_speed_limit": "12/1",
            "min_dwell": "1/5",
            "roster": roster,
            "max_pair_checks": 576,
        },
        "worlds": worlds,
        "nominal_states": {
            pid: {
                "x_m": _fmt_q(vals[0]),
                "y_m": _fmt_q(vals[1]),
                "vx_mps": _fmt_q(vals[2]),
                "vy_mps": _fmt_q(vals[3]),
            }
            for pid, vals in nom_coords.items()
        },
        "provenance": {
            "source_kind": "synthetic_fixture",
            "derived_from_real_match": False,
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
            "future_information_used": False,
            "events_exposed": False,
            "source_prefix_digest_sha256": compute_canonical_sha256(prefix),
            "diagnostics": {
                "api_version": "rton.kinematics.quality.v1",
                "diagnostic_only": True,
                "certified_trajectory": False,
                "complete": True,
                "quality_ok": True,
            },
        },
    }


def _make_literal_candidate_bundle(world_bundle: dict, *, empty_plans: bool = False) -> dict:
    plans = []
    if not empty_plans:
        payload = {
            "initial_holder": "H01",
            "ball_path": [
                ["0/1", "0/1", "0/1"],
                ["1/5", "1/1", "0/1"],
                ["2/5", "1/1", "0/1"],
                ["3/5", "2/1", "0/1"],
                ["1/1", "2/1", "0/1"],
            ],
            "passes": [
                {"passer": "H01", "receiver": "H02", "release": "0/1", "receive": "1/5"},
                {"passer": "H02", "receiver": "H03", "release": "2/5", "receive": "3/5"},
            ],
        }
        _, pid = compute_canonical_plan_id(payload)
        plans.append({"id": pid, **payload})

    return {
        "schema_version": "rton.empirical.candidate_bundle.v1",
        "status": "PROPOSALS_READY",
        "reason_codes": ["PROPOSALS_READY"],
        "plans": plans,
        "ledger": {
            "anchor_key": world_bundle["anchor_key"],
            "horizon_s": world_bundle["horizon_s"],
            "retained_count": len(plans),
            "excluded_count": 0,
        },
        "provenance": {
            "source_kind": "synthetic_fixture",
            "derived_from_real_match": False,
            "proposal_origin": PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
            "inferred_from_measurements": True,
            "proposed_trajectories_are_actual_observations": False,
            "future_information_used": False,
            "anchor_key": world_bundle["anchor_key"],
            "horizon_s": world_bundle["horizon_s"],
            "source_prefix_digest_sha256": world_bundle["provenance"]["source_prefix_digest_sha256"],
            "config_digest_sha256": compute_canonical_sha256(world_bundle["config"]),
            "world_bundle_digest_sha256": compute_canonical_sha256(world_bundle),
        },
    }


def _make_full_valid_bundle(horizon_s: str = "1/1", *, empty_plans: bool = False) -> tuple:
    prefix = _make_literal_prefix()
    wb = _make_literal_world_bundle(prefix, horizon_s=horizon_s)
    cb = _make_literal_candidate_bundle(wb, empty_plans=empty_plans)
    approval = build_synthetic_admission_approval(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approved_by="owner_synthetic_test",
        approved_git_head=FIXED_GIT_HEAD,
        issued_utc=ISSUED_UTC,
        expires_utc=EXPIRES_UTC,
    )
    return prefix, wb, cb, approval


def test_valid_synthetic_five_layer_admission_and_frozen_evaluation() -> None:
    prefix, wb, cb, approval = _make_full_valid_bundle("1/1")
    pre_snap = compute_canonical_sha256([prefix, wb, cb, approval])

    res = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_horizon_s="1/1",
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res["admitted"] is True
    assert res["status"] == "ADMITTED_SYNTHETIC_SCENARIO_ONLY"
    assert res["real_source_blocked"] is True
    assert res["epistemic_scope"] == "exact_toy_conditional_feasibility_on_declared_hypothetical_scenario_only"
    assert res["epistemic_non_claims"]["actual_tracking_truth"] is False
    assert res["epistemic_non_claims"]["empirical_validation"] is False
    assert res["epistemic_non_claims"]["inferred_from_measurements"] is True
    assert compute_canonical_sha256([prefix, wb, cb, approval]) == pre_snap

    # Admitted synthetic declared scenario executes cleanly on frozen RTON-toy.1.1
    net = evaluate_network(cb["plans"], wb["worlds"], wb["config"])
    plan_id = cb["plans"][0]["id"]
    assert net["per_plan"][plan_id]["R_status"] == "VALID"


def test_anchor_key_delimiter_rejection_and_bijection() -> None:
    ak = build_canonical_anchor_key("synth_01", "1", "1250")
    assert ak == "synth_01|1|1250"
    assert parse_canonical_anchor_key(ak) == ("synth_01", "1", "1250")

    for bad_mid in ("bad|id", "bad\nid", " bad", "bad\t"):
        with pytest.raises(ValueError):
            build_canonical_anchor_key(bad_mid, "1", "1250")

    prefix = _make_literal_prefix(match_id="bad|match_id")
    pref_res = validate_prefix_for_admission(prefix)
    assert pref_res["valid"] is False
    assert any("DELIMITER_FORBIDDEN" in rc for rc in pref_res["reason_codes"])


def test_tampering_detection_across_prefix_worlds_plans_and_nominal_states() -> None:
    prefix, wb, cb, approval = _make_full_valid_bundle("1/1")

    # 1. Tamper with prefix after approval & bundle creation
    tampered_prefix = copy.deepcopy(prefix)
    tampered_prefix["frames"][0]["players"]["A01"]["x_m"] = "99/1"
    res_pref = admit_synthetic_pipeline_bundles(
        prefix=tampered_prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_pref["admitted"] is False
    assert "TAMPERED_OR_MISMATCHED_PREFIX_DIGEST" in res_pref["reason_codes"]

    # 2. Tamper with focal path in world 1 (breaks shared focal invariance)
    tampered_wb_focal = copy.deepcopy(wb)
    tampered_wb_focal["worlds"][1]["player_paths"]["H02"] = [["0/1", "101/100", "0/1"], ["1/1", "101/100", "0/1"]]
    res_focal = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=tampered_wb_focal,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_focal["admitted"] is False
    assert any("FOCAL_PATH_NOT_SHARED" in rc for rc in res_focal["reason_codes"])

    # 3. Tamper with nominal_states without updating worlds[0]
    tampered_wb_nom = copy.deepcopy(wb)
    tampered_wb_nom["nominal_states"]["H01"]["vx_mps"] = "1/1"
    res_nom = validate_world_bundle_provenance(tampered_wb_nom, prefix=prefix)
    assert res_nom["valid"] is False
    assert any("NOMINAL_STATE_PATH_TAMPERED_OR_MISMATCHED" in rc for rc in res_nom["reason_codes"])

    # 4. Tamper with candidate ball_path without updating plan id
    tampered_cb = copy.deepcopy(cb)
    tampered_cb["plans"][0]["ball_path"][1][1] = "3/2"
    res_plan = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=tampered_cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_plan["admitted"] is False
    assert "PLAN_0_ID_HASH_MISMATCH" in res_plan["reason_codes"]


def test_stale_and_missing_approval_rejected() -> None:
    prefix, wb, cb, approval = _make_full_valid_bundle("1/1")

    # Missing approval
    res_none = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=None,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_none["admitted"] is False
    assert res_none["status"] == "BLOCKED_EVALUATION"
    assert "MISSING_ADMISSION_APPROVAL" in res_none["reason_codes"]

    # Expired approval
    res_expired = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc="2026-12-10T00:00:01Z",
    )
    assert res_expired["admitted"] is False
    assert res_expired["status"] == "REJECTED_STALE_APPROVAL"
    assert "STALE_EXPIRED_APPROVAL" in res_expired["reason_codes"]

    # Not-yet-effective approval
    res_early = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc="2026-12-08T23:59:59Z",
    )
    assert res_early["admitted"] is False
    assert res_early["status"] == "REJECTED_STALE_APPROVAL"

    # Stale git HEAD
    res_head = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head="0000000000000000000000000000000000000000",
        evaluation_utc=EVAL_UTC,
    )
    assert res_head["admitted"] is False
    assert res_head["status"] == "REJECTED_STALE_APPROVAL"
    assert "STALE_APPROVAL_GIT_HEAD_MISMATCH" in res_head["reason_codes"]

    # Refusal to acknowledge toy-only epistemic boundary
    bad_ack = copy.deepcopy(approval)
    bad_ack["assumptions_acknowledged"]["not_physical_truth"] = False
    res_ack = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=bad_ack,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_ack["admitted"] is False
    assert "REQUIRED_EPISTEMIC_ACK_FALSE:not_physical_truth" in res_ack["reason_codes"]


def test_real_source_bypass_attempts_unconditionally_blocked() -> None:
    prefix, wb, cb, approval = _make_full_valid_bundle("1/1")

    # 1. Real source_kind
    real_pref = copy.deepcopy(prefix)
    real_pref["source_kind"] = "real_idsse_xml"
    res_real_sk = admit_synthetic_pipeline_bundles(
        prefix=real_pref,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_real_sk["admitted"] is False
    assert res_real_sk["status"] == "BLOCKED_EVALUATION"

    # 2. Real match_id masquerading as synthetic_fixture
    masq_pref = _make_literal_prefix(match_id="DFL-MAT-J03WMX")
    res_masq = validate_prefix_for_admission(masq_pref)
    assert res_masq["valid"] is False
    assert res_masq["status"] == "BLOCKED_EVALUATION"
    assert "REAL_SOURCE_BLOCKED_IN_R09" in res_masq["reason_codes"]

    # 3. derived_from_real_match=True
    deriv_pref = copy.deepcopy(prefix)
    deriv_pref["source_provenance"]["derived_from_real_match"] = True
    res_deriv = validate_prefix_for_admission(deriv_pref)
    assert res_deriv["status"] == "BLOCKED_EVALUATION"

    # 4. allow_real_data=True blocked unconditionally in R09
    res_allow = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
        allow_real_data=True,
    )
    assert res_allow["admitted"] is False
    assert res_allow["status"] == "BLOCKED_EVALUATION"
    assert "REAL_DATA_EXECUTION_BLOCKED_IN_R09" in res_allow["reason_codes"]

    # 5. Forged real-data approval scope blocked
    forged_app = copy.deepcopy(approval)
    forged_app["scope"] = "real_data_pilot"
    res_scope = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=cb,
        approval=forged_app,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_scope["admitted"] is False
    assert res_scope["status"] == "BLOCKED_EVALUATION"

    # 6. R08-B BLOCKED tombstone shape (empty roster/frames) cleanly emits BLOCKED_EVALUATION
    blocked_tombstone = {
        "schema_version": "rton.empirical.prefix.v1",
        "source_kind": "synthetic_fixture",
        "match_id": "DFL-MAT-J03WMX",
        "period": "1",
        "source_frame_id": "1250",
        "cutoff_s": "50/1",
        "roster": {},
        "holder_id": None,
        "cohort": "excluded_ineligible",
        "eligibility": "BLOCKED",
        "context": {
            "conditional_tier": "none",
            "observed_evidence": {"blocked": True, "detail": "real backend blocked"},
            "explicit_assumptions": {"real_data_execution_authorized": False},
        },
        "frames": [],
        "source_provenance": {
            "source_kind": "synthetic_fixture",
            "blocked": True,
            "future_information_used": False,
            "events_exposed": False,
        },
        "reason_codes": ["BLOCKED_REAL_DATA_ACCESS"],
    }
    res_tomb = validate_prefix_for_admission(blocked_tombstone)
    assert res_tomb["valid"] is False
    assert res_tomb["status"] == "BLOCKED_EVALUATION"


def test_duplicate_ids_rejected() -> None:
    with pytest.raises(ValueError, match="DUPLICATE_JSON_KEY"):
        load_json_no_duplicate_keys('{"H01": "home", "H01": "away"}')

    prefix, wb, cb, _ = _make_full_valid_bundle("1/1")

    # Duplicate source_frame_id
    dup_fid = copy.deepcopy(prefix)
    dup_fid["frames"][1]["source_frame_id"] = dup_fid["frames"][0]["source_frame_id"]
    res_fid = validate_prefix_for_admission(dup_fid)
    assert res_fid["valid"] is False
    assert any("DUPLICATE_SOURCE_FRAME_ID" in rc for rc in res_fid["reason_codes"])

    # Whitespace-padded player ID
    ws_pref = copy.deepcopy(prefix)
    ws_pref["roster"]["H01 "] = "home"
    res_ws = validate_prefix_for_admission(ws_pref)
    assert res_ws["valid"] is False
    assert any("WHITESPACE_PLAYER_ID_FORBIDDEN" in rc for rc in res_ws["reason_codes"])

    # Duplicate world ID
    dup_wb = copy.deepcopy(wb)
    dup_wb["worlds"][2]["id"] = "pos_px"
    res_wb = validate_world_bundle_provenance(dup_wb, prefix=prefix)
    assert res_wb["valid"] is False
    assert "DUPLICATE_WORLD_ID:pos_px" in res_wb["reason_codes"]

    # Duplicate plan ID
    dup_cb = copy.deepcopy(cb)
    dup_cb["plans"].append(copy.deepcopy(dup_cb["plans"][0]))
    res_cb = validate_candidate_bundle_provenance(dup_cb, world_bundle=wb)
    assert res_cb["valid"] is False
    assert any("DUPLICATE_PLAN_ID" in rc for rc in res_cb["reason_codes"])


def test_incomplete_roster_and_silent_drop_rejected() -> None:
    prefix, wb, _, _ = _make_full_valid_bundle("1/1")

    # Missing opponent in frame 2
    drop_pref = copy.deepcopy(prefix)
    del drop_pref["frames"][2]["players"]["A02"]
    res_drop = validate_prefix_for_admission(drop_pref)
    assert res_drop["valid"] is False
    assert any("INCOMPLETE_ROSTER_IN_FRAME_2" in rc for rc in res_drop["reason_codes"])

    # Undeclared extra player in frame 0
    extra_pref = copy.deepcopy(prefix)
    extra_pref["frames"][0]["players"]["X99"] = {"x_m": "0/1", "y_m": "0/1", "xy_valid": True}
    res_extra = validate_prefix_for_admission(extra_pref)
    assert res_extra["valid"] is False
    assert any("UNDECLARED_PLAYER_IN_FRAME_0" in rc for rc in res_extra["reason_codes"])

    # Missing opponent in world 4 player_paths
    drop_wb = copy.deepcopy(wb)
    del drop_wb["worlds"][4]["player_paths"]["A01"]
    res_wb = validate_world_bundle_provenance(drop_wb, prefix=prefix)
    assert res_wb["valid"] is False
    assert "WORLD_4_ROSTER_MISMATCH" in res_wb["reason_codes"]

    # require_full_11v11 rejects compact 3v2
    res_11 = validate_prefix_for_admission(prefix, require_full_11v11=True)
    assert res_11["valid"] is False
    assert any("ROSTER_NOT_11V11" in rc for rc in res_11["reason_codes"])


def test_mismatched_candidate_and_world_manifests_rejected() -> None:
    prefix, wb, cb, approval = _make_full_valid_bundle("1/1")
    pref_res = validate_prefix_for_admission(prefix)
    wb_res = validate_world_bundle_provenance(wb, prefix=prefix, prefix_validation=pref_res)

    # Mismatched anchor_key in candidate_bundle provenance
    bad_ak = copy.deepcopy(cb)
    bad_ak["provenance"]["anchor_key"] = "other_match|1|1250"
    res_ak = validate_candidate_bundle_provenance(
        bad_ak, world_bundle=wb, world_validation=wb_res, prefix_validation=pref_res
    )
    assert res_ak["valid"] is False
    assert "MANIFEST_MISMATCH_ANCHOR_KEY" in res_ak["reason_codes"]

    # Mismatched world_bundle_digest_sha256
    bad_wbd = copy.deepcopy(cb)
    bad_wbd["provenance"]["world_bundle_digest_sha256"] = "f" * 64
    res_wbd = validate_candidate_bundle_provenance(
        bad_wbd, world_bundle=wb, world_validation=wb_res, prefix_validation=pref_res
    )
    assert res_wbd["valid"] is False
    assert "MANIFEST_MISMATCH_WORLD_BUNDLE_DIGEST" in res_wbd["reason_codes"]

    # Mismatched config_digest_sha256
    bad_cfgd = copy.deepcopy(cb)
    bad_cfgd["provenance"]["config_digest_sha256"] = "0" * 64
    res_cfgd = validate_candidate_bundle_provenance(
        bad_cfgd, world_bundle=wb, world_validation=wb_res, prefix_validation=pref_res
    )
    assert res_cfgd["valid"] is False
    assert "MANIFEST_MISMATCH_CONFIG_DIGEST" in res_cfgd["reason_codes"]

    # Mismatched horizon_s & ledger anchor_key
    bad_h = copy.deepcopy(cb)
    bad_h["provenance"]["horizon_s"] = "2/1"
    bad_h["ledger"]["anchor_key"] = "wrong|1|1250"
    res_h = validate_candidate_bundle_provenance(
        bad_h, world_bundle=wb, world_validation=wb_res, prefix_validation=pref_res
    )
    assert res_h["valid"] is False
    assert "MANIFEST_MISMATCH_HORIZON_S" in res_h["reason_codes"]
    assert "LEDGER_MISMATCH_ANCHOR_KEY" in res_h["reason_codes"]

    # Plan referencing opponent actor
    bad_actor = copy.deepcopy(cb)
    p_mod = {k: v for k, v in bad_actor["plans"][0].items() if k != "id"}
    p_mod["passes"][0]["receiver"] = "A01"
    _, new_pid = compute_canonical_plan_id(p_mod)
    bad_actor["plans"][0] = {"id": new_pid, **p_mod}
    res_actor = validate_candidate_bundle_provenance(
        bad_actor, world_bundle=wb, world_validation=wb_res, prefix_validation=pref_res
    )
    assert res_actor["valid"] is False
    assert "PLAN_0_PASS_0_NON_FOCAL_ACTOR" in res_actor["reason_codes"]

    # Ensure full gate catches mismatch too
    res_full = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=wb,
        candidate_bundle=bad_wbd,
        approval=approval,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_full["admitted"] is False


def test_flags_not_forced_and_unsupported_provenance_rejected() -> None:
    prefix, wb, cb, _ = _make_full_valid_bundle("1/1")

    # 1. Existing prefix_quality_ok=False must fail closed (never forced True)
    bad_pq = copy.deepcopy(prefix)
    bad_pq["context"]["prefix_quality"]["prefix_quality_ok"] = False
    res_pq = validate_prefix_for_admission(bad_pq)
    assert res_pq["valid"] is False
    assert "PREFIX_QUALITY_NOT_OK" in res_pq["reason_codes"]

    # 2. Gross spike (>15 m/s) in frames even when prefix_quality_ok was forged True -> fresh kinematics blocks!
    spike_pref = copy.deepcopy(prefix)
    spike_pref["frames"][-1]["players"]["A01"]["x_m"] = "200/1"
    res_spike = validate_prefix_for_admission(spike_pref, run_fresh_kinematics=True)
    assert res_spike["valid"] is False
    assert "FRESH_KINEMATICS_QUALITY_NOT_OK" in res_spike["reason_codes"]

    # 3. World quality_ok=False or complete=False must fail closed (never forced True)
    bad_w_flag = copy.deepcopy(wb)
    bad_w_flag["worlds"][0]["quality_ok"] = False
    bad_w_flag["worlds"][1]["complete"] = False
    res_wf = validate_world_bundle_provenance(bad_w_flag, prefix=prefix)
    assert res_wf["valid"] is False
    assert "WORLD_0_QUALITY_OK_FALSE" in res_wf["reason_codes"]
    assert "WORLD_1_COMPLETE_FALSE" in res_wf["reason_codes"]

    # 4. Non-bool flag (1 instead of True) rejected
    corrupt_flag = copy.deepcopy(wb)
    corrupt_flag["worlds"][0]["quality_ok"] = 1
    res_cf = validate_world_bundle_provenance(corrupt_flag, prefix=prefix)
    assert res_cf["valid"] is False
    assert "WORLD_0_CORRUPT_STATE_FLAG" in res_cf["reason_codes"]

    # 5. Masquerading measurement-derived as inferred_from_measurements=False or explicit_rational_declaration
    masq_wb = copy.deepcopy(wb)
    masq_wb["provenance"]["inferred_from_measurements"] = False
    masq_wb["provenance"]["path_origin"] = PROPOSAL_ORIGIN_EXPLICIT_DECLARATION
    res_masq_wb = validate_world_bundle_provenance(masq_wb, prefix=prefix)
    assert res_masq_wb["valid"] is False
    assert "PROVENANCE_MASQUERADE_INFERRED_FROM_MEASUREMENTS_MUST_BE_TRUE" in res_masq_wb["reason_codes"]
    assert "FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT" in res_masq_wb["reason_codes"]

    ok_guard, code_guard = guard_frozen_quality_gate_handoff(
        PROPOSAL_ORIGIN_MEASUREMENT_DERIVED, inferred_from_measurements=False
    )
    assert not ok_guard and code_guard == "PROVENANCE_MASQUERADE_INFERRED_FALSE"

    # Frozen quality_gate.adapter also rejects prefix_measurement_derived
    obs_for_frozen = {
        pid: [
            {
                "timestamp_sec": Fraction(fr["t_s"]),
                "x": Fraction(fr["players"][pid]["x_m"]),
                "y": Fraction(fr["players"][pid]["y_m"]),
                "period": 1,
                "xy_valid": True,
            }
            for fr in prefix["frames"]
        ]
        for pid in prefix["roster"]
    }
    adm_frozen = admit_toy_world(
        observed_prefix=obs_for_frozen,
        scenario_world={
            "id": "nominal",
            "player_paths": wb["worlds"][0]["player_paths"],
        },
        roster=prefix["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(50, 1),
        path_origin=PROPOSAL_ORIGIN_MEASUREMENT_DERIVED,
    )
    assert adm_frozen["admitted"] is False
    assert GATE_REASON_INFERRED_PATH_FORBIDDEN in adm_frozen["reasons"]

    # 6. Candidate treating proposed trajectories as actual observations rejected
    bad_cb_obs = copy.deepcopy(cb)
    bad_cb_obs["provenance"]["proposed_trajectories_are_actual_observations"] = True
    res_obs = validate_candidate_bundle_provenance(bad_cb_obs, world_bundle=wb)
    assert res_obs["valid"] is False
    assert "PROPOSED_TRAJECTORIES_CANNOT_BE_ACTUAL_OBSERVATIONS" in res_obs["reason_codes"]

    # 7. Unsupported proposal_origin & future/event leakage
    unsup_wb = copy.deepcopy(wb)
    unsup_wb["provenance"]["proposal_origin"] = "neural_blackbox"
    res_unsup = validate_world_bundle_provenance(unsup_wb, prefix=prefix)
    assert res_unsup["valid"] is False
    assert "UNSUPPORTED_WORLD_PROPOSAL_ORIGIN:'neural_blackbox'" in res_unsup["reason_codes"]

    ev_pref = copy.deepcopy(prefix)
    ev_pref["frames"][0]["events"] = [{"type": "Pass"}]
    res_ev = validate_prefix_for_admission(ev_pref)
    assert res_ev["valid"] is False
    assert "EVENT_LEAKAGE_FORBIDDEN" in res_ev["reason_codes"]


def test_lazy_post_freeze_gate_with_mock_callables_and_h04_empty_plans() -> None:
    prefix, wb_04, cb_04, approval_04 = _make_full_valid_bundle("2/5", empty_plans=True)

    def _mock_worlds_builder(pref: dict, horizon_s: str) -> dict:
        assert horizon_s == "2/5"
        return copy.deepcopy(wb_04)

    def _mock_candidates_builder(bundle: dict, *, max_candidates: int = 64) -> dict:
        assert max_candidates == 64
        return copy.deepcopy(cb_04)

    res_04 = run_post_freeze_lazy_pipeline_gate(
        prefix=prefix,
        horizon_s="2/5",
        worlds_builder=_mock_worlds_builder,
        candidates_builder=_mock_candidates_builder,
        approval=approval_04,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_04["admitted"] is True
    assert res_04["status"] == "ADMITTED_SYNTHETIC_SCENARIO_ONLY"

    # Mutating builder caught fail-closed
    def _mutating_worlds_builder(pref: dict, horizon_s: str) -> dict:
        pref["holder_id"] = "H02"
        return copy.deepcopy(wb_04)

    res_mut = run_post_freeze_lazy_pipeline_gate(
        prefix=copy.deepcopy(prefix),
        horizon_s="2/5",
        worlds_builder=_mutating_worlds_builder,
        candidates_builder=_mock_candidates_builder,
        approval=approval_04,
        expected_git_head=FIXED_GIT_HEAD,
        evaluation_utc=EVAL_UTC,
    )
    assert res_mut["admitted"] is False
    assert res_mut["status"] == "REJECTED_TAMPERING"
    assert "PREFIX_MUTATED_BY_WORLDS_BUILDER" in res_mut["reason_codes"]

    # Real-data execution remains blocked even through lazy gate
    res_real = run_post_freeze_lazy_pipeline_gate(
        prefix=prefix,
        horizon_s="2/5",
        worlds_builder=_mock_worlds_builder,
        candidates_builder=_mock_candidates_builder,
        approval=approval_04,
        allow_real_data=True,
    )
    assert res_real["admitted"] is False
    assert res_real["status"] == "BLOCKED_EVALUATION"
