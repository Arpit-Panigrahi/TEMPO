"""Orchestrator entrypoints (run_anchor_042, run_pilot_042) for TEMPO V3 Phase 1 (041) runtime."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from v3.rton.empirical.acceptance.provenance_039 import (
    FUTURE_REAL_DATA_REQUIREMENTS,
    REAL_MATCH_IDS,
    compute_canonical_sha256,
)
from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration
from v3.rton.empirical.phase1_042.runtime.ledger_042 import CheckpointLedger
from v3.rton.empirical.phase1_041.runtime.policy_041 import (
    PHASE1_041_CEILINGS,
    PILOT_DEFAULT_HORIZONS,
    REPO_ROOT,
    RESOURCE_POLICY_SPEC,
    RuntimeLimits,
)
from v3.rton.empirical.phase1_041.runtime.resolver_041 import (
    SiblingNotReadyError,
    SiblingTamperError,
    verify_sibling_ready,
)
from v3.rton.empirical.phase1_042.runtime.watchdog_042 import (
    ResourceEnforcementUnavailableError,
    run_worker_subprocess,
)
from v3.rton.empirical.storage.backend import (
    SyntheticNpzIndexedBackend,
    _ensure_owned_synthetic_path,
)
from v3.rton.empirical.storage.errors import BlockedStorageAccessError
from v3.rton.kinematics.quality import QualityConfig

OWNED_RUNTIME_DIR = Path(__file__).resolve().parent

PHASE1_RUNTIME_SCHEMA_VERSION = "rton.empirical.phase1_042.runtime.v1"
PHASE1_PILOT_SCHEMA_VERSION = "rton.empirical.phase1_042.pilot.v1"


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
    request_id: str = "req-phase1-041"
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


def _serialize_rational(val: Optional[Union[int, str, Fraction]]) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, int) and not isinstance(val, bool):
        return f"{val}/1"
    if isinstance(val, Fraction):
        return f"{val.numerator}/{val.denominator}"
    return str(val)


def _serialize_anchor_spec(spec: AnchorSpec) -> Dict[str, Any]:
    if type(spec.backend) is BlockedRealDataAdapter:
        backend_dict: Dict[str, Any] = {"type": "BlockedRealDataAdapter"}
    elif type(spec.backend) is SyntheticNpzIndexedBackend:
        # Re-validate owned synthetic path before spawning worker
        _ensure_owned_synthetic_path(Path(spec.backend.index_path), spec.backend.allowed_roots)
        backend_dict = {
            "type": "SyntheticNpzIndexedBackend",
            "index_path": str(spec.backend.index_path),
            "allowed_roots": [str(r) for r in spec.backend.allowed_roots],
            "max_frames_cap": int(spec.backend.max_frames_cap),
            "max_bytes_cap": int(spec.backend.max_bytes_cap),
            "max_metadata_bytes_cap": int(spec.backend.max_metadata_bytes_cap),
            "max_read_ranges_cap": int(spec.backend.max_read_ranges_cap),
            "max_npy_header_bytes": int(spec.backend.max_npy_header_bytes),
            "slice_mode": str(spec.backend.slice_mode),
        }
    else:
        raise BlockedStorageAccessError(
            "BLOCKED_UNPROVEN_BACKEND",
            f"Unsupported backend type {type(spec.backend).__name__!r}; failing closed.",
        )

    return {
        "backend": backend_dict,
        "match_id": spec.match_id,
        "period": int(spec.period),
        "prefix_cutoff_period": int(spec.prefix_cutoff_period),
        "prefix_cutoff_source_frame_id": int(spec.prefix_cutoff_source_frame_id),
        "prefix_cutoff_timestamp_s": _serialize_rational(spec.prefix_cutoff_timestamp_s),
        "prior_window_s": _serialize_rational(spec.prior_window_s),
        "anchor_source_frame_id": spec.anchor_source_frame_id,
        "anchor_timestamp_s": _serialize_rational(spec.anchor_timestamp_s),
        "nominal_step": int(spec.nominal_step),
        "nominal_time_s": _serialize_rational(spec.nominal_time_s),
        "context_decl": asdict(spec.context_decl),
        "quality_config": asdict(spec.quality_config),
        "request_id": spec.request_id,
        "expected_match_fingerprint_sha256": spec.expected_match_fingerprint_sha256,
    }


def _is_real_source_request(spec: AnchorSpec, allow_real_data: bool) -> Tuple[bool, List[str]]:
    reasons: List[str] = []
    if allow_real_data:
        reasons.append("REAL_DATA_EXECUTION_BLOCKED_IN_PHASE1_041")
    if spec.match_id in REAL_MATCH_IDS:
        reasons.append(f"REAL_MATCH_ID_BLOCKED:{spec.match_id}")
    if type(spec.backend) is BlockedRealDataAdapter:
        reasons.append("BLOCKED_REAL_DATA_ADAPTER")
    return len(reasons) > 0, reasons


def _load_verified_artifact(artifact_path: str, expected_sha256: str) -> Dict[str, Any]:
    p = Path(artifact_path)
    raw = p.read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    if actual_sha != expected_sha256:
        raise ValueError(f"Worker artifact SHA-256 mismatch: expected {expected_sha256}, got {actual_sha}")
    return json.loads(raw.decode("utf-8"))


def run_anchor_042(
    spec: AnchorSpec,
    *,
    horizons: Sequence[str] = PILOT_DEFAULT_HORIZONS,
    approval_map: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None,
    approval_context: Optional[SyntheticApprovalContext] = None,
    limits: RuntimeLimits = RuntimeLimits(),
    backend_mode: str = "optimized",
    require_full_11v11: bool = True,
    allow_real_data: bool = False,
    repo_root: Path = REPO_ROOT,
    artifact_dir: Optional[Path] = None,
    keep_artifacts: bool = True,
    diagnostic_tracemalloc: bool = False,
    test_pause_after_ack: Optional[int] = None,
    selftest_fault: Optional[Mapping[str, Any]] = None,
    _pilot_start_monotonic: Optional[float] = None,
) -> Dict[str, Any]:
    """Run one synthetic anchor across <=3 horizons under a single monotonic deadline & OS memory cap."""
    if not horizons or len(horizons) > 3:
        raise ValueError(f"horizons must contain 1..3 entries, got {len(horizons)}")
    if backend_mode not in ("optimized", "legacy_r10c", "mock"):
        raise ValueError(f"Unsupported backend_mode {backend_mode!r}")

    # Single anchor session start deadline BEFORE any storage access, shared across all horizons and both methods
    anchor_start = time.monotonic()
    pilot_start = _pilot_start_monotonic if _pilot_start_monotonic is not None else anchor_start
    anchor_deadline = anchor_start + float(limits.per_anchor_walltime_cap_s)
    total_deadline = pilot_start + float(limits.total_walltime_cap_s)

    anchor_hint = f"{spec.match_id}|{spec.period}|{spec.prefix_cutoff_source_frame_id}"

    # Stage 0: Hard real-source gate BEFORE any storage path access or worker spawn
    real_blocked, real_reasons = _is_real_source_request(spec, allow_real_data)
    if real_blocked:
        codes = ["BLOCKED_EVALUATION", *real_reasons]
        hz_results = {
            hz: {
                "horizon_s": hz,
                "status": "BLOCKED_EVALUATION",
                "admitted": False,
                "incomplete": False,
                "real_source_blocked": True,
                "plan_universe_complete": False,
                "plan_universe_state": "NOT_YET_GENERATED",
                "evaluation_state": "NOT_STARTED",
                "reason_codes": codes,
                "evaluation": None,
            }
            for hz in horizons
        }
        return {
            "schema_version": PHASE1_RUNTIME_SCHEMA_VERSION,
            "status": "BLOCKED_EVALUATION",
            "admitted": False,
            "incomplete": False,
            "real_source_blocked": True,
            "anchor_key": anchor_hint,
            "reason_codes": codes,
            "backend_mode": backend_mode,
            "limits": limits.to_dict(),
            "resource_policy": RESOURCE_POLICY_SPEC,
            "observed_resources": {
                "anchor_walltime_s": time.monotonic() - anchor_start,
                "worker_spawned": False,
            },
            "future_real_data_requirements": FUTURE_REAL_DATA_REQUIREMENTS,
            "horizons": hz_results,
        }

    # Verify sibling READY_041.json hashes in parent before launching worker in 'optimized' mode
    sibling_verification: Optional[Dict[str, Any]] = None
    if backend_mode == "optimized":
        try:
            cand_ver = verify_sibling_ready("candidates", repo_root=repo_root)
            eval_ver = verify_sibling_ready("evaluation", repo_root=repo_root)
            sibling_verification = {"candidates": cand_ver, "evaluation": eval_ver}
        except (SiblingNotReadyError, SiblingTamperError) as exc:
            return {
                "schema_version": PHASE1_RUNTIME_SCHEMA_VERSION,
                "status": "BLOCKED_SIBLING_NOT_READY",
                "admitted": False,
                "incomplete": False,
                "real_source_blocked": True,
                "anchor_key": anchor_hint,
                "reason_codes": [exc.reason_code, exc.detail],
                "backend_mode": backend_mode,
                "limits": limits.to_dict(),
                "resource_policy": RESOURCE_POLICY_SPEC,
                "observed_resources": {
                    "anchor_walltime_s": time.monotonic() - anchor_start,
                    "worker_spawned": False,
                },
                "horizons": {},
            }

    # Validate backend & path guards fail-closed before spawn
    try:
        serialized_spec = _serialize_anchor_spec(spec)
    except BlockedStorageAccessError as exc:
        return {
            "schema_version": PHASE1_RUNTIME_SCHEMA_VERSION,
            "status": "BLOCKED_EVALUATION",
            "admitted": False,
            "incomplete": False,
            "real_source_blocked": True,
            "anchor_key": anchor_hint,
            "reason_codes": ["BLOCKED_EVALUATION", getattr(exc, "code", "BLOCKED_STORAGE_ACCESS"), str(exc)],
            "backend_mode": backend_mode,
            "limits": limits.to_dict(),
            "resource_policy": RESOURCE_POLICY_SPEC,
            "observed_resources": {
                "anchor_walltime_s": time.monotonic() - anchor_start,
                "worker_spawned": False,
            },
            "horizons": {},
        }

    owned_scratch_parent = OWNED_RUNTIME_DIR / "_worker_scratch"
    owned_scratch_parent.mkdir(parents=True, exist_ok=True)
    owns_temp_dir = artifact_dir is None
    eff_artifact_dir = (
        Path(tempfile.mkdtemp(prefix="run_", dir=str(owned_scratch_parent)))
        if owns_temp_dir
        else Path(artifact_dir)
    )
    eff_artifact_dir = eff_artifact_dir.resolve()
    if not eff_artifact_dir.is_relative_to(OWNED_RUNTIME_DIR.resolve()):
        raise ValueError("Artifacts must be inside exclusive 042 runtime directory")
    if not owns_temp_dir and eff_artifact_dir.exists() and any(eff_artifact_dir.iterdir()):
        raise FileExistsError("Refusing artifact overwrite")
    eff_artifact_dir.mkdir(parents=True, exist_ok=True)

    ledger = CheckpointLedger(
        journal_path=eff_artifact_dir / "acknowledged_events.jsonl",
        allowed_horizons=horizons,
        max_candidates=limits.max_candidates,
        max_line_bytes=limits.ipc_max_line_bytes,
        max_events=limits.ipc_max_events,
        max_total_bytes=limits.ipc_max_total_bytes,
    )

    serialized_app_map: Dict[str, Any] = {}
    if approval_map is not None:
        for (ak_key, hz_key), app_val in approval_map.items():
            serialized_app_map[f"{ak_key}|{hz_key}"] = dict(app_val)

    serialized_app_ctx = (
        {
            "approved_by": approval_context.approved_by,
            "approved_git_head": approval_context.approved_git_head,
            "issued_utc": approval_context.issued_utc,
            "expires_utc": approval_context.expires_utc,
            "evaluation_utc": approval_context.evaluation_utc,
            "assumption_conditional": approval_context.assumption_conditional,
        }
        if approval_context is not None
        else None
    )

    worker_req = {
        "anchor_spec": serialized_spec,
        "diagnostic_tracemalloc": diagnostic_tracemalloc,
        "test_pause_after_ack": test_pause_after_ack,
        "horizons": list(horizons),
        "limits": limits.to_dict(),
        "backend_mode": backend_mode,
        "require_full_11v11": require_full_11v11,
        "allow_real_data": allow_real_data,
        "repo_root": str(repo_root),
        "artifact_dir": str(eff_artifact_dir),
        "approval_map": serialized_app_map,
        "approval_context": serialized_app_ctx,
        "selftest_fault": dict(selftest_fault) if (selftest_fault is not None and backend_mode != "optimized") else None,
    }

    try:
        try:
            watchdog_res = run_worker_subprocess(
                worker_request=worker_req,
                ledger=ledger,
                limits=limits,
                anchor_start_monotonic=anchor_start,
                anchor_deadline_monotonic=anchor_deadline,
                total_deadline_monotonic=total_deadline,
                repo_root=repo_root,
            )
        except ResourceEnforcementUnavailableError as exc:
            return {
                "schema_version": PHASE1_RUNTIME_SCHEMA_VERSION,
                "status": "BLOCKED_RESOURCE_ENFORCEMENT_UNAVAILABLE",
                "admitted": False,
                "incomplete": True,
                "real_source_blocked": True,
                "anchor_key": anchor_hint,
                "reason_codes": [exc.reason_code, exc.detail],
                "backend_mode": backend_mode,
                "limits": limits.to_dict(),
                "resource_policy": RESOURCE_POLICY_SPEC,
                "observed_resources": {"anchor_walltime_s": time.monotonic() - anchor_start},
                "horizons": {},
            }

        anchor_walltime_s = time.monotonic() - anchor_start
        cap_reason = watchdog_res.get("cap_reason")
        tamper_detected = ledger.tamper_error is not None
        worker_error = ledger.worker_error

        # Assemble per-horizon results from validated CheckpointLedger + verified artifacts
        horizons_out: Dict[str, Any] = {}
        all_admitted_complete = True
        any_incomplete = False
        anchor_reason_codes: List[str] = []

        for hz in horizons:
            hs = ledger.horizons_state[hz]
            if hs["rejected_or_blocked_result"] is not None:
                rb = hs["rejected_or_blocked_result"]
                horizons_out[hz] = {
                    **rb,
                    "horizon_s": hz,
                    "plan_universe_complete": hs["plan_universe_complete"],
                    "plan_universe_state": hs["plan_universe_state"],
                    "evaluation_state": "NOT_STARTED",
                    "stage_timings_s": hs["stage_timings_s"],
                }
                all_admitted_complete = False
                for rc in rb.get("reason_codes", []):
                    if rc not in anchor_reason_codes:
                        anchor_reason_codes.append(rc)
                continue

            if hs["horizon_complete_payload"] is not None and not tamper_detected:
                payload = dict(hs["horizon_complete_payload"])
                art_path = payload.pop("artifact_path", None)
                art_sha = payload.pop("artifact_sha256", None)
                if art_path and art_sha:
                    art_data = _load_verified_artifact(art_path, art_sha)
                    payload["evaluation"]["config"] = art_data["config"]
                    payload["evaluation"]["certified_output"] = art_data["certified_output"]
                    payload["evaluation"]["baseline_output_json"] = art_data["baseline_output_json"]
                    payload["candidate_bundle"] = art_data["candidate_bundle"]
                    payload["normalized_world_bundle"] = art_data["normalized_world_bundle"]
                    payload["raw_world_bundle"] = art_data["raw_world_bundle"]
                horizons_out[hz] = {
                    **payload,
                    "plan_universe_complete": True,
                    "plan_universe_state": "GENERATED",
                    "evaluation_state": "COMPLETE",
                    "stage_timings_s": hs["stage_timings_s"],
                    "candidate_ledger": hs["candidate_ledger"],
                    "translation_manifest": hs["translation_manifest"],
                    "admission": hs["admission"],
                }
                continue

            # Incomplete / interrupted / tampered horizon
            all_admitted_complete = False
            any_incomplete = True
            stop_code = (
                ledger.tamper_error["reason_code"]
                if tamper_detected
                else (cap_reason or (worker_error["reason_code"] if worker_error else "INCOMPLETE_INTERRUPTED"))
            )
            if stop_code not in anchor_reason_codes:
                anchor_reason_codes.append(stop_code)

            if hs["plan_universe_complete"]:
                partial_eval = ledger.materialize_partial_evaluation(hz, stop_reason=stop_code)
                mp = partial_eval["ledger"]["matrix_parity"] if partial_eval else {}
                completed_pairs = mp.get("certified_pairs_checked", 0)
                eval_state = "PARTIALLY_EVALUATED" if completed_pairs > 0 or mp.get("baseline_blocks_attempted", 0) > 0 else "GENERATED_UNEVALUATED"
                horizons_out[hz] = {
                    "horizon_s": hz,
                    "status": "REJECTED_TAMPERED_IPC" if tamper_detected else "INCOMPLETE_RESOURCE_CAP",
                    "admitted": bool(hs["admitted"]) and not tamper_detected,
                    "incomplete": True,
                    "real_source_blocked": True,
                    "anchor_key": ledger.anchor_key or anchor_hint,
                    "reason_codes": [stop_code],
                    "plan_universe_complete": True,
                    "plan_universe_state": "GENERATED",
                    "evaluation_state": eval_state,
                    "stage_timings_s": hs["stage_timings_s"],
                    "candidate_ledger": hs["candidate_ledger"],
                    "ordered_digests": {
                        "prefix_digest_sha256": (ledger.prefix_summary or {}).get("prefix_digest_sha256"),
                        "raw_world_bundle_digest_sha256": hs["raw_world_bundle_digest_sha256"],
                        "normalized_world_bundle_digest_sha256": hs["normalized_world_bundle_digest_sha256"],
                        "candidate_bundle_digest_sha256": hs["candidate_bundle_digest_sha256"],
                    },
                    "translation_manifest": hs["translation_manifest"],
                    "admission": hs["admission"],
                    "evaluation": partial_eval,
                }
            else:
                # Enumeration was NOT completed: NEVER freeze partial plan universe
                horizons_out[hz] = {
                    "horizon_s": hz,
                    "status": "REJECTED_TAMPERED_IPC" if tamper_detected else "INCOMPLETE_RESOURCE_CAP",
                    "admitted": False,
                    "incomplete": True,
                    "real_source_blocked": True,
                    "anchor_key": ledger.anchor_key or anchor_hint,
                    "reason_codes": [stop_code],
                    "plan_universe_complete": False,
                    "plan_universe_state": hs["plan_universe_state"],  # NOT_YET_GENERATED or INTERRUPTED_NOT_GENERATED
                    "enumeration_progress": {
                        "considered": hs["enum_considered"],
                        "eligible": hs["enum_eligible"],
                    },
                    "evaluation_state": "NOT_STARTED",
                    "stage_timings_s": hs["stage_timings_s"],
                    "candidate_ledger": None,
                    "ordered_digests": {
                        "prefix_digest_sha256": (ledger.prefix_summary or {}).get("prefix_digest_sha256"),
                        "raw_world_bundle_digest_sha256": hs["raw_world_bundle_digest_sha256"],
                        "normalized_world_bundle_digest_sha256": hs["normalized_world_bundle_digest_sha256"],
                    },
                    "evaluation": None,
                }

        # Determine overall anchor status
        if tamper_detected:
            overall_status = "REJECTED_TAMPERED_IPC"
        elif any_incomplete or cap_reason is not None:
            overall_status = "INCOMPLETE_RESOURCE_CAP"
        elif all_admitted_complete:
            overall_status = "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
            anchor_reason_codes = ["EVALUATED_SYNTHETIC_SCENARIO_ONLY"]
        else:
            # All horizons blocked or rejected cleanly (non-incomplete)
            first_rej = next(iter(horizons_out.values()))
            overall_status = str(first_rej.get("status", "REJECTED_ANCHOR"))

        jstats = watchdog_res.get("job_stats") or {}
        return {
            "schema_version": PHASE1_RUNTIME_SCHEMA_VERSION,
            "status": overall_status,
            "admitted": all_admitted_complete and not any_incomplete and not tamper_detected,
            "incomplete": any_incomplete or cap_reason is not None,
            "real_source_blocked": True,
            "anchor_key": ledger.anchor_key or anchor_hint,
            "reason_codes": anchor_reason_codes or [overall_status],
            "backend_mode": backend_mode,
            "sibling_verification": sibling_verification,
            "limits": limits.to_dict(),
            "resource_policy": RESOURCE_POLICY_SPEC,
            "observed_resources": {
                "anchor_walltime_s": anchor_walltime_s,
                "logical_bytes_read": ledger.logical_bytes_read,
                "storage_io_stats": ledger.storage_io_stats,
                "worker_spawned": watchdog_res.get("worker_spawned"),
                "worker_pid": watchdog_res.get("worker_pid"),
                "worker_exit_code": watchdog_res.get("exit_code"),
                "terminated_by_watchdog": watchdog_res.get("terminated_by_watchdog"),
                "cap_reason": cap_reason,
                "cap_detail": watchdog_res.get("cap_detail"),
                "job_peak_memory_bytes": jstats.get("peak_job_memory_bytes"),
                "job_peak_process_memory_bytes": jstats.get("peak_process_memory_bytes"),
                "job_active_processes_at_exit": jstats.get("active_processes"),
                "worker_peak_working_set_bytes": watchdog_res.get("peak_working_set_bytes"),
                "worker_peak_private_bytes": watchdog_res.get("peak_private_bytes"),
            },
            "prefix_summary": ledger.prefix_summary,
            "checkpoint_ledger": ledger.summary(),
            "horizons": horizons_out,
        }
    finally:
        if owns_temp_dir and not keep_artifacts and eff_artifact_dir.exists():
            shutil.rmtree(eff_artifact_dir, ignore_errors=True)


def run_pilot_042(
    anchors: Sequence[AnchorSpec],
    *,
    horizons: Sequence[str] = PILOT_DEFAULT_HORIZONS,
    approval_map: Optional[Mapping[Tuple[str, str], Mapping[str, Any]]] = None,
    approval_context: Optional[SyntheticApprovalContext] = None,
    limits: RuntimeLimits = RuntimeLimits(),
    backend_mode: str = "optimized",
    require_full_11v11: bool = True,
    allow_real_data: bool = False,
    repo_root: Path = REPO_ROOT,
    diagnostic_tracemalloc: bool = False,
    test_pause_after_ack: Optional[int] = None,
    selftest_fault: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Run <=10 synthetic anchors sequentially (1 worker) under shared 30-min total monotonic clock."""
    if len(anchors) > limits.max_anchors:
        raise ValueError(f"Anchor count {len(anchors)} exceeds max_anchors={limits.max_anchors}")
    if len(horizons) > 3:
        raise ValueError(f"Horizon count {len(horizons)} exceeds 3")

    pilot_start = time.monotonic()
    total_deadline = pilot_start + float(limits.total_walltime_cap_s)
    anchor_results: List[Dict[str, Any]] = []

    incomplete = False
    incomplete_reasons: List[str] = []
    total_pairs_certified = 0
    total_pairs_baseline = 0
    total_blocks_baseline = 0
    total_logical_bytes = 0
    max_anchor_s = 0.0
    max_job_mem = 0
    max_ws_mem = 0

    for idx, spec in enumerate(anchors):
        now = time.monotonic()
        if now >= total_deadline:
            incomplete = True
            if "TOTAL_WALLTIME_CAP_EXCEEDED" not in incomplete_reasons:
                incomplete_reasons.append("TOTAL_WALLTIME_CAP_EXCEEDED")
            # Remaining anchors never started
            for rem in anchors[idx:]:
                rem_hint = f"{rem.match_id}|{rem.period}|{rem.prefix_cutoff_source_frame_id}"
                anchor_results.append(
                    {
                        "schema_version": PHASE1_RUNTIME_SCHEMA_VERSION,
                        "status": "INCOMPLETE_RESOURCE_CAP",
                        "admitted": False,
                        "incomplete": True,
                        "real_source_blocked": True,
                        "anchor_key": rem_hint,
                        "reason_codes": ["TOTAL_WALLTIME_CAP_EXCEEDED"],
                        "horizons": {
                            hz: {
                                "horizon_s": hz,
                                "status": "INCOMPLETE_RESOURCE_CAP",
                                "admitted": False,
                                "incomplete": True,
                                "plan_universe_complete": False,
                                "plan_universe_state": "NOT_YET_GENERATED",
                                "evaluation_state": "NOT_STARTED",
                                "evaluation": None,
                            }
                            for hz in horizons
                        },
                    }
                )
            break

        ares = run_anchor_042(
            spec,
            horizons=horizons,
            approval_map=approval_map,
            approval_context=approval_context,
            limits=limits,
            backend_mode=backend_mode,
            require_full_11v11=require_full_11v11,
            allow_real_data=allow_real_data,
            repo_root=repo_root,
            diagnostic_tracemalloc=diagnostic_tracemalloc,
            test_pause_after_ack=test_pause_after_ack,
            selftest_fault=selftest_fault,
            _pilot_start_monotonic=pilot_start,
        )
        anchor_results.append(ares)

        obs = ares.get("observed_resources") or {}
        aw = float(obs.get("anchor_walltime_s") or 0.0)
        max_anchor_s = max(max_anchor_s, aw)
        if obs.get("logical_bytes_read") is not None:
            total_logical_bytes += int(obs["logical_bytes_read"])
        if obs.get("job_peak_memory_bytes") is not None:
            max_job_mem = max(max_job_mem, int(obs["job_peak_memory_bytes"]))
        if obs.get("worker_peak_working_set_bytes") is not None:
            max_ws_mem = max(max_ws_mem, int(obs["worker_peak_working_set_bytes"]))

        for hres in (ares.get("horizons") or {}).values():
            ev = hres.get("evaluation") or {}
            mp = (ev.get("ledger") or {}).get("matrix_parity") or {}
            total_pairs_certified += int(mp.get("certified_pairs_checked") or 0)
            total_pairs_baseline += int(mp.get("baseline_pairs_attempted") or 0)
            total_blocks_baseline += int(mp.get("baseline_blocks_attempted") or 0)

        if ares.get("incomplete"):
            incomplete = True
            for rc in ares.get("reason_codes", []):
                if rc not in incomplete_reasons:
                    incomplete_reasons.append(rc)
            if "TOTAL_WALLTIME_CAP_EXCEEDED" in ares.get("reason_codes", []):
                # Stop pilot immediately when total cap is hit (remaining handled on next iter check)
                continue

    total_walltime_s = time.monotonic() - pilot_start
    if incomplete:
        pilot_status = "INCOMPLETE_RESOURCE_CAP"
    elif all(a.get("admitted") for a in anchor_results):
        pilot_status = "PILOT_SYNTHETIC_RUN_COMPLETE"
    else:
        pilot_status = "PILOT_CONTAINS_BLOCKED_OR_REJECTED"

    return {
        "schema_version": PHASE1_PILOT_SCHEMA_VERSION,
        "status": pilot_status,
        "incomplete": incomplete,
        "incomplete_reasons": incomplete_reasons,
        "real_data_status": "BLOCKED_EVALUATION",
        "pilot_ceilings": PHASE1_041_CEILINGS,
        "limits": limits.to_dict(),
        "resource_policy": RESOURCE_POLICY_SPEC,
        "observed_vs_ceilings": {
            "anchor_count": len(anchors),
            "horizon_count": len(horizons),
            "total_pairs_certified": total_pairs_certified,
            "total_pairs_baseline": total_pairs_baseline,
            "total_blocks_baseline": total_blocks_baseline,
            "total_logical_bytes_read": total_logical_bytes,
            "max_anchor_walltime_s": max_anchor_s,
            "total_walltime_s": total_walltime_s,
            "max_job_peak_memory_bytes": max_job_mem,
            "max_worker_peak_working_set_bytes": max_ws_mem,
            "checks": {
                "anchors_within_10": len(anchors) <= PHASE1_041_CEILINGS["max_anchors"],
                "certified_pairs_within_17280": total_pairs_certified <= PHASE1_041_CEILINGS["max_pairs_per_method"],
                "baseline_pairs_within_17280": total_pairs_baseline <= PHASE1_041_CEILINGS["max_pairs_per_method"],
                "baseline_blocks_within_34560": total_blocks_baseline <= PHASE1_041_CEILINGS["max_relaxed_blocks"],
                "max_anchor_walltime_within_60s": max_anchor_s <= PHASE1_041_CEILINGS["per_anchor_walltime_cap_s"],
                "total_walltime_within_30min": total_walltime_s <= PHASE1_041_CEILINGS["total_walltime_cap_s"],
                "memory_within_2gib": max(max_job_mem, max_ws_mem) <= PHASE1_041_CEILINGS["max_memory_bytes"],
                "single_worker": limits.workers == 1,
            },
        },
        "anchors": anchor_results,
    }


__all__ = [
    "AnchorSpec",
    "PHASE1_PILOT_SCHEMA_VERSION",
    "PHASE1_RUNTIME_SCHEMA_VERSION",
    "PILOT_DEFAULT_HORIZONS",
    "SyntheticApprovalContext",
    "run_anchor_042",
    "run_pilot_042",
]
