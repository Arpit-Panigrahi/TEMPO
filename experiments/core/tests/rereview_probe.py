"""Probe run under the isolation audit (no pytest import here: the audit forbids ``*outcome*`` modules)."""
import os
from pathlib import Path


def plan_game_one_twice():
    """Runner on a dev P6 queue, prepare + demand plan, twice (resume), under the isolation audit."""
    from experiments.core.batch.queue import parse
    from experiments.core.batch.runner import Runner
    state = Path(os.environ['REREVIEW_STATE'])
    q = parse({'name': 'rereview', 'mode': 'dev', 'workers': 1, 'matches': 'development',
               'modules': [{'module': 'experiments.modules.p6_breakdowns', 'params': {'sample': 4}}]})
    for _ in range(2):
        rc = Runner(q, state_dir=state, status_path=state / 'status.md').run(plan_only=True)
        assert rc == 0
