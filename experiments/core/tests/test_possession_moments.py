"""Causal possession, grid, eligibility, lag holders and the stratified sampler."""
import numpy as np
import pytest

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core import tracking as Tr
from experiments.core.features import structure as St
from experiments.p6_breakdowns import dataset as D6
from experiments.p6_breakdowns import possession as Po6
from experiments.p6_breakdowns.tests import synth6

CFG = Po.PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
X = 13.0


def p6_spec():
    return Mo.MomentSpec(extra_checks=(('structure_unavailable', St.structure_check(X)),))


@pytest.fixture(scope='module')
def trk():
    return synth6.match()


def test_commit_hysteresis_dwell_dead_and_period_reset():
    t = np.arange(12) * 0.04
    per = np.array([1] * 8 + [2] * 4)
    raw = np.array([3, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4])
    out = Po.commit(raw, t, per, dwell_s=0.12)
    assert out[0] == Po.UNKNOWN and out[2] == Po.UNKNOWN and out[3] == 3      # adopted after 0.12 s
    assert out[8] == Po.UNKNOWN and out[11] == 4                              # reset at the new period
    raw2 = np.array([3, 3, 3, 3, 5, 3, 3, Po.DEAD, 3, 3, 3, 3])
    out2 = Po.commit(raw2, t, np.ones(12), dwell_s=0.12)
    assert out2[4] == 3 and out2[5] == 3                                       # one-row flicker ignored
    assert out2[7] == Po.DEAD and out2[8] == Po.DEAD and out2[11] == 3         # dead at once, then dwell


def test_committed_state_never_depends_on_later_rows():
    rng = np.random.default_rng(0)
    for _ in range(20):
        n = 200
        raw = rng.choice([0, 1, 2, Po.LOOSE, Po.CONTESTED, Po.DEAD], size=n, p=[.3, .2, .2, .15, .1, .05])
        t = np.cumsum(rng.uniform(0.03, 0.05, n))
        per = np.ones(n)
        base = Po.commit(raw, t, per, 0.2)
        i = int(rng.integers(0, n - 1))
        raw2 = raw.copy()
        raw2[i + 1:] = rng.choice([0, 1, Po.DEAD], size=n - i - 1)
        assert np.array_equal(Po.commit(raw2, t, per, 0.2)[:i + 1], base[:i + 1])


def test_raw_states_contested_loose_holder():
    xy = np.zeros((3, 3, 2), dtype=np.float32)
    xy[:, 0], xy[:, 1] = (10, 10), (10.8, 10)
    xy[0, 2], xy[1, 2], xy[2, 2] = (10.2, 10), (14, 10), (9.0, 10)   # contested / loose / home holds
    v = np.ones((3, 3), dtype=bool)
    trk = Tr.Tracking('r', 'synthetic', xy, v, np.zeros_like(xy), v.copy(), np.arange(3) * 0.04,
                      np.ones(3, dtype=np.int16), ('home:0', 'away:0'), ('home', 'away'), (105.0, 68.0))
    assert Po.raw_states(trk, np.ones(3, dtype=bool), CFG).tolist() == [Po.CONTESTED, Po.LOOSE, 0]
    assert Po.raw_states(trk, np.zeros(3, dtype=bool), CFG).tolist() == [Po.DEAD] * 3


def test_core_possession_and_moments_identical_to_p6(trk):
    st = synth6.status(trk)
    ip = Tr.in_play(trk, st)
    assert np.array_equal(Po.possession(trk, ip, CFG), Po6.possession(trk, ip, Po6.PossessionConfig(0.32, 0.5)))
    p6 = D6.prepare(trk, st, Po6.PossessionConfig(0.32, 0.5), X, 0, 400)
    pc = Mo.prepare(trk, st, CFG, p6_spec(), 0, 400)
    assert pc['grid'] == p6['grid'] and pc['exclusions'] == p6['exclusions']
    assert [(m.idx, m.lag_row(1.0), m.lag_row(2.0), m.holder_id, m.team, m.direction, m.third) for m in pc['sampled']] == \
           [(m.idx, m.m1, m.m2, m.holder_id, m.team, m.direction, m.third) for m in p6['sampled']]


def test_grid_rows_and_lag_rows(trk):
    rows = Mo.grid_rows(trk, np.ones(len(trk.t), dtype=bool))
    assert rows[:3] == [0, 25, 50] and all(b - a == 25 for a, b in zip(rows, rows[1:]))
    assert Mo.earlier_row(trk, 100, 1.0) == 75 and Mo.earlier_row(trk, 100, 2.0) == 50
    assert Mo.earlier_row(trk, 10, 1.0) is None
    assert Mo.lag_name(1.0) == 'm1' and Mo.lag_name(0.5) == 'm0.5'


def test_lag_holder_filters_by_team(trk):
    st = Po.possession(trk, Tr.in_play(trk, synth6.status(trk)), CFG)
    assert Mo.lag_holder(trk, st, 200) == 'home:0'
    assert Mo.lag_holder(trk, st, 200, 'home') == 'home:0' and Mo.lag_holder(trk, st, 200, 'away') is None
    assert Mo.lag_holder(trk, st, 320) is None                       # ball in flight: loose


def _ms(n=100):
    return [Mo.Moment('x', i, 1, float(i), 0, 'h', 'home', 'away', 'left_to_right', ((1.0, 0),),
                      (('third', Mo.THIRDS[i % 3 if i < 60 else 1]), ('team', 'home' if i % 2 else 'away')))
            for i in range(n)]


def test_sample_stratified_proportional_deterministic_and_matches_p6_rule():
    ms = _ms()
    s1, s2 = Mo.sample(ms, 2, 30), Mo.sample(ms, 2, 30)
    assert s1 == s2 and [m.idx for m in s1] == sorted(m.idx for m in s1) and len(s1) == 30
    order = Mo.THIRD_STRATA.order()
    sizes = {s: sum(Mo.stratum_of(m, Mo.THIRD_STRATA) == s for m in ms) for s in order}
    assert Mo.allocation(sizes, 30, order) == {('defensive',): 6, ('middle',): 18, ('attacking',): 6}
    assert Mo.sample(ms, 3, 30) != s1 and Mo.sample(ms, 2, 30, seed=1) != s1
    assert Mo.sample(ms[:20], 0, 30) == ms[:20]
    # P6's draw: rng((seed, i, s)).choice(n_s, k_s) within each third
    mids = [m for m in ms if m.third == 'middle']
    pick = sorted(np.random.default_rng((Mo.SEED, 2, 1)).choice(len(mids), 18, replace=False).tolist())
    assert [m.idx for m in s1 if m.third == 'middle'] == [mids[i].idx for i in pick]


def test_stratification_keys_are_a_parameter():
    spec = Mo.StrataSpec(keys=('third', 'team'), levels={'third': Mo.THIRDS, 'team': ('home', 'away')})
    assert len(spec.order()) == 6 and spec.order()[0] == ('defensive', 'home')
    s = Mo.sample(_ms(), 0, 30, strata=spec)
    assert len(s) == 30 and Mo.sample(_ms(), 0, 30, strata=spec) == s
    with pytest.raises(ValueError):
        Mo.StrataSpec(keys=('team',), levels={'team': ('home',)}, fns={'team': lambda c: 'away'}).values(None)


def test_eligibility_order_and_extra_checks(trk):
    st = synth6.status(trk)
    reject = Mo.MomentSpec(extra_checks=(('never', lambda c: False),))
    p = Mo.prepare(trk, st, CFG, reject, 0, 400)
    assert not p['eligible'] and p['exclusions'].get('never', 0) > 0
    assert set(p['exclusions']) <= set(reject.order())
    assert reject.order()[:7] == Mo.BUILTIN_ORDER
