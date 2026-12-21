"""``results/p8_experiment.md`` from a registered nine-match payload (generated; never hand-edited)."""
from __future__ import annotations

from typing import List, Mapping, Optional

import numpy as np

from . import paths as P


NA = 'not estimable'


def _ci(c: Optional[Mapping[str, object]]) -> str:
    if not c:
        return NA
    if not c.get('ci'):
        return f"{NA} ({c['unavailable']})" if c.get('unavailable') else NA
    ci = c['ci']
    return f"{ci['estimate']:+.5f} [{ci['lo']:+.5f}, {ci['hi']:+.5f}]"


def _f(v, fmt: str) -> str:
    return NA if v is None or not np.isfinite(v) else format(v, fmt)


def _score_rows(r: Mapping[str, object]) -> List[str]:
    lines = ['| outcome | model | match | log-loss | Brier | AUC | ECE |', '| --- | --- | --- | --- | --- | --- | --- |']
    for y, sc in (r.get('scores') or {}).items():
        if sc is None:
            lines.append(f'| {y} | all | all | {NA} | {NA} | {NA} | {NA} |')
            continue
        for n, s in sc.items():
            for where, m in [('pooled', s['pooled'])] + sorted(s['per_match'].items()):
                lines.append(f"| {y} | {n} | {where} | {_f(m.get('log_loss'), '.5f')} | {_f(m.get('brier'), '.5f')} | "
                             f"{_f(m.get('auc'), '.4f')} | {_f(m.get('ece'), '.4f')} |")
    return lines


def write(payload: Mapping[str, object]) -> str:
    r = payload['result']
    pw = r['power']
    pr = r['primary']
    lines = ['# P8: rest defence and counter-attack exposure (generated)', '',
             'Pre-registration: [results/p8_plan.md](p8_plan.md). Interpretation: '
             '[results/p8_review.md](p8_review.md) (written by hand).', '',
             f"**Decision: {pr['decision']}.**", '',
             f"- Primary (B+RD) − B, `danger_after_turnover`, Δ log-loss {_ci(pr)}"
             + (' (descriptive)' if pr.get('note') else ''),
             f"- Minimum-events rule: **{pw['verdict']}** ({pw['danger_episodes']} distinct danger episodes, "
             f"{pw['positive_moments']} positive moments; {pw['matches_with_min_positives']} of 9 matches with "
             f"≥ {pw['rule']['min_positive_moments_per_match']} positives; rule {pw['rule']})"]
    if pr.get('note'):
        lines.append(f"- Note: {pr['note']}")
    lines += [f"- Positives per match (moments): {pw['positives_per_match']}",
              f"- Danger episodes per match: {pw.get('danger_episodes_per_match')}", '']
    lines += ['## Secondary and descriptive contrasts (never a decision)', '',
              '| contrast | Δ log-loss [95% CI] |', '| --- | --- |',
              f"| (B+RD+D) − (B+D), danger_after_turnover | {_ci(r.get('secondary'))} |"]
    for k in ('turnover_then_danger:B+RD_vs_B', 'turnover_then_danger:B+RD+D_vs_B+D',
              'turnover_5s:B+RD_vs_B', 'turnover_5s:B+RD+D_vs_B+D'):
        lines.append(f'| {k} | {_ci(r.get(k))} |')
    for k in ('idsse_only', 'metrica_only'):
        lines.append(f'| primary contrast, {k} | {_ci(r.get(k))} |')
    lines += ['', f"Folds not estimable (match: reason): {r.get('not_estimable')}",
              f"Outputs that failed to fit (recorded, not propagated): {r.get('errors') or 'none'}", '',
              '## Scores (pooled and per held-out match)', ''] + _score_rows(r)
    coef = r.get('rd_coefficients')
    lines += ['', '## RD coefficients (B+RD on all 9 matches, descriptive)', '',
              f"{coef if coef else NA + (' (primary models not fitted: underpowered)' if not r.get('primary_fitted') else '')}"]
    lines += ['', '## Counts', '', f"- Outcomes: {r['counts']}",
              '- By third of the moment at t (uncensored moments; turnover and danger moments; distinct turnover and '
              'danger episodes). An episode reached from moments in more than one third counts in each of them, so '
              'episode subtotals can exceed the overall total:', f"  {r['by_third']}",
              f"- Per match: {payload['counts']}", '']
    ex = payload.get('exploratory')
    if ex:
        lines += [f"## {ex['label']}", '', f"{ex}", '']
    P.REPORT_PATH.write_text('\n'.join(lines), encoding='utf-8')
    return str(P.REPORT_PATH)
