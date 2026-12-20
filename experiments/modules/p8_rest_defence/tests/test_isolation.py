"""The exploratory post-turnover count (post_*) and outcomes can never reach a predictive feature set."""
from pathlib import Path

import numpy as np
import pytest

from experiments.core.guards import isolation as Iso
from experiments.core.options.compute import option_set_on
from experiments.core.guards import devmode as Dm
from experiments.core.config import DEV_MATCH
from experiments.p3_pass_robustness import labels as L
from experiments.p6_breakdowns.tests import synth6

from .. import evaluate as V
from .. import features as F
from .. import outcomes as Out
from .. import paths as P

PKG = Path(__file__).resolve().parents[1]
OUTCOME_FREE = [PKG / 'features.py', PKG / 'rd.py', PKG / 'paths.py']
FAST = L.RtonSettings(contact_radius_m='3/2').as_dict()
FZ = P.frozen()


def test_feature_code_never_imports_outcome_code():
    assert Iso.static_violations(OUTCOME_FREE) == {}
    assert Iso.runtime_violations(['experiments.modules.p8_rest_defence.features',
                                   'experiments.modules.p8_rest_defence.rd']) == []


def test_feature_code_never_names_the_exploratory_quantities():
    for f in OUTCOME_FREE:
        names = Iso.names_in(f)
        assert not any('exploratory' in n.lower() or n.startswith(Out.POST_PREFIX) for n in names), f
        assert Out.POST_PREFIX not in f.read_text(encoding='utf-8').replace('``post_*``', ''), f


def test_no_model_or_feature_list_contains_a_post_t_or_outcome_column():
    lists = [F.FEATURES, F.B_FEATURES, F.RD_FEATURES, F.D_FEATURES, V.ALL_FEATURES, *V.MODELS.values()]
    for feats in lists:
        assert not any(f.startswith(Out.POST_PREFIX) for f in feats)
        assert not set(feats) & set(Out.OUTCOME_COLUMNS)
    assert set(Out.POST_COLUMNS) <= set(Out.OUTCOME_COLUMNS)


def test_model_builder_refuses_post_t_and_outcome_columns(monkeypatch):
    with pytest.raises(V.PostTInformation):
        V.predictive(V.MODELS['B+RD'] + ('post_opp_n_safe',))
    with pytest.raises(V.PostTInformation):
        V.predictive(('ball_x_att_m', Out.PRIMARY))
    monkeypatch.setitem(V.MODELS, 'B+RD', V.MODELS['B+RD'] + ('post_opp_n_safe',))
    with pytest.raises(V.PostTInformation):
        V.fit({}, Out.PRIMARY, ['metrica_game_2'], ['B+RD'])


def test_exploratory_values_land_in_labels_never_in_feature_rows():
    trk = synth6.with_arrays(synth6.match(1500), match_id=DEV_MATCH)   # 60 s: no censoring near row 700
    st = synth6.status(trk)
    p = F.prepare(trk, st, FZ, 0)
    ms = [m for m in p['eligible'] if m.team == 'home' and 640 <= m.idx <= 700]       # away:3 wins the ball at row 700
    assert ms
    rows = {m.key(): F.feature_row(trk, m, p['states'], FZ) for m in ms}
    acc = Dm.dev_access('p8-test')
    lab, _ = Out.label(trk, ms, p['in_play'], p['states'], acc, events=[], offsets={1: 0.0})
    assert all(v[Out.TURNOVER] == 1 for v in lab.values())
    tasks = Out.exploratory_tasks(trk, lab, p['states'], acc)
    assert len(tasks) == 1 and tasks[0][1] == 'away:3'
    sets = {(d, h): option_set_on(trk, d, h, FAST) for d, h in tasks}
    post = Out.exploratory(trk, ms, lab, p['states'], lambda d, h: sets.get((d, h)), acc)
    assert set(post) == set(lab)
    for k, v in post.items():
        assert set(v) == set(Out.POST_COLUMNS) and all(np.isfinite(list(v.values())))
        assert not set(rows[k]) & set(Out.OUTCOME_COLUMNS)
    merged = [{**F.moment_row(m), **rows[m.key()], **lab[m.key()], **post[m.key()]} for m in ms]
    t = V.table(merged)
    assert not any(k.startswith(Out.POST_PREFIX) for k in t)          # the predictive table drops them


def test_game_one_prepare_and_features_with_event_and_pass_reads_denied():
    from experiments.core.config import legacy_cache_dir
    if not (legacy_cache_dir('p3') / 'metrica_game_1_tracking.npz').exists():
        pytest.skip('Game 1 tracking cache unavailable')
    report = Iso.runtime_report([], 'experiments.modules.p8_rest_defence.tests.g1_stages:run')
    assert report['error'] is None, report
    assert not report['hits'], report
