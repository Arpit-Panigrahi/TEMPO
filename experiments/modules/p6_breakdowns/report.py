"""Generate results/p6_experiment.md from the run payload.

The hand-written interpretation lives in results/p6_review.md and is never generated. If that file
has a block between REVIEW_START and REVIEW_END, it is embedded verbatim at the top of the report.
"""
from __future__ import annotations

from typing import Dict, List, Mapping

from .features import ELIGIBILITY_ORDER, THIRDS
from .paths import REPORT_PATH, REVIEW_PATH

REVIEW_START, REVIEW_END = '<!-- review-top:start -->', '<!-- review-top:end -->'
MODEL_NAMES = {
    'B': 'B = baseline (ball, pitch control, line, pressure)',
    'BD': 'BD = B + defensive structure and its deterioration',
    'BDR': 'BDR = BD + holder-anchored RTON options',
    'BDs': 'BDs = B + static structure only (descriptive)',
    'BRs': 'BRs = B + static option counts',
    'BR': 'BR = B + options and their Δ',
}
Y_TITLES = {'box_entry_10s': '`box_entry_10s` (primary)', 'shot_10s': '`shot_10s` (secondary, descriptive)',
            'regain_5s': '`regain_5s` (secondary, descriptive: the pressing redesign)'}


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


def _metric_tables(res: Mapping[str, object], y: str, delta_key: str, delta_label: str) -> List[str]:
    out = [f"Pooled out-of-fold metrics, {_n(res['n'])} moments, {_n(res['positives'])} with {y} = 1 "
           f"({res['positives'] / res['n']:.1%}):", '',
           '| model | log-loss | Brier | ROC-AUC | ECE |', '| --- | ---: | ---: | ---: | ---: |']
    for name in MODEL_NAMES:
        p = res['pooled'][name]
        out.append(f"| {MODEL_NAMES[name]} | {p['log_loss']:.4f} | {p['brier']:.4f} | {p['auc']:.3f} | {p['ece']:.3f} |")
    out.append('')
    matches = list(res['per_match']['B'])
    deltas = {r['match_id']: r['delta'] for r in res[delta_key]['per_match']}
    for metric, label, fmt in (('log_loss', 'Log-loss', '.4f'), ('brier', 'Brier', '.4f'), ('auc', 'ROC-AUC', '.3f'),
                               ('ece', 'ECE', '.3f')):
        extra = metric == 'log_loss'
        out += [f'{label} per held-out match:', '',
                '| held-out match | n | rate | ' + ' | '.join(MODEL_NAMES) + (f' | Δ {delta_label} |' if extra else ' |'),
                '| --- | ---: | ---: | ' + ' | '.join('---:' for _ in MODEL_NAMES) + (' | ---: |' if extra else ' |')]
        for m in matches:
            pm = {k: res['per_match'][k][m] for k in MODEL_NAMES}
            row = (f"| {m} | {_n(pm['B']['n'])} | {res['rates'][m]:.3f} | "
                   + ' | '.join(format(pm[k][metric], fmt) for k in MODEL_NAMES))
            out.append(row + (f' | {deltas[m]:+.4f} |' if extra else ' |'))
        out.append('')
    return out


def _contrasts(res: Mapping[str, object], y: str) -> List[str]:
    hn = res['holder_near']
    primary = y == 'box_entry_10s'
    lines = []
    if primary:
        lines.append(f"- **BD − B (registered primary, all 9 matches): {_ci(res['BD_vs_B'])} → {res['BD_vs_B']['decision']}.**")
        lines.append(f"- BDR − BD (registered secondary, descriptive): {_ci(res['BDR_vs_BD'])} → {res['BDR_vs_BD']['decision']}")
    else:
        lines.append(f"- BD − B (descriptive): {_ci(res['BD_vs_B'])}")
        lines.append(f"- BDR − BD (descriptive): {_ci(res['BDR_vs_BD'])}")
    if y == 'regain_5s':
        lines.append(f"- **BR − B (registered secondary, descriptive pressing contrast): {_ci(res['BR_vs_B'])} → {res['BR_vs_B']['decision']}**")
        lines.append(f"- **BR − BRs (registered secondary, descriptive pressing contrast: does the Δ of the holder's options add to static options?): "
                     f"{_ci(res['BR_vs_BRs'])} → {res['BR_vs_BRs']['decision']}**")
    else:
        lines.append(f"- BR − B (descriptive): {_ci(res['BR_vs_B'])}")
        lines.append(f"- BR − BRs (descriptive): {_ci(res['BR_vs_BRs'])}")
    lines += [
        f"- BD − BDs (do the deterioration features add to static structure? descriptive): {_ci(res['BD_vs_BDs'])}",
        f"- IDSSE only (7 matches), BD − B: {_ci(res['idsse_only'])}",
        f"- Metrica only (2 matches), BD − B: {_ci(res['metrica_only'])}. Two matches: not informative.",
        f"- Robustness subset, ball tracked and holder ≤ 1 m from it at t (n = {_n(hn['n'])}; B and BD refitted; "
        f"excluded {_n(hn['excluded_far'])} far, {_n(hn['excluded_ball_untracked'])} ball untracked): BD − B {_ci(hn)}",
    ]
    if primary:
        lines.append('- BD fitted on all 9 matches (descriptive), coefficients per standard deviation: '
                     + ', '.join(f'{k} {v:+.3f}' for k, v in res['bd_coefficients'].items()) + '.')
    return lines


def _dataset(p: Mapping[str, object]) -> List[str]:
    lab_keys = sorted({k for v in p['label_exclusions'].values() for k in v})
    head = (['match', 'grid moments'] + list(ELIGIBILITY_ORDER) + ['contested rate', 'loose rate', 'eligible',
            'pc unavailable', 'sampled'] + lab_keys
            + ['box_entry n', 'entries', 'shot n', 'shots', 'regain n', 'regains'])
    out = ['| ' + ' | '.join(head) + ' |', '| --- | ' + ' | '.join('---:' for _ in head[1:]) + ' |']
    tot: Dict[int, float] = {}
    for mid, c in p['counts'].items():
        oc = p['outcome_counts'][mid]
        ex = c['exclusions']
        vals = ([c['grid']] + [ex.get(k, 0) for k in ELIGIBILITY_ORDER])
        rates = [ex.get('contested', 0) / c['grid'], ex.get('loose', 0) / c['grid']]
        vals2 = ([c['eligible'], c['pitch_control_unavailable'], c['sampled']]
                 + [p['label_exclusions'][mid].get(k, 0) for k in lab_keys]
                 + [oc['box_entry_10s']['n'], oc['box_entry_10s']['positives'], oc['shot_10s']['n'],
                    oc['shot_10s']['positives'], oc['regain_5s']['n'], oc['regain_5s']['positives']])
        allv = vals + vals2
        for i, v in enumerate(allv):
            tot[i] = tot.get(i, 0) + v
        out.append(f'| {mid} | ' + ' | '.join(_n(v) for v in vals) + ' | '
                   + ' | '.join(f'{r:.1%}' for r in rates) + ' | ' + ' | '.join(_n(v) for v in vals2) + ' |')
    k = len([0] + list(ELIGIBILITY_ORDER))
    trates = [tot[1 + ELIGIBILITY_ORDER.index('contested')] / tot[0], tot[1 + ELIGIBILITY_ORDER.index('loose')] / tot[0]]
    out.append('| **total** | ' + ' | '.join(f'**{_n(tot[i])}**' for i in range(k)) + ' | '
               + ' | '.join(f'**{r:.1%}**' for r in trates) + ' | '
               + ' | '.join(f'**{_n(tot[i])}**' for i in range(k, len(tot))) + ' |')
    return out


def _mechanism(mx: Mapping[str, object]) -> List[str]:
    out = ['| subset | n | entries | matches | feature | mean Δ entries | mean Δ non-entries | entry coefficient (third-adjusted) | 95% CI (match-clustered) |',
           '| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | --- |']
    for name in ('all', 'idsse', 'metrica'):
        r = mx[name]
        for f, v in r['coef'].items():
            lo, hi = r['ci'][f]
            out.append(f"| {name} | {_n(r['n'])} | {_n(r['entries'])} | {r['matches']} | {f} | "
                       f"{r['mean_entry'][f]:+.3f} | {r['mean_non_entry'][f]:+.3f} | {v:+.3f} | [{lo:+.3f}, {hi:+.3f}] |")
    out += ['', 'Reading (all 9 matches, pre-registered): '
            + '; '.join(f'`{k}`: {v}' for k, v in mx['all']['reading'].items())
            + '. `def_hull_m2` is descriptive. Association, not causation; Metrica has only 2 matches.',
            '', f"Units dropped: {mx['dropped'] or 'none'}."]
    return out


def provenance_line(p) -> str:
    """Plan / frozen files as committed **blob** ids, plus the approved commit (HEAD of the run)."""
    blobs = p['plan_and_frozen_blobs']
    return (f"Pre-registration: [results/p6_plan.md](p6_plan.md), blob `{blobs['p6_plan.md'][:10]}`. "
            f"Frozen P6 calibration: `results/p6_frozen_config.json`, blob `{blobs['p6_frozen_config.json'][:10]}`. "
            f"Frozen RTON configuration: `results/p3b_frozen_config.json`, blob `{blobs['p3b_frozen_config.json'][:10]}` "
            f"(P3b, not recalibrated). Approved commit `{str(p.get('approved_commit', ''))[:10]}`; the freeze check "
            'compares each file with these git blob ids.')


def write(p: Mapping[str, object]) -> None:
    res = p['results']
    prim = res['box_entry_10s']['BD_vs_B']
    tot_grid = sum(c['grid'] for c in p['counts'].values())
    tot_cont = sum(c['exclusions'].get('contested', 0) for c in p['counts'].values())
    tot_loose = sum(c['exclusions'].get('loose', 0) for c in p['counts'].values())
    av = p['r_lag_availability']
    sec = p['option_seconds']
    lines = [
        '# P6 experiment: does defensive-structure breakdown predict danger?', '',
        review_block() + 'Interpretation, limitations and deviations (hand-written, never generated): '
        '[results/p6_review.md](p6_review.md).', '',
        provenance_line(p) + ' Generated by the core batch runner (`python -B -X utf8 -m experiments.core.batch --queue <queue.yaml>`, module `experiments.modules.p6_breakdowns`).', '',
        '## Answer', '',
        f"**Decision: {prim['decision']}.** On {_n(res['box_entry_10s']['n'])} held-out moments from 9 matches "
        f"(a pre-registered stratified sample of {p['sample_per_match']} per match from a 1 s grid of in-play tracking), "
        f"adding the defensive-structure and deterioration features to the baseline changed mean `box_entry_10s` "
        f"log-loss by {_ci(prim)}. The rule requires the whole interval to lie below 0.", '',
        'Moments are chosen from tracking rows at or before t only (causal possession, no event data). Every '
        'feature reads only tracking rows at or before t. Outcomes are read only after all features exist.', '',
        '## Moments', '',
        f"Causal possession: nearest player within {p['possession']['radius_m']} m of the ball, contested tie margin "
        f"{p['possession']['tie_margin_m']} m, dwell {p['possession']['dwell_s']} s (Game 1 calibration). "
        f"Over the 9 evaluation matches, {_n(tot_grid)} in-play grid moments: contested {_n(tot_cont)} "
        f"({tot_cont / tot_grid:.1%}), loose {_n(tot_loose)} ({tot_loose / tot_grid:.1%}).", '',
        *_dataset(p), '',
        'Eligible and sampled moments by ball third: ' + '; '.join(
            f"{mid} " + ', '.join(f"{th} {c['eligible_by_third'].get(th, 0)}/{c['sampled_by_third'].get(th, 0)}"
                                  for th in THIRDS) for mid, c in p['counts'].items()) + ' (eligible/sampled).', '',
        f"R lag availability (an attacking-team holder at the lag): t − 1 s in {_n(av['m1'])} of {_n(av['moments'])} "
        f"moments ({av['m1'] / av['moments']:.1%}), t − 2 s in {_n(av['m2'])} ({av['m2'] / av['moments']:.1%}).", '',
        'Option labels over all evaluated sets: ' + ', '.join(f'{k} {_n(v)}' for k, v in sorted(p['option_labels'].items())) + '.', '',
    ]
    for y in ('box_entry_10s', 'shot_10s', 'regain_5s'):
        r = res[y]
        dk, dl = ('BR_vs_BRs', 'BR − BRs') if y == 'regain_5s' else ('BD_vs_B', 'BD − B')
        lines += [f'## Results: {Y_TITLES[y]}', '',
                  'Leave-one-match-out over the 9 evaluation matches; every number is out-of-fold. Bootstrap: 2,000 '
                  'match-level resamples, seed 20261213, moment-weighted.', '',
                  *_metric_tables(r, y, dk, dl), *_contrasts(r, y), '']
    shots = p['shots']
    lines += [
        f"`shot_10s` uses the event stream with the P3b period clock offsets ({ {k: {pp: round(v, 2) for pp, v in o.items()} for k, o in p['event_offsets_s'].items()} }). "
        f"Shot events: {sum(s['shot_events'] for s in shots.values())} synced, "
        f"{sum(s['shot_events_unsynced'] for s in shots.values())} dropped without a synced row. IDSSE event times carry about ±1 s of clock noise.", '',
        (f"Time from t to the box entry, among `box_entry_10s` positives: median {p['entry_after_s']['median']:.2f} s "
         f"(p10 {p['entry_after_s']['p10']:.2f}, p90 {p['entry_after_s']['p90']:.2f})." if p['entry_after_s'] else ''), '',
        '## Mechanism: does the structure deteriorate more before box entries? (descriptive, association only)', '',
        'Δ = structure at the entry (or pseudo-entry) time minus 3 s earlier; OLS on an entry indicator with third indicators.', '',
        *_mechanism(p['mechanism']), '',
        '## Runtime', '',
        f"Python {p['environment']['python']}, {p['environment']['workers']} worker processes. Option sets: "
        f"{_n(sec['evaluations'])} evaluations, mean {sec['mean']:.1f} s of elapsed worker wall time each (median "
        f"{sec['median']:.1f}), {sec['worker_hours']:.1f} worker-hours in total. These are elapsed seconds inside each worker "
        '(`perf_counter`), so they include time the machine was suspended; they are not CPU time. Wall time of the '
        'invocation that wrote this file (cached stages show ~0): '
        + ', '.join(f"{k.replace('_s', '')} {v / 60:.1f} min" for k, v in p['timing'].items()) + '.', '',
        '## Interpretation, limitations and deviations', '',
        'See [results/p6_review.md](p6_review.md) (hand-written; never generated).', '',
    ]
    REPORT_PATH.write_text('\n'.join(lines), encoding='utf-8')
