"""R10-C Synthetic-Only End-to-End Pipeline Composition (v3/rton/empirical/pipeline_040).

Composes the actual R10-B/R09/R10-A/frozen RTON-toy.1.1 modules:
1. Bounded synthetic NPZ read + eligibility + quality (``npz_bridge_040.build_npz_prefix_handoff``)
2. Prefix admission check (``provenance_039.validate_prefix_for_admission``)
3. 9-world CV trajectory construction (``trajectories_039.build_worlds``)
   + checked provenance translation (``translation_040.translate_world_bundle_for_provenance_039``)
   + world provenance validation (``provenance_039.validate_world_bundle_provenance``)
4. Outcome-blind candidate enumeration (``candidates_040.build_candidates``)
5. Hash-bound synthetic-only admission gate (``provenance_039.admit_synthetic_pipeline_bundles``)
6. Exact scenario evaluation via frozen ``certified_v1_1.evaluate_network`` and
   ``baselines.production_adapter.compare_production`` with identical plans, worlds,
   config, order, and caps (zero output-derived plan filtering).

Real tracking data remains unconditionally ``BLOCKED_EVALUATION``.
No independent final acceptance claim is made here (awaits R10-D).
"""

from __future__ import annotations

import copy
import time
import tracemalloc
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from v3.rton.baselines.production_adapter import (
    compare_production,
    to_json_safe as production_to_json_safe,
)
from v3.rton.empirical.acceptance.provenance_039 import (
    FUTURE_REAL_DATA_REQUIREMENTS,
    REAL_MATCH_IDS,
    admit_synthetic_pipeline_bundles,
    build_synthetic_admission_approval,
    compute_canonical_sha256,
    guard_frozen_quality_gate_handoff,
    validate_prefix_for_admission,
    validate_world_bundle_provenance,
)
from v3.rton.empirical.eligibility.backend import (
    BlockedRealAccessError,
    BlockedRealDataAdapter,
)
from v3.rton.empirical.eligibility.ledger import (
    ContextDeclaration,
    unfreeze_to_json_dict,
)
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.pipeline_040.metrics_040 import (
    PILOT_CEILINGS,
    PipelineResourceCapExceeded,
    ResourceLimits,
    check_resource_caps,
    measure_process_memory,
)
from v3.rton.empirical.pipeline_040.translation_040 import (
    WorldProvenanceTranslationError,
    translate_world_bundle_for_provenance_039,
)
from v3.rton.empirical.scenarios.candidates_040 import (
    RANKING_SEED,
    build_candidates,
    digest as candidate_sha256_digest,
)
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.errors import BlockedStorageAccessError
from v3.rton.integration.certified_v1_1 import evaluate_network
from v3.rton.kinematics.quality import QualityConfig

PIPELINE_SCHEMA_VERSION = "rton.empirical.pipeline.040.v1"
REPORT_SCHEMA_VERSION = "rton.empirical.pipeline_report.040.v1"
PILOT_DEFAULT_HORIZONS: Tuple[str, ...] = ("2/5", "1/1", "2/1")


@dataclass(frozen=True)
class AnchorSpec:
    """Input specification for one synthetic anchor window."""

    backend: Any
    match_id: str
    period: int
    prefix_cutoff_period: int
    prefix_cutoff_source_frame_id: int
    prefix_cutoff_timestamp_s: Union[int, str, Fraction]
    prior_window_s: Union[int, str, Fraction]
    anchor_source_frame_id: Optional[int] = None
    anchor_timestamp_s: Optional[Union[int, str, Fraction]] = None
    nominal_step: int = 0
    nominal_time_s: Optional[Fraction] = None
    context_decl: ContextDeclaration = ContextDeclaration()
    quality_config: QualityConfig = QualityConfig()
    request_id: str = "req-r10c-pipeline"
    expected_match_fingerprint_sha256: Optional[str] = None


@dataclass(frozen=True)
class SyntheticApprovalContext:
    """Explicit synthetic-only fixture approval metadata (never valid for real data)."""

    approved_by: str
    approved_git_head: str
    issued_utc: str
    expires_utc: str
    evaluation_utc: str
    assumption_conditional: bool = True


def _is_real_source_request(spec: AnchorSpec, allow_real_data: bool) -> Tuple[bool, List[str]]:
    reasons: List[str] = []
    if allow_real_data:
        reasons.append("REAL_DATA_EXECUTION_BLOCKED_IN_R10C")
    if spec.match_id in REAL_MATCH_IDS:
        reasons.append(f"REAL_MATCH_ID_BLOCKED:{spec.match_id}")
    if type(spec.backend) is BlockedRealDataAdapter:
        reasons.append("BLOCKED_REAL_DATA_ADAPTER")
    return len(reasons) > 0, reasons


def _blocked_pipeline_result(
    *,
    anchor_id_hint: str,
    horizon_s: str,
    reason_codes: List[str],
    stage_timings_s: Dict[str, float],
    logical_bytes_read: Optional[int],
    memory_peak: Dict[str, Any],
    prefix_handoff: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    codes = list(reason_codes)
    if "BLOCKED_EVALUATION" not in codes:
        codes = ["BLOCKED_EVALUATION", *codes]
    return {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "status": "BLOCKED_EVALUATION",
        "admitted": False,
        "incomplete": False,
        "real_source_blocked": True,
        "anchor_key": anchor_id_hint,
        "horizon_s": horizon_s,
        "reason_codes": codes,
        "stage_timings_s": stage_timings_s,
        "logical_bytes_read": logical_bytes_read,
        "memory": memory_peak,
        "prefix_eligibility": prefix_handoff.get("eligibility") if isinstance(prefix_handoff, Mapping) else None,
        "evaluation": None,
        "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
    }


def _rejected_pipeline_result(
    *,
    status: str,
    anchor_key: Optional[str],
    horizon_s: str,
    reason_codes: List[str],
    stage_timings_s: Dict[str, float],
    logical_bytes_read: Optional[int],
    memory_peak: Dict[str, Any],
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "schema_version": PIPELINE_SCHEMA_VERSION,
        "status": status,
        "admitted": False,
        "incomplete": False,
        "real_source_blocked": True,
        "anchor_key": anchor_key,
        "horizon_s": horizon_s,
        "reason_codes": list(reason_codes),
        "stage_timings_s": stage_timings_s,
        "logical_bytes_read": logical_bytes_read,
        "memory": memory_peak,
        "evaluation": None,
    }
    if extra:
        out.update(extra)
    return out


def _extract_evaluation_ledger(
    *,
    plans: Sequence[Mapping[str, Any]],
    worlds: Sequence[Mapping[str, Any]],
    certified_out: Mapping[str, Any],
    baseline_out: Mapping[str, Any],
    candidate_groups: Mapping[str, Any],
) -> Dict[str, Any]:
    """Verify exact matrix parity and build complete witness/bound/UNKNOWN-reason ledger."""
    expected_pids = [p["id"] for p in plans]
    expected_wids = [w["id"] for w in worlds]

    cert_rows = certified_out["plans"]
    cert_pids = [row["id"] for row in cert_rows]
    base_plans_map = baseline_out["plans"]
    base_pids = list(base_plans_map.keys())

    if cert_pids != expected_pids or base_pids != expected_pids:
        raise AssertionError("Plan identity/order mismatch between inputs and evaluators")
    if list(certified_out["world_ids"]) != expected_wids:
        raise AssertionError("World ID/order mismatch in certified_v1_1 output")

    per_plan_ledger: List[Dict[str, Any]] = []
    cert_unknown_pairs: List[Dict[str, Any]] = []
    base_unknown_blocks: List[Dict[str, Any]] = []
    cert_unknown_counts: Dict[str, int] = {}
    base_unknown_counts: Dict[str, int] = {}
    joint_vs_relaxed_diff_plan_ids: List[str] = []

    for plan, cert_row in zip(plans, cert_rows):
        pid = plan["id"]
        base_row = base_plans_map[pid]
        cert_pairs = cert_row["pairs"]
        base_worlds = base_row["worlds"]

        if [cp["world_id"] for cp in cert_pairs] != expected_wids:
            raise AssertionError(f"Certified pair world order mismatch on plan {pid}")
        if [wk[1] for wk in base_worlds.keys()] != expected_wids:
            raise AssertionError(f"Baseline pair world order mismatch on plan {pid}")

        pair_records: List[Dict[str, Any]] = []
        for cp, (wkey, b_world_rec) in zip(cert_pairs, base_worlds.items()):
            wid = cp["world_id"]
            if cp["status"] == "UNKNOWN":
                r_str = str(cp.get("reason", ""))
                cert_unknown_pairs.append({"plan_id": pid, "world_id": wid, "reason": r_str})
                cert_unknown_counts[r_str] = cert_unknown_counts.get(r_str, 0) + 1

            block_records: List[Dict[str, Any]] = []
            for bi, blk in enumerate(b_world_rec["blocks"]):
                b_status = blk["status"]
                b_reason = str(blk.get("reason", ""))
                if b_status == "UNKNOWN":
                    base_unknown_blocks.append(
                        {"plan_id": pid, "world_id": wid, "block_index": bi, "reason": b_reason}
                    )
                    base_unknown_counts[b_reason] = base_unknown_counts.get(b_reason, 0) + 1
                block_records.append(
                    {
                        "block_index": bi,
                        "status": b_status,
                        "reason": b_reason,
                    }
                )

            pair_records.append(
                {
                    "world_id": wid,
                    "certified_status": cp["status"],
                    "certified_reason": cp.get("reason"),
                    "baseline_joint_status": b_world_rec["joint"],
                    "blocks": block_records,
                }
            )

        diff = base_row["joint_E"] != base_row["relaxed_E"]
        if diff:
            joint_vs_relaxed_diff_plan_ids.append(pid)

        per_plan_meta = certified_out["per_plan"].get(pid, {})
        per_plan_ledger.append(
            {
                "plan_id": pid,
                "pass_count": len(plan["passes"]),
                "first_action_key_id": per_plan_meta.get("first_action_key_id"),
                "second_terminal_coordinate": per_plan_meta.get("second_terminal_coordinate"),
                "E": cert_row["E"],
                "R": cert_row["R"],
                "joint_E": base_row["joint_E"],
                "relaxed_E": base_row["relaxed_E"],
                "block_E": list(base_row["block_E"]),
                "joint_vs_relaxed_diff": diff,
                "witness": cert_row["witness"],
                "counterexample": cert_row["counterexample"],
                "joint_witnesses": [w[1] for w in base_row["joint_witnesses"]],
                "block_witnesses": [[w[1] for w in bw] for bw in base_row["block_witnesses"]],
                "pairs": pair_records,
            }
        )

    # First-action & endpoint distinct coordinate bounds
    first_action_bounds_summary: Dict[str, Any] = {}
    cert_fa_bounds = certified_out.get("first_action_bounds", {})
    for key_id, grp in candidate_groups.items():
        fb = cert_fa_bounds.get(key_id, {})
        first_action_bounds_summary[key_id] = {
            "key": grp.get("first_action_key"),
            "plan_ids": list(grp.get("plan_ids", [])),
            "one_pass_plan_ids": list(grp.get("one_pass_plan_ids", [])),
            "two_pass_plan_ids": list(grp.get("two_pass_plan_ids", [])),
            "terminal_coordinates": list(grp.get("terminal_coordinates", [])),
            "distinct_terminal_coordinate_count": grp.get("distinct_terminal_coordinate_count", 0),
            "E_certified_in_coords": list(fb.get("E_certified_in_coords", [])),
            "E_certified_in_count": fb.get("E_certified_in_count", 0),
            "E_non_excluded_coords": list(fb.get("E_non_excluded_coords", [])),
            "E_non_excluded_count": fb.get("E_non_excluded_count", 0),
            "R_certified_in_coords": list(fb.get("R_certified_in_coords", [])),
            "R_certified_in_count": fb.get("R_certified_in_count", 0),
            "R_non_excluded_coords": list(fb.get("R_non_excluded_coords", [])),
            "R_non_excluded_count": fb.get("R_non_excluded_count", 0),
        }

    expected_pairs = len(plans) * len(worlds)
    expected_blocks = sum(len(p["passes"]) for p in plans) * len(worlds)

    return {
        "matrix_parity": {
            "plan_count": len(plans),
            "world_count": len(worlds),
            "expected_scheduled_pairs": expected_pairs,
            "expected_relaxed_blocks": expected_blocks,
            "certified_pairs_checked": certified_out["pairs_checked"],
            "certified_capped_pairs": certified_out["capped_pairs"],
            "baseline_pairs_attempted": baseline_out["pairs_attempted"],
            "baseline_blocks_attempted": baseline_out["blocks_attempted"],
            "plan_ids_identical_and_ordered": True,
            "world_ids_identical_and_ordered": True,
        },
        "per_plan_witness_ledger": per_plan_ledger,
        "joint_vs_relaxed_diff_plan_ids": joint_vs_relaxed_diff_plan_ids,
        "first_action_and_endpoint_summary": first_action_bounds_summary,
        "endpoint_bounds": list(certified_out.get("endpoint_bounds", [])),
        "distinct_first_action_count": len(candidate_groups),
        "unknown_reasons_preserved": {
            "certified_unknown_pairs": cert_unknown_pairs,
            "baseline_unknown_blocks": base_unknown_blocks,
            "unknown_reason_counts_certified": cert_unknown_counts,
            "unknown_reason_counts_baseline": base_unknown_counts,
        },
    }


def run_anchor_horizon(
    spec: AnchorSpec,
    *,
    horizon_s: str = "1/1",
    approval: Optional[Mapping[str, Any]] = None,
    approval_context: Optional[SyntheticApprovalContext] = None,
    limits: ResourceLimits = ResourceLimits(),
    require_full_11v11: bool = True,
    allow_real_data: bool = False,
    _total_start_perf: Optional[float] = None,
    _preloaded_bridge: Optional[Dict[str, Any]] = None,
    _preloaded_prefix_validation: Optional[Dict[str, Any]] = None,
    _preloaded_prefix_read_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Run all 5 pipeline layers + exact evaluation on one synthetic anchor & horizon."""
    started_tracemalloc = False
    if not tracemalloc.is_tracing():
        tracemalloc.start()
        started_tracemalloc = True

    anchor_t0 = time.perf_counter()
    total_t0 = _total_start_perf if _total_start_perf is not None else anchor_t0
    stage_timings_s: Dict[str, float] = {}
    logical_bytes_read: Optional[int] = None
    anchor_hint = f"{spec.match_id}|{spec.period}|{spec.prefix_cutoff_source_frame_id}"

    try:
        # Stage 0: Hard real-source gate BEFORE any file/archive access
        real_blocked, real_reasons = _is_real_source_request(spec, allow_real_data)
        if real_blocked:
            blocked_handoff = None
            if type(spec.backend) is BlockedRealDataAdapter:
                res = build_npz_prefix_handoff(
                    spec.backend,
                    match_id=spec.match_id,
                    period=spec.period,
                    prefix_cutoff_period=spec.prefix_cutoff_period,
                    prefix_cutoff_source_frame_id=spec.prefix_cutoff_source_frame_id,
                    prefix_cutoff_timestamp_s=spec.prefix_cutoff_timestamp_s,
                    prior_window_s=spec.prior_window_s,
                    return_blocked_on_real_adapter=True,
                )
                blocked_handoff = res["prefix_handoff"]
            return _blocked_pipeline_result(
                anchor_id_hint=anchor_hint,
                horizon_s=horizon_s,
                reason_codes=real_reasons,
                stage_timings_s=stage_timings_s,
                logical_bytes_read=None,
                memory_peak=measure_process_memory(),
                prefix_handoff=blocked_handoff,
            )

        # Stage 1: Bounded NPZ access + eligibility + quality
        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="pre_stage1_npz_bridge",
        )
        if _preloaded_bridge is not None and _preloaded_prefix_validation is not None:
            bridge_res = _preloaded_bridge
            pref_val = _preloaded_prefix_validation
            stage_timings_s["stage1_npz_bridge_and_eligibility_s"] = (
                _preloaded_prefix_read_s if _preloaded_prefix_read_s is not None else 0.0
            )
            prefix_dict = unfreeze_to_json_dict(bridge_res["prefix_handoff"])
            io_stats = bridge_res.get("storage_io_stats")
            logical_bytes_read = int(io_stats["total_logical_bytes_read"]) if io_stats is not None else None
        else:
            t1_start = time.perf_counter()
            try:
                bridge_res = build_npz_prefix_handoff(
                    spec.backend,
                    match_id=spec.match_id,
                    period=spec.period,
                    prefix_cutoff_period=spec.prefix_cutoff_period,
                    prefix_cutoff_source_frame_id=spec.prefix_cutoff_source_frame_id,
                    prefix_cutoff_timestamp_s=spec.prefix_cutoff_timestamp_s,
                    prior_window_s=spec.prior_window_s,
                    anchor_source_frame_id=spec.anchor_source_frame_id,
                    anchor_timestamp_s=spec.anchor_timestamp_s,
                    nominal_step=spec.nominal_step,
                    nominal_time_s=spec.nominal_time_s,
                    context_decl=spec.context_decl,
                    quality_config=spec.quality_config,
                    request_id=spec.request_id,
                    expected_match_fingerprint_sha256=spec.expected_match_fingerprint_sha256,
                )
            except (BlockedRealAccessError, BlockedStorageAccessError) as exc:
                stage_timings_s["stage1_npz_bridge_and_eligibility_s"] = time.perf_counter() - t1_start
                return _blocked_pipeline_result(
                    anchor_id_hint=anchor_hint,
                    horizon_s=horizon_s,
                    reason_codes=[getattr(exc, "code", "BLOCKED_REAL_DATA_NOT_AUTHORIZED"), str(exc)],
                    stage_timings_s=stage_timings_s,
                    logical_bytes_read=None,
                    memory_peak=measure_process_memory(),
                )

            io_stats = bridge_res.get("storage_io_stats")
            logical_bytes_read = int(io_stats["total_logical_bytes_read"]) if io_stats is not None else None
            prefix_dict = unfreeze_to_json_dict(bridge_res["prefix_handoff"])
            pref_val = validate_prefix_for_admission(
                prefix_dict,
                require_full_11v11=require_full_11v11,
                run_fresh_kinematics=True,
            )
            stage_timings_s["stage1_npz_bridge_and_eligibility_s"] = time.perf_counter() - t1_start

        if pref_val["status"] == "BLOCKED_EVALUATION":
            return _blocked_pipeline_result(
                anchor_id_hint=pref_val.get("anchor_key") or anchor_hint,
                horizon_s=horizon_s,
                reason_codes=list(pref_val["reason_codes"]),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
                prefix_handoff=prefix_dict,
            )
        if not pref_val["valid"]:
            return _rejected_pipeline_result(
                status=pref_val["status"],
                anchor_key=pref_val.get("anchor_key") or anchor_hint,
                horizon_s=horizon_s,
                reason_codes=list(pref_val["reason_codes"]),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
            )

        prefix_digest_pre = compute_canonical_sha256(prefix_dict)
        anchor_key = pref_val["anchor_key"]

        # Stage 2: World construction + checked provenance translation + world validation
        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="pre_stage2_worlds",
        )
        t2_start = time.perf_counter()
        raw_world_bundle = build_worlds(prefix_dict, horizon_s=horizon_s)
        if compute_canonical_sha256(prefix_dict) != prefix_digest_pre:
            raise AssertionError("trajectories_039.build_worlds mutated prefix input")

        if raw_world_bundle.get("status") == "BLOCKED_EVALUATION":
            stage_timings_s["stage2_worlds_and_translation_s"] = time.perf_counter() - t2_start
            return _blocked_pipeline_result(
                anchor_id_hint=anchor_key,
                horizon_s=horizon_s,
                reason_codes=list(raw_world_bundle.get("reason_codes", ["BLOCKED_EVALUATION"])),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
                prefix_handoff=prefix_dict,
            )

        try:
            trans = translate_world_bundle_for_provenance_039(raw_world_bundle, prefix=prefix_dict)
        except WorldProvenanceTranslationError as exc:
            stage_timings_s["stage2_worlds_and_translation_s"] = time.perf_counter() - t2_start
            return _rejected_pipeline_result(
                status="REJECTED_WORLD_PROVENANCE_TRANSLATION",
                anchor_key=anchor_key,
                horizon_s=horizon_s,
                reason_codes=list(exc.reason_codes),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
            )

        normalized_world_bundle = trans["normalized_world_bundle"]
        wb_val = validate_world_bundle_provenance(
            normalized_world_bundle,
            prefix=prefix_dict,
            prefix_validation=pref_val,
            expected_horizon_s=horizon_s,
        )
        stage_timings_s["stage2_worlds_and_translation_s"] = time.perf_counter() - t2_start
        if not wb_val["valid"]:
            return _rejected_pipeline_result(
                status=wb_val["status"],
                anchor_key=anchor_key,
                horizon_s=horizon_s,
                reason_codes=list(wb_val["reason_codes"]),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
            )

        # Stage 3: Candidate enumeration with resource-cap rank_fn guard (no plan truncation)
        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="pre_stage3_candidates",
        )
        t3_start = time.perf_counter()
        norm_wb_digest_pre = compute_canonical_sha256(normalized_world_bundle)
        rank_counter = 0

        def _monitored_rank_fn(ak: str, serial: str) -> str:
            nonlocal rank_counter
            rank_counter += 1
            if (rank_counter & 63) == 0:
                check_resource_caps(
                    limits=limits,
                    anchor_start_perf=anchor_t0,
                    total_start_perf=total_t0,
                    stage_label="stage3_candidates_rank_loop",
                )
            return candidate_sha256_digest(f"{RANKING_SEED}|{ak}|{serial}")

        candidate_bundle = build_candidates(
            normalized_world_bundle,
            max_candidates=limits.max_candidates,
            rank_fn=_monitored_rank_fn,
        )
        stage_timings_s["stage3_candidates_s"] = time.perf_counter() - t3_start

        if compute_canonical_sha256(normalized_world_bundle) != norm_wb_digest_pre:
            raise AssertionError("candidates_040.build_candidates mutated world_bundle input")

        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="post_stage3_candidates",
        )

        if candidate_bundle.get("status") == "BLOCKED_EVALUATION":
            return _blocked_pipeline_result(
                anchor_id_hint=anchor_key,
                horizon_s=horizon_s,
                reason_codes=list(candidate_bundle.get("reason_codes", ["BLOCKED_EVALUATION"])),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
                prefix_handoff=prefix_dict,
            )

        # Stage 4: Provenance & Synthetic-Only Admission Gate
        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="pre_stage4_admission",
        )
        t4_start = time.perf_counter()

        # Verify frozen quality_gate separation: measurement-derived proposals cannot masquerade
        ok_sep, sep_code = guard_frozen_quality_gate_handoff(
            normalized_world_bundle["provenance"]["proposal_origin"],
            inferred_from_measurements=normalized_world_bundle["provenance"]["inferred_from_measurements"],
        )
        if ok_sep or sep_code != "FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT":
            raise AssertionError(f"Frozen quality-gate handoff separation check failed: {ok_sep}, {sep_code}")

        effective_approval: Optional[Mapping[str, Any]] = approval
        expected_head: Optional[str] = None
        eval_utc: Optional[str] = None
        if effective_approval is None and approval_context is not None:
            # Explicit synthetic-only fixture approval scoped to exact digests & HEAD
            expected_head = approval_context.approved_git_head
            eval_utc = approval_context.evaluation_utc
            effective_approval = build_synthetic_admission_approval(
                prefix=prefix_dict,
                world_bundle=normalized_world_bundle,
                candidate_bundle=candidate_bundle,
                approved_by=approval_context.approved_by,
                approved_git_head=approval_context.approved_git_head,
                issued_utc=approval_context.issued_utc,
                expires_utc=approval_context.expires_utc,
                assumption_conditional=approval_context.assumption_conditional,
            )
        elif approval_context is not None:
            expected_head = approval_context.approved_git_head
            eval_utc = approval_context.evaluation_utc

        admission_res = admit_synthetic_pipeline_bundles(
            prefix=prefix_dict,
            world_bundle=normalized_world_bundle,
            candidate_bundle=candidate_bundle,
            approval=effective_approval,
            require_full_11v11=require_full_11v11,
            run_fresh_kinematics=True,
            expected_horizon_s=horizon_s,
            max_candidates=limits.max_candidates,
            expected_git_head=expected_head,
            evaluation_utc=eval_utc,
            allow_real_data=allow_real_data,
        )
        stage_timings_s["stage4_provenance_admission_s"] = time.perf_counter() - t4_start

        if not admission_res["admitted"]:
            return _rejected_pipeline_result(
                status=admission_res["status"],
                anchor_key=anchor_key,
                horizon_s=horizon_s,
                reason_codes=list(admission_res["reason_codes"]),
                stage_timings_s=stage_timings_s,
                logical_bytes_read=logical_bytes_read,
                memory_peak=measure_process_memory(),
                extra={
                    "admission": admission_res,
                    "translation_manifest": trans["transformation_manifest"],
                },
            )

        # Stage 5: Exact Evaluation via frozen certified_v1_1 and production_adapter
        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="pre_stage5_evaluation",
        )
        t5_start = time.perf_counter()
        plans_eval = copy.deepcopy(candidate_bundle["plans"])
        worlds_eval = copy.deepcopy(normalized_world_bundle["worlds"])
        config_eval = copy.deepcopy(normalized_world_bundle["config"])
        if limits.max_pair_checks_per_horizon != config_eval["max_pair_checks"]:
            config_eval["max_pair_checks"] = max(1, limits.max_pair_checks_per_horizon)

        t5a_start = time.perf_counter()
        certified_out = evaluate_network(
            copy.deepcopy(plans_eval),
            copy.deepcopy(worlds_eval),
            copy.deepcopy(config_eval),
        )
        stage_timings_s["stage5a_certified_v1_1_s"] = time.perf_counter() - t5a_start

        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="between_certified_and_baseline",
        )

        t5b_start = time.perf_counter()
        baseline_out = compare_production(
            copy.deepcopy(plans_eval),
            copy.deepcopy(worlds_eval),
            copy.deepcopy(config_eval),
            max_pair_checks=config_eval["max_pair_checks"],
            max_block_checks=limits.max_block_checks_per_horizon,
        )
        baseline_json = production_to_json_safe(baseline_out)
        stage_timings_s["stage5b_production_adapter_s"] = time.perf_counter() - t5b_start
        stage_timings_s["stage5_total_evaluation_s"] = time.perf_counter() - t5_start

        check_resource_caps(
            limits=limits,
            anchor_start_perf=anchor_t0,
            total_start_perf=total_t0,
            stage_label="post_stage5_evaluation",
        )

        eval_ledger = _extract_evaluation_ledger(
            plans=plans_eval,
            worlds=worlds_eval,
            certified_out=certified_out,
            baseline_out=baseline_out,
            candidate_groups=candidate_bundle["ledger"]["groups"],
        )
        total_elapsed_s = time.perf_counter() - anchor_t0
        stage_timings_s["total_anchor_horizon_s"] = total_elapsed_s

        ordered_digests = {
            **admission_res["digests"],
            "raw_world_bundle_digest_sha256": trans["raw_world_bundle_digest_sha256"],
            "normalized_world_bundle_digest_sha256": trans["normalized_world_bundle_digest_sha256"],
            "exclusion_stream_digest_sha256": candidate_bundle["ledger"]["exclusion_stream_digest_sha256"],
            "certified_output_digest_sha256": compute_canonical_sha256(certified_out),
            "baseline_output_digest_sha256": compute_canonical_sha256(baseline_json),
        }

        return {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "status": "EVALUATED_SYNTHETIC_SCENARIO_ONLY",
            "admitted": True,
            "incomplete": False,
            "real_source_blocked": True,
            "anchor_key": anchor_key,
            "horizon_s": horizon_s,
            "reason_codes": ["EVALUATED_SYNTHETIC_SCENARIO_ONLY"],
            "stage_timings_s": stage_timings_s,
            "logical_bytes_read": logical_bytes_read,
            "storage_io_stats": unfreeze_to_json_dict(bridge_res["storage_io_stats"])
            if bridge_res.get("storage_io_stats") is not None
            else None,
            "memory": measure_process_memory(),
            "prefix_summary": {
                "match_id": prefix_dict["match_id"],
                "period": prefix_dict["period"],
                "source_frame_id": prefix_dict["source_frame_id"],
                "cutoff_s": prefix_dict["cutoff_s"],
                "holder_id": prefix_dict["holder_id"],
                "cohort": prefix_dict["cohort"],
                "eligibility": prefix_dict["eligibility"],
                "roster_size": len(prefix_dict["roster"]),
            },
            "translation_manifest": trans["transformation_manifest"],
            "raw_world_bundle": trans["raw_world_bundle"],
            "normalized_world_bundle": normalized_world_bundle,
            "candidate_ledger": candidate_bundle["ledger"],
            "candidate_bundle": candidate_bundle,
            "admission": admission_res,
            "evaluation": {
                "config": config_eval,
                "certified_output": certified_out,
                "baseline_output_json": baseline_json,
                "ledger": eval_ledger,
            },
            "ordered_digests": ordered_digests,
        }

    except PipelineResourceCapExceeded as exc:
        return {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "status": "INCOMPLETE_RESOURCE_CAP",
            "admitted": False,
            "incomplete": True,
            "real_source_blocked": True,
            "anchor_key": anchor_hint,
            "horizon_s": horizon_s,
            "reason_codes": [exc.reason_code],
            "cap_detail": exc.detail,
            "stage_timings_s": stage_timings_s,
            "logical_bytes_read": logical_bytes_read,
            "memory": measure_process_memory(),
            "evaluation": None,
        }
    finally:
        if started_tracemalloc:
            tracemalloc.stop()


def run_synthetic_pilot(
    anchors: Sequence[AnchorSpec],
    *,
    horizons: Sequence[str] = PILOT_DEFAULT_HORIZONS,
    approval_context: Optional[SyntheticApprovalContext] = None,
    approval_map: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None,
    limits: ResourceLimits = ResourceLimits(),
    require_full_11v11: bool = True,
    allow_real_data: bool = False,
) -> Dict[str, Any]:
    """Run synthetic pilot across <=10 anchors x <=3 horizons (1 worker) with explicit ceiling & cap checks."""
    started_tracemalloc = False
    if not tracemalloc.is_tracing():
        tracemalloc.start()
        started_tracemalloc = True

    total_t0 = time.perf_counter()
    if len(anchors) > limits.max_anchors:
        raise ValueError(f"Anchor count {len(anchors)} exceeds pilot ceiling max_anchors={limits.max_anchors}")
    if len(horizons) > 3:
        raise ValueError(f"Horizon count {len(horizons)} exceeds pilot ceiling 3")

    runs: List[Dict[str, Any]] = []
    incomplete = False
    incomplete_reason: Optional[str] = None
    total_pairs_certified = 0
    total_pairs_baseline = 0
    total_blocks_baseline = 0
    total_logical_bytes = 0
    max_anchor_s = 0.0

    try:
        for spec in anchors:
            anchor_t0 = time.perf_counter()
            real_blocked, real_reasons = _is_real_source_request(spec, allow_real_data)
            if real_blocked:
                for hz in horizons:
                    runs.append(
                        run_anchor_horizon(
                            spec,
                            horizon_s=hz,
                            limits=limits,
                            require_full_11v11=require_full_11v11,
                            allow_real_data=allow_real_data,
                            _total_start_perf=total_t0,
                        )
                    )
                continue

            # Read bounded prefix once per anchor (causal online window is horizon-independent)
            t_read_0 = time.perf_counter()
            bridge_res = build_npz_prefix_handoff(
                spec.backend,
                match_id=spec.match_id,
                period=spec.period,
                prefix_cutoff_period=spec.prefix_cutoff_period,
                prefix_cutoff_source_frame_id=spec.prefix_cutoff_source_frame_id,
                prefix_cutoff_timestamp_s=spec.prefix_cutoff_timestamp_s,
                prior_window_s=spec.prior_window_s,
                anchor_source_frame_id=spec.anchor_source_frame_id,
                anchor_timestamp_s=spec.anchor_timestamp_s,
                nominal_step=spec.nominal_step,
                nominal_time_s=spec.nominal_time_s,
                context_decl=spec.context_decl,
                quality_config=spec.quality_config,
                request_id=spec.request_id,
                expected_match_fingerprint_sha256=spec.expected_match_fingerprint_sha256,
            )
            prefix_dict = unfreeze_to_json_dict(bridge_res["prefix_handoff"])
            pref_val = validate_prefix_for_admission(
                prefix_dict,
                require_full_11v11=require_full_11v11,
                run_fresh_kinematics=True,
            )
            read_elapsed_s = time.perf_counter() - t_read_0
            io_stats = bridge_res.get("storage_io_stats")
            if io_stats is not None:
                total_logical_bytes += int(io_stats["total_logical_bytes_read"])

            for hz in horizons:
                key = (pref_val.get("anchor_key") or f"{spec.match_id}|{spec.period}|{spec.prefix_cutoff_source_frame_id}", hz)
                explicit_app = approval_map.get(key) if approval_map is not None else None
                res = run_anchor_horizon(
                    spec,
                    horizon_s=hz,
                    approval=explicit_app,
                    approval_context=approval_context,
                    limits=limits,
                    require_full_11v11=require_full_11v11,
                    allow_real_data=allow_real_data,
                    _total_start_perf=total_t0,
                    _preloaded_bridge=bridge_res,
                    _preloaded_prefix_validation=pref_val,
                    _preloaded_prefix_read_s=read_elapsed_s,
                )
                runs.append(res)
                if res.get("incomplete"):
                    incomplete = True
                    incomplete_reason = ";".join(res.get("reason_codes", []))
                    break
                if res.get("evaluation"):
                    mp = res["evaluation"]["ledger"]["matrix_parity"]
                    total_pairs_certified += int(mp["certified_pairs_checked"])
                    total_pairs_baseline += int(mp["baseline_pairs_attempted"])
                    total_blocks_baseline += int(mp["baseline_blocks_attempted"])
            anchor_elapsed_s = time.perf_counter() - anchor_t0
            if anchor_elapsed_s > max_anchor_s:
                max_anchor_s = anchor_elapsed_s
            if incomplete:
                break

        total_elapsed_s = time.perf_counter() - total_t0
        mem_end = measure_process_memory()
        peak_ws = mem_end.get("peak_working_set_bytes")
        within_ceilings = {
            "anchors_within_10": len(anchors) <= PILOT_CEILINGS["max_anchors"],
            "certified_pairs_within_17280": total_pairs_certified <= PILOT_CEILINGS["max_pairs_per_method"],
            "baseline_pairs_within_17280": total_pairs_baseline <= PILOT_CEILINGS["max_pairs_per_method"],
            "baseline_blocks_within_34560": total_blocks_baseline <= PILOT_CEILINGS["max_relaxed_blocks"],
            "max_anchor_walltime_within_60s": max_anchor_s <= PILOT_CEILINGS["per_anchor_walltime_cap_s"],
            "total_walltime_within_30min": total_elapsed_s <= PILOT_CEILINGS["total_walltime_cap_s"],
            "peak_working_set_within_2gib": (
                peak_ws <= PILOT_CEILINGS["max_memory_bytes"] if peak_ws is not None else None
            ),
            "single_worker": limits.workers == 1,
        }

        status = (
            "INCOMPLETE_RESOURCE_CAP"
            if incomplete
            else ("PILOT_SYNTHETIC_RUN_COMPLETE" if all(r["admitted"] for r in runs) else "PILOT_CONTAINS_BLOCKED_OR_REJECTED")
        )

        return {
            "schema_version": PIPELINE_SCHEMA_VERSION,
            "status": status,
            "incomplete": incomplete,
            "incomplete_reason": incomplete_reason,
            "pilot_scope_note": (
                "Synthetic fixture runtime check against proposed future IDSSE pilot ceilings only. "
                "Does NOT guarantee real tracking performance and does NOT authorize real-data execution."
            ),
            "pilot_ceilings": PILOT_CEILINGS,
            "observed_vs_ceilings": {
                "anchor_count": len(anchors),
                "horizon_count": len(horizons),
                "run_count": len(runs),
                "total_pairs_certified": total_pairs_certified,
                "total_pairs_baseline": total_pairs_baseline,
                "total_blocks_baseline": total_blocks_baseline,
                "total_logical_bytes_read": total_logical_bytes,
                "max_anchor_walltime_s": max_anchor_s,
                "total_walltime_s": total_elapsed_s,
                "memory": mem_end,
                "checks": within_ceilings,
            },
            "runs": runs,
        }
    finally:
        if started_tracemalloc:
            tracemalloc.stop()


def build_pipeline_report(
    pilot_result: Mapping[str, Any],
    *,
    git_head: str,
    dependency_hashes: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Build compact structured JSON report from a ``run_synthetic_pilot`` result."""
    run_summaries: List[Dict[str, Any]] = []
    for run in pilot_result["runs"]:
        cand_ledger = run.get("candidate_ledger") or {}
        eval_block = run.get("evaluation") or {}
        eval_ledger = eval_block.get("ledger") or {}
        run_summaries.append(
            {
                "anchor_key": run.get("anchor_key"),
                "horizon_s": run.get("horizon_s"),
                "status": run.get("status"),
                "admitted": run.get("admitted"),
                "incomplete": run.get("incomplete"),
                "reason_codes": run.get("reason_codes"),
                "stage_timings_s": run.get("stage_timings_s"),
                "logical_bytes_read": run.get("logical_bytes_read"),
                "memory": run.get("memory"),
                "candidate_counts": {
                    "considered": cand_ledger.get("considered"),
                    "eligible": cand_ledger.get("eligible"),
                    "retained_count": cand_ledger.get("retained_count"),
                    "excluded_count": cand_ledger.get("excluded_count"),
                    "cap_omissions": cand_ledger.get("cap_omissions"),
                    "duplicates": cand_ledger.get("duplicates"),
                    "exclusions": cand_ledger.get("exclusions"),
                }
                if cand_ledger
                else None,
                "matrix_parity": eval_ledger.get("matrix_parity"),
                "distinct_first_action_count": eval_ledger.get("distinct_first_action_count"),
                "joint_vs_relaxed_diff_plan_ids": eval_ledger.get("joint_vs_relaxed_diff_plan_ids"),
                "unknown_reasons_preserved": eval_ledger.get("unknown_reasons_preserved"),
                "first_action_and_endpoint_summary": eval_ledger.get("first_action_and_endpoint_summary"),
                "per_plan_witness_ledger": eval_ledger.get("per_plan_witness_ledger"),
                "ordered_digests": run.get("ordered_digests"),
                "translation_manifest": run.get("translation_manifest"),
            }
        )

    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "git_head": git_head,
        "real_data_status": "BLOCKED_EVALUATION",
        "independent_final_acceptance_claimed": False,
        "acceptance_status": "working_composition_pending_R10D_independent_acceptance",
        "pilot_status": pilot_result["status"],
        "incomplete": pilot_result["incomplete"],
        "observed_vs_ceilings": pilot_result["observed_vs_ceilings"],
        "pilot_ceilings": pilot_result["pilot_ceilings"],
        "remaining_real_data_blockers": FUTURE_REAL_DATA_REQUIREMENTS,
        "dependency_hashes_sha256": dict(dependency_hashes) if dependency_hashes else {},
        "runs": run_summaries,
    }
    report["report_digest_sha256"] = compute_canonical_sha256(report)
    return report


def format_markdown_report(report: Mapping[str, Any]) -> str:
    """Format a concise human-readable Markdown summary of the R10-C synthetic pipeline report."""
    lines: List[str] = [
        "# TEMPO R10-C Synthetic Pipeline Composition Report",
        "",
        f"- **Git HEAD:** `{report['git_head']}`",
        f"- **Report Schema:** `{report['schema_version']}`",
        f"- **Report Digest SHA-256:** `{report['report_digest_sha256']}`",
        f"- **Real-Data Status:** `{report['real_data_status']}`",
        f"- **Acceptance Status:** `{report['acceptance_status']}` (no independent R10-D final acceptance claimed)",
        "",
        "## Pilot Runtime Check vs Proposed Future IDSSE Ceilings (Synthetic Only)",
        "",
    ]
    obs = report["observed_vs_ceilings"]
    mem = obs["memory"]
    lines.extend(
        [
            f"- Anchors: `{obs['anchor_count']}` / `<= {report['pilot_ceilings']['max_anchors']}`",
            f"- Certified pairs: `{obs['total_pairs_certified']}` / `<= {report['pilot_ceilings']['max_pairs_per_method']}`",
            f"- Baseline pairs: `{obs['total_pairs_baseline']}` / `<= {report['pilot_ceilings']['max_pairs_per_method']}`",
            f"- Baseline relaxed blocks: `{obs['total_blocks_baseline']}` / `<= {report['pilot_ceilings']['max_relaxed_blocks']}`",
            f"- Total logical bytes read: `{obs['total_logical_bytes_read']}`",
            f"- Max anchor walltime: `{obs['max_anchor_walltime_s']:.4f} s` / `<= {report['pilot_ceilings']['per_anchor_walltime_cap_s']} s`",
            f"- Total walltime: `{obs['total_walltime_s']:.4f} s` / `<= {report['pilot_ceilings']['total_walltime_cap_s']} s`",
            f"- Windows OS Peak Working Set: `{mem.get('peak_working_set_bytes')}` bytes (source: `{mem.get('os_measurement_source')}`)",
            f"- Python `tracemalloc` peak: `{mem.get('tracemalloc_peak_bytes')}` bytes",
            "",
            "## Anchor / Horizon Runs",
            "",
            "| Anchor | H | Status | Considered | Eligible | Retained | Omissions | Cert Pairs | Base Blocks | Joint!=Relaxed | Logical Bytes |",
            "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for r in report["runs"]:
        cc = r.get("candidate_counts") or {}
        mp = r.get("matrix_parity") or {}
        diffs = len(r.get("joint_vs_relaxed_diff_plan_ids") or [])
        lines.append(
            f"| `{r.get('anchor_key')}` | `{r.get('horizon_s')}` | `{r.get('status')}` | "
            f"{cc.get('considered', '-')} | {cc.get('eligible', '-')} | {cc.get('retained_count', '-')} | "
            f"{cc.get('cap_omissions', '-')} | {mp.get('certified_pairs_checked', '-')} | "
            f"{mp.get('baseline_blocks_attempted', '-')} | {diffs} | {r.get('logical_bytes_read', '-')} |"
        )
    lines.extend(
        [
            "",
            "## Remaining Real-Data Blockers (`BLOCKED_EVALUATION`)",
            "",
            "- **Index / Event-Free Sidecar Policy (`BL-3`):** Real `meta.json` embeds `Match.events`; real compressed `.npz` is blocked pending an owner-approved event-free `.npy` or `ZIP_STORED` offset index.",
            "- **Source Rights & Checksum Binding (`BL-2`):** Official checksum verification and internal research rights sign-off required.",
            "- **Roster, Holder, Ground & Direction Policy (`BL-2`):** Owner-signed rule for stable `11v11` roster (`on_pitch == -1` across 40 squad slots in IDSSE), hypothetical initial holder rule, causal `ball_in_play == active` & `ball_z_m <= 3/10 m` ground checks, and Euclidean direction-neutrality (`attack_direction_status == 'unknown'`).",
            "- **Explicit Approval & Preregistered Pilot Lock (`BL-1`, `BL-4`, `BL-5`):** Owner-signed real-data amendment to `rton.empirical.provenance_admission.v1` and R10-D independent verification.",
        ]
    )
    return "\n".join(lines) + "\n"


__all__ = [
    "AnchorSpec",
    "PILOT_DEFAULT_HORIZONS",
    "PIPELINE_SCHEMA_VERSION",
    "REPORT_SCHEMA_VERSION",
    "SyntheticApprovalContext",
    "build_pipeline_report",
    "format_markdown_report",
    "run_anchor_horizon",
    "run_synthetic_pilot",
]
