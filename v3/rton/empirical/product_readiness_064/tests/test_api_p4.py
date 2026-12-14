"""064 Match Center API: moments, risk, after-the-fact, frames, errors, directions."""
import base64
import json

import numpy as np
import pytest

from v3.rton.empirical.product_readiness_064.risk import RiskModel

from .conftest import DEV, DIRECTIONS, EMPTY, EVAL, UNBUILT

OUTCOME_KEYS = {'after', 'outcome', 'turnover_3s', 'turnover_reason', 'loss_after_tstar_s', 'receiver',
                'end_xy', 'completion', 'receiver_label_at_tstar'}


def keys_deep(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys_deep(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys_deep(v)


def test_catalog_lists_every_match(client):
    items = {m['id']: m for m in client.get('/api/p4/matches').json()['matches']}
    assert list(items) == [DEV, EVAL, UNBUILT, EMPTY]
    assert items[EVAL]['n_moments'] == 4 and items[EVAL]['role'] == 'evaluation'
    assert items[DEV]['role'] == 'development'
    assert items[EMPTY]['n_moments'] == 0 and items[EMPTY]['available']
    assert items[UNBUILT] == {'id': UNBUILT, 'label': UNBUILT, 'available': False, 'n_moments': 0}


def test_moments_carry_what_tempo_saw_and_nothing_after(client):
    d = client.get(f'/api/p4/matches/{EVAL}/moments').json()
    assert not OUTCOME_KEYS & set(keys_deep(d))
    m0 = d['moments'][0]
    assert m0['labels'] == {'1': 'robust', '2': 'fragile'}
    assert m0['counts'] == {'robust': 1, 'fragile': 1, 'closed': 0, 'unassessed': 0}
    assert d['moments'][2]['counts'] == {'robust': 0, 'fragile': 0, 'closed': 1, 'unassessed': 1}
    assert [m['n'] for m in d['moments']] == [0, 1, 2, 3]
    assert d['match']['ball_col'] == 5 and len(d['match']['players']) == 5


def test_snapshot_is_the_exact_tstar_row(client, data_dirs):
    tracking, _ = data_dirs
    z = np.load(tracking / f'{EVAL}_tracking.npz')
    d = client.get(f'/api/p4/matches/{EVAL}/moments').json()
    m1 = d['moments'][1]                    # t* row 30: player 4 untracked then
    assert [c for c, _, _ in m1['snap']] == [0, 1, 2, 3, 5]
    for c, x, y in m1['snap']:
        assert (x, y) == tuple(int(v) for v in np.round(z['xy'][30, c] * 10))


def test_risk_for_each_match_comes_from_a_model_trained_without_it(client, store):
    spec = RiskModel.load().spec
    for match_id, kind, n_train in ((EVAL, 'held_out', 8), (DEV, 'development', 9)):
        d = client.get(f'/api/p4/matches/{match_id}/moments').json()
        rm = d['risk_model']
        assert rm['kind'] == kind and rm['excludes'] == match_id
        assert match_id not in rm['trained_on'] and len(rm['trained_on']) == n_train
        fold = spec['folds'][match_id] if kind == 'held_out' else spec['development']
        assert rm['trained_on'] == fold['trained_on']
        assert rm['base_rate'] == round(fold['base_rate'], 4)   # training-only rate, not a pooled one
        raw = store.raw(match_id)['moments']
        X = np.array([[m['features'][f] for f in spec['features']] for m in raw])
        z = (X - np.array(fold['mean'])) / np.array(fold['scale'])
        expect = 1 / (1 + np.exp(-(z @ np.array(fold['coef']) + fold['intercept'])))
        assert [m['risk'] for m in d['moments']] == [round(float(p), 4) for p in expect]
        # Every other fold would give a different number: the right fold was used.
        for other, f in spec['folds'].items():
            if other != match_id and kind == 'held_out':
                z2 = (X - np.array(f['mean'])) / np.array(f['scale'])
                p2 = 1 / (1 + np.exp(-(z2 @ np.array(f['coef']) + f['intercept'])))
                assert not np.allclose(p2, expect, atol=1e-6)


def test_after_panel_payload(client):
    a = client.get(f'/api/p4/matches/{EVAL}/moments/0/after').json()
    assert a == {'n': 0, 'receiver': 1, 'receiver_shirt': '7', 'receiver_label_at_tstar': 'robust',
                 'outcome': 'complete', 'end_xy': [30.0, 20.0], 'turnover_3s': 0,
                 'turnover_reason': 'no_loss_within_horizon', 'loss_after_tstar_s': 9.5}
    b = client.get(f'/api/p4/matches/{EVAL}/moments/1/after').json()
    assert b['receiver'] is None and b['receiver_shirt'] is None and b['turnover_3s'] == 1


@pytest.mark.parametrize('url', [
    '/api/p4/matches/NOT-A-MATCH/moments',
    '/api/p4/matches/metrica_game_9/moments',
    '/api/p4/matches/NOT-A-MATCH/moments/0/after',
    '/api/p4/matches/NOT-A-MATCH/frames?period=1&chunk=0',
    f'/api/p4/matches/{EVAL}/moments/4/after',
    f'/api/p4/matches/{EVAL}/moments/-1/after',
    f'/api/p4/matches/{EVAL}/frames?period=3&chunk=0',
    f'/api/p4/matches/{EVAL}/frames?period=1&chunk=9',
    '/p4/ui/risk.py',
    '/p4/ui/research.html',
    '/research/secrets',
])
def test_unknown_things_are_404(client, url):
    r = client.get(url)
    assert r.status_code == 404, (url, r.status_code)


def test_invalid_query_is_rejected(client):
    assert client.get(f'/api/p4/matches/{EVAL}/frames?period=1').status_code == 422
    assert client.get(f'/api/p4/matches/{EVAL}/frames?period=1&chunk=-1').status_code == 422
    assert client.get(f'/api/p4/matches/{EVAL}/frames?period=x&chunk=0').status_code == 422


def test_unbuilt_match_is_503_with_a_fix(client):
    for url in (f'/api/p4/matches/{UNBUILT}/moments', f'/api/p4/matches/{UNBUILT}/moments/0/after',
                f'/api/p4/matches/{UNBUILT}/frames?period=1&chunk=0'):
        r = client.get(url)
        assert r.status_code == 503 and 'build_moments' in r.json()['detail']


def test_match_with_no_moments(client):
    d = client.get(f'/api/p4/matches/{EMPTY}/moments').json()
    assert d['moments'] == [] and d['risk_model']['excludes'] == EMPTY
    f = client.get(f'/api/p4/matches/{EMPTY}/frames?period=2&chunk=0').json()
    assert f['n'] > 0
    assert client.get(f'/api/p4/matches/{EMPTY}/moments/0/after').status_code == 404


def test_both_attacking_directions(client):
    d = client.get(f'/api/p4/matches/{EVAL}/moments').json()
    dirs = d['match']['directions']
    assert dirs == DIRECTIONS
    for team in ('home', 'away'):
        assert dirs['1'][team] != dirs['2'][team]          # teams switch ends at half time
    assert dirs['1']['home'] != dirs['1']['away']
    seen = set()
    for m in d['moments']:
        assert m['direction'] == dirs[str(m['period'])][m['team']]
        seen.add((m['period'], m['direction']))
    assert seen == {(1, 'left_to_right'), (1, 'right_to_left'), (2, 'left_to_right'), (2, 'right_to_left')}


def test_frames_chunk(client):
    f = client.get(f'/api/p4/matches/{EVAL}/frames?period=1&chunk=0').json()
    assert f['cols'] == 6 and f['chunk_s'] == 20.0
    raw = base64.b64decode(f['xy_b64'])
    assert f['n'] == 250 and len(f['clock']) == 250 and len(raw) == 250 * 6 * 2 * 2
    assert f['clock'][0] == 0.0 and abs(f['clock'][1] - 0.08) < 1e-9 and f['clock'][-1] < 20
    xy = np.frombuffer(raw, dtype='<i2').reshape(250, 6, 2)
    assert (xy[:25, 4] == f['missing']).all() and (xy[25:, 4] != f['missing']).all()
    g = client.get(f'/api/p4/matches/{EVAL}/frames?period=2&chunk=2').json()
    assert g['clock'][0] >= 40 and g['clock'][-1] < 45 and g['period'] == 2


def test_responses_are_not_cached_by_the_browser(client):
    r = client.get(f'/api/p4/matches/{EVAL}/moments')
    assert 'no-store' in r.headers['cache-control'] and r.headers['content-type'].startswith('application/json')
