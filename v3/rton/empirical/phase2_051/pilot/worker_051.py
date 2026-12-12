"""051 worker actions for selection, joint/relaxed evaluation, and posthoc."""
import sys
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from time import monotonic, process_time, time

from ...phase1_041.runtime._worker_041 import _build_plans_metadata
from ...phase1_043.runtime.batch_043 import BatchEmitter
from ...phase2_050.pilot.forecast_050 import distribution, forecast_scores
from ...phase2_050.pilot.protocol_050 import (
    Anchor, Blocked, HZ, append_record, digest, read_seal, strict_json,
)
from ...phase2_050.pilot.worker_050 import artifact, event, stage, verified_forecasts
from .adapter_051 import Adapter, verify_receipt
from .approval_051 import exchange
from .selection_051 import freeze

ELIGIBILITY_EXCLUSIONS = {
    "ROSTER_NOT_11V11", "PREFIX_FRAME_COUNT", "ROSTER_INCOMPLETE_OR_UNSTABLE",
    "FRAME_CHRONOLOGY", "PREFIX_SPAN_OR_ANCHOR_MISMATCH", "KINEMATICS_QUALITY",
    "CV_PAIR", "ANCHOR_BALL_NOT_ACTIVE_GROUND", "HOLDER_AMBIGUOUS_CONTESTED",
    "HOLDER_NO_TRAILING_PROXIMITY",
}


def validate(adapter, prefix):
    checked = adapter.model.validate_prefix(prefix, adapter.binding)
    states, _, _ = adapter.model._states(prefix, Fraction(prefix["cutoff"]["t_s"]))
    return checked, states


def selection(request, adapter, out, checkpoint):
    def check(anchor, remaining):
        checkpoint()
        if remaining < 5 * 2**20:
            raise TimeoutError("SELECTION_LOGICAL_BYTE_CAP")
        prefix, receipt = adapter.prefix(anchor)
        verify_receipt(receipt, anchor)
        append_record(out / "prefix_receipts.jsonl", {"anchor": list_anchor(anchor), "receipt": receipt})
        try:
            validated, _ = validate(adapter, prefix)
        except ValueError as exc:
            reason = str(exc)
            if reason.split(":", 1)[0] not in ELIGIBILITY_EXCLUSIONS:
                raise
            return reason, receipt["logical_bytes"], None
        return "eligible", receipt["logical_bytes"], digest(validated.prefix_json.encode())

    receipts = out / "prefix_receipts.jsonl"
    receipts.touch(exist_ok=False)
    clocks = tuple(adapter.clocks(checkpoint))
    result = freeze(adapter.binding.match_id, clocks, check, deadline=request["deadline_monotonic"],
                    byte_limit=2**31, append=lambda row: append_record(out / "eligibility.jsonl", row))
    result.update(index_rows_checked=len(clocks), worker_cpu_s=process_time(), source=asdict(adapter.binding),
                  admission_sha256=request["admission_sha256"], exact_logical_payload_bytes=True,
                  prefix_receipts_sha256=digest(receipts.read_bytes()))
    return artifact(out / "selection.json", result)


def list_anchor(anchor):
    return [anchor.period, anchor.cutoff_us, anchor.source_frame_id]


def tactics(request, adapter, out, checkpoint):
    anchor = Anchor(*request["anchor"])
    prefix, receipt = adapter.prefix(anchor)
    receipt_sha = verify_receipt(receipt, anchor)
    checked, states = validate(adapter, prefix)
    prefix_sha = digest(checked.prefix_json.encode())
    if prefix_sha != request["prefix_sha256"]:
        raise Blocked("FROZEN_PREFIX_MISMATCH")
    from ...phase2_050.model.model_050 import fmt

    forecast = artifact(out / "forecast_states.json", {
        "states": {pid: list(map(fmt, state)) for pid, state in states.items()},
        "prefix_sha256": prefix_sha,
    })
    stage("stage1_prefix_bridge_and_eligibility", "completed", anchor_key=request["rank_sha256"],
          prefix_summary={"forecast": forecast}, logical_bytes_read=receipt["logical_bytes"],
          storage_io_stats={"receipt": receipt, "events_exposed": False, "future_frames_exposed": False})
    for horizon in HZ:
        checkpoint()
        evaluate_horizon(request, adapter.model, checked, prefix, receipt, receipt_sha,
                         horizon, out, checkpoint)


def evaluate_horizon(request, model, checked, prefix, receipt, receipt_sha, horizon, out, checkpoint):
    start = monotonic()
    stage("stage3_candidates", "started", horizon)
    bundle = model.build_bundle(checked, horizon, checkpoint=checkpoint)
    world, candidate = strict_json(bundle.world_json), strict_json(bundle.candidate_json)
    event("plans_universe", horizon_s=horizon,
          plans=_build_plans_metadata(candidate["plans"], world), candidate_ledger=candidate["ledger"],
          candidate_bundle_digest_sha256=digest(bundle.candidate_json.encode()))
    stage("stage3_candidates", "completed", horizon, elapsed_s=monotonic() - start)
    proposal = {
        "schema": "rton.empirical.pilot_proposal.v051", "run_id": request["run_id"],
        "admission_sha256": request["admission_sha256"], "selection_sha256": request["selection_sha256"],
        "rank_sha256": request["rank_sha256"], "anchor": request["anchor"],
        "prefix_sha256": request["prefix_sha256"], "prefix": prefix,
        "prefix_receipt": receipt, "prefix_receipt_sha256": receipt_sha,
        "horizon_s": horizon, "world_json": bundle.world_json, "candidate_json": bundle.candidate_json,
        "max_pair_checks": 576, "max_block_checks": 1152,
        "deadline_monotonic": request["deadline_monotonic"],
    }
    approval, approval_sha = exchange(request["exchange"], out, horizon, proposal, checkpoint)
    bindings = strict_json(approval)
    if (bindings["max_pair_checks"], bindings["max_block_checks"]) != (576, 1152):
        raise Blocked("APPROVAL_CAP_MISMATCH")
    now = int(time())
    if not bindings["issued_at"] <= now < bindings["expires_at"] <= now + 60:
        raise Blocked("APPROVAL_EXPIRY_OUTSIDE_ANCHOR")
    expected = model.approval_payload(bundle, issued_at=bindings["issued_at"],
                                      expires_at=bindings["expires_at"])
    if approval != expected:
        raise Blocked("APPROVAL_BINDING_MISMATCH")
    stage("stage4_admission", "completed", horizon, admitted=True,
          admission={"scope": bindings["scope"], "sha256": approval_sha, "bindings": bindings,
                     "context": world["provenance"]["context"], "prefix_receipt_sha256": receipt_sha,
                     "quantization_bound_m": world["provenance"]["quantization"]["coordinate_bound_m"]})
    emitter = BatchEmitter(horizon, 1024 * 1024, checkpoint)
    start = monotonic()
    stage("stage5_evaluation", "started", horizon)
    result = model.evaluate(bundle, approval, trusted_approval_sha256=approval_sha, now=now,
                            checkpoint=checkpoint, emit=emitter.emit)
    emitter.flush()
    stage("stage5_evaluation", "completed", horizon, elapsed_s=monotonic() - start)
    event("horizon_complete", horizon_s=horizon,
          result={"matched_metrics": result["metrics"], "worker_cpu_s": process_time()})


def posthoc(request, adapter, out, checkpoint):
    online, _ = read_seal(out / "online_freeze.json", request["online_sha256"])
    entries = verified_forecasts(out, online, adapter)
    decision, raw = read_seal(Path(request["decision"]), request["decision_sha256"])
    allowed = [[item["anchor"][0], item["anchor"][2], item["anchor"][1],
                int(Fraction(h) * 1_000_000)] for item, _ in entries for h in HZ]
    if (decision["online_sha256"] != request["online_sha256"]
            or decision["source"] != asdict(adapter.binding) or decision["windows"] != allowed):
        raise Blocked("POSTHOC_DECISION_BINDING_MISMATCH")
    windows = [forecast_window(item, forecast, h, raw, adapter, out, checkpoint)
               for item, forecast in entries for h in HZ]
    summaries = {
        h: {k: {field: distribution([w[k][field] for w in windows
                                    if w["horizon_s"] == h and w.get(k, {}).get("paired_players")])
                for field in ("stationary_m", "cv_m", "cv_minus_stationary_m")}
            for k in ("ADE", "FDE")} for h in HZ
    }
    return artifact(out / "posthoc.json", {"windows": windows, "expected_windows": len(allowed),
                    "paired_anchor_distributions": summaries, "online_sha256": request["online_sha256"],
                    "worker_cpu_s": process_time()})


def forecast_window(item, forecast, horizon, decision, adapter, out, checkpoint):
    checkpoint()
    result = {"rank_sha256": item["rank_sha256"], "horizon_s": horizon}
    if forecast is None:
        result["missingness"] = "ONLINE_FORECAST_STATE_UNAVAILABLE"
    else:
        anchor = Anchor(*item["anchor"])
        horizon_us = int(Fraction(horizon) * 1_000_000)
        rows, receipt = adapter.future(anchor, horizon_us, decision)
        verify_receipt(receipt, anchor, horizon=horizon_us)
        result = {**result, "receipt": receipt, **forecast_scores(anchor, horizon_us, forecast["states"], rows)}
    append_record(out / "posthoc.jsonl", result)
    return result


def main(adapter_factory=Adapter):
    try:
        request = strict_json(sys.stdin.buffer.readline(1_048_577))
        deadline = request["deadline_monotonic"]

        def checkpoint(*_args, **_kwargs):
            if monotonic() >= deadline:
                raise TimeoutError(request["deadline_reason"])

        checkpoint()
        out = Path(request["out"])
        task = request["task"]
        if task == "posthoc":
            read_seal(out / "online_freeze.json", request["online_sha256"])
        adapter = adapter_factory(request, checkpoint)
        event("worker_started", task=task)
        result = {"selection": selection, "tactics": tactics, "posthoc": posthoc}[task](
            request, adapter, out, checkpoint)
        checkpoint()
        if result is not None:
            stage("stage1_prefix_bridge_and_eligibility", "completed", prefix_summary=result)
        return 0
    except TimeoutError as exc:
        event("worker_cap_abort", reason_code=str(exc), detail="Shared cap reached")
        return 2
    except MemoryError:
        event("worker_cap_abort", reason_code="MEMORY_CAP_EXCEEDED", detail="Win32 Job")
        return 3
    except (ValueError, OSError, KeyError) as exc:
        event("worker_error", reason_code=type(exc).__name__, detail=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


