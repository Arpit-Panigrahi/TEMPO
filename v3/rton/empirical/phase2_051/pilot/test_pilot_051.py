from pathlib import Path

import pytest

from v3.rton.empirical.phase2_050.pilot.protocol_050 import Anchor, Blocked, digest, encode
from v3.rton.empirical.phase2_051.pilot.admission_051 import verify_admission
from v3.rton.empirical.phase2_051.pilot.approval_051 import response_for
from v3.rton.empirical.phase2_051.pilot.selection_051 import freeze


def test_missing_real_admission_does_not_open_any_source(tmp_path):
    with pytest.raises(Blocked, match="D_ADMISSION_REQUIRED"):
        verify_admission({"index": str(tmp_path / "forbidden")})


def test_exact_response_and_tamper():
    sha = digest(b"request")
    raw = encode({"request_sha256": sha, "approval_json": "{}"})
    assert response_for(raw, sha) == ("{}", digest(b"{}"))
    with pytest.raises(Blocked, match="APPROVAL_RESPONSE"):
        response_for(raw, "0" * 64)
    with pytest.raises(Blocked, match="APPROVAL_RESPONSE"):
        response_for(raw + b"\n", sha)


def test_grid_order_roles_and_budget():
    clocks = [Anchor(1, i * 5_000_000, 100 + i) for i in range(24)]
    result = freeze("synthetic_mini", clocks, lambda a, remaining: ("eligible", 5, "a" * 64),
                    deadline=float("inf"), byte_limit=1000)
    ranks = sorted(digest(f"3504|synthetic_mini|1|{a.source_frame_id}".encode()) for a in clocks)
    assert result["primary"] == ranks[:10]
    assert result["reserve"] == ranks[10:20]
    assert result["logical_bytes"] == 120
    partial = freeze("synthetic_mini", clocks, lambda a, remaining: ("eligible", 5, "a" * 64),
                     deadline=float("inf"), byte_limit=4)
    assert not partial["complete"]
    assert partial["primary"] == []


def test_receipt_causal_and_future():
    from v3.rton.empirical.phase2_051.pilot.adapter_051 import verify_receipt
    anchor = Anchor(1, 100_000, 9)
    record = {"logical_bytes": 28, "rows": [[1, 9, 100_000, "a" * 64, 28]]}
    assert verify_receipt(record, anchor) == digest(encode(record))
    with pytest.raises(Blocked, match="RECEIPT_MISMATCH"):
        verify_receipt({**record, "logical_bytes": 30}, anchor)
    with pytest.raises(Blocked, match="RECEIPT_CUTOFF"):
        verify_receipt(record, anchor, horizon=400_000)
    future = {"logical_bytes": 28, "rows": [[1, 10, 140_000, "a" * 64, 28]]}
    assert verify_receipt(future, anchor, horizon=400_000) == digest(encode(future))


def fixture_index(tmp_path):
    from datetime import datetime, timedelta, timezone
    from time import monotonic
    from v3.rton.empirical.phase2_051.source.index_051 import build_fixture

    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    parts = ['<PutDataRequest><Positions>']
    for team in ("H", "A", "BALL"):
        for slot in range(1 if team == "BALL" else 11):
            parts.append(f'<FrameSet GameSection="firstHalf" TeamId="{team}" PersonId="{team}{slot}">')
            for i in (0, *range(118, 176)):
                instant = (start + timedelta(milliseconds=i * 40)).isoformat()
                ball = ' Z="0.1" BallStatus="1"' if team == "BALL" else ""
                parts.append(f'<Frame N="{1000+i}" T="{instant}" X="{slot * 8}" Y="{30 if team == "A" else 0}"{ball}/>')
            parts.append("</FrameSet>")
    raw = ("".join(parts) + "</Positions></PutDataRequest>").encode()
    source, index = tmp_path / "fixture.xml", tmp_path / "index"
    source.write_bytes(raw)
    manifest = build_fixture(source, index, {"H": "home", "A": "away"}, (),
                             expected_sha256=digest(raw), byte_limit=2**20, deadline=monotonic() + 10)
    return index, manifest


WORKER = "v3.rton.empirical.phase2_051.pilot.test_pilot_051"


def fixture_adapter(request, checkpoint):
    from v3.rton.empirical.phase2_050.model import model_050
    from v3.rton.empirical.phase2_051.pilot.adapter_051 import Adapter, access_spec
    from v3.rton.empirical.phase2_051.source.index_051 import load_index
    index = Path(request["index"])
    if index.name != "index" or not (index.parent / "fixture.xml").is_file():
        raise Blocked("TEST_FIXTURE_PROVENANCE_REQUIRED")
    source = load_index(index, trusted_manifest_sha256=request["manifest"],
                        trusted_access_sha256=request["access_sha256"])
    if source.binding.kind != "synthetic_fixture":
        raise Blocked("TEST_FIXTURE_PROVENANCE_REQUIRED")
    checkpoint()
    adapter = Adapter.__new__(Adapter)
    adapter.index, adapter.access, adapter.model = source, access_spec(request), model_050
    adapter.binding = source.binding
    return adapter


def test_actual_job_full_pilot(tmp_path):
    from dataclasses import asdict
    from fractions import Fraction
    from threading import Event, Thread
    from time import monotonic, time
    from v3.rton.empirical.phase2_050.model import model_050 as model
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import HZ, read_seal, seal, strict_json
    from v3.rton.empirical.phase2_051.pilot.runner_051 import run_stage, run_selection, run_online, run_posthoc
    from v3.rton.empirical.phase2_051.source.index_051 import load_index
    from v3.rton.empirical.phase2_050.pilot.runner_050 import read_stage

    index, manifest = fixture_index(tmp_path)
    source = load_index(index, trusted_manifest_sha256=manifest, trusted_access_sha256="0" * 64)
    out, exchange_root = tmp_path / "out", tmp_path / "exchange"
    exchange_root.mkdir()
    anchor = [1, 5_000_000, 1125]
    prefix_keys = [1, 1125, 5_000_000]
    base = {"index": str(index), "manifest": manifest, "admission_sha256": "0" * 64}
    binding = asdict(source.binding)
    issued = int(time())

    def access_for(purpose, windows, **extra):
        path = tmp_path / f"{purpose[0]}.json"
        sha = seal(path, {"schema": "rton.empirical.source_access.v051", "source": binding,
                          "issued_at": issued, "expires_at": issued + 200, "purposes": purpose,
                          "windows": windows, **extra})
        return {**base, "access": str(path), "access_sha256": sha}

    def stage_at(request, directory, start, deadline, total):
        ledger, runtime = run_stage(request, directory, start, deadline, total, worker_module=WORKER)
        assert runtime["job_stats"]["active_processes"] == 0
        assert runtime["job_stats"]["peak_job_memory_bytes"] <= 2**31
        assert runtime["cap_reason"] is None, runtime
        return ledger, runtime

    permission = access_for(["rank", "prefix"], {"prefix": [[1, 1000, 0], prefix_keys]})
    admission = {"match_id": source.binding.match_id, "source_binding": binding,
                 "index_wall_s": 1, "offline_wall_s": 1, "index_source_bytes": source.manifest["source_bytes"]}
    selection = run_selection({**permission, "task": "selection"}, out, admission, monotonic(),
                              stage_runner=stage_at)
    selection_sha = selection["selection_sha256"]
    selected, _ = read_seal(out / "selection.json", selection_sha)
    rank, = selected["primary"]
    match = next(row for row in selected["records"] if row["rank_sha256"] == rank)
    assert match["anchor"] == anchor
    assert selected["checked"] == 2
    assert selected["source"]["kind"] == "synthetic_fixture"
    assert selected["logical_bytes"] > 0
    anchor_out = out / rank
    stop, failures, verified = Event(), [], []

    def responder():
        try:
            while not stop.wait(0.015) and len(verified) < 3:
                for path in sorted(anchor_out.glob("*_request.json")):
                    if path in verified:
                        continue
                    raw = path.read_bytes()
                    request = strict_json(raw)
                    assert request["prefix_receipt_sha256"] == digest(encode(request["prefix_receipt"]))
                    assert request["selection_sha256"] == selection_sha
                    checked = model.validate_prefix(request["prefix"], source.binding)
                    assert request["prefix_sha256"] == model.digest(checked.prefix_json)
                    expected = model.build_bundle(checked, request["horizon_s"])
                    assert request["world_json"] == expected.world_json
                    assert request["candidate_json"] == expected.candidate_json
                    now = int(time())
                    approval = model.approval_payload(expected, issued_at=now, expires_at=now + 30)
                    request_sha = digest(raw)
                    pending = exchange_root / f"{request_sha}.pending"
                    seal(pending, {"request_sha256": request_sha, "approval_json": approval})
                    pending.rename(pending.with_suffix(".json"))
                    verified.append(path)
        except BaseException as exc:
            failures.append(exc)

    responder_thread = Thread(target=responder, daemon=True)
    responder_thread.start()
    try:
        online = run_online({**permission, "task": "tactics", "selection_sha256": selection_sha,
                             "exchange": str(exchange_root)}, out, admission, monotonic(),
                            stage_runner=stage_at)
    finally:
        stop.set()
        responder_thread.join(timeout=2)
    assert not failures
    assert len(verified) == 3
    assert online["complete_nonempty_anchors"] == 1
    online_sha = online["online_sha256"]
    windows = [[*prefix_keys, int(Fraction(h) * 1_000_000)] for h in HZ]
    decision = tmp_path / "decision.json"
    decision_sha = seal(decision, {"schema": "rton.empirical.source_posthoc_decision.v051",
                                   "source": binding, "online_sha256": online_sha, "windows": windows})
    post = run_posthoc({**access_for(["posthoc"], {"posthoc": windows}, decision_sha256=decision_sha),
                        "task": "posthoc", "online_sha256": online_sha,
                        "decision": str(decision), "decision_sha256": decision_sha},
                       out, admission, monotonic(), stage_runner=stage_at)
    result, _ = read_seal(out / "posthoc.json", post["posthoc_sha256"])
    assert len(result["windows"]) == 3
    assert all(w["ADE"]["paired_players"] == 22 and w["FDE"]["cv_m"] == 0 for w in result["windows"])

    from v3.rton.empirical.phase2_050.pilot.metrics_050 import horizon_reports
    from v3.rton.empirical.phase1_043.runtime.ledger_043 import replay_journal
    capped, empty_exchange = tmp_path / "capped", tmp_path / "empty_exchange"
    capped.mkdir()
    empty_exchange.mkdir()
    start = monotonic()
    ledger, runtime = run_stage(
        {**permission, "task": "tactics", "anchor": anchor, "rank_sha256": rank,
         "prefix_sha256": match["prefix_sha256"], "selection_sha256": selection_sha,
         "run_id": "capped_fixture", "exchange": str(empty_exchange)},
        capped, start, start + 4, start + 4, worker_module=WORKER,
    )
    assert runtime["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    assert runtime["job_stats"]["active_processes"] == 0
    replayed, events = replay_journal(
        capped / "tactics.journal", ledger.summary()["durable_journal_sha256"], allowed_horizons=HZ,
    )
    horizons = horizon_reports(replayed, runtime["cap_reason"])
    assert not any(events.values())
    assert not any(row["complete"] for row in horizons.values())
    assert (capped / "2_5_request.json").exists()




def test_cli_and_real_worker_denial(tmp_path, capsys):
    from time import monotonic
    from v3.rton.empirical.phase2_051.pilot.cli_051 import main
    from v3.rton.empirical.phase2_051.pilot.runner_051 import disjoint, run_stage
    assert main(["selection", "--index", str(tmp_path / "missing"), "--output", str(tmp_path / "deny")]) == 2
    assert "D_ADMISSION_REQUIRED" in capsys.readouterr().out
    assert not (tmp_path / "deny").exists()
    with pytest.raises(Blocked, match="DISJOINT"):
        disjoint(tmp_path, tmp_path / "sub")
    start = monotonic()
    ledger, result = run_stage({"task": "selection", "index": str(tmp_path / "missing")},
                               tmp_path, start, start + 5, start + 5)
    assert ledger.worker_error["detail"] == "D_ADMISSION_REQUIRED"
    assert result["job_stats"]["active_processes"] == 0
    assert not (tmp_path / "missing").exists()
    _, stopped = run_stage({"task": "posthoc"}, tmp_path, start, start - 1, start - 1)
    assert stopped["worker_spawned"] is False
    posthoc = tmp_path / "posthoc"
    posthoc.mkdir()
    (posthoc / "online_freeze.json").write_bytes(b"{}")
    start = monotonic()
    ledger, runtime = run_stage({"task": "posthoc", "online_sha256": "0" * 64},
                                posthoc, start, start + 5, start + 5)
    assert ledger.worker_error["detail"] == "SEALED_ARTIFACT_DIGEST_MISMATCH"
    assert runtime["job_stats"]["active_processes"] == 0
    assert not (posthoc / "posthoc.jsonl").exists()


def test_admission_shape_identity_and_tamper(tmp_path):
    from time import time
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import seal
    from v3.rton.empirical.phase2_051.pilot.admission_051 import validate_admission
    sha = "d" * 64
    source = {"kind": "idsse_tracking_measurement", "match_id": "DFL-MAT-J03WMX",
              "tracking_sha256": sha, "index_sha256": sha, "match_fingerprint_sha256": sha}
    good = {"schema": "rton.empirical.source_admission.v051", "index": str(tmp_path.resolve()),
            "kind": source["kind"], "match_id": source["match_id"], "source_binding": source,
            "governance_sha256": sha, "source_marker_sha256": sha, "manifest_sha256": sha,
            "index_wall_s": 120, "offline_wall_s": 60, "index_source_bytes": 100,
            "offline_verified": True, "pitch_verified": True, "expires_at": int(time()) + 60,
            "checksum_resolution_sha256": sha, "checksum_resolution": "official_verified"}
    validate_admission(good, tmp_path)
    changes = [
        ("schema", "other", "IDENTITY"),
        ("index", str(tmp_path / "other"), "INDEX_PATH"),
        ("source_binding", {}, "BINDING"),
        ("manifest_sha256", "x", "BINDING"),
        ("governance_sha256", "x", "DIGEST"),
        ("checksum_resolution", "local_only", "BL2_CHECKSUM"),
        ("offline_verified", False, "VERIFICATION"),
        ("expires_at", 0, "EXPIRY"),
        ("index_wall_s", 601, "BUDGET"),
        ("offline_wall_s", 1080, "BUDGET"),
    ]
    for field, value, reason in changes:
        with pytest.raises(Blocked, match=reason):
            validate_admission({**good, field: value}, tmp_path)
    with pytest.raises(Blocked, match="SCHEMA"):
        validate_admission({}, tmp_path)
    path = tmp_path / "admission.json"
    seal(path, good)
    req = {"index": str(tmp_path), "admission": str(path), "admission_sha256": "0" * 64}
    with pytest.raises(Blocked, match="DIGEST_MISMATCH"):
        verify_admission(req)


def test_approval_wait_uses_checkpoint(tmp_path):
    from v3.rton.empirical.phase2_051.pilot.approval_051 import exchange
    parent, mailbox = tmp_path / "out", tmp_path / "exchange"
    parent.mkdir()
    mailbox.mkdir()
    checkpoints = iter([None, None])

    def cap():
        if next(checkpoints, "expired") == "expired":
            raise TimeoutError("deadline")

    with pytest.raises(TimeoutError, match="deadline"):
        exchange(mailbox, parent, "2/1", {"synthetic_fixture": True}, cap)
    assert (parent / "2_1_request.json").exists()
    assert not list(mailbox.iterdir())


def test_sealed_governance_and_blocked_source_deny_before_index(tmp_path):
    from time import time
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import read_seal, seal, strict_json
    from v3.rton.empirical.phase2_051.pilot.admission_051 import BASE, marker, verify_model, verify_source_code
    governance_sha = "7818831d266be586ec1d390f08ab12a26b4a2b9c2fcede62027a09cc5c3e0027"
    source_sha = "a407a0d7a80031ce4953d8bf911f9c7e6127c6d8e52244cb9862f69f558209c7"
    pinned = BASE / "source" / "READY_051.json"
    raw = pinned.read_bytes()
    assert digest(raw) == source_sha
    source_marker = strict_json(raw)
    assert source_marker["status"] == "BLOCKED"
    assert source_marker["index_manifest_sha256"] is None
    verify_source_code(source_marker)
    verify_model()
    assert marker("governance", governance_sha)["phase1_formal_status"] == "PASS"
    with pytest.raises(Blocked, match="DIGEST_MISMATCH"):
        marker("source", "0" * 64)

    index = tmp_path / "absent_index"
    binding = {"kind": "idsse_tracking_measurement", "match_id": "DFL-MAT-J03WMX",
               "tracking_sha256": "d3dd92e509421a6466acb0a083c009035f1751bc5fd9ef42ffa8f20d01cf7d49",
               "index_sha256": "f" * 64, "match_fingerprint_sha256": "e" * 64}
    # Metadata-only denial canary. There is no backing record or index for this binding.
    path = tmp_path / "admission.json"
    digest_ = seal(path, {"schema": "rton.empirical.source_admission.v051", "index": str(index),
                          "match_id": binding["match_id"], "kind": binding["kind"], "source_binding": binding,
                          "governance_sha256": governance_sha, "source_marker_sha256": source_sha,
                          "manifest_sha256": binding["index_sha256"], "index_wall_s": 1,
                          "offline_wall_s": 1, "index_source_bytes": 418524833, "offline_verified": True,
                          "pitch_verified": True, "expires_at": int(time()) + 60,
                          "checksum_resolution": "authorized_policy_resolution",
                          "checksum_resolution_sha256": "c" * 64})
    read_seal(path, digest_)
    with pytest.raises(Blocked, match="DEPENDENCY_NOT_READY:source"):
        verify_admission({"admission": str(path), "admission_sha256": digest_, "index": str(index)})
    assert not index.exists()


if __name__ == "__main__":
    import os
    from v3.rton.empirical.phase2_051.pilot.verify_051 import ENV, traced
    def fixture_main():
        from v3.rton.empirical.phase2_051.pilot.worker_051 import main
        return main(fixture_adapter)

    directory = os.getenv(ENV)
    if directory:
        raise SystemExit(traced(fixture_main, Path(directory) / f"lines_{os.getpid()}.json"))
    raise SystemExit(fixture_main())
