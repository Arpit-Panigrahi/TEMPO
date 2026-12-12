"""Versioned bounded worker. Read all requests only after assignment to the Job."""
import os
import sys
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from time import monotonic, process_time, time

from .admission_050 import validate_request
from .adapters_050 import FIELDS, SyntheticAdapter
from .dependencies_050 import load_dependencies
from .forecast_050 import distribution, forecast_scores
from .protocol_050 import (
    Anchor, Blocked, HZ, append_record, digest, encode, freeze_selection, grid_entries,
    read_seal, seal, strict_json, verify_file_digest,
)


def emit(record):
    sys.stdout.buffer.write(encode(record) + b"\n")
    sys.stdout.buffer.flush()


def event(kind, **fields):
    emit({"type": kind, **fields})


def stage(name, status, horizon=None, **fields):
    fields = fields if horizon is None else {**fields, "horizon_s": horizon}
    event("stage", stage=name, status=status, **fields)


def artifact(path, payload):
    return {"name": path.name, "sha256": seal(path, payload)}


def selection(request, adapter, out, checkpoint):
    clocks = [Anchor(entry.period, entry.time_us, entry.source_frame_id) for entry in adapter.index.entries]
    grid = tuple(grid_entries(clocks))

    def check(anchor):
        checkpoint()
        try:
            prefix, io = adapter.prefix(anchor)
        except adapter.source.SourceError as exc:
            reason = str(exc)
            if reason not in {"prefix truncated", "prefix clock gap", "unstable or missing observed roster",
                              "nonfinite observed coordinates", "invalid tracking masks or active flag"}:
                raise
            cost = getattr(exc, "logical_bytes", None)
            if cost is None:
                # Adapter 050 rejects truncated/gapped clocks before opening rows.
                # Other fixture validation can reject after partial reads without an IO receipt.
                cost = 0 if reason in {"prefix truncated", "prefix clock gap"} else None
            if cost is None:
                unknown_io.append(reason)
                cost = 8 * adapter.source.ROW.size  # Conservative bound for this fixed-width fixture window.
            return reason, cost, None
        try:
            validated = adapter.model.validate_prefix(prefix, adapter.binding)
        except ValueError as exc:
            return str(exc), io.logical_bytes, None
        return "eligible", io.logical_bytes, digest(validated.prefix_json.encode())

    unknown_io = []
    with (out / "eligibility.jsonl").open("xb") as ledger:
        def append(record):
            ledger.write(encode(record) + b"\n")
            ledger.flush()
            os.fsync(ledger.fileno())
        result = freeze_selection(adapter.index.match_id, (a for _, a in grid if a), check,
                                  deadline=request["deadline_monotonic"], append=append)
    result.update(index_rows_checked=len(clocks), nominal_grid_count=len(grid),
                  missing_snaps=[key for key, anchor in grid if anchor is None],
                  source=asdict(adapter.binding), cohort="synthetic_assumption_conditional",
                  rejected_windows_without_io_receipt=len(unknown_io),
                  logical_source_bytes_exact=not unknown_io,
                  logical_source_bytes_is_upper_bound=bool(unknown_io), worker_cpu_s=process_time())
    return artifact(out / "selection.json", result)


def tactical_horizon(adapter, validated, horizon, forecast, checkpoint):
    from v3.rton.empirical.phase1_041.runtime._worker_041 import _build_plans_metadata
    from v3.rton.empirical.phase1_043.runtime.batch_043 import BatchEmitter

    started = monotonic()
    stage("stage3_candidates", "started", horizon)
    bundle = adapter.model.build_bundle(validated, horizon, checkpoint=checkpoint)
    world, candidate = strict_json(bundle.world_json), strict_json(bundle.candidate_json)
    event("plans_universe", horizon_s=horizon,
          plans=_build_plans_metadata(candidate["plans"], world), candidate_ledger=candidate["ledger"],
          candidate_bundle_digest_sha256=digest(bundle.candidate_json.encode()))
    stage("stage3_candidates", "completed", horizon, elapsed_s=monotonic() - started)
    if not forecast.exists():
        manifest = {"states": {pid: [state[field] for field in FIELDS]
                               for pid, state in world["nominal_states"].items()},
                    "prefix_sha256": world["provenance"]["source_prefix_digest"]}
        stage("stage1_prefix_bridge_and_eligibility", "completed",
              prefix_summary={"forecast": artifact(forecast, manifest)})
    now = int(time())
    approval = adapter.model.approval_payload(bundle, issued_at=now, expires_at=now + 60)
    approval_hash = digest(approval.encode())
    stage("stage4_admission", "completed", horizon, admitted=True,
          admission={"scope": "synthetic_fixture_only", "sha256": approval_hash,
                     "bindings": strict_json(approval), "context": world["provenance"]["context"],
                     "quantization_bound_m": world["provenance"]["quantization"]["coordinate_bound_m"]})
    emitter = BatchEmitter(horizon, 1024 * 1024, checkpoint)
    started = monotonic()
    stage("stage5_evaluation", "started", horizon)
    result = adapter.model.evaluate(bundle, approval, trusted_approval_sha256=approval_hash, now=now,
                                    checkpoint=checkpoint, emit=emitter.emit)
    emitter.flush()
    stage("stage5_evaluation", "completed", horizon, elapsed_s=monotonic() - started)
    event("horizon_complete", horizon_s=horizon,
          result={"matched_metrics": result.get("metrics"), "worker_cpu_s": process_time()})


def tactics(request, adapter, out, checkpoint):
    anchor = Anchor(*request["anchor"])
    checkpoint()
    prefix, io = adapter.prefix(anchor)
    validated = adapter.model.validate_prefix(prefix, adapter.binding)
    if digest(validated.prefix_json.encode()) != request["prefix_sha256"]:
        raise Blocked("FROZEN_PREFIX_MISMATCH")
    stage("stage1_prefix_bridge_and_eligibility", "completed",
          anchor_key=request["rank_sha256"], logical_bytes_read=io.logical_bytes,
          storage_io_stats={"ranges": io.ranges, "events_exposed": False, "future_frames_exposed": False})
    for horizon in HZ:
        checkpoint()
        tactical_horizon(adapter, validated, horizon, out / "forecast_states.json", checkpoint)


def verified_forecasts(out, manifest, adapter):
    from .protocol_050 import rank_digest
    selected, _ = read_seal(out / "selection.json", manifest["selection_sha256"])
    if manifest["source"] != selected["source"] or manifest["source"] != asdict(adapter.binding):
        raise Blocked("SEALED_SOURCE_MISMATCH")
    entries = manifest["anchors"]
    with (out / "online.jsonl").open("rb") as stream:
        raw = stream.read(64 * 1024 + 1)
    if (len(raw) > 64 * 1024 or digest(raw) != manifest["online_decision_ledger_sha256"]
            or raw != b"".join(encode(item) + b"\n" for item in entries)):
        raise Blocked("POSTHOC_ONLINE_LEDGER_MISMATCH")
    ranks = [item["rank_sha256"] for item in entries]
    if (len(ranks) > 10 or len(set(ranks)) != len(ranks) or ranks != selected["primary"] or
            ranks != manifest["primary"] or selected["reserve"] != manifest["reserve"]):
        raise Blocked("POSTHOC_ANCHOR_SET_VIOLATION")
    output = []
    selected_rows = {row["rank_sha256"]: row for row in selected["records"]}
    for item in entries:
        rank = item["rank_sha256"]
        if (rank_digest(adapter.binding.match_id, Anchor(*item["anchor"])) != rank
                or selected_rows[rank]["prefix_sha256"] != item["prefix_sha256"]
                or selected_rows[rank]["anchor"] != item["anchor"]):
            raise Blocked("POSTHOC_RANK_OR_PREFIX_MISMATCH")
        _, _ = read_seal(out / rank / "decision.json", item["decision_sha256"])
        if item["journal_sha256"] is not None:
            verify_file_digest(out / rank / "tactics.journal", item["journal_sha256"], 72 * 2**20)
        forecast = None
        if item["forecast_sha256"] is not None:
            forecast, _ = read_seal(out / rank / "forecast_states.json", item["forecast_sha256"])
            if forecast["prefix_sha256"] != item["prefix_sha256"]:
                raise Blocked("FORECAST_PREFIX_MISMATCH")
        output.append((item, forecast))
    return output


def posthoc(request, adapter, out, checkpoint):
    # Validate all sealed identities before requesting any future row.
    online = out / "online_freeze.json"
    manifest, decision = read_seal(online, request["online_sha256"])
    entries = verified_forecasts(out, manifest, adapter)
    windows = []
    for item, forecast in entries:
        anchor = Anchor(*item["anchor"])
        if forecast is None:
            continue
        for horizon in HZ:
            checkpoint()
            horizon_us = int(Fraction(horizon) * 1_000_000)
            rows, io = adapter.future(anchor, horizon_us, decision, request["online_sha256"])
            scores = forecast_scores(anchor, horizon_us, forecast["states"], rows)
            window = {"rank_sha256": item["rank_sha256"], "horizon_s": horizon,
                      "logical_bytes": io.logical_bytes, **scores}
            append_record(out / "posthoc.jsonl", window)
            windows.append(window)
    summaries = {
        horizon: {key: {
            field: distribution([w[key][field] for w in windows
                                 if w["horizon_s"] == horizon and w[key]["paired_players"]])
            for field in ("stationary_m", "cv_m", "cv_minus_stationary_m")}
            for key in ("ADE", "FDE")}
        for horizon in HZ
    }
    return artifact(out / "posthoc.json", {"windows": windows, "expected_windows": 3 * len(entries),
                                         "paired_anchor_distributions": summaries,
                                         "online_sha256": request["online_sha256"],
                                         "worker_cpu_s": process_time()})


def main():
    try:
        request = strict_json(sys.stdin.buffer.readline(1_048_577))
        validate_request(request)
        deadline = request["deadline_monotonic"]

        def checkpoint(*_args, **_kwargs):
            if monotonic() >= deadline:
                raise TimeoutError(request["deadline_reason"])

        checkpoint()
        source, model = load_dependencies(request["dependencies"])
        checkpoint()
        out = Path(request["out"])
        # Check the actual decision seal before even opening the synthetic index.
        if request["task"] == "posthoc":
            read_seal(out / "online_freeze.json", request["online_sha256"])
        adapter = SyntheticAdapter(source, model, request)
        event("worker_started", task=request["task"])
        action = {"selection": selection, "tactics": tactics, "posthoc": posthoc}[request["task"]]
        result = action(request, adapter, out, checkpoint)
        checkpoint()
        if result is not None:
            stage("stage1_prefix_bridge_and_eligibility", "completed", prefix_summary=result)
        return 0
    except TimeoutError as exc:
        event("worker_cap_abort", reason_code=str(exc), detail="Shared monotonic deadline reached")
        return 2
    except MemoryError:
        event("worker_cap_abort", reason_code="MEMORY_CAP_EXCEEDED", detail="Win32 Job")
        return 3
    except (Blocked, ValueError, OSError, KeyError) as exc:
        event("worker_error", reason_code=type(exc).__name__, detail=str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
