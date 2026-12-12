"""Synthetic two-provider contract & concurrency tests for V2 factual replay API (V2-001C).

Explicitly uses synthetic Metrica and IDSSE fixtures; empirical real-match verification
is executed separately against Metrica Sample Game 1 and IDSSE DFL-MAT-J03WMX.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient
import pytest

from v2.api.app import MAX_CHUNK_FRAMES, create_app
from v2.data.catalog import CatalogEntry, MatchStore
from v2.tests.test_idsse import make_synthetic_idsse_match
from v2.tests.test_metrica import fixture as make_synthetic_metrica_match


def _build_two_provider_store(
    tmp_path: Path,
    *,
    max_resident: int = 2,
    use_cache: bool = True,
) -> MatchStore:
    m_dir = make_synthetic_metrica_match(
        tmp_path / 'metrica_syn',
        home=[
            [1, 1, 0.04, 0.1, 0.2, 0.5, 0.5],
            [1, 2, 0.08, 0.2, 0.3, 'NaN', 'NaN'],
            [1, 3, 0.70, 0.3, 0.4, 0.6, 0.5],  # 0.62s gap from frame 2 -> unresolved_gap test
            [2, 4, 100.04, 0.4, 0.5, 0.7, 0.5],
        ],
        away=[
            [1, 1, 0.04, 0.8, 0.7, 0.5, 0.5],
            [1, 2, 0.08, 0.7, 0.6, 'NaN', 'NaN'],
            [1, 3, 0.70, 0.6, 0.5, 0.6, 0.5],
            [2, 4, 100.04, 0.5, 0.4, 0.7, 0.5],
        ],
        events=[
            ['Home', 'PASS', '', 1, 1, 0.04, 2, 0.08, 'Player7', '', '', '', '', ''],
            ['Away', 'SET PIECE', '', 1, 1, 0.04, 0, 0.0, 'Player7', '', '', '', '', ''],
        ],
    )
    i_dir = make_synthetic_idsse_match(tmp_path / 'idsse_syn', match_id='DFL-MAT-SYNTH1')
    entries = (
        CatalogEntry(
            match_id='metrica_syn',
            provider='metrica',
            data_dir=m_dir,
            display_name='Synthetic Metrica',
            match_date=None,
            competition='Synthetic',
            validation_status='synthetic_test_only',
            official_checksum_verified=False,
            pitch_dimensions_assumed_or_documented='assumed_105x68_m',
            capabilities={'ball_z_m': False, 'ball_in_play': False, 'attack_direction': 'unknown'},
        ),
        CatalogEntry(
            match_id='DFL-MAT-SYNTH1',
            provider='idsse',
            data_dir=i_dir,
            display_name='Synthetic IDSSE',
            match_date='2023-05-27',
            competition='Synthetic',
            validation_status='synthetic_test_only',
            official_checksum_verified=False,
            pitch_dimensions_assumed_or_documented='provider_documented_100x64_m',
            capabilities={'ball_z_m': True, 'ball_in_play': True, 'attack_direction': 'unknown'},
        ),
    )
    cache_dir = (tmp_path / 'cache') if use_cache else None
    return MatchStore(entries, max_resident=max_resident, cache_dir=cache_dir)


def test_api_catalog_metadata_capabilities_and_no_path_leakage(tmp_path):
    store = _build_two_provider_store(tmp_path)
    client = TestClient(create_app(store))

    h = client.get('/api/v2/health')
    assert h.status_code == 200
    h_json = h.json()
    assert h_json['status'] == 'ok' and h_json['catalog_count'] == 2
    assert 'tmp_path' not in h.text and str(tmp_path) not in h.text

    cat = client.get('/api/v2/matches').json()
    ids = {m['match_id']: m for m in cat['matches']}
    assert set(ids) == {'metrica_syn', 'DFL-MAT-SYNTH1'}
    assert ids['metrica_syn']['availability'] == 'not_loaded'
    assert ids['metrica_syn']['capabilities']['ball_z_m'] is False
    assert ids['DFL-MAT-SYNTH1']['capabilities']['ball_z_m'] is True

    m_meta = client.get('/api/v2/matches/metrica_syn').json()
    assert m_meta['pitch_dimensions_m'] == [105.0, 68.0]
    assert m_meta['pitch_provenance']['status'] == 'assumed'
    assert len(m_meta['periods']) == 2
    assert m_meta['periods'][1]['source_start_s'] == pytest.approx(100.04)
    assert str(tmp_path) not in client.get('/api/v2/matches/DFL-MAT-SYNTH1').text


def test_api_frames_parity_seek_chunks_and_events(tmp_path):
    store = _build_two_provider_store(tmp_path)
    client = TestClient(create_app(store))

    # Metrica missing ball -> ball.xy_m is None, ball.z_m is None, ball_in_play is None
    f1 = client.get('/api/v2/matches/metrica_syn/frames/1').json()
    assert f1['ball']['xy_m'] is None and f1['ball']['z_m'] is None
    assert f1['quality_flags']['ball_in_play'] is None
    assert all(p['on_pitch'] is None for p in f1['players'].values())

    # IDSSE frame 0 -> ball.z_m=0.5, ball_in_play=True, missing frame 2 retains players with observed=False
    if0 = client.get('/api/v2/matches/DFL-MAT-SYNTH1/frames/0').json()
    assert if0['ball']['z_m'] == pytest.approx(0.5)
    assert if0['quality_flags']['ball_in_play'] is True
    assert if0['period_elapsed_s'] == pytest.approx(0.0)
    if2 = client.get('/api/v2/matches/DFL-MAT-SYNTH1/frames/2').json()
    assert if2['ball']['xy_m'] is None and if2['quality_flags']['ball_in_play'] is False
    assert len(if2['players']) == 3

    # Chunk truncation at P1 boundary (IDSSE P1 is indices 0..5, P2 is 6..11)
    ch = client.get('/api/v2/matches/DFL-MAT-SYNTH1/frames?start=4&count=5').json()
    assert ch['requested_count'] == 5 and ch['returned_count'] == 2
    assert ch['truncated_at_period_boundary'] is True
    assert ch['next_index'] == 6 and ch['next_period'] == 2
    assert all(fr['period'] == 1 for fr in ch['frames'])
    assert ch['frames'][0] == client.get('/api/v2/matches/DFL-MAT-SYNTH1/frames/4').json()

    # Seek: source vs period_elapsed, exact vs nearest, gap & out-of-bounds
    s_ex = client.get('/api/v2/matches/metrica_syn/seek?period=2&time_s=0.0&time_mode=period_elapsed').json()
    assert s_ex['status'] == 'exact' and s_ex['index'] == 3 and s_ex['actual_source_timestamp_s'] == pytest.approx(100.04)
    s_tie = client.get('/api/v2/matches/metrica_syn/seek?period=1&time_s=0.06').json()
    assert s_tie['status'] == 'nearest_within_cadence' and s_tie['index'] == 0  # deterministic earliest tie-break
    s_gap = client.get('/api/v2/matches/metrica_syn/seek?period=1&time_s=0.38').json()
    assert s_gap['status'] == 'unresolved_gap' and s_gap['index'] is None
    s_oob = client.get('/api/v2/matches/metrica_syn/seek?period=1&time_s=50.0').json()
    assert s_oob['status'] == 'out_of_period_bounds' and s_oob['index'] is None
    s_key = client.get('/api/v2/matches/metrica_syn/seek?period=2&source_frame_id=1').json()
    assert s_key['status'] == 'missing_frame' and s_key['index'] is None  # no cross-period snap

    # Events pagination & jump gating (valid passes, Delete / unsynchronized blocked with 409)
    evs = client.get('/api/v2/matches/DFL-MAT-SYNTH1/events?limit=10').json()
    assert evs['total_match_events'] == 6
    by_id = {e['event_id']: e for e in evs['events']}
    assert by_id['E2']['jump_allowed'] is True and by_id['E2']['target_index'] == 1
    assert by_id['E4']['jump_allowed'] is False and by_id['E4']['target_index'] is None  # unsynchronized
    assert by_id['E5']['jump_allowed'] is False  # Delete unresolved even with frame anchor
    assert client.get('/api/v2/matches/DFL-MAT-SYNTH1/events/E2/jump').status_code == 200
    assert client.get('/api/v2/matches/DFL-MAT-SYNTH1/events/E4/jump').status_code == 409
    assert client.get('/api/v2/matches/DFL-MAT-SYNTH1/events/E5/jump').status_code == 409


def test_api_security_bounds_corrupt_source_and_single_flight_cache(tmp_path):
    store = _build_two_provider_store(tmp_path, max_resident=1, use_cache=True)
    client = TestClient(create_app(store))

    # Bad IDs / path traversal / negative or oversized bounds
    assert client.get('/api/v2/matches/..%2F..%2Fetc').status_code == 404
    assert client.get('/api/v2/matches/unknown_id').status_code == 404
    assert client.get('/api/v2/matches/metrica_syn/frames/-1').status_code == 400
    assert client.get('/api/v2/matches/metrica_syn/frames/999').status_code == 404
    assert client.get(f'/api/v2/matches/metrica_syn/frames?start=0&count={MAX_CHUNK_FRAMES + 1}').status_code == 422
    assert client.get('/api/v2/matches/metrica_syn/seek?period=1&time_s=nan').status_code == 422

    # Switch between 2 matches with max_resident=1 triggers eviction + disk cache reload
    assert client.get('/api/v2/matches/metrica_syn/frames/0').status_code == 200
    assert client.get('/api/v2/matches/DFL-MAT-SYNTH1/frames/0').status_code == 200
    assert store.health_snapshot()['resident_matches'] == ['DFL-MAT-SYNTH1']
    # Reload metrica from provenance-keyed npz+json disk cache
    assert client.get('/api/v2/matches/metrica_syn/frames/0').status_code == 200
    assert store._slots['metrica_syn'].cache_hit is True

    # Single-flight concurrency test: 6 parallel requests trigger only 1 loader invocation
    call_count = 0
    call_lock = threading.Lock()
    from v2.data.providers.metrica import load_match as _real_load

    def _counting_loader(entry: CatalogEntry):
        nonlocal call_count
        time.sleep(0.05)
        with call_lock:
            call_count += 1
        return _real_load(entry.data_dir, match_id=entry.match_id)

    sf_store = MatchStore(
        (store.get_entry('metrica_syn'),),
        max_resident=1,
        cache_dir=None,
        loader_override=_counting_loader,
    )
    sf_client = TestClient(create_app(sf_store))
    with ThreadPoolExecutor(max_workers=6) as ex:
        resps = list(ex.map(lambda _: sf_client.get('/api/v2/matches/metrica_syn/frames/0'), range(6)))
    assert all(r.status_code == 200 for r in resps)
    assert call_count == 1

    # Corrupt/missing source returns structured 503 error
    bad_entry = CatalogEntry(
        match_id='broken_match',
        provider='metrica',
        data_dir=tmp_path / 'does_not_exist',
        display_name='Broken',
        match_date=None,
        competition=None,
        validation_status='unverified',
        official_checksum_verified=False,
        pitch_dimensions_assumed_or_documented='assumed',
        capabilities={},
    )
    bad_client = TestClient(create_app(MatchStore((bad_entry,), cache_dir=None)))
    r_bad = bad_client.get('/api/v2/matches/broken_match')
    assert r_bad.status_code == 503 and r_bad.json()['error']['code'] == 'source_unavailable_or_invalid'
