"""Seal POSTHOC_DECISION_058 + ACCESS_POSTHOC_058 and run the <=5 min 058 posthoc stage."""
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path
from time import monotonic, time

from v3.rton.empirical.phase2_050.pilot.protocol_050 import HZ, digest, read_seal, seal, strict_json
from v3.rton.empirical.phase2_057.source.offline_057 import INDEX as INDEX_NAME
from v3.rton.empirical.phase2_057.source.pins_057 import HOME as HOME_057

PHASE2_058 = Path(__file__).resolve().parent.parent
ACC_058 = PHASE2_058 / "acceptance"
PILOT_RUN_058 = ACC_058 / "pilot_run_058"


def run():
    adm_path = ACC_058 / "SOURCE_ADMISSION_058.json"
    adm_bytes = adm_path.read_bytes()
    adm_sha = digest(adm_bytes)
    admission = strict_json(adm_bytes)

    report_path = PILOT_RUN_058 / "online_report.json"
    report = strict_json(report_path.read_bytes())
    online_sha = report["online_sha256"]
    online, _ = read_seal(PILOT_RUN_058 / "online_freeze.json", online_sha)

    windows = [
        [item["anchor"][0], item["anchor"][2], item["anchor"][1], int(Fraction(h) * 1_000_000)]
        for item in online["anchors"]
        for h in HZ
    ]
    decision = {
        "schema": "rton.empirical.source_posthoc_decision.v051",
        "source": admission["source_binding"],
        "online_sha256": online_sha,
        "windows": windows,
    }
    decision_path = ACC_058 / "POSTHOC_DECISION_058.json"
    decision_sha = seal(decision_path, decision)

    now = int(time())
    expires = min(now + 600, admission["expires_at"])
    access = {
        "schema": "rton.empirical.source_access.v051",
        "source": admission["source_binding"],
        "issued_at": now,
        "expires_at": expires,
        "purposes": ["posthoc"],
        "windows": {"posthoc": windows},
        "decision_sha256": decision_sha,
    }
    access_path = ACC_058 / "ACCESS_POSTHOC_058.json"
    access_sha = seal(access_path, access)

    index_path = (HOME_057 / INDEX_NAME).resolve()
    t0 = monotonic()
    cli = subprocess.run(
        [
            sys.executable, "-B", "-m", "v3.rton.empirical.phase2_058.pilot.cli_058",
            "posthoc",
            "--index", str(index_path),
            "--output", str(PILOT_RUN_058.resolve()),
            "--admission", str(adm_path.resolve()),
            "--admission-sha256", adm_sha,
            "--access", str(access_path.resolve()),
            "--access-sha256", access_sha,
            "--online-sha256", online_sha,
            "--decision", str(decision_path.resolve()),
            "--decision-sha256", decision_sha,
        ],
        cwd=str(PHASE2_058.parents[3]),
        capture_output=True,
        timeout=320,
    )
    wall_s = monotonic() - t0
    (ACC_058 / "posthoc_058.stdout").write_bytes(cli.stdout)
    (ACC_058 / "posthoc_058.stderr").write_bytes(cli.stderr)
    (ACC_058 / "posthoc_exit_058.json").write_text(
        json.dumps({"exit": cli.returncode, "task": "posthoc", "wall_s": wall_s}, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps({
        "cli_exit": cli.returncode,
        "wall_s": wall_s,
        "stdout": cli.stdout.decode("utf-8", errors="replace").strip(),
    }))
    return cli.returncode


if __name__ == "__main__":
    raise SystemExit(run())
