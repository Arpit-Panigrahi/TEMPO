"""P8 models, LOMO, contrasts, the minimum-events rule and the exploratory correlates (results/p8_plan.md).

* Core evaluation only: logistic L2 C = 1 standardised on training folds, LOMO over the nine
  evaluation matches, paired match-level bootstrap (2,000, seed 20261213), core decision wording.
* Primary: (B+RD) - B on ``danger_after_turnover`` (conditional set). The minimum-events rule
  (frozen) can force "an increment was not established" with the verdict "underpowered".
* ``predictive`` refuses any ``post_`` (post-turnover, exploratory) or outcome column, so the
  exploratory count can never enter a model.

Deviation note (core helper not adopted): ``core.evaluation.min_events`` tests the rarer class
against one minimum. The registered rule (results/p8_plan.md) counts **distinct danger episodes**
(>= 100) and **matches with >= 5 positives** (>= 6 of 9), so switching would change a
pre-registered definition. ``power`` keeps the registered rule and reports the core's standard
``UNDERPOWERED`` verdict and ``NOT_ESTABLISHED`` decision.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np

from experiments.core import evaluation as Ev

from .features import B_FEATURES, D_FEATURES, RD_FEATURES
from .outcomes import JOINT, OUTCOME_COLUMNS, POST_COLUMNS, POST_PREFIX, PRIMARY, TURNOVER

MODELS: Dict[str, tuple] = {
    'B': B_FEATURES,
    'B+RD': B_FEATURES + RD_FEATURES,
    'B+D': B_FEATURES + D_FEATURES,
    'B+RD+D': B_FEATURES + RD_FEATURES + D_FEATURES,
}
PRIMARY_CONTRAST = ('B+RD', 'B')
SECONDARY_CONTRAST = ('B+RD+D', 'B+D')
SUPPORTED = 'the rest-defence features add value under this design'
NOT_ESTABLISHED = Ev.NOT_ESTABLISHED
EXPLORATORY_LABEL = 'EXPLORATORY (uses information after t; not a prediction at t)'


class PostTInformation(ValueError):
    """A post-t (exploratory) or outcome column was requested as a predictive feature."""


def predictive(features: Sequence[str]) -> tuple:
    bad = [f for f in features if f.startswith(POST_PREFIX) or f in OUTCOME_COLUMNS]
    if bad:
        raise PostTInformation(f'not allowed in a predictive model (information after t): {bad}')
    return tuple(features)


for _name, _feats in MODELS.items():
    predictive(_feats)
ALL_FEATURES = tuple(dict.fromkeys(f for v in MODELS.values() for f in v))


def table(rows: Sequence[Mapping[str, object]], y_cols=(PRIMARY, JOINT, TURNOVER)) -> Dict[str, np.ndarray]:
    t = Ev.table(rows, predictive(ALL_FEATURES), y_cols)
    t['episode'] = np.array([r.get('episode') or '' for r in rows], dtype=object)
    t['third'] = np.array([r.get('third', '') for r in rows], dtype=object)
    return t


def fit(t, y: str, matches: Sequence[str], names: Sequence[str]) -> Dict[str, np.ndarray]:
    return {n: Ev.lomo_predict(t, predictive(MODELS[n]), y, matches) for n in names}


def power(t, y: str, matches: Sequence[str], rule: Mapping[str, int]) -> Dict[str, object]:
    """The frozen minimum-events rule on the conditional set (episodes and per-match positives)."""
    pos = t[y] == 1
    eps = len(set(t['episode'][pos].tolist()) - {''})
    per = {m: int((pos & (t['match_id'] == m)).sum()) for m in matches}
    ok_matches = sum(v >= rule['min_positive_moments_per_match'] for v in per.values())
    adequate = eps >= rule['distinct_danger_episodes'] and ok_matches >= rule['matches_with_min_positives']
    return {'danger_episodes': eps, 'positive_moments': int(pos.sum()), 'positives_per_match': per,
            'matches_with_min_positives': ok_matches, 'rule': dict(rule),
            'verdict': 'adequately powered' if adequate else Ev.UNDERPOWERED}


def primary_decision(contrast: Mapping[str, object], pw: Mapping[str, object]) -> Dict[str, object]:
    out = dict(contrast)
    if pw['verdict'] == Ev.UNDERPOWERED:
        out['decision'] = NOT_ESTABLISHED
        out['note'] = ('underpowered under the pre-registered minimum-events rule; the contrast is reported '
                       'descriptively and cannot support the decision')
    out['power_verdict'] = pw['verdict']
    return out


def _descr(c: Mapping[str, object]) -> Dict[str, object]:
    return {**c, 'decision': 'descriptive (not a decision): ' + str(c['decision'])}


def outcome_block(t_all, y: str, matches: Sequence[str]) -> Dict[str, object]:
    t, present = Ev.labelled(t_all, y, matches)
    preds = fit(t, y, present, MODELS)
    return {'t': t, 'matches': present, 'preds': preds, 'n': int(len(t[y])), 'positives': int(t[y].sum()),
            'scores': {n: Ev.scores(t[y], p, t['match_id'], present) for n, p in preds.items()},
            'reliability': {n: Ev.reliability(t[y], p) for n, p in preds.items()}}


def coefficients(t, y: str) -> Dict[str, float]:
    feats = MODELS['B+RD']
    clf = Ev.make_model().fit(np.column_stack([t[f] for f in feats]).astype(float), t[y])
    return {f: float(c) for f, c in zip(feats, clf.named_steps['lr'].coef_[0]) if f in RD_FEATURES}


def evaluate(rows: Sequence[Mapping[str, object]], eval_matches: Sequence[str], idsse: Sequence[str],
             metrica: Sequence[str], rule: Mapping[str, int]) -> Dict[str, object]:
    t_all = table(rows)
    out: Dict[str, object] = {}
    blocks = {y: outcome_block(t_all, y, eval_matches) for y in (PRIMARY, JOINT, TURNOVER)}
    b = blocks[PRIMARY]
    pw = power(b['t'], PRIMARY, b['matches'], rule)
    main = Ev.contrast(b['t'], b['preds'], *PRIMARY_CONTRAST, PRIMARY, b['matches'], SUPPORTED)
    out['power'] = pw
    out['primary'] = primary_decision(main, pw)
    out['secondary'] = _descr(Ev.contrast(b['t'], b['preds'], *SECONDARY_CONTRAST, PRIMARY, b['matches']))
    for y in (JOINT, TURNOVER):
        bb = blocks[y]
        out[f'{y}:B+RD_vs_B'] = _descr(Ev.contrast(bb['t'], bb['preds'], 'B+RD', 'B', y, bb['matches']))
        out[f'{y}:B+RD+D_vs_B+D'] = _descr(Ev.contrast(bb['t'], bb['preds'], 'B+RD+D', 'B+D', y, bb['matches']))
    for name, sub in (('idsse_only', idsse), ('metrica_only', metrica)):
        ms = [m for m in b['matches'] if m in sub]
        out[name] = _descr(Ev.contrast(b['t'], b['preds'], *PRIMARY_CONTRAST, PRIMARY, ms)) if ms else None
    out['scores'] = {y: blocks[y]['scores'] for y in blocks}
    out['reliability'] = {y: blocks[y]['reliability'] for y in blocks}
    out['counts'] = {y: {'n': blocks[y]['n'], 'positives': blocks[y]['positives']} for y in blocks}
    out['rd_coefficients'] = coefficients(b['t'], PRIMARY)
    out['by_third'] = by_third(t_all, eval_matches)
    return out


def by_third(t_all, matches: Sequence[str]) -> Dict[str, List[int]]:
    keep = np.isin(t_all['match_id'], matches) & np.isfinite(t_all[TURNOVER])
    out = {}
    for th in sorted(set(t_all['third'][keep].tolist())):
        s = keep & (t_all['third'] == th)
        out[th] = [int(s.sum()), int(np.nansum(t_all[TURNOVER][s])), int(np.nansum(t_all[JOINT][s]))]
    return out


# ----------------------------------------------------------------------------- exploratory ---
def episode_units(rows: Sequence[Mapping[str, object]], matches: Sequence[str]) -> List[Dict[str, object]]:
    """One unit per distinct turnover episode: (match, post_opp_n_safe, post_opp_n_safe_fwd, danger)."""
    seen: Dict[str, Dict[str, object]] = {}
    for r in rows:
        if r['match_id'] in matches and r.get(TURNOVER) == 1 and r.get('post_opp_n_safe') is not None:
            seen.setdefault(r['episode'], {'match_id': r['match_id'], 'n_safe': float(r['post_opp_n_safe']),
                                           'n_safe_fwd': float(r['post_opp_n_safe_fwd']), 'danger': int(r[PRIMARY])})
    return list(seen.values())


def _spearman(x: np.ndarray, y: np.ndarray) -> float:
    from scipy.stats import spearmanr
    if len(x) < 3 or np.all(x == x[0]) or np.all(y == y[0]):
        return float('nan')
    return float(spearmanr(x, y).statistic)


def exploratory(rows: Sequence[Mapping[str, object]], matches: Sequence[str], bins: Sequence[int],
                n_boot: int = Ev.N_BOOT, seed: int = Ev.SEED) -> Dict[str, object]:
    """Danger rate by post_opp_n_safe bin and a match-bootstrap Spearman interval (descriptive only)."""
    units = episode_units(rows, matches)
    out: Dict[str, object] = {'label': EXPLORATORY_LABEL, 'episodes': len(units)}
    if not units:
        return out
    x = np.array([u['n_safe'] for u in units])
    y = np.array([u['danger'] for u in units])
    mid = np.array([u['match_id'] for u in units])
    edges = list(bins)
    table_ = []
    for i, lo in enumerate(edges):
        sel = (x >= lo) & (x < edges[i + 1]) if i + 1 < len(edges) else (x >= lo)
        name = f'{lo}' if i + 1 < len(edges) and edges[i + 1] == lo + 1 else f'>={lo}'
        table_.append({'bin': name, 'episodes': int(sel.sum()), 'danger': int(y[sel].sum()),
                       'rate': float(y[sel].mean()) if sel.any() else None})
    present = sorted(set(mid.tolist()))
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        pick = rng.choice(len(present), len(present), replace=True)
        idx = np.concatenate([np.flatnonzero(mid == present[k]) for k in pick])
        boots.append(_spearman(x[idx], y[idx]))
    boots = np.array([b for b in boots if np.isfinite(b)])
    out.update({'by_bin': table_, 'spearman': _spearman(x, y),
                'spearman_ci': ([float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
                                if len(boots) else None),
                'spearman_fwd': _spearman(np.array([u['n_safe_fwd'] for u in units]), y)})
    return out


def dev_summary(rows: Sequence[Mapping[str, object]]) -> Dict[str, object]:
    """Game 1 dev smoke: counts, rates and episodes. Descriptive; no fit, no contrast."""
    unc = [r for r in rows if r.get(TURNOVER) is not None]
    to = [r for r in unc if r[TURNOVER] == 1]
    pos = [r for r in to if r[PRIMARY] == 1]
    return {'rows': len(rows), 'uncensored': len(unc), 'turnovers': len(to),
            'turnover_rate': len(to) / max(1, len(unc)), 'danger_moments': len(pos),
            'danger_rate_given_turnover': len(pos) / max(1, len(to)), 'joint_rate': len(pos) / max(1, len(unc)),
            'turnover_episodes': len({r['episode'] for r in to}), 'danger_episodes': len({r['episode'] for r in pos})}


def dev_exploratory(rows: Sequence[Mapping[str, object]], bins: Sequence[int]) -> Dict[str, object]:
    """Game 1 dev smoke: episodes and danger by post_opp_n_safe bin (EXPLORATORY, descriptive)."""
    units = {}
    for r in rows:
        if r.get(TURNOVER) == 1 and r.get('post_opp_n_safe') is not None:
            units.setdefault(r['episode'], (min(int(r['post_opp_n_safe']), bins[-1]), int(r[PRIMARY])))
    by: Dict[int, List[int]] = {}
    for b, d in units.values():
        by.setdefault(b, [0, 0])
        by[b][0] += 1
        by[b][1] += d
    return {'label': EXPLORATORY_LABEL, 'episodes_with_post': len(units),
            'by_bin_episodes_danger': {str(k): v for k, v in sorted(by.items())}}
