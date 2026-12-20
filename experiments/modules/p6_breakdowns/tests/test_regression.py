"""P6 on the core vs P6's original pipeline: bitwise regression (synthetic match always; real caches if present)."""
import pytest

from experiments.core.config import DEV_MATCH, EVAL_MATCHES, legacy_cache_dir
from experiments.core.guards import devmode as Dm
from experiments.core.guards.leakage import first_difference
from experiments.core.possession import PossessionConfig
from experiments.modules.p6_breakdowns import features as F
from experiments.modules.p6_breakdowns import outcomes as Out
from experiments.p3_pass_robustness import labels as L
from experiments.p6_breakdowns import dataset as D6
from experiments.p6_breakdowns import optionrun as OR6
from experiments.p6_breakdowns import outcomes as Out6
from experiments.p6_breakdowns import possession as Po6
from experiments.p6_breakdowns.tests import synth6

ST = L.RtonSettings(contact_radius_m='3/2')
CFG6, CFG = Po6.PossessionConfig(0.32, 0.5), PossessionConfig(0.32, 0.5)
X = 13.0
PICK = (100, 350, 725)


@pytest.fixture(scope='module')
def both():
    trk = synth6.match()
    st = synth6.status(trk)
    return trk, st, D6.prepare(trk, st, CFG6, X, 0, 400), F.prepare(trk, st, CFG, X, 0, 400)


def test_moments_and_sample_identical(both):
    trk, _, p6, pc = both
    for k in ('in_play', 'states', 'grid', 'exclusions', 'directions'):
        assert first_difference(p6[k], pc[k]) is None, k
    assert [(m.key(), m.m1, m.m2, m.holder_id, m.third) for m in p6['eligible']] == \
           [(m.key(), m.lag_row(1.0), m.lag_row(2.0), m.holder_id, m.third) for m in pc['eligible']]
    assert [m.key() for m in p6['sampled']] == [m.key() for m in pc['sampled']]


def test_b_d_r_features_bitwise_identical(both):
    trk, _, p6, pc = both
    m6 = [m for m in p6['sampled'] if m.idx in PICK]
    mc = [m for m in pc['sampled'] if m.idx in PICK]
    t6, tc = D6.option_tasks(trk, m6, p6['states']), F.option_tasks(trk, mc, pc['states'])
    assert t6 == tc
    recs = OR6.label_in_process(trk, t6, ST)
    for a, b in zip(m6, mc):
        ref = D6.outcome_free_features(trk, a, X, OR6.records_for(a.key(), recs))
        got = F.outcome_free_features(trk, b, X, F.records_for(b.key(), recs))
        assert first_difference(ref, got) is None
        assert set(F.B_FEATURES + F.D_FEATURES + F.R_FEATURES) <= set(got)


def test_outcome_labels_identical_to_p6(both):
    trk, st, p6, pc = both
    dev = synth6.with_arrays(trk, match_id=DEV_MATCH)
    evs, offsets = synth6.events(0), {1: 0.0}
    ref, info6 = Out6.join(trk, p6['sampled'], p6['in_play'], p6['states'], evs, offsets)
    from dataclasses import replace
    dev_moments = [replace(m, match_id=DEV_MATCH) for m in pc['sampled']]
    with pytest.raises(Dm.OutcomeAccessError, match='other matches'):    # provenance: moments must match tracking
        Out.label(dev, pc['sampled'], pc['in_play'], pc['states'], Dm.dev_access('p6'), evs, offsets)
    got, info = Out.label(dev, dev_moments, pc['in_play'], pc['states'], Dm.dev_access('p6'), evs, offsets)
    assert {k.split('|', 1)[1]: v for k, v in ref.items()} == {k.split('|', 1)[1]: v for k, v in got.items()}
    assert info6['shot_events'] == info['shot_events']
    with pytest.raises(Dm.OutcomeAccessError):
        Out.label(synth6.with_arrays(trk, match_id=EVAL_MATCHES[0]), pc['sampled'], pc['in_play'], pc['states'],
                  Dm.dev_access('p6'), evs, offsets)


@pytest.mark.skipif(not (legacy_cache_dir('p6') / 'p6_features_eval_metrica_game_3.json').exists(),
                    reason='P6 caches not present')
def test_real_cached_moments_bitwise_identical_metrica_game_3():
    from experiments.modules.p6_breakdowns.regression import check_match
    r = check_match(('metrica_game_3', EVAL_MATCHES.index('metrica_game_3'), 3))
    assert r['n_differences'] == 0, r['differences']
    assert r['sampled'] == 400 and r['bd_compared'] == 400 and r['r_compared'] == 400
