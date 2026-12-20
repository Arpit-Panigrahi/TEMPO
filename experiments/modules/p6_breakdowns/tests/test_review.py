from experiments.core import moments as Mo, possession as Po
from experiments.p6_breakdowns.tests import synth6
from experiments.modules.p6_breakdowns.report import _contrasts


def test_prepare_direction_unavailable_until_first_evidence():
    trk = synth6.match()
    away = [i for i, team in enumerate(trk.player_team) if team == "away"]
    valid = trk.valid.copy()
    valid[:100, away] = False
    delayed = synth6.with_arrays(trk, valid=valid)
    future = valid.copy()
    future[100:, away] = False
    cfg = Po.PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
    def prepare(match):
        return Mo.prepare(match, synth6.status(match), cfg, Mo.MomentSpec(), 0, 400)
    observed = prepare(delayed)
    assert observed["direction_rows"] == {"1": 100}
    assert observed["exclusions"]["direction_unknown"] > 0
    assert observed["eligible"]
    assert all(m.idx >= 100 for m in observed["eligible"])
    assert not prepare(synth6.with_arrays(trk, valid=future))["eligible"]


def test_both_secondary_pressing_decisions_are_descriptive():
    contrast = {"ci": {"estimate": -0.1, "lo": -0.2, "hi": -0.05}, "decision": "adds value under this design"}
    contrasts = dict.fromkeys(("BD_vs_B","BDR_vs_BD","BR_vs_B","BR_vs_BRs","BD_vs_BDs","idsse_only","metrica_only"), contrast)
    contrasts["holder_near"] = dict(contrast, n=1, excluded_far=0, excluded_ball_untracked=0)
    pressing = [line for line in _contrasts(contrasts, "regain_5s") if "registered secondary" in line]
    assert len(pressing) == 2
    assert all("descriptive" in line for line in pressing)

def run_game_one_features():
    from experiments.core.config import DEV_INDEX, DEV_MATCH
    from experiments.core.options.compute import rton_option_set
    from experiments.modules.p6_breakdowns.module import build

    module = build(sample=1)
    prepared = module.prepare(DEV_MATCH, DEV_INDEX)
    demand = module.option_demand(DEV_MATCH, prepared)
    assert demand
    values = {key: rton_option_set(key.match_id, key.frame, key.holder_id, module.option_config.settings)
              for key in demand}
    assert len(module.features(DEV_MATCH, prepared, values)) == 1


def test_game_one_prepare_options_features_with_pass_and_event_reads_denied():
    import pytest
    from experiments.core.config import legacy_cache_dir
    from experiments.core.guards.isolation import runtime_report

    if not (legacy_cache_dir('p3') / 'metrica_game_1_tracking.npz').exists():
        pytest.skip('Game 1 tracking cache unavailable')
    report = runtime_report([], __name__ + ':run_game_one_features')
    assert report['error'] is None, report
    assert not report['hits'], report
