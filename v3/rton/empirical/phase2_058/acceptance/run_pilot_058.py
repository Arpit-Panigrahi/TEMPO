"""Seal the 058 continuation protocol/admission/access and run independent D responder + C tactics."""
import json
import logging
import subprocess
import sys
from pathlib import Path
from time import monotonic, time

from v3.rton.empirical.phase2_050.model.model_050 import SourceBinding
from v3.rton.empirical.phase2_050.pilot.protocol_050 import digest, read_seal, seal, strict_json
from v3.rton.empirical.phase2_052.pilot.admission_052 import GOVERNANCE
from v3.rton.empirical.phase2_057.source.offline_057 import INDEX as INDEX_NAME
from v3.rton.empirical.phase2_057.source.pins_057 import HOME as HOME_057
from v3.rton.empirical.phase2_058.pilot.admission_058 import SCHEMA as ADMISSION_SCHEMA
from v3.rton.empirical.phase2_058.pilot.runner_058 import R20_PINS
from v3.rton.empirical.phase2_058.runtime.responder_058 import ResponderLoop

PHASE2_057 = Path(__file__).resolve().parents[2] / "phase2_057"
PHASE2_058 = Path(__file__).resolve().parent.parent
ACC_058 = PHASE2_058 / "acceptance"
PILOT_RUN_057 = PHASE2_057 / "acceptance" / "pilot_run_057"
PILOT_RUN_058 = ACC_058 / "pilot_run_058"
EXCHANGE_058 = ACC_058 / "proposal_responses_058"


def _run_responder_process(args):
    cfg = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    stop_flag = Path(cfg["stop_flag"])
    log_path = Path(cfg["log_path"])
    logging.basicConfig(
        filename=str(log_path),
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    sel, _ = read_seal(Path(cfg["selection_path"]), cfg["selection_sha256"])
    rows_by_rank = {r["rank_sha256"]: r for r in sel["records"] if r["rank_sha256"] in cfg["continuation_ranks"]}
    loop = ResponderLoop(
        exchange_dir=Path(cfg["exchange_dir"]),
        anchor_dirs=[Path(cfg["pilot_run"]) / rank for rank in cfg["continuation_ranks"]],
        source=SourceBinding(**cfg["source_binding"]),
        selection_rows=rows_by_rank,
        frozen_receipts=Path(cfg["receipts_path"]),
        admission_sha256=cfg["admission_sha256"],
        selection_sha256=cfg["selection_sha256"],
        poll_s=0.015,
        transient_retry_s=2.0,
    )
    while not stop_flag.exists():
        loop.poll_once()
        if stop_flag.exists():
            break
        from time import sleep
        sleep(0.015)
    loop.poll_once()
    Path(cfg["summary_path"]).write_text(json.dumps(loop.summary(), sort_keys=True), encoding="utf-8")
    return 0


def launch_continuation():
    ready_057_bytes = (HOME_057 / "READY_057.json").read_bytes()
    ready_057 = strict_json(ready_057_bytes)
    ready_057_sha = digest(ready_057_bytes)
    sel_bytes = (PILOT_RUN_057 / "selection.json").read_bytes()
    sel_sha = digest(sel_bytes)
    if sel_sha != R20_PINS["selection_sha256"]:
        raise RuntimeError("R20 selection digest mismatch")
    sel = strict_json(sel_bytes)

    manifest_sha = ready_057["index_manifest_sha256"]
    if manifest_sha != R20_PINS["index_manifest_sha256"]:
        raise RuntimeError("R20 manifest digest mismatch")
    index_path = (HOME_057 / INDEX_NAME).resolve()
    manifest = strict_json((index_path / "manifest.json").read_bytes())
    binding = {
        "kind": "idsse_tracking_measurement",
        "match_id": manifest["match_id"],
        "tracking_sha256": ready_057["tracking_sha256"],
        "index_sha256": manifest_sha,
        "match_fingerprint_sha256": manifest["match_fingerprint_sha256"],
    }

    PILOT_RUN_058.mkdir(exist_ok=False)
    EXCHANGE_058.mkdir(exist_ok=False)
    (PILOT_RUN_058 / "selection.json").write_bytes(sel_bytes)

    proto_doc_sha = digest((ACC_058 / "CONTINUATION_PROTOCOL_058.md").read_bytes())
    protocol = {
        "schema": "rton.empirical.continuation_protocol.v058",
        "protocol_doc_sha256": proto_doc_sha,
        "planned_primaries": 10,
        "prior_failed_rank": sel["primary"][0],
        "continuation_ranks": sel["primary"][1:],
        "prior_online_wall_s": R20_PINS["wall_s"],
        "selection_sha256": sel_sha,
        "index_manifest_sha256": manifest_sha,
        "prior_admission_path": str((PHASE2_057 / "acceptance" / "SOURCE_ADMISSION_057.json").resolve()),
        "prior_admission_sha256": R20_PINS["admission_sha256"],
        "prior_dir": str((PILOT_RUN_057 / R20_PINS["rank0"]).resolve()),
        "prior_journal_sha256": R20_PINS["journal_sha256"],
        "prior_failure_sha256": R20_PINS["failure_sha256"],
        "prior_forecast_sha256": R20_PINS["forecast_sha256"],
    }
    proto_path = ACC_058 / "CONTINUATION_PROTOCOL_058.json"
    proto_sha = seal(proto_path, protocol)

    now = int(time())
    admission = {
        "schema": ADMISSION_SCHEMA,
        "match_id": manifest["match_id"],
        "kind": "idsse_tracking_measurement",
        "index": str(index_path),
        "governance_sha256": GOVERNANCE,
        "source_marker_sha256": ready_057_sha,
        "manifest_sha256": manifest_sha,
        "source_binding": binding,
        "index_wall_s": ready_057["index_wall_s"],
        "index_source_bytes": ready_057["index_source_bytes"],
        "offline_verified": True,
        "offline_wall_s": 18.79578369995579,
        "pitch_verified": True,
        "expires_at": now + 7200,
        "checksum_resolution": "authorized_policy_resolution",
        "checksum_resolution_sha256": ready_057["policy_sha256"],
    }
    adm_path = ACC_058 / "SOURCE_ADMISSION_058.json"
    adm_sha = seal(adm_path, admission)

    rows_by_rank = {r["rank_sha256"]: r for r in sel["records"]}
    continuation_windows = [
        [rows_by_rank[r]["anchor"][0], rows_by_rank[r]["anchor"][2], rows_by_rank[r]["anchor"][1]]
        for r in sel["primary"][1:]
    ]
    access = {
        "schema": "rton.empirical.source_access.v051",
        "source": binding,
        "issued_at": now,
        "expires_at": now + 3600,
        "purposes": ["prefix"],
        "windows": {"prefix": continuation_windows},
    }
    access_path = ACC_058 / "ACCESS_TACTICS_058.json"
    access_sha = seal(access_path, access)

    stop_flag = ACC_058 / "_responder_stop_058.flag"
    stop_flag.unlink(missing_ok=True)
    resp_cfg = ACC_058 / "_responder_cfg_058.json"
    summary_path = ACC_058 / "proposal_review_058.json"
    log_path = ACC_058 / "responder_058.log"
    resp_cfg.write_text(json.dumps({
        "stop_flag": str(stop_flag),
        "log_path": str(log_path),
        "selection_path": str((PILOT_RUN_058 / "selection.json").resolve()),
        "selection_sha256": sel_sha,
        "continuation_ranks": sel["primary"][1:],
        "exchange_dir": str(EXCHANGE_058.resolve()),
        "pilot_run": str(PILOT_RUN_058.resolve()),
        "source_binding": binding,
        "receipts_path": str((PILOT_RUN_057 / "prefix_receipts.jsonl").resolve()),
        "admission_sha256": adm_sha,
        "summary_path": str(summary_path),
    }), encoding="utf-8")

    responder = subprocess.Popen(
        [sys.executable, "-B", "-m", "v3.rton.empirical.phase2_058.acceptance.run_pilot_058", "--responder", str(resp_cfg)],
        cwd=str(PHASE2_058.parents[3]),
    )
    t0 = monotonic()
    try:
        cli = subprocess.run(
            [
                sys.executable, "-B", "-m", "v3.rton.empirical.phase2_058.pilot.cli_058",
                "tactics",
                "--index", str(index_path),
                "--output", str(PILOT_RUN_058.resolve()),
                "--admission", str(adm_path.resolve()),
                "--admission-sha256", adm_sha,
                "--access", str(access_path.resolve()),
                "--access-sha256", access_sha,
                "--selection-sha256", sel_sha,
                "--exchange", str(EXCHANGE_058.resolve()),
                "--protocol", str(proto_path.resolve()),
                "--protocol-sha256", proto_sha,
            ],
            cwd=str(PHASE2_058.parents[3]),
            capture_output=True,
            timeout=1850,
        )
    finally:
        stop_flag.write_text("stop", encoding="utf-8")
        responder.wait(timeout=15)
        stop_flag.unlink(missing_ok=True)
        resp_cfg.unlink(missing_ok=True)

    wall_s = monotonic() - t0
    (ACC_058 / "tactics_058.stdout").write_bytes(cli.stdout)
    (ACC_058 / "tactics_058.stderr").write_bytes(cli.stderr)
    (ACC_058 / "tactics_exit_058.json").write_text(
        json.dumps({"exit": cli.returncode, "task": "tactics", "wall_s": wall_s}, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps({
        "cli_exit": cli.returncode,
        "responder_exit": responder.returncode,
        "wall_s": wall_s,
        "stdout": cli.stdout.decode("utf-8", errors="replace").strip(),
        "proposal_review": json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else None,
    }))
    return cli.returncode


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--responder":
        raise SystemExit(_run_responder_process(sys.argv[2:]))
    raise SystemExit(launch_continuation())
