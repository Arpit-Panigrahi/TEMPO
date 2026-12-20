"""The single progress file of a batch run (default ``results/batch_status.md``).

Rewritten atomically after every completed unit: run state, the current module / stage / match, the
ETA, option-set progress against the demand plan, each module's completed matches per stage, and
the last log lines. Readable while the laptop is asleep or the runner is detached.
"""
from __future__ import annotations

import time
from typing import List, Mapping, Optional, Sequence

from ..options.demand import summary_lines
from .state import atomic_write_text

STAGES = ('freeze', 'prepare', 'options', 'features', 'outcomes', 'evaluate', 'report')
PER_MATCH = ('prepare', 'features', 'outcomes')


def fmt_dur(s: Optional[float]) -> str:
    if s is None:
        return 'unknown'
    s = max(0, int(s))
    return f'{s // 3600} h {s % 3600 // 60:02d} min' if s >= 3600 else f'{s // 60} min {s % 60:02d} s'


def eta_seconds(remaining_sets: int, s_per_set: Optional[float], remaining_units: int, s_per_unit: float = 60.0) -> Optional[float]:
    """Remaining option sets at the measured wall rate, plus a nominal time per other stage unit."""
    if remaining_sets and s_per_set is None:
        return None
    return remaining_sets * (s_per_set or 0.0) + remaining_units * s_per_unit


def render(*, queue, state, module_names: Sequence[str], current: Mapping[str, object], plan: Optional[Mapping],
           options_progress: Mapping[str, object], eta_s: Optional[float], log_tail: Sequence[str],
           run_state: str, started: str) -> str:
    n = len(queue.matches)
    lines: List[str] = [
        f'# Batch status: `{queue.name}`', '',
        f'- **State:** {run_state} (mode {queue.mode}, {current.get("workers", queue.workers)} workers, runner pid {current.get("pid", "?")})',
        f'- **Started:** {started}; **updated:** {time.strftime("%Y-%m-%d %H:%M:%S")}',
        f'- **Current:** module `{current.get("module", "-")}`, stage `{current.get("stage", "-")}`, '
        f'match `{current.get("match", "-")}`',
        ('- **ETA:** none (not running)' if not run_state.startswith('running') else
         f'- **ETA:** {fmt_dur(eta_s)}' + ('' if eta_s is None else
                                          f' (about {time.strftime("%H:%M", time.localtime(time.time() + eta_s))})')),
        f'- **Matches ({n}):** ' + ', '.join(f'`{m}`' for m in queue.matches), '',
        '## Option sets (shared cache, demand planner)', '']
    if plan:
        lines += summary_lines(plan)
        post = plan.get('post_outcome') or {}
        if post.get('estimate'):
            lines += ['', f"Post-outcome option sets (exploratory, after the outcome join): estimated "
                          f"{post['estimate']:,}, computed {post.get('computed', 0):,} "
                          + '(' + ', '.join(f'`{k}` {v:,}' for k, v in post.get('per_module', {}).items()) + ').']
        done = options_progress.get('done', 0)
        lines += ['', f"Computed this run: {done:,}; wall time per set: "
                      f"{options_progress.get('s_per_set') and round(options_progress['s_per_set'], 2)} s."]
    else:
        lines.append('Not planned yet.')
    lines += ['', '## Modules', '', '| module | ' + ' | '.join(STAGES) + ' |', '|' + ' --- |' * (len(STAGES) + 1)]
    for name in module_names:
        cells = []
        for st in STAGES:
            if st in PER_MATCH:
                k = state.count(name, st)
                cells.append('done' if k == n else f'{k}/{n}')
            else:
                cells.append('done' if state.done(name, st) else '')
        lines.append(f'| `{name}` | ' + ' | '.join(cells) + ' |')
    lines += ['', '## Completed matches', '']
    for name in module_names:
        for stage in PER_MATCH:
            st = state.module(name)['stages'].get(stage) or {}
            finished = [m for m in queue.matches if isinstance(st, dict) and st.get(m) is True]
            lines.append(f'- `{name}` {stage}: ' + (', '.join(f'`{m}`' for m in finished) if finished else 'none yet'))
    lines += ['', '## Last log lines', '', '```', *log_tail[-12:], '```', '']
    return '\n'.join(lines)


def write(path, text: str) -> None:
    atomic_write_text(path, text)
