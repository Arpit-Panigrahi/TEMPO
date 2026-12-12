"""Command-line entry point for independent 051 acceptance."""
import argparse

from ...phase2_050.pilot.protocol_050 import Blocked, encode
from .runner_051 import run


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
    except (Blocked, OSError, ValueError, KeyError, TypeError) as exc:
        print(encode({"status": "BLOCKED", "reason": str(exc)}).decode())
        return 2
    print(encode(result).decode())
    return 3 if result["status"].endswith("INCOMPLETE") else 0


if __name__ == "__main__":
    raise SystemExit(main())
