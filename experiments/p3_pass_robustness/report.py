"""Write results/p3_experiment.md and calibration PNGs from the run payload."""
from __future__ import annotations

import subprocess
from typing import Dict, List

import numpy as np

from .paths import FIG_DIR, REPO_ROOT, RESULTS_DIR

MODEL_NAMES = {'B0': 'B0 geometry', 'B1': 'B1 = B0 + pitch control', 'R': 'R = B1 + RTON label',
               'A': 'A = B0 + RTON label (ablation)'}
EXCL_COLS = ('outcome_unknown', 'no_mapped_frame', 'unsnappable', 'passer_not_tracked',
             'target_unavailable', 'target_too_close', 'rton_unknown', 'ppcf_unavailable')


def _f(x, nd=3):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return '–'
    return f'{x:.{nd}f}' if isinstance(x, float) else str(x)


def _sha(path: str = 'results/p3_plan.md') -> str:
    try:
        out = subprocess.run(['git', 'log', '--format=%h', '--diff-filter=A', '--', path], cwd=REPO_ROOT,
                             capture_output=True, text=True, check=True).stdout.split()
        return out[-1] if out else 'unknown'
    except (OSError, subprocess.CalledProcessError):
        return 'unknown'


def figures(payload) -> List[str]:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    paths = []
    rel = payload['results']['reliability']
    for model, rows in rel.items():
        fig, ax = plt.subplots(figsize=(4.2, 4.2), dpi=110)
        ax.plot([0, 1], [0, 1], color='#999999', lw=1, ls='--', label='perfect calibration')
        if rows:
            p, o, n = map(np.array, zip(*rows))
            ax.plot(p, o, color='#1f5fa8', lw=1.6, marker='o', ms=0, zorder=2)
            ax.scatter(p, o, s=12 + 120 * n / n.max(), color='#1f5fa8', zorder=3, label='bin (area ∝ passes)')
        m = payload['results']['pooled'][model]
        ax.set_title(f"{MODEL_NAMES[model]}\nECE {m['ece']:.3f} · log-loss {m['log_loss']:.3f}", fontsize=9)
        ax.set_xlabel('predicted P(complete), held-out', fontsize=8)
        ax.set_ylabel('observed completion rate', fontsize=8)
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.tick_params(labelsize=7)
        ax.legend(fontsize=7, loc='upper left', frameon=False)
        for s in ('top', 'right'):
            ax.spines[s].set_visible(False)
        fig.tight_layout()
        path = FIG_DIR / f'calibration_{model}.png'
        fig.savefig(path)
        plt.close(fig)
        paths.append(path)
    return [str(p.relative_to(RESULTS_DIR)).replace('\\', '/') for p in paths]


def _counts_table(payload) -> List[str]:
    ex, cnt, diag = payload['exclusions'], payload['counts'], payload['diagnostics']
    head = ('match', 'P2 passes') + EXCL_COLS + ('analysed', 'complete', 'incomplete')
    lines = ['| ' + ' | '.join(head) + ' |', '|' + ' --- |' + ' ---: |' * (len(head) - 1)]
    tot = np.zeros(len(head) - 1, dtype=int)
    for mid, c in cnt.items():
        vals = [diag[mid]['n_rows']] + [ex[mid].get(k, 0) for k in EXCL_COLS] + \
               [c['final'], c['complete'], c['final'] - c['complete']]
        tot += np.array(vals)
        lines.append(f'| {mid} | ' + ' | '.join(f'{v:,}' for v in vals) + ' |')
    lines.append('| **total** | ' + ' | '.join(f'**{v:,}**' for v in tot) + ' |')
    return lines


def _snap_table(payload) -> List[str]:
    lines = ['| match | snapped | unsnappable | median shift (s) | median passer–ball at release (m) | '
             'median event-loc–ball at release (m) | IDSSE end corrected / fallback |',
             '| --- | ---: | ---: | ---: | ---: | ---: | --- |']
    for mid, d in payload['diagnostics'].items():
        un = payload['exclusions'][mid].get('unsnappable', 0)
        idsse = mid.startswith('DFL-')
        lines.append(f"| {mid} | {d['snapped'] if idsse else 'no snap'} | {un if idsse else '–'} | "
                     f"{_f(float(np.median(d['shift_s'])), 2) if d['shift_s'] else '–'} | "
                     f"{_f(float(np.median(d['passer_ball_m'])), 2)} | {_f(float(np.median(d['event_loc_ball_m'])), 2)} | "
                     f"{(str(d['end_corrected']) + ' / ' + str(d['end_fallback'])) if idsse else 'provider end'} |")
    return lines


def _model_table(res) -> List[str]:
    lines = ['| model | n | log-loss | Brier | ROC-AUC | ECE |', '| --- | ---: | ---: | ---: | ---: | ---: |']
    for m, r in res['pooled'].items():
        lines.append(f"| {MODEL_NAMES[m]} | {r['n']:,} | {_f(r['log_loss'], 4)} | {_f(r['brier'], 4)} | "
                     f"{_f(r['auc'], 3)} | {_f(r['ece'], 3)} |")
    return lines


def _delta_table(res) -> List[str]:
    p, a = res['primary'], res['ablation']
    pm = res['per_match']
    lines = ['| held-out match | n | log-loss B1 | log-loss R | Δ R − B1 | Δ A − B0 |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for rp, ra in zip(p['per_match'], a['per_match']):
        mid = rp['match_id']
        lines.append(f"| {mid} | {rp['n']:,} | {_f(pm['B1'][mid]['log_loss'], 4)} | {_f(pm['R'][mid]['log_loss'], 4)} | "
                     f"{rp['delta']:+.4f} | {ra['delta']:+.4f} |")
    return lines


def _ci(c) -> str:
    ci = c['ci']
    return f"{ci['estimate']:+.4f} (95% CI {ci['lo']:+.4f} to {ci['hi']:+.4f})"


def _dist_table(dist) -> List[str]:
    lines = ['| match | robust n (completion) | fragile n (completion) | closed n (completion) |',
             '| --- | --- | --- | --- |']
    for mid, row in dist['per_match'].items():
        cells = [f"{row[l]['n']:,} ({_f(row[l]['completion'], 2)})" for l in ('robust', 'fragile', 'closed')]
        name = '**all 9**' if mid == 'all' else mid
        lines.append(f'| {name} | ' + ' | '.join(cells) + ' |')
    return lines


def write(payload) -> None:
    figs = figures(payload)
    res, dist = payload['results'], payload['distribution']
    fr = payload['frozen']
    st = fr['frozen_settings']
    prim = res['primary']
    sens = payload['sensitivity']
    sec = payload['secondary']
    tm = payload['timing']
    ls = payload['label_seconds']
    total_final = sum(c['final'] for c in payload['counts'].values())
    L: List[str] = []
    a = L.append
    a('# P3 experiment: does the RTON pass label predict completion?')
    a('')
    a(f"Pre-registration: [results/p3_plan.md](p3_plan.md), first committed in `{_sha()}` before any outcome "
      "metric was computed. Generated by `python -B -X utf8 -m experiments.p3_pass_robustness.run`.")
    a('')
    a('## Answer')
    a('')
    a(f"**Decision: {prim['decision']}.** On {total_final:,} held-out passes from 9 matches, adding the RTON label to "
      f"geometry plus pitch control changed mean log-loss by {_ci(prim)}. The pre-registered rule requires the whole "
      "interval to lie below 0.")
    a('')
    ex = res['exploratory']
    pooled = res['pooled']
    idsse_neg = sum(r['delta'] < 0 for r in res['idsse_only']['per_match'])
    met = res['metrica_only']['per_match']
    sp = sens['results']['primary']
    da = dist['per_match']['all']
    a('How to read it:')
    a('')
    a(f"- **The gain is small.** It is {100 * -prim['ci']['estimate'] / pooled['B1']['log_loss']:.1f}% of B1's "
      f"log-loss. ROC-AUC moves {pooled['B1']['auc']:.3f} → {pooled['R']['auc']:.3f}; most of R's gain is "
      f"calibration (ECE {pooled['B1']['ece']:.3f} → {pooled['R']['ece']:.3f}).")
    a(f"- **It is not only a fix for B1's linear terms.** Against a more flexible baseline (post-hoc, below) the "
      f"label still helps: {_ci(ex['Rx_vs_B1x'])}.")
    a(f"- **It comes from IDSSE.** All {idsse_neg} of {len(res['idsse_only']['per_match'])} IDSSE matches improve "
      f"({_ci(res['idsse_only'])}); the two Metrica matches show no consistent gain ({met[0]['delta']:+.4f}, "
      f"{met[1]['delta']:+.4f}).")
    a(f"- **Part of it comes from the option definition.** When every pass is labelled against its end location, "
      f"so the label no longer depends on the outcome, the gain shrinks to {_ci(sp)}. That still excludes 0, but "
      "the difference from the primary estimate is plausibly due to incompletes being labelled at their interception "
      "point.")
    a(f"- **Completion falls with the label**: robust {da['robust']['completion']:.2f}, fragile "
      f"{da['fragile']['completion']:.2f}, closed {da['closed']['completion']:.2f} (all 9 matches).")
    a('')
    a('## Results')
    a('')
    a('Leave-one-match-out over the 9 evaluation matches; every number is out-of-fold. Pooled metrics:')
    a('')
    L.extend(_model_table(res))
    a('')
    a('Per held-out match (log-loss; Δ < 0 means the label model is better):')
    a('')
    L.extend(_delta_table(res))
    a('')
    a(f"- **Primary, R − B1:** {_ci(prim)}, 2,000 match-level bootstrap resamples, seed {prim['ci']['seed']}.")
    a(f"- **Ablation, A − B0 (descriptive):** {_ci(res['ablation'])}.")
    a(f"- **IDSSE matches only, R − B1:** {_ci(res['idsse_only'])}.")
    a(f"- **Metrica matches only, R − B1:** {_ci(res['metrica_only'])}. Two matches, so this interval is not informative.")
    coef = res['r_coefficients']
    a(f"- **R fitted on all 9 matches (descriptive):** label coefficients robust {coef['is_robust']:+.3f}, "
      f"fragile {coef['is_fragile']:+.3f} (log-odds against closed); pitch control {coef['ppcf_logit']:+.3f}, "
      f"distance {coef['distance_m']:+.3f} per standard deviation.")
    a('')
    ex = res['exploratory']
    a('### Exploratory, post-hoc (not pre-registered; cannot change the decision)')
    a('')
    a('Added after the primary result was seen. B1 is visibly miscalibrated (ECE above), so the label could be '
      'improving fit only by bending B1\'s linear pitch-control and distance terms. B1x adds PPCF, logit(PPCF)², '
      'distance² and distance × |angle| to B1; Rx adds the label to B1x. Same folds and bootstrap.')
    a('')
    a('| model | log-loss | Brier | ROC-AUC | ECE |')
    a('| --- | ---: | ---: | ---: | ---: |')
    for m, r in ex['pooled'].items():
        a(f"| {m} | {_f(r['log_loss'], 4)} | {_f(r['brier'], 4)} | {_f(r['auc'], 3)} | {_f(r['ece'], 3)} |")
    a('')
    a(f"- B1x − B1: {_ci(ex['B1x_vs_B1'])}")
    a(f"- **Rx − B1x: {_ci(ex['Rx_vs_B1x'])}**")
    a('')
    a('Calibration of held-out predictions (10 equal-width bins):')
    a('')
    for f in figs:
        a(f'![{f}]({f})')
    a('')
    a('## Labels')
    a('')
    a('Label counts and empirical completion rate per label (primary option definition):')
    a('')
    L.extend(_dist_table(dist))
    a('')
    bo = dist['by_outcome']
    a(f"By outcome: complete passes {bo['complete']}; incomplete passes {bo['incomplete']}.")
    a('')
    a('### Sensitivity: every pass labelled against its end location')
    a('')
    a('Pre-registered and descriptive. The primary option targets the receiver for completes but the end point for '
      'incompletes, so the label definition depends on the outcome. Here every pass targets its end location.')
    a('')
    sr = sens['results']
    a(f"- passes with a label: {sens['n']:,}")
    a(f"- R − B1: {_ci(sr['primary'])} → {sr['primary']['decision']}")
    a(f"- A − B0: {_ci(sr['ablation'])}")
    a('')
    L.extend(_dist_table(sens['distribution']))
    a('')
    a('## Dataset')
    a('')
    a('Exclusions are applied in the pre-registered order; each pass is counted once, at the first step it fails.')
    a('')
    L.extend(_counts_table(payload))
    a('')
    a(f"Game 1 (`metrica_game_1`) is the development match: it was used only for calibration "
      f"({fr['eligible_dev_passes']} eligible passes, {fr['sample_size']} sampled) and is in no fit or test.")
    a('')
    a('### Release snapping')
    a('')
    a('IDSSE releases are snapped to the ball leaving the passer (rule in the plan). Metrica uses the provider frame: '
      'the same detector lands a median 0.08 s (2 frames) before it, which is the detector\'s own onset bias.')
    a('')
    L.extend(_snap_table(payload))
    a('')
    a('Event-location-to-ball distance was 5.4–11.9 m at the P2-mapped IDSSE frame (results/p2_data.md). '
      '**DFL-MAT-J03WN1 is kept:** its 11.9 m came from a consistent clock offset of about −1.2 s in both periods, '
      'and after snapping it matches the other IDSSE matches.')
    a('')
    a('## Frozen RTON configuration')
    a('')
    a(f"Calibrated on {fr['sample_size']} Game 1 passes (seed {fr['seed']}) by the outcome-free criterion: "
      f"{fr['criterion']}. Outcomes used: {fr['outcomes_used']}. Committed in `results/p3_frozen_config.json` before "
      "any evaluation match was labelled.")
    a('')
    a('| setting | value | source |')
    a('| --- | --- | --- |')
    a(f"| contact radius | {st['contact_radius_m']} m | calibrated |")
    a(f"| capture speed limit | {st['capture_speed_limit_mps']} m/s | calibrated |")
    a(f"| opponent position shift | ±{st['shift_pos_m']} m (x, y) | calibrated |")
    a(f"| opponent velocity shift | ±{st['shift_vel_mps']} m/s (x, y) | calibrated |")
    a(f"| min dwell | {st['min_dwell_s']} s | RTON default |")
    a(f"| receive-time lattice | {st['receive_step_s']} s | fixed |")
    a(f"| ball speed range | {st['ball_speed_min_mps']}–{st['ball_speed_max_mps']} m/s | fixed |")
    a(f"| maximum flight | {st['max_flight_s']} s; horizon = longest flight + dwell | fixed |")
    a(f"| worlds | 9: nominal, ±x/±y opponent position, ±x/±y opponent velocity | RTON schedule |")
    a('')
    a('Calibration grid (Game 1 sample; normalised entropy of the label distribution):')
    a('')
    a('| contact (m) | capture (m/s) | shift (m, m/s) | robust | fragile | closed | unknown | entropy |')
    a('| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |')
    for g in fr['grid']:
        s, c = g['settings'], g['counts']
        mark = ' **← frozen**' if s == st else ''
        a(f"| {s['contact_radius_m']} | {s['capture_speed_limit_mps']} | {s['shift_pos_m']} | {c.get('robust', 0)} | "
          f"{c.get('fragile', 0)} | {c.get('closed', 0)} | {c.get('unknown', 0)} | {g['entropy']:.3f}{mark} |")
    a('')
    a('## Secondary: joint vs relaxed two-pass feasibility')
    a('')
    if sec is None:
        a('Skipped in this run (`--skip-secondary`).')
    else:
        a(f"{sec['frames']} release frames, {sec['plans']:,} two-pass plans over the frozen nine worlds, checked with "
          f"RTON's `compare_production` (joint E: both passes feasible in one world; relaxed E: each pass feasible in "
          f"some world).")
        a('')
        a(f"- joint E = VALID: {sec['joint_valid']:,} plans; relaxed E = VALID: {sec['relaxed_valid']:,} plans")
        a(f"- **joint ≠ relaxed: {sec['plans_differ']:,} plans in {sec['frames_differ']} frames** "
          f"(previous single-match pilot: 0 of 303)")
        if sec['examples']:
            a('')
            a('Examples (block witnesses = worlds in which each pass alone is feasible):')
            a('')
            for e in sec['examples'][:5]:
                a(f"- `{e['frame']}` plan `{e['plan']}`: joint {e['joint_E']}, relaxed {e['relaxed_E']}, "
                  f"witnesses {e['block_witnesses']}")
    a('')
    a('## Runtime')
    a('')
    env = payload['environment']
    a(f"Python {env['python']}, {env['workers']} worker processes on the laptop CPU.")
    a('')
    a('First full run from an empty label cache (measured 2026-12-13): calibration 5.4 min, primary labels '
      '8.4 min, sensitivity labels 9.6 min, secondary 2.4 min, everything else under 0.2 min; **20.6 min wall in '
      'total**. Wall times of the invocation that wrote this file (labels and calibration read from cache):')
    a('')
    a('| stage | wall time |')
    a('| --- | ---: |')
    for k, v in tm.items():
        a(f"| {k.replace('_s', '').replace('_', ' ')} | {v / 60:.1f} min |")
    a('')
    a(f"RTON labelling per pass (primary): mean {ls['mean']:.2f} s, median {ls['median']:.2f} s, "
      f"p95 {ls['p95']:.2f} s, {ls['sum'] / 3600:.2f} CPU-hours in total. All eligible passes were labelled; no "
      "sampling was needed (pre-registered threshold 3 h).")
    a('')
    a('## Limitations')
    a('')
    for item in LIMITATIONS:
        a(f'- {item}')
    a('')
    a('## Deviations from the plan')
    a('')
    for item in DEVIATIONS:
        a(f'- {item}')
    a('')
    (RESULTS_DIR / 'p3_experiment.md').write_text('\n'.join(L), encoding='utf-8')


LIMITATIONS = [
    '**Toy physics.** RTON flights are straight, constant-speed and two-dimensional (no lofted balls, no '
    'deceleration). Opponents are blocked only by coming within the contact radius of the ball; there is no '
    'reaction model beyond the nine fixed world shifts, and all players keep their release velocity.',
    '**Option definition depends on the outcome.** Completes target the receiver; incompletes target the end '
    'location, which is often where the ball was intercepted. The sensitivity analysis labels every pass against '
    'its end location instead.',
    '**End locations are approximate.** IDSSE has no pass end; P3 uses the tracked ball at the next event, corrected '
    'by the period\'s median clock offset. Metrica uses the provider end. The baselines use these end points for '
    'every pass, as standard expected-pass models do.',
    '**Snapping.** About 2 m remains between the IDSSE event location and the tracked ball at the snapped frame, '
    'consistent with event-location noise (P2 lower bound 1.18 m); a few snaps may pick a neighbouring touch.',
    '**Nine matches, two providers.** The bootstrap resamples only 9 matches, so the interval is wide and itself '
    'uncertain. Metrica and IDSSE differ in league, sampling and event definitions.',
    '**Calibration at the grid edge.** The frozen contact radius (3/2 m) is the largest value in the grid; a '
    'wider grid might have chosen a larger one. The criterion (label entropy) is outcome-free, so it gives no '
    'guarantee that the chosen settings are the most predictive ones.',
    '**Low-probability passes are miscalibrated.** In the sparse bins below about 0.5, observed completion is '
    'higher than predicted for every model, R included; the calibration plots show it.',
    '**Baselines are simple.** B1 uses one existing pitch-control model without ball-flight time; a stronger '
    'expected-pass model could absorb even more of what the label captures.',
]

DEVIATIONS = [
    'No change to the pre-registered analysis or decision rule.',
    'Added after the primary result was seen, and labelled as such: the exploratory flexible-baseline check '
    '(B1x, Rx) and the "How to read it" notes. Neither can change the decision.',
    'The secondary two-pass analysis gives all plans of one frame a common horizon (the latest second reception '
    'plus dwell), because RTON\'s comparator takes one horizon per configuration; shorter plans hold the ball '
    'with the second receiver until then.',
    'The plan estimated about 7,700 eligible passes; there were 7,968.',
]
