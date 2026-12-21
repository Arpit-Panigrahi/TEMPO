"""P7 outcome-free stage: leakage (core harness, with injected leaks), lag-holder anchoring, sampling.

Synthetic match only (``synth6``: home:0 dribbles, passes at row 300 to home:1, who holds from row
~348; away:3 wins the ball at row ~708), fast RTON settings for tests only.
"""
from dataclasses import replace

import numpy as np
import pytest

from experiments.core import moments as Mo
from experiments.core.features import rton as Rb
from experiments.core.features import baseline as Bb
from experiments.core.features import pressure as Pb
from experiments.core.guards import isolation as Iso
from experiments.core.guards import leakage as Lk
from experiments.core.options.compute import option_set_on
from experiments.p3_pass_robustness import labels as L
from experiments.p6_breakdowns.tests import synth6

from .. import features as F
from .. import paths as Pa

FAST = L.RtonSettings(contact_radius_m='3/2').as_dict()
D = F.design()
PICK = (350, 725)


def records(trk, m, states):
    return {lag: {'row': row, 'holder': h, 'options': option_set_on(trk, row, h, FAST)}
            for lag, row, h in Rb.demand(trk, m, states)}


def pipeline(trk, status, m):
    """Everything P7 computes before outcomes, recomputed from (possibly mutated) tracking."""
    p = F.prepare(trk, status, D, 0, 400)
    mm = next(x for x in p['eligible'] if x.idx == m.idx)
    return {'moment': mm, 'states': p['states'][:m.idx + 1], 'tasks': F.option_tasks(trk, [mm], p['states']),
            'features': F.feature_row(trk, mm, p['states'], records(trk, mm, p['states']))}


@pytest.fixture(scope='module')
def base():
    trk = synth6.match()
    st = synth6.status(trk)
    p = F.prepare(trk, st, D, 0, 400)
    return trk, st, p, {m.idx: m for m in p['eligible']}


def test_features_complete_and_models_inputs_present(base):
    trk, st, p, ms = base
    f = F.feature_row(trk, ms[350], p['states'], records(trk, ms[350], p['states']))
    assert set(F.B_FEATURES + F.P_FEATURES + F.R_FEATURES + F.DESCRIPTIVE) == set(f)
    assert len(F.B_FEATURES) == 12 and len(F.P_FEATURES) == 6 and len(F.R_FEATURES) == 14


def test_dropped_pressure_columns_are_exact_duplicates_of_b(base):
    trk, st, p, ms = base
    for idx in (100, 350, 450, 800):
        b, pp = Bb.baseline(trk, ms[idx]), Pb.pressure(trk, ms[idx], 1.0, prefix='p_')
        for dup, src in F.P_DUPLICATES.items():
            assert Lk.bitwise_equal(pp[dup], b[src]), (idx, dup)


def test_no_future_leak(base):
    trk, st, p, ms = base
    Lk.check_future_mutation(trk, st, [ms[i] for i in PICK], pipeline, seeds=(0, 1))


def test_no_event_leak(base):
    trk, st, p, ms = base
    assert Lk.check_event_mutation(trk, st, [ms[i] for i in PICK], pipeline, synth6.events(0))['takes_events'] is False


def test_injected_future_row_feature_is_caught(base):
    trk, st, p, ms = base

    def leaky(trk2, st2, m):
        out = pipeline(trk2, st2, m)
        out['features'] = {**out['features'], 'p_leak': float(trk2.xy[m.idx + 5, -1, 0])}
        return out
    with pytest.raises(Lk.LeakageError):
        Lk.check_future_mutation(trk, st, [ms[350]], leaky, seeds=(0,))


def test_injected_future_holder_anchor_is_caught(base):
    """An R anchored on the holder 1 s *after* t (P5's error in the other direction) must fail."""
    trk, st, p, ms = base

    def leaky(trk2, st2, m):
        q = F.prepare(trk2, st2, D, 0, 400)
        mm = next(x for x in q['eligible'] if x.idx == m.idx)
        h = Mo.lag_holder(trk2, q['states'], m.idx + 25)
        return {'holder_m1': h, 'options': None if h is None else option_set_on(trk2, mm.lag_row(1.0), h, FAST)}
    with pytest.raises(Lk.LeakageError):
        Lk.check_future_mutation(trk, st, [ms[i] for i in PICK], leaky, seeds=(0, 1))


def test_lag_anchor_is_holder_at_lag_not_holder_at_t(base):
    """At row 350 home:1 holds; 2 s earlier home:0 held (before passing). The 2 s set is home:0's."""
    trk, st, p, ms = base
    m = ms[350]
    assert m.holder_id == 'home:1'
    tasks = F.option_tasks(trk, [m], p['states'])
    assert [(lag, row, h) for _, lag, row, h in tasks] == [('t', 350, 'home:1'), ('m2', 300, 'home:0')]
    recs = records(trk, m, p['states'])
    assert recs['m2']['holder'] == 'home:0'
    f = F.feature_row(trk, m, p['states'], recs)
    at_t = Rb.counts(trk, 350, 'home:1', m.direction, recs['t']['options'])
    at_lag = Rb.counts(trk, 300, 'home:0', m.direction, option_set_on(trk, 300, 'home:0', FAST))
    for c in Rb.R_STATIC:
        assert f[f'{c}_d2s'] == at_t[c] - at_lag[c]
    assert f['r_avail_2s'] == 1.0 and f['holder_changed_2s'] == 1.0
    # the 1 s lag falls in the pass flight (loose): no set, flag 0, deltas 0, no holder change
    assert f['r_avail_1s'] == 0.0 and f['holder_changed_1s'] == 0.0
    assert all(f[f'{c}_d1s'] == 0.0 for c in Rb.R_STATIC)


def test_same_holder_lags_are_not_flagged_as_changed(base):
    trk, st, p, ms = base
    f = F.descriptive(trk, ms[450], p['states'])
    assert f['holder_changed_1s'] == 0.0 and f['holder_changed_2s'] == 0.0
    assert [h for _, _, _, h in F.option_tasks(trk, [ms[450]], p['states'])] == ['home:1'] * 3


def test_defending_team_lag_holder_gives_no_option_set(base):
    """At row 725 away:3 holds; 1 s and 2 s earlier home:1 (now the defending team) held."""
    trk, st, p, ms = base
    m = ms[725]
    assert m.holder_id == 'away:3' and m.team == 'away'
    assert Rb.lag_holders(trk, m, p['states']) == {'t': 'away:3', 'm1': None, 'm2': None}
    assert [lag for _, lag, _, _ in F.option_tasks(trk, [m], p['states'])] == ['t']
    f = F.feature_row(trk, m, p['states'], records(trk, m, p['states']))
    assert f['r_avail_1s'] == 0.0 and f['r_avail_2s'] == 0.0


def test_ball_in_box_is_eligible_and_counted_as_extra(base):
    trk, st, p, ms = base
    pop = set(p['p6_population'])
    extra = [m for m in p['eligible'] if m.idx not in pop]
    assert extra and all(m.third == 'attacking' for m in extra)
    assert 'ball_in_box' not in p['exclusions']
    assert F.ELIGIBILITY_ORDER == ('contested', 'loose', 'unknown', 'direction_unknown', 'lag_row_missing',
                                   'no_teammates', 'pressure_unavailable')


def test_p6_spec_reproduces_the_p6_module(base):
    from experiments.modules.p6_breakdowns import features as F6
    trk, st, p, ms = base
    theirs = F6.prepare(trk, st, D.possession, D.displaced_m, 0, 10)
    mine = Mo.eligible(trk, theirs['in_play'], theirs['states'], F.p6_spec(D))
    assert [m.key() for m in mine['eligible']] == [m.key() for m in theirs['eligible']]
    assert [m.key() for m in Mo.sample(mine['eligible'], 0, 10, D.p6_seed)] == [m.key() for m in theirs['sampled']]
    assert F.p6_spec(D).order() == F6.ELIGIBILITY_ORDER
    assert set(p['p6_population']) == {m.idx for m in theirs['eligible']}


@pytest.mark.parametrize('n', [5, 12, 30, 400])
def test_sample_contains_p6_sample_when_allocations_allow(base, n):
    trk, st, p, ms = base
    q = F.prepare(trk, st, replace(D, p6_n=10), 0, n)
    assert len(q['sampled']) == min(n, len(q['eligible']))
    assert sum(q['allocation'].values()) == len(q['sampled'])
    assert {m.idx for m in q['sampled']} <= {m.idx for m in q['eligible']}
    assert [m.idx for m in q['sampled']] == sorted(m.idx for m in q['sampled'])
    if n >= 30:     # every p6 stratum's allocation reaches its share of P6's 10-moment draw
        assert q['p6_sampled_in_sample'] == q['p6_sampled'] == 10
    q2 = F.prepare(trk, st, replace(D, p6_n=10), 0, n)
    assert [m.key() for m in q2['sampled']] == [m.key() for m in q['sampled']]


def test_sample_strata_use_registered_seed_and_order():
    ms = [Mo.Moment('x', i, 1, float(i), 0, 'a', 'home', 'away', 'left_to_right', ((1.0, i - 1),),
                    (('third', Mo.THIRDS[i % 3]),)) for i in range(2, 302)]
    p6 = {m.idx for m in ms if m.idx % 5}
    p6s = {m.idx for m in Mo.sample([m for m in ms if m.idx in p6], 4, 60, D.p6_seed)}
    out, alloc = F.sample(ms, p6, p6s, 4, 120, D.seed)
    assert len(out) == 120 and p6s <= {m.idx for m in out}
    assert list(alloc) == [f'{a}|{b}' for a, b in F.STRATA_ORDER]
    assert alloc == {'defensive|p6': 32, 'defensive|extra': 8, 'middle|p6': 32, 'middle|extra': 8,
                     'attacking|p6': 32, 'attacking|extra': 8}
    other, _ = F.sample(ms, p6, p6s, 4, 120, D.seed + 1)
    assert {m.idx for m in other} != {m.idx for m in out}


def test_registered_design_values():
    fz = Pa.frozen()
    assert D.possession.dwell_s == 0.32 and D.possession.tie_margin_m == 0.5 and D.possession.control_radius_m == 1.5
    assert D.displaced_m == 13.0 and D.p6_seed == 20261215 and D.p6_n == 400
    assert D.seed == 20261219 and D.n == 600 and D.min_defenders == 4
    p6 = Pa.p6_frozen()
    assert p6['possession']['dwell_s'] == D.possession.dwell_s and p6['displacement']['displaced_m'] == D.displaced_m
    assert p6['sampling']['seed'] == D.p6_seed and p6['sampling']['per_match'] == D.p6_n
    assert tuple(fz['moments']['eligibility_order']) == F.ELIGIBILITY_ORDER
    assert list(fz['features']['P']) == list(F.P_FEATURES)
    assert [tuple(s) for s in fz['sampling']['strata_order']] == list(F.STRATA_ORDER)


def test_features_never_import_outcomes():
    assert Iso.static_violations([Pa.MODULE_DIR / 'features.py', Pa.MODULE_DIR / 'paths.py']) == {}
    assert Iso.runtime_violations(['experiments.modules.p7_pressing.features']) == []


def test_pressure_check_refuses_an_unregistered_threshold():
    with pytest.raises(ValueError):
        F.pressure_check(3)


def test_game_one_prepare_with_event_and_pass_reads_denied():
    from experiments.core.config import DEV_MATCH
    from experiments.core import tracking as Tr
    if not Tr.tracking_path(DEV_MATCH).exists():
        pytest.skip('Game 1 tracking unavailable')
    report = Iso.runtime_report([], 'experiments.modules.p7_pressing.tests.g1_stages:run')
    assert report['error'] is None, report
    assert not report['hits'], report


def test_option_identity_matches_this_checkout():
    """The frozen option-cache identity is this checkout's key for the unchanged P3b settings."""
    from experiments.core.options.keys import OptionConfig
    rt = Pa.frozen()['inherited']['rton']
    assert OptionConfig.frozen_p3b().hash == rt['config_hash']
    assert rt['config_hash'] not in rt['historical_keys']
