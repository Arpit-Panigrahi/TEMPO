from pathlib import Path
from time import monotonic

import pytest

from v3.rton.empirical.phase2_050.pilot.protocol_050 import Blocked
from v3.rton.empirical.phase2_051.pilot.runner_051 import run_stage
from v3.rton.empirical.phase2_052.pilot import admission_052, cli_052

WORKER = "v3.rton.empirical.phase2_052.pilot.worker_052"
A_MARKER = "bc1eb3ad76357fb1d6274260ad47b28f9231866ebe96df13cfb4c6d1ca5048bb"


def test_actual_job_denial_and_posthoc_seal(tmp_path, capsys):
    index = tmp_path / "unopened"
    output = tmp_path / "out"
    cli = ["selection", "--index", str(index), "--output", str(output)]
    assert cli_052.main(cli) == 2
    assert "D_ADMISSION_REQUIRED" in capsys.readouterr().out
    assert not output.exists()

    def worker(**additions):
        start = monotonic()
        ledger, runtime = run_stage({"index": str(index), **additions}, output,
                                    start, start + 5, start + 5, worker_module=WORKER)
        assert runtime["job_stats"]["active_processes"] == 0
        assert runtime["job_stats"]["peak_job_memory_bytes"] <= 2**31
        assert not index.exists()
        return ledger.worker_error["detail"]

    output.mkdir()
    assert worker(task="selection") == "D_ADMISSION_REQUIRED"
    (output / "online_freeze.json").write_bytes(b"{}")
    assert worker(task="posthoc", online_sha256="0" * 64) == "SEALED_ARTIFACT_DIGEST_MISMATCH"
    assert not (output / "posthoc.jsonl").exists()


def test_early_policy_and_closure():
    policy = admission_052.verified_policy()
    assert policy["local_fingerprint_resolution"]["publisher_checksum_verified"] is False
    assert policy["tracking_allowlist"][0]["role"] == "standalone_observed_tracking_xml"


def test_unsealed_source_code(tmp_path):
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import digest
    src = tmp_path / "index_052.py"
    src.write_bytes(b"# sealed")
    hashes = {src.name: digest(b"# sealed")}
    admission_052.verify_source_code(tmp_path, hashes)
    src.write_bytes(b"# tampered")
    with pytest.raises(Blocked, match="DIGEST"):
        admission_052.verify_source_code(tmp_path, hashes)
    src.write_bytes(b"# sealed")
    (tmp_path / "injected.py").touch()
    with pytest.raises(Blocked, match="SOURCE_CODE_MAP"):
        admission_052.verify_source_code(tmp_path, hashes)




def fixture_admission(tmp_path, monkeypatch):
    from time import time
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import MATCH, digest, encode, seal

    root = tmp_path / "source"
    root.mkdir()
    index = root / "fresh" / "index"
    policy = admission_052.verified_policy()
    allowed, = policy["tracking_allowlist"]
    manifest = digest(b"fictional metadata digest")
    binding = {"kind": "idsse_tracking_measurement", "match_id": MATCH,
               "tracking_sha256": allowed["prior_local_sha256"], "index_sha256": manifest,
               "match_fingerprint_sha256": "c" * 64}
    stub = b"# Test-only sealed module stub."
    (root / "index_052.py").write_bytes(stub)
    release = {"status": "READY", "governance_sha256": admission_052.GOVERNANCE,
               "policy_sha256": admission_052.POLICY, "index_manifest_sha256": manifest,
               "files_sha256": {"index_052.py": digest(stub), "fresh/index/manifest.json": manifest}}

    monkeypatch.setattr(admission_052, "verified_policy", lambda: policy)
    monkeypatch.setattr(admission_052, "ROOT", tmp_path)
    a_marker = root / "READY_052.json"
    marker_sha = seal(a_marker, release)
    admission = {"schema": admission_052.SCHEMA, "match_id": MATCH, "kind": binding["kind"],
                 "index": str(index), "source_binding": binding, "index_wall_s": 30,
                 "index_source_bytes": allowed["stat_fingerprint"][2], "offline_wall_s": 5,
                 "offline_verified": True, "pitch_verified": True, "expires_at": int(time()) + 90,
                 "governance_sha256": admission_052.GOVERNANCE, "source_marker_sha256": marker_sha,
                 "manifest_sha256": manifest, "checksum_resolution": "authorized_policy_resolution",
                 "checksum_resolution_sha256": admission_052.POLICY}
    path = tmp_path / "admission.json"

    def request_for(**changes):
        body = encode({**admission, **changes})
        path.write_bytes(body)
        return {"admission": str(path), "admission_sha256": digest(body), "index": str(index)}

    return admission, request_for, index, a_marker, release


def test_conditional_admission_binds_release_without_opening_index(tmp_path, monkeypatch):
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import digest, encode

    admission, request_for, index, a_marker, release = fixture_admission(tmp_path, monkeypatch)
    with pytest.raises(Blocked, match="DEPENDENCY_NOT_READY"):
        a_marker.unlink()
        admission_052.verify_admission(request_for())
    a_marker.write_bytes(encode(release))
    request = request_for()
    assert admission_052.verify_admission(request) == admission
    with pytest.raises(Blocked, match="INDEX_OUTSIDE"):
        admission_052.verify_admission({**request, "index": str(tmp_path / "other")})
    with pytest.raises(Blocked, match="ABSOLUTE"):
        admission_052.verify_admission({**request, "admission": "relative.json"})
    with pytest.raises(Blocked, match="D_ADMISSION_SCHEMA"):
        admission_052.verify_admission(request_for(schema="v051"))
    with pytest.raises(Blocked, match="D_CONDITIONAL_POLICY"):
        admission_052.verify_admission(request_for(checksum_resolution="official_verified"))
    with pytest.raises(Blocked, match="ARTIFACT_DIGEST"):
        admission_052.verify_admission({**request_for(), "admission_sha256": "0" * 64})
    with pytest.raises(Blocked, match="ARTIFACT_DIGEST"):
        a_marker.write_bytes(b"{}")
        admission_052.verify_admission(request_for())
    for changes, reason in (
        ({"status": "BLOCKED"}, "DEPENDENCY_BLOCKED"),
        ({"index_manifest_sha256": "0" * 64}, "SOURCE_RELEASE_ADMISSION_MISMATCH"),
        ({"files_sha256": {}}, "SOURCE_RELEASE_ADMISSION_MISMATCH"),
    ):
        raw = encode({**release, **changes})
        a_marker.write_bytes(raw)
        with pytest.raises(Blocked, match=reason):
            admission_052.verify_admission(request_for(source_marker_sha256=digest(raw)))
    assert not index.exists()


def test_stage_access_and_cli_dispatch(tmp_path, monkeypatch, capsys):
    from time import time
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import digest, encode

    admission, request_for, index, _, _ = fixture_admission(tmp_path, monkeypatch)
    request = request_for()
    access_path = tmp_path / "access.json"
    now = int(time())
    token = {"schema": "rton.empirical.source_access.v051", "source": admission["source_binding"],
             "issued_at": now, "expires_at": now + 60, "purposes": ["rank", "prefix"],
             "windows": {"prefix": [[1, 120, 5_000_000]]}}

    def access_for(task="selection", **changes):
        raw = encode({**token, **changes})
        access_path.write_bytes(raw)
        return {**request, "task": task, "access": str(access_path), "access_sha256": digest(raw)}

    assert admission_052.stage_access(access_for(), admission)
    for changes in ({"source": {}}, {"expires_at": now}, {"expires_at": now + 120},
                    {"purposes": ["rank", "prefix", "posthoc"]}):
        with pytest.raises(Blocked, match="ACCESS_STAGE_BINDING"):
            admission_052.stage_access(access_for(**changes), admission)
    with pytest.raises(Blocked, match="ACCESS_WINDOW_SHAPE"):
        admission_052.stage_access(access_for(windows={"prefix": [[True, 120, 5_000_000]]}), admission)
    decision = {"purposes": ["posthoc"], "windows": {"posthoc": [[1, 120, 5_000_000, 400000]]},
                "decision_sha256": "a" * 64}
    posthoc = access_for("posthoc", **decision)
    with pytest.raises(Blocked, match="ACCESS_POSTHOC_DECISION"):
        admission_052.stage_access({**posthoc, "decision_sha256": "b" * 64}, admission)
    assert admission_052.stage_access({**posthoc, "decision_sha256": "a" * 64}, admission)

    def called(request, output, verified, start, *, stage_runner):
        assert verified == admission
        assert stage_runner.keywords["worker_module"] == WORKER
        assert output == tmp_path / "out"
        return {"status": "SELECTION_INCOMPLETE"}

    monkeypatch.setattr(cli_052, "run_selection", called)
    params = access_for()
    argv = ["selection", "--output", str(tmp_path / "out")]
    for name, value in params.items():
        if name != "task":
            argv.extend(["--" + name.replace("_", "-"), value])
    assert cli_052.main(argv) == 3
    assert "SELECTION_INCOMPLETE" in capsys.readouterr().out
    tactics = access_for("tactics", purposes=["prefix"])
    with pytest.raises(Blocked, match="EXCHANGE_REQUIRED"):
        cli_052.run({**tactics, "exchange": "relative"}, tmp_path / "out")
    exchange = tmp_path / "exchange"
    exchange.mkdir()
    monkeypatch.setattr(cli_052, "run_online", called)
    assert cli_052.run({**tactics, "exchange": str(exchange)}, tmp_path / "out")["status"].endswith("INCOMPLETE")
    assert not index.exists()



def test_synthetic_adapter_binding_and_index_tamper(tmp_path, monkeypatch):
    from dataclasses import asdict
    from v3.rton.empirical.phase2_052.pilot import worker_052

    root = admission_052.ROOT / "source"
    sealed = admission_052.pinned_json(root / "READY_052.json", A_MARKER)
    assert sealed["status"] == "BLOCKED"
    assert sealed["index_manifest_sha256"] is None
    admission_052.verify_source_code(root, sealed["files_sha256"])
    from v3.rton.empirical.phase2_052.source.index_052 import load_index
    from v3.rton.empirical.phase2_052.source.test_index_052 import build, fixture

    index, manifest_sha = build(tmp_path / "layout", fixture())
    index_obj = load_index(index, trusted_manifest_sha256=manifest_sha, trusted_access_sha256="a" * 64)
    assert index_obj.binding.kind == "synthetic_fixture"
    admission = {"manifest_sha256": manifest_sha, "source_binding": asdict(index_obj.binding),
                 "index_source_bytes": index_obj.manifest["source_bytes"]}
    monkeypatch.setattr(worker_052, "verify_admission", lambda req: admission)
    from time import time
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import Anchor, seal

    token = tmp_path / "access.json"
    now = int(time())
    token_sha = seal(token, {"schema": "rton.empirical.source_access.v051",
                             "source": asdict(index_obj.binding), "issued_at": now, "expires_at": now + 20,
                             "purposes": ["rank", "prefix"], "windows": {"prefix": [[1, 907, 280000]]}})
    admission["expires_at"] = now + 30
    request = {"index": str(index), "access": str(token), "access_sha256": token_sha, "task": "selection"}
    adapted = worker_052.Adapter(request, lambda: None)
    assert adapted.binding == index_obj.binding
    assert Anchor(1, 280000, 907) in tuple(adapted.clocks(lambda: None))
    _, receipt = adapted.prefix(Anchor(1, 280000, 907))
    assert receipt["rows"][-1][:3] == [1, 907, 280000]
    with pytest.raises(Blocked, match="INDEX_ADMISSION_MISMATCH"):
        monkeypatch.setattr(worker_052, "verify_admission",
                            lambda req: {**admission, "index_source_bytes": 1})
        worker_052.Adapter(request, lambda: None)

    manifest_path = index / "manifest.json"
    manifest_path.write_bytes(manifest_path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="INDEX_MANIFEST"):
        worker_052.Adapter(request, lambda: None)


def test_durable_partial_requires_independent_approval(tmp_path):
    from dataclasses import asdict
    from time import time

    from v3.rton.empirical.phase1_043.runtime.ledger_043 import replay_journal
    from v3.rton.empirical.phase2_050.model.model_050 import validate_prefix
    from v3.rton.empirical.phase2_050.pilot.metrics_050 import horizon_reports
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import HZ, digest, seal
    from v3.rton.empirical.phase2_051.pilot.test_pilot_051 import (
        WORKER as FIXTURE_WORKER, fixture_index,
    )
    from v3.rton.empirical.phase2_051.source.index_051 import load_index

    index, manifest = fixture_index(tmp_path)
    stub = load_index(index, trusted_manifest_sha256=manifest, trusted_access_sha256="0" * 64)
    assert stub.binding.kind == "synthetic_fixture"
    access, exchange, output = (tmp_path / name for name in ("access.json", "exchange", "out"))
    exchange.mkdir()
    output.mkdir()
    now = int(time())
    anchor = [1, 5_000_000, 1125]
    keys = [1, 1125, 5_000_000]
    access_sha = seal(access, {"schema": "rton.empirical.source_access.v051",
                              "source": asdict(stub.binding), "issued_at": now, "expires_at": now + 30,
                              "purposes": ["prefix"], "windows": {"prefix": [keys]}})
    stub = load_index(index, trusted_manifest_sha256=manifest, trusted_access_sha256=access_sha)
    prefix, _ = stub.read_prefix(access.read_bytes(), period=1, cutoff_us=anchor[1], source_frame_id=anchor[2])
    prefix_sha = digest(validate_prefix(prefix, stub.binding).prefix_json.encode())
    start = monotonic()
    ledger, runtime = run_stage(
        {"task": "tactics", "index": str(index), "manifest": manifest, "out": str(output),
         "anchor": anchor, "rank_sha256": "a" * 64, "prefix_sha256": prefix_sha,
         "admission_sha256": "b" * 64, "selection_sha256": "c" * 64, "run_id": "d" * 32,
         "access": str(access), "access_sha256": access_sha, "exchange": str(exchange)},
        output, start, start + 5, start + 5, worker_module=FIXTURE_WORKER)
    assert runtime["cap_reason"] == "PER_ANCHOR_WALLTIME_CAP_EXCEEDED"
    assert runtime["job_stats"]["active_processes"] == 0
    assert (output / "2_5_request.json").is_file()
    replayed, events = replay_journal(output / "tactics.journal",
                                      ledger.summary()["durable_journal_sha256"], allowed_horizons=HZ)
    assert not any(events.values())
    horizons = horizon_reports(replayed, runtime["cap_reason"])
    assert not any(h["complete"] for h in horizons.values())
