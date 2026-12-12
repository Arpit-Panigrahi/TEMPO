"""Trace changed production lines using the sealed 051 verifier machinery."""
import json
from pathlib import Path
from uuid import uuid4

from ...phase2_051.pilot import verify_051 as tracing

ROOT = Path(__file__).resolve().parent
FILES = ("admission_052.py", "cli_052.py", "worker_052.py")
D_TEST = ROOT.parents[1] / "phase2_051" / "acceptance" / "test_proposal_051.py"


def main():
    import pytest

    run = ROOT / ("verification_" + uuid4().hex)
    run.mkdir()
    tracing.FILES = {ROOT / name: ROOT / name for name in FILES}
    line_report = run / "lines.json"
    args = [
        "-q", "-p", "no:cacheprovider", "--basetemp", str(run / "tmp"),
        str(ROOT / "test_bridge_052.py"),
        str(D_TEST) + "::test_approval_is_exact_model_binding",
        str(D_TEST) + "::test_exchange_denies_wrong_admission_or_receipt",
    ]
    result = tracing.traced(lambda: pytest.main(args), line_report)
    hits = json.loads(line_report.read_text())
    coverage = {}
    for path in tracing.FILES:
        possible = tracing.executable(compile(path.read_bytes(), str(path), "exec"))
        missing = possible - set(hits[str(path)])
        coverage[path.name] = {"covered": len(possible - missing), "executable": len(possible),
                               "uncovered": sorted(missing)}
    percent = 100 * sum(r["covered"] for r in coverage.values()) / sum(
        r["executable"] for r in coverage.values())
    print(json.dumps({"pytest_exit": int(result), "coverage_percent": percent, "files": coverage,
                      "basetemp": str(run / "tmp")}, sort_keys=True))
    return int(result) or int(percent < 80)


if __name__ == "__main__":
    raise SystemExit(main())
