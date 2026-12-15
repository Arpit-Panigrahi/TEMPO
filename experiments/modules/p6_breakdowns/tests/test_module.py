"""P6 module: leakage via the core harness, isolation, registered models and wording, freeze paths."""
from experiments.core.config import RESULTS_DIR
from experiments.core.guards import isolation as Iso
from experiments.core.guards import leakage as Lk
from experiments.core.options.compute import option_set_on
from experiments.core.possession import PossessionConfig
from experiments.modules.p6_breakdowns import evaluate as V
from experiments.modules.p6_breakdowns import features as F
from experiments.modules.p6_breakdowns import paths as P
from experiments.p3_pass_robustness import labels as L
from experiments.p6_breakdowns.tests import synth6

CFG = PossessionConfig(0.32, 0.5)
FAST = L.RtonSettings(contact_radius_m='3/2').as_dict()
X = 13.0


def pipeline(trk, status, m):
    p = F.prepare(trk, status, CFG, X, 0, 400)
    mm = next(x for x in p['eligible'] if x.idx == m.idx)
    tasks = F.option_tasks(trk, [mm], p['states'])
    recs = {(k, lag): {'row': row, 'holder': h, 'options': option_set_on(trk, row, h, FAST)} for k, lag, row, h in tasks}
    return {'moment': mm, 'states': p['states'][:m.idx + 1], 'tasks': tasks,
            'features': F.outcome_free_features(trk, mm, X, F.records_for(mm.key(), recs))}


def test_outcome_free_stage_has_no_future_or_event_leak():
    trk = synth6.match()
    st = synth6.status(trk)
    ms = [m for m in F.prepare(trk, st, CFG, X, 0, 400)['sampled'] if m.idx in (350, 725)]
    assert len(ms) == 2
    Lk.check_future_mutation(trk, st, ms, pipeline, seeds=(0,))
    assert Lk.check_event_mutation(trk, st, ms, pipeline, synth6.events(0))['takes_events'] is False


def test_features_module_never_reaches_outcomes():
    files = [P.MODULE_DIR / 'features.py', P.MODULE_DIR / 'paths.py']
    assert Iso.static_violations(files) == {}
    assert Iso.runtime_violations(['experiments.modules.p6_breakdowns.features']) == []


def test_model_sets_and_wording_as_registered():
    m = V.MODELS
    assert len(F.B_FEATURES) == 12 and len(F.D_FEATURES) == 18 and len(F.R_FEATURES) == 14
    assert m['BD'] == F.B_FEATURES + F.D_FEATURES and m['BDR'] == m['BD'] + F.R_FEATURES
    assert set(m['BR']) - set(m['BRs']) == set(F.R_DELTA) and set(m['BRs']) - set(m['B']) == set(F.R_STATIC)
    assert V.decision({'lo': -0.02, 'hi': -1e-9}) == 'the defensive-structure features add value under this design'
    assert V.decision({'lo': -0.02, 'hi': 0.0}) == 'an increment was not established'
    assert F.ELIGIBILITY_ORDER == ('contested', 'loose', 'unknown', 'ball_in_box', 'direction_unknown',
                                   'lag_row_missing', 'no_teammates', 'structure_unavailable')


def test_freeze_covers_the_unchanged_registered_plan_and_configs():
    names = [p.relative_to(RESULTS_DIR.parent).as_posix() for p in P.FREEZE_PATHS]
    assert names[:3] == ['results/p6_plan.md', 'results/p6_frozen_config.json', 'results/p3b_frozen_config.json']
    assert P.frozen()['possession']['dwell_s'] == 0.32 and P.frozen()['displacement']['displaced_m'] == 13.0
    assert P.frozen()['sampling']['per_match'] == 400


def test_report_only_for_a_registered_nine_match_run():
    from experiments.modules.p6_breakdowns.module import P6Module
    mod = P6Module.__new__(P6Module)
    assert mod.report({'registered_sample': False, 'matches': []}) is None
    assert mod.report({'registered_sample': True, 'matches': ['metrica_game_1']}) is None
