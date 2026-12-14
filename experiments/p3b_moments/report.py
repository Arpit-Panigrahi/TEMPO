"""Write results/p3b_experiment.md from the run payload (experiments.p3b_moments.run)."""
from __future__ import annotations

from fractions import Fraction
import json
from typing import Dict, List

from experiments.p3_pass_robustness.paths import RESULTS_DIR

from . import moments as M

OUT = RESULTS_DIR / 'p3b_experiment.md'
REVIEW = RESULTS_DIR / 'p3b_review.md'  # hand-written; never generated
REVIEW_START, REVIEW_END = '<!-- review-top:start -->', '<!-- review-top:end -->'
MODELS = (('B0', 'B0 carrier'), ('B1', 'B1 = B0 + pitch-control summaries'),
          ('R', 'R = B1 + RTON option-set counts'), ('A', 'A = B0 + RTON counts (ablation)'))
LABEL_EXCL = ('period_end', 'outcome_unknown')


def _n(x) -> str:
    return f'{x:,}'


def _f(x, nd=4, sign=False) -> str:
    if x is None or x != x:
        return '–'
    return f'{x:+.{nd}f}' if sign else f'{x:.{nd}f}'


def _ci(c) -> str:
    ci = c['ci']
    return f"{_f(ci['estimate'], sign=True)} (95% CI {_f(ci['lo'], sign=True)} to {_f(ci['hi'], sign=True)})"


def _table(head: List[str], rows: List[List[str]], right_from: int = 1) -> List[str]:
    out = ['| ' + ' | '.join(head) + ' |',
           '| ' + ' | '.join('---' if i < right_from else '---:' for i in range(len(head))) + ' |']
    out += ['| ' + ' | '.join(r) + ' |' for r in rows]
    return out


def _results_block(res: Dict[str, object], y_name: str, rate_name: str) -> List[str]:
    L: List[str] = []
    L += [f'Pooled out-of-fold metrics, {_n(res["n"])} moments, {_n(res["positives"])} with {y_name} = 1 '
          f'({100 * res["positives"] / res["n"]:.1f}%):', '']
    L += _table(['model', 'n', 'log-loss', 'Brier', 'ROC-AUC', 'ECE'],
                [[lab, _n(res['pooled'][k]['n']), _f(res['pooled'][k]['log_loss']), _f(res['pooled'][k]['brier']),
                  _f(res['pooled'][k]['auc'], 3), _f(res['pooled'][k]['ece'], 3)] for k, lab in MODELS])
    matches = list(res['per_match']['B1'])
    deltas = {r['match_id']: r['delta'] for r in res['primary']['per_match']}
    deltas_a = {r['match_id']: r['delta'] for r in res['ablation']['per_match']}
    for metric, title, nd in (('log_loss', 'Log-loss', 4), ('brier', 'Brier', 4), ('auc', 'ROC-AUC', 3),
                              ('ece', 'ECE', 3)):
        L += ['', f'{title} per held-out match:', '']
        head = ['held-out match', 'n', rate_name, 'B0', 'B1', 'R', 'A']
        if metric == 'log_loss':
            head += ['Δ R − B1', 'Δ A − B0']
        rows = []
        for m in matches:
            pm = {k: res['per_match'][k][m] for k, _ in MODELS}
            n = pm['B1']['n']
            rate = res['per_match_rate'][m] if 'per_match_rate' in res else None
            row = [m, _n(n), _f(rate, 3)] + [_f(pm[k][metric], nd) for k, _ in MODELS]
            if metric == 'log_loss':
                row += [_f(deltas[m], sign=True), _f(deltas_a[m], sign=True)]
            rows.append(row)
        L += _table(head, rows)
    L += ['',
          f"- **R − B1 (all 9 matches):** {_ci(res['primary'])} → **{res['primary']['decision']}**",
          f"- **A − B0 (ablation, descriptive):** {_ci(res['ablation'])}",
          f"- **IDSSE only (7 matches), R − B1:** {_ci(res['idsse_only'])}",
          f"- **Metrica only (2 matches), R − B1:** {_ci(res['metrica_only'])}. Two matches: the interval "
          f"is not informative.",
          '- **R fitted on all 9 matches (descriptive), coefficients per standard deviation:** '
          + ', '.join(f'{k} {v:+.3f}' for k, v in res['r_coefficients'].items()) + '.']
    return L


def review_top() -> List[str]:
    """The marked independent-review section of results/p3b_review.md, embedded verbatim."""
    text = REVIEW.read_text(encoding='utf-8')
    if REVIEW_START not in text or REVIEW_END not in text:
        raise RuntimeError(f'{REVIEW} lacks the review-top markers')
    return [text.split(REVIEW_START, 1)[1].split(REVIEW_END, 1)[0].strip(), '']


def _posthoc_block(ph: Dict[str, object]) -> List[str]:
    c = lambda k: _ci(ph[k])  # noqa: E731
    L = ['## POST-HOC: stronger baseline B1+ and lower-bound sensitivity', '',
         '**Post-hoc, added after the independent review; not pre-registered; cannot change the decision.** '
         'Code: `experiments/p3b_moments/posthoc.py`. B1+ = B1 + teammate pitch-control mean, median and min; '
         'counts above 0.70 / 0.80 / 0.90 / 0.95 / 0.99; number of forward teammates; teammates whose nearest '
         'opponent is beyond 3 m and 5 m; opponents in the (10, 15] m ring around the carrier. All from the same '
         'one-row t* snapshot. Same folds, model and bootstrap as the primary.', '']
    L += _table(['model', 'n', 'log-loss', 'Brier', 'ROC-AUC', 'ECE'],
                [[k, _n(ph['pooled'][k]['n']), _f(ph['pooled'][k]['log_loss']), _f(ph['pooled'][k]['brier']),
                  _f(ph['pooled'][k]['auc'], 3), _f(ph['pooled'][k]['ece'], 3)]
                 for k in ('B1', 'R', 'B1p', 'Rp')])
    bc = ph['Rp_vs_B1p_by_completion']
    lb = ph['lower_bound_sensitivity']
    L += ['', '(B1p = B1+, Rp = B1+ + RTON counts.)', '',
          f"- B1+ − B1: {c('B1p_vs_B1')}",
          f"- **(B1+ + RTON) − B1+, all 9 matches: {c('Rp_vs_B1p')}**",
          f"- (B1+ + RTON) − B1+, IDSSE only: {c('Rp_vs_B1p_idsse')}",
          f"- (B1+ + RTON) − B1+, Metrica only: {c('Rp_vs_B1p_metrica')} (two matches; not informative)",
          f"- (B1+ + RTON) − B1+, ball tracked and carrier ≤ 2 m from it at t* ({_n(ph['ball_near_n'])} moments; "
          f"both models refitted on the subset): {c('Rp_vs_B1p_ball_near')}. Excluded: {_n(ph['ball_far_n'])} "
          f"with the carrier > 2 m from the ball, {_n(ph['ball_untracked_n'])} with the ball untracked.",
          f"- Mean per-moment (B1+ + RTON) − B1+ log-loss: incomplete passes {bc['incomplete']['mean_delta']:+.5f} "
          f"(n = {_n(bc['incomplete']['n'])}), complete passes {bc['complete']['mean_delta']:+.5f} "
          f"(n = {_n(bc['complete']['n'])}).",
          f"- **Turnover lower-bound sensitivity:** dropping the {lb['dropped_positives']} of "
          f"{_n(lb['positives'])} positives whose clock-mapped loss falls before t* and refitting, registered "
          f"R − B1 = {_ci(lb['R_vs_B1'])}. The registered `turnover_3s` definition is unchanged.", '']
    return L


def write(p: Dict[str, object]) -> None:
    prim, comp = p['primary'], p['secondary_outcome']
    for res, y in ((prim, 'turnover_3s'), (comp, 'completion')):
        res['per_match_rate'] = {}
    # per-match outcome rates from counts
    for m, c in p['counts'].items():
        prim['per_match_rate'][m] = c['turnovers'] / c['turnover_n'] if c['turnover_n'] else None
        comp['per_match_rate'][m] = c['completes'] / c['completion_n'] if c['completion_n'] else None
    pc = prim['primary']['ci']
    fr = p['frozen']
    L: List[str] = ['# P3b experiment: does the RTON option set at a possession moment predict a turnover?', '']
    L += review_top()
    L += ['Interpretation, limitations and deviations (hand-written, never generated): '
          '[results/p3b_review.md](p3b_review.md).', '',
                    'Pre-registration: [results/p3b_plan.md](p3b_plan.md), committed in `ee4a5fb` before any '
                    'evaluation match was detected, labelled or joined to an outcome. Frozen calibration: '
                    f"`results/p3b_frozen_config.json`, committed in `{p['frozen_commit']}` before any evaluation "
                    'match was labelled. Generated by `python -B -X utf8 -m experiments.p3b_moments.run`.', '',
                    '## Answer', '',
                    f"**Decision: {prim['primary']['decision']}.** On {_n(prim['n'])} held-out possession moments "
                    f"from 9 matches, adding the RTON option-set counts to the carrier and pitch-control baseline "
                    f"changed mean `turnover_3s` log-loss by {_f(pc['estimate'], sign=True)} (95% CI "
                    f"{_f(pc['lo'], sign=True)} to {_f(pc['hi'], sign=True)}). The pre-registered rule requires the "
                    'whole interval to lie below 0.', '',
                    'Every feature is computed from tracking at t* = detected release − 0.2 s and knows nothing '
                    'about the pass target, the receiver, the end location, the next event or the outcome.', '',
                    '## Results: `turnover_3s` (primary)', '',
                    'Leave-one-match-out over the 9 evaluation matches; every number is out-of-fold. Bootstrap: '
                    '2,000 match-level resamples, seed 20261213, pass-weighted.', '']
    L += _results_block(prim, 'turnover_3s', 'turnover rate')
    L += ['', '## Results: `completion` (secondary, descriptive)', '',
          'The pass\'s own P2 outcome, predicted from the same target-free t* features. Cannot change the decision.',
          '']
    L += _results_block(comp, 'completion', 'completion rate')

    d = p['distributions']
    if p.get('posthoc'):
        L += [''] + _posthoc_block(p['posthoc'])
    L += ['', '## Option sets and label distributions', '',
          'Per moment, every tracked teammate of the carrier at t* is one RTON option.', '']
    rs = p['option_reasons']
    tot = sum(rs.values())
    L += [f"Options labelled over all evaluation moments: {_n(tot)} — "
          + ', '.join(f'{k} {_n(v)} ({100 * v / tot:.1f}%)' for k, v in sorted(rs.items(), key=lambda kv: -kv[1]))
          + '. Unknown and too-close options are not counted in any feature.', '']
    rows = []
    for scope in ('all', 'idsse', 'metrica'):
        for k in ('n_teammates', 'n_robust', 'n_fragile', 'n_closed', 'n_robust_fwd', 'pc_n_above_half'):
            s = d[scope][k]
            rows.append([scope, k, _f(s['mean'], 2), _f(s['median'], 1), f"{s['p10']:.0f} / {s['p90']:.0f}"])
    L += _table(['matches', 'feature', 'mean', 'median', 'p10 / p90'], rows, right_from=2)
    L += ['', 'Outcome rates by number of robust options (all 9 matches, descriptive):', '']
    L += _table(['n_robust', 'moments', 'turnover_3s n', 'turnover rate', 'completion n', 'completion rate'],
                [[b, _n(v['n']), _n(v['turnover_n']), _f(v['turnover_rate'], 3), _n(v['completion_n']),
                  _f(v['completion_rate'], 3)] for b, v in d['by_n_robust'].items()])

    L += ['', '## Dataset', '',
          'Every P2 pass enters detection, whatever its outcome. Moment exclusions are applied in the '
          'pre-registered order and are outcome-blind; each pass is counted once, at the first step it fails. '
          'Outcome exclusions are applied after all features exist.', '']
    head = ['match', 'P2 passes'] + list(M.EXCLUSION_ORDER) + ['moments', 'period_end', 'outcome_unknown',
                                                                'turnover_3s n', 'turnovers',
                                                                'completion n', 'completes']
    rows, tot = [], {}
    for m, ex in p['exclusions'].items():
        dg, c, le = p['diagnostics'][m], p['counts'][m], p['label_exclusions'][m]
        vals = [dg['n_rows']] + [ex.get(k, 0) for k in M.EXCLUSION_ORDER] + [c['labelled'], le.get('period_end', 0),
                                                                          le.get('outcome_unknown', 0),
                                                                          c['turnover_n'], c['turnovers'],
                                                                          c['completion_n'], c['completes']]
        for i, v in enumerate(vals):
            tot[i] = tot.get(i, 0) + v
        rows.append([m] + [_n(v) for v in vals])
    rows.append(['**total**'] + [f'**{_n(tot[i])}**' for i in range(len(tot))])
    L += _table(head, rows)
    if p['sampled']:
        L += ['', '**Sampling:** the pre-registered time fallback was triggered; see the counts above.']
    L += ['', 'Release detection (stage B anchor = mapped time + outcome-blind period offset):', '']
    L += _table(['match', 'stage-A detections', 'period offsets (s)', 'median detected − mapped (s)'],
                [[m, _n(dg['stage_a_detected']),
                  ', '.join(f'P{k} {v:+.2f}' for k, v in sorted(dg['offsets_s'].items())),
                  _f(dg['median_shift_s'], 2, sign=True)] for m, dg in p['diagnostics'].items()])
    lt = p['loss_after_tstar_s']
    L += ['', f"Time from t* to the loss, among turnovers: median {_f(lt['median'], 2)} s "
              f"(p10 {_f(lt['p10'], 2)}, p90 {_f(lt['p90'], 2)}).", '']

    fs = fr['frozen_settings']
    L += ['## Frozen RTON configuration', '',
          f"Calibrated on {fr['sample_moments']} Game 1 moments (seed {fr['seed']}, out of "
          f"{fr['eligible_dev_moments']} outcome-blind moments) by: {fr['criterion']}. "
          f"`outcomes_used: {str(fr['outcomes_used']).lower()}` — {fr['outcomes_used_note']}", '']
    L += _table(['setting', 'value', 'source'],
                [['contact radius', f"{fs['contact_radius_m']} m", 'calibrated'],
                 ['capture speed limit', f"{fs['capture_speed_limit_mps']} m/s", 'calibrated'],
                 ['opponent position shift', f"±{fs['shift_pos_m']} m (x, y)", 'calibrated'],
                 ['opponent velocity shift', f"±{fs['shift_vel_mps']} m/s (x, y)", 'calibrated'],
                 ['min dwell', f"{fs['min_dwell_s']} s", 'RTON default'],
                 ['receive lattice', f"{fs['receive_step_s']} s", 'fixed'],
                 ['ball speed', f"{fs['ball_speed_min_mps']}–{fs['ball_speed_max_mps']} m/s", 'fixed'],
                 ['maximum flight', f"{fs['max_flight_s']} s", 'fixed']], right_from=3)
    L += ['', 'Calibration grid (pooled option labels over all teammates of the sampled moments):', '']
    rows = []
    chosen = json.dumps(fs, sort_keys=True)
    for g in fr['grid']:
        s, c = g['settings'], g['counts']
        mark = ' **← frozen**' if json.dumps(s, sort_keys=True) == chosen else ''
        rows.append([s['contact_radius_m'], s['capture_speed_limit_mps'], s['shift_pos_m'],
                     _n(c.get('robust', 0)), _n(c.get('fragile', 0)), _n(c.get('closed', 0)),
                     _n(c.get('unknown', 0)), f"{g['entropy']:.3f}{mark}"])
    L += _table(['contact (m)', 'capture (m/s)', 'shift (m, m/s)', 'robust', 'fragile', 'closed', 'unknown',
                 'entropy'], rows, right_from=3)

    s2 = p['secondary']
    L += ['', '## Secondary: joint vs relaxed two-pass feasibility (registered horizon only)', '']
    if s2 is None:
        L += ['Not run (`--skip-secondary`).']
    else:
        L += [f"{s2['frames']} t* frames ({s2['frames_with_plans']} with plans), {_n(s2['plans'])} two-pass plans. "
              'Each plan is checked on its own with its registered horizon (last reception + min dwell); no common '
              'horizon, no extended hold.', '',
              f"- joint E = VALID: {_n(s2['joint_valid'])} plans; relaxed E = VALID: {_n(s2['relaxed_valid'])} plans",
              f"- **joint ≠ relaxed: {_n(s2['plans_differ'])} plans in {s2['frames_differ']} frames** "
              '(P3: 40 plans in 21 frames, with different settings, a common extended horizon and different sampled moments; not comparable)', '']
        for e in s2['examples'][:5]:
            L.append(f"- `{e['frame']}` plan `{e['plan']}` (horizon {e['horizon']} s): joint {e['joint_E']}, "
                     f"relaxed {e['relaxed_E']}, block witnesses {e['block_witnesses']}")

    tm, os_ = p['timing'], p['option_seconds']
    L += ['', '## Runtime', '',
          f"Python {p['environment']['python']}, {p['environment']['workers']} worker processes. RTON option sets: "
          f"mean {os_['mean_per_moment']:.1f} s per moment (median {os_['median']:.1f}, p95 {os_['p95']:.1f}), "
          f"{os_['cpu_hours']:.1f} CPU-hours in total. Wall time of the invocation that wrote this file "
          f"(cached stages show ~0): " + ', '.join(f"{k[:-2]} {v / 60:.1f} min" for k, v in tm.items()) + '.']
    L += ['', '## Interpretation, limitations and deviations', '',
          'See [results/p3b_review.md](p3b_review.md) (hand-written; not produced by `run.py`).']
    OUT.write_text('\n'.join(L) + '\n', encoding='utf-8')
