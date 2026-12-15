"""Generate results/p5_experiment.md from the run payload.

The hand-written interpretation lives in results/p5_review.md and is never generated. If that file
has a block between REVIEW_START and REVIEW_END, it is embedded verbatim at the top of the report.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Sequence

from .paths import REPORT_PATH, REVIEW_PATH

REVIEW_START, REVIEW_END = '<!-- review-top:start -->', '<!-- review-top:end -->'
MODEL_NAMES = {
    'S': 'S = B1+ + static option counts at t*',
    'SP': 'SP = S + pressure kinematics',
    'SPD': 'SPD = SP + shrinkage (Δ) features',
    'P': 'P = pressure kinematics only',
    'PD': 'PD = P + Δ (ablation)',
    'SPD_all': 'SPD_all = SPD + six earlier-time counts (descriptive)',
}
METRIC_ORDER = ('log_loss', 'brier', 'auc', 'ece')


def review_block() -> str:
    if not REVIEW_PATH.exists():
        return ''
    text = REVIEW_PATH.read_text(encoding='utf-8')
    if REVIEW_START in text and REVIEW_END in text:
        return text.split(REVIEW_START, 1)[1].split(REVIEW_END, 1)[0].strip() + '\n\n'
    return ''


def _ci(c: Mapping[str, object]) -> str:
    ci = c['ci']
    return f"{ci['estimate']:+.4f} (95% CI {ci['lo']:+.4f} to {ci['hi']:+.4f})"


def _n(x) -> str:
    return f'{x:,}'


def _metric_tables(res: Mapping[str, object], y: str) -> List[str]:
    out = [f"Pooled out-of-fold metrics, {_n(res['n'])} moments, {_n(res['positives'])} with {y} = 1 "
           f"({res['positives'] / res['n']:.1%}):", '',
           '| model | log-loss | Brier | ROC-AUC | ECE |', '| --- | ---: | ---: | ---: | ---: |']
    for name in MODEL_NAMES:
        p = res['pooled'][name]
        out.append(f"| {MODEL_NAMES[name]} | {p['log_loss']:.4f} | {p['brier']:.4f} | {p['auc']:.3f} | {p['ece']:.3f} |")
    out.append('')
    matches = list(res['per_match']['S'])
    for metric, label, fmt in (('log_loss', 'Log-loss', '.4f'), ('brier', 'Brier', '.4f'), ('auc', 'ROC-AUC', '.3f'),
                               ('ece', 'ECE', '.3f')):
        out += [f'{label} per held-out match:', '',
                '| held-out match | n | rate | ' + ' | '.join(MODEL_NAMES) + (' | Δ SPD − SP |' if metric == 'log_loss' else ' |'),
                '| --- | ---: | ---: | ' + ' | '.join('---:' for _ in MODEL_NAMES) + (' | ---: |' if metric == 'log_loss' else ' |')]
        deltas = {r['match_id']: r['delta'] for r in res['primary']['per_match']}
        for m in matches:
            pm = {k: res['per_match'][k][m] for k in MODEL_NAMES}
            n = pm['S']['n']
            row = f"| {m} | {_n(n)} | {res['rates'][m]:.3f} | " + ' | '.join(format(pm[k][metric], fmt) for k in MODEL_NAMES)
            if metric == 'log_loss':
                row += f' | {deltas[m]:+.4f} |'
            else:
                row += ' |'
            out.append(row)
        out.append('')
    return out


def _contrasts(res: Mapping[str, object], registered: bool) -> List[str]:
    bn = res['ball_near']
    head = (f"- **SPD − SP (registered primary, all 9 matches): {_ci(res['primary'])} → {res['primary']['decision']}**"
            if registered else
            f"- SPD − SP (secondary outcome, descriptive; cannot change the decision): {_ci(res['primary'])}")
    return [
        head,
        f"- SP − S (do pressure kinematics add to static options?): {_ci(res['SP_vs_S'])}",
        f"- PD − P (ablation: Δ on top of pressure only): {_ci(res['PD_vs_P'])}",
        f"- SPD_all − SP (descriptive): {_ci(res['SPDall_vs_SP'])}",
        f"- IDSSE only (7 matches), SPD − SP: {_ci(res['idsse_only'])}",
        f"- Metrica only (2 matches), SPD − SP: {_ci(res['metrica_only'])}. Two matches: not informative.",
        f"- Robustness subset, ball tracked and carrier ≤ 2 m from it at t* (n = {_n(bn['n'])}; SP and SPD refitted; "
        f"excluded {_n(bn['excluded_far'])} far, {_n(bn['excluded_ball_untracked'])} ball untracked): {_ci(bn)}",
        '- SPD fitted on all 9 matches (descriptive), coefficients per standard deviation: '
        + ', '.join(f'{k} {v:+.3f}' for k, v in res['spd_coefficients'].items()) + '.',
    ]


def _dataset(p: Mapping[str, object]) -> List[str]:
    ex_keys = ('window_outside_period', 'carrier_not_tracked_in_window', 'no_teammates_in_window', 'hull_unavailable')
    lab_keys = sorted({k for v in p['label_exclusions'].values() for k in v})
    out = ['| match | P2 passes | P3b moments | ' + ' | '.join(ex_keys) + ' | eligible | sampled | '
           + ' | '.join(lab_keys) + ' | regain_5s n | regains (5 s) | regain_3s n | regains (3 s) |',
           '| --- | ' + ' | '.join('---:' for _ in range(5 + len(ex_keys) + len(lab_keys) + 3)) + ' |']
    tot: Dict[str, int] = {}
    for mid, c in p['counts'].items():
        oc = p['outcome_counts'][mid]
        vals = ([c['p2_passes'], c['p3b_moments']] + [c['p5_exclusions'].get(k, 0) for k in ex_keys]
                + [c['eligible'], c['sampled']] + [p['label_exclusions'][mid].get(k, 0) for k in lab_keys]
                + [oc['regain_5s']['n'], oc['regain_5s']['positives'], oc['regain_3s']['n'], oc['regain_3s']['positives']])
        for i, v in enumerate(vals):
            tot[i] = tot.get(i, 0) + v
        out.append(f'| {mid} | ' + ' | '.join(_n(v) for v in vals) + ' |')
    out.append('| **total** | ' + ' | '.join(f'**{_n(tot[i])}**' for i in range(len(tot))) + ' |')
    return out


def _mechanism(mx: Mapping[str, object]) -> List[str]:
    out = ['| model | n | matches | coefficient | estimate | 95% CI (match-clustered) |', '| --- | ---: | ---: | --- | ---: | --- |']
    for name in ('adjusted', 'unadjusted', 'idsse_adjusted', 'metrica_adjusted'):
        r = mx[name]
        for k, v in r['coef'].items():
            lo, hi = r['ci'][k]
            out.append(f"| {name} | {_n(r['n'])} | {r['matches']} | {k} | {v:+.4f} | [{lo:+.4f}, {hi:+.4f}] |")
    out += ['', 'Reading (adjusted model, pre-registered): '
            + '; '.join(f'`{k}`: {v}' for k, v in mx['reading'].items()) + '. Association, not causation.']
    return out


def write(p: Mapping[str, object]) -> None:
    r5, r3 = p['results']['regain_5s'], p['results']['regain_3s']
    for res, y in ((r5, 'regain_5s'), (r3, 'regain_3s')):
        res['rates'] = {m: p['outcome_counts'][m][y]['positives'] / max(1, p['outcome_counts'][m][y]['n'])
                        for m in res['per_match']['S']}
    d = p['descriptives']
    sens = p['results']['sensitivity_keep_pre']
    commits = p['plan_and_frozen_commits']
    lines = [
        '# P5 experiment: does pressing work by shrinking the carrier\'s safe options?', '',
        review_block() + 'Interpretation, limitations and deviations (hand-written, never generated): '
        '[results/p5_review.md](p5_review.md).', '',
        f"Pre-registration: [results/p5_plan.md](p5_plan.md), commit `{commits['p5_plan.md'][:7]}`. "
        f"Frozen RTON configuration: `results/p3b_frozen_config.json`, commit `{commits['p3b_frozen_config.json'][:7]}` "
        '(P3b, not recalibrated). Generated by `python -B -X utf8 -m experiments.p5_pressing.run`.', '',
        '## Answer', '',
        f"**Decision: {r5['primary']['decision']}.** On {_n(r5['n'])} held-out moments from 9 matches "
        f"(a pre-registered stratified sample of {p['sample_per_match']} per match), adding the safe-option shrinkage "
        f"features to static options plus pressure kinematics changed mean `regain_5s` log-loss by "
        f"{_ci(r5['primary'])}. The rule requires the whole interval to lie below 0.", '',
        'Every feature reads only tracking rows at or before t* = detected release − 0.2 s, and no event field. '
        't* itself is located retrospectively (P3b), so these are not live decision points.', '',
        '## Results: `regain_5s` (primary)', '',
        'Leave-one-match-out over the 9 evaluation matches; every number is out-of-fold. Bootstrap: 2,000 '
        'match-level resamples, seed 20261213, moment-weighted.', '',
        *_metric_tables(r5, 'regain_5s'), *_contrasts(r5, True),
        f"- **Pre-registered sensitivity**, keeping the moments with a loss candidate at or before t* (strict-bound "
        f"label, n = {_n(sens['n'])}, {_n(sens['positives'])} regains): SPD − SP {_ci(sens)}", '',
        '## Results: `regain_3s` (secondary, descriptive)', '', *_metric_tables(r3, 'regain_3s'), *_contrasts(r3, False), '',
        '## Mechanism: does pressure precede a drop in safe options? (descriptive, association only)', '',
        'OLS of `d_safe_1s` = safe(t*) − safe(t* − 1 s) on pressure at t* − 1 s; no outcome used.', '',
        *_mechanism(p['results']['mechanism']), '',
        '## Option trajectories (descriptive)', '',
        '| feature | mean | median | p10 / p90 |', '| --- | ---: | ---: | ---: |',
        *[f"| {k} | {v['mean']:.2f} | {v['median']:.2f} | {v['p10']:.2f} / {v['p90']:.2f} |"
          for k, v in d.items() if isinstance(v, dict) and 'mean' in v],
        '', '`d_safe_1s` histogram: ' + ', '.join(f'{k}: {v}' for k, v in d['d_safe_1s_hist'].items()) + '.',
        '', '`d_safe_2s` histogram: ' + ', '.join(f'{k}: {v}' for k, v in d['d_safe_2s_hist'].items()) + '.', '',
        '| d_safe_1s | moments | regain_5s labelled | regain_5s rate |', '| --- | ---: | ---: | ---: |',
        *[f"| {k} | {_n(v['n'])} | {_n(v['labelled'])} | "
          f"{'—' if v['regain_5s_rate'] is None else format(v['regain_5s_rate'], '.3f')} |"
          for k, v in d['regain_by_d_safe_1s'].items()], '',
        f"Another teammate was nearer the ball than the t* carrier at t* − 1 s in "
        f"{d['other_mate_nearer_ball_m1']['share']:.1%} of moments, and at t* − 2 s in "
        f"{d['other_mate_nearer_ball_m2']['share']:.1%} (origin rule: the t* carrier at every time).", '',
        'Earlier-time option labels (both lags): ' + ', '.join(f'{k} {_n(v)}' for k, v in
                                                              sorted(p['earlier_option_labels'].items())) + '.', '',
        '## Dataset', '',
        'P3b moment exclusions are P3b\'s (see results/p3b_experiment.md). P5 window exclusions are outcome-blind '
        'and counted at the first failing check; outcome exclusions are applied after all features exist.', '',
        *_dataset(p), '',
        (f"Time from t* to the regain, among `regain_5s` positives: median {p['regain_after_tstar_s']['median']:.2f} s "
         f"(p10 {p['regain_after_tstar_s']['p10']:.2f}, p90 {p['regain_after_tstar_s']['p90']:.2f})."
         if p['regain_after_tstar_s'] else ''), '',
        '## Runtime', '',
        f"Python {p['environment']['python']}, {p['environment']['workers']} worker processes. Earlier-time option "
        f"sets: {_n(p['option_seconds']['evaluations'])} evaluations, mean {p['option_seconds']['mean']:.1f} s of worker wall time "
        f"(median {p['option_seconds']['median']:.1f}), {p['option_seconds']['cpu_hours']:.1f} worker-hours in total. These are "
        'elapsed seconds inside each worker (`perf_counter`), so they include time the machine was suspended; they are '
        'not CPU time. Wall time '
        'of the invocation that wrote this file (cached stages show ~0): '
        + ', '.join(f"{k.replace('_s', '')} {v / 60:.1f} min" for k, v in p['timing'].items()) + '.', '',
        '## Interpretation, limitations and deviations', '',
        'See [results/p5_review.md](p5_review.md) (hand-written; not produced by `run.py`).', '',
    ]
    REPORT_PATH.write_text('\n'.join(lines), encoding='utf-8')
