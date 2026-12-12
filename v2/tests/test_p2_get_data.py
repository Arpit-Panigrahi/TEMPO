"""scripts/get_data.py behaviour, offline: idempotence, checksums, seeding, manual instructions."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from v2.data.sources import MATCHES, MatchSource, RawFile

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def gd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('tempo_get_data_under_test', ROOT / 'scripts' / 'get_data.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    data = tmp_path / 'data'
    data.mkdir()
    monkeypatch.setenv('TEMPO_DATA_DIR', str(data))
    monkeypatch.setattr(mod, 'CHECKSUMS_PATH', tmp_path / 'checksums.json')
    src = MatchSource('m1', 'metrica_csv', 'metrica',
                      (RawFile('metrica/a.csv', 'https://example.invalid/a.csv'),), 'test', 'lic', 'origin', 1)
    monkeypatch.setattr(mod, 'MATCHES', (src,))
    monkeypatch.setattr(mod, 'fetch_mirror_lfs_hashes', lambda: {})
    calls = []

    def fake_download(url, target):
        calls.append(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'publisher bytes')
        return hashlib.sha256(b'publisher bytes').hexdigest()
    monkeypatch.setattr(mod, 'download', fake_download)
    mod.calls = calls
    mod.data = data
    mod.tmp = tmp_path
    return mod


SHA = hashlib.sha256(b'publisher bytes').hexdigest()


def test_first_download_records_checksum_with_url_then_skips(gd, capsys):
    assert gd.main([]) == 0
    doc = json.loads(gd.CHECKSUMS_PATH.read_text(encoding='utf-8'))
    entry = doc['files']['metrica/a.csv']
    assert entry['sha256'] == SHA and entry['url'] == 'https://example.invalid/a.csv'
    assert entry['recorded_from'] == 'download' and entry['size_bytes'] == len(b'publisher bytes')
    assert gd.calls == ['https://example.invalid/a.csv']
    before = gd.CHECKSUMS_PATH.read_text(encoding='utf-8')
    assert gd.main([]) == 0  # idempotent: present with the right hash -> no download, no rewrite
    assert gd.calls == ['https://example.invalid/a.csv']
    assert gd.CHECKSUMS_PATH.read_text(encoding='utf-8') == before
    assert 'ok' in capsys.readouterr().out
    assert gd.main(['--check']) == 0


def test_mismatch_is_reported_not_overwritten(gd, capsys):
    gd.main([])
    (gd.data / 'metrica' / 'a.csv').write_bytes(b'tampered')
    assert gd.main([]) == 1
    assert 'MISMATCH' in capsys.readouterr().out
    assert (gd.data / 'metrica' / 'a.csv').read_bytes() == b'tampered'


def test_check_mode_never_downloads(gd, capsys):
    assert gd.main(['--check']) == 1
    assert gd.calls == [] and 'missing' in capsys.readouterr().out


def test_blocked_download_prints_manual_instructions(gd, monkeypatch, capsys):
    def blocked(url, target):
        raise RuntimeError('download failed: HTTP Error 403: Forbidden')
    monkeypatch.setattr(gd, 'download', blocked)
    assert gd.main([]) == 1
    out = capsys.readouterr().out
    assert 'MANUAL DOWNLOAD NEEDED for m1' in out and 'https://example.invalid/a.csv' in out
    assert str(gd.data / 'metrica/a.csv') in out or str(gd.data / 'metrica' / 'a.csv') in out
    assert '403' in out and 'get_data.py --check' in out


def test_seed_dir_links_matching_local_copy(gd, monkeypatch):
    gd.CHECKSUMS_PATH.write_text(json.dumps({'files': {'metrica/a.csv': {'sha256': SHA}}}), encoding='utf-8')
    seed = gd.tmp / 'seed'
    seed.mkdir()
    (seed / 'a.csv').write_bytes(b'publisher bytes')
    assert gd.main(['--seed-dir', str(seed)]) == 0
    assert gd.calls == [] and (gd.data / 'metrica' / 'a.csv').read_bytes() == b'publisher bytes'


def test_registry_lists_ten_matches_with_three_files_each():
    assert len(MATCHES) == 10 and len({m.match_id for m in MATCHES}) == 10
    assert all(len(m.files) == 3 for m in MATCHES)
    assert sum(m.provider == 'idsse' for m in MATCHES) == 7
    assert all(f.url.startswith('https://') for m in MATCHES for f in m.files)


def test_checked_in_checksums_cover_registry_when_present():
    path = ROOT / 'data' / 'checksums.json'
    if not path.is_file():
        pytest.skip('data/checksums.json not generated yet')
    files = json.loads(path.read_text(encoding='utf-8'))['files']
    for rel, entry in files.items():
        assert len(entry['sha256']) == 64 and entry['url'].startswith('https://')
        if entry.get('publisher_sha256'):
            assert entry['publisher_sha256'] == entry['sha256']
    known = {f.relpath for m in MATCHES for f in m.files}
    assert set(files) <= known
