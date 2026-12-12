"""Focused synthetic-only tests for TEMPO R10-C end-to-end pipeline composition."""

from __future__ import annotations

import copy
import json
import pickle
import zipfile
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pytest

from v3.rton.empirical.acceptance.provenance_039 import (
    admit_synthetic_pipeline_bundles,
    build_synthetic_admission_approval,
    compute_canonical_sha256,
    validate_world_bundle_provenance,
)
from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.pipeline_040.fixtures_040 import (
    OWNED_PIPELINE_DIR,
    build_empty_candidate_11v11_npz_fixture,
    build_joint_vs_relaxed_witness_11v11_npz_fixture,
    build_reachable_11v11_npz_fixture,
)
from v3.rton.empirical.pipeline_040.metrics_040 import ResourceLimits
from v3.rton.empirical.pipeline_040.pipeline_040 import (
    AnchorSpec,
    SyntheticApprovalContext,
    build_pipeline_report,
    format_markdown_report,
    run_anchor_horizon,
    run_synthetic_pilot,
)
from v3.rton.empirical.pipeline_040.translation_040 import (
    WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION,
    WorldProvenanceTranslationError,
    translate_world_bundle_for_provenance_039,
    verify_prefix_digest_compatibility,
)
from v3.rton.empirical.scenarios.candidates_040 import build_candidates
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.empirical.storage.io_tracker import TrackedArchiveReader
from v3.rton.empirical.storage.npy_slice import parse_npy_member_header
from v3.rton.empirical.storage.zip_stored import open_stored_member, parse_zip_directory
from v3.rton.quality_gate.adapter import GATE_REASON_INFERRED_PATH_FORBIDDEN, admit_toy_world

EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"


def _approval_ctx() -> SyntheticApprovalContext:
    return SyntheticApprovalContext(
        approved_by="r10c_pytest_harness",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
        assumption_conditional=True,
    )


def _roots(tmp_path: Path) -> tuple[Path, ...]:
    return (tmp_path,)


def test_world_provenance_translation_checked_and_rejects_conflicts(tmp_path: Path) -> None:
    """Checked translation resolves trajectories_039->provenance_039 conflict and fails closed on tampering."""
    b = build_reachable_11v11_npz_fixture(tmp_path / "trans", allowed_roots=_roots(tmp_path))
    be = SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path))
    bridge = build_npz_prefix_handoff(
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
    prefix = unfreeze_to_json_dict(bridge["prefix_handoff"])
    compat = verify_prefix_digest_compatibility(prefix)
    assert compat["equal"] is True

    raw_wb = build_worlds(prefix, horizon_s="1/1")
    assert raw_wb["status"] == "PROPOSALS_READY"
    # Confirm raw world_bundle fails provenance_039 directly due to schema mismatch
    direct_prov = validate_world_bundle_provenance(raw_wb, prefix=prefix)
    assert direct_prov["valid"] is False

    raw_snapshot = copy.deepcopy(raw_wb)
    trans = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix)
    assert raw_wb == raw_snapshot  # zero input mutation
    norm_wb = trans["normalized_world_bundle"]
    manifest = trans["transformation_manifest"]
    assert manifest["schema_version"] == WORLD_PROVENANCE_TRANSLATION_SCHEMA_VERSION
    assert trans["raw_world_bundle_digest_sha256"] != trans["normalized_world_bundle_digest_sha256"]
    assert manifest["preserved_invariants"]["config_unchanged"] is True
    assert manifest["preserved_invariants"]["worlds_unchanged"] is True
    assert manifest["preserved_invariants"]["nominal_states_unchanged"] is True
    assert manifest["preserved_invariants"]["forced_flags"] is False
    assert manifest["preserved_invariants"]["recast_as_independent"] is False

    # Normalized bundle passes provenance_039 directly
    norm_prov = validate_world_bundle_provenance(norm_wb, prefix=prefix, expected_horizon_s="1/1")
    assert norm_prov["valid"] is True
    assert norm_prov["status"] == "PROPOSALS_READY"

    # Candidate plan identity & config invariance between raw and normalized bundles
    c_raw = build_candidates(raw_wb, max_candidates=64)
    c_norm = build_candidates(norm_wb, max_candidates=64)
    assert c_raw["plans"] == c_norm["plans"]
    assert c_raw["ledger"] == c_norm["ledger"]

    # Negative checks: duplicate aliases, disagreement, missing evidence, forced flags, recasting
    def _mutate(fn: Any) -> Dict[str, Any]:
        bad = copy.deepcopy(raw_wb)
        fn(bad)
        return bad

    bad_cases = [
        _mutate(lambda d: d["provenance"]["diagnostics"].__setitem__("complete", True)),
        _mutate(lambda d: d["provenance"]["diagnostics"].__setitem__("quality_ok", True)),
        _mutate(lambda d: d["provenance"].__setitem__("source_prefix_digest_sha256", d["provenance"]["source_prefix_digest"])),
        _mutate(lambda d: d["provenance"].__setitem__("prefix_digest_sha256", "0" * 64)),
        _mutate(lambda d: d["provenance"]["diagnostics"].pop("world_complete")),
        _mutate(lambda d: d["provenance"]["diagnostics"].pop("world_quality_ok")),
        _mutate(lambda d: d["provenance"].pop("source_prefix_digest")),
        _mutate(lambda d: d["provenance"]["diagnostics"].__setitem__("world_complete", False)),
        _mutate(lambda d: d["provenance"]["diagnostics"].__setitem__("world_quality_ok", "true")),
        _mutate(lambda d: d["provenance"].__setitem__("source_prefix_digest", "a" * 64)),
        _mutate(lambda d: d["worlds"][0].__setitem__("complete", False)),
        _mutate(lambda d: d["provenance"].__setitem__("anchor_key", "other|1|1")),
        _mutate(lambda d: d["provenance"].__setitem__("path_origin", "explicit_rational_declaration")),
        _mutate(lambda d: d["provenance"].__setitem__("inferred_from_measurements", False)),
    ]
    for bad_wb in bad_cases:
        with pytest.raises(WorldProvenanceTranslationError):
            translate_world_bundle_for_provenance_039(bad_wb, prefix=prefix)


def test_end_to_end_reachable_11v11_three_horizons_and_pilot_ceilings(tmp_path: Path) -> None:
    """Reachable 11v11 NPZ fixture runs all 3 horizons end-to-end with matrix parity, bounds, and telemetry."""
    b = build_reachable_11v11_npz_fixture(tmp_path / "reach", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    pilot = run_synthetic_pilot(
        [spec],
        horizons=("2/5", "1/1", "2/1"),
        approval_context=_approval_ctx(),
        limits=ResourceLimits(max_candidates=16),
    )
    assert pilot["status"] == "PILOT_SYNTHETIC_RUN_COMPLETE"
    assert pilot["incomplete"] is False
    assert len(pilot["runs"]) == 3

    by_h = {r["horizon_s"]: r for r in pilot["runs"]}

    # H=2/5: one-pass nonempty, two-pass impossible (0 two-pass plans)
    r_04 = by_h["2/5"]
    assert r_04["admitted"] is True
    assert r_04["candidate_ledger"]["retained_count"] > 0
    assert all(len(p["passes"]) == 1 for p in r_04["candidate_bundle"]["plans"])

    # H=1/1: nonempty one-pass AND two-pass; H=2/1: nonempty two-pass; both jointly VALID
    for h_str in ("1/1", "2/1"):
        run = by_h[h_str]
        assert run["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
        assert run["admitted"] is True
        plans = run["candidate_bundle"]["plans"]
        if h_str == "1/1":
            assert any(len(p["passes"]) == 1 for p in plans)
        assert any(len(p["passes"]) == 2 for p in plans)

        ledger = run["evaluation"]["ledger"]
        assert ledger["matrix_parity"]["plan_ids_identical_and_ordered"] is True
        assert ledger["matrix_parity"]["world_ids_identical_and_ordered"] is True
        assert ledger["matrix_parity"]["certified_pairs_checked"] == len(plans) * 9
        assert ledger["matrix_parity"]["certified_capped_pairs"] == 0
        assert any(row["E"] == "VALID" and row["joint_E"] == "VALID" for row in ledger["per_plan_witness_ledger"])
        assert ledger["distinct_first_action_count"] >= 1
        assert run["logical_bytes_read"] > 0
        assert all(v >= 0.0 for v in run["stage_timings_s"].values())
        assert run["memory"]["tracemalloc_peak_bytes"] > 0
        if run["memory"]["os_measurement_available"]:
            assert run["memory"]["peak_working_set_bytes"] > 0

    checks = pilot["observed_vs_ceilings"]["checks"]
    assert all(v is True for v in checks.values() if v is not None)

    report = build_pipeline_report(pilot, git_head=EXPECTED_GIT_HEAD)
    md = format_markdown_report(report)
    assert "BLOCKED_EVALUATION" in md
    assert report["independent_final_acceptance_claimed"] is False


def test_closed_contact_and_joint_vs_relaxed_witness_diff(tmp_path: Path) -> None:
    """Closed contact (d^2=1/4) and latent witness fixture produces joint_E='INVALID' vs relaxed_E='VALID'."""
    b = build_joint_vs_relaxed_witness_11v11_npz_fixture(tmp_path / "witness", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    run = run_anchor_horizon(spec, horizon_s="1/1", approval_context=_approval_ctx())
    assert run["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    eval_ledger = run["evaluation"]["ledger"]
    diff_ids = eval_ledger["joint_vs_relaxed_diff_plan_ids"]
    assert len(diff_ids) >= 1

    diff_rows = [r for r in eval_ledger["per_plan_witness_ledger"] if r["plan_id"] in diff_ids]
    assert any(
        r["joint_E"] == "INVALID"
        and r["relaxed_E"] == "VALID"
        and "pos_py" in r["block_witnesses"][0]
        and "pos_ny" in r["block_witnesses"][1]
        for r in diff_rows
    )

    # Also verify exact closed contact (d^2 == 1/4, contact == True) from away_03 in nominal
    cert_plans = run["evaluation"]["certified_output"]["plans"]
    found_closed_contact = False
    for cp_row in cert_plans:
        nom_pair = cp_row["pairs"][0]  # nominal world
        for chk in nom_pair.get("evidence", {}).get("checks", []):
            opp = chk.get("evidence", {}).get("opponents", {}).get("away_03")
            if opp and opp.get("distance_squared") == "1/4" and opp.get("contact") is True:
                found_closed_contact = True
    assert found_closed_contact is True


def test_empty_zero_candidate_case(tmp_path: Path) -> None:
    """Empty candidate universe (all teammates >= 55m away) evaluates cleanly with 0 plans."""
    b = build_empty_candidate_11v11_npz_fixture(tmp_path / "empty", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1050,
        prefix_cutoff_timestamp_s=Fraction(100, 1),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1050,
        anchor_timestamp_s=Fraction(100, 1),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    run = run_anchor_horizon(spec, horizon_s="1/1", approval_context=_approval_ctx())
    assert run["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert run["candidate_ledger"]["retained_count"] == 0
    assert run["candidate_ledger"]["considered"] == 114200
    assert run["evaluation"]["ledger"]["matrix_parity"]["certified_pairs_checked"] == 0
    assert run["evaluation"]["ledger"]["matrix_parity"]["baseline_pairs_attempted"] == 0
    assert run["evaluation"]["ledger"]["matrix_parity"]["baseline_blocks_attempted"] == 0


def test_real_source_blocked_without_file_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real tracking IDs, BlockedRealDataAdapter, and allow_real_data=True return BLOCKED_EVALUATION without opening files."""
    b = build_empty_candidate_11v11_npz_fixture(tmp_path / "real_flag", allowed_roots=_roots(tmp_path))
    be = SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path))

    opened_paths: list[str] = []
    orig_open = Path.open

    def _spy_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        opened_paths.append(str(self))
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", _spy_open)

    # 1. BlockedRealDataAdapter
    res1 = run_anchor_horizon(
        AnchorSpec(
            backend=BlockedRealDataAdapter(),
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizon_s="1/1",
        approval_context=_approval_ctx(),
    )
    assert res1["status"] == "BLOCKED_EVALUATION"
    assert res1["admitted"] is False
    assert res1["evaluation"] is None
    assert opened_paths == []

    # 2. allow_real_data=True on synthetic backend still blocks without opening
    res2 = run_anchor_horizon(
        AnchorSpec(
            backend=be,
            match_id=b.match_id,
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1050,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizon_s="1/1",
        approval_context=_approval_ctx(),
        allow_real_data=True,
    )
    assert res2["status"] == "BLOCKED_EVALUATION"
    assert opened_paths == []

    # 3. metrica_game_1 blocked without opening
    res3 = run_anchor_horizon(
        AnchorSpec(
            backend=be,
            match_id="metrica_game_1",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1050,
            prefix_cutoff_timestamp_s=Fraction(100, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizon_s="1/1",
        approval_context=_approval_ctx(),
    )
    assert res3["status"] == "BLOCKED_EVALUATION"
    assert opened_paths == []


def test_tamper_stale_missing_approval_and_frozen_gate_separation(tmp_path: Path) -> None:
    """Missing/stale/wrong-HEAD/tampered approvals fail closed; frozen quality gate rejects measurement-derived."""
    b = build_reachable_11v11_npz_fixture(tmp_path / "tamper", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )

    # 1. Missing approval -> blocked
    no_app = run_anchor_horizon(spec, horizon_s="1/1", approval=None, approval_context=None)
    assert no_app["admitted"] is False
    assert no_app["status"] == "BLOCKED_EVALUATION"
    assert no_app["evaluation"] is None

    # 2. Stale / expired approval -> REJECTED_STALE_APPROVAL
    stale_ctx = SyntheticApprovalContext(
        approved_by="r10c_pytest_harness",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-08T00:00:00Z",
        expires_utc="2026-12-09T00:00:00Z",
        evaluation_utc="2026-12-10T10:00:00Z",
    )
    stale_run = run_anchor_horizon(spec, horizon_s="1/1", approval_context=stale_ctx)
    assert stale_run["admitted"] is False
    assert stale_run["status"] == "REJECTED_STALE_APPROVAL"
    assert stale_run["evaluation"] is None

    # 3. Direct bundle tamper after approval fails closed
    good_run = run_anchor_horizon(spec, horizon_s="1/1", approval_context=_approval_ctx())
    assert good_run["admitted"] is True
    bridge = build_npz_prefix_handoff(
        spec.backend,
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    prefix = unfreeze_to_json_dict(bridge["prefix_handoff"])
    norm_wb = copy.deepcopy(good_run["normalized_world_bundle"])
    cand_b = copy.deepcopy(good_run["candidate_bundle"])
    app = build_synthetic_admission_approval(
        prefix=prefix,
        world_bundle=norm_wb,
        candidate_bundle=cand_b,
        approved_by="r10c_pytest_harness",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
    )
    # Tamper candidate plan ball_path
    tampered_cand = copy.deepcopy(cand_b)
    tampered_cand["plans"][0]["ball_path"][0][1] = "999/1"
    tamper_res = admit_synthetic_pipeline_bundles(
        prefix=prefix,
        world_bundle=norm_wb,
        candidate_bundle=tampered_cand,
        approval=app,
        require_full_11v11=True,
        expected_horizon_s="1/1",
        expected_git_head=EXPECTED_GIT_HEAD,
        evaluation_utc="2026-12-10T10:00:00Z",
    )
    assert tamper_res["admitted"] is False

    # 4. Frozen quality_gate.adapter separation check
    obs_prefix = {
        pid: [{"timestamp_sec": Fraction(fr["t_s"]), "x": float(Fraction(fr["players"][pid]["x_m"])), "y": float(Fraction(fr["players"][pid]["y_m"])), "period": 1, "xy_valid": True} for fr in prefix["frames"]]
        for pid in prefix["roster"]
    }
    fg_res = admit_toy_world(
        observed_prefix=obs_prefix,
        scenario_world=norm_wb["worlds"][0],
        roster=norm_wb["config"]["roster"],
        horizon="1/1",
        prefix_cutoff_sec=Fraction(3, 5),
        path_origin="prefix_measurement_derived",
    )
    assert fg_res["admitted"] is False
    assert GATE_REASON_INFERRED_PATH_FORBIDDEN in fg_res["reasons"]


def test_future_sentinel_and_events_canary_no_leak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mutating future NPZ rows and events_canary leaves full pipeline outputs and digests bit-identical."""
    bundle_a = build_reachable_11v11_npz_fixture(
        tmp_path / "canary_a",
        fixture_name="canary",
        match_id="synth_r10c_canary_01",
        include_events_canary=True,
        allowed_roots=_roots(tmp_path),
    )

    dir_b = tmp_path / "canary_b"
    dir_b.mkdir(parents=True, exist_ok=True)
    npz_b = dir_b / bundle_a.npz_path.name
    idx_b = dir_b / bundle_a.index_path.name
    arch_bytes = bytearray(bundle_a.npz_path.read_bytes())

    with bundle_a.npz_path.open("rb") as fh:
        tr = TrackedArchiveReader(fh, archive_size=len(arch_bytes))
        zd = parse_zip_directory(tr)
        for mname in zd.members:
            mem = open_stored_member(tr, zd, mname)
            if mname == "events_canary.npy":
                arch_bytes[mem.data_offset : mem.data_end] = b"\x55" * (mem.data_end - mem.data_offset)
            else:
                lay = parse_npy_member_header(tr, mem)
                fut_start = lay.data_offset + 16 * lay.row_stride_bytes
                if mname in ("xy.npy", "timestamps.npy", "valid.npy"):
                    arch_bytes[fut_start : mem.data_end] = b"\xff" * (mem.data_end - fut_start)

    npz_b.write_bytes(bytes(arch_bytes))
    idx_obj = json.loads(bundle_a.index_path.read_text(encoding="utf-8"))
    # Recompute archive_provenance in copy B so bounded reader sees valid modified archive metadata
    b_bytes = npz_b.read_bytes()
    import hashlib
    b_sha = hashlib.sha256(b_bytes).hexdigest()
    b_fp = hashlib.sha256(f"synthetic_npz|{bundle_a.match_id}|idsse|{b_sha}".encode("utf-8")).hexdigest()
    idx_obj["provenance"]["archive_provenance"]["trusted_archive_sha256"] = b_sha
    idx_obj["provenance"]["archive_provenance"]["archive_size_bytes"] = len(b_bytes)
    idx_obj["provenance"]["match_fingerprint_sha256"] = b_fp
    idx_b.write_text(json.dumps(idx_obj, indent=2, sort_keys=True), encoding="utf-8")

    # Forbid full-archive/pickle loaders
    def _forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Forbidden full-archive loader invoked")

    monkeypatch.setattr(np, "load", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extract", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "extractall", _forbidden)
    monkeypatch.setattr(zipfile.ZipFile, "read", _forbidden)
    monkeypatch.setattr(pickle, "load", _forbidden)
    monkeypatch.setattr(pickle, "loads", _forbidden)

    run_a = run_anchor_horizon(
        AnchorSpec(
            backend=SyntheticNpzIndexedBackend(bundle_a.index_path, allowed_roots=_roots(tmp_path)),
            match_id=bundle_a.match_id,
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1030,
            prefix_cutoff_timestamp_s=Fraction(3, 5),
            prior_window_s=Fraction(7, 25),
            anchor_source_frame_id=1030,
            anchor_timestamp_s=Fraction(3, 5),
            expected_match_fingerprint_sha256=bundle_a.match_fingerprint_sha256,
        ),
        horizon_s="1/1",
        approval_context=_approval_ctx(),
    )
    run_b = run_anchor_horizon(
        AnchorSpec(
            backend=SyntheticNpzIndexedBackend(idx_b, allowed_roots=_roots(tmp_path)),
            match_id=bundle_a.match_id,
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=1030,
            prefix_cutoff_timestamp_s=Fraction(3, 5),
            prior_window_s=Fraction(7, 25),
            anchor_source_frame_id=1030,
            anchor_timestamp_s=Fraction(3, 5),
            expected_match_fingerprint_sha256=b_fp,
        ),
        horizon_s="1/1",
        approval_context=_approval_ctx(),
    )

    assert run_a["admitted"] is True and run_b["admitted"] is True
    assert run_a["logical_bytes_read"] == run_b["logical_bytes_read"]
    assert run_a["normalized_world_bundle"]["worlds"] == run_b["normalized_world_bundle"]["worlds"]
    assert run_a["candidate_bundle"]["plans"] == run_b["candidate_bundle"]["plans"]
    assert run_a["ordered_digests"]["certified_output_digest_sha256"] == run_b["ordered_digests"]["certified_output_digest_sha256"]
    assert run_a["ordered_digests"]["baseline_output_digest_sha256"] == run_b["ordered_digests"]["baseline_output_digest_sha256"]


def test_same_plan_world_matrix_and_unknown_cap_checks(tmp_path: Path) -> None:
    """Pair cap and block cap preserve exact matrix order and all UNKNOWN reasons without filtering."""
    b = build_reachable_11v11_npz_fixture(tmp_path / "caps", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )
    limits = ResourceLimits(max_pair_checks_per_horizon=5, max_block_checks_per_horizon=7)
    run = run_anchor_horizon(spec, horizon_s="1/1", approval_context=_approval_ctx(), limits=limits)
    assert run["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    ledger = run["evaluation"]["ledger"]
    mp = ledger["matrix_parity"]
    assert mp["certified_pairs_checked"] == 5
    assert mp["baseline_pairs_attempted"] == 5
    assert mp["baseline_blocks_attempted"] == 7
    assert mp["certified_capped_pairs"] == mp["expected_scheduled_pairs"] - 5

    unk = ledger["unknown_reasons_preserved"]
    assert unk["unknown_reason_counts_certified"].get("pair cap reached", 0) == mp["certified_capped_pairs"]
    assert unk["unknown_reason_counts_baseline"].get("cap", 0) > 0


def test_walltime_and_resource_cap_stops_and_marks_incomplete(tmp_path: Path) -> None:
    """Exceeding walltime or memory cap stops fail-closed and marks INCOMPLETE_RESOURCE_CAP without truncation."""
    b = build_reachable_11v11_npz_fixture(tmp_path / "wallcap", allowed_roots=_roots(tmp_path))
    spec = AnchorSpec(
        backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=_roots(tmp_path)),
        match_id=b.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=b.match_fingerprint_sha256,
    )

    res_time = run_anchor_horizon(
        spec,
        horizon_s="1/1",
        approval_context=_approval_ctx(),
        limits=ResourceLimits(per_anchor_walltime_cap_s=1e-7),
    )
    assert res_time["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_time["incomplete"] is True
    assert res_time["admitted"] is False
    assert res_time["evaluation"] is None
    assert res_time["reason_codes"] == ["PER_ANCHOR_WALLTIME_CAP_EXCEEDED"]

    res_mem = run_anchor_horizon(
        spec,
        horizon_s="1/1",
        approval_context=_approval_ctx(),
        limits=ResourceLimits(peak_memory_cap_bytes=1024),
    )
    assert res_mem["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert res_mem["incomplete"] is True
    assert res_mem["reason_codes"] == ["MEMORY_CAP_EXCEEDED"]

    with pytest.raises(ValueError, match="workers=1"):
        ResourceLimits(workers=2)

    with pytest.raises(ValueError, match="max_anchors"):
        run_synthetic_pilot([spec] * 11, horizons=("1/1",), approval_context=_approval_ctx())
