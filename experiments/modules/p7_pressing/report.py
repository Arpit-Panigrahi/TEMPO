"""``results/p7_experiment.md`` from a registered nine-match payload (generated; never hand-edited).

The hand-written interpretation belongs in ``results/p7_review.md``; a block between
``<!-- review-top:start -->`` and ``<!-- review-top:end -->`` there is embedded at the top.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Mapping

from experiments.core.config import RESULTS_DIR

from .evaluate import PRIMARY, PRIMARY_OUTCOME

REVIEW = RESULTS_DIR / 'p7_review.md'
CONTRASTS = (('BPR_vs_BP', 'BPR − BP'), ('BP_vs_B', 'BP − B'), ('BPR_vs_BPRs', 'BPR − BPRs'),
             ('idsse_only', 'BPR − BP, IDSSE only'), ('metrica_only', 'BPR − BP, Metrica only (2 matches)'),
             ('both_lags_available', 'BPR − BP, both lags available (refit)'))


def _ci(c: Mapping) -> str:
    ci = c['ci']
    return f"{ci['estimate']:+.6f} [{ci['lo']:+.6f}, {ci['hi']:+.6f}]"


def _review_block() -> str:
    if not REVIEW.exists():
        return ''
    m = re.search(r'<!-- review-top:start -->(.*?)<!-- review-top:end -->', REVIEW.read_text(encoding='utf-8'), re.S)
    return (m.group(1).strip() + '\n\n') if m else ''


def text(p: Mapping) -> str:
    res = p['results']
    prim = res[PRIMARY_OUTCOME]['BPR_vs_BP']
    lines = ['# P7 experiment: the pressing redesign', '', _review_block(),
             f"**Registered decision (BPR − BP, `{PRIMARY_OUTCOME}`): {prim['decision']}.**", '',
             f"Δ log-loss {_ci(prim)} (moment-weighted mean of per-match means; paired match-level bootstrap, "
             "2,000 resamples, seed 20261213). Plan: [results/p7_plan.md](p7_plan.md).", '']
    for y, r in res.items():
        lines += [f'## `{y}`', '', f"{r['n']} moments, {r['positives']} positives ({r['positives'] / max(r['n'], 1):.1%}).", '',
                  '| contrast | Δ log-loss [95% CI] | decision |', '| --- | --- | --- |']
        lines += [f"| {lab} | {_ci(r[k])} | {r[k]['decision']} |" for k, lab in CONTRASTS]
        lines += ['', '| model | log-loss | Brier | AUC | ECE |', '| --- | ---: | ---: | ---: | ---: |']
        for n, s in r['scores'].items():
            q = s['pooled']
            lines.append(f"| {n} | {q['log_loss']:.4f} | {q['brier']:.4f} | {q['auc']:.4f} | {q['ece']:.4f} |")
        lines += ['', '| match | Δ (BPR − BP) | n |', '| --- | ---: | ---: |']
        lines += [f"| {row['match_id']} | {row['delta']:+.6f} | {row['n']} |" for row in r['BPR_vs_BP']['per_match']]
        lines += ['', '`loss` rate by `n_safe_d1s` (moments with a 1 s holder): '
                  + ', '.join(f"{b['bin']}: {b['rate']:.3f} (n {b['n']})" if b['rate'] is not None else f"{b['bin']}: – (n 0)"
                              for b in r['rate_by_n_safe_d1s']), '']
    lines += ['## Counts', '', '| match | grid | eligible (p6 / extra) | sampled | analysed | P6 sample kept | r_avail 1 s | r_avail 2 s | holder changed 1 s | 2 s |',
              '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    for mid, d in p['descriptive'].items():
        c = d['counts']
        lines.append(f"| {mid} | {c['grid']} | {c['eligible']} ({c['eligible_p6_population']} / {c['eligible_extra']}) | "
                     f"{c['sampled']} | {c['analysed']} | {c['p6_sampled_in_sample']}/{c['p6_sampled']} | "
                     f"{d['r_avail_1s']:.3f} | {d['r_avail_2s']:.3f} | {d['holder_changed_1s']:.3f} | {d['holder_changed_2s']:.3f} |")
    lines += ['', f'Primary pair: {PRIMARY[0]} − {PRIMARY[1]}. Every other row is descriptive and cannot change the decision.', '']
    return '\n'.join(lines)


def write(payload: Mapping, path: Path) -> None:
    Path(path).write_text(text(payload), encoding='utf-8')
