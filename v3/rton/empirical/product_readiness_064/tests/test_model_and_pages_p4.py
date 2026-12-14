"""064: frozen risk model (leave-one-match-out), page routing, navigation, honesty line."""
import json
from pathlib import Path
import re

import pytest

from v3.rton.empirical.product_readiness_064 import build_moments as B
from v3.rton.empirical.product_readiness_064 import risk as R

EVAL9 = ['DFL-MAT-J03WMX', 'DFL-MAT-J03WN1', 'DFL-MAT-J03WOH', 'DFL-MAT-J03WOY', 'DFL-MAT-J03WPY',
         'DFL-MAT-J03WQQ', 'DFL-MAT-J03WR9', 'metrica_game_2', 'metrica_game_3']


# ------------------------------------------------------------------ risk model ---
def test_model_json_is_small_and_holds_no_data():
    text = R.MODEL_PATH.read_text(encoding='utf-8')
    assert len(text.encode()) < 50_000
    spec = json.loads(text)
    assert set(spec) == {'name', 'outcome', 'features', 'estimator', 'source', 'source_sha256', 'n_rows',
                         'base_rate', 'per_match_rate', 'per_match_n', 'development_match', 'folds',
                         'development'}
    for fold in [*spec['folds'].values(), spec['development']]:
        assert set(fold) == {'trained_on', 'n_train', 'mean', 'scale', 'coef', 'intercept', 'base_rate'}
        assert len(fold['mean']) == len(fold['scale']) == len(fold['coef']) == 12


def test_each_match_is_scored_by_a_model_trained_without_it():
    model = R.RiskModel.load()
    assert model.evaluation_matches() == sorted(EVAL9)
    for m in EVAL9:
        fold = model.model_for(m)
        assert fold.kind == 'held_out' and m not in fold.trained_on
        assert sorted(fold.trained_on) == sorted(x for x in EVAL9 if x != m)
    dev = model.model_for('metrica_game_1')
    assert dev.kind == 'development' and sorted(dev.trained_on) == sorted(EVAL9)
    assert model.model_for('some_other_match') is None


def test_typical_rate_for_a_match_uses_only_its_training_matches():
    # Finding 2: the badge thresholds and "typical rate" must not use the scored match's outcomes.
    spec = json.loads(R.MODEL_PATH.read_text(encoding='utf-8'))
    rate, n = spec['per_match_rate'], spec['per_match_n']
    assert sum(n.values()) == spec['n_rows']
    model = R.RiskModel.load()
    for m in EVAL9:
        fold = model.model_for(m)
        train = [x for x in EVAL9 if x != m]
        expect = sum(rate[x] * n[x] for x in train) / sum(n[x] for x in train)
        with_m = sum(rate[x] * n[x] for x in EVAL9) / sum(n.values())
        assert abs(fold.base_rate - expect) < 1e-12
        assert spec['folds'][m]['n_train'] == sum(n[x] for x in train)
        assert abs(fold.base_rate - with_m) > 1e-6                 # M's own outcomes moved it
        assert fold.describe()['base_rate'] == round(expect, 4)
    dev = model.model_for('metrica_game_1')                       # Game 1: its own 9-match model's rate
    assert abs(dev.base_rate - spec['base_rate']) < 1e-12 and 'metrica_game_1' not in rate


def test_a_fold_that_saw_its_match_is_refused():
    spec = json.loads(R.MODEL_PATH.read_text(encoding='utf-8'))
    spec['folds']['metrica_game_2']['trained_on'].append('metrica_game_2')
    spec['development']['trained_on'].append('metrica_game_1')
    bad = R.RiskModel(spec)
    with pytest.raises(R.InSampleModelError):
        bad.model_for('metrica_game_2')
    with pytest.raises(R.InSampleModelError):
        bad.model_for('metrica_game_1')
    assert bad.model_for('metrica_game_3').kind == 'held_out'


def test_fold_scoring_is_a_logistic_of_standardised_features():
    fold = R.RiskModel.load().model_for('DFL-MAT-J03WOY')
    row = dict(zip(fold.features, fold.mean))           # the training mean scores to sigmoid(intercept)
    import math
    assert abs(fold.score([row])[0] - 1 / (1 + math.exp(-fold.intercept))) < 1e-12
    assert fold.score([]).shape == (0,)


ROWS = Path(__file__).resolve().parents[5]


@pytest.mark.skipif(not (lambda: __import__('v2.data.sources', fromlist=['data_dir']).data_dir()
                         .joinpath('cache', 'p3', 'p3b_rows.json').is_file())(),
                    reason='P3b rows cache not available')
def test_committed_json_reproduces_the_p3b_out_of_fold_predictions():
    from v3.rton.empirical.product_readiness_064 import fit_risk_model as F
    from experiments.p3_pass_robustness.paths import cache_dir
    rows = cache_dir() / 'p3b_rows.json'
    spec = json.loads(R.MODEL_PATH.read_text(encoding='utf-8'))
    check = F.verify(spec, rows)
    assert check['max_abs_diff_vs_p3b_lomo'] < 1e-9 and round(check['pooled_oof_logloss'], 4) == 0.3771


# ------------------------------------------------------------- build helpers ---
def test_pass_target_ignores_opponents_named_as_intended_receiver():
    assert B.pass_target({'team': 'home', 'receiver_id': 'idsse:M:home:A', 'intended_receiver_id': None}) \
        == 'idsse:M:home:A'
    assert B.pass_target({'team': 'home', 'receiver_id': None, 'intended_receiver_id': 'idsse:M:away:B'}) is None
    assert B.pass_target({'team': 'away', 'receiver_id': None, 'intended_receiver_id': 'idsse:M:away:B'}) \
        == 'idsse:M:away:B'
    assert B.pass_target({'team': 'away'}) is None


def test_directions_by_majority_per_period_and_team():
    passes = ([{'period': 1, 'team': 'home', 'attack_direction': 'left_to_right'}] * 3 +
              [{'period': 1, 'team': 'home', 'attack_direction': 'right_to_left'}] +
              [{'period': 1, 'team': 'away', 'attack_direction': 'right_to_left'}] * 2 +
              [{'period': 2, 'team': 'home', 'attack_direction': 'right_to_left'}] * 2 +
              [{'period': 2, 'team': 'away', 'attack_direction': 'left_to_right'},
               {'period': 2, 'team': 'away', 'attack_direction': None}])
    assert B.directions(passes) == {'1': {'away': 'right_to_left', 'home': 'left_to_right'},
                                    '2': {'away': 'left_to_right', 'home': 'right_to_left'}}


# ------------------------------------------------------------------- pages ---
def nav_links(page: str):
    nav = re.search(r'<nav[^>]*>(.*?)</nav>', page, re.S).group(1)
    return re.findall(r'href="([^"]+)"', nav)


def test_match_center_page_and_simplified_navigation(client):
    page = client.get('/matches').text
    assert nav_links(page) == ['/matches', '/replay', '/rton-case']
    assert client.get('/studio').text == page
    for hidden in ('/warroom', '/coach', '/analytics', '/admin', '/structure'):
        assert f'href="{hidden}"' not in page
    assert 'Not validated for live use' in page
    assert 'href="/research/status"' in page and 'href="/research/p3b-review"' in page
    assert re.findall(r'<script src="([^"]+)"', page) == [
        '/static/skillcorner_replay_core.js', '/p4/ui/option_overlay.js', '/p4/ui/match_center.js']


def test_case_page_keeps_content_with_three_nav_links(client):
    page = client.get('/rton-case').text
    assert nav_links(page) == ['/matches', '/replay', '/rton-case']
    assert 'Research case' in page and 'caseRetryBtn' in page


def test_hidden_pages_stay_reachable_by_url(client):
    for url in ('/warroom', '/coach', '/analytics', '/admin', '/structure', '/landing', '/replay',
                '/matches/classic'):
        assert client.get(url).status_code == 200, url
    classic = client.get('/matches/classic').text
    assert 'href="/rton-case"' in classic and 'href="/warroom"' in classic
    r = client.get('/', follow_redirects=False)
    assert r.status_code == 307 and r.headers['location'] == '/matches'


def test_research_documents_are_served_read_only(client):
    for name, needle in (('status', 'Research status'), ('p3b-review', 'SUPPORTED-WEAKER'),
                         ('p3b-experiment', 'P3b experiment'), ('p4-product', 'Match Center')):
        r = client.get(f'/research/{name}')
        assert r.status_code == 200 and needle in r.text
        assert 'Read-only repository document' in r.text
        assert client.post(f'/research/{name}').status_code == 405
    status = client.get('/research/status').text
    assert 'href="/research/p3b-review"' in status            # repository links rewritten in place
    assert 'href="/research/p4-product"' in status
    assert '<script' not in re.sub(r'<head>.*?</head>', '', status, flags=re.S)


def test_markdown_rendering_escapes_html_and_drops_unknown_links():
    from v3.rton.empirical.product_readiness_064.workstation import render_markdown
    html = render_markdown('<script>x</script> [a](results/p3b_review.md) [b](v3/x.py) [c](https://e.org)')
    assert '<script>' not in html
    assert '<a href="/research/p3b-review">a</a>' in html
    assert '<a>b</a>' in html
    assert 'rel="noopener noreferrer"' in html


def test_ui_assets_are_served(client):
    for name, kind in (('match_center.js', 'javascript'), ('option_overlay.js', 'javascript'),
                       ('match_center.css', 'css')):
        r = client.get(f'/p4/ui/{name}')
        assert r.status_code == 200 and kind in r.headers['content-type']


def test_063_and_060_factories_still_build():
    from fastapi.testclient import TestClient
    from tempo.security import rate_limiter
    from v3.rton.empirical.product_readiness_060.workstation_app import create_app as app060
    from v3.rton.empirical.product_readiness_063.workstation import create_app as app063
    rate_limiter._history.clear()
    with TestClient(app063()) as c:
        assert c.get('/matches').text.count('href="/rton-case"') == 1
        assert c.get('/api/p4/matches').status_code == 404
    with TestClient(app060()) as c:
        assert c.get('/matches').status_code == 200
        assert c.get('/rton-case').status_code == 404
