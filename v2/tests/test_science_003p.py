"""Clearly synthetic API checks against frozen scientific implementations."""
import json
from fastapi.testclient import TestClient
from v2.api.app import create_app
from v2.tests.test_api_v2 import _build_two_provider_store
from v2.features.structure import compute_frame_descriptive_features
from v2.features.relations import build_frame_relational_graph


def test_layers_exact_key_and_parity(tmp_path):
    store = _build_two_provider_store(tmp_path, use_cache=False)
    client = TestClient(create_app(store))
    meta = client.get('/api/v2/matches/metrica_syn').json()
    base = '/api/v2/matches/metrica_syn/science/'
    params = {'snapshot_id': meta['snapshot_id'], 'frame_index': 0}
    for layer in ['shape', 'relations', 'space', 'passing', 'changes', 'forecast', 'candidates', 'benchmark']:
        r = client.get(base + layer, params=params)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data['snapshot_id'] == meta['snapshot_id']
        assert data['source_frame_id'] == 1
        assert data['canonical_index'] == 0
        json.dumps(data, allow_nan=False)
    shape = client.get(base + 'shape', params=params).json()['data']
    assert shape['features'] == compute_frame_descriptive_features(store.get_match('metrica_syn'), 0).to_dict()
    graph = client.get(base + 'relations', params=params).json()['data']
    assert graph['edges'] == json.loads(json.dumps(build_frame_relational_graph(store.get_match('metrica_syn'), 0)['edges']))
    assert client.get(base + 'shape', params={**params, 'snapshot_id': 'stale'}).status_code == 409
    assert client.get(base + 'shape', params={**params, 'frame_index': -1}).status_code == 422
    assert client.get(base + 'bogus', params=params).status_code == 422
    assert client.get(base + 'forecast', params={**params, 'horizon_s': 99}).status_code == 422
    assert client.get(base + 'shape', params={**params, 'path': 'secret'}).status_code == 422

def test_reach_passing_hand_oracle_and_quality(tmp_path):
    import numpy as np
    from v2.tests.test_research_002d import _make_reach_match, _scalar_oracle_bounds
    from v2.data.catalog import MatchStore
    from v2.api.science import MAX_ENTRIES, MAX_BYTES
    from v2.features.reachability import evaluate_frame_reachability_passing
    template = _build_two_provider_store(tmp_path, use_cache=False)
    def call(m, layer, **params):
        from dataclasses import replace
        entry = replace(template.get_entry('metrica_syn'), match_id=m.match_id)
        store = MatchStore((entry,), cache_dir=None, loader_override=lambda _: m)
        app = create_app(store)
        client = TestClient(app)
        pin = store.capture(m.match_id).snapshot_id
        r = client.get(f'/api/v2/matches/{m.match_id}/science/{layer}', params={'snapshot_id': pin, 'frame_index': 0, **params})
        assert r.status_code == 200, r.text
        return r.json()
    args = (np.array([[20., 20.]]), np.zeros((1, 2)), np.array([[40., 20.]]), np.zeros((1, 2)), np.array([10., 20.]))
    m = _make_reach_match(*args)
    space = call(m, 'space')
    assert space['available']
    grid = space['data']
    for k, point in enumerate(grid['grid_points_xy_m']):
        hl, hu = _scalar_oracle_bounds((20, 20), (0, 0), point, .3, 3, 7)
        al, au = _scalar_oracle_bounds((40, 20), (0, 0), point, .3, 3, 7)
        assert abs(grid['margin_lower_s'][k] - (al - hu)) < 1e-9
        assert abs(grid['margin_upper_s'][k] - (au - hl)) < 1e-9
    passing = call(m, 'passing', player_id='syn:h:0', team_id='home')
    ref = evaluate_frame_reachability_passing(m, 0)
    assert passing['data']['candidates'] == [c for c in ref['candidates'] if c['receiver_player_id'] == 'syn:h:0']
    for kwargs, reason in [({'ball_in_play': 0}, 'excluded_inactive_ball'), ({'ball_z_m': 2.}, 'excluded_airborne_ball')]:
        result = call(_make_reach_match(*args, **kwargs), 'passing')
        assert not result['available'] and result['reason'] == reason
    missing = call(_make_reach_match(*args[:-1], None), 'passing')
    assert not missing['available'] and missing['reason'] == 'excluded_ball_missing'
    anomaly_args = (args[0], np.array([[37.273, 0.]]), *args[2:])
    assert call(_make_reach_match(*anomaly_args), 'space')['reason'] == 'gross_velocity_anomaly'
    assert call(_make_reach_match(*args, home_v_valid=np.array([False])), 'space')['reason'] == 'observed_cohort_velocity_incomplete'
    unknown = call(_make_reach_match(*args, ball_in_play=-1), 'passing')
    assert 'unknown' in unknown['data']['context_flag']


def test_cache_bounded_and_snapshot_no_source_access(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import v2.api.science as science
    import v2.data.catalog as catalog
    store = _build_two_provider_store(tmp_path, use_cache=False)
    app = create_app(store)
    client = TestClient(app)
    pin = store.capture('metrica_syn').snapshot_id
    monkeypatch.setattr(catalog, 'compute_source_fingerprint', lambda _: (_ for _ in ()).throw(AssertionError('per-frame hash')))
    monkeypatch.setattr(science, 'MAX_ENTRIES', 2)
    url = '/api/v2/matches/metrica_syn/science/'
    params = {'snapshot_id': pin, 'frame_index': 0}
    for layer in ['shape', 'relations', 'space', 'passing']:
        assert client.get(url + layer, params=params).status_code == 200
    assert len(app.state.science_cache) <= 2
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(lambda _: client.get(url + 'shape', params=params).status_code, range(12)))
    assert all(s in (200, 503) for s in statuses)
    assert client.get(url + 'shape', params=params).status_code == 200

def test_forecast_horizons_and_temporal_parity(tmp_path):
    import numpy as np
    from dataclasses import replace
    from v2.tests.test_research_002h import _make_forecast_match
    from v2.tests.test_research_002f import _make_temporal_match
    from v2.features.temporal import compute_frame_temporal_dynamics
    from v2.data.catalog import MatchStore
    template = _build_two_provider_store(tmp_path, use_cache=False)
    def setup(m):
        entry = replace(template.get_entry('metrica_syn'), match_id=m.match_id)
        store = MatchStore((entry,), cache_dir=None, loader_override=lambda _: m)
        return TestClient(create_app(store)), store.capture(m.match_id).snapshot_id
    m = _make_forecast_match()
    client, pin = setup(m)
    for h in (.4, 1., 2.):
        r = client.get(f'/api/v2/matches/{m.match_id}/science/forecast', params={'snapshot_id':pin,'frame_index':20,'player_id':'h0','horizon_s':h})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d['available']
        assert np.allclose(d['data']['predicted_xy_m'][-1], m.xy[20,0] + m.velocity[20,0]*h)
        assert not d['future_information_used']
    m = _make_temporal_match(linear_expand=True)
    client,pin=setup(m)
    r=client.get(f'/api/v2/matches/{m.match_id}/science/changes',params={'snapshot_id':pin,'frame_index':140})
    assert r.status_code == 200 and r.json()['available']
    assert r.json()['data'] == json.loads(json.dumps(compute_frame_temporal_dynamics(m,140)))
    altered = _make_temporal_match(linear_expand=True,scramble_after=140)
    c2,p2=setup(altered)
    assert c2.get(f'/api/v2/matches/{m.match_id}/science/changes',params={'snapshot_id':p2,'frame_index':140}).json()['data']==r.json()['data']
