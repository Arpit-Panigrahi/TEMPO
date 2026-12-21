"""``results/p7_experiment.md`` from a registered nine-match payload (generated; never hand-edited).

The hand-written interpretation belongs in ``results/p7_review.md``; a block between
``<!-- review-top:start -->`` and ``<!-- review-top:end -->`` there is embedded at the top.
Every estimate that could not be computed is rendered as "not estimable (reason)"; every missing
count or metric as "–". Nothing in the payload is dropped silently.
"""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Mapping, Optional

from experiments.core.config import RESULTS_DIR

from .evaluate import PRIMARY, PRIMARY_OUTCOME

REVIEW = RESULTS_DIR / 'p7_review.md'
CONTRASTS = (('BPR_vs_BP', 'BPR − BP'), ('BP_vs_B', 'BP − B (descriptive)'),
             ('BPR_vs_BPRs', 'BPR − BPRs (descriptive; R deltas and lag-availability flags over the counts at t)'),
             ('idsse_only', 'BPR − BP, IDSSE only (descriptive)'),
             ('metrica_only', 'BPR − BP, Metrica only (descriptive; 2 matches)'),
             ('both_lags_available', 'BPR − BP, both lags available, refit (descriptive)'))
METRICS = ('log_loss', 'brier', 'auc', 'ece')


def num(x, fmt: str = '{:.4f}') -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return '–'
    return fmt.format(x)


def _ci(c: Optional[Mapping]) -> str:
    if not c:
        return '–'
    if c.get('estimable') is False or 'ci' not in c:
        return f"not estimable ({c.get('reason', 'no result')})"
    ci = c['ci']
    return f"{num(ci['estimate'], '{:+.6f}')} [{num(ci['lo'], '{:+.6f}')}, {num(ci['hi'], '{:+.6f}')}]"


def _review_block() -> str:
    if not REVIEW.exists():
        return ''
    m = re.search(r'<!-- review-top:start -->(.*?)<!-- review-top:end -->', REVIEW.read_text(encoding='utf-8'), re.S)
    return (m.group(1).strip() + '\n\n') if m else ''


def _scores(r: Mapping) -> list:
    out = ['', '| model | log-loss | Brier | AUC | ECE |', '| --- | ---: | ---: | ---: | ---: |']
    per = {}
    for n, s in (r.get('scores') or {}).items():
        if s.get('estimable') is False:
            out.append(f"| {n} | not estimable ({s['reason']}) | | | |")
            continue
        out.append(f"| {n} | " + ' | '.join(num(s['pooled'].get(k)) for k in METRICS) + ' |')
        per[n] = s['per_match']
    if per:
        counts = ((r.get('per_match_counts') or {}).get('matches')) or {}
        out += ['', 'Per held-out match (each model scored on the match it never saw):', '',
                '| match | moments | positives | model | log-loss | Brier | AUC | ECE |',
                '| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |']
        for mid in sorted({m for v in per.values() for m in v}):
            c = counts.get(mid, {})
            for n in per:
                s = per[n].get(mid, {})
                out.append(f"| {mid} | {num(c.get('n', s.get('n')), '{}')} | {num(c.get('positives'), '{}')} | {n} | "
                           + ' | '.join(num(s.get(k)) for k in METRICS) + ' |')
    return out


def _outcome(y: str, r: Mapping) -> list:
    if r.get('estimable') is False and 'BPR_vs_BP' not in r:
        return [f'## `{y}`', '', f"not estimable ({r['reason']})", '']
    n, pos = r.get('n'), r.get('positives')
    lines = [f'## `{y}`', '', f"{num(n, '{}')} moments, {num(pos, '{}')} positives"
             + (f" ({pos / n:.1%})." if n else '.'), '',
             '| contrast | Δ log-loss [95% CI] | decision |', '| --- | --- | --- |']
    lines += [f"| {lab} | {_ci(r.get(k))} | {(r.get(k) or {}).get('decision', '–')} |" for k, lab in CONTRASTS]
    lines += _scores(r)
    prim = r.get('BPR_vs_BP') or {}
    if prim.get('per_match'):
        lines += ['', '| match | Δ (BPR − BP) | n |', '| --- | ---: | ---: |']
        lines += [f"| {row['match_id']} | {num(row['delta'], '{:+.6f}')} | {row['n']} |" for row in prim['per_match']]
    bins = (r.get('rate_by_n_safe_d1s') or {}).get('bins')
    if bins:
        lines += ['', '`loss` rate by `n_safe_d1s` (moments with a 1 s holder; descriptive): '
                  + ', '.join(f"{b['bin']}: {num(b['rate'], '{:.3f}')} (n {b['n']})" for b in bins)]
    co = r.get('bpr_coefficients') or {}
    if co.get('estimable') is False:
        lines += ['', f"BPR coefficients (all nine matches, standardised; descriptive): not estimable ({co['reason']})"]
    elif co.get('coefficients'):
        lines += ['', 'BPR coefficients (all nine matches, standardised; descriptive):', '',
                  '| feature | coefficient |', '| --- | ---: |']
        lines += [f'| `{f}` | {num(v, "{:+.4f}")} |' for f, v in co['coefficients'].items()]
    return lines + ['']


def _counts(p: Mapping) -> list:
    lines = ['## Counts (descriptive)', '',
             '| match | grid | eligible (p6 / extra) | sampled | pitch control unavailable | analysed | P6 sample kept '
             '| r_avail 1 s | r_avail 2 s | holder changed 1 s | 2 s | loss_5s censored | loss_3s censored |',
             '| --- |' + ' ---: |' * 12]
    for mid, d in p['descriptive'].items():
        c = d.get('counts', {})
        g = lambda k: num(c.get(k), '{}')                                  # noqa: E731
        lines.append(f"| {mid} | {g('grid')} | {g('eligible')} ({g('eligible_p6_population')} / {g('eligible_extra')}) | "
                     f"{g('sampled')} | {g('pitch_control_unavailable')} | {g('analysed')} | "
                     f"{g('p6_sampled_in_sample')}/{g('p6_sampled')} | {num(d.get('r_avail_1s'), '{:.3f}')} | "
                     f"{num(d.get('r_avail_2s'), '{:.3f}')} | {num(d.get('holder_changed_1s'), '{:.3f}')} | "
                     f"{num(d.get('holder_changed_2s'), '{:.3f}')} | {num((d.get('loss_5s') or {}).get('censored'), '{}')} | "
                     f"{num((d.get('loss_3s') or {}).get('censored'), '{}')} |")
    lines += ['', 'Eligibility exclusions by reason:', '']
    for mid, d in p['descriptive'].items():
        ex = d.get('counts', {}).get('exclusions') or {}
        lines.append(f"- {mid}: " + (', '.join(f'{k} {v}' for k, v in sorted(ex.items())) or 'none'))
    return lines


def text(p: Mapping) -> str:
    res = p['results']
    prim = (res.get(PRIMARY_OUTCOME) or {}).get('BPR_vs_BP') or {}
    lines = ['# P7 experiment: the pressing redesign', '', _review_block(),
             f"**Registered decision (BPR − BP, `{PRIMARY_OUTCOME}`): {prim.get('decision', 'not estimable (no result)')}.**", '',
             f"Δ log-loss {_ci(prim)} (moment-weighted mean of per-match means; paired match-level bootstrap, "
             "2,000 resamples, seed 20261213). Plan: [results/p7_plan.md](p7_plan.md).", '']
    for y, r in res.items():
        lines += _outcome(y, r)
    lines += _counts(p)
    lines += ['', f'Primary pair: {PRIMARY[0]} − {PRIMARY[1]} on `{PRIMARY_OUTCOME}`. Every other row is descriptive '
              'and cannot change the decision. P7 reuses the P6 sample only where P6\'s moments are P7-eligible and '
              'the stratum allocations allow (see the plan).', '']
    return '\n'.join(lines)


def write(payload: Mapping, path: Path) -> None:
    Path(path).write_text(text(payload), encoding='utf-8')
