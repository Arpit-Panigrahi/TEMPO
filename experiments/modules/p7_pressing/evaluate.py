"""P7 models, LOMO and contrasts on the core evaluation library (results/p7_plan.md "Models", "Decision").

Logistic L2 C = 1 standardised on the training folds (core ``lomo_predict``), paired match-level
percentile bootstrap (2,000, seed 20261213, moment-weighted; core ``contrast``). The single primary
contrast BPR - BP on ``loss_5s`` carries the registered sentence; every other contrast is labelled
descriptive and can never change the decision.
"""
from __future__ import annotations

from typing import Callable, Dict, Mapping, Optional, Sequence

import numpy as np

from experiments.core import evaluation as Ev

from .features import B_FEATURES, DESCRIPTIVE, P_FEATURES, R_FEATURES, R_STATIC

MODELS: Dict[str, tuple] = {
    'B': B_FEATURES,
    'BP': B_FEATURES + P_FEATURES,
    'BPR': B_FEATURES + P_FEATURES + R_FEATURES,
    'BPRs': B_FEATURES + P_FEATURES + R_STATIC,
}
ALL_FEATURES = MODELS['BPR']
PRIMARY = ('BPR', 'BP')
PRIMARY_OUTCOME = 'loss_5s'
SUPPORTED = "the ball-holder's option features add value under this design"
NOT_ESTABLISHED = Ev.NOT_ESTABLISHED
DESCRIPTIVE_PREFIX = 'descriptive (not a decision): '
D1_BINS = (('<= -2', -np.inf, -2), ('-1', -1, -1), ('0', 0, 0), ('+1', 1, 1), ('>= +2', 2, np.inf))


def decision(ci: Mapping[str, float]) -> str:
    return Ev.decision(ci, SUPPORTED)


def table(rows, y_cols):
    return Ev.table(rows, ALL_FEATURES, y_cols, extra=DESCRIPTIVE)


def subset(t, mask):
    return {k: v[mask] for k, v in t.items()}


def fit_all(t, y, matches, names=tuple(MODELS)) -> Dict[str, np.ndarray]:
    return {n: Ev.lomo_predict(t, MODELS[n], y, matches) for n in names}


def descriptive_contrast(t, preds, a, b, y, matches) -> Dict[str, object]:
    c = Ev.contrast(t, preds, a, b, y, matches)
    c['decision'] = DESCRIPTIVE_PREFIX + c['decision']
    return c


def rate_by_d1(t, y) -> list:
    sel = t['r_avail_1s'] == 1.0
    out = []
    for name, lo, hi in D1_BINS:
        m = sel & (t['n_safe_d1s'] >= lo) & (t['n_safe_d1s'] <= hi)
        out.append({'bin': name, 'n': int(m.sum()), 'rate': float(t[y][m].mean()) if m.any() else None})
    return out


def not_estimable(reason: str) -> Dict[str, object]:
    return {'estimable': False, 'reason': reason, 'decision': f'not estimable ({reason})'}


def fit_check(t, y: str, matches: Sequence[str], required: Sequence[str] = ()) -> Optional[str]:
    """Reason a LOMO fit / bootstrap on ``t`` cannot be estimated, or None.

    ``required``: matches that must all be present (the registered cohort for the primary). Every
    held-out fold needs test rows and both classes among its training rows.
    """
    mids = t['match_id']
    present = [m for m in matches if (mids == m).any()]
    missing = [m for m in required if m not in present]
    if missing:
        return f'no labelled moments for {missing}'
    if len(present) < 2:
        return f'{len(present)} match(es) with labelled moments; LOMO needs at least 2'
    for m in present:
        train = t[y][mids != m]
        if len(set(np.asarray(train).tolist())) < 2:
            return f'training fold without {m} has a single outcome class'
    return None


def soft(fn: Callable[[], Dict[str, object]]) -> Dict[str, object]:
    """A secondary / descriptive estimate that never aborts the evaluation: errors become 'not estimable'."""
    try:
        out = fn()
    except Exception as exc:                                         # noqa: BLE001 (recorded, not hidden)
        return not_estimable(f'{type(exc).__name__}: {exc}')
    ci = out.get('ci') if isinstance(out, dict) else None
    if ci is not None and not all(np.isfinite([ci['estimate'], ci['lo'], ci['hi']])):
        return {**not_estimable('non-finite bootstrap interval'), 'per_match': out.get('per_match')}
    return {'estimable': True, **out} if isinstance(out, dict) else out


def _descriptive_refit(t, y, matches, mask) -> Dict[str, object]:
    ts = subset(t, mask)
    why = fit_check(ts, y, matches)
    if why:
        return {**not_estimable(why), 'n': int(mask.sum())}
    present = [m for m in matches if (ts['match_id'] == m).any()]
    return {**descriptive_contrast(ts, fit_all(ts, y, present, PRIMARY), *PRIMARY, y, present), 'n': int(mask.sum())}


def primary(t_all, y: str, eval_matches: Sequence[str]) -> Dict[str, object]:
    """The registered primary (BPR - BP on loss_5s), computed and returned before anything else.

    A decision is issued only if every registered match has labelled moments and every training fold
    has both classes; otherwise the result is 'not estimable (reason)'.
    """
    t, matches = Ev.labelled(t_all, y, eval_matches)
    why = fit_check(t, y, eval_matches, required=eval_matches)
    if why:
        return {'table': t, 'matches': matches, 'preds': None, 'BPR_vs_BP': {**not_estimable(why), 'estimable': False}}
    preds = fit_all(t, y, matches)
    main = (Ev.contrast(t, preds, *PRIMARY, y, matches, SUPPORTED) if y == PRIMARY_OUTCOME
            else descriptive_contrast(t, preds, *PRIMARY, y, matches))
    ci = main['ci']
    if not all(np.isfinite([ci['estimate'], ci['lo'], ci['hi']])):
        main = {**main, **not_estimable('non-finite bootstrap interval')}
    else:
        main = {'estimable': True, **main}
    return {'table': t, 'matches': matches, 'preds': preds, 'BPR_vs_BP': main}


def secondary(t, y: str, matches: Sequence[str], preds, idsse: Sequence[str], metrica: Sequence[str]) -> Dict[str, object]:
    """Descriptive results; each one fails soft and none can change the primary."""
    both = (t['r_avail_1s'] == 1.0) & (t['r_avail_2s'] == 1.0)

    def sub(ms):
        ms = [m for m in matches if m in ms]
        why = fit_check(subset(t, np.isin(t['match_id'], ms)), y, ms) if len(ms) else 'no matches'
        return not_estimable(why) if why else descriptive_contrast(t, preds, *PRIMARY, y, ms)

    def coefs():
        clf = Ev.make_model().fit(np.column_stack([t[f] for f in MODELS['BPR']]).astype(float), t[y])
        return {'coefficients': dict(zip(MODELS['BPR'], clf.named_steps['lr'].coef_[0].tolist()))}

    out: Dict[str, object] = {
        'n': int(len(t[y])), 'positives': int(np.sum(t[y])),
        'rates': {m: float(t[y][t['match_id'] == m].mean()) for m in matches},
        'rate_by_n_safe_d1s': soft(lambda: {'bins': rate_by_d1(t, y)}),
    }
    if preds is None:
        for k in ('BP_vs_B', 'BPR_vs_BPRs', 'idsse_only', 'metrica_only'):
            out[k] = not_estimable('the full-sample LOMO fit was not estimable')
        out['both_lags_available'] = {**not_estimable('the full-sample LOMO fit was not estimable'), 'n': int(both.sum())}
        out['scores'] = {}
        out['reliability'] = {}
        out['bpr_coefficients'] = not_estimable('the full-sample LOMO fit was not estimable')
        return out
    out.update({
        'scores': {n: soft(lambda p=p: Ev.scores(t[y], p, t['match_id'], matches)) for n, p in preds.items()},
        'BP_vs_B': soft(lambda: descriptive_contrast(t, preds, 'BP', 'B', y, matches)),
        'BPR_vs_BPRs': soft(lambda: descriptive_contrast(t, preds, 'BPR', 'BPRs', y, matches)),
        'idsse_only': soft(lambda: sub(idsse)),
        'metrica_only': soft(lambda: sub(metrica)),
        'both_lags_available': soft(lambda: _descriptive_refit(t, y, matches, both)),
        'bpr_coefficients': soft(coefs),
        'reliability': {n: soft(lambda p=p: {'bins': Ev.reliability(t[y], p)}) for n, p in preds.items()},
    })
    return out


def evaluate(t_all, y: str, eval_matches: Sequence[str], idsse: Sequence[str], metrica: Sequence[str]) -> Dict[str, object]:
    """Primary first, then the descriptive results (fail-soft). ``BPR_vs_BP`` carries the decision for loss_5s."""
    p = primary(t_all, y, eval_matches)
    out = {'BPR_vs_BP': p['BPR_vs_BP']}
    out.update(secondary(p['table'], y, p['matches'], p['preds'], idsse, metrica))
    return out
