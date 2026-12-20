"""Outcome library (strict bounds, possession maintained, regain, shot, censoring, accounting) and
the evaluation library (LOMO, bootstrap, metrics, decision wording)."""
import numpy as np
import pytest

from experiments.core import evaluation as Ev
from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.config import DEV_MATCH, EVAL_MATCHES
from experiments.core.outcomes import labels as Lb
from experiments.core.outcomes.windows import _period_ends as period_ends
from experiments.core.tracking import Tracking
from experiments.p6_breakdowns import moments as Mo6
from experiments.p6_breakdowns import outcomes as Out6

OUT_BOX, IN_BOX = (60.0, 34.0), (95.0, 34.0)
EPS, TAU = 0.04, 1.0
SPEC = Lb.OutcomeSpec()


def track(times, ball, period=None):
    n = len(times)
    xy = np.zeros((n, 3, 2), dtype=np.float32)
    xy[:, 0], xy[:, 1], xy[:, 2] = (30.0, 10.0), (30.0, 60.0), np.asarray(ball, dtype=np.float32)
    v = np.ones((n, 3), dtype=bool)
    per = np.ones(n, dtype=np.int16) if period is None else np.asarray(period, dtype=np.int16)
    return Tracking('o', 'synthetic', xy, v, np.zeros_like(xy), v.copy(), np.asarray(times, dtype=float), per,
                    ('home:0', 'away:0'), ('home', 'away'), (105.0, 68.0))


def moment(trk):
    return Mo.Moment('o', 0, int(trk.period[0]), float(trk.t[0]), 0, 'home:0', 'home', 'away', 'left_to_right',
                     ((1.0, 0),), (('third', 'middle'),))


def label(times, ball, states, shots=(), period=None, in_play=None):
    trk = track(times, ball, period)
    ip = np.ones(len(times), dtype=bool) if in_play is None else np.asarray(in_play)
    return Lb._labels_for(trk, moment(trk), ip, np.asarray(states, dtype=np.int32), list(shots), period_ends(trk), SPEC)


def series(events, end=TAU + 12.0):
    times = [TAU] + [t for t, _, _ in events] + [end]
    return times, [OUT_BOX] + [b for _, b, _ in events] + [OUT_BOX], [0] + [s for _, _, s in events] + [Po.LOOSE]


@pytest.mark.parametrize('t_entry, expected', [(TAU, 0), (TAU + EPS, 1), (TAU + 10.0, 1), (TAU + 10.0 + EPS, 0), (TAU + 10 + 5e-10, 1), (TAU + 10 + 1e-6, 0)])  # ticks: <0.5 us is representation, 1 us is outside
def test_box_entry_strict_bounds(t_entry, expected):
    if t_entry == TAU:
        lab = label([TAU, TAU + 12.0], [IN_BOX, OUT_BOX], [0, Po.LOOSE])
    else:
        lab = label(*series([(t_entry, IN_BOX, 0)]))
    assert lab['box_entry_10s'] == expected


@pytest.mark.parametrize('t_hold, expected', [(TAU + EPS, 1), (TAU + 5.0, 1), (TAU + 5.0 + EPS, 0)])
def test_regain_strict_bounds(t_hold, expected):
    assert label(*series([(t_hold, OUT_BOX, 1)]))['regain_5s'] == expected
    assert label([TAU, TAU + 12.0], [OUT_BOX, OUT_BOX], [1, Po.LOOSE])['regain_5s'] == 0   # holder at tau itself


def test_possession_maintained_and_censoring():
    assert label(*series([(TAU + 2.0, OUT_BOX, 1), (TAU + 4.0, IN_BOX, 0)]))['box_entry_10s'] == 0
    assert label(*series([(TAU + 2.0, IN_BOX, Po.LOOSE), (TAU + 4.0, OUT_BOX, 1)]))['box_entry_10s'] == 1
    assert label(*series([(TAU + 2.0, IN_BOX, 0)], end=TAU + 4.0)) == {
        'box_entry_10s': None, 'box_entry_reason': 'period_end', 'entry_row': None, 'entry_after_s': None,
        'regain_5s': None, 'regain_reason': 'period_end', 'shot_10s': None, 'shot_reason': 'period_end'}
    lab = label(*series([(TAU + 2.0, IN_BOX, 0)], end=TAU + 7.0))
    assert lab['box_entry_10s'] is None and lab['regain_5s'] == 0     # each outcome censors on its own horizon


def test_shot_window_team_period():
    t, b, s = series([])
    assert label(t, b, s, shots=[(1, TAU + 3.0, 'home')])['shot_10s'] == 1
    assert label(t, b, s, shots=[(1, TAU, 'home'), (1, TAU + 10.1, 'home')])['shot_10s'] == 0
    assert label(t, b, s, shots=[(1, TAU + 3.0, 'away'), (2, TAU + 3.0, 'home')])['shot_10s'] == 0


def test_labels_identical_to_p6_definitions():
    rng = np.random.default_rng(0)
    for _ in range(30):
        n = 400
        times = TAU + np.arange(n) * 0.04
        ball = np.where(rng.random((n, 1)) < 0.1, IN_BOX, OUT_BOX)
        states = rng.choice([0, 1, Po.LOOSE, Po.CONTESTED], size=n, p=[.6, .1, .2, .1])
        ip = rng.random(n) < 0.95
        shots = [(1, float(TAU + rng.uniform(-1, 15)), rng.choice(['home', 'away'])) for _ in range(2)]
        trk = track(times, ball)
        m6 = Mo6.Moment('o', 0, 0, 0, 1, TAU, 0, 'home:0', 'home', 'away', 'left_to_right', 'middle')
        ref = Out6.labels_for(trk, m6, ip, states.astype(np.int32), shots, Out6.period_ends(trk))
        got = Lb._labels_for(trk, moment(trk), ip, states.astype(np.int32), shots, period_ends(trk), SPEC)
        assert got == ref


def test_accounting_counts_positives_negatives_and_exclusions():
    labs = {'a': {'regain_5s': 1, 'regain_reason': 'defending_holder'}, 'b': {'regain_5s': 0, 'regain_reason': 'x'},
            'c': {'regain_5s': None, 'regain_reason': 'period_end'}}
    assert Lb._accounting(labs, Lb.OutcomeSpec(box_entry_h=None, shot_h=None)) == {
        'regain_5s': {'positive': 1, 'negative': 1, 'excluded:period_end': 1}}


# ------------------------------------------------------------------------- evaluation ---

def _table(seed=0, n=40):
    rng = np.random.default_rng(seed)
    mids = np.repeat(np.array(EVAL_MATCHES), n)
    t = {'f1': rng.normal(size=len(mids)), 'f2': rng.normal(size=len(mids)), 'match_id': mids}
    t['y'] = (rng.random(len(mids)) < 1 / (1 + np.exp(-1.5 * t['f1']))).astype(int)
    return t


def test_lomo_refuses_the_dev_match_and_never_sees_held_out_labels():
    t = _table()
    with pytest.raises(Ev.DevMatchInEvaluation):
        Ev.lomo_predict(t, ('f1',), 'y', EVAL_MATCHES + (DEV_MATCH,))
    p1 = Ev.lomo_predict(t, ('f1',), 'y', EVAL_MATCHES)
    t2 = dict(t, y=t['y'].copy())
    sel = t['match_id'] == EVAL_MATCHES[0]
    t2['y'][sel] = 1 - t2['y'][sel]
    p2 = Ev.lomo_predict(t2, ('f1',), 'y', EVAL_MATCHES)
    assert np.array_equal(p1[sel], p2[sel]) and not np.array_equal(p1[~sel], p2[~sel])


def test_contrast_bootstrap_scores_and_decision_wording():
    t = _table()
    preds = {'A': Ev.lomo_predict(t, ('f1', 'f2'), 'y', EVAL_MATCHES), 'B': Ev.lomo_predict(t, ('f2',), 'y', EVAL_MATCHES)}
    c = Ev.contrast(t, preds, 'A', 'B', 'y', EVAL_MATCHES)
    assert c == Ev.contrast(t, preds, 'A', 'B', 'y', EVAL_MATCHES)
    assert c['ci']['n_boot'] == 2000 and c['ci']['seed'] == 20261213 and len(c['per_match']) == 9
    assert c['ci']['hi'] < 0 and c['decision'] == 'adds value under this design'
    rev = Ev.contrast(t, preds, 'B', 'A', 'y', EVAL_MATCHES)
    assert rev['decision'] == 'an increment was not established'
    s = Ev.scores(t['y'], preds['A'], t['match_id'], EVAL_MATCHES)
    assert set(s['pooled']) == {'n', 'log_loss', 'brier', 'auc', 'ece'} and len(s['per_match']) == 9
    assert Ev.decision({'lo': -1, 'hi': -1e-12}, 'the X features add value under this design') == \
        'the X features add value under this design'
    assert Ev.decision({'lo': -1, 'hi': 0.0}) == Ev.NOT_ESTABLISHED == 'an increment was not established'
    with pytest.raises(ValueError):
        Ev.decision({'lo': -1, 'hi': -1}, 'is great')
    d, n = [-0.01, 0.002, -0.004], [100, 300, 200]
    assert Ev.bootstrap_ci(d, n)['estimate'] == pytest.approx((-1 + 0.6 - 0.8) / 600)


def test_table_and_labelled_drop_undefined_outcomes():
    rows = [{'match_id': EVAL_MATCHES[0], 'f': 1.0, 'y': 1}, {'match_id': EVAL_MATCHES[1], 'f': 2.0, 'y': None},
            {'match_id': DEV_MATCH, 'f': 3.0, 'y': 0}]
    t = Ev.table(rows, ('f',), ('y',))
    lt, ms = Ev.labelled(t, 'y', EVAL_MATCHES)
    assert lt['y'].tolist() == [1] and ms == [EVAL_MATCHES[0]]
