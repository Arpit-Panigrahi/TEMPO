"""P8 models, LOMO, contrasts, the minimum-events rule and the exploratory correlates (results/p8_plan.md).

* Core evaluation only: logistic L2 C = 1 standardised on training folds, LOMO over the nine
  evaluation matches, paired match-level bootstrap (2,000, seed 20261213), core decision wording.
* Primary: (B+RD) - B on ``danger_after_turnover`` (conditional set). The minimum-events rule
  (frozen) can force "an increment was not established" with the verdict "underpowered".
* Pre-evaluation amendments A1/A2 (results/p8_plan.md, 2026-12-21): the rule is checked from labels
  before any fit; if it fails, no model is fitted. A LOMO fold whose training labels have one class is
  "not estimable": never fitted, its match excluded from that outcome's contrasts and scores, and the
  primary decision is "an increment was not established" unless every match is estimable.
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


def fold_support(t, y: str, matches: Sequence[str]) -> Dict[str, Optional[str]]:
    """Per held-out match: None if its LOMO training fold has both classes, else why it is not estimable.

    Checked from the labels alone, before any fit (pre-evaluation amendment, results/p8_plan.md)."""
    out: Dict[str, Optional[str]] = {}
    for m in matches:
        tr = t[y][(t['match_id'] != m) & np.isin(t['match_id'], matches)]
        k = set(np.unique(tr).tolist())
        out[m] = (None if k == {0, 1} else 'empty training fold' if not k else
                  'no positives in the training fold' if 1 not in k else 'no negatives in the training fold')
    return out


def lomo(t, features: Sequence[str], y: str, matches: Sequence[str], estimable: Sequence[str]) -> np.ndarray:
    """Out-of-fold predictions; held-out matches whose fold is not estimable stay NaN and are never fitted.

    All folds estimable: the core ``lomo_predict`` itself. Otherwise the same splits (training = the other
    matches of ``matches``) and the same core model, fitted for the estimable folds only."""
    if list(estimable) == list(matches):
        return Ev.lomo_predict(t, features, y, matches)
    X = np.column_stack([t[f] for f in features]).astype(float)
    pred = np.full(len(t[y]), np.nan)
    in_set = np.isin(t['match_id'], matches)
    for m in estimable:
        te = t['match_id'] == m
        tr = in_set & ~te
        pred[te] = Ev.make_model().fit(X[tr], t[y][tr]).predict_proba(X[te])[:, 1]
    return pred


def fit(t, y: str, matches: Sequence[str], names: Sequence[str],
        estimable: Optional[Sequence[str]] = None) -> Dict[str, np.ndarray]:
    """Out-of-fold predictions per model; every feature list passes ``predictive`` first."""
    est = list(matches) if estimable is None else list(estimable)
    return {n: lomo(t, predictive(MODELS[n]), y, matches, est) for n in names}


def power(t, y: str, matches: Sequence[str], rule: Mapping[str, int]) -> Dict[str, object]:
    """The frozen minimum-events rule on the conditional set (episodes and per-match positives)."""
    pos = t[y] == 1
    eps = len(set(t['episode'][pos].tolist()) - {''})
    per = {m: int((pos & (t['match_id'] == m)).sum()) for m in matches}
    per_eps = {m: len(set(t['episode'][pos & (t['match_id'] == m)].tolist()) - {''}) for m in matches}
    ok_matches = sum(v >= rule['min_positive_moments_per_match'] for v in per.values())
    adequate = eps >= rule['distinct_danger_episodes'] and ok_matches >= rule['matches_with_min_positives']
    return {'danger_episodes': eps, 'positive_moments': int(pos.sum()), 'positives_per_match': per,
            'danger_episodes_per_match': per_eps, 'matches_with_min_positives': ok_matches, 'rule': dict(rule),
            'verdict': 'adequately powered' if adequate else Ev.UNDERPOWERED}


UNDERPOWERED_NOTE = ('underpowered under the pre-registered minimum-events rule; the primary models (B, B+RD) '
                     'were not fitted (pre-evaluation amendments A1/A5, results/p8_plan.md)')


def primary_decision(contrast: Mapping[str, object], pw: Mapping[str, object],
                     not_estimable: Optional[Mapping[str, str]] = None) -> Dict[str, object]:
    out = dict(contrast)
    if pw['verdict'] == Ev.UNDERPOWERED:
        out['decision'] = NOT_ESTABLISHED
        out['note'] = ('underpowered under the pre-registered minimum-events rule; the contrast is reported '
                       'descriptively and cannot support the decision')
    elif not_estimable or 'unavailable' in out:
        out['decision'] = NOT_ESTABLISHED
        out['note'] = ('the primary contrast is not estimable on every match with conditional moments '
                       f'({dict(not_estimable or {})}); reported descriptively over the estimable matches '
                       '(pre-evaluation amendment 2026-12-21)')
    out['power_verdict'] = pw['verdict']
    return out


def _descr(c: Mapping[str, object]) -> Dict[str, object]:
    if c.get('unavailable'):
        return dict(c)                                             # 'not estimable (reason)'
    return {**c, 'decision': 'descriptive (not a decision): ' + str(c['decision'])}


def unavailable(a: str, b: str, reason: str) -> Dict[str, object]:
    return {'a': a, 'b': b, 'unavailable': reason, 'per_match': [], 'ci': None,
            'decision': f'not estimable ({reason})'}


class Outcome:
    """One outcome's labelled set, fold support (labels only, A2) and lazily fitted, cached predictions."""

    def __init__(self, t_all, y: str, matches: Sequence[str]):
        self.y = y
        self.t, self.present = Ev.labelled(t_all, y, matches)
        sup = fold_support(self.t, y, self.present)
        self.matches = [m for m in self.present if sup[m] is None]
        self.not_estimable = {m: r for m, r in sup.items() if r}
        self.preds: Dict[str, np.ndarray] = {}

    @property
    def reason(self) -> Optional[str]:
        """Why nothing of this outcome can be fitted (None if at least one fold is estimable)."""
        if not self.present:
            return 'no labelled moments'
        return None if self.matches else 'no estimable fold: ' + '; '.join(sorted(set(self.not_estimable.values())))

    def fit(self, names: Sequence[str]) -> None:
        todo = [n for n in names if n not in self.preds]
        self.preds.update(fit(self.t, self.y, self.present, todo, self.matches))

    def contrast(self, a: str, b: str, within: Optional[Sequence[str]] = None,
                 supported: str = Ev.ADDS_VALUE) -> Dict[str, object]:
        if self.reason:
            return unavailable(a, b, self.reason)
        ms = [m for m in self.matches if within is None or m in within]
        if not ms:
            return unavailable(a, b, 'no estimable match in this subset')
        self.fit((a, b))
        return Ev.contrast(self.t, self.preds, a, b, self.y, ms, supported, mask=np.isin(self.t['match_id'], ms))

    def scores(self) -> Dict[str, object]:
        keep = np.isin(self.t['match_id'], self.matches)
        yy, mids = self.t[self.y][keep], self.t['match_id'][keep]
        return {n: {'scores': Ev.scores(yy, p[keep], mids, self.matches), 'reliability': Ev.reliability(yy, p[keep])}
                for n, p in self.preds.items()}


def guarded(name: str, fn, fallback, errors: Dict[str, str]):
    """Each descriptive output in its own guard: a failure is recorded, never propagated (A5)."""
    try:
        return fn()
    except Exception as exc:                                      # noqa: BLE001 - recorded and reported
        errors[name] = f'{type(exc).__name__}: {exc}'
        return fallback(errors[name])


def coefficients(t, y: str) -> Optional[Dict[str, float]]:
    if set(np.unique(t[y]).tolist()) != {0, 1}:
        return None                                                    # one class: not estimable
    feats = MODELS['B+RD']
    clf = Ev.make_model().fit(np.column_stack([t[f] for f in feats]).astype(float), t[y])
    return {f: float(c) for f, c in zip(feats, clf.named_steps['lr'].coef_[0]) if f in RD_FEATURES}


def counts(t_all, matches: Sequence[str]) -> Dict[str, Dict[str, int]]:
    out = {}
    for y in (PRIMARY, JOINT, TURNOVER):
        t, _ = Ev.labelled(t_all, y, matches)
        out[y] = {'n': int(len(t[y])), 'positives': int(t[y].sum())}
    return out


def evaluate(rows: Sequence[Mapping[str, object]], eval_matches: Sequence[str], idsse: Sequence[str],
             metrica: Sequence[str], rule: Mapping[str, int]) -> Dict[str, object]:
    """The primary first (power from labels; no primary fit when underpowered), then every registered
    descriptive output in its own guard, fitted wherever its own folds are estimable (A1, A2, A5)."""
    t_all = table(rows)
    tp, _ = Ev.labelled(t_all, PRIMARY, eval_matches)
    pw = power(tp, PRIMARY, eval_matches, rule)
    out: Dict[str, object] = {'power': pw, 'counts': counts(t_all, eval_matches),
                              'by_third': by_third(t_all, eval_matches)}
    o = {y: Outcome(t_all, y, eval_matches) for y in (PRIMARY, JOINT, TURNOVER)}
    out['not_estimable'] = {y: o[y].not_estimable for y in o}
    errors: Dict[str, str] = {}
    adequate = pw['verdict'] != Ev.UNDERPOWERED
    out['primary_fitted'] = adequate
    if adequate:
        out['primary'] = guarded(
            'primary', lambda: primary_decision(o[PRIMARY].contrast(*PRIMARY_CONTRAST, supported=SUPPORTED), pw,
                                                o[PRIMARY].not_estimable),
            lambda r: {**unavailable(*PRIMARY_CONTRAST, r), 'decision': NOT_ESTABLISHED, 'power_verdict': pw['verdict'],
                       'note': f'primary contrast not estimable ({r})'}, errors)
    else:
        out['primary'] = {**unavailable(*PRIMARY_CONTRAST, 'underpowered: primary models not fitted'),
                          'decision': NOT_ESTABLISHED, 'power_verdict': Ev.UNDERPOWERED, 'note': UNDERPOWERED_NOTE}
    # ---- registered descriptive outputs (never a decision), each independently guarded ----
    def descr(name, y, a, b, within=None):
        out[name] = guarded(name, lambda: _descr(o[y].contrast(a, b, within)),
                            lambda r: unavailable(a, b, r), errors)
    descr('secondary', PRIMARY, *SECONDARY_CONTRAST)
    for y in (JOINT, TURNOVER):
        descr(f'{y}:B+RD_vs_B', y, 'B+RD', 'B')
        descr(f'{y}:B+RD+D_vs_B+D', y, 'B+RD+D', 'B+D')
    for name, sub in (('idsse_only', idsse), ('metrica_only', metrica)):
        if adequate:
            descr(name, PRIMARY, *PRIMARY_CONTRAST, within=sub)
        else:
            out[name] = unavailable(*PRIMARY_CONTRAST, 'underpowered: primary models not fitted')
    out['rd_coefficients'] = (guarded('rd_coefficients', lambda: coefficients(o[PRIMARY].t, PRIMARY),
                                      lambda r: None, errors) if adequate else None)
    sc = {y: guarded(f'scores:{y}', o[y].scores, lambda r: {}, errors) for y in o}
    out['scores'] = {y: {n: v['scores'] for n, v in sc[y].items()} or None for y in o}
    out['reliability'] = {y: {n: v['reliability'] for n, v in sc[y].items()} or None for y in o}
    out['errors'] = errors
    return out


def by_third(t_all, matches: Sequence[str]) -> Dict[str, Dict[str, int]]:
    """Uncensored moments, turnover and danger moments, and distinct turnover and danger episodes per third
    of the moment at t. An episode (match, D) reached from moments in different thirds counts in each."""
    keep = np.isin(t_all['match_id'], matches) & np.isfinite(t_all[TURNOVER])
    out = {}
    for th in sorted(set(t_all['third'][keep].tolist())):
        s = keep & (t_all['third'] == th)
        to, dz = s & (t_all[TURNOVER] == 1), s & (t_all[JOINT] == 1)
        out[th] = {'moments': int(s.sum()), 'turnover_moments': int(to.sum()), 'danger_moments': int(dz.sum()),
                   'turnover_episodes': len(set(t_all['episode'][to].tolist()) - {''}),
                   'danger_episodes': len(set(t_all['episode'][dz].tolist()) - {''})}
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
