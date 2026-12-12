"""R21/058 continuation runner preserving R20 rank-0 evidence and executing ranks 1..9."""
import os
from dataclasses import asdict
from pathlib import Path
from time import monotonic
from uuid import uuid4

from ...phase1_043.runtime.ledger_043 import CheckpointLedger, replay_journal
from ...phase2_050.pilot.metrics_050 import aggregate_caps, horizon_reports
from ...phase2_050.pilot.protocol_050 import (
    ATTRIBUTION, Anchor, Blocked, HZ, append_record, digest, rank_digest, read_seal, seal, verify_file_digest,
)
from ...phase2_051.pilot.admission_051 import hex_digest
from ...phase2_051.pilot.runner_051 import (
    CLAIM, LIMITS, disjoint, online_case, run_stage,
)

PRIOR_FAILURE_REASON = "APPROVAL_RESPONSE_PERMISSION_ERROR"
PLANNED_PRIMARIES = 10
JOURNAL_CAP_BYTES = 72 * 2**20
PHASE2_057_DIR = Path(__file__).resolve().parents[2] / "phase2_057"
R20_PINS = {
    "gate_sha256": "8cdfbffd7050d5467a846c29c3904f2b3f40acfd24f15d22d60d6fb23e72bc26",
    "selection_sha256": "18f69ae0fd3af4ac1d03b37eb4c4bb14cfccaa757ff889c7d417795100f65ce2",
    "admission_sha256": "5d8790caed0beec016f8865725295f7a09f057bf5fa55cd292d206a7bfdc08fa",
    "index_manifest_sha256": "4bdf1d453c47e22a3f989b13efcd46e5c5aabea13b613466ecb23900b2379311",
    "rank0": "000edf7f4d6b7abc682d3733c77ed5580b6275c6b0d4dab61652f5fc7ab6e2bc",
    "journal_sha256": "62aa676760a5a089c3e14372a8b72ec3cf4ea22de526a45f5b842a2351fae653",
    "failure_sha256": "1dce0e6e2bc01700f577f7c76b803127ea69cb4c3a406e9ccdc12baa76a16bdf",
    "forecast_sha256": "390a78b00e7a258c527d93c27e55d24a66a72510325a0dae5b1ae3a75df8232a",
    "wall_s": 1.8106153999688104,
}


def _write_exclusive(path, raw):
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def materialize_prior_failed_rank(
    root,
    rank0,
    row0,
    prior_dir,
    *,
    expected_journal_sha256,
    expected_failure_sha256,
    expected_forecast_sha256=None,
    expected_horizon_states=None,
):
    """Verify and materialize R20's failed rank-0 artifacts into root/rank0 without spawning a worker."""
    root = Path(root)
    prior_dir = Path(prior_dir)
    if row0.get("rank_sha256") != rank0:
        raise Blocked("PRIOR_FAILED_RANK_MISMATCH")
    if not hex_digest(expected_journal_sha256):
        raise Blocked("PRIOR_JOURNAL_DIGEST_REQUIRED")
    if not hex_digest(expected_failure_sha256):
        raise Blocked("PRIOR_FAILURE_DIGEST_REQUIRED")
    if expected_forecast_sha256 is not None and not hex_digest(expected_forecast_sha256):
        raise Blocked("PRIOR_FORECAST_DIGEST_INVALID")

    journal_src = prior_dir / "tactics.journal"
    if not journal_src.is_file():
        raise Blocked("PRIOR_JOURNAL_MISSING")
    verify_file_digest(journal_src, expected_journal_sha256, JOURNAL_CAP_BYTES)
    try:
        replayed, _ = replay_journal(
            journal_src, expected_journal_sha256, allowed_horizons=HZ, expected_caps=(576, 1152),
        )
    except (OSError, ValueError) as exc:
        raise Blocked("PRIOR_JOURNAL_REPLAY_FAILED") from exc

    failure_src = prior_dir / "integrity_failure.json"
    if not failure_src.is_file():
        raise Blocked("PRIOR_FAILURE_RECEIPT_MISSING")
    failure, failure_raw = read_seal(failure_src, expected_failure_sha256)
    checkpoint_meta = failure.get("checkpoint") if isinstance(failure, dict) else None
    if not isinstance(checkpoint_meta, dict):
        raise Blocked("PRIOR_FAILURE_CHECKPOINT_REQUIRED")
    replayed_summary = replayed.summary()
    if (
        checkpoint_meta.get("durable_journal_sha256") != expected_journal_sha256
        or checkpoint_meta.get("head_sha256") != replayed_summary["head_sha256"]
        or checkpoint_meta.get("entry_count") != replayed_summary["entry_count"]
        or checkpoint_meta.get("durable_evaluation_events") != replayed_summary["durable_evaluation_events"]
    ):
        raise Blocked("PRIOR_FAILURE_JOURNAL_MISMATCH")

    replayed_forecast = (replayed.prefix_summary or {}).get("forecast", {}).get("sha256")
    forecast_src = prior_dir / "forecast_states.json"
    forecast_raw = None
    forecast_sha = None
    if forecast_src.is_file():
        if expected_forecast_sha256 is None:
            raise Blocked("PRIOR_FORECAST_DIGEST_REQUIRED")
        if replayed_forecast != expected_forecast_sha256:
            raise Blocked("PRIOR_FORECAST_JOURNAL_MISMATCH")
        forecast, forecast_raw = read_seal(forecast_src, expected_forecast_sha256)
        if forecast.get("prefix_sha256") != row0["prefix_sha256"]:
            raise Blocked("FORECAST_PREFIX_MISMATCH")
        forecast_sha = expected_forecast_sha256
    elif expected_forecast_sha256 is not None or replayed_forecast is not None:
        raise Blocked("PRIOR_FORECAST_MISSING")

    horizons = horizon_reports(replayed, PRIOR_FAILURE_REASON)
    if expected_horizon_states is not None:
        for h, expected_state in expected_horizon_states.items():
            actual = horizons.get(h)
            if (
                actual is None
                or actual["admitted"] != expected_state["admitted"]
                or actual["complete"] != expected_state["complete"]
                or actual["universe_state"] != expected_state["universe_state"]
            ):
                raise Blocked("PRIOR_HORIZON_STATE_MISMATCH")
    anchor_root = root / rank0
    anchor_root.mkdir(exist_ok=False)

    journal_bytes = journal_src.read_bytes()
    if digest(journal_bytes) != expected_journal_sha256:
        raise Blocked("SEALED_ARTIFACT_DIGEST_MISMATCH")
    _write_exclusive(anchor_root / "tactics.journal", journal_bytes)
    _write_exclusive(anchor_root / "integrity_failure.json", failure_raw)
    if forecast_raw is not None:
        _write_exclusive(anchor_root / "forecast_states.json", forecast_raw)

    report = {
        "rank_sha256": rank0,
        "anchor": row0["anchor"],
        "horizons": horizons,
        "runtime": failure,
        "logical_bytes_read": replayed.logical_bytes_read,
        "storage_io_stats": replayed.storage_io_stats,
        "prior_r20_failed": True,
        "retries": 0,
        "prior_failure_reason": PRIOR_FAILURE_REASON,
        "prior_failure_sha256": expected_failure_sha256,
    }
    entry = {
        "rank_sha256": rank0,
        "anchor": row0["anchor"],
        "prefix_sha256": row0["prefix_sha256"],
        "forecast_sha256": forecast_sha,
        "journal_sha256": expected_journal_sha256,
        "decision_sha256": seal(anchor_root / "decision.json", report),
    }
    append_record(root / "online.jsonl", entry)
    return entry, report


def _verify_r20_evidence():
    gate_path = PHASE2_057_DIR / "acceptance" / "Phase2_GATE_057.json"
    gate, _ = read_seal(gate_path, R20_PINS["gate_sha256"])
    partial = gate.get("tactical_partial") if isinstance(gate, dict) else None
    evidence = gate.get("acceptance_evidence_sha256") if isinstance(gate, dict) else None
    if (
        not isinstance(partial, dict)
        or not isinstance(evidence, dict)
        or gate.get("index_manifest_sha256") != R20_PINS["index_manifest_sha256"]
        or evidence.get("pilot_run_057/selection.json") != R20_PINS["selection_sha256"]
        or evidence.get("SOURCE_ADMISSION_057.json") != R20_PINS["admission_sha256"]
        or partial.get("journal_sha256") != R20_PINS["journal_sha256"]
        or partial.get("integrity_failure_sha256") != R20_PINS["failure_sha256"]
        or partial.get("wall_s") != R20_PINS["wall_s"]
    ):
        raise Blocked("R20_GATE_EVIDENCE_MISMATCH")
    return gate, partial["horizons"]


def _verify_protocol(request, root, admission):
    if not request.get("protocol") or not hex_digest(request.get("protocol_sha256")):
        raise Blocked("CONTINUATION_PROTOCOL_REQUIRED")
    protocol_path = Path(request["protocol"])
    if not protocol_path.is_absolute() or protocol_path.suffix.lower() != ".json":
        raise Blocked("ABSOLUTE_PROTOCOL_PATH_REQUIRED")
    protocol, _ = read_seal(protocol_path, request["protocol_sha256"])
    if not isinstance(protocol, dict):
        raise Blocked("CONTINUATION_PROTOCOL_SCHEMA")

    _, expected_horizons = _verify_r20_evidence()

    if (
        protocol.get("planned_primaries") != PLANNED_PRIMARIES
        or protocol.get("selection_sha256") != request["selection_sha256"]
        or protocol.get("selection_sha256") != R20_PINS["selection_sha256"]
        or protocol.get("index_manifest_sha256") != admission["manifest_sha256"]
        or protocol.get("index_manifest_sha256") != R20_PINS["index_manifest_sha256"]
        or protocol.get("prior_failed_rank") != R20_PINS["rank0"]
        or protocol.get("prior_admission_sha256") != R20_PINS["admission_sha256"]
        or protocol.get("prior_journal_sha256") != R20_PINS["journal_sha256"]
        or protocol.get("prior_failure_sha256") != R20_PINS["failure_sha256"]
        or protocol.get("prior_forecast_sha256") != R20_PINS["forecast_sha256"]
        or protocol.get("prior_online_wall_s") != R20_PINS["wall_s"]
    ):
        raise Blocked("CONTINUATION_PROTOCOL_BINDING_MISMATCH")

    prior_adm_raw = protocol.get("prior_admission_path")
    if not isinstance(prior_adm_raw, str) or not prior_adm_raw:
        raise Blocked("PRIOR_ADMISSION_PATH_REQUIRED")
    prior_adm_path = Path(prior_adm_raw)
    if (
        not prior_adm_path.is_absolute()
        or prior_adm_path.suffix.lower() != ".json"
        or prior_adm_path.resolve() != (PHASE2_057_DIR / "acceptance" / "SOURCE_ADMISSION_057.json").resolve()
    ):
        raise Blocked("PRIOR_ADMISSION_PATH_REQUIRED")
    prior_adm, _ = read_seal(prior_adm_path, protocol["prior_admission_sha256"])
    invariant_fields = (
        "match_id", "kind", "index", "governance_sha256", "source_marker_sha256",
        "manifest_sha256", "source_binding", "index_wall_s", "index_source_bytes",
        "offline_verified", "offline_wall_s", "pitch_verified",
        "checksum_resolution", "checksum_resolution_sha256",
    )
    if any(prior_adm.get(k) != admission.get(k) for k in invariant_fields):
        raise Blocked("PRIOR_ADMISSION_MISMATCH")

    prior_wall = protocol.get("prior_online_wall_s")
    if type(prior_wall) not in (int, float) or not 0 <= prior_wall < 1800.0:
        raise Blocked("CONTINUATION_PROTOCOL_WALL_BUDGET")

    prior_dir_raw = protocol.get("prior_dir")
    if not isinstance(prior_dir_raw, str) or not prior_dir_raw:
        raise Blocked("PRIOR_DIR_REQUIRED")
    prior_dir = Path(prior_dir_raw)
    expected_prior_dir = (PHASE2_057_DIR / "acceptance" / "pilot_run_057" / R20_PINS["rank0"]).resolve()
    if (
        not prior_dir.is_absolute()
        or not prior_dir.is_dir()
        or prior_dir.is_symlink()
        or prior_dir.resolve() != expected_prior_dir
    ):
        raise Blocked("PRIOR_DIR_REQUIRED")
    disjoint(root, prior_dir.resolve())

    return protocol, expected_horizons


def _frozen_continuation_selection(request, root, admission, protocol):
    selected, _ = read_seal(root / "selection.json", request["selection_sha256"])
    if (not selected["complete"] or selected["source"] != admission["source_binding"]
            or selected["admission_sha256"] != protocol["prior_admission_sha256"]):
        raise Blocked("SELECTION_ADMISSION_MISMATCH")
    rows = selected["records"]
    ranks = [row["rank_sha256"] for row in rows]
    eligible = [row["rank_sha256"] for row in rows if row["reason"] == "eligible"]
    if (ranks != sorted(set(ranks)) or selected["eligible"] != len(eligible)
            or selected["checked"] != selected["candidate_count"] or selected["checked"] != len(rows)
            or selected["primary"] != eligible[:10] or selected["reserve"] != eligible[10:20]):
        raise Blocked("FROZEN_SELECTION_INVALID")
    for row in rows:
        if rank_digest(admission["match_id"], Anchor(*row["anchor"])) != row["rank_sha256"]:
            raise Blocked("FROZEN_RANK_MISMATCH")
    primaries = selected["primary"]
    if len(primaries) != PLANNED_PRIMARIES:
        raise Blocked("CONTINUATION_PLANNED_PRIMARIES_MISMATCH")
    if (protocol.get("prior_failed_rank") != primaries[0]
            or protocol.get("continuation_ranks") != primaries[1:]):
        raise Blocked("CONTINUATION_PROTOCOL_BINDING_MISMATCH")
    return selected, {row["rank_sha256"]: row for row in rows}


def _materialize_unstarted_rank(root, rank, row, stop_reason="TOTAL_WALLTIME_CAP_EXCEEDED"):
    anchor_root = root / rank
    anchor_root.mkdir(exist_ok=False)
    empty_ledger = CheckpointLedger(journal_path=None, allowed_horizons=HZ, expected_caps=(576, 1152))
    horizons = horizon_reports(empty_ledger, stop_reason)
    runtime = {
        "worker_spawned": False,
        "cap_reason": stop_reason,
        "checkpoint": empty_ledger.summary(),
        "worker_error": None,
        "wall_s": 0.0,
    }
    report = {
        "rank_sha256": rank,
        "anchor": row["anchor"],
        "horizons": horizons,
        "runtime": runtime,
        "logical_bytes_read": 0,
        "storage_io_stats": None,
        "unstarted_due_to_budget": True,
    }
    entry = {
        "rank_sha256": rank,
        "anchor": row["anchor"],
        "prefix_sha256": row["prefix_sha256"],
        "forecast_sha256": None,
        "journal_sha256": None,
        "decision_sha256": seal(anchor_root / "decision.json", report),
    }
    append_record(root / "online.jsonl", entry)
    return entry, report


def run_continuation(request, root, admission, start, *, stage_runner=run_stage):
    """Continue the 10-primary pilot from R20 by materializing rank 0 and running ranks 1..9."""
    root = Path(root).resolve()
    protocol, expected_horizons = _verify_protocol(request, root, admission)
    selection, rows = _frozen_continuation_selection(request, root, admission, protocol)

    request = {**request, "run_id": uuid4().hex}
    (root / "online.jsonl").touch(exist_ok=False)

    rank0 = selection["primary"][0]
    entry0, report0 = materialize_prior_failed_rank(
        root,
        rank0,
        rows[rank0],
        Path(protocol["prior_dir"]),
        expected_journal_sha256=protocol["prior_journal_sha256"],
        expected_failure_sha256=protocol["prior_failure_sha256"],
        expected_forecast_sha256=protocol.get("prior_forecast_sha256"),
        expected_horizon_states=expected_horizons,
    )
    entries, reports = [entry0], [report0]

    total_deadline = start + 1800.0 - protocol["prior_online_wall_s"]
    attempted_continuation = 0
    unstarted_primaries = 0
    for rank in selection["primary"][1:]:
        if monotonic() >= total_deadline:
            entry, report = _materialize_unstarted_rank(root, rank, rows[rank])
            unstarted_primaries += 1
        else:
            entry, report = online_case(request, root, rows[rank], total_deadline, stage_runner)
            if (
                report["runtime"].get("worker_spawned") is False
                and report["runtime"].get("cap_reason") == "TOTAL_WALLTIME_CAP_EXCEEDED"
            ):
                unstarted_primaries += 1
            else:
                attempted_continuation += 1
        entries.append(entry)
        reports.append(report)

    online = {
        "selection_sha256": request["selection_sha256"],
        "anchors": entries,
        "source": selection["source"],
        "primary": selection["primary"],
        "reserve": selection["reserve"],
        "online_decision_ledger_sha256": digest((root / "online.jsonl").read_bytes()),
    }
    aggregate = aggregate_caps(reports)
    sha = seal(root / "online_freeze.json", online)
    complete = sum(all(h["complete"] for h in row["horizons"].values()) for row in reports)
    nonempty = sum(
        all(h["complete"] for h in row["horizons"].values())
        and any(h.get("nonempty_universe", False) for h in row["horizons"].values())
        for row in reports
    )
    result = {
        "status": "ONLINE_SEALED" if nonempty else "ONLINE_SEALED_WITHOUT_COMPLETE_NONEMPTY_ANCHOR",
        "online_sha256": sha,
        "selection_sha256": request["selection_sha256"],
        "source": selection["source"],
        "wall_s": monotonic() - start,
        "prior_online_wall_s": protocol["prior_online_wall_s"],
        "limits": asdict(LIMITS),
        "primary_deficit": selection["deficit"],
        "planned_primaries": PLANNED_PRIMARIES,
        "prior_failed_primaries": 1,
        "continuation_attempted_primaries": attempted_continuation,
        "unstarted_primaries": unstarted_primaries,
        "protocol_deviation": True,
        "protocol_sha256": request["protocol_sha256"],
        "strict_count": 0,
        "attribution": ATTRIBUTION,
        "interpretation": CLAIM,
        "retries": 0,
        "reserve_promotions": 0,
        "cases": entries,
        "aggregate_comparisons": aggregate,
        "complete_anchors": complete,
        "complete_nonempty_anchors": nonempty,
    }
    seal(root / "online_report.json", result)
    return result
