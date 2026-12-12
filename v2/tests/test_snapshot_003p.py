"""Synthetic snapshot race regressions; no production sources are modified."""
from fastapi.testclient import TestClient
from v2.api.app import create_app
from v2.tests.test_api_v2 import _build_two_provider_store


def test_metadata_reload_is_coherent(tmp_path, monkeypatch):
    store = _build_two_provider_store(tmp_path, use_cache=False)
    client = TestClient(create_app(store))
    old = client.get('/api/v2/matches/metrica_syn').json()
    original = store.get_entry
    fired = []
    def reload_during_serialization(mid):
        if not fired:
            fired.append(True)
            path = original(mid).data_dir / 'Sample_Game_1_RawTrackingData_Home_Team.csv'
            text = path.read_text()
            path.write_text(text.replace('7', '99', 1))
            store.reload_match(mid)
        return original(mid)
    monkeypatch.setattr(store, 'get_entry', reload_during_serialization)
    mixed = client.get('/api/v2/matches/metrica_syn').json()
    fresh = client.get('/api/v2/matches/metrica_syn').json()
    assert old['snapshot_id'] != fresh['snapshot_id']
    assert mixed['snapshot_id'] == old['snapshot_id']
    assert mixed['roster'] == old['roster']
    for suffix in ['', '/frames/0', '/frames', '/seek?period=1&source_frame_id=1', '/events', '/events/row:1/jump']:
        sep = '&' if '?' in suffix else '?'
        response = client.get('/api/v2/matches/metrica_syn' + suffix + sep + 'snapshot_id=' + old['snapshot_id'])
        assert response.status_code == 409

def test_source_removal_and_captured_lifetime(tmp_path):
    # Rename/delete is forbidden in this task; simulate missing source via loader failure.
    from dataclasses import replace
    import pytest
    from v2.data.catalog import MatchStore, SnapshotConflict
    store = _build_two_provider_store(tmp_path, use_cache=False)
    first = store.capture('metrica_syn')
    old_info = first.info()
    def missing(_):
        raise FileNotFoundError('isolated unavailable source')
    store._loader_override = missing
    with pytest.raises(FileNotFoundError):
        store.reload_match('metrica_syn')
    assert first.info() == old_info
    assert first.match.players[0].jersey_number == '7'


def test_old_metadata_pin_new_frame_conflict_and_index_rebuild(tmp_path):
    store = _build_two_provider_store(tmp_path, use_cache=False)
    client = TestClient(create_app(store))
    old = client.get('/api/v2/matches/metrica_syn').json()
    path = store.get_entry('metrica_syn').data_dir / 'Sample_Game_1_RawTrackingData_Home_Team.csv'
    path.write_text(path.read_text().replace('7', '99', 1))
    store.reload_match('metrica_syn')
    stale = client.get('/api/v2/matches/metrica_syn/frames/0', params={'snapshot_id': old['snapshot_id']})
    assert stale.status_code == 409
    new = client.get('/api/v2/matches/metrica_syn').json()
    frame = client.get('/api/v2/matches/metrica_syn/frames/0', params={'snapshot_id': new['snapshot_id']}).json()
    assert frame['snapshot_id'] == new['snapshot_id'] != old['snapshot_id']
    assert new['roster'][0]['shirt_number'] == '99'
