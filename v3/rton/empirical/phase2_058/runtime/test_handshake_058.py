"""Live Windows Job handshake and failure-mode tests for 058 approval/responder."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import sqlite3
from threading import Event, Thread
from time import monotonic, time

import pytest

from v3.rton.empirical.phase1_043.runtime.ledger_043 import replay_journal
from v3.rton.empirical.phase2_050.model import model_050 as model
from v3.rton.empirical.phase2_050.pilot.metrics_050 import horizon_reports
from v3.rton.empirical.phase2_050.pilot.protocol_050 import (
    HZ,
    Anchor,
    Blocked,
    digest,
    encode,
    rank_digest,
    read_seal,
    seal,
    strict_json,
)
from v3.rton.empirical.phase2_051.pilot.runner_051 import (
    run_online,
    run_selection,
    run_stage,
)
from v3.rton.empirical.phase2_051.source.index_051 import build_fixture, load_index
from v3.rton.empirical.phase2_051.source.positions_051 import file_digest, stamp
from v3.rton.empirical.phase2_058.runtime import approval_058
from v3.rton.empirical.phase2_058.runtime.responder_058 import (
    ResponderLoop,
    atomic_write_json,
    load_prefix_receipts,
    read_request_bytes,
    run_responder,
)

WORKER = "v3.rton.empirical.phase2_058.runtime.test_handshake_058"
_ENV_TRANSIENT = "FCIE_058_TEST_TRANSIENT_PERM_FAILS"
_ENV_PERSISTENT = "FCIE_058_TEST_PERSISTENT_PERM"


def build_real_kind_fixture_index(tmp_path, *, frame_end=305):
    """Build a synthetic XML + SQLite index tagged with REAL_KIND/REAL_MATCH for approve_request."""
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    parts = ["<PutDataRequest><Positions>"]
    for team in ("H", "A", "BALL"):
        for slot in range(1 if team == "BALL" else 11):
            parts.append(f'<FrameSet GameSection="firstHalf" TeamId="{team}" PersonId="{team}{slot}">')
            for idx in (0, *range(118, frame_end)):
                instant = (start + timedelta(milliseconds=idx * 40)).isoformat()
                ball = ' Z="0.1" BallStatus="1"' if team == "BALL" else ""
                parts.append(
                    f'<Frame N="{1000 + idx}" T="{instant}" X="{slot * 2}" '
                    f'Y="{10 if team == "A" else 0}"{ball}/>'
                )
            parts.append("</FrameSet>")
    raw = ("".join(parts) + "</Positions></PutDataRequest>").encode()
    source, index = tmp_path / "fixture.xml", tmp_path / "index"
    source.write_bytes(raw)
    manifest_sha = build_fixture(
        source,
        index,
        {"H": "home", "A": "away"},
        (),
        expected_sha256=digest(raw),
        byte_limit=2**20,
        deadline=monotonic() + 10,
    )
    manifest = strict_json((index / "manifest.json").read_bytes())
    db_path = index / "rows.sqlite"
    db = sqlite3.connect(db_path)
    try:
        rows = db.execute("SELECT period, frame, ts FROM rows").fetchall()
        for period, frame, ts in rows:
            new_rank = rank_digest(model.REAL_MATCH, Anchor(period, ts, frame))
            db.execute("UPDATE rows SET rank=? WHERE period=? AND frame=?", (new_rank, period, frame))
        db.commit()
    finally:
        db.close()

    semantics = {"team_aliases": {"H": "home", "A": "away"}, "excluded": [],
                 "pitch_m": [105, 68], "coordinates": "source_centred_metres"}
    manifest["kind"] = model.REAL_KIND
    manifest["match_id"] = model.REAL_MATCH
    manifest["match_fingerprint_sha256"] = digest(
        encode([model.REAL_MATCH, manifest["tracking_sha256"], semantics])
    )
    manifest["database_sha256"] = file_digest(db_path)
    manifest["database_stat"] = stamp(db_path.stat())
    manifest_sha = atomic_write_json(index / "manifest.json", manifest)
    assert manifest_sha
    return index, manifest_sha


def _setup_selection(tmp_path, *, frame_end=305):
    index, manifest = build_real_kind_fixture_index(tmp_path, frame_end=frame_end)
    source = load_index(index, trusted_manifest_sha256=manifest, trusted_access_sha256="0" * 64)
    out = tmp_path / "out"
    exchange_root = tmp_path / "exchange"
    exchange_root.mkdir()
    base = {"index": str(index), "manifest": manifest, "admission_sha256": "a" * 64}
    binding = asdict(source.binding)
    issued = int(time())
    windows = [[1, 1000, 0], [1, 1125, 5_000_000]]
    if frame_end > 250:
        windows.append([1, 1250, 10_000_000])
    access_path = tmp_path / "rank_prefix.json"
    access_sha = seal(
        access_path,
        {
            "schema": "rton.empirical.source_access.v051",
            "source": binding,
            "issued_at": issued,
            "expires_at": issued + 300,
            "purposes": ["rank", "prefix"],
            "windows": {"prefix": windows},
        },
    )
    permission = {**base, "access": str(access_path), "access_sha256": access_sha}
    admission = {
        "match_id": source.binding.match_id,
        "source_binding": binding,
        "index_wall_s": 1,
        "offline_wall_s": 1,
        "index_source_bytes": source.manifest["source_bytes"],
    }

    def stage_at(request, directory, start, deadline, total):
        ledger, runtime = run_stage(request, directory, start, deadline, total, worker_module=WORKER)
        assert runtime["job_stats"]["active_processes"] == 0
        assert runtime["job_stats"]["peak_job_memory_bytes"] <= 2**31
        assert runtime["cap_reason"] is None, runtime
        return ledger, runtime

    selection = run_selection(
        {**permission, "task": "selection"}, out, admission, monotonic(), stage_runner=stage_at
    )
    assert selection["status"] == "SELECTION_FROZEN"
    selected, _ = read_seal(out / "selection.json", selection["selection_sha256"])
    receipts = load_prefix_receipts(out / "prefix_receipts.jsonl")
    return {
        "source": source,
        "out": out,
        "exchange": exchange_root,
        "permission": permission,
        "admission": admission,
        "selection": selection,
        "selected": selected,
        "receipts": receipts,
        "stage_at": stage_at,
    }


def _assert_handles_closed(directories):
    for directory in directories:
        assert not list(directory.glob("*.pending*"))
        for file_path in directory.glob("*.json"):
            with file_path.open("r+b") as handle:
                assert handle.read(1) == b"{"


def test_live_win32_job_multi_horizon_and_multi_anchor_handshake(tmp_path):
    """Covers (a) multi-horizon completion + (e) repeated handshakes across 2 consecutive anchors."""
    ctx = _setup_selection(tmp_path, frame_end=305)
    selected = ctx["selected"]
    assert len(selected["primary"]) == 2
    rows_by_rank = {row["rank_sha256"]: row for row in selected["records"]}
    anchor_dirs = [ctx["out"] / rank for rank in selected["primary"]]

    stop = Event()
    loop = ResponderLoop(
        exchange_dir=ctx["exchange"],
        anchor_dirs=anchor_dirs,
        source=ctx["source"].binding,
        selection_rows=rows_by_rank,
        frozen_receipts=ctx["out"] / "prefix_receipts.jsonl",
        admission_sha256=ctx["permission"]["admission_sha256"],
        selection_sha256=ctx["selection"]["selection_sha256"],
    )
    thread_errors = []

    def _run():
        try:
            loop.run(stop_event=stop)
        except BaseException as exc:  # pragma: no cover - defensive test guard
            thread_errors.append(exc)

    responder_thread = Thread(target=_run, daemon=True)
    responder_thread.start()
    try:
        online = run_online(
            {
                **ctx["permission"],
                "task": "tactics",
                "selection_sha256": ctx["selection"]["selection_sha256"],
                "exchange": str(ctx["exchange"]),
            },
            ctx["out"],
            ctx["admission"],
            monotonic(),
            stage_runner=ctx["stage_at"],
        )
    finally:
        stop.set()
        responder_thread.join(timeout=3)

    assert not thread_errors
    assert loop.summary() == {"approved": 6, "rejected": 0, "rejections": {}}
    assert len(online["cases"]) == 2
    assert online["complete_anchors"] == 2
    assert online["complete_nonempty_anchors"] == 2
    _assert_handles_closed([ctx["exchange"], *anchor_dirs])

    for entry in online["cases"]:
        anchor_dir = ctx["out"] / entry["rank_sha256"]
        replayed, _ = replay_journal(
            anchor_dir / "tactics.journal",
            entry["journal_sha256"],
            allowed_horizons=HZ,
            expected_caps=(576, 1152),
        )
        reports = horizon_reports(replayed, "completed")
        for horizon in HZ:
            assert reports[horizon]["admitted"] is True
            assert reports[horizon]["complete"] is True
            assert reports[horizon]["nonempty_universe"] is True


def test_transient_permission_error_recovery_unit_and_live_job(tmp_path, monkeypatch):
    """Covers (b) recovery from Windows transient PermissionError in unit & live Win32 Job child."""
    out = tmp_path / "unit_out"
    exchange = tmp_path / "unit_exchange"
    out.mkdir()
    exchange.mkdir()
    proposal = {"synthetic": 1}
    req_sha = digest(encode(proposal))
    resp_path = exchange / f"{req_sha}.json"
    atomic_write_json(resp_path, {"request_sha256": req_sha, "approval_json": "{}"})

    # Simulate: 1x FileNotFoundError -> 3x PermissionError (WinError 5/13) -> success.
    real_open = Path.open
    attempts = {"count": 0}

    def flaky_open(self, mode="r", *args, **kwargs):
        if self == resp_path and "rb" in mode:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise FileNotFoundError(2, "missing")
            if attempts["count"] <= 4:
                raise PermissionError(13, "Permission denied", str(self), 5)
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky_open)
    checks = []
    approval, approval_sha = approval_058.exchange(
        exchange,
        out,
        "2/5",
        proposal,
        lambda: checks.append(1),
        transient_retry_s=1.0,
        poll_s=0.005,
    )
    assert approval == "{}"
    assert approval_sha == digest(b"{}")
    assert attempts["count"] == 5
    assert len(checks) == 6

    # Also verify responder read_request_bytes recovers from transient PermissionError.
    req_file = out / "2_5_request.json"
    read_attempts = {"count": 0}

    def flaky_req_open(self, mode="r", *args, **kwargs):
        if self == req_file and "rb" in mode:
            read_attempts["count"] += 1
            if read_attempts["count"] <= 2:
                raise PermissionError(13, "Sharing violation", str(self), 32)
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", flaky_req_open)
    assert read_request_bytes(req_file, transient_retry_s=1.0, poll_s=0.005) == encode(proposal)
    assert read_attempts["count"] == 3
    monkeypatch.undo()

    # Live Win32 Job child subprocess recovering from transient PermissionError.
    job_tmp = tmp_path / "live_job"
    job_tmp.mkdir()
    ctx = _setup_selection(job_tmp, frame_end=180)
    rank = ctx["selected"]["primary"][0]
    row = next(r for r in ctx["selected"]["records"] if r["rank_sha256"] == rank)
    anchor_dir = ctx["out"] / rank
    anchor_dir.mkdir()
    stop = Event()
    summary_box = {}

    def _run():
        summary_box["summary"] = run_responder(
            stop_event=stop,
            exchange_dir=ctx["exchange"],
            anchor_dirs=anchor_dir,
            source=ctx["source"].binding,
            selection_rows=row,
            frozen_receipts=ctx["receipts"],
            admission_sha256=ctx["permission"]["admission_sha256"],
            selection_sha256=ctx["selection"]["selection_sha256"],
        )

    thread = Thread(target=_run, daemon=True)
    thread.start()
    monkeypatch.setenv(_ENV_TRANSIENT, "3")
    try:
        start = monotonic()
        ledger, runtime = run_stage(
            {
                **ctx["permission"],
                "task": "tactics",
                "anchor": row["anchor"],
                "prefix_sha256": row["prefix_sha256"],
                "rank_sha256": rank,
                "selection_sha256": ctx["selection"]["selection_sha256"],
                "run_id": "b" * 32,
                "exchange": str(ctx["exchange"]),
            },
            anchor_dir,
            start,
            start + 60,
            start + 60,
            worker_module=WORKER,
        )
    finally:
        stop.set()
        thread.join(timeout=3)

    assert runtime["cap_reason"] is None, runtime
    assert runtime["exit_code"] == 0
    assert runtime["job_stats"]["active_processes"] == 0
    assert summary_box["summary"] == {"approved": 3, "rejected": 0, "rejections": {}}
    replayed, _ = replay_journal(
        anchor_dir / "tactics.journal",
        ledger.summary()["durable_journal_sha256"],
        allowed_horizons=HZ,
        expected_caps=(576, 1152),
    )
    reports = horizon_reports(replayed, "completed")
    assert all(reports[h]["complete"] for h in HZ)


def test_persistent_permission_error_fails_closed(tmp_path, monkeypatch):
    """Covers (c) persistent PermissionError past transient_retry_s failing closed."""
    out = tmp_path / "unit_out"
    exchange = tmp_path / "unit_exchange"
    out.mkdir()
    exchange.mkdir()
    proposal = {"persistent": True}
    req_sha = digest(encode(proposal))
    resp_path = exchange / f"{req_sha}.json"
    atomic_write_json(resp_path, {"request_sha256": req_sha, "approval_json": "{}"})
    real_open = Path.open

    def deny_open(self, mode="r", *args, **kwargs):
        if self in (resp_path, out / "1_1_request.json") and "rb" in mode:
            raise PermissionError(13, "Permission denied", str(self), 5)
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", deny_open)
    with pytest.raises(PermissionError):
        approval_058.exchange(
            exchange,
            out,
            "1/1",
            proposal,
            lambda: None,
            transient_retry_s=0.04,
            poll_s=0.005,
        )
    with pytest.raises(PermissionError):
        read_request_bytes(out / "1_1_request.json", transient_retry_s=0.04, poll_s=0.005)
    monkeypatch.undo()

    # Live Win32 Job child subprocess failing closed on persistent PermissionError.
    job_tmp = tmp_path / "live_deny"
    job_tmp.mkdir()
    ctx = _setup_selection(job_tmp, frame_end=180)
    rank = ctx["selected"]["primary"][0]
    row = next(r for r in ctx["selected"]["records"] if r["rank_sha256"] == rank)
    anchor_dir = ctx["out"] / rank
    anchor_dir.mkdir()
    stop = Event()
    thread = Thread(
        target=lambda: run_responder(
            stop_event=stop,
            exchange_dir=ctx["exchange"],
            anchor_dirs=anchor_dir,
            source=ctx["source"].binding,
            selection_rows=row,
            frozen_receipts=ctx["receipts"],
            admission_sha256=ctx["permission"]["admission_sha256"],
            selection_sha256=ctx["selection"]["selection_sha256"],
        ),
        daemon=True,
    )
    thread.start()
    monkeypatch.setenv(_ENV_PERSISTENT, "0.06")
    try:
        start = monotonic()
        ledger, runtime = run_stage(
            {
                **ctx["permission"],
                "task": "tactics",
                "anchor": row["anchor"],
                "prefix_sha256": row["prefix_sha256"],
                "rank_sha256": rank,
                "selection_sha256": ctx["selection"]["selection_sha256"],
                "run_id": "c" * 32,
                "exchange": str(ctx["exchange"]),
            },
            anchor_dir,
            start,
            start + 20,
            start + 20,
            worker_module=WORKER,
        )
    finally:
        stop.set()
        thread.join(timeout=3)

    assert runtime["exit_code"] == 1
    assert runtime["cap_reason"] == "WORKER_NONZERO_EXIT"
    assert ledger.worker_error["reason_code"] == "PermissionError"
    assert runtime["job_stats"]["active_processes"] == 0


@pytest.mark.parametrize(
    "case,expected_match",
    [
        ("incomplete_json", "APPROVAL_RESPONSE_MISMATCH"),
        ("invalid_utf8", "APPROVAL_RESPONSE_MISMATCH"),
        ("noncanonical_newline", "APPROVAL_RESPONSE_MISMATCH"),
        ("noncanonical_keys", "APPROVAL_RESPONSE_MISMATCH"),
        ("duplicate_key", "DUPLICATE_JSON_KEY"),
        ("nonfinite_json", "NONFINITE_JSON"),
        ("forged_sha", "APPROVAL_RESPONSE_MISMATCH"),
        ("non_string_approval", "APPROVAL_RESPONSE_MISMATCH"),
        ("oversized", "APPROVAL_RESPONSE_SIZE"),
    ],
)
def test_malformed_forged_and_oversized_responses_fail_closed_immediately(tmp_path, case, expected_match):
    """Covers (d) immediate fail-closed rejection on malformed, non-canonical, forged, oversized."""
    out = tmp_path / "out"
    exchange = tmp_path / "exchange"
    out.mkdir()
    exchange.mkdir()
    proposal = {"case": case}
    sha = digest(encode(proposal))
    payloads = {
        "incomplete_json": b'{"request_sha256":"' + sha[:12].encode(),
        "invalid_utf8": b"\xff\xfe\xfd",
        "noncanonical_newline": encode({"request_sha256": sha, "approval_json": "{}"}) + b"\n",
        "noncanonical_keys": (
            f'{{"request_sha256":"{sha}","approval_json":"{{}}"}}'.encode()
        ),
        "duplicate_key": f'{{"approval_json":"{{}}","approval_json":"{{}}","request_sha256":"{sha}"}}'.encode(),
        "nonfinite_json": f'{{"approval_json":NaN,"request_sha256":"{sha}"}}'.encode(),
        "forged_sha": encode({"request_sha256": "0" * 64, "approval_json": "{}"}),
        "non_string_approval": encode({"request_sha256": sha, "approval_json": 123}),
        "oversized": b"x" * 65_537,
    }
    (exchange / f"{sha}.json").write_bytes(payloads[case])
    calls = []
    with pytest.raises(Blocked, match=expected_match):
        approval_058.exchange(exchange, out, "2/5", proposal, lambda: calls.append(1))
    # Rejected immediately without retrying (oversized before post-read checkpoint; others after).
    assert len(calls) == (1 if case == "oversized" else 2)


def test_tampered_and_expired_approvals_fail_closed(tmp_path, caplog):
    """Covers (d) tampered approval_json and expired approval rejection on both C and D sides."""
    from v3.rton.empirical.phase2_050.model.test_model_050 import sample

    prefix, source = sample(kind=model.REAL_KIND)
    validated = model.validate_prefix(prefix, source)
    bundle = model.build_bundle(validated, "2/5", checkpoint=lambda: None)
    now = int(time())
    good_approval = model.approval_payload(bundle, issued_at=now - 5, expires_at=now + 20)
    good_sha = model.digest(good_approval)

    # C-side: tampered inner approval_json fails closed even if outer exchange envelope matches.
    world_sha = model.digest(bundle.world_json)
    tampered_approval = good_approval.replace(world_sha, "0" * 64)
    tampered_sha = model.digest(tampered_approval)
    with pytest.raises(ValueError, match="APPROVAL_BINDING_MISMATCH"):
        model.evaluate(
            bundle,
            tampered_approval,
            trusted_approval_sha256=tampered_sha,
            now=now,
            checkpoint=lambda: None,
            emit=lambda *_args: None,
        )
    tampered_cap_approval = good_approval.replace('"max_pair_checks":576', '"max_pair_checks":1')

    # C-side: expired approval fails closed.
    expired_approval = model.approval_payload(bundle, issued_at=now - 20, expires_at=now - 1)
    expired_sha = model.digest(expired_approval)
    with pytest.raises(ValueError, match="APPROVAL_STALE_OR_PREMATURE"):
        model.evaluate(bundle, expired_approval, trusted_approval_sha256=expired_sha, now=now)

    # Verify evaluate_horizon rejects tampered & expired approvals returned via exchange.
    from v3.rton.empirical.phase2_051.pilot import worker_051

    anchor_dir = tmp_path / "anchor"
    exchange = tmp_path / "exchange"
    anchor_dir.mkdir()
    exchange.mkdir()
    receipt = {
        "rows": [[1, f["source_frame_id"], i * 40_000, "a" * 64, 100] for i, f in enumerate(prefix["frames"])],
        "logical_bytes": 800,
        "session_logical_bytes": 800,
    }
    receipt_sha = digest(encode(receipt))
    common_req = {
        "run_id": "d" * 32,
        "admission_sha256": "e" * 64,
        "selection_sha256": "f" * 64,
        "rank_sha256": "1" * 64,
        "anchor": [1, 280_000, 907],
        "prefix_sha256": model.digest(validated.prefix_json),
        "exchange": str(exchange),
        "deadline_monotonic": monotonic() + 30.0,
    }
    proposal_template = {
        "schema": "rton.empirical.pilot_proposal.v051",
        "run_id": common_req["run_id"],
        "admission_sha256": common_req["admission_sha256"],
        "selection_sha256": common_req["selection_sha256"],
        "rank_sha256": common_req["rank_sha256"],
        "anchor": common_req["anchor"],
        "prefix_sha256": common_req["prefix_sha256"],
        "prefix": prefix,
        "prefix_receipt": receipt,
        "prefix_receipt_sha256": receipt_sha,
        "horizon_s": "2/5",
        "world_json": bundle.world_json,
        "candidate_json": bundle.candidate_json,
        "max_pair_checks": 576,
        "max_block_checks": 1152,
        "deadline_monotonic": common_req["deadline_monotonic"],
    }
    req_sha = digest(encode(proposal_template))
    original_exchange = worker_051.exchange
    worker_051.exchange = approval_058.exchange
    try:
        # Expired approval via exchange
        atomic_write_json(exchange / f"{req_sha}.json", {"request_sha256": req_sha, "approval_json": expired_approval})
        with pytest.raises(Blocked, match="APPROVAL_EXPIRY_OUTSIDE_ANCHOR"):
            worker_051.evaluate_horizon(common_req, model, validated, prefix, receipt, receipt_sha, "2/5", anchor_dir, lambda: None)

        # Tampered world digest in approval_json via exchange
        (anchor_dir / "2_5_request.json").unlink()
        (exchange / f"{req_sha}.json").unlink()
        atomic_write_json(exchange / f"{req_sha}.json", {"request_sha256": req_sha, "approval_json": tampered_approval})
        with pytest.raises(Blocked, match="APPROVAL_BINDING_MISMATCH"):
            worker_051.evaluate_horizon(common_req, model, validated, prefix, receipt, receipt_sha, "2/5", anchor_dir, lambda: None)

        # Tampered max_pair_checks in approval_json via exchange
        (anchor_dir / "2_5_request.json").unlink()
        (exchange / f"{req_sha}.json").unlink()
        atomic_write_json(exchange / f"{req_sha}.json", {"request_sha256": req_sha, "approval_json": tampered_cap_approval})
        with pytest.raises(Blocked, match="APPROVAL_CAP_MISMATCH"):
            worker_051.evaluate_horizon(common_req, model, validated, prefix, receipt, receipt_sha, "2/5", anchor_dir, lambda: None)
    finally:
        worker_051.exchange = original_exchange

    # D-side responder_058: expired deadline, tampered world_json, and incomplete JSON are rejected.
    d_anchor = tmp_path / "d_anchor"
    d_exchange = tmp_path / "d_exchange"
    d_anchor.mkdir()
    d_exchange.mkdir()
    frozen_row = {"rank_sha256": common_req["rank_sha256"], "anchor": common_req["anchor"], "prefix_sha256": common_req["prefix_sha256"]}
    loop = ResponderLoop(
        exchange_dir=d_exchange,
        anchor_dirs=d_anchor,
        source=source,
        selection_rows=frozen_row,
        frozen_receipts=receipt,
        admission_sha256=common_req["admission_sha256"],
        selection_sha256=common_req["selection_sha256"],
    )
    with caplog.at_level(logging.INFO):
        # 1) Expired request deadline
        atomic_write_json(d_anchor / "2_5_request.json", {**proposal_template, "deadline_monotonic": monotonic() - 5.0})
        # 2) Tampered world_json
        atomic_write_json(d_anchor / "1_1_request.json", {**proposal_template, "world_json": bundle.world_json + " "})
        # 3) Truncated/incomplete request file (and an unrelated .pending file ignored)
        (d_anchor / "2_1_request.json").write_bytes(b'{"schema":')
        (d_anchor / "2_1_request.pending").write_bytes(b"ignored")
        processed = loop.poll_once()

    assert processed == 3
    assert loop.summary()["approved"] == 0
    assert loop.summary()["rejected"] == 3
    assert loop.summary()["rejections"]["PROPOSAL_DEADLINE"] == 1
    assert not list(d_exchange.iterdir())
    assert good_sha
    # Ensure no player IDs or coordinates were logged.
    for pid in prefix["roster"]:
        assert pid not in caplog.text


def test_timeout_deadline_abort_preserves_unknown_in_journal(tmp_path):
    """Covers (e) per-anchor timeout abort during approval wait preserving UNKNOWN in 043 replay."""
    ctx = _setup_selection(tmp_path, frame_end=180)
    rank = ctx["selected"]["primary"][0]
    row = next(r for r in ctx["selected"]["records"] if r["rank_sha256"] == rank)
    anchor_dir = ctx["out"] / rank
    anchor_dir.mkdir()

    # Approve only the first horizon ("2/5"), then stop so "1/1" blocks waiting until deadline.
    loop = ResponderLoop(
        exchange_dir=ctx["exchange"],
        anchor_dirs=anchor_dir,
        source=ctx["source"].binding,
        selection_rows=row,
        frozen_receipts=ctx["receipts"],
        admission_sha256=ctx["permission"]["admission_sha256"],
        selection_sha256=ctx["selection"]["selection_sha256"],
        max_requests=1,
    )
    thread = Thread(target=loop.run, daemon=True)
    thread.start()
    try:
        start = monotonic()
        ledger, runtime = run_stage(
            {
                **ctx["permission"],
                "task": "tactics",
                "anchor": row["anchor"],
                "prefix_sha256": row["prefix_sha256"],
                "rank_sha256": rank,
                "selection_sha256": ctx["selection"]["selection_sha256"],
                "run_id": "e" * 32,
                "exchange": str(ctx["exchange"]),
            },
            anchor_dir,
            start,
            start + 4.5,
            start + 4.5,
            worker_module=WORKER,
        )
    finally:
        thread.join(timeout=3)

    assert loop.summary() == {"approved": 1, "rejected": 0, "rejections": {}}
    assert runtime["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    assert runtime["job_stats"]["active_processes"] == 0
    assert (anchor_dir / "2_5_request.json").exists()
    assert (anchor_dir / "1_1_request.json").exists()

    replayed, _ = replay_journal(
        anchor_dir / "tactics.journal",
        ledger.summary()["durable_journal_sha256"],
        allowed_horizons=HZ,
        expected_caps=(576, 1152),
    )
    reports = horizon_reports(replayed, runtime["cap_reason"])
    assert reports["2/5"]["complete"] is True
    assert reports["1/1"]["complete"] is False
    assert reports["1/1"]["admitted"] is False
    assert reports["1/1"]["partial"] is True
    for key in ("E", "R", "joint_E", "relaxed_E"):
        assert reports["1/1"]["status_counts"][key].get("UNKNOWN", 0) > 0
    assert reports["2/1"]["complete"] is False
    assert reports["2/1"]["universe_state"] == "NOT_YET_GENERATED"


def test_atomic_write_replace_retry_and_responder_error_isolation(tmp_path, monkeypatch):
    """Covers publication replace PermissionError recovery and exhausted read isolation."""
    from v3.rton.empirical.phase2_050.model.test_model_050 import sample

    target = tmp_path / "pub.json"
    real_replace = Path.replace
    attempts = {"replace": 0}

    def flaky_replace(self, dst):
        if dst == target:
            attempts["replace"] += 1
            if attempts["replace"] <= 2:
                raise PermissionError(13, "Sharing violation on replace", str(dst), 32)
        return real_replace(self, dst)

    monkeypatch.setattr(Path, "replace", flaky_replace)
    sha = atomic_write_json(target, {"ok": True}, transient_retry_s=1.0, poll_s=0.005)
    assert attempts["replace"] == 3
    assert sha == digest(target.read_bytes())
    assert not list(tmp_path.glob("*.pending*"))
    monkeypatch.undo()

    # Persistent replace failure past deadline cleans pending and fails closed.
    def fail_replace(self, dst):
        raise PermissionError(13, "Persistent replace denial", str(dst), 5)

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(PermissionError):
        atomic_write_json(tmp_path / "blocked.json", {"ok": False}, transient_retry_s=0.02, poll_s=0.005)
    assert not list(tmp_path.glob("*.pending*"))
    monkeypatch.undo()

    # Exhausted read_request_bytes PermissionError on anchor0 must NOT escape or strand anchor1.
    prefix, source = sample(kind=model.REAL_KIND)
    validated = model.validate_prefix(prefix, source)
    bundle = model.build_bundle(validated, "2/5", checkpoint=lambda: None)
    prefix_sha = model.digest(validated.prefix_json)
    anchor = [1, 280_000, 907]
    receipt = {
        "rows": [[1, frame["source_frame_id"], i * 40_000, "a" * 64, 100] for i, frame in enumerate(prefix["frames"])],
        "logical_bytes": 800,
        "session_logical_bytes": 800,
    }
    ranks = ["a" * 64, "b" * 64]
    a0, a1 = tmp_path / ranks[0], tmp_path / ranks[1]
    ex_dir = tmp_path / "ex"
    a0.mkdir()
    a1.mkdir()
    ex_dir.mkdir()
    selection_rows = {
        r: {"rank_sha256": r, "anchor": anchor, "prefix_sha256": prefix_sha}
        for r in ranks
    }
    base_req = {
        "schema": "rton.empirical.pilot_proposal.v051",
        "run_id": "1" * 32,
        "anchor": anchor,
        "admission_sha256": "e" * 64,
        "selection_sha256": "f" * 64,
        "prefix_sha256": prefix_sha,
        "prefix": prefix,
        "prefix_receipt": receipt,
        "prefix_receipt_sha256": digest(encode(receipt)),
        "horizon_s": "2/5",
        "world_json": bundle.world_json,
        "candidate_json": bundle.candidate_json,
        "max_pair_checks": 576,
        "max_block_checks": 1152,
        "deadline_monotonic": monotonic() + 20.0,
    }
    req0 = a0 / "2_5_request.json"
    req1 = a1 / "2_5_request.json"
    atomic_write_json(req0, {**base_req, "rank_sha256": ranks[0]})
    req1_sha = atomic_write_json(req1, {**base_req, "rank_sha256": ranks[1]})

    real_open = Path.open

    def deny_req0(self, mode="r", *args, **kwargs):
        if self == req0 and "rb" in mode:
            raise PermissionError(13, "Exhausted request read", str(self), 5)
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", deny_req0)
    loop = ResponderLoop(
        exchange_dir=ex_dir,
        anchor_dirs=[a0, a1],
        source=source,
        selection_rows=selection_rows,
        frozen_receipts=receipt,
        admission_sha256="e" * 64,
        selection_sha256="f" * 64,
        transient_retry_s=0.02,
        poll_s=0.005,
        max_requests=2,
    )
    summary = loop.run(timeout_s=2.0)
    assert summary["approved"] == 1
    assert summary["rejected"] == 1
    assert summary["rejections"] == {"PermissionError": 1}
    assert (ex_dir / f"{req1_sha}.json").is_file()


def fixture_adapter(request, checkpoint):
    from v3.rton.empirical.phase2_050.model import model_050
    from v3.rton.empirical.phase2_051.pilot.adapter_051 import Adapter, access_spec

    index = Path(request["index"])
    if index.name != "index" or not (index.parent / "fixture.xml").is_file():
        raise Blocked("TEST_FIXTURE_PROVENANCE_REQUIRED")
    source = load_index(
        index,
        trusted_manifest_sha256=request["manifest"],
        trusted_access_sha256=request["access_sha256"],
    )
    checkpoint()
    adapter = Adapter.__new__(Adapter)
    adapter.index, adapter.access, adapter.model = source, access_spec(request), model_050
    adapter.binding = source.binding
    return adapter


def _install_worker_exchange():
    from v3.rton.empirical.phase2_051.pilot import worker_051

    transient_env = os.getenv(_ENV_TRANSIENT)
    persistent_env = os.getenv(_ENV_PERSISTENT)
    if transient_env or persistent_env:
        real_open = Path.open
        counts = {}
        limit = int(transient_env) if transient_env else None
        retry_override = float(persistent_env) if persistent_env else None

        def fault_open(self, mode="r", *args, **kwargs):
            if "rb" in mode and len(self.stem) == 64 and self.suffix == ".json" and self.exists():
                seen = counts.get(self, 0) + 1
                counts[self] = seen
                if persistent_env or seen <= limit:
                    raise PermissionError(13, "Simulated Windows sharing violation", str(self), 5)
            return real_open(self, mode, *args, **kwargs)

        Path.open = fault_open

        if retry_override is not None:
            def short_exchange(directory, out, horizon, proposal, checkpoint):
                return approval_058.exchange(
                    directory, out, horizon, proposal, checkpoint, transient_retry_s=retry_override, poll_s=0.005
                )

            worker_051.exchange = short_exchange
            return worker_051

    worker_051.exchange = approval_058.exchange
    return worker_051


if __name__ == "__main__":
    from v3.rton.empirical.phase2_058.acceptance.verify_058 import ENV, traced

    worker = _install_worker_exchange()
    directory = os.getenv(ENV)
    if directory:
        raise SystemExit(
            traced(lambda: worker.main(fixture_adapter), Path(directory) / f"lines_{os.getpid()}.json")
        )
    raise SystemExit(worker.main(fixture_adapter))
