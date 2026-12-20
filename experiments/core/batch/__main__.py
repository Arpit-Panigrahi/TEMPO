"""Overnight batch runner.

    python -B -X utf8 -m experiments.core.batch --queue <queue.yaml> [--workers N] [--plan-only]
                                                [--detach] [--status PATH] [--restart-module NAME]
                                                [--stop-after prepare|options|features]

* ``--plan-only``: freeze, prepare and the demand plan; no option set, feature or outcome is computed.
* ``--stop-after features``: stop before any outcome (Phase B smoke on Game 1 with a dev queue).
* ``--detach``: start the same command in a detached process (survives closing the terminal) and exit.
* Rerun the same command to resume after a kill, a crash or a sleep.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from ..config import REPO_ROOT
from . import power
from .queue import load
from .runner import Runner


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog='python -m experiments.core.batch')
    ap.add_argument('--queue', required=True, type=Path)
    ap.add_argument('--workers', type=int, default=None)
    ap.add_argument('--plan-only', action='store_true')
    ap.add_argument('--detach', action='store_true')
    ap.add_argument('--status', type=Path, default=None, help='progress file (default results/batch_status.md)')
    ap.add_argument('--show-status', action='store_true', help='display progress and check runner PID and heartbeat')
    ap.add_argument('--state-dir', type=Path, default=None, help='default TEMPO_DATA_DIR/cache/core/batch/<name>')
    ap.add_argument('--restart-module', action='append', default=[])
    ap.add_argument('--stop-after', choices=('prepare', 'options', 'features'), default=None,
                    help='end after this stage; never joins outcomes (smoke runs)')
    args = ap.parse_args(argv)
    q = load(args.queue)
    runner = Runner(q, state_dir=args.state_dir, status_path=args.status, workers=args.workers)
    if args.show_status:
        from .heartbeat import inspect
        print(inspect(runner.status_path))
        return 0
    if args.detach:
        rest = [a for a in argv if a != '--detach']
        pid = power.detach(rest, runner.state_dir / 'runner.out', REPO_ROOT)
        print(f'batch {q.name} started detached, pid {pid}; progress: {runner.status_path}; '
              f'log: {runner.state_dir / "runner.out"}')
        return 0
    return runner.run(plan_only=args.plan_only, stop_after=args.stop_after, restart_modules=args.restart_module)


if __name__ == '__main__':
    raise SystemExit(main())
