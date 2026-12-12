"""058 worker bridging the pinned 057 index to the 058 approval exchange."""
import sys
from dataclasses import asdict
from pathlib import Path
from time import monotonic, process_time, time

from ...phase1_041.runtime._worker_041 import _build_plans_metadata
from ...phase1_043.runtime.batch_043 import BatchEmitter
from ...phase2_050.pilot.protocol_050 import (
    Anchor, Blocked, HZ, digest, read_seal, strict_json,
)
from ...phase2_050.pilot.worker_050 import artifact, event, stage
from ...phase2_051.pilot.adapter_051 import Adapter as PriorAdapter, verify_receipt
from ...phase2_051.pilot.admission_051 import verify_model
from ...phase2_051.pilot.worker_051 import posthoc, validate
from ...phase2_052.pilot.admission_052 import stage_access
from .admission_058 import verify_admission

try:
    from ..runtime.approval_058 import exchange
except ModuleNotFoundError as exc:
    if exc.name not in ("v3.rton.empirical.phase2_058.runtime",
                        "v3.rton.empirical.phase2_058.runtime.approval_058"):
        raise
    exchange = None


def _get_exchange():
    if exchange is not None:
        return exchange
    from ..runtime.approval_058 import exchange as runtime_exchange
    return runtime_exchange


class Adapter(PriorAdapter):
    """Purpose-specific adapter pinning the 057 offline index under 058 admission."""

    def __init__(self, request, checkpoint):
        admission = verify_admission(request)
        verify_model()
        access = stage_access(request, admission)
        checkpoint()

        from ...phase2_050.model import model_050
        from ...phase2_052.source.index_052 import load_index

        index = load_index(Path(request["index"]), trusted_manifest_sha256=admission["manifest_sha256"],
                           trusted_access_sha256=request["access_sha256"])
        if (asdict(index.binding) != admission["source_binding"]
                or index.manifest["source_bytes"] != admission["index_source_bytes"]
                or index.manifest["events_read"] != 0):
            raise Blocked("INDEX_ADMISSION_MISMATCH")
        self.index, self.access, self.model = index, access, model_050
        self.binding = index.binding


def evaluate_horizon_058(request, model, checked, prefix, receipt, receipt_sha, horizon, out, checkpoint):
    """Evaluate one horizon using the 058 approval exchange."""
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
    approval, approval_sha = _get_exchange()(request["exchange"], out, horizon, proposal, checkpoint)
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


def tactics_058(request, adapter, out, checkpoint):
    """Run causal tactics evaluation for one anchor across all three horizons."""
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
        evaluate_horizon_058(request, adapter.model, checked, prefix, receipt, receipt_sha,
                             horizon, out, checkpoint)


def main(adapter_factory=Adapter):
    """Run one bounded worker task from stdin JSON."""
    try:
        request = strict_json(sys.stdin.buffer.readline(1_048_577))
        deadline = request["deadline_monotonic"]

        def checkpoint(*_args, **_kwargs):
            if monotonic() >= deadline:
                raise TimeoutError(request["deadline_reason"])

        checkpoint()
        out = Path(request["out"])
        task = request["task"]
        if task not in ("tactics", "posthoc"):
            raise Blocked("TASK_FORBIDDEN_IN_058")
        if task == "posthoc":
            read_seal(out / "online_freeze.json", request["online_sha256"])
        adapter = adapter_factory(request, checkpoint)
        event("worker_started", task=task)
        result = {"tactics": tactics_058, "posthoc": posthoc}[task](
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
