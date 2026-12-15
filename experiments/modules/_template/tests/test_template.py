"""TEMPLATE tests: keep them, extend them. Synthetic match only (no real data, fast option settings)."""
from pathlib import Path

import pytest

from experiments.core.config import EVAL_MATCHES
from experiments.core.guards import devmode as Dm
from experiments.core.guards import isolation as Iso
from experiments.core.guards import leakage as Lk
from experiments.core.options.compute import option_set_on
from experiments.core.possession import PossessionConfig
from experiments.p3_pass_robustness import labels as L
from experiments.p6_breakdowns.tests import synth6

from .. import evaluate as V
from .. import features as F

PKG = Path(__file__).resolve().parents[1]
CFG = PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
FAST = L.RtonSettings(contact_radius_m='3/2').as_dict()     # fast settings for tests only
PICK = (100, 725)


def pipeline(trk, status, m):
    """Everything the module computes before outcomes, recomputed from (possibly mutated) tracking."""
    p = F.prepare(trk, status, CFG, 0, 400)
    mm = next(x for x in p['eligible'] if x.idx == m.idx)
    recs = {lag: {'row': row, 'holder': h, 'options': option_set_on(trk, row, h, FAST)}
            for lag, row, h in F.Rb.demand(trk, mm, p['states'])}
    return {'moment': mm, 'states': p['states'][:m.idx + 1], 'features': F.feature_row(trk, mm, recs)}


@pytest.fixture(scope='module')
def base():
    trk = synth6.match()
    st = synth6.status(trk)
    p = F.prepare(trk, st, CFG, 0, 400)
    return trk, st, [m for m in p['eligible'] if m.idx in PICK]


def test_features_complete(base):
    trk, st, ms = base
    f = pipeline(trk, st, ms[0])['features']
    assert set(F.FEATURES) <= set(f)


def test_no_future_leak(base):
    trk, st, ms = base
    Lk.check_future_mutation(trk, st, ms, pipeline, seeds=(0,))


def test_no_event_leak(base):
    trk, st, ms = base
    assert Lk.check_event_mutation(trk, st, ms, pipeline, synth6.events(0))['takes_events'] is False


def test_features_never_import_outcomes():
    assert Iso.static_violations([PKG / 'features.py']) == {}
    assert Iso.runtime_violations([f'experiments.modules.{PKG.name}.features']) == []


def test_outcomes_refused_on_evaluation_matches_in_dev_mode(base):
    from .. import outcomes as Out
    trk, st, ms = base
    t = synth6.with_arrays(trk, match_id=EVAL_MATCHES[0])
    with pytest.raises(Dm.OutcomeAccessError):
        Out.label(t, ms, st == -1, st, Dm.dev_access())


def test_decision_wording():
    assert V.SUPPORTED.endswith('add value under this design') or V.SUPPORTED.endswith('adds value under this design')
    assert set(V.MODELS[V.PRIMARY[1]]) < set(V.MODELS[V.PRIMARY[0]])
