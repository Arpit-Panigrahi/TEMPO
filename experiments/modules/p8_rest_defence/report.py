"""``results/p8_experiment.md`` from a registered nine-match payload (generated; never hand-edited)."""
from __future__ import annotations

from typing import Mapping

from . import paths as P


def _ci(c: Mapping[str, object]) -> str:
    ci = c['ci']
    return f"{ci['estimate']:+.5f} [{ci['lo']:+.5f}, {ci['hi']:+.5f}]"


def write(payload: Mapping[str, object]) -> str:
    r = payload['result']
    pw = r['power']
    pr = r['primary']
    lines = ['# P8: rest defence and counter-attack exposure (generated)', '',
             'Pre-registration: [results/p8_plan.md](p8_plan.md). Interpretation: '
             '[results/p8_review.md](p8_review.md) (written by hand).', '',
             f"**Decision: {pr['decision']}.**", '',
             f"- Primary (B+RD) − B, `danger_after_turnover`, Δ log-loss {_ci(pr)}",
             f"- Minimum-events rule: **{pw['verdict']}** ({pw['danger_episodes']} distinct danger episodes, "
             f"{pw['positive_moments']} positive moments; {pw['matches_with_min_positives']} of 9 matches with "
             f"≥ {pw['rule']['min_positive_moments_per_match']} positives; rule {pw['rule']})", '',
             '## Secondary and descriptive contrasts (never a decision)', '',
             '| contrast | Δ log-loss [95% CI] |', '| --- | --- |',
             f"| (B+RD+D) − (B+D), danger_after_turnover | {_ci(r['secondary'])} |"]
    for k in ('turnover_then_danger:B+RD_vs_B', 'turnover_then_danger:B+RD+D_vs_B+D',
              'turnover_5s:B+RD_vs_B', 'turnover_5s:B+RD+D_vs_B+D'):
        lines.append(f'| {k} | {_ci(r[k])} |')
    for k in ('idsse_only', 'metrica_only'):
        if r.get(k):
            lines.append(f'| primary contrast, {k} | {_ci(r[k])} |')
    lines += ['', '## Pooled scores', '', '| outcome | model | log-loss | Brier | AUC | ECE |', '| --- | --- | --- | --- | --- | --- |']
    for y, sc in r['scores'].items():
        for n, s in sc.items():
            p = s['pooled']
            lines.append(f"| {y} | {n} | {p['log_loss']:.5f} | {p['brier']:.5f} | {p.get('auc', float('nan')):.4f} | "
                         f"{p.get('ece', float('nan')):.4f} |")
    lines += ['', '## Counts', '', f"- Outcomes: {r['counts']}", f"- By third (moments, turnovers, joint positives): {r['by_third']}",
              f"- Per match: {payload['counts']}", '', '## RD coefficients (B+RD on all 9 matches, descriptive)', '',
              f"{r['rd_coefficients']}", '']
    ex = payload.get('exploratory')
    if ex:
        lines += [f"## {ex['label']}", '', f"{ex}", '']
    P.REPORT_PATH.write_text('\n'.join(lines), encoding='utf-8')
    return str(P.REPORT_PATH)
