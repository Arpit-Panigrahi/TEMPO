"""Focused synthetic-only tests for R10 NPZ bounded-window bridge (npz_bridge_040.py)."""

from __future__ import annotations

import copy
import hashlib
import json
import pickle
import struct
import zipfile
from dataclasses import FrozenInstanceError
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pytest

from v3.rton.empirical.acceptance.provenance_039 import (
    compute_canonical_sha256,
    validate_prefix_for_admission,
)
from v3.rton.empirical.eligibility import (
    OWNED_ELIGIBILITY_DIR,
    BlockedRealAccessError,
    BlockedRealDataAdapter,
    BoundedWindowReader,
    ContextDeclaration,
    CorruptSourceError,
    FullMatchLoadingForbiddenError,
    FutureLeakageError,
    ProvenanceMismatchError,
    SyntheticIndexedFixtureBackend,
    evaluate_posthoc_horizon_availability,
    evaluate_prefix_window_eligibility,
    rank_and_build_eligibility_ledger,
    snap_candidate_grid_causal,
    unfreeze_to_json_dict,
    validate_prefix_handoff_payload,
)
from v3.rton.empirical.eligibility.fixtures import (
    make_clean_synthetic_frame,
    make_default_11v11_roster,
    write_synthetic_indexed_fixture,
)
from v3.rton.empirical.eligibility.npz_bridge_040 import (
    NPZ_BRIDGE_BLOCKER_SPEC,
    NPZ_BRIDGE_SCHEMA_VERSION,
    NpzBoundedWindowReader,
    TrustedSyntheticNpzAdapter,
    build_npz_prefix_handoff,
    read_npz_prefix_window,
)
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage import (
    OWNED_STORAGE_DIR,
    BlockedStorageAccessError,
    ByteRange,
    NpyFormatError,
    StorageBudgetExceededError,
    StorageIndexError,
    StorageLeakageError,
    SyntheticNpzIndexedBackend,
    TrackedArchiveReader,
    ZipFormatError,
    open_stored_member,
    parse_npy_member_header,
    parse_zip_directory,
)
from v3.rton.empirical.storage.fixtures import (
    build_synthetic_tracking_arrays,
    write_synthetic_npz_fixture,
)


def _roots(tmp_path: Path) -> Tuple[Path, ...]:
    return (OWNED_ELIGIBILITY_DIR, OWNED_STORAGE_DIR, tmp_path)


def _rewrite_npz_with_arrays(
    *,
    output_dir: Path,
    fixture_name: str,
    match_id: str,
    arrays: Dict[str, np.ndarray],
    index_entries: List[Dict[str, Any]],
    roster: List[Dict[str, str]],
    provider: str = "idsse",
    pitch_status: str = "provider_documented",
    compressed: bool = False,
) -> Tuple[Path, Path, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    npz_path = output_dir / f"{fixture_name}.arrays.npz"
    index_path = output_dir / f"{fixture_name}.npz_index.json"
    with npz_path.open("wb") as fh:
        if compressed:
            np.savez_compressed(fh, **arrays)
        else:
            np.savez(fh, **arrays)
    archive_bytes = npz_path.read_bytes()
    archive_sha = hashlib.sha256(archive_bytes).hexdigest()
    fp_hex = hashlib.sha256(f"synthetic_npz|{match_id}|{provider}|{archive_sha}".encode("utf-8")).hexdigest()
    index_obj = {
        "schema_version": "rton.synthetic_npz_indexed_fixture.v1",
        "source_kind": "synthetic_fixture",
        "npz_file": npz_path.name,
        "provenance": {
            "contract_version": "v2-001b.1",
            "source_kind": "synthetic_fixture",
            "provider": provider,
            "match_id": match_id,
            "raw_sha256": [
                [f"{fixture_name}_home.synthetic", hashlib.sha256(b"h").hexdigest()],
                [f"{fixture_name}_away.synthetic", hashlib.sha256(b"a").hexdigest()],
                [f"{fixture_name}_events.synthetic", hashlib.sha256(b"e").hexdigest()],
            ],
            "match_fingerprint_sha256": fp_hex,
            "official_checksum_verified": False,
            "license_status": "synthetic_test_fixture_only",
            "pitch_status": pitch_status,
            "pitch_dimensions_m": ["105/1", "68/1"],
            "source_convention": "lower_left_metres_synthetic",
            "read_backend": "bounded_zip_stored_npy_slice",
            "archive_provenance": {
                "trusted_archive_sha256": archive_sha,
                "archive_size_bytes": len(archive_bytes),
                "float_to_rational_policy": "round_trip_decimal_str_to_fraction",
            },
        },
        "roster": roster,
        "frames_index": index_entries,
    }
    index_path.write_text(json.dumps(index_obj, indent=2, sort_keys=True), encoding="utf-8")
    return index_path, npz_path, fp_hex


def test_json_vs_npz_semantic_parity_and_no_false_equal_hashes(tmp_path: Path) -> None:
    """Semantically equivalent JSON and NPZ handoffs match in frames/context, differ honestly in transport/hashes."""
    roster = make_default_11v11_roster()
    start_ts = Fraction(0, 1)
    dt = Fraction(1, 32)
    count = 20

    # Build semantically equivalent JSON fixture matching storage/fixtures.py kinematics/ball grid
    json_frames = [
        make_clean_synthetic_frame(
            period=1,
            source_frame_id=1000 + k * 2,
            t_s=start_ts + k * dt,
            roster=roster,
            on_pitch_value=None,
            ball_x=Fraction(10, 1) + k * Fraction(1, 25),
            ball_y=Fraction(20, 1),
            ball_z=Fraction(3, 25),  # 0.12 m
            ball_z_valid=True,
            ball_in_play=True,
            holder_id="home_01",
        )
        for k in range(count)
    ]
    json_idx = write_synthetic_indexed_fixture(
        output_dir=tmp_path / "json_fix",
        fixture_name="equiv",
        match_id="synth_equiv_01",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        frames=json_frames,
        allowed_roots=_roots(tmp_path),
    )

    npz_bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path / "npz_fix",
        fixture_name="equiv",
        match_id="synth_equiv_01",
        provider="idsse",
        pitch_status="provider_documented",
        roster=roster,
        period_configs=((1, 1000, count, start_ts, dt),),
        holder_id="home_01",
        on_pitch_fill=-1,
        include_ball_z=True,
        include_ball_in_play=True,
        allowed_roots=_roots(tmp_path),
    )

    # Cutoff at k=15 -> fid=1030, t=15/32; prior_window=7/32 -> k=8..15 (8 frames)
    cutoff_t = Fraction(15, 32)
    json_reader = BoundedWindowReader(
        SyntheticIndexedFixtureBackend(json_idx, allowed_roots=_roots(tmp_path))
    )
    json_slice = json_reader.read_prefix_window(
        match_id="synth_equiv_01",
        period=1,
        anchor_source_frame_id=1030,
        anchor_timestamp_s=cutoff_t,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=cutoff_t,
        prior_window_s=Fraction(7, 32),
    )
    json_elig = evaluate_prefix_window_eligibility(json_slice, context_decl=ContextDeclaration())
    json_handoff = unfreeze_to_json_dict(json_elig["prefix_handoff"])

    npz_be = SyntheticNpzIndexedBackend(npz_bundle.index_path, allowed_roots=_roots(tmp_path))
    npz_res = build_npz_prefix_handoff(
        npz_be,
        match_id="synth_equiv_01",
        period=1,
        anchor_source_frame_id=1030,
        anchor_timestamp_s=cutoff_t,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=cutoff_t,
        prior_window_s=Fraction(7, 32),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=npz_bundle.match_fingerprint_sha256,
    )
    npz_handoff = unfreeze_to_json_dict(npz_res["prefix_handoff"])

    # Exact semantic & rational frame parity
    for key in ("schema_version", "source_kind", "match_id", "period", "source_frame_id", "cutoff_s", "roster", "holder_id", "cohort", "eligibility", "reason_codes"):
        assert json_handoff[key] == npz_handoff[key], f"Mismatch on {key}"
    assert json_handoff["frames"] == npz_handoff["frames"]
    assert json_handoff["context"] == npz_handoff["context"]

    # Ledger records differ only on match_fingerprint_sha256 (honest provenance)
    json_rec = dict(json_elig["ledger_record"])
    npz_rec = dict(npz_res["ledger_record"])
    assert json_rec["match_fingerprint_sha256"] != npz_rec["match_fingerprint_sha256"]
    json_rec.pop("match_fingerprint_sha256")
    npz_rec.pop("match_fingerprint_sha256")
    assert json_rec == npz_rec

    # Accounted provenance/transport differences & NO false equal hashes
    assert json_handoff["source_provenance"]["read_backend"] == "bounded_indexed_sidecar_slice"
    assert npz_handoff["source_provenance"]["read_backend"] == "bounded_zip_stored_npy_slice"
    assert npz_handoff["source_provenance"]["bridge_schema_version"] == NPZ_BRIDGE_SCHEMA_VERSION
    assert npz_handoff["source_provenance"]["storage_io_stats"]["crc_verified"] is False
    assert npz_handoff["source_provenance"]["storage_io_stats"]["whole_archive_hashed"] is False
    assert compute_canonical_sha256(json_handoff) != compute_canonical_sha256(npz_handoff)

    validate_prefix_handoff_payload(json_handoff)
    validate_prefix_handoff_payload(npz_handoff)


def test_clean_11v11_conditional_positive_control_and_build_worlds(tmp_path: Path) -> None:
    """Clean 11v11 IDSSE conditional positive control passes provenance_039 and trajectories_039.build_worlds."""
    bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="clean_cond",
        match_id="synth_npz_cond_01",
        provider="idsse",
        pitch_status="provider_documented",
        period_configs=((1, 1000, 40, Fraction(99, 1), Fraction(1, 25)),),
        on_pitch_fill=-1,
        allowed_roots=_roots(tmp_path),
    )
    be = SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=_roots(tmp_path))
    res = build_npz_prefix_handoff(
        be,
        match_id="synth_npz_cond_01",
        period=1,
        anchor_source_frame_id=1050,
        anchor_timestamp_s=Fraction(100, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        context_decl=ContextDeclaration(),
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )
    handoff = res["prefix_handoff"]
    rec = res["ledger_record"]
    assert rec["online_eligible"] is True
    assert rec["cohort_assignment"] == "assumption_conditional_context_unknown"
    assert rec["conditional_tier"] == "idsse_partial_context_grounded"
    assert handoff["eligibility"] == "ELIGIBLE"
    assert handoff["holder_id"] == "home_01"

    ledger = rank_and_build_eligibility_ledger(
        match_id="synth_npz_cond_01",
        provider="idsse",
        match_fingerprint_sha256=bundle.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_test_fixture_only",
        records=[rec],
    )
    assert ledger["header"]["strict_cohort_empty"] is True
    assert ledger["header"]["assumption_conditional_cohort_count"] == 1

    # Downstream R09-D provenance admission and R09-A build_worlds
    admit_res = validate_prefix_for_admission(handoff, require_full_11v11=True, run_fresh_kinematics=True)
    assert admit_res["valid"] is True
    assert admit_res["status"] == "PREFIX_READY"

    world_bundle = build_worlds(handoff, horizon_s="1/1")
    assert world_bundle["status"] == "PROPOSALS_READY"
    assert len(world_bundle["worlds"]) == 9
    assert world_bundle["provenance"]["proposal_origin"] == "prefix_measurement_derived"
    assert world_bundle["provenance"]["inferred_from_measurements"] is True
    assert world_bundle["provenance"]["sensitivity_design"]["focal_paths_shared"] is True
    assert world_bundle["provenance"]["sensitivity_design"]["opponent_only_shifts"] is True
    assert world_bundle["provenance"]["real_data_certified"] is False

    # Also verify strict_context_confirmed when on_pitch=1 and context documented
    strict_bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="clean_strict",
        match_id="synth_npz_strict_01",
        provider="idsse",
        pitch_status="provider_documented",
        period_configs=((1, 1000, 40, Fraction(99, 1), Fraction(1, 25)),),
        on_pitch_fill=1,
        allowed_roots=_roots(tmp_path),
    )
    strict_be = SyntheticNpzIndexedBackend(strict_bundle.index_path, allowed_roots=_roots(tmp_path))
    strict_res = build_npz_prefix_handoff(
        strict_be,
        match_id="synth_npz_strict_01",
        period=1,
        anchor_source_frame_id=1050,
        anchor_timestamp_s=Fraction(100, 1),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        context_decl=ContextDeclaration(
            attack_direction_status="provider_documented",
            roster_membership_status="provider_documented",
            actual_active_count_confirmed=True,
        ),
    )
    assert strict_res["ledger_record"]["cohort_assignment"] == "strict_context_confirmed"
    assert build_worlds(strict_res["prefix_handoff"], horizon_s="2/5")["status"] == "PROPOSALS_READY"


def test_missing_and_extra_defender_no_silent_drop(tmp_path: Path) -> None:
    """Missing defender (11v10), extra defender (12v11), and mid-prefix swap fail closed without silent drop."""
    roster = make_default_11v11_roster()
    # 1. Missing defender (away_11 invalid across prefix)
    arrays_miss, entries_miss = build_synthetic_tracking_arrays(
        roster=roster,
        period_configs=((1, 100, 15, Fraction(99, 1), Fraction(1, 25)),),
    )
    arrays_miss["valid"][:, 21] = False
    idx_miss, _, _ = _rewrite_npz_with_arrays(
        output_dir=tmp_path / "miss",
        fixture_name="miss",
        match_id="synth_miss",
        arrays=arrays_miss,
        index_entries=entries_miss,
        roster=roster,
    )
    res_miss = build_npz_prefix_handoff(
        SyntheticNpzIndexedBackend(idx_miss, allowed_roots=_roots(tmp_path)),
        match_id="synth_miss",
        period=1,
        anchor_source_frame_id=128,
        anchor_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=128,
        prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
        prior_window_s=Fraction(7, 25),
    )
    assert res_miss["ledger_record"]["online_eligible"] is False
    assert res_miss["ledger_record"]["prefix_quality"]["silent_opponent_drop_occurred"] is False
    assert "INCOMPLETE_ROSTER_NO_SILENT_DROP" in res_miss["ledger_record"]["reason_codes"]
    assert build_worlds(res_miss["prefix_handoff"])["status"] == "BLOCKED_EVALUATION"

    # 2. Extra defender (12v11 -> 23 players observed)
    roster_23 = roster + [{"player_id": "away_12", "team_id": "away", "source_label": "A12", "jersey_number": "12"}]
    arrays_23, entries_23 = build_synthetic_tracking_arrays(
        roster=roster_23,
        period_configs=((1, 200, 15, Fraction(99, 1), Fraction(1, 25)),),
    )
    idx_23, _, _ = _rewrite_npz_with_arrays(
        output_dir=tmp_path / "extra23",
        fixture_name="extra23",
        match_id="synth_23",
        arrays=arrays_23,
        index_entries=entries_23,
        roster=roster_23,
    )
    res_23 = build_npz_prefix_handoff(
        SyntheticNpzIndexedBackend(idx_23, allowed_roots=_roots(tmp_path)),
        match_id="synth_23",
        period=1,
        anchor_source_frame_id=228,
        anchor_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=228,
        prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
        prior_window_s=Fraction(7, 25),
    )
    assert res_23["ledger_record"]["online_eligible"] is False
    assert "ROSTER_IDENTITY_UNSTABLE_OVERLAP" in res_23["ledger_record"]["reason_codes"]

    # 3. Substitution swap mid-prefix
    arrays_swap, entries_swap = build_synthetic_tracking_arrays(
        roster=roster_23,
        period_configs=((1, 300, 15, Fraction(99, 1), Fraction(1, 25)),),
    )
    arrays_swap["valid"][:10, 22] = False
    arrays_swap["valid"][10:, 21] = False
    idx_swap, _, _ = _rewrite_npz_with_arrays(
        output_dir=tmp_path / "swap",
        fixture_name="swap",
        match_id="synth_swap",
        arrays=arrays_swap,
        index_entries=entries_swap,
        roster=roster_23,
    )
    res_swap = build_npz_prefix_handoff(
        SyntheticNpzIndexedBackend(idx_swap, allowed_roots=_roots(tmp_path)),
        match_id="synth_swap",
        period=1,
        anchor_source_frame_id=328,
        anchor_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=328,
        prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
        prior_window_s=Fraction(7, 25),
    )
    assert res_swap["ledger_record"]["online_eligible"] is False
    assert "ROSTER_IDENTITY_UNSTABLE_OVERLAP" in res_swap["ledger_record"]["reason_codes"]


def test_invalid_flags_ball_and_time_exclusions_and_rejections(tmp_path: Path) -> None:
    """Invalid flags/timestamps fail closed; invalid ball/gap/speed cases are EXCLUDED."""
    roster = make_default_11v11_roster()
    base_arrays, base_entries = build_synthetic_tracking_arrays(
        roster=roster,
        period_configs=((1, 500, 15, Fraction(99, 1), Fraction(1, 25)),),
    )
    cutoff_t = Fraction(99, 1) + Fraction(14, 25)

    # Corrupt flags / timestamps -> StorageIndexError
    for case_name, mutator in (
        ("bad_on_pitch", lambda a: a["on_pitch"].__setitem__((14, 0), 2)),
        ("bad_ball_in_play", lambda a: a["ball_in_play"].__setitem__(14, 2)),
        ("ball_conflict_and_valid", lambda a: a["ball_conflict"].__setitem__(14, True)),
        ("nan_timestamp", lambda a: a["timestamps"].__setitem__(14, float("nan"))),
        ("mismatch_timestamp", lambda a: a["timestamps"].__setitem__(14, 999.0)),
    ):
        arrs = {k: v.copy() for k, v in base_arrays.items()}
        mutator(arrs)
        idx, _, _ = _rewrite_npz_with_arrays(
            output_dir=tmp_path / case_name,
            fixture_name=case_name,
            match_id=f"synth_{case_name}",
            arrays=arrs,
            index_entries=base_entries,
            roster=roster,
        )
        with pytest.raises(StorageIndexError):
            build_npz_prefix_handoff(
                SyntheticNpzIndexedBackend(idx, allowed_roots=_roots(tmp_path)),
                match_id=f"synth_{case_name}",
                period=1,
                anchor_source_frame_id=528,
                anchor_timestamp_s=cutoff_t,
                prefix_cutoff_period=1,
                prefix_cutoff_source_frame_id=528,
                prefix_cutoff_timestamp_s=cutoff_t,
                prior_window_s=Fraction(7, 25),
            )

    # Ball invalid / conflict / inactive / airborne -> EXCLUDED (not silently promoted)
    def _set_ball_conflict(a: Dict[str, np.ndarray]) -> None:
        a["valid"][14, -1] = False
        a["ball_z_valid"][14] = False
        a["ball_conflict"][14] = True

    def _set_ball_missing(a: Dict[str, np.ndarray]) -> None:
        a["valid"][14, -1] = False
        a["ball_z_valid"][14] = False

    for case_name, mutator, expected_rc in (
        ("ball_missing", _set_ball_missing, "BALL_POSITION_MISSING_OR_CONFLICT"),
        ("ball_conflict", _set_ball_conflict, "BALL_POSITION_MISSING_OR_CONFLICT"),
        ("ball_inactive", lambda a: a["ball_in_play"].__setitem__(14, 0), "BALL_INACTIVE"),
        ("ball_airborne", lambda a: a["ball_z_m"].__setitem__(14, 0.75), "BALL_AIRBORNE_ABOVE_MAX_Z"),
    ):
        arrs = {k: v.copy() for k, v in base_arrays.items()}
        mutator(arrs)
        idx, _, _ = _rewrite_npz_with_arrays(
            output_dir=tmp_path / case_name,
            fixture_name=case_name,
            match_id=f"synth_{case_name}",
            arrays=arrs,
            index_entries=base_entries,
            roster=roster,
        )
        res = build_npz_prefix_handoff(
            SyntheticNpzIndexedBackend(idx, allowed_roots=_roots(tmp_path)),
            match_id=f"synth_{case_name}",
            period=1,
            anchor_source_frame_id=528,
            anchor_timestamp_s=cutoff_t,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=528,
            prefix_cutoff_timestamp_s=cutoff_t,
            prior_window_s=Fraction(7, 25),
        )
        assert res["ledger_record"]["online_eligible"] is False
        assert expected_rc in res["ledger_record"]["reason_codes"]

    # Gross speed spike (>15 m/s) -> EXCLUDED with KINEMATICS_GROSS_STEP_EXCEEDED
    arrs_spike = {k: v.copy() for k, v in base_arrays.items()}
    arrs_spike["xy"][14, 2, 0] += 5.0  # 5m in 0.04s = 125 m/s
    idx_spike, _, _ = _rewrite_npz_with_arrays(
        output_dir=tmp_path / "spike",
        fixture_name="spike",
        match_id="synth_spike",
        arrays=arrs_spike,
        index_entries=base_entries,
        roster=roster,
    )
    res_spike = build_npz_prefix_handoff(
        SyntheticNpzIndexedBackend(idx_spike, allowed_roots=_roots(tmp_path)),
        match_id="synth_spike",
        period=1,
        anchor_source_frame_id=528,
        anchor_timestamp_s=cutoff_t,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=528,
        prefix_cutoff_timestamp_s=cutoff_t,
        prior_window_s=Fraction(7, 25),
    )
    assert res_spike["ledger_record"]["online_eligible"] is False
    assert "KINEMATICS_GROSS_STEP_EXCEEDED" in res_spike["ledger_record"]["reason_codes"]


def test_unsupported_source_reader_dtype_path_digest_metadata_and_real_blocked(tmp_path: Path) -> None:
    """Fail-closed checks for unsupported backends, dtypes, paths, digests, metadata, and real adapter."""
    assert NPZ_BRIDGE_BLOCKER_SPEC["real_data_status"] == "BLOCKED_EVALUATION"
    assert NPZ_BRIDGE_BLOCKER_SPEC["crc_verified"] is False
    assert NPZ_BRIDGE_BLOCKER_SPEC["whole_archive_hashed"] is False

    # 1. Real backend blocked + blocked handoff contract
    real_adapter = BlockedRealDataAdapter()
    real_reader = NpzBoundedWindowReader(real_adapter)
    with pytest.raises(FullMatchLoadingForbiddenError):
        real_reader.load_full_match()
    with pytest.raises(BlockedRealAccessError):
        real_reader.read_prefix_window(
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        )
    with pytest.raises(BlockedRealAccessError):
        build_npz_prefix_handoff(
            real_adapter,
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        )
    blocked_res = build_npz_prefix_handoff(
        real_adapter,
        match_id="DFL-MAT-J03WMX",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=100,
        prefix_cutoff_timestamp_s=Fraction(4, 1),
        prior_window_s=Fraction(7, 25),
        return_blocked_on_real_adapter=True,
    )
    assert blocked_res["prefix_handoff"]["eligibility"] == "BLOCKED"
    assert build_worlds(blocked_res["prefix_handoff"])["status"] == "BLOCKED_EVALUATION"
    assert validate_prefix_for_admission(blocked_res["prefix_handoff"])["status"] == "BLOCKED_EVALUATION"

    # 2. Unsupported / duck-typed / subclass / shadowed backends rejected
    class _DuckBackend:
        def read_indexed_window(self, **kwargs: Any) -> Any:
            return None

        def load_full_match(self, *args: Any, **kwargs: Any) -> Any:
            return None

    class _SpoofedNpzSubclass(SyntheticNpzIndexedBackend):
        pass

    bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="valid_ref",
        match_id="synth_ref",
        period_configs=((1, 1000, 15, Fraction(99, 1), Fraction(1, 25)),),
        allowed_roots=_roots(tmp_path),
    )
    # Standard BoundedWindowReader still rejects raw SyntheticNpzIndexedBackend (unedited R08-B)
    raw_be = SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=_roots(tmp_path))
    with pytest.raises(BlockedRealAccessError, match="BLOCKED_UNPROVEN_BACKEND"):
        BoundedWindowReader(raw_be)  # type: ignore[arg-type]

    # NpzBoundedWindowReader rejects duck-typed, JSON-backend, and subclass spoofs
    for bad_be in (_DuckBackend(), _SpoofedNpzSubclass(bundle.index_path, allowed_roots=_roots(tmp_path))):
        with pytest.raises(BlockedRealAccessError, match="BLOCKED_UNPROVEN_BACKEND"):
            NpzBoundedWindowReader(bad_be)  # type: ignore[arg-type]

    json_idx = write_synthetic_indexed_fixture(
        output_dir=tmp_path,
        fixture_name="json_only",
        match_id="synth_json_only",
        provider="idsse",
        pitch_status="provider_documented",
        frames=[
            make_clean_synthetic_frame(
                period=1,
                source_frame_id=100 + i,
                t_s=Fraction(99, 1) + i * Fraction(1, 25),
                roster=make_default_11v11_roster(),
            )
            for i in range(8)
        ],
        allowed_roots=_roots(tmp_path),
    )
    with pytest.raises(BlockedRealAccessError, match="BLOCKED_UNPROVEN_BACKEND"):
        NpzBoundedWindowReader(SyntheticIndexedFixtureBackend(json_idx, allowed_roots=_roots(tmp_path)))  # type: ignore[arg-type]

    # Shadowed instance method rejected
    shadowed = SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=_roots(tmp_path))
    shadowed.read_indexed_window = lambda **kw: None  # type: ignore[method-assign]
    with pytest.raises(BlockedRealAccessError, match="BLOCKED_UNPROVEN_BACKEND"):
        NpzBoundedWindowReader(shadowed)

    # 3. Forbidden real match_id rejected
    with pytest.raises(BlockedRealAccessError, match="BLOCKED_REAL_DATA_NOT_AUTHORIZED"):
        read_npz_prefix_window(
            raw_be,
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1028,
            prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
            prior_window_s=Fraction(7, 25),
        )

    # 4. Forbidden real path blocked
    with pytest.raises(BlockedStorageAccessError, match="BLOCKED_REAL_DATA_NOT_AUTHORIZED"):
        SyntheticNpzIndexedBackend(
            Path("v2/runtime/cache/DFL-MAT-J03WMX_fake/fake.npz_index.json"),
            allowed_roots=(Path("."),),
        )

    # 5. Digest / metadata / archive_size_bytes / nested events rejections
    with pytest.raises(StorageIndexError, match="PROVENANCE_MISMATCH"):
        read_npz_prefix_window(
            raw_be,
            match_id="synth_ref",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1028,
            prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
            prior_window_s=Fraction(7, 25),
            expected_match_fingerprint_sha256="0" * 64,
        )

    idx_obj = json.loads(bundle.index_path.read_text(encoding="utf-8"))

    # archive_size_bytes mismatch
    bad_size_obj = copy.deepcopy(idx_obj)
    bad_size_obj["provenance"]["archive_provenance"]["archive_size_bytes"] = 1
    bad_size_path = tmp_path / "bad_size.npz_index.json"
    bad_size_path.write_text(json.dumps(bad_size_obj), encoding="utf-8")
    with pytest.raises(ProvenanceMismatchError, match="PROVENANCE_MISMATCH"):
        read_npz_prefix_window(
            SyntheticNpzIndexedBackend(bad_size_path, allowed_roots=_roots(tmp_path)),
            match_id="synth_ref",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1028,
            prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
            prior_window_s=Fraction(7, 25),
        )

    # nested 'events' in provenance rejected
    nested_ev_obj = copy.deepcopy(idx_obj)
    nested_ev_obj["provenance"]["events"] = [{"leak": 1}]
    nested_ev_path = tmp_path / "nested_ev.npz_index.json"
    nested_ev_path.write_text(json.dumps(nested_ev_obj), encoding="utf-8")
    with pytest.raises(FutureLeakageError, match="EVENT_LEAKAGE_FORBIDDEN"):
        read_npz_prefix_window(
            SyntheticNpzIndexedBackend(nested_ev_path, allowed_roots=_roots(tmp_path)),
            match_id="synth_ref",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1028,
            prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
            prior_window_s=Fraction(7, 25),
        )

    # 6. Unsupported dtype (>f8) and compressed NPZ rejected
    roster = make_default_11v11_roster()
    arrs_be, entries_be = build_synthetic_tracking_arrays(
        roster=roster,
        period_configs=((1, 1000, 15, Fraction(99, 1), Fraction(1, 25)),),
    )
    arrs_be["xy"] = arrs_be["xy"].astype(">f8")
    idx_be, _, _ = _rewrite_npz_with_arrays(
        output_dir=tmp_path / "be_dtype",
        fixture_name="be_dtype",
        match_id="synth_be",
        arrays=arrs_be,
        index_entries=entries_be,
        roster=roster,
    )
    with pytest.raises(NpyFormatError, match="UNSUPPORTED_ENDIAN"):
        read_npz_prefix_window(
            SyntheticNpzIndexedBackend(idx_be, allowed_roots=_roots(tmp_path)),
            match_id="synth_be",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1028,
            prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
            prior_window_s=Fraction(7, 25),
        )

    arrs_comp, entries_comp = build_synthetic_tracking_arrays(
        roster=roster,
        period_configs=((1, 1000, 15, Fraction(99, 1), Fraction(1, 25)),),
    )
    idx_comp, _, _ = _rewrite_npz_with_arrays(
        output_dir=tmp_path / "comp",
        fixture_name="comp",
        match_id="synth_comp",
        arrays=arrs_comp,
        index_entries=entries_comp,
        roster=roster,
        compressed=True,
    )
    with pytest.raises(ZipFormatError, match="COMPRESSED_MEMBER_REJECTED"):
        read_npz_prefix_window(
            SyntheticNpzIndexedBackend(idx_comp, allowed_roots=_roots(tmp_path)),
            match_id="synth_comp",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1028,
            prefix_cutoff_timestamp_s=Fraction(99, 1) + Fraction(14, 25),
            prior_window_s=Fraction(7, 25),
        )


def test_future_sentinel_mutation_invariance_and_logical_read_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutating future rows and events_canary bytes leaves online prefix bit-identical; trace confirms zero overlap."""
    bundle_a = write_synthetic_npz_fixture(
        output_dir=tmp_path / "a",
        fixture_name="canary",
        match_id="synth_canary_bridge",
        period_configs=((1, 100, 30, Fraction(10, 1), Fraction(1, 25)),),
        include_events_canary=True,
        allowed_roots=_roots(tmp_path),
    )
    idx_obj = json.loads(bundle_a.index_path.read_text(encoding="utf-8"))
    ev_range = ByteRange(*idx_obj["events_byte_range"], label="events_byte_range")

    # Mutate future rows (15..29) and events_canary.npy payload in copy B
    dir_b = tmp_path / "b"
    dir_b.mkdir(parents=True, exist_ok=True)
    npz_b = dir_b / bundle_a.npz_path.name
    idx_b = dir_b / bundle_a.index_path.name
    arch_bytes = bytearray(bundle_a.npz_path.read_bytes())

    forbidden_future_ranges: List[ByteRange] = []
    with bundle_a.npz_path.open("rb") as fh:
        tr = TrackedArchiveReader(fh, archive_size=len(arch_bytes))
        zd = parse_zip_directory(tr)
        for mname in zd.members:
            mem = open_stored_member(tr, zd, mname)
            if mname == "events_canary.npy":
                arch_bytes[mem.data_offset : mem.data_end] = b"\x55" * (mem.data_end - mem.data_offset)
                forbidden_future_ranges.append(ByteRange(mem.data_offset, mem.data_end, label="events_canary"))
            else:
                lay = parse_npy_member_header(tr, mem)
                fut_start = lay.data_offset + 15 * lay.row_stride_bytes
                forbidden_future_ranges.append(ByteRange(fut_start, mem.data_end, label=f"future_{mname}"))
                if mname in ("xy.npy", "timestamps.npy", "valid.npy"):
                    arch_bytes[fut_start : mem.data_end] = b"\xff" * (mem.data_end - fut_start)

    npz_b.write_bytes(bytes(arch_bytes))
    idx_b.write_text(json.dumps(copy.deepcopy(idx_obj), indent=2, sort_keys=True), encoding="utf-8")

    # Forbid np.load / zipfile extraction / pickle during bridge read
    def _forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Forbidden full-archive/pickle tool called during NPZ bridge read")

    monkeypatch.setattr(np, "load", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extract", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extractall", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "read", _forbidden)
    monkeypatch.setattr(pickle, "load", _forbidden)
    monkeypatch.setattr(pickle, "loads", _forbidden)

    # Cutoff at row 14: fid = 100 + 14*2 = 128, t = 10 + 14/25
    cutoff_t = Fraction(10, 1) + Fraction(14, 25)
    res_a = build_npz_prefix_handoff(
        SyntheticNpzIndexedBackend(bundle_a.index_path, allowed_roots=_roots(tmp_path)),
        match_id="synth_canary_bridge",
        period=1,
        anchor_source_frame_id=128,
        anchor_timestamp_s=cutoff_t,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=128,
        prefix_cutoff_timestamp_s=cutoff_t,
        prior_window_s=Fraction(7, 25),
    )
    res_b = build_npz_prefix_handoff(
        SyntheticNpzIndexedBackend(idx_b, allowed_roots=_roots(tmp_path)),
        match_id="synth_canary_bridge",
        period=1,
        anchor_source_frame_id=128,
        anchor_timestamp_s=cutoff_t,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=128,
        prefix_cutoff_timestamp_s=cutoff_t,
        prior_window_s=Fraction(7, 25),
    )

    assert res_a["window_slice"].frames == res_b["window_slice"].frames
    assert res_a["ledger_record"] == res_b["ledger_record"]
    ha = unfreeze_to_json_dict(res_a["prefix_handoff"])
    hb = unfreeze_to_json_dict(res_b["prefix_handoff"])
    for h in (ha, hb):
        h["source_provenance"]["io_bounds"].pop("read_elapsed_ms", None)
        h["source_provenance"]["io_bounds"].pop("peak_rss_bytes", None)
    assert ha == hb

    # Verify logical read trace never overlaps events_byte_range or any future row payload
    io_stats = res_a["storage_io_stats"]
    assert io_stats["row_bytes_read"] == 8 * 610
    assert io_stats["total_logical_bytes_read"] < io_stats["archive_size_bytes"]
    for r_start, r_end in io_stats["read_ranges"]:
        r_br = ByteRange(r_start, r_end)
        assert not r_br.overlaps(ev_range)
        for f_br in forbidden_future_ranges:
            assert not r_br.overlaps(f_br), f"Read {r_br} overlapped forbidden {f_br}"


def test_dual_cutoff_boundaries_posthoc_caps_and_immutability(tmp_path: Path) -> None:
    """Verify exact dual cutoffs, same-period enforcement, sealed posthoc, resource caps, and immutability."""
    bundle = write_synthetic_npz_fixture(
        output_dir=tmp_path,
        fixture_name="dual_cap",
        match_id="synth_dual_cap",
        period_configs=(
            (1, 1000, 40, Fraction(99, 1), Fraction(1, 25)),
            (2, 5000, 20, Fraction(0, 1), Fraction(1, 25)),
        ),
        allowed_roots=_roots(tmp_path),
    )
    be = SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=_roots(tmp_path))
    reader = NpzBoundedWindowReader(be)

    # Dual cutoff: fid=1040 (row 20, t=499/5=99.80) stricter than timestamp=100/1 (row 25)
    s_fid_strict = reader.read_prefix_window(
        match_id="synth_dual_cap",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1040,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
    )
    assert s_fid_strict.io_bounds.max_exposed_source_frame_id == 1040
    assert s_fid_strict.io_bounds.max_exposed_timestamp_s == Fraction(499, 5)
    assert s_fid_strict.frames[-1].storage_row_index == 20

    # Dual cutoff: timestamp=499/5 (row 20) stricter than fid=1050 (row 25)
    s_ts_strict = reader.read_prefix_window(
        match_id="synth_dual_cap",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,
        prefix_cutoff_timestamp_s=Fraction(499, 5),
        prior_window_s=Fraction(7, 25),
    )
    assert s_ts_strict.io_bounds.max_exposed_source_frame_id == 1040
    assert s_ts_strict.io_bounds.max_exposed_timestamp_s == Fraction(499, 5)

    # Standard BoundedWindowReader(TrustedSyntheticNpzAdapter) works identically
    std_reader = BoundedWindowReader(TrustedSyntheticNpzAdapter(be))
    s_std = std_reader.read_prefix_window(
        match_id="synth_dual_cap",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1040,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
    )
    assert s_std.frames == s_fid_strict.frames

    # Cross-period / anchor > cutoff / include_events / horizon_window_s fail closed
    with pytest.raises(FutureLeakageError):
        reader.read_prefix_window(
            match_id="synth_dual_cap",
            period=1,
            prefix_cutoff_period=2,
            prefix_cutoff_source_frame_id=1040,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
        )
    with pytest.raises(FutureLeakageError):
        reader.read_prefix_window(
            match_id="synth_dual_cap",
            period=1,
            anchor_source_frame_id=1042,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1040,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
        )
    with pytest.raises(FutureLeakageError, match="EVENT_LEAKAGE_FORBIDDEN"):
        reader.read_prefix_window(
            match_id="synth_dual_cap",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1040,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
            include_events=True,
        )

    # inspect_index_only + snap_candidate_grid_causal + sealed posthoc
    _, refs = TrustedSyntheticNpzAdapter(be).inspect_index_only(expected_match_id="synth_dual_cap")
    grid = snap_candidate_grid_causal(refs, period=1)
    assert len(grid) >= 1 and grid[0]["anchor_found"] is True

    elig = evaluate_prefix_window_eligibility(s_ts_strict)
    sealed_rec = rank_and_build_eligibility_ledger(
        match_id="synth_dual_cap",
        provider="idsse",
        match_fingerprint_sha256=bundle.match_fingerprint_sha256,
        official_checksum_verified=False,
        license_status="synthetic_test_fixture_only",
        records=[elig["ledger_record"]],
    )["records"][0]

    with pytest.raises(FutureLeakageError):
        reader.read_posthoc_horizon_window(
            match_id="synth_dual_cap",
            period=1,
            anchor_source_frame_id=1040,
            anchor_timestamp_s=Fraction(499, 5),
            horizon_window_s=Fraction(2, 5),
            online_decision_sealed=False,
        )
    posthoc_slice = reader.read_posthoc_horizon_window(
        match_id="synth_dual_cap",
        period=1,
        anchor_source_frame_id=1040,
        anchor_timestamp_s=Fraction(499, 5),
        horizon_window_s=Fraction(2, 5),
        online_decision_sealed=True,
    )
    posthoc_rec = evaluate_posthoc_horizon_availability(
        sealed_ledger_record=sealed_rec,
        posthoc_slice=posthoc_slice,
    )
    assert posthoc_rec["online_eligible"] is True
    assert posthoc_rec["cohort_rank"] == 1
    assert posthoc_rec["horizon_availability"]["0.4s"]["available"] is True
    assert posthoc_rec["horizon_availability"]["1.0s"]["reason_code"] == "HORIZON_PERIOD_TRUNCATED"

    # Resource caps (frames, bytes, metadata+index+headers, read_ranges, npy_header)
    for cap_kwargs, exc_type in (
        ({"max_frames_cap": 4}, StorageBudgetExceededError),
        ({"max_bytes_cap": 1000}, StorageBudgetExceededError),
        ({"max_bytes_cap": len(bundle.index_path.read_bytes()) + 128}, StorageBudgetExceededError),
        ({"max_metadata_bytes_cap": 500}, StorageBudgetExceededError),
        ({"max_metadata_bytes_cap": len(bundle.index_path.read_bytes()) + 128}, StorageBudgetExceededError),
        ({"max_read_ranges_cap": 5}, StorageBudgetExceededError),
        ({"max_npy_header_bytes": 32}, NpyFormatError),
    ):
        capped_be = SyntheticNpzIndexedBackend(
            bundle.index_path,
            allowed_roots=_roots(tmp_path),
            **cap_kwargs,  # type: ignore[arg-type]
        )
        with pytest.raises(exc_type):
            read_npz_prefix_window(
                capped_be,
                match_id="synth_dual_cap",
                period=1,
                prefix_cutoff_period=1,
                prefix_cutoff_source_frame_id=1040,
                prefix_cutoff_timestamp_s=Fraction(499, 5),
                prior_window_s=Fraction(7, 25),
            )

    # Immutability of slice and bridge handoff
    res = build_npz_prefix_handoff(
        be,
        match_id="synth_dual_cap",
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1040,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
    )
    with pytest.raises(FrozenInstanceError):
        res["window_slice"].status = "BAD"  # type: ignore[misc]
    with pytest.raises(TypeError):
        res["window_slice"].frames[0].players["home_01"] = None  # type: ignore[index]
    with pytest.raises(TypeError):
        res["prefix_handoff"]["eligibility"] = "BLOCKED"
    with pytest.raises(TypeError):
        res["storage_io_stats"]["crc_verified"] = True


def test_zip64_eocd_archive_through_bridge(tmp_path: Path) -> None:
    """Verify explicit ZIP64 EOCD/Locator/CD extra fields parse cleanly through the bridge."""
    import io
    import zlib

    roster = make_default_11v11_roster()
    arrays, entries = build_synthetic_tracking_arrays(
        roster=roster,
        period_configs=((1, 1000, 15, Fraction(99, 1), Fraction(1, 25)),),
    )

    out = bytearray()
    cd_records = bytearray()
    for name, arr in arrays.items():
        buf = io.BytesIO()
        np.lib.format.write_array(buf, arr, version=(2, 0), allow_pickle=False)
        data = buf.getvalue()
        name_bytes = f"{name}.npy".encode("ascii")
        crc = zlib.crc32(data) & 0xFFFFFFFF
        lfh_off = len(out)
        lfh_extra = struct.pack("<HHQQ", 0x0001, 16, len(data), len(data))
        out.extend(
            struct.pack(
                "<4sHHHHHIIIHH",
                b"PK\x03\x04",
                45,
                0,
                0,
                0,
                0,
                crc,
                0xFFFFFFFF,
                0xFFFFFFFF,
                len(name_bytes),
                len(lfh_extra),
            )
        )
        out.extend(name_bytes)
        out.extend(lfh_extra)
        out.extend(data)

        cd_extra = struct.pack("<HHQQQ", 0x0001, 24, len(data), len(data), lfh_off)
        cd_records.extend(
            struct.pack(
                "<4sHHHHHHIIIHHHHHII",
                b"PK\x01\x02",
                45,
                45,
                0,
                0,
                0,
                0,
                crc,
                0xFFFFFFFF,
                0xFFFFFFFF,
                len(name_bytes),
                len(cd_extra),
                0,
                0,
                0,
                0,
                0xFFFFFFFF,
            )
        )
        cd_records.extend(name_bytes)
        cd_records.extend(cd_extra)

    cd_off = len(out)
    cd_size = len(cd_records)
    out.extend(cd_records)
    z64_eocd_off = len(out)
    n_entries = len(arrays)
    out.extend(struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, n_entries, n_entries, cd_size, cd_off))
    out.extend(struct.pack("<4sIQI", b"PK\x06\x07", 0, z64_eocd_off, 1))
    out.extend(struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0))

    z64_dir = tmp_path / "zip64"
    z64_dir.mkdir(parents=True, exist_ok=True)
    npz_path = z64_dir / "z64.arrays.npz"
    idx_path = z64_dir / "z64.npz_index.json"
    npz_path.write_bytes(bytes(out))
    arch_sha = hashlib.sha256(out).hexdigest()
    fp_hex = hashlib.sha256(f"synthetic_npz|synth_z64|idsse|{arch_sha}".encode("utf-8")).hexdigest()
    idx_path.write_text(
        json.dumps(
            {
                "schema_version": "rton.synthetic_npz_indexed_fixture.v1",
                "source_kind": "synthetic_fixture",
                "npz_file": npz_path.name,
                "provenance": {
                    "contract_version": "v2-001b.1",
                    "source_kind": "synthetic_fixture",
                    "provider": "idsse",
                    "match_id": "synth_z64",
                    "raw_sha256": [
                        ["z64_home.synthetic", hashlib.sha256(b"h").hexdigest()],
                        ["z64_away.synthetic", hashlib.sha256(b"a").hexdigest()],
                        ["z64_events.synthetic", hashlib.sha256(b"e").hexdigest()],
                    ],
                    "match_fingerprint_sha256": fp_hex,
                    "official_checksum_verified": False,
                    "license_status": "synthetic_test_fixture_only",
                    "pitch_status": "provider_documented",
                    "pitch_dimensions_m": ["105/1", "68/1"],
                    "source_convention": "lower_left_metres_synthetic",
                    "read_backend": "bounded_zip_stored_npy_slice",
                    "archive_provenance": {
                        "trusted_archive_sha256": arch_sha,
                        "archive_size_bytes": len(out),
                    },
                },
                "roster": roster,
                "frames_index": entries,
            },
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    be = SyntheticNpzIndexedBackend(idx_path, allowed_roots=_roots(tmp_path))
    cutoff_t = Fraction(99, 1) + Fraction(14, 25)
    res = build_npz_prefix_handoff(
        be,
        match_id="synth_z64",
        period=1,
        anchor_source_frame_id=1028,
        anchor_timestamp_s=cutoff_t,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1028,
        prefix_cutoff_timestamp_s=cutoff_t,
        prior_window_s=Fraction(7, 25),
    )
    assert res["prefix_handoff"]["eligibility"] == "ELIGIBLE"
    assert build_worlds(res["prefix_handoff"], horizon_s="1/1")["status"] == "PROPOSALS_READY"
