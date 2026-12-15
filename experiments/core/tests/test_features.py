"""Feature blocks B, D, P, R, B1+: identical to P6 / P5 / P3b definitions, causal, composable."""
import pytest

from experiments.core import moments as Mo
from experiments.core import possession as Po
from experiments.core.features import FeatureCollision, compose
from experiments.core.features import baseline as Bb
from experiments.core.features import openness as Ob
from experiments.core.features import pressure as Pb
from experiments.core.features import rton as Rb
from experiments.core.features import structure as Db
from experiments.core.guards.leakage import check_future_mutation, first_difference
from experiments.core.options.compute import option_set_on
from experiments.p3_pass_robustness import labels as L
from experiments.p3b_moments import features as Fe3
from experiments.p3b_moments import posthoc as PH
from experiments.p5_pressing import pressure as Pr5
from experiments.p6_breakdowns import dataset as D6
from experiments.p6_breakdowns import features as F6
from experiments.p6_breakdowns import optionrun as OR6
from experiments.p6_breakdowns import possession as Po6
from experiments.p6_breakdowns.tests import synth6

CFG = Po.PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
ST = L.RtonSettings(contact_radius_m='3/2')
X = 13.0
PICK = (100, 350, 725)


@pytest.fixture(scope='module')
def base():
    trk = synth6.match()
    st = synth6.status(trk)
    spec = Mo.MomentSpec(extra_checks=(('structure_unavailable', Db.structure_check(X)),))
    pc = Mo.prepare(trk, st, CFG, spec, 0, 400)
    p6 = D6.prepare(trk, st, Po6.PossessionConfig(0.32, 0.5), X, 0, 400)
    ms = [m for m in pc['sampled'] if m.idx in PICK]
    m6 = [m for m in p6['sampled'] if m.idx in PICK]
    return trk, st, pc, p6, ms, m6


def test_b_and_d_bitwise_identical_to_p6(base):
    trk, _, _, _, ms, m6 = base
    assert len(ms) == len(PICK)
    for m, n in zip(ms, m6):
        assert first_difference(F6.baseline(trk, n), Bb.baseline(trk, m)) is None
        assert first_difference(F6.defensive(trk, n, X), Db.defensive(trk, m, X)) is None
        assert first_difference(F6.holder_ball_m(trk, n), Bb.holder_ball_m(trk, m)) is None
    assert set(Bb.baseline(trk, ms[0])) == set(Bb.B_FEATURES) and len(Bb.B_FEATURES) == 12
    assert set(Db.defensive(trk, ms[0], X)) == set(Db.d_features()) and Db.d_features() == F6.D_FEATURES


def test_r_bitwise_identical_to_p6_and_anchored_per_lag(base):
    trk, _, pc, p6, ms, m6 = base
    tasks6 = D6.option_tasks(trk, m6, p6['states'])
    rec6 = OR6.label_in_process(trk, tasks6, ST)
    for m, n in zip(ms, m6):
        assert [(lag, row, h) for lag, row, h in Rb.demand(trk, m, pc['states'])] == \
               [(lag, row, h) for k, lag, row, h in tasks6 if k == n.key()]
        recs = {lag: {'row': row, 'holder': h, 'options': option_set_on(trk, row, h, ST.as_dict())}
                for lag, row, h in Rb.demand(trk, m, pc['states'])}
        assert first_difference(F6.rton(trk, n, OR6.records_for(n.key(), rec6)), Rb.rton(trk, m, recs)) is None
    m = next(m for m in ms if m.idx == 350)
    assert Rb.lag_holders(trk, m, pc['states']) == {'t': 'home:1', 'm1': None, 'm2': 'home:0'}
    assert Rb.r_features() == F6.R_FEATURES


def test_p_block_is_p5_pressure_on_the_holder(base):
    trk, _, _, _, ms, _ = base
    for m in ms:
        ref = Pr5.pressure_features(trk, m.idx, m.lag_row(1.0), m.holder_id, m.direction)
        assert first_difference(ref, Pb.pressure(trk, m)) is None
        assert set(Pb.pressure(trk, m, prefix='p_')) == set(Pb.p_features('p_'))


def test_openness_block_is_p3b_b1plus_on_the_holder(base):
    trk, _, _, _, ms, _ = base
    for m in ms:
        ref = PH.plus_features(Fe3.snapshot(trk, m.idx), m.holder_id, m.direction)
        assert first_difference(ref, Ob.openness(trk, m)) is None
        assert set(Ob.OPENNESS_FEATURES) <= set(Ob.openness(trk, m))


def test_compose_refuses_collisions_and_propagates_unavailable(base):
    trk, _, _, _, ms, _ = base
    m = ms[0]
    with pytest.raises(FeatureCollision):
        compose(Db.defensive(trk, m, X), Pb.pressure(trk, m))          # both define def_hull_m2
    both = compose(Db.defensive(trk, m, X), Pb.pressure(trk, m, prefix='p_'))
    assert 'def_hull_m2' in both and 'p_def_hull_m2' in both
    assert compose({'a': 1.0}, None) is None


def test_every_block_is_causal(base):
    trk, st, _, _, ms, _ = base
    spec = Mo.MomentSpec(extra_checks=(('structure_unavailable', Db.structure_check(X)),))

    def fn(t, s, m):
        p = Mo.prepare(t, s, CFG, spec, 0, 400)
        mm = next(x for x in p['eligible'] if x.idx == m.idx)
        recs = {lag: {'row': row, 'holder': h, 'options': option_set_on(t, row, h, ST.as_dict())}
                for lag, row, h in Rb.demand(t, mm, p['states'])}
        return {'states': p['states'][:m.idx + 1], 'moment': mm, 'B': Bb.baseline(t, mm), 'D': Db.defensive(t, mm, X),
                'P': Pb.pressure(t, mm), 'R': Rb.rton(t, mm, recs), 'O': Ob.openness(t, mm)}

    rep = check_future_mutation(trk, st, ms[:2], fn, seeds=(0,))
    assert rep == {'moments': 2, 'mutations': 2}


def test_records_from_raises_on_a_missing_set(base):
    trk, _, pc, _, ms, _ = base
    with pytest.raises(KeyError):
        Rb.records_from(trk, ms[0], pc['states'], lambda mid, row, h: None)


def test_rolling_displacement_distances_are_causal(base):
    """n_def_displaced is a coarse count, so check the underlying 10 s rolling distances bitwise."""
    trk, st, _, _, ms, _ = base

    def fn(t, s, m):
        out = {}
        for name, row in m.rows():
            cols = Db.outfield(trk, row, m.defending, m.direction)
            out[name] = (Db.outfield(t, row, m.defending, m.direction), Db.displacement(t, row, cols))
        return out

    assert check_future_mutation(trk, st, ms, fn, seeds=(0, 1))['mutations'] == 6
