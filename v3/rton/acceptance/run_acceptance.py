"""CLI runner for RTON-toy.1 acceptance gates and preservation checks.

Default / --oracle-only mode never imports evolving sibling candidate modules.
Use --candidate-parity only after all concurrent writers complete.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from typing import Any

from v3.rton.acceptance.harness import (
    load_candidate_callables,
    run_candidate_parity_gate,
    run_oracle_validity_gate,
)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def check_preservation(
    baseline_path: str = "v3/rton/acceptance/preflight_baseline_hashes.json",
) -> dict[str, Any]:
    """Verify current frozen oracle & protected tracked/legacy hashes against preflight baseline."""
    with open(baseline_path, "r", encoding="utf-8") as f:
        baseline = json.load(f)

    oracle_drift: list[dict[str, str]] = []
    for path, meta in sorted(baseline["oracle_hashes"].items()):
        if not os.path.isfile(path):
            oracle_drift.append({"path": path, "issue": "missing"})
            continue
        actual = _sha256_file(path)
        if actual != meta["sha256"]:
            oracle_drift.append({"path": path, "expected": meta["sha256"], "actual": actual})

    protected_drift: list[dict[str, str]] = []
    protected_missing: list[str] = []
    for path, meta in sorted(baseline["protected_hashes"].items()):
        if not os.path.isfile(path):
            protected_missing.append(path)
            continue
        actual = _sha256_file(path)
        if actual != meta["sha256"]:
            protected_drift.append({"path": path, "expected": meta["sha256"], "actual": actual})

    ok = not oracle_drift and not protected_drift and not protected_missing
    return {
        "gate": "PRESERVATION_GATE",
        "status": "PASS" if ok else "FAIL",
        "oracle_checked": len(baseline["oracle_hashes"]),
        "oracle_drift": oracle_drift,
        "protected_checked": len(baseline["protected_hashes"]),
        "protected_drift": protected_drift,
        "protected_missing": protected_missing,
    }


def run_quality_adapter_gate(
    kinematics_module: Any,
    evaluate_execution_fn: Any,
    *,
    flight_check: Any = None,
    control_check: Any = None,
) -> dict[str, Any]:
    """Verify quality diagnostics act strictly as prefix-only boolean gate (no float->Fraction promotion)."""
    required = ("assess_toy_world_flags", "evaluate_player_prefix")
    if not all(hasattr(kinematics_module, attr) for attr in required):
        return {
            "gate": "QUALITY_ADAPTER_GATE",
            "status": "SCHEMA_MISMATCH",
            "detail": f"kinematics module missing expected attributes {required}",
        }

    roster = {"a1": "A", "a2": "A", "b1": "B"}
    clean_samples = {
        "a1": [{"t": 0.0, "x": 0.0, "y": 0.0}, {"t": 0.5, "x": 0.0, "y": 0.0}, {"t": 1.0, "x": 0.0, "y": 0.0}],
        "a2": [{"t": 0.0, "x": 10.0, "y": 0.0}, {"t": 0.5, "x": 10.0, "y": 0.0}, {"t": 1.0, "x": 10.0, "y": 0.0}],
        "b1": [{"t": 0.0, "x": 50.0, "y": 50.0}, {"t": 0.5, "x": 50.0, "y": 50.0}, {"t": 1.0, "x": 50.0, "y": 50.0}],
    }
    spiked_future = {
        **clean_samples,
        "b1": [*clean_samples["b1"], {"t": 1.5, "x": 5000.0, "y": 50.0}],
    }
    try:
        f_clean = kinematics_module.assess_toy_world_flags(
            clean_samples, roster=roster, world_id="w_q", evaluation_frame_index=2
        )
        f_future = kinematics_module.assess_toy_world_flags(
            spiked_future, roster=roster, world_id="w_q", evaluation_frame_index=2
        )
        f_at_spike = kinematics_module.assess_toy_world_flags(
            spiked_future, roster=roster, world_id="w_q", evaluation_frame_index=3
        )
        f_missing_opp = kinematics_module.assess_toy_world_flags(
            {"a1": clean_samples["a1"], "a2": clean_samples["a2"]},
            roster=roster,
            world_id="w_q_miss",
            evaluation_frame_index=2,
        )
    except Exception as exc:
        return {"gate": "QUALITY_ADAPTER_GATE", "status": "SCHEMA_MISMATCH", "detail": str(exc)}

    if (f_clean.get("complete"), f_clean.get("quality_ok")) != (f_future.get("complete"), f_future.get("quality_ok")):
        return {
            "gate": "QUALITY_ADAPTER_GATE",
            "status": "FAIL",
            "detail": f"lookahead violation: clean={f_clean} vs future_spike={f_future}",
        }
    if f_at_spike.get("quality_ok") is not False or f_missing_opp.get("complete") is not False:
        return {
            "gate": "QUALITY_ADAPTER_GATE",
            "status": "FAIL",
            "detail": f"expected spike->quality_ok=False and missing->complete=False, got {f_at_spike}, {f_missing_opp}",
        }
    if "player_paths" in f_clean:
        return {
            "gate": "QUALITY_ADAPTER_GATE",
            "status": "FAIL",
            "detail": "quality adapter must not emit float-derived player_paths",
        }

    # Verify boolean flags wire cleanly into exact engine (yielding UNKNOWN when quality_ok=False)
    cfg = {
        "horizon": 4,
        "roster": roster,
        "contact_radius": 1,
        "capture_speed_limit": 15,
        "min_dwell": "1/2",
        "max_pair_checks": 10,
    }
    plan = {
        "id": "q_adapter_plan",
        "initial_holder": "a1",
        "ball_path": [[0, 0, 0], [1, 0, 0], [2, 10, 0], [4, 10, 0]],
        "passes": [{"passer": "a1", "receiver": "a2", "release": 1, "receive": 2}],
    }
    exact_paths = {
        "a1": [[0, 0, 0], [4, 0, 0]],
        "a2": [[0, 10, 0], [4, 10, 0]],
        "b1": [[0, 50, 50], [4, 50, 50]],
    }
    w_blocked_q = {
        "id": "w_q_spike",
        "complete": bool(f_at_spike["complete"]),
        "quality_ok": bool(f_at_spike["quality_ok"]),
        "player_paths": exact_paths,
    }
    res_q = evaluate_execution_fn(plan, w_blocked_q, cfg, flight_check=flight_check, control_check=control_check)
    if res_q.get("status") != "UNKNOWN":
        return {
            "gate": "QUALITY_ADAPTER_GATE",
            "status": "FAIL",
            "detail": f"quality_ok=False world returned {res_q.get('status')!r}, expected 'UNKNOWN'",
        }
    return {
        "gate": "QUALITY_ADAPTER_GATE",
        "status": "PASS",
        "checks": [
            "prefix_causality_no_lookahead",
            "no_float_to_fraction_player_paths",
            "missing_opponent_not_dropped",
            "spike_sets_quality_ok_false_yielding_UNKNOWN",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RTON-toy.1 independent acceptance runner")
    parser.add_argument("--oracle-only", action="store_true", help="Run Gate A (frozen oracle) only")
    parser.add_argument(
        "--candidate-parity",
        action="store_true",
        help="Run Gate B (candidate parity against oracle) after writers finish",
    )
    parser.add_argument(
        "--check-preservation",
        action="store_true",
        help="Verify frozen oracle & protected files against preflight baseline manifest",
    )
    parser.add_argument("--physics-module", default="v3.rton.physics.primitives")
    parser.add_argument("--engine-module", default="v3.rton.engine.sequence")
    parser.add_argument("--kinematics-module", default="v3.rton.kinematics.quality")
    args = parser.parse_args(argv)

    reports: list[dict[str, Any]] = []
    if args.oracle_only or (not args.candidate_parity and not args.check_preservation):
        reports.append(run_oracle_validity_gate())
    if args.check_preservation:
        reports.append(check_preservation())
    if args.candidate_parity:
        c = load_candidate_callables(
            physics_module=args.physics_module,
            engine_module=args.engine_module,
            kinematics_module=args.kinematics_module,
        )
        reports.append(
            run_candidate_parity_gate(
                flight_check=c["flight_check"],
                control_check=c["control_check"],
                evaluate_execution=c["evaluate_execution"],
                evaluate_network=c["evaluate_network"],
            )
        )
        reports.append(
            run_quality_adapter_gate(
                c["kinematics"],
                c["evaluate_execution"],
                flight_check=c["flight_check"],
                control_check=c["control_check"],
            )
        )

    print(json.dumps({"reports": reports}, indent=2))
    failed = any(r.get("status") != "PASS" for r in reports)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
