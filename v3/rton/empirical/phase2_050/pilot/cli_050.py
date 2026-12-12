"""CLI for pilot 050. Real admission is closed by current repository evidence."""
import argparse
import json
import sys

from .admission_050 import require_real_admission
from .protocol_050 import Blocked


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--synthetic", action="store_true")
    modes.add_argument("--real", action="store_true")
    parser.add_argument("--match-id")
    parser.add_argument("--source-root")
    parser.add_argument("--source-sha256")
    parser.add_argument("--index-sha256")
    parser.add_argument("--output")
    parser.add_argument("--phase1-approval")
    parser.add_argument("--source-approval")
    parser.add_argument("--model-approval")
    args = parser.parse_args(argv)
    try:
        if args.real:
            require_real_admission()
        if not all(getattr(args, key) for key in
                   ("source_root", "source_sha256", "index_sha256", "match_id", "output")):
            raise Blocked("SYNTHETIC_SOURCE_IDENTITY_AND_OUTPUT_REQUIRED")
        if args.phase1_approval or args.source_approval or args.model_approval:
            raise Blocked("REAL_APPROVALS_FORBIDDEN_IN_SYNTHETIC_MODE")
        from .runner_050 import run_pilot
        report = run_pilot({"mode": "synthetic", "source_root": args.source_root,
                            "source_sha256": args.source_sha256, "index_sha256": args.index_sha256,
                            "match_id": args.match_id}, args.output)
        print(json.dumps({"status": report["status"], "output": args.output}))
        return 0 if report["status"] == "SYNTHETIC_ONLY" else 3
    except (Blocked, OSError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
