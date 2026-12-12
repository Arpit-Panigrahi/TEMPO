"""Comprehensive synthetic-only tests for R08-B bounded reader and eligibility ledger."""

from __future__ import annotations

import copy
import json
import math
from dataclasses import FrozenInstanceError
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

from v3.rton.empirical.eligibility import (
    OWNED_ELIGIBILITY_DIR,
    BlockedRealAccessError,
    BlockedRealDataAdapter,
    BoolInExactInputError,
    BoundedWindowReader,
    ContextDeclaration,
    CorruptSourceError,
    ExactRationalError,
    FloatInExactInputError,
    FullMatchLoadingForbiddenError,
    FutureLeakageError,
    IOBudgetExceededError,
    SchemaValidationError,
    SyntheticIndexedFixtureBackend,
    build_blocked_prefix_handoff,
    compute_seed3504_rank_hash,
    evaluate_hypothetical_holder_prefix,
    evaluate_posthoc_horizon_availability,
    evaluate_prefix_window_eligibility,
    format_canonical_rational,
    is_canonical_rational_str,
    parse_canonical_rational_str,
    parse_exact_rational,
    rank_and_build_eligibility_ledger,
    snap_candidate_grid_causal,
    unfreeze_to_json_dict,
    validate_bounded_window_payload,
    validate_eligibility_ledger_payload,
    validate_prefix_handoff_payload,
)
from v3.rton.empirical.eligibility.fixtures import (
    make_clean_synthetic_frame,
    make_default_11v11_roster,
    write_synthetic_indexed_fixture,
)


def _build_prefix_frames(
    *,
    roster: List[Dict[str, str]],
    period: int = 1,
    start_fid: int = 1243,
    fid_step: int = 1,
    start_ts: Fraction = Fraction(4972, 100),  # 49.72 s
    dt: Fraction = Fraction(1, 25),  # 0.04 s
    count: int = 8,
    on_pitch_value: Optional[bool] = None,
    ball_z: Optional[Fraction] = Fraction(1, 10),
    ball_z_valid: bool = True,
    ball_in_play: Optional[bool] = True,
    ball_observed: bool = True,
    ball_conflict: bool = False,
    holder_id: Optional[str] = "home_01",
    omitted_players: Sequence[str] = (),
    unobserved_players: Sequence[str] = (),
) -> List[Dict[str, Any]]:
    frames: List[Dict[str, Any]] = []
    for i in range(count):
        frames.append(
            make_clean_synthetic_frame(
                period=period,
                source_frame_id=start_fid + i * fid_step,
                t_s=start_ts + i * dt,
                roster=roster,
                on_pitch_value=on_pitch_value,
                ball_z=ball_z,
                ball_z_valid=ball_z_valid,
                ball_in_play=ball_in_play,
                ball_observed=ball_observed,
                ball_conflict=ball_conflict,
                holder_id=holder_id,
                omitted_players=omitted_players,
                unobserved_players=unobserved_players,
            )
        )
    return frames


def _build_r07_request_dict(
    *,
    match_id: str,
    provider: str,
    period: int,
    anchor_fid: int,
    anchor_ts: float,
    prior_window_s: float = 0.28,
) -> Dict[str, Any]:
    return {
        "schema_version": "rton.bounded_window.v1",
        "request_id": "req-test-1",
        "caller_role": "online_eligibility",
        "match_id": match_id,
        "provider": provider,
        "period": period,
        "anchor_source_frame_id": anchor_fid,
        "anchor_timestamp_s": anchor_ts,
        "prefix_cutoff": {
            "period": period,
            "max_source_frame_id": anchor_fid,
            "max_timestamp_s": anchor_ts,
            "inclusive": True,
        },
        "prior_window_s": prior_window_s,
        "horizon_window_s": None,
        "include_events": False,
        "expected_match_fingerprint_sha256": None,
    }


def test_clean_positive_control_strict_confirmed(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(roster=roster, start_fid=1243, on_pitch_value=True, ball_z=Fraction(2, 25))
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="strict_pos",
        match_id="synth_confirmed_01",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    wslice = reader.read_prefix_window(
        match_id="synth_confirmed_01",
        period=1,
        anchor_source_frame_id=1250,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1250,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    validate_bounded_window_payload(
        {
            "schema_version": "rton.bounded_window.v1",
            "request": _build_r07_request_dict(
                match_id="synth_confirmed_01",
                provider="idsse",
                period=1,
                anchor_fid=1250,
                anchor_ts=50.0,
            ),
            "response": wslice.to_r07_response_dict(),
        }
    )

    res = evaluate_prefix_window_eligibility(
        wslice,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    rec = res["ledger_record"]
    handoff = res["prefix_handoff"]
    assert rec["online_eligible"] is True
    assert rec["cohort_assignment"] == "strict_context_confirmed"
    assert rec["conditional_tier"] == "none"
    assert "ELIGIBLE_STRICT_CONTEXT_CONFIRMED" in rec["reason_codes"]
    assert "HOLDER_PROXIMAL_PREFIX_EVIDENCE" in rec["reason_codes"]
    assert handoff["eligibility"] == "ELIGIBLE"
    assert handoff["cohort"] == "strict_context_confirmed"
    assert handoff["holder_id"] == "home_01"
    assert handoff["source_frame_id"] == "1250"
    assert handoff["cutoff_s"] == "50/1"
    assert handoff["source_kind"] == "synthetic_fixture"
    validate_prefix_handoff_payload(handoff)


def test_conditional_idsse_partial_and_strict_unknown_blocked(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(
        roster=roster,
        start_fid=12493,
        start_ts=Fraction(9972, 100),
        on_pitch_value=None,
        ball_z=Fraction(3, 25),
        ball_in_play=True,
    )
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="idsse_cond",
        match_id="synth_idsse_like_01",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    wslice = reader.read_prefix_window(
        match_id="synth_idsse_like_01",
        period=1,
        anchor_source_frame_id=12500,
        anchor_timestamp_s=Fraction(100, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=12500,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
    )

    res = evaluate_prefix_window_eligibility(
        wslice,
        context_decl=ContextDeclaration(
            attack_direction_status="unknown",
            roster_membership_status="unknown",
            actual_active_count_confirmed=False,
        ),
    )
    rec = res["ledger_record"]
    handoff = res["prefix_handoff"]
    assert rec["online_eligible"] is True
    assert rec["cohort_assignment"] == "assumption_conditional_context_unknown"
    assert rec["conditional_tier"] == "idsse_partial_context_grounded"
    assert "ROSTER_MEMBERSHIP_UNKNOWN" in rec["reason_codes"]
    assert "ATTACK_DIRECTION_UNKNOWN" in rec["reason_codes"]
    assert handoff["cohort"] == "assumption_conditional_context_unknown"
    assert handoff["context"]["explicit_assumptions"]["direction_neutral_euclidean"] is True

    # Strict cohort MUST remain empty (0)
    ledger = rank_and_build_eligibility_ledger(
        match_id="synth_idsse_like_01",
        provider="idsse",
        match_fingerprint_sha256=wslice.provenance.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_fixture_internal_only",
        records=[rec],
    )
    assert ledger["header"]["strict_cohort_empty"] is True
    assert ledger["header"]["strict_cohort_count"] == 0
    assert ledger["header"]["assumption_conditional_cohort_count"] == 1


def test_conditional_metrica_full_assumed(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(
        roster=roster,
        period=2,
        start_fid=73137,
        start_ts=Fraction(292548, 100),
        on_pitch_value=None,
        ball_z=None,
        ball_z_valid=False,
        ball_in_play=None,
    )
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="metrica_cond",
        match_id="synth_metrica_like_01",
        provider="metrica",
        pitch_status="assumed",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    wslice = reader.read_prefix_window(
        match_id="synth_metrica_like_01",
        period=2,
        anchor_source_frame_id=73144,
        anchor_timestamp_s=Fraction(292576, 100),
        prefix_cutoff_period=2,
        prefix_cutoff_source_frame_id=73144,
        prefix_cutoff_timestamp_s=Fraction(292576, 100),
        prior_window_s=Fraction(7, 25),
    )

    # Without explicit ground/active ball assumptions, Metrica unknown signals must NOT silently pass
    res_unassumed = evaluate_prefix_window_eligibility(wslice, context_decl=ContextDeclaration())
    assert res_unassumed["ledger_record"]["online_eligible"] is False

    # With explicit Metrica conditional assumptions enabled, routes to metrica_full_context_assumed
    res_assumed = evaluate_prefix_window_eligibility(
        wslice,
        context_decl=ContextDeclaration(
            allow_conditional_ground_ball_assumption=True,
            allow_conditional_active_ball_assumption=True,
        ),
    )
    rec = res_assumed["ledger_record"]
    assert rec["online_eligible"] is True
    assert rec["cohort_assignment"] == "assumption_conditional_context_unknown"
    assert rec["conditional_tier"] == "metrica_full_context_assumed"
    assert "BALL_Z_UNKNOWN" in rec["reason_codes"]
    assert "BALL_IN_PLAY_UNKNOWN" in rec["reason_codes"]


def test_missing_extra_and_unstable_roster_rejected(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()

    # 1. Missing defender (11v10) -> no silent drop
    frames_missing = _build_prefix_frames(roster=roster, start_fid=100, unobserved_players=("away_11",))
    idx_missing = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="missing_def",
        match_id="synth_missing_def",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames_missing,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    r1 = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_missing, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    s1 = r1.read_prefix_window(
        match_id="synth_missing_def",
        period=1,
        anchor_source_frame_id=107,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=107,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    e1 = evaluate_prefix_window_eligibility(s1)
    assert e1["ledger_record"]["online_eligible"] is False
    assert e1["ledger_record"]["prefix_quality"]["silent_opponent_drop_occurred"] is False
    assert "INCOMPLETE_ROSTER_NO_SILENT_DROP" in e1["ledger_record"]["reason_codes"]

    # 2. Extra player (12v11 = 23 players observed) -> overlap exclusion
    roster_23 = roster + [{"player_id": "home_12", "team_id": "home", "source_label": "H12", "jersey_number": "12"}]
    frames_23 = _build_prefix_frames(roster=roster_23, start_fid=200)
    idx_23 = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="extra_23",
        match_id="synth_23",
        provider="metrica",
        pitch_status="assumed",
        roster=roster_23,
        frames=frames_23,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    r2 = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_23, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    s2 = r2.read_prefix_window(
        match_id="synth_23",
        period=1,
        anchor_source_frame_id=207,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=207,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    e2 = evaluate_prefix_window_eligibility(
        s2,
        context_decl=ContextDeclaration(
            allow_conditional_ground_ball_assumption=True,
            allow_conditional_active_ball_assumption=True,
        ),
    )
    assert e2["ledger_record"]["online_eligible"] is False
    assert "ROSTER_IDENTITY_UNSTABLE_OVERLAP" in e2["ledger_record"]["reason_codes"]

    # 3. Unstable roster identity mid-prefix (sub swap between frame 3 and 4)
    roster_sub = roster + [{"player_id": "away_12", "team_id": "away", "source_label": "A12", "jersey_number": "12"}]
    frames_sub: List[Dict[str, Any]] = []
    for i in range(8):
        unobs = ("away_12",) if i < 4 else ("away_11",)
        frames_sub.append(
            make_clean_synthetic_frame(
                period=1,
                source_frame_id=300 + i,
                t_s=Fraction(4972, 100) + i * Fraction(1, 25),
                roster=roster_sub,
                unobserved_players=unobs,
            )
        )
    idx_sub = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="swap_sub",
        match_id="synth_swap",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster_sub,
        frames=frames_sub,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    r3 = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_sub, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    s3 = r3.read_prefix_window(
        match_id="synth_swap",
        period=1,
        anchor_source_frame_id=307,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=307,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    e3 = evaluate_prefix_window_eligibility(s3)
    assert e3["ledger_record"]["online_eligible"] is False
    assert "ROSTER_IDENTITY_UNSTABLE_OVERLAP" in e3["ledger_record"]["reason_codes"]


def test_conflicting_timestamps_and_out_of_range(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(roster=roster, start_fid=100, count=8)
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="valid_ref",
        match_id="synth_ts",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))

    # Conflicting anchor timestamp vs frame id
    with pytest.raises(CorruptSourceError):
        reader.read_prefix_window(
            match_id="synth_ts",
            period=1,
            anchor_source_frame_id=107,
            anchor_timestamp_s=Fraction(49, 1),
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=107,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )

    # Out of range anchor
    with pytest.raises(CorruptSourceError):
        reader.read_prefix_window(
            match_id="synth_ts",
            period=1,
            anchor_source_frame_id=9999,
            anchor_timestamp_s=Fraction(50, 1),
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=9999,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )

    # Non-chronological index corruption
    bad_idx = json.loads(idx_path.read_text(encoding="utf-8"))
    bad_idx["frames_index"][3]["t_s"] = bad_idx["frames_index"][2]["t_s"]
    bad_path = tmp_path / "bad_ts.index.json"
    bad_path.write_text(json.dumps(bad_idx), encoding="utf-8")
    bad_reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(bad_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    with pytest.raises(CorruptSourceError):
        bad_reader.read_prefix_window(
            match_id="synth_ts",
            period=1,
            anchor_source_frame_id=107,
            anchor_timestamp_s=Fraction(50, 1),
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=107,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )


def test_future_sentinel_never_read_and_mutation_invariance(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    prefix_frames = _build_prefix_frames(roster=roster, start_fid=1243, on_pitch_value=True)
    future_a = [
        make_clean_synthetic_frame(
            period=1,
            source_frame_id=1251 + i,
            t_s=Fraction(50, 1) + (i + 1) * Fraction(1, 25),
            roster=roster,
            on_pitch_value=True,
            ball_x=Fraction(20 + i, 1),
        )
        for i in range(15)
    ]
    future_b = [
        make_clean_synthetic_frame(
            period=1,
            source_frame_id=1251 + i,
            t_s=Fraction(50, 1) + (i + 1) * Fraction(1, 25),
            roster=roster,
            on_pitch_value=True,
            ball_x=Fraction(99, 1),
            ball_in_play=False,
        )
        for i in range(15)
    ]

    idx_a = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="fut_a",
        match_id="synth_fut",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=prefix_frames,
        future_sentinel_frames=future_a,
        future_sentinel_raw_bytes=b"CORRUPT_FUTURE_SENTINEL_NEVER_TOUCH\n",
        events_payload=[{"event": "ShotAtGoal", "outcome": "Goal"}],
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    idx_b = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="fut_b",
        match_id="synth_fut",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=prefix_frames,
        future_sentinel_frames=future_b,
        future_sentinel_raw_bytes=b"DIFFERENT_POISON_FUTURE_BYTES\n",
        events_payload=[{"event": "TurnOver", "outcome": "Miss"}],
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )

    ra = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_a, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    rb = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_b, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))

    sa = ra.read_prefix_window(
        match_id="synth_fut",
        period=1,
        anchor_source_frame_id=1250,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1250,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    sb = rb.read_prefix_window(
        match_id="synth_fut",
        period=1,
        anchor_source_frame_id=1250,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1250,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )

    # Assert future_sentinel_byte_range and events_byte_range were NEVER read
    idx_meta_a = json.loads(idx_a.read_text(encoding="utf-8"))
    fut_start_a, _ = idx_meta_a["future_sentinel_byte_range"]
    for r_start, r_end in sa.io_bounds.read_ranges:
        assert r_end <= fut_start_a

    # Assert bit-identical window slice & eligibility & handoff
    assert sa.to_r07_response_dict()["frames"] == sb.to_r07_response_dict()["frames"]
    ea = evaluate_prefix_window_eligibility(
        sa,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    eb = evaluate_prefix_window_eligibility(
        sb,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    assert ea["ledger_record"] == eb["ledger_record"]
    ha = unfreeze_to_json_dict(ea["prefix_handoff"])
    hb = unfreeze_to_json_dict(eb["prefix_handoff"])
    # Strip wall-clock/RSS telemetry and fixture filename digests for bit-identical semantic check
    for h in (ha, hb):
        h["source_provenance"].pop("raw_sha256", None)
        h["source_provenance"]["io_bounds"].pop("read_elapsed_ms", None)
        h["source_provenance"]["io_bounds"].pop("peak_rss_bytes", None)
    assert ha == hb
    assert sa.io_bounds.requested_ranges == sb.io_bounds.requested_ranges
    assert sa.io_bounds.read_ranges == sb.io_bounds.read_ranges
    assert sa.io_bounds.bytes_read_window == sb.io_bounds.bytes_read_window


def test_sustained_high_speed_and_fingerprint_mismatch(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    # Build 8 frames where away_01 moves at 16 m/s (above 15 m/s gate) consistently
    frames = _build_prefix_frames(roster=roster, start_fid=800, count=8, on_pitch_value=True)
    dt = Fraction(1, 25)
    for i, fr in enumerate(frames):
        fr["players"]["away_01"]["x_m"] = format_canonical_rational(Fraction(10, 1) + i * Fraction(16, 1) * dt)
        fr["players"]["away_01"]["y_m"] = "20/1"

    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="fast_16",
        match_id="synth_fast",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))

    # Fingerprint mismatch fails closed
    from v3.rton.empirical.eligibility import ProvenanceMismatchError

    with pytest.raises(ProvenanceMismatchError):
        reader.read_prefix_window(
            match_id="synth_fast",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=807,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
            expected_match_fingerprint_sha256="0" * 64,
        )

    wslice = reader.read_prefix_window(
        match_id="synth_fast",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=807,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    res = evaluate_prefix_window_eligibility(
        wslice,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    assert res["ledger_record"]["online_eligible"] is False
    assert "KINEMATICS_GROSS_STEP_EXCEEDED" in res["ledger_record"]["reason_codes"]


def test_event_shot_canary_and_future_cutoff_rejected(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(roster=roster, start_fid=100)
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="canary",
        match_id="synth_canary",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        events_payload=[{"event": "ShotAtGoal"}],
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))

    with pytest.raises(FutureLeakageError) as exc_ev:
        reader.read_prefix_window(
            match_id="synth_canary",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=107,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
            include_events=True,
        )
    assert exc_ev.value.reason_code == "EVENT_LEAKAGE_FORBIDDEN"

    with pytest.raises(FutureLeakageError):
        reader.read_prefix_window(
            match_id="synth_canary",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=107,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
            horizon_window_s=Fraction(1, 1),
        )

    # Index embedding 'events' directly must fail closed
    bad_idx = json.loads(idx_path.read_text(encoding="utf-8"))
    bad_idx["events"] = [{"event_id": "shot_1"}]
    bad_idx_path = tmp_path / "events_in_index.index.json"
    bad_idx_path.write_text(json.dumps(bad_idx), encoding="utf-8")
    ev_reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(bad_idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    with pytest.raises(FutureLeakageError):
        ev_reader.read_prefix_window(
            match_id="synth_canary",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=107,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )


def test_corrupt_nonfinite_float_bool_exact_inputs() -> None:
    with pytest.raises(FloatInExactInputError):
        parse_exact_rational(0.5, name="test")
    with pytest.raises(BoolInExactInputError):
        parse_exact_rational(True, name="test")
    with pytest.raises(ExactRationalError):
        parse_exact_rational("1/0", name="test")
    with pytest.raises(ExactRationalError):
        parse_exact_rational("1_000", name="test")
    with pytest.raises(ExactRationalError):
        parse_exact_rational(" 1/2", name="test")
    with pytest.raises(ExactRationalError):
        parse_canonical_rational_str("2/4", name="test")
    with pytest.raises(ExactRationalError):
        parse_canonical_rational_str("0/5", name="test")
    assert format_canonical_rational(Fraction(-6, 4)) == "-3/2"
    assert is_canonical_rational_str("0/1") is True
    assert is_canonical_rational_str("-3/2") is True
    assert is_canonical_rational_str("2/4") is False

    # Schema rejects bool for int and NaN for number
    bad_req = _build_r07_request_dict(
        match_id="synth_confirmed_01",
        provider="idsse",
        period=True,  # type: ignore[arg-type]
        anchor_fid=10,
        anchor_ts=math.nan,
    )
    with pytest.raises(SchemaValidationError):
        validate_bounded_window_payload(
            {
                "schema_version": "rton.bounded_window.v1",
                "request": bad_req,
                "response": {},
            }
        )


def test_missing_inactive_and_airborne_ball_exclusions(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    cases = [
        ("missing_ball", dict(ball_observed=False, ball_z_valid=False, ball_z=None), "BALL_POSITION_MISSING_OR_CONFLICT"),
        ("conflict_ball", dict(ball_conflict=True, ball_observed=True, ball_z_valid=False, ball_z=None), "BALL_POSITION_MISSING_OR_CONFLICT"),
        ("inactive_ball", dict(ball_in_play=False), "BALL_INACTIVE"),
        ("airborne_ball", dict(ball_z=Fraction(29, 20)), "BALL_AIRBORNE_ABOVE_MAX_Z"),  # 1.45 m > 0.30 m
    ]
    for name, kwargs, expected_code in cases:
        frames = _build_prefix_frames(roster=roster, start_fid=400, **kwargs)  # type: ignore[arg-type]
        idx_path = write_synthetic_indexed_fixture(
            output_dir=tmp_path,
            fixture_name=name,
            match_id=f"synth_{name}",
            provider="idsse",
            pitch_status="provider_documented",
            roster=roster,
            frames=frames,
            allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
        )
        reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
        wslice = reader.read_prefix_window(
            match_id=f"synth_{name}",
            period=1,
            anchor_source_frame_id=407,
            anchor_timestamp_s=Fraction(50, 1),
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=407,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )
        res = evaluate_prefix_window_eligibility(wslice)
        assert res["ledger_record"]["online_eligible"] is False
        assert expected_code in res["ledger_record"]["reason_codes"]


@pytest.mark.parametrize(
    "spike_speed_q",
    [
        Fraction(37273, 1000),  # 37.273 m/s (IDSSE spike)
        Fraction(557025, 1000),  # 557.025 m/s (Metrica spike)
    ],
)
def test_37_and_557_gross_speed_spikes_and_post_spike_abstention(tmp_path: Path, spike_speed_q: Fraction) -> None:
    roster = make_default_11v11_roster()
    dt = Fraction(1, 25)
    frames = _build_prefix_frames(roster=roster, start_fid=500, count=9, on_pitch_value=True)
    # Inject exact rational spike on away_05 at frame index 7 (1 frame before index 8)
    # Index 7 has dx = spike_speed_q * dt relative to index 6; index 8 returns to normal trajectory.
    base_x = parse_canonical_rational_str(frames[6]["players"]["away_05"]["x_m"])
    base_y = parse_canonical_rational_str(frames[6]["players"]["away_05"]["y_m"])
    spike_x = base_x + spike_speed_q * dt
    frames[7]["players"]["away_05"]["x_m"] = format_canonical_rational(spike_x)
    frames[7]["players"]["away_05"]["y_m"] = format_canonical_rational(base_y)

    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name=f"spike_{spike_speed_q.numerator}",
        match_id="synth_spike",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))

    # At spike frame (507): KINEMATICS_GROSS_STEP_EXCEEDED
    s_spike = reader.read_prefix_window(
        match_id="synth_spike",
        period=1,
        anchor_source_frame_id=507,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=507,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    e_spike = evaluate_prefix_window_eligibility(
        s_spike,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    assert e_spike["ledger_record"]["online_eligible"] is False
    assert e_spike["ledger_record"]["prefix_quality"]["gross_step_flagged"] is True
    assert e_spike["ledger_record"]["prefix_quality"]["silent_opponent_drop_occurred"] is False
    assert "KINEMATICS_GROSS_STEP_EXCEEDED" in e_spike["ledger_record"]["reason_codes"]

    # At post-spike frame (508): KINEMATICS_POST_SPIKE_ABSTENTION
    s_post = reader.read_prefix_window(
        match_id="synth_spike",
        period=1,
        anchor_source_frame_id=508,
        anchor_timestamp_s=Fraction(5004, 100),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=508,
        prefix_cutoff_timestamp_s=Fraction(5004, 100),
        prior_window_s=Fraction(8, 25),
    )
    e_post = evaluate_prefix_window_eligibility(
        s_post,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    assert e_post["ledger_record"]["online_eligible"] is False
    assert "KINEMATICS_POST_SPIKE_ABSTENTION" in e_post["ledger_record"]["reason_codes"]


def test_byte_and_frame_cap_exhaustion(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(roster=roster, start_fid=600, count=8)
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="cap_test",
        match_id="synth_cap",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    # 1. max_frames_cap exceeded
    r_fcap = BoundedWindowReader(
        SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path), max_frames_cap=4)
    )
    with pytest.raises(IOBudgetExceededError):
        r_fcap.read_prefix_window(
            match_id="synth_cap",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=607,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )

    # 2. max_bytes_cap exceeded
    r_bcap = BoundedWindowReader(
        SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path), max_bytes_cap=2048)
    )
    with pytest.raises(IOBudgetExceededError):
        r_bcap.read_prefix_window(
            match_id="synth_cap",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=607,
            prefix_cutoff_timestamp_s=Fraction(50, 1),
            prior_window_s=Fraction(7, 25),
        )


def test_immutable_slice_and_handoff(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    frames = _build_prefix_frames(roster=roster, start_fid=700, on_pitch_value=True)
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="imm",
        match_id="synth_imm",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    wslice = reader.read_prefix_window(
        match_id="synth_imm",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=707,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    with pytest.raises(FrozenInstanceError):
        wslice.status = "CORRUPT_SOURCE"  # type: ignore[misc]
    with pytest.raises(TypeError):
        wslice.frames[0].players["home_01"] = None  # type: ignore[index]

    res = evaluate_prefix_window_eligibility(
        wslice,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    handoff = res["prefix_handoff"]
    with pytest.raises(TypeError):
        handoff["eligibility"] = "BLOCKED"
    with pytest.raises(TypeError):
        handoff["roster"]["home_01"] = "away"


def test_seed3504_ranking_permutation_invariance_ties_and_source_frame_id(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    # Non-contiguous source_frame_ids (1000, 1005, 1010...) to prove source_frame_id != array index
    frames = _build_prefix_frames(
        roster=roster,
        start_fid=1000,
        fid_step=5,
        count=8,
        on_pitch_value=True,
    )
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="noncontig",
        match_id="synth_rank",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    reader = BoundedWindowReader(SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path)))
    wslice = reader.read_prefix_window(
        match_id="synth_rank",
        period=1,
        anchor_source_frame_id=1035,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1035,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    # Storage row index is 7, while source_frame_id is 1035!
    assert wslice.frames[-1].storage_row_index == 7
    assert wslice.frames[-1].source_frame_id == 1035
    res = evaluate_prefix_window_eligibility(
        wslice,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    base_rec = res["ledger_record"]
    assert base_rec["selection_hash_input"] == "3504|synth_rank|1|1035"
    assert res["prefix_handoff"]["source_frame_id"] == "1035"

    # Build 22 synthetic records to verify top10, reserve_frozen (11..20), unselected (>20), and tie-breaking
    records: List[Dict[str, Any]] = []
    for k in range(22):
        rec = copy.deepcopy(base_rec)
        fid = 2000 + k * 125
        rec["nominal_step"] = k
        rec["nominal_time_s"] = 50.0 + k * 5.0
        rec["anchor_source_frame_id"] = fid
        h_in, h_hex = compute_seed3504_rank_hash(match_id="synth_rank", period=1, source_frame_id=fid)
        rec["selection_hash_input"] = h_in
        rec["selection_rank_sha256"] = h_hex
        records.append(rec)

    ledger_fwd = rank_and_build_eligibility_ledger(
        match_id="synth_rank",
        provider="idsse",
        match_fingerprint_sha256=wslice.provenance.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_fixture_internal_only",
        records=records,
    )
    ledger_rev = rank_and_build_eligibility_ledger(
        match_id="synth_rank",
        provider="idsse",
        match_fingerprint_sha256=wslice.provenance.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_fixture_internal_only",
        records=list(reversed(records)),
    )
    order_fwd = [(r["anchor_source_frame_id"], r["cohort_rank"], r["selection_role"]) for r in sorted(ledger_fwd["records"], key=lambda x: x["cohort_rank"])]
    order_rev = [(r["anchor_source_frame_id"], r["cohort_rank"], r["selection_role"]) for r in sorted(ledger_rev["records"], key=lambda x: x["cohort_rank"])]
    assert order_fwd == order_rev
    assert ledger_fwd["header"]["reserves_frozen_count"] == 10

    # Exact SHA256 tie-break by (period, anchor_source_frame_id)
    tie_a = copy.deepcopy(base_rec)
    tie_b = copy.deepcopy(base_rec)
    tie_a["anchor_source_frame_id"] = 3001
    tie_b["anchor_source_frame_id"] = 3002
    tie_a["selection_rank_sha256"] = "0" * 64
    tie_b["selection_rank_sha256"] = "0" * 64
    tie_ledger = rank_and_build_eligibility_ledger(
        match_id="synth_rank",
        provider="idsse",
        match_fingerprint_sha256=wslice.provenance.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_fixture_internal_only",
        records=[tie_b, tie_a],
    )
    ranks = {r["anchor_source_frame_id"]: r["cohort_rank"] for r in tie_ledger["records"]}
    assert ranks == {3001: 1, 3002: 2}


def test_holder_evidence_exact_tie_and_contested_and_free_ball() -> None:
    roster = make_default_11v11_roster()
    roster_map = {p["player_id"]: p["team_id"] for p in roster}

    # 1. Exact equal-distance tie between away_01 and home_01 -> ambiguous contested, deterministic lexicographic sort
    frames_tie = _build_prefix_frames(roster=roster, start_fid=10, count=3)
    for fr in frames_tie:
        fr["players"]["away_01"]["x_m"] = "51/5"  # 10.2 m (ball at 10, 20 -> d = 0.2)
        fr["players"]["away_01"]["y_m"] = "20/1"
        fr["players"]["home_01"]["x_m"] = "49/5"  # 9.8 m -> d = 0.2
        fr["players"]["home_01"]["y_m"] = "20/1"
    from v3.rton.empirical.eligibility.reader import _parse_frame

    parsed_tie = [_parse_frame(f) for f in frames_tie]
    ev_tie = evaluate_hypothetical_holder_prefix(parsed_tie, roster_map)
    assert ev_tie["evidence_code"] == "HOLDER_AMBIGUOUS_CONTESTED"
    assert ev_tie["candidate_player_id"] is None

    # 2. Free ball (nearest > 1.5 m)
    frames_free = _build_prefix_frames(roster=roster, start_fid=20, count=3, holder_id=None)
    parsed_free = [_parse_frame(f) for f in frames_free]
    ev_free = evaluate_hypothetical_holder_prefix(parsed_free, roster_map)
    assert ev_free["evidence_code"] == "HOLDER_NO_EVIDENCE_FREE_BALL"
    assert ev_free["candidate_player_id"] is None


def test_unsupported_backend_and_real_access_blocked(tmp_path: Path) -> None:
    real_guard = BlockedRealDataAdapter()
    with pytest.raises(FullMatchLoadingForbiddenError):
        real_guard.load_full_match("DFL-MAT-J03WMX")
    with pytest.raises(BlockedRealAccessError) as exc_real:
        real_guard.open_real_source(match_id="DFL-MAT-J03WMX", path=Path("v2/runtime/cache/arrays.npz"))
    assert exc_real.value.reason_code == "BLOCKED_NPZ_NOT_MMAP_SLICEABLE"

    reader = BoundedWindowReader(real_guard)
    with pytest.raises(FullMatchLoadingForbiddenError):
        reader.load_full_match()
    with pytest.raises(BlockedRealAccessError):
        reader.read_prefix_window(
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        )

    # Path outside owned dir blocked even if synthetic suffix
    outside_path = Path("v3/rton/empirical_prep/eligibility/synthetic_test_cases.json")
    with pytest.raises(BlockedRealAccessError):
        SyntheticIndexedFixtureBackend(outside_path, allowed_roots=(OWNED_ELIGIBILITY_DIR,))

    # .npz suffix blocked explicitly
    with pytest.raises(BlockedRealAccessError):
        SyntheticIndexedFixtureBackend(tmp_path / "arrays.npz", allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path))

    # Blocked handoff schema validation
    blocked = build_blocked_prefix_handoff(
        match_id="DFL-MAT-J03WMX",
        period=1,
        source_frame_id=1250,
        cutoff_s=Fraction(50, 1),
        reason_codes=["BLOCKED_NPZ_NOT_MMAP_SLICEABLE"],
        detail="Real V2 .npz cache is not mmap-sliceable and embeds events in meta.json.",
    )
    validate_prefix_handoff_payload(blocked)
    assert blocked["eligibility"] == "BLOCKED"
    assert blocked["cohort"] == "excluded_ineligible"


def test_posthoc_horizon_does_not_alter_online_eligibility(tmp_path: Path) -> None:
    roster = make_default_11v11_roster()
    prefix_frames = _build_prefix_frames(roster=roster, start_fid=1243, start_ts=Fraction(4972, 100), count=8, on_pitch_value=True)
    # Add 15 future frames (0.60 s -> 0.4 s horizon available, 1.0 s and 2.0 s truncated!)
    future_frames = [
        make_clean_synthetic_frame(
            period=1,
            source_frame_id=1251 + i,
            t_s=Fraction(50, 1) + (i + 1) * Fraction(1, 25),
            roster=roster,
            on_pitch_value=True,
        )
        for i in range(15)
    ]
    idx_path = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="posthoc_trunc",
        match_id="synth_posthoc",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=prefix_frames,
        future_sentinel_frames=future_frames,
        allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path),
    )
    backend = SyntheticIndexedFixtureBackend(idx_path, allowed_roots=(OWNED_ELIGIBILITY_DIR, tmp_path))
    reader = BoundedWindowReader(backend)

    # Causal grid snapping uses index only (no events/future target influence)
    _, entries = backend.inspect_index_only(expected_match_id="synth_posthoc")
    grid = snap_candidate_grid_causal(entries, period=1)
    assert len(grid) >= 1 and grid[0]["anchor_found"] is True

    prefix_slice = reader.read_prefix_window(
        match_id="synth_posthoc",
        period=1,
        anchor_source_frame_id=1250,
        anchor_timestamp_s=Fraction(50, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1250,
        prefix_cutoff_timestamp_s=Fraction(50, 1),
        prior_window_s=Fraction(7, 25),
    )
    online_res = evaluate_prefix_window_eligibility(
        prefix_slice,
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    sealed_ledger = rank_and_build_eligibility_ledger(
        match_id="synth_posthoc",
        provider="idsse",
        match_fingerprint_sha256=prefix_slice.provenance.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_fixture_internal_only",
        records=[online_res["ledger_record"]],
    )
    sealed_rec = sealed_ledger["records"][0]
    assert sealed_rec["online_eligible"] is True
    assert sealed_rec["cohort_rank"] == 1
    assert sealed_rec["horizon_check_stage"] == "not_evaluated_online"

    # Unsealed posthoc call must fail closed
    with pytest.raises(FutureLeakageError):
        reader.read_posthoc_horizon_window(
            match_id="synth_posthoc",
            period=1,
            anchor_source_frame_id=1250,
            anchor_timestamp_s=Fraction(50, 1),
            horizon_window_s=Fraction(2, 1),
            online_decision_sealed=False,
        )

    posthoc_slice = reader.read_posthoc_horizon_window(
        match_id="synth_posthoc",
        period=1,
        anchor_source_frame_id=1250,
        anchor_timestamp_s=Fraction(50, 1),
        horizon_window_s=Fraction(2, 1),
        online_decision_sealed=True,
    )
    posthoc_rec = evaluate_posthoc_horizon_availability(
        sealed_ledger_record=sealed_rec,
        posthoc_slice=posthoc_slice,
    )
    assert posthoc_rec["online_eligible"] is True
    assert posthoc_rec["cohort_rank"] == 1
    assert posthoc_rec["selection_role"] == "primary_top10"
    assert posthoc_rec["horizon_check_stage"] == "offline_posthoc_checked"
    assert posthoc_rec["horizon_availability"]["0.4s"]["available"] is True
    assert posthoc_rec["horizon_availability"]["1.0s"]["reason_code"] == "HORIZON_PERIOD_TRUNCATED"
    assert posthoc_rec["horizon_availability"]["2.0s"]["reason_code"] == "HORIZON_PERIOD_TRUNCATED"


def test_example_prefix_handoff_json_is_valid() -> None:
    example_path = OWNED_ELIGIBILITY_DIR / "example_prefix_handoff.json"
    assert example_path.is_file()
    payload = json.loads(example_path.read_text(encoding="utf-8"))
    validate_prefix_handoff_payload(payload)
