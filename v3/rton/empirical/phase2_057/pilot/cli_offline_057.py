"""Versioned 057 front door for the sealed 051 coordinator."""
import argparse
from functools import partial
from pathlib import Path
from time import monotonic

from ...phase2_050.pilot.protocol_050 import Blocked, encode
from ...phase2_051.pilot.runner_051 import disjoint, run_online, run_posthoc, run_selection, run_stage
from ...phase2_052.pilot.admission_052 import stage_access
from .admission_offline_057 import verify_admission

WORKER = "v3.rton.empirical.phase2_057.pilot.worker_offline_057"


def run(request, output):
    start = monotonic()
    admission = verify_admission(request)
    stage_access(request, admission)
    root, index = Path(output).resolve(), Path(request["index"]).resolve()
    disjoint(root, index)
    task = request["task"]
    if task == "tactics":
        exchange = Path(request["exchange"])
        if not exchange.is_absolute() or not exchange.is_dir() or exchange.is_symlink():
            raise Blocked("D_APPROVAL_EXCHANGE_REQUIRED")
        disjoint(root, exchange.resolve())
        disjoint(index, exchange.resolve())
    dispatch = {"selection": run_selection, "tactics": run_online, "posthoc": run_posthoc}
    return dispatch[task](request, root, admission, start,
                          stage_runner=partial(run_stage, worker_module=WORKER))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("task", choices=("selection", "tactics", "posthoc"))
    parser.add_argument("--index", required=True)
    parser.add_argument("--output", required=True)
    for name in ("admission", "admission-sha256", "access", "access-sha256",
                 "selection-sha256", "exchange", "online-sha256", "decision", "decision-sha256"):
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





