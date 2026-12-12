"""Versioned 058 continuation front door for the R21 pilot."""
import argparse
from functools import partial
from pathlib import Path
from time import monotonic

from ...phase2_050.pilot.protocol_050 import Blocked, encode
from ...phase2_051.pilot.runner_051 import disjoint, run_posthoc, run_stage
from ...phase2_052.pilot.admission_052 import stage_access
from .admission_058 import verify_admission
from .runner_058 import run_continuation

WORKER = "v3.rton.empirical.phase2_058.pilot.worker_058"


def run(request, output):
    """Validate admission, access, and disjoint paths, then dispatch tactics continuation or posthoc."""
    start = monotonic()
    admission = verify_admission(request)
    stage_access(request, admission)
    root, index = Path(output).resolve(), Path(request["index"]).resolve()
    disjoint(root, index)
    task = request["task"]
    if task == "tactics":
        if not request.get("exchange"):
            raise Blocked("D_APPROVAL_EXCHANGE_REQUIRED")
        exchange = Path(request["exchange"])
        if not exchange.is_absolute() or not exchange.is_dir() or exchange.is_symlink():
            raise Blocked("D_APPROVAL_EXCHANGE_REQUIRED")
        disjoint(root, exchange.resolve())
        disjoint(index, exchange.resolve())
    dispatch = {"tactics": run_continuation, "posthoc": run_posthoc}
    return dispatch[task](request, root, admission, start,
                          stage_runner=partial(run_stage, worker_module=WORKER))


def main(argv=None):
    """CLI entrypoint for R21/058 tactics continuation and posthoc."""
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=("tactics", "posthoc"))
    parser.add_argument("--index", required=True)
    parser.add_argument("--output", required=True)
    for name in ("admission", "admission-sha256", "access", "access-sha256",
                 "selection-sha256", "exchange", "protocol", "protocol-sha256",
                 "online-sha256", "decision", "decision-sha256"):
        parser.add_argument("--" + name)
    request = vars(parser.parse_args(argv))
    output = request.pop("output")
    try:
        result = run(request, output)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(encode({"status": "BLOCKED", "reason": str(exc) if isinstance(exc, Blocked) else type(exc).__name__}).decode())
        return 2
    print(encode(result).decode())
    return 3 if result["status"].endswith("INCOMPLETE") else 0


if __name__ == "__main__":
    raise SystemExit(main())
