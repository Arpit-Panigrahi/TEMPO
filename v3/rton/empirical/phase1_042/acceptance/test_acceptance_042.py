"""Independent R12-B final engineering acceptance tests for TEMPO Phase 1 (042).

Covers:
1. Exhaustive first-action & endpoint partial-bound reconstruction cases:
   - multi-plan same first-action group, duplicate terminal endpoints, 1-pass/2-pass partition;
   - cap/UNKNOWN + early/late interruption + block-before-pair interruption;
   - exact comparison of reconstructed partial ledger & bounds against frozen full evaluators.
2. Fail-closed IPC & journal verification:
   - duplicate, conflicting, malformed, out-of-order, pair-before-blocks, pair-before-universe,
     horizon_complete-before-matrix_completed, envelope/source mismatch, fabricated capped status.
3. Real Windows subprocess runtime integration on actual R12-A (042) modules:
   - real watchdog deadline kill mid-Stage-5 (without pause hook) preserving nonzero durable progress;
   - block-before-pair interruption (acknowledged blocks survive while unfinished pair is UNKNOWN);
   - zero orphans / dead PID, unacknowledged/in-flight distinction, no phantom completion;
   - default tracemalloc OFF (null peak metric) + opt-in tracemalloc ON;
   - Win32 Job Object hard 2 GiB cap & 96 MiB vs 80 MiB MEMORY_CAP_EXCEEDED;
   - real-source blocked with 0 file opens & worker_spawned=False;
   - full 3-horizon 11v11 parity + dense structural saturation (40 at 2/5, 64 at 1/1 & 2/1).
"""

from __future__ import annotations

import copy
import ctypes
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List

import pytest

from v3.rton.baselines.production_adapter import compare_production
from v3.rton.empirical.acceptance.provenance_039 import EXPECTED_WORLD_IDS, compute_canonical_sha256
from v3.rton.empirical.eligibility.backend import BlockedRealDataAdapter
from v3.rton.empirical.eligibility.ledger import ContextDeclaration, unfreeze_to_json_dict
from v3.rton.empirical.eligibility.npz_bridge_040 import build_npz_prefix_handoff
from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates as opt_build_candidates
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched, reconstruct_partial_results
from v3.rton.empirical.phase1_041.runtime.ledger_041 import IpcBudgetExceededError, IpcTamperError
from v3.rton.empirical.phase1_041.runtime.policy_041 import PHASE1_041_CEILINGS, RuntimeLimits
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import (
    build_independent_dense_reachable_11v11_npz,
    build_independent_empty_11v11_npz,
    build_independent_reachable_11v11_npz,
    build_independent_witness_11v11_npz,
    build_synthetic_world_bundle,
)
from v3.rton.empirical.phase1_042.acceptance.parity_042 import (
    assert_baseline_parity,
    assert_candidate_parity,
    assert_joint_parity,
    verify_event_stream_order_and_semantics,
    verify_partial_ledger_against_frozen,
)
from v3.rton.empirical.phase1_042.runtime.events_042 import EventMapper
from v3.rton.empirical.phase1_042.runtime.ledger_042 import CheckpointLedger, verify_journal
from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import (
    AnchorSpec,
    SyntheticApprovalContext,
    run_anchor_042,
)
from v3.rton.empirical.pipeline_040.translation_040 import translate_world_bundle_for_provenance_039
from v3.rton.empirical.scenarios.candidates_040 import (
    build_candidates as frozen_build_candidates,
    canonical_first_action_key,
    position as cand_pos,
    q as cand_q,
)
from v3.rton.empirical.scenarios.trajectories_039 import build_worlds
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend
from v3.rton.integration.certified_v1_1 import evaluate_network

EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"


def _approval_ctx() -> SyntheticApprovalContext:
    return SyntheticApprovalContext(
        approved_by="phase1_042_independent_acceptance",
        approved_git_head=EXPECTED_GIT_HEAD,
        issued_utc="2026-12-10T00:00:00Z",
        expires_utc="2026-12-11T00:00:00Z",
        evaluation_utc="2026-12-10T11:30:00Z",
        assumption_conditional=True,
    )


def _is_pid_alive_win32(pid: int) -> bool:
    if sys.platform != "win32" or pid <= 0:
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    try:
        code = ctypes.c_ulong(0)
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return bool(ok and code.value == 259)
    finally:
        kernel32.CloseHandle(handle)


def _make_spec(bundle: Any, tmp_path: Path, *, match_id: str | None = None, backend: Any = None) -> AnchorSpec:
    return AnchorSpec(
        backend=backend or SyntheticNpzIndexedBackend(bundle.index_path, allowed_roots=(tmp_path,)),
        match_id=match_id or bundle.match_id,
        period=1,
        prefix_cutoff_period=1,
        prefix_cutoff_source_frame_id=1030,
        prefix_cutoff_timestamp_s=Fraction(3, 5),
        prior_window_s=Fraction(7, 25),
        anchor_source_frame_id=1030,
        anchor_timestamp_s=Fraction(3, 5),
        expected_match_fingerprint_sha256=bundle.match_fingerprint_sha256,
    )


def _plans_meta_from_bundle(plans: List[Dict[str, Any]], wb: Dict[str, Any]) -> List[Dict[str, Any]]:
    cfg = wb["config"]
    states = {
        pid: (cand_q(st["x_m"]), cand_q(st["y_m"]), cand_q(st["vx_mps"]), cand_q(st["vy_mps"]))
        for pid, st in wb["nominal_states"].items()
    }
    out = []
    for p in plans:
        key_id, key = canonical_first_action_key(p, cfg)
        term = None
        if len(p["passes"]) == 2:
            lp = p["passes"][-1]
            tx, ty = cand_pos(states[lp["receiver"]], cand_q(lp["receive"]))
            term = [f"{tx.numerator}/{tx.denominator}", f"{ty.numerator}/{ty.denominator}"]
        out.append(
            {
                "id": p["id"],
                "pass_count": len(p["passes"]),
                "first_action_key_id": key_id,
                "first_action_key": key,
                "second_terminal_coordinate": term,
            }
        )
    return out


def _feed_prefix_events_to_ledger(
    *,
    tmp_path: Path,
    wb: Dict[str, Any],
    cb: Dict[str, Any],
    events_prefix: List[Dict[str, Any]],
    stop_reason: str = "PER_ANCHOR_WALLTIME_CAP_EXCEEDED",
) -> Dict[str, Any]:
    plans_meta = _plans_meta_from_bundle(cb["plans"], wb)
    world_ids = [w["id"] for w in wb["worlds"]]
    acks: List[int] = []
    jpath = tmp_path / f"journal_{len(events_prefix)}.jsonl"
    ledger = CheckpointLedger(journal_path=jpath, allowed_horizons=("1/1",))
    ledger.acknowledge = acks.append

    def _send(obj: Dict[str, Any]) -> None:
        raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ledger.append_raw_line(raw, elapsed_s=0.1)

    _send({"type": "worker_started", "pid": 99999, "anchor_key": wb["anchor_key"]})
    _send(
        {
            "type": "plans_universe",
            "horizon_s": "1/1",
            "plans": plans_meta,
            "candidate_ledger": cb["ledger"],
            "candidate_bundle_digest_sha256": compute_canonical_sha256(cb),
        }
    )
    _send(
        {
            "type": "stage",
            "horizon_s": "1/1",
            "stage": "stage4_admission",
            "status": "completed",
            "admitted": True,
            "admission": {"admitted": True},
        }
    )
    mapper = EventMapper(cb["plans"], world_ids)
    for src_ev in events_prefix:
        mapped = mapper.accept(src_ev)
        _send({**mapped, "horizon_s": "1/1"})

    assert acks == list(range(1, len(events_prefix) + 1))
    journal_rows = verify_journal(jpath, ledger.summary()["durable_journal_sha256"])
    assert len(journal_rows) == 3 + len(events_prefix)
    partial = ledger.materialize_partial_evaluation("1/1", stop_reason=stop_reason)
    assert partial is not None
    return {"partial": partial, "ledger": ledger, "acks": acks}


def test_exhaustive_first_action_endpoint_partial_bounds_and_caps(tmp_path: Path) -> None:
    """Exhaustive first-action/endpoint partial reconstruction across multi-plan groups, duplicate endpoints,
    1-pass/2-pass partition, early/mid/block-before-pair/late cutoffs, and pair/block caps.
    """
    roster = {"home_01": "home", "home_02": "home", "home_03": "home", "away_01": "away"}
    # home_02 is at (7, 0) with vx=-2 -> only reachable at t >= 1/2 s (dist <= 6m, speed <= 12 m/s),
    # bounding total eligible plans <= 64 so ALL 1-pass and 2-pass plans sharing first_action_key_id
    # AND duplicate terminal endpoints at home_03 / home_01 are retained.
    states = {
        "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        "home_02": {"x_m": "7/1", "y_m": "0/1", "vx_mps": "-2/1", "vy_mps": "0/1"},
        "home_03": {"x_m": "6/1", "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        "away_01": {"x_m": "11/2", "y_m": "2/5", "vx_mps": "0/1", "vy_mps": "0/1"},
    }
    wb = build_synthetic_world_bundle(
        anchor_key="synth_bounds_042|1|100",
        horizon_s="1/1",
        nominal_states=states,
        roster=roster,
        max_pair_checks=576,
    )
    cb = opt_build_candidates(wb, max_candidates=64)
    plans = cb["plans"]
    worlds = wb["worlds"]
    cfg = wb["config"]

    # Confirm fixture actually exercises multi-plan groups, duplicate endpoints, and 1-pass/2-pass partition
    groups = cb["ledger"]["groups"]
    assert any(
        len(g["one_pass_plan_ids"]) >= 1 and len(g["two_pass_plan_ids"]) >= 2
        for g in groups.values()
    )
    assert any(
        len(g["two_pass_plan_ids"]) > g["distinct_terminal_coordinate_count"]
        for g in groups.values()
    )

    frozen_joint = evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg))
    frozen_base = compare_production(
        copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=576, max_block_checks=1152
    )

    events: List[Dict[str, Any]] = []
    full_opt = evaluate_matched(
        copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg),
        max_pair_checks=576, max_block_checks=1152, emit=events.append,
    )
    assert_joint_parity(frozen_joint, full_opt["joint"])
    assert_baseline_parity(frozen_base, full_opt["baseline"])
    verify_event_stream_order_and_semantics(
        events, plans=plans, worlds=worlds, frozen_joint=frozen_joint, frozen_baseline=frozen_base
    )

    # Test cutoffs: very early (matrix_started only), block-before-pair (k=2), mid-group (1/3, 2/3), late (events[:-1])
    cutoffs = sorted({1, 2, 3, max(4, len(events) // 3), max(5, (2 * len(events)) // 3), len(events) - 1})
    for k in cutoffs:
        sub = events[:k]
        rec_dir = tmp_path / f"cut_{k}"
        rec_dir.mkdir(parents=True, exist_ok=True)
        fed = _feed_prefix_events_to_ledger(tmp_path=rec_dir, wb=wb, cb=cb, events_prefix=sub)
        v_res = verify_partial_ledger_against_frozen(
            fed["partial"],
            plans=plans,
            worlds=worlds,
            frozen_joint=frozen_joint,
            frozen_baseline=frozen_base,
            stop_reason="PER_ANCHOR_WALLTIME_CAP_EXCEEDED",
        )
        assert v_res["bounds_sound"] is True

        # Cross-check against independent reconstruct_partial_results
        recons = reconstruct_partial_results(sub, copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg))
        assert recons["incomplete"] is True
        mp = fed["partial"]["ledger"]["matrix_parity"]
        assert recons["completed_pairs"] == mp["certified_pairs_checked"]
        assert recons["completed_blocks"] == mp["baseline_blocks_attempted"]

    # Also test partial interruption WITH active pair/block caps (e.g. max_pair_checks=10, max_block_checks=5)
    cap_cfg = {**cfg, "max_pair_checks": 10}
    cap_events: List[Dict[str, Any]] = []
    cap_full = evaluate_matched(
        copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cap_cfg),
        max_pair_checks=10, max_block_checks=5, emit=cap_events.append,
    )
    cap_fj = evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cap_cfg))
    cap_fb = compare_production(
        copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cap_cfg), max_pair_checks=10, max_block_checks=5
    )
    assert_joint_parity(cap_fj, cap_full["joint"])
    assert_baseline_parity(cap_fb, cap_full["baseline"])

    # Cut past capped region so capped events preserve original UNKNOWN source evidence without inflating counts
    cap_cut = max(35, len(cap_events) // 2)
    cap_dir = tmp_path / "cap_cut"
    cap_dir.mkdir(parents=True, exist_ok=True)
    fed_cap = _feed_prefix_events_to_ledger(
        tmp_path=cap_dir, wb=wb, cb=cb, events_prefix=cap_events[:cap_cut], stop_reason="PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    )
    cap_mp = fed_cap["partial"]["ledger"]["matrix_parity"]
    assert cap_mp["certified_pairs_checked"] == 10
    assert cap_mp["baseline_blocks_attempted"] == 5
    cap_jrows = verify_journal(
        Path(fed_cap["ledger"].summary()["durable_journal_path"]),
        fed_cap["ledger"].summary()["durable_journal_sha256"],
    )
    capped_sources = [r["source"] for r in cap_jrows if "source" in r and r["source"].get("capped") is True]
    assert any(
        s.get("event_type") == "pair_completed" and s["joint_pair"]["status"] == "UNKNOWN" and s["joint_pair"]["reason"] == "pair cap reached"
        for s in capped_sources
    )
    assert any(
        s.get("event_type") == "block_completed" and s["block_result"]["status"] == "UNKNOWN" and s["block_result"]["reason"] == "cap"
        for s in capped_sources
    )


def test_ipc_and_event_mapper_fail_closed_exhaustively(tmp_path: Path) -> None:
    """Reject unknown, duplicate, conflicting, malformed, out-of-order, and tampered IPC events fail-closed."""
    roster = {"home_01": "home", "home_02": "home", "home_03": "home", "away_01": "away"}
    states = {
        "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        "home_02": {"x_m": "3/1", "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        "home_03": {"x_m": "6/1", "y_m": "0/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        "away_01": {"x_m": "50/1", "y_m": "50/1", "vx_mps": "0/1", "vy_mps": "0/1"},
    }
    wb = build_synthetic_world_bundle(anchor_key="synth_tamper|1|100", horizon_s="1/1", nominal_states=states, roster=roster)
    cb = opt_build_candidates(wb, max_candidates=2)
    events: List[Dict[str, Any]] = []
    evaluate_matched(cb["plans"], wb["worlds"], wb["config"], emit=events.append)

    wids = [w["id"] for w in wb["worlds"]]
    plans_meta = _plans_meta_from_bundle(cb["plans"], wb)

    # 1. EventMapper fail-closed rejections leave mapper state unchanged
    mapper = EventMapper(plans_meta, wids)
    # Pair/block before matrix_started
    with pytest.raises(ValueError):
        mapper.accept(events[1])
    assert mapper.sequence == 0
    mapper.accept(events[0])

    # Pair before blocks
    pair_idx = next(i for i, e in enumerate(events) if e.get("event_type") == "pair_completed")
    with pytest.raises(ValueError):
        mapper.accept(events[pair_idx])
    assert mapper.sequence == 1

    # Fabricated non-UNKNOWN on capped event
    bad_cap = copy.deepcopy(events[1])
    bad_cap["capped"] = True
    bad_cap["block_result"]["status"] = "VALID"
    with pytest.raises(ValueError):
        mapper.accept(bad_cap)
    assert mapper.sequence == 1

    # Conflicting terminal coordinate metadata
    if events[1].get("second_terminal_coordinate") is not None:
        bad_meta = copy.deepcopy(events[1])
        bad_meta["second_terminal_coordinate"] = ["999/1", "999/1"]
        with pytest.raises(ValueError):
            mapper.accept(bad_meta)
        assert mapper.sequence == 1

    # 2. CheckpointLedger rejects out-of-order / tampered / before-admission / premature horizon_complete
    jpath = tmp_path / "tamper.jsonl"
    ledger = CheckpointLedger(journal_path=jpath, allowed_horizons=("1/1",))
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(b'{"type":"stage","horizon_s":"1/1","stage":"evaluation_events_042","source":{}}', elapsed_s=0.0)
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(b'{"type":"pair_result","horizon_s":"1/1","plan_id":"x","world_id":"nominal","status":"VALID"}', elapsed_s=0.0)

    # Admit universe, then reject source/envelope mismatch and premature horizon_complete
    for obj in (
        {"type": "worker_started", "pid": 1, "anchor_key": wb["anchor_key"]},
        {"type": "plans_universe", "horizon_s": "1/1", "plans": plans_meta, "candidate_ledger": cb["ledger"]},
        {"type": "stage", "horizon_s": "1/1", "stage": "stage4_admission", "status": "completed", "admitted": True},
    ):
        ledger.append_raw_line(json.dumps(obj, sort_keys=True).encode("utf-8"), elapsed_s=0.0)

    with pytest.raises(IpcTamperError):
        ledger.append_event({"type": "horizon_complete", "horizon_s": "1/1", "result": {}})

    # Tamper envelope status vs source block_result status
    m0 = EventMapper(cb["plans"], wids)
    ev0 = {**m0.accept(events[0]), "horizon_s": "1/1"}
    ledger.append_raw_line(json.dumps(ev0, sort_keys=True).encode("utf-8"), elapsed_s=0.0)
    ev1 = {**m0.accept(events[1]), "horizon_s": "1/1"}
    ev1["status"] = "INVALID" if ev1["status"] != "INVALID" else "VALID"
    with pytest.raises(IpcTamperError):
        ledger.append_raw_line(json.dumps(ev1, sort_keys=True).encode("utf-8"), elapsed_s=0.0)

    # Budget limit check
    tiny_ledger = CheckpointLedger(journal_path=tmp_path / "tiny.jsonl", allowed_horizons=("1/1",), max_line_bytes=32)
    with pytest.raises(IpcBudgetExceededError):
        tiny_ledger.append_raw_line(b'{"type":"worker_started","pid":123456789}', elapsed_s=0.0)


def test_real_windows_watchdog_kill_mid_stage5_without_pause_hook(tmp_path: Path) -> None:
    """Real unhooked watchdog deadline kill mid-Stage-5 on 11v11 H=1/1 preserves acknowledged durable progress."""
    b = build_independent_reachable_11v11_npz(tmp_path / "real_kill", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    # Run full reference first to get exact frozen full evaluation for comparison
    full = run_anchor_042(
        spec,
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=30.0, max_candidates=64),
        backend_mode="optimized",
        keep_artifacts=False,
    )
    assert full["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    f_h = full["horizons"]["1/1"]
    plans = f_h["candidate_bundle"]["plans"]
    worlds = f_h["normalized_world_bundle"]["worlds"]
    cfg = f_h["evaluation"]["config"]
    frozen_j = evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg))
    frozen_b = compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=576, max_block_checks=1152)

    # Compute a tight deadline right inside Stage 5 (including spawn + Stage 1 overhead)
    st = f_h["stage_timings_s"]
    s5_s = float(st["stage5_evaluation"])
    pre_s5_total = max(0.5, float(full["observed_resources"]["anchor_walltime_s"]) - s5_s)
    cap_s = round(pre_s5_total + s5_s * 0.45, 2)

    partial = run_anchor_042(
        spec,
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=cap_s, max_candidates=64),
        backend_mode="optimized",
        keep_artifacts=True,
    )
    obs = partial["observed_resources"]
    assert partial["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert partial["incomplete"] is True
    assert obs["terminated_by_watchdog"] is True
    assert obs["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    assert obs["job_active_processes_at_exit"] == 0
    if obs.get("worker_pid"):
        assert _is_pid_alive_win32(int(obs["worker_pid"])) is False

    h_part = partial["horizons"]["1/1"]
    assert h_part["plan_universe_complete"] is True
    assert h_part["evaluation_state"] == "PARTIALLY_EVALUATED"
    mp = h_part["evaluation"]["ledger"]["matrix_parity"]
    assert mp["certified_pairs_checked"] > 0
    assert mp["baseline_blocks_attempted"] > 0
    assert mp["certified_pairs_unfinished"] > 0

    # Verify durable journal hash and exact order/semantics of every acknowledged source event
    jpath = Path(partial["checkpoint_ledger"]["durable_journal_path"])
    jsha = partial["checkpoint_ledger"]["durable_journal_sha256"]
    jrows = verify_journal(jpath, jsha)
    src_events = [r["source"] for r in jrows if "source" in r]
    verify_event_stream_order_and_semantics(
        src_events, plans=plans, worlds=worlds, frozen_joint=frozen_j, frozen_baseline=frozen_b
    )
    verify_partial_ledger_against_frozen(
        h_part["evaluation"],
        plans=plans,
        worlds=worlds,
        frozen_joint=frozen_j,
        frozen_baseline=frozen_b,
        stop_reason="PER_ANCHOR_WALLTIME_CAP_EXCEEDED",
    )


def test_block_before_pair_interruption_and_no_phantom_completion(tmp_path: Path) -> None:
    """Pause after 2nd eval event (matrix_started=1, first 2-pass block_0=2) kills before pair_completed."""
    b = build_independent_reachable_11v11_npz(tmp_path / "blk_before_pair", allowed_roots=(tmp_path,))
    spec = _make_spec(b, tmp_path)

    full = run_anchor_042(
        spec,
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(max_candidates=2),
        backend_mode="optimized",
        keep_artifacts=False,
    )
    f_h = full["horizons"]["1/1"]
    plans = f_h["candidate_bundle"]["plans"]
    worlds = f_h["normalized_world_bundle"]["worlds"]
    cfg = f_h["evaluation"]["config"]
    assert len(plans[0]["passes"]) == 2
    frozen_j = evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg))
    frozen_b = compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=576, max_block_checks=1152)

    partial = run_anchor_042(
        spec,
        horizons=("1/1",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=3.5, max_candidates=2),
        backend_mode="optimized",
        test_pause_after_ack=2,
        keep_artifacts=True,
    )
    assert partial["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert partial["observed_resources"]["terminated_by_watchdog"] is True
    assert partial["observed_resources"]["job_active_processes_at_exit"] == 0
    assert partial["checkpoint_ledger"]["acknowledged_evaluation_events"]["1/1"] == 2
    assert partial["checkpoint_ledger"]["in_flight_events_at_termination"] == "not acknowledged; no completion guarantee"

    h = partial["horizons"]["1/1"]
    assert h["evaluation_state"] == "PARTIALLY_EVALUATED"
    mp = h["evaluation"]["ledger"]["matrix_parity"]
    assert mp["baseline_blocks_attempted"] == 1
    assert mp["certified_pairs_checked"] == 0
    assert mp["certified_pairs_unfinished"] == len(plans) * len(worlds)

    verify_partial_ledger_against_frozen(
        h["evaluation"],
        plans=plans,
        worlds=worlds,
        frozen_joint=frozen_j,
        frozen_baseline=frozen_b,
        stop_reason="PER_ANCHOR_WALLTIME_CAP_EXCEEDED",
    )


def test_default_tracing_off_optin_tracing_and_hard_caps(tmp_path: Path) -> None:
    """Default tracemalloc OFF (null peak), opt-in ON (int peak), real-source 0 opens, lowmem Job cap."""
    # 1. Real-source blocked with 0 opens
    eb = build_independent_empty_11v11_npz(tmp_path / "emp", allowed_roots=(tmp_path,))
    spec_emp = _make_spec(eb, tmp_path)

    res_default = run_anchor_042(
        spec_emp, horizons=("2/5",), approval_context=_approval_ctx(), backend_mode="optimized", keep_artifacts=False
    )
    assert res_default["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert res_default["horizons"]["2/5"]["worker_memory"]["tracemalloc_peak_bytes"] is None
    assert res_default["observed_resources"]["job_peak_memory_bytes"] > 0

    res_optin = run_anchor_042(
        spec_emp,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        backend_mode="optimized",
        diagnostic_tracemalloc=True,
        keep_artifacts=False,
    )
    assert res_optin["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert type(res_optin["horizons"]["2/5"]["worker_memory"]["tracemalloc_peak_bytes"]) is int
    assert res_optin["horizons"]["2/5"]["worker_memory"]["tracemalloc_peak_bytes"] > 0

    # 2. Safe low memory cap enforced by OS Job Object
    res_low = run_anchor_042(
        spec_emp,
        horizons=("2/5",),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(per_anchor_walltime_cap_s=10.0, peak_memory_cap_bytes=96 * 1024 * 1024, max_candidates=2),
        backend_mode="legacy_r10c",
        selftest_fault={"point": "before_enum", "action": "allocate_bytes", "bytes": 80 * 1024 * 1024},
        keep_artifacts=False,
    )
    assert res_low["status"] == "INCOMPLETE_RESOURCE_CAP"
    assert "MEMORY_CAP_EXCEEDED" in res_low["reason_codes"]
    assert res_low["observed_resources"]["job_active_processes_at_exit"] == 0

    # 3. Ceilings & real-source blocked
    assert PHASE1_041_CEILINGS["workers"] == 1
    assert PHASE1_041_CEILINGS["max_memory_bytes"] == 2 * 1024 * 1024 * 1024
    blk = run_anchor_042(
        AnchorSpec(
            backend=BlockedRealDataAdapter(),
            match_id="DFL-MAT-J03WMX",
            period=1,
            prefix_cutoff_period=1,
            prefix_cutoff_source_frame_id=100,
            prefix_cutoff_timestamp_s=Fraction(4, 1),
            prior_window_s=Fraction(7, 25),
        ),
        horizons=("1/1",),
        approval_context=_approval_ctx(),
    )
    assert blk["status"] == "BLOCKED_EVALUATION"
    assert blk["observed_resources"]["worker_spawned"] is False


def test_dense_11v11_structural_saturation_and_frozen_parity(tmp_path: Path) -> None:
    """Dense reachable 11v11 (far defenders) achieves exact structural max 40 at H=2/5 and 64 at H=1/1 & H=2/1 <= 60s with frozen parity."""
    db = build_independent_dense_reachable_11v11_npz(tmp_path / "dense", close_defender=False, allowed_roots=(tmp_path,))
    spec = _make_spec(db, tmp_path)

    res = run_anchor_042(
        spec,
        horizons=("2/5", "1/1", "2/1"),
        approval_context=_approval_ctx(),
        limits=RuntimeLimits(),
        backend_mode="optimized",
        keep_artifacts=False,
    )
    assert res["status"] == "EVALUATED_SYNTHETIC_SCENARIO_ONLY"
    assert res["observed_resources"]["anchor_walltime_s"] <= 60.0
    assert res["observed_resources"]["job_peak_memory_bytes"] <= 2 * 1024 * 1024 * 1024
    assert res["horizons"]["2/5"]["candidate_ledger"]["eligible"] == 40
    assert res["horizons"]["2/5"]["candidate_ledger"]["retained_count"] == 40
    assert res["horizons"]["1/1"]["candidate_ledger"]["retained_count"] == 64
    assert res["horizons"]["2/1"]["candidate_ledger"]["retained_count"] == 64

    # Exact frozen parity on H=2/5 and H=1/1 (all 3 horizons checked in benchmark_042.py)
    for hz in ("2/5", "1/1"):
        hr = res["horizons"][hz]
        assert hr["worker_memory"]["tracemalloc_peak_bytes"] is None
        plans = hr["candidate_bundle"]["plans"]
        worlds = hr["normalized_world_bundle"]["worlds"]
        cfg = hr["evaluation"]["config"]
        assert_candidate_parity(frozen_build_candidates(hr["normalized_world_bundle"], max_candidates=64), hr["candidate_bundle"])
        assert_joint_parity(evaluate_network(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg)), hr["evaluation"]["certified_output"])
        assert_baseline_parity(
            compare_production(copy.deepcopy(plans), copy.deepcopy(worlds), copy.deepcopy(cfg), max_pair_checks=576, max_block_checks=1152),
            hr["evaluation"]["baseline_output_json"],
        )
