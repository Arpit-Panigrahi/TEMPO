from v3.rton.empirical.phase1_042.runtime.events_042 import EventMapper
"""Spawned single-worker execution module for TEMPO V3 Phase 1 (041) runtime."""


import copy
import hashlib
import json
import os
import sys
import time
import tracemalloc
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from v3.rton.baselines.production_adapter import to_json_safe as production_to_json_safe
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
from v3.rton.empirical.eligibility.backend import BlockedRealAccessError, BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.pipeline_040.metrics_040 import measure_process_memory
from v3.rton.empirical.pipeline_040.pipeline_040 import _extract_evaluation_ledger
from v3.rton.empirical.pipeline_040.translation_040 import (
    WorldProvenanceTranslationError,
    translate_world_bundle_for_provenance_039,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import REPO_ROOT, RuntimeLimits
from v3.rton.empirical.phase1_041.runtime.resolver_041 import (
    SiblingNotReadyError,
    SiblingTamperError,
    legacy_build_candidates_adapter,
    legacy_evaluate_matched_adapter,
    resolve_optimized_candidates_builder,
    resolve_optimized_evaluator,
)
from v3.rton.empirical.scenarios.candidates_040 import (
    canonical_first_action_key,
    position as candidate_position,
    q as parse_cand_rational,
)
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.empirical.storage.errors import BlockedStorageAccessError
from v3.rton.kinematics.quality import QualityConfig


from v3.rton.empirical.phase1_041.runtime._worker_041 import (WorkerResourceCapExceeded, _emit_ipc, _parse_optional_fraction, _reconstruct_context_decl, _reconstruct_quality_config, _reconstruct_backend, _build_plans_metadata, _maybe_run_fault)

def main() -> int:
    raw_req = sys.stdin.readline()
    if not raw_req:
        _emit_ipc({"type": "worker_error", "reason_code": "EMPTY_WORKER_REQUEST", "detail": "No request on stdin"})
        return 2
    req = json.loads(raw_req)

    worker_t0 = time.monotonic()
    anchor_remaining_s = float(req["anchor_remaining_s"])
    deadline_reason = str(req.get("deadline_reason", "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"))
    worker_deadline = worker_t0 + anchor_remaining_s

    limits = RuntimeLimits(**req["limits"])
    horizons: Tuple[str, ...] = tuple(req["horizons"])
    backend_mode = str(req["backend_mode"])
    require_full_11v11 = bool(req["require_full_11v11"])
    allow_real_data = bool(req["allow_real_data"])
    artifact_dir = Path(req["artifact_dir"])
    artifact_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(req.get("repo_root", str(REPO_ROOT)))

    spec_dict = req["anchor_spec"]
    match_id = str(spec_dict["match_id"])
    period = int(spec_dict["period"])
    cutoff_fid = int(spec_dict["prefix_cutoff_source_frame_id"])
    anchor_hint = f"{match_id}|{period}|{cutoff_fid}"

    # Fault injection is strictly prohibited in 'optimized' mode
    fault: Optional[Dict[str, Any]] = None
    if backend_mode != "optimized" and isinstance(req.get("selftest_fault"), dict):
        fault = dict(req["selftest_fault"])
        fault["_keep_alive"] = []

    started_tm = False
    if req.get("diagnostic_tracemalloc", False) and not tracemalloc.is_tracing():
        tracemalloc.start()
        started_tm = True

    class _AbortState:
        reason_code: Optional[str] = None
        detail: Optional[str] = None
        last_heartbeat: float = 0.0

    abort_state = _AbortState()

    def _checkpoint(*args: Any, **kwargs: Any) -> None:
        now = time.monotonic()
        if now >= worker_deadline:
            abort_state.reason_code = deadline_reason
            abort_state.detail = f"Worker cooperative checkpoint exceeded remaining {anchor_remaining_s:.4f}s"
            raise WorkerResourceCapExceeded(abort_state.reason_code, abort_state.detail)
        mem = measure_process_memory()
        ws = mem.get("working_set_bytes")
        priv = mem.get("private_bytes")
        if (ws is not None and ws > limits.peak_memory_cap_bytes) or (
            priv is not None and priv > limits.peak_memory_cap_bytes
        ):
            abort_state.reason_code = "MEMORY_CAP_EXCEEDED"
            abort_state.detail = (
                f"Worker checkpoint exceeded peak_memory_cap_bytes={limits.peak_memory_cap_bytes} "
                f"(ws={ws}, priv={priv})"
            )
            raise WorkerResourceCapExceeded(abort_state.reason_code, abort_state.detail)
        if fault is not None and kwargs.get("stage") in ("enum", "schedule", "stage3_candidates_rank"):
            _maybe_run_fault(fault, "inside_enum", lambda *a, **kw: None)

    _emit_ipc({"type": "worker_started", "pid": os.getpid(), "anchor_key": anchor_hint})

    try:
        backend = _reconstruct_backend(spec_dict)
        # Stage 0: Hard real-source gate BEFORE any file/archive access
        real_reasons: List[str] = []
        if allow_real_data:
            real_reasons.append("REAL_DATA_EXECUTION_BLOCKED_IN_PHASE1_041")
        if match_id in REAL_MATCH_IDS:
            real_reasons.append(f"REAL_MATCH_ID_BLOCKED:{match_id}")
        if type(backend) is BlockedRealDataAdapter:
            real_reasons.append("BLOCKED_REAL_DATA_ADAPTER")

        if real_reasons:
            blocked_res = {
                "status": "BLOCKED_EVALUATION",
                "admitted": False,
                "incomplete": False,
                "real_source_blocked": True,
                "anchor_key": anchor_hint,
                "reason_codes": ["BLOCKED_EVALUATION", *real_reasons],
                "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
                "evaluation": None,
            }
            _emit_ipc(
                {
                    "type": "stage",
                    "stage": "stage1_prefix_bridge_and_eligibility",
                    "status": "blocked",
                    "anchor_key": anchor_hint,
                    "result": blocked_res,
                }
            )
            return 0

        # Resolve candidate builder & evaluator according to backend_mode
        if backend_mode == "optimized":
            cand_builder, _ = resolve_optimized_candidates_builder(repo_root=repo_root)
            eval_runner, _ = resolve_optimized_evaluator(repo_root=repo_root)
        elif backend_mode == "legacy_r10c":
            cand_builder = legacy_build_candidates_adapter
            eval_runner = legacy_evaluate_matched_adapter
        elif backend_mode == "mock":
            from v3.rton.empirical.phase1_041.runtime.mocks_041 import (
                mock_build_candidates,
                mock_evaluate_matched,
            )

            cand_builder = mock_build_candidates
            eval_runner = mock_evaluate_matched
        else:
            raise ValueError(f"Unsupported backend_mode {backend_mode!r}")

        _checkpoint(stage="pre_stage1")

        # Stage 1: Bounded NPZ access + eligibility + quality (ONCE per anchor)
        t1 = time.perf_counter()
        try:
            bridge_res = build_npz_prefix_handoff(
                backend,
                match_id=match_id,
                period=period,
                prefix_cutoff_period=int(spec_dict["prefix_cutoff_period"]),
                prefix_cutoff_source_frame_id=cutoff_fid,
                prefix_cutoff_timestamp_s=_parse_optional_fraction(spec_dict["prefix_cutoff_timestamp_s"]),
                prior_window_s=_parse_optional_fraction(spec_dict["prior_window_s"]),
                anchor_source_frame_id=spec_dict.get("anchor_source_frame_id"),
                anchor_timestamp_s=_parse_optional_fraction(spec_dict.get("anchor_timestamp_s")),
                nominal_step=int(spec_dict["nominal_step"]),
                nominal_time_s=_parse_optional_fraction(spec_dict.get("nominal_time_s")),
                context_decl=_reconstruct_context_decl(spec_dict["context_decl"]),
                quality_config=_reconstruct_quality_config(spec_dict["quality_config"]),
                request_id=str(spec_dict["request_id"]),
                expected_match_fingerprint_sha256=spec_dict.get("expected_match_fingerprint_sha256"),
            )
        except (BlockedRealAccessError, BlockedStorageAccessError) as exc:
            blocked_res = {
                "status": "BLOCKED_EVALUATION",
                "admitted": False,
                "incomplete": False,
                "real_source_blocked": True,
                "anchor_key": anchor_hint,
                "reason_codes": ["BLOCKED_EVALUATION", getattr(exc, "code", "BLOCKED_REAL_DATA_NOT_AUTHORIZED"), str(exc)],
                "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
                "evaluation": None,
            }
            _emit_ipc(
                {
                    "type": "stage",
                    "stage": "stage1_prefix_bridge_and_eligibility",
                    "status": "blocked",
                    "anchor_key": anchor_hint,
                    "result": blocked_res,
                }
            )
            return 0

        io_stats = bridge_res.get("storage_io_stats")
        logical_bytes_read = int(io_stats["total_logical_bytes_read"]) if io_stats is not None else None
        prefix_dict = unfreeze_to_json_dict(bridge_res["prefix_handoff"])
        pref_val = validate_prefix_for_admission(
            prefix_dict,
            require_full_11v11=require_full_11v11,
            run_fresh_kinematics=True,
        )
        stage1_elapsed_s = time.perf_counter() - t1
        anchor_key = pref_val.get("anchor_key") or anchor_hint

        if pref_val["status"] == "BLOCKED_EVALUATION":
            blocked_res = {
                "status": "BLOCKED_EVALUATION",
                "admitted": False,
                "incomplete": False,
                "real_source_blocked": True,
                "anchor_key": anchor_key,
                "reason_codes": list(pref_val["reason_codes"]),
                "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
                "evaluation": None,
            }
            _emit_ipc(
                {
                    "type": "stage",
                    "stage": "stage1_prefix_bridge_and_eligibility",
                    "status": "blocked",
                    "anchor_key": anchor_key,
                    "logical_bytes_read": logical_bytes_read,
                    "result": blocked_res,
                }
            )
            return 0

        if not pref_val["valid"]:
            rej_res = {
                "status": pref_val["status"],
                "admitted": False,
                "incomplete": False,
                "real_source_blocked": True,
                "anchor_key": anchor_key,
                "reason_codes": list(pref_val["reason_codes"]),
                "evaluation": None,
            }
            _emit_ipc(
                {
                    "type": "stage",
                    "stage": "stage1_prefix_bridge_and_eligibility",
                    "status": "rejected",
                    "anchor_key": anchor_key,
                    "logical_bytes_read": logical_bytes_read,
                    "result": rej_res,
                }
            )
            return 0

        prefix_digest_pre = compute_canonical_sha256(prefix_dict)
        _emit_ipc(
            {
                "type": "stage",
                "stage": "stage1_prefix_bridge_and_eligibility",
                "status": "completed",
                "anchor_key": anchor_key,
                "elapsed_s": stage1_elapsed_s,
                "logical_bytes_read": logical_bytes_read,
                "storage_io_stats": unfreeze_to_json_dict(io_stats) if io_stats is not None else None,
                "prefix_summary": {
                    "match_id": prefix_dict["match_id"],
                    "period": prefix_dict["period"],
                    "source_frame_id": prefix_dict["source_frame_id"],
                    "cutoff_s": prefix_dict["cutoff_s"],
                    "holder_id": prefix_dict["holder_id"],
                    "cohort": prefix_dict["cohort"],
                    "eligibility": prefix_dict["eligibility"],
                    "roster_size": len(prefix_dict["roster"]),
                    "prefix_digest_sha256": prefix_digest_pre,
                },
            }
        )

        approval_map = req.get("approval_map") or {}
        approval_ctx = req.get("approval_context")

        # Execute each requested horizon sharing the SAME single anchor monotonic deadline
        for hz in horizons:
            _checkpoint(stage="pre_stage2", horizon_s=hz)
            t2 = time.perf_counter()
            raw_wb = build_worlds(prefix_dict, horizon_s=hz)
            if compute_canonical_sha256(prefix_dict) != prefix_digest_pre:
                raise AssertionError("trajectories_039.build_worlds mutated prefix input")

            if raw_wb.get("status") == "BLOCKED_EVALUATION":
                _emit_ipc(
                    {
                        "type": "stage",
                        "horizon_s": hz,
                        "stage": "stage2_worlds_and_translation",
                        "status": "blocked",
                        "elapsed_s": time.perf_counter() - t2,
                        "result": {
                            "status": "BLOCKED_EVALUATION",
                            "admitted": False,
                            "incomplete": False,
                            "real_source_blocked": True,
                            "anchor_key": anchor_key,
                            "horizon_s": hz,
                            "reason_codes": list(raw_wb.get("reason_codes", ["BLOCKED_EVALUATION"])),
                            "evaluation": None,
                        },
                    }
                )
                continue

            try:
                trans = translate_world_bundle_for_provenance_039(raw_wb, prefix=prefix_dict)
            except WorldProvenanceTranslationError as exc:
                _emit_ipc(
                    {
                        "type": "stage",
                        "horizon_s": hz,
                        "stage": "stage2_worlds_and_translation",
                        "status": "rejected",
                        "elapsed_s": time.perf_counter() - t2,
                        "result": {
                            "status": "REJECTED_WORLD_PROVENANCE_TRANSLATION",
                            "admitted": False,
                            "incomplete": False,
                            "real_source_blocked": True,
                            "anchor_key": anchor_key,
                            "horizon_s": hz,
                            "reason_codes": list(exc.reason_codes),
                            "evaluation": None,
                        },
                    }
                )
                continue

            norm_wb = trans["normalized_world_bundle"]
            wb_val = validate_world_bundle_provenance(
                norm_wb,
                prefix=prefix_dict,
                prefix_validation=pref_val,
                expected_horizon_s=hz,
            )
            stage2_s = time.perf_counter() - t2
            if not wb_val["valid"]:
                _emit_ipc(
                    {
                        "type": "stage",
                        "horizon_s": hz,
                        "stage": "stage2_worlds_and_translation",
                        "status": "rejected",
                        "elapsed_s": stage2_s,
                        "result": {
                            "status": wb_val["status"],
                            "admitted": False,
                            "incomplete": False,
                            "real_source_blocked": True,
                            "anchor_key": anchor_key,
                            "horizon_s": hz,
                            "reason_codes": list(wb_val["reason_codes"]),
                            "evaluation": None,
                        },
                    }
                )
                continue

            _emit_ipc(
                {
                    "type": "stage",
                    "horizon_s": hz,
                    "stage": "stage2_worlds_and_translation",
                    "status": "completed",
                    "elapsed_s": stage2_s,
                    "raw_world_bundle_digest_sha256": trans["raw_world_bundle_digest_sha256"],
                    "normalized_world_bundle_digest_sha256": trans["normalized_world_bundle_digest_sha256"],
                    "translation_manifest": trans["transformation_manifest"],
                }
            )

            # Selftest fault hook before enumeration
            _maybe_run_fault(fault, "before_enum", _checkpoint)
            _checkpoint(stage="pre_stage3", horizon_s=hz)

            # Stage 3: Candidate enumeration
            t3 = time.perf_counter()
            _emit_ipc({"type": "stage", "horizon_s": hz, "stage": "stage3_candidates", "status": "started"})
            norm_wb_digest_pre = compute_canonical_sha256(norm_wb)

            def _cand_checkpoint(*args: Any, **kwargs: Any) -> None:
                _checkpoint(*args, **kwargs)
                _maybe_run_fault(fault, "inside_enum", _checkpoint)

            cand_bundle = cand_builder(
                norm_wb,
                max_candidates=limits.max_candidates,
                checkpoint=_cand_checkpoint,
            )
            if abort_state.reason_code is not None:
                raise WorkerResourceCapExceeded(abort_state.reason_code, abort_state.detail or "")
            stage3_s = time.perf_counter() - t3

            if compute_canonical_sha256(norm_wb) != norm_wb_digest_pre:
                raise AssertionError("build_candidates mutated normalized_world_bundle input")

            if cand_bundle.get("status") == "BLOCKED_EVALUATION":
                _emit_ipc(
                    {
                        "type": "stage",
                        "horizon_s": hz,
                        "stage": "stage3_candidates",
                        "status": "blocked",
                        "elapsed_s": stage3_s,
                        "result": {
                            "status": "BLOCKED_EVALUATION",
                            "admitted": False,
                            "incomplete": False,
                            "real_source_blocked": True,
                            "anchor_key": anchor_key,
                            "horizon_s": hz,
                            "reason_codes": list(cand_bundle.get("reason_codes", ["BLOCKED_EVALUATION"])),
                            "evaluation": None,
                        },
                    }
                )
                continue

            plans_meta = _build_plans_metadata(cand_bundle["plans"], norm_wb)
            cand_digest = compute_canonical_sha256(cand_bundle)
            _emit_ipc(
                {
                    "type": "plans_universe",
                    "horizon_s": hz,
                    "plans": plans_meta,
                    "candidate_ledger": cand_bundle["ledger"],
                    "candidate_bundle_digest_sha256": cand_digest,
                }
            )
            _emit_ipc(
                {
                    "type": "stage",
                    "horizon_s": hz,
                    "stage": "stage3_candidates",
                    "status": "completed",
                    "elapsed_s": stage3_s,
                }
            )

            # Stage 4: Provenance & Synthetic-Only Admission Gate
            _checkpoint(stage="pre_stage4", horizon_s=hz)
            t4 = time.perf_counter()
            ok_sep, sep_code = guard_frozen_quality_gate_handoff(
                norm_wb["provenance"]["proposal_origin"],
                inferred_from_measurements=norm_wb["provenance"]["inferred_from_measurements"],
            )
            if ok_sep or sep_code != "FORBIDDEN_RELABELING_MEASUREMENT_AS_INDEPENDENT":
                raise AssertionError(f"Frozen quality-gate handoff separation check failed: {ok_sep}, {sep_code}")

            explicit_app = approval_map.get(f"{anchor_key}|{hz}")
            expected_head: Optional[str] = None
            eval_utc: Optional[str] = None
            if explicit_app is None and approval_ctx is not None:
                expected_head = approval_ctx["approved_git_head"]
                eval_utc = approval_ctx["evaluation_utc"]
                explicit_app = build_synthetic_admission_approval(
                    prefix=prefix_dict,
                    world_bundle=norm_wb,
                    candidate_bundle=cand_bundle,
                    approved_by=approval_ctx["approved_by"],
                    approved_git_head=approval_ctx["approved_git_head"],
                    issued_utc=approval_ctx["issued_utc"],
                    expires_utc=approval_ctx["expires_utc"],
                    assumption_conditional=bool(approval_ctx.get("assumption_conditional", True)),
                )
            elif approval_ctx is not None:
                expected_head = approval_ctx["approved_git_head"]
                eval_utc = approval_ctx["evaluation_utc"]

            admission_res = admit_synthetic_pipeline_bundles(
                prefix=prefix_dict,
                world_bundle=norm_wb,
                candidate_bundle=cand_bundle,
                approval=explicit_app,
                require_full_11v11=require_full_11v11,
                run_fresh_kinematics=True,
                expected_horizon_s=hz,
                max_candidates=limits.max_candidates,
                expected_git_head=expected_head,
                evaluation_utc=eval_utc,
                allow_real_data=allow_real_data,
            )
            stage4_s = time.perf_counter() - t4
            _emit_ipc(
                {
                    "type": "stage",
                    "horizon_s": hz,
                    "stage": "stage4_admission",
                    "status": "completed" if admission_res["admitted"] else "rejected",
                    "elapsed_s": stage4_s,
                    "admitted": admission_res["admitted"],
                    "admission": admission_res,
                    "result": None
                    if admission_res["admitted"]
                    else {
                        "status": admission_res["status"],
                        "admitted": False,
                        "incomplete": False,
                        "real_source_blocked": True,
                        "anchor_key": anchor_key,
                        "horizon_s": hz,
                        "reason_codes": list(admission_res["reason_codes"]),
                        "admission": admission_res,
                        "evaluation": None,
                    },
                }
            )
            if not admission_res["admitted"]:
                continue

            # Stage 5: Matched Evaluation (Joint + Baseline)
            _checkpoint(stage="pre_stage5", horizon_s=hz)
            _emit_ipc({"type": "stage", "horizon_s": hz, "stage": "stage5_evaluation", "status": "started"})
            t5 = time.perf_counter()

            plans_eval = copy.deepcopy(cand_bundle["plans"])
            worlds_eval = copy.deepcopy(norm_wb["worlds"])
            config_eval = copy.deepcopy(norm_wb["config"])
            if limits.max_pair_checks_per_horizon != config_eval["max_pair_checks"]:
                config_eval["max_pair_checks"] = max(1, limits.max_pair_checks_per_horizon)

            plan_ids_list = [p["id"] for p in plans_eval]
            world_ids_list = [w["id"] for w in worlds_eval]

            mapper = EventMapper(plans_eval, world_ids_list)

            def _eval_emit(ev: Mapping[str, Any]) -> None:
                mapped = mapper.accept(ev)
                _emit_ipc({**mapped, "horizon_s": hz})
                ack = json.loads(sys.stdin.readline())
                if ack != {"ack": mapper.sequence}:
                    raise ValueError("Missing or conflicting durable event acknowledgment")
                trigger = req.get("test_pause_after_ack")
                if trigger and mapper.sequence == trigger:
                    time.sleep(120)  # bounded synthetic-only external-watchdog test hook
                _checkpoint(stage="eval_emit", horizon_s=hz)

            def _eval_checkpoint(*args: Any, **kwargs: Any) -> None:
                _checkpoint(*args, **kwargs)
                _maybe_run_fault(fault, "inside_eval", _checkpoint)

            matched_out = eval_runner(
                plans_eval,
                worlds_eval,
                config_eval,
                max_pair_checks=config_eval["max_pair_checks"],
                max_block_checks=limits.max_block_checks_per_horizon,
                checkpoint=_eval_checkpoint,
                emit=_eval_emit,
            )
            if abort_state.reason_code is not None:
                raise WorkerResourceCapExceeded(abort_state.reason_code, abort_state.detail or "")
            stage5_s = time.perf_counter() - t5

            certified_out = matched_out["joint"]
            baseline_out = matched_out["baseline"]
            baseline_json = production_to_json_safe(baseline_out)
            eval_ledger = _extract_evaluation_ledger(
                plans=plans_eval,
                worlds=worlds_eval,
                certified_out=certified_out,
                baseline_out=baseline_out,
                candidate_groups=cand_bundle["ledger"]["groups"],
            )

            ordered_digests = {
                **admission_res["digests"],
                "raw_world_bundle_digest_sha256": trans["raw_world_bundle_digest_sha256"],
                "normalized_world_bundle_digest_sha256": trans["normalized_world_bundle_digest_sha256"],
                "exclusion_stream_digest_sha256": cand_bundle["ledger"]["exclusion_stream_digest_sha256"],
                "certified_output_digest_sha256": compute_canonical_sha256(certified_out),
                "baseline_output_digest_sha256": compute_canonical_sha256(baseline_json),
            }

            # Write full heavy horizon artifact to owned artifact_dir so IPC line stays bounded
            safe_hz = hz.replace("/", "_")
            art_path = artifact_dir / f"horizon_{safe_hz}.json"
            full_artifact = {
                "config": config_eval,
                "certified_output": certified_out,
                "baseline_output_json": baseline_json,
                "candidate_bundle": cand_bundle,
                "normalized_world_bundle": norm_wb,
                "raw_world_bundle": trans["raw_world_bundle"],
                "metrics": matched_out.get("metrics"),
            }
            art_bytes = json.dumps(
                full_artifact, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
            ).encode("utf-8")
            art_path.write_bytes(art_bytes)
            art_sha256 = hashlib.sha256(art_bytes).hexdigest()

            _emit_ipc(
                {
                    "type": "stage",
                    "horizon_s": hz,
                    "stage": "stage5_evaluation",
                    "status": "completed",
                    "elapsed_s": stage5_s,
                }
            )
            _emit_ipc(
                {
                    "type": "horizon_complete",
                    "horizon_s": hz,
                    "result": {
                        "status": "EVALUATED_SYNTHETIC_SCENARIO_ONLY",
                        "admitted": True,
                        "incomplete": False,
                        "real_source_blocked": True,
                        "anchor_key": anchor_key,
                        "horizon_s": hz,
                        "reason_codes": ["EVALUATED_SYNTHETIC_SCENARIO_ONLY"],
                        "ordered_digests": ordered_digests,
                        "artifact_path": str(art_path),
                        "artifact_sha256": art_sha256,
                        "evaluator_metrics": matched_out.get("metrics"),
                        "worker_memory": {**measure_process_memory(), "tracemalloc_peak_bytes": tracemalloc.get_traced_memory()[1] if started_tm else None},
                        "evaluation": {
                            "partial": False,
                            "config": config_eval,
                            "ledger": eval_ledger,
                        },
                    },
                }
            )

        _maybe_run_fault(fault, "after_eval_tamper_ipc", _checkpoint)
        return 0

    except WorkerResourceCapExceeded as exc:
        _emit_ipc({"type": "worker_cap_abort", "reason_code": exc.reason_code, "detail": exc.detail})
        return 0
    except (SiblingNotReadyError, SiblingTamperError) as exc:
        _emit_ipc({"type": "worker_error", "reason_code": exc.reason_code, "detail": exc.detail})
        return 3
    except MemoryError as exc:
        _emit_ipc({"type": "worker_cap_abort", "reason_code": "MEMORY_CAP_EXCEEDED", "detail": str(exc)})
        return 4
    except Exception as exc:
        _emit_ipc(
            {
                "type": "worker_error",
                "reason_code": f"WORKER_EXCEPTION:{type(exc).__name__}",
                "detail": str(exc),
            }
        )
        return 1
    finally:
        if started_tm:
            tracemalloc.stop()


if __name__ == "__main__":
    raise SystemExit(main())
