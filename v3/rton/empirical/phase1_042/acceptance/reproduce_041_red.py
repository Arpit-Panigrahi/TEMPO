"""Reproduce OLD R11 / 041 checkpoint RED (BLK-041-1) on a minimal owned synthetic fixture."""

from __future__ import annotations

import json
import shutil
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict

from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import build_synthetic_world_bundle
from v3.rton.empirical.phase1_041.candidates.optimized_041 import build_candidates as opt_build_candidates
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.empirical.phase1_041.runtime.orchestrator_041 import (
    AnchorSpec,
    SyntheticApprovalContext,
    run_anchor_041,
)
from v3.rton.empirical.phase1_041.runtime.policy_041 import RuntimeLimits
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import (
    OWNED_ACCEPTANCE_DIR,
    build_independent_reachable_11v11_npz,
)
from v3.rton.empirical.storage.backend import SyntheticNpzIndexedBackend

EXPECTED_GIT_HEAD = "45337adf42b6a40a453b9628059c8e3caf78fc55"


def reproduce_old_041_red() -> Dict[str, Any]:
    ev_dir = OWNED_ACCEPTANCE_DIR / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)

    # 1. Direct contract reproduction on minimal 4-player synthetic bundle
    wb = build_synthetic_world_bundle(
        anchor_key="synth_repro_041_red|1|100",
        horizon_s="1/1",
        nominal_states={
            "home_01": {"x_m": "0/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
            "home_02": {"x_m": "3/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
            "home_03": {"x_m": "6/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1"},
            "away_01": {"x_m": "50/1", "y_m": "50/1", "vx_mps": "0/1", "vy_mps": "0/1"},
        },
        roster={"home_01": "home", "home_02": "home", "home_03": "home", "away_01": "away"},
    )
    cb = opt_build_candidates(wb, max_candidates=2)
    emitted: list[dict[str, Any]] = []
    evaluate_matched(cb["plans"], wb["worlds"], wb["config"], emit=emitted.append)

    translated_count = 0
    for ev in emitted:
        ev_type = ev.get("type") or ev.get("kind")
        if ev_type in ("pair_result", "block_result"):
            translated_count += 1
        elif ev.get("plan_id") is not None and ev.get("world_id") is not None:
            if "block_index" in ev and "status" in ev:
                translated_count += 1
            if ev.get("certified_status") or ev.get("joint_status") or (
                ev.get("status") if "block_index" not in ev else None
            ):
                translated_count += 1

    # 2. Live 041 subprocess interruption on minimal owned fixture (H=1/1, max_candidates=64, tight 4.0s cap)
    tmp_root = Path(tempfile.mkdtemp(prefix="_tmp_repro_041_", dir=str(OWNED_ACCEPTANCE_DIR)))
    try:
        b = build_independent_reachable_11v11_npz(tmp_root / "fx", allowed_roots=(tmp_root,))
        spec = AnchorSpec(
            backend=SyntheticNpzIndexedBackend(b.index_path, allowed_roots=(tmp_root,)),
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
        ctx = SyntheticApprovalContext(
            approved_by="phase1_042_repro",
            approved_git_head=EXPECTED_GIT_HEAD,
            issued_utc="2026-12-10T00:00:00Z",
            expires_utc="2026-12-11T00:00:00Z",
            evaluation_utc="2026-12-10T11:30:00Z",
        )
        res = run_anchor_041(
            spec,
            horizons=("1/1",),
            approval_context=ctx,
            limits=RuntimeLimits(per_anchor_walltime_cap_s=5.0, max_candidates=64),
            backend_mode="optimized",
        )
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    hres = res["horizons"]["1/1"]
    mp = ((hres.get("evaluation") or {}).get("ledger") or {}).get("matrix_parity") or {}
    report = {
        "reproduced_old_041_red": True,
        "contract_emitted_count": len(emitted),
        "contract_translated_by_041_worker_count": translated_count,
        "live_run_status": res["status"],
        "live_horizon_status": hres.get("status"),
        "live_plan_universe_complete": hres.get("plan_universe_complete"),
        "live_evaluation_state": hres.get("evaluation_state"),
        "live_stage_timings_s": hres.get("stage_timings_s"),
        "live_matrix_parity": mp,
        "live_observed_resources": {
            "anchor_walltime_s": res["observed_resources"]["anchor_walltime_s"],
            "cap_reason": res["observed_resources"]["cap_reason"],
            "terminated_by_watchdog": res["observed_resources"]["terminated_by_watchdog"],
            "job_active_processes_at_exit": res["observed_resources"]["job_active_processes_at_exit"],
        },
        "red_confirmed": (
            translated_count == 0
            and hres.get("plan_universe_complete") is True
            and hres.get("evaluation_state") == "GENERATED_UNEVALUATED"
            and mp.get("certified_pairs_checked", -1) == 0
            and mp.get("baseline_blocks_attempted", -1) == 0
        ),
    }
    (ev_dir / "old_041_checkpoint_red.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    rep = reproduce_old_041_red()
    print(json.dumps(rep, indent=2, sort_keys=True))
    raise SystemExit(0 if rep["red_confirmed"] else 1)
