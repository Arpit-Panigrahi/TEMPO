"""scripts/get_data.py behaviour: staging + verify-before-promote, validated resume against a
local HTTP server, write boundary, read-only --check, idempotence and manual instructions."""
from __future__ import annotations

import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import threading

import pytest

from v2.data import sources as S
from v2.data.sources import MATCHES, MatchSource, RawFile

ROOT = Path(__file__).resolve().parents[2]
BLOB = bytes(range(256)) * 4096  # 1 MiB
BLOB_SHA = hashlib.sha256(BLOB).hexdigest()


def _load_script():
    spec = importlib.util.spec_from_file_location('tempo_get_data_under_test', ROOT / 'scripts' / 'get_data.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---- a local HTTP server that speaks Range / If-Range ----------------------------------------

class _Handler(http.server.BaseHTTPRequestHandler):
    server_version = 'test'

    def log_message(self, *args):  # keep pytest output quiet
        pass

    def do_GET(self):
        cfg = self.server.cfg
        cfg['requests'].append(dict(self.headers))
        rng, if_range = self.headers.get('Range'), self.headers.get('If-Range')
        if rng and (if_range is None or if_range == cfg['etag']):
            start = int(rng.split('=')[1].split('-')[0])
            if cfg.get('bad_range_once'):
                cfg['bad_range_once'] = False
                start_claim = start + 7  # lie about where the bytes start
            else:
                start_claim = start
            body = BLOB[start_claim:]
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start_claim}-{len(BLOB) - 1}/{cfg.get("total", len(BLOB))}')
        else:
            body = BLOB
            self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('ETag', cfg['etag'])
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def server():
    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    httpd.cfg = {'etag': '"v1"', 'requests': []}
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield httpd, f'http://127.0.0.1:{httpd.server_address[1]}/blob'
    httpd.shutdown()
    httpd.server_close()


def _stage(path: Path, n: int, url: str, etag='"v1"', total=len(BLOB), meta=True):
    path.write_bytes(BLOB[:n])
    if meta:
        path.with_name(path.name + '.meta').write_text(
            json.dumps({'url': url, 'total': total, 'etag': etag, 'last_modified': None}), encoding='utf-8')


def test_fresh_download_streams_to_staging_only(server, tmp_path):
    gd = _load_script()
    httpd, url = server
    staging = tmp_path / 'f.xml.part'
    assert gd.download(url, staging) == BLOB_SHA
    assert staging.read_bytes() == BLOB
    assert not (tmp_path / 'f.xml').exists() and not staging.with_name('f.xml.part.meta').exists()
    assert 'Range' not in httpd.cfg['requests'][0]


def test_resume_sends_if_range_and_validates_content_range(server, tmp_path):
    gd = _load_script()
    httpd, url = server
    staging = tmp_path / 'f.part'
    _stage(staging, 300_000, url)
    assert gd.download(url, staging) == BLOB_SHA
    req = httpd.cfg['requests'][0]
    assert req['Range'] == 'bytes=300000-' and req['If-Range'] == '"v1"'
    assert len(httpd.cfg['requests']) == 1  # resumed, not restarted


def test_changed_object_restarts_from_zero(server, tmp_path):
    gd = _load_script()
    httpd, url = server
    httpd.cfg['etag'] = '"v2"'  # If-Range mismatch -> server sends the whole new object (200)
    staging = tmp_path / 'f.part'
    staging.write_bytes(b'x' * 300_000)  # stale bytes of the old object
    staging.with_name('f.part.meta').write_text(
        json.dumps({'url': url, 'total': len(BLOB), 'etag': '"v1"', 'last_modified': None}), encoding='utf-8')
    assert gd.download(url, staging) == BLOB_SHA and staging.read_bytes() == BLOB


def test_content_range_mismatch_restarts(server, tmp_path):
    gd = _load_script()
    httpd, url = server
    httpd.cfg['bad_range_once'] = True
    staging = tmp_path / 'f.part'
    _stage(staging, 300_000, url)
    assert gd.download(url, staging) == BLOB_SHA and staging.read_bytes() == BLOB
    assert 'Range' in httpd.cfg['requests'][0] and 'Range' not in httpd.cfg['requests'][1]


def test_total_mismatch_restarts(server, tmp_path):
    gd = _load_script()
    httpd, url = server
    staging = tmp_path / 'f.part'
    _stage(staging, 300_000, url, total=len(BLOB) + 5)  # recorded total differs from server's
    assert gd.download(url, staging) == BLOB_SHA
    assert 'Range' not in httpd.cfg['requests'][-1]


def test_staging_without_validator_is_never_resumed(server, tmp_path):
    gd = _load_script()
    httpd, url = server
    staging = tmp_path / 'f.part'
    staging.write_bytes(b'junk' * 1000)  # legacy partial file, no .meta
    assert gd.download(url, staging) == BLOB_SHA
    assert all('Range' not in r for r in httpd.cfg['requests'])


# ---- process(): verify before promote, checksums, --check, seeding ------------------------------

@pytest.fixture()
def gd(tmp_path, monkeypatch):
    mod = _load_script()
    data = tmp_path / 'data'
    data.mkdir()
    monkeypatch.setenv('TEMPO_DATA_DIR', str(data))
    monkeypatch.setattr(mod, 'CHECKSUMS_PATH', tmp_path / 'checksums.json')
    src = MatchSource('m1', 'metrica_csv', 'metrica',
                      (RawFile('metrica/a.csv', 'https://example.invalid/a.csv'),), 'test', 'lic', 'origin', 1)
    monkeypatch.setattr(mod, 'MATCHES', (src,))
    monkeypatch.setattr(mod, 'fetch_mirror_lfs_hashes', lambda: {})
    calls = []

    def fake_download(url, staging, base=None):
        calls.append((url, staging.name))
        assert not (staging.parent / 'a.csv').exists() or staging.name.endswith('.verify')
        staging.parent.mkdir(parents=True, exist_ok=True)
        staging.write_bytes(mod.payload)
        return hashlib.sha256(mod.payload).hexdigest()
    monkeypatch.setattr(mod, 'download', fake_download)
    mod.payload = b'publisher bytes'
    mod.calls, mod.data, mod.tmp = calls, data, tmp_path
    return mod


SHA = hashlib.sha256(b'publisher bytes').hexdigest()


def test_first_download_records_checksum_then_is_idempotent(gd, capsys):
    assert gd.main([]) == 0
    entry = json.loads(gd.CHECKSUMS_PATH.read_text(encoding='utf-8'))['files']['metrica/a.csv']
    assert entry['sha256'] == SHA and entry['url'] == 'https://example.invalid/a.csv'
    assert entry['recorded_from'] == 'download'
    assert gd.calls == [('https://example.invalid/a.csv', 'a.csv.part')]
    before = gd.CHECKSUMS_PATH.read_text(encoding='utf-8')
    assert gd.main([]) == 0
    assert len(gd.calls) == 1 and gd.CHECKSUMS_PATH.read_text(encoding='utf-8') == before
    assert gd.main(['--check']) == 0
    assert 'ok' in capsys.readouterr().out


def test_digest_mismatch_is_never_promoted(gd, capsys):
    gd.CHECKSUMS_PATH.write_text(json.dumps({'files': {'metrica/a.csv': {'sha256': 'f' * 64}}}), encoding='utf-8')
    assert gd.main([]) == 1
    assert not (gd.data / 'metrica' / 'a.csv').exists()
    assert (gd.data / 'metrica' / 'a.csv.bad').read_bytes() == b'publisher bytes'
    assert 'MISMATCH after download' in capsys.readouterr().out


def test_local_mismatch_is_reported_not_overwritten(gd, capsys):
    gd.main([])
    (gd.data / 'metrica' / 'a.csv').write_bytes(b'tampered')
    assert gd.main([]) == 1
    assert 'MISMATCH' in capsys.readouterr().out
    assert (gd.data / 'metrica' / 'a.csv').read_bytes() == b'tampered'


def test_check_mode_never_downloads_seeds_creates_or_records(gd, capsys):
    gd.CHECKSUMS_PATH.write_text(json.dumps({'files': {'metrica/a.csv': {'sha256': SHA}}}), encoding='utf-8')
    before = gd.CHECKSUMS_PATH.read_text(encoding='utf-8')
    seed = gd.tmp / 'seed'
    seed.mkdir()
    (seed / 'a.csv').write_bytes(b'publisher bytes')
    assert gd.main(['--check', '--seed-dir', str(seed)]) == 1
    assert gd.calls == [] and 'missing' in capsys.readouterr().out
    assert list(gd.data.iterdir()) == []  # not even the metrica/ directory
    assert gd.CHECKSUMS_PATH.read_text(encoding='utf-8') == before


def test_seed_dir_verifies_then_links(gd):
    gd.CHECKSUMS_PATH.write_text(json.dumps({'files': {'metrica/a.csv': {'sha256': SHA}}}), encoding='utf-8')
    seed = gd.tmp / 'seed'
    seed.mkdir()
    (seed / 'a.csv').write_bytes(b'wrong bytes')
    other = gd.tmp / 'seed2'
    other.mkdir()
    (other / 'a.csv').write_bytes(b'publisher bytes')
    assert gd.main(['--seed-dir', str(seed), '--seed-dir', str(other)]) == 0
    assert gd.calls == [] and (gd.data / 'metrica' / 'a.csv').read_bytes() == b'publisher bytes'
    assert not (gd.data / 'metrica' / 'a.csv.seed').exists()


def test_blocked_download_prints_manual_instructions(gd, monkeypatch, capsys):
    def blocked(url, staging, base=None):
        raise RuntimeError('download failed: HTTP Error 403: Forbidden')
    monkeypatch.setattr(gd, 'download', blocked)
    assert gd.main([]) == 1
    out = capsys.readouterr().out
    assert 'MANUAL DOWNLOAD NEEDED for m1' in out and 'https://example.invalid/a.csv' in out
    assert '403' in out and 'get_data.py --check' in out


def test_bad_match_id_is_a_usage_error(gd):
    with pytest.raises(SystemExit) as e:
        gd.main(['--match', 'nope'])
    assert e.value.code == 2


# ---- write boundary ---------------------------------------------------------------------------

def _link_dir(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
        return True
    except (ImportError, OSError):
        return False


def test_safe_target_refuses_links_out_of_the_data_dir(tmp_path):
    base, outside = tmp_path / 'data', tmp_path / 'elsewhere'
    base.mkdir()
    outside.mkdir()
    assert S.safe_target(base, 'idsse/x.xml') == base / 'idsse' / 'x.xml'
    with pytest.raises(S.DataBoundaryError):
        S.safe_target(base, '../escape.xml')
    with pytest.raises(S.DataBoundaryError):
        S.safe_target(base, str(outside / 'abs.xml'))
    if not _link_dir(base / 'metrica', outside):
        pytest.skip('cannot create a symlink or junction here')
    with pytest.raises(S.DataBoundaryError):
        S.safe_target(base, 'metrica/a.csv')


def test_data_dir_inside_repo_is_refused_unless_gitignored_data(monkeypatch):
    monkeypatch.setenv('TEMPO_DATA_DIR', str(ROOT / 'v2'))
    with pytest.raises(S.DataBoundaryError):
        S.data_dir()
    assert _load_script().main(['--check']) == 2
    monkeypatch.setenv('TEMPO_DATA_DIR', str(ROOT / 'data'))
    assert S.data_dir() == ROOT / 'data'


# ---- input verification used by the CLI before parsing --------------------------------------------

def test_verify_inputs_requires_recorded_matching_hash(tmp_path):
    src = MatchSource('m1', 'metrica_csv', 'metrica', (RawFile('metrica/a.csv', 'https://x/a'),), 't', 'l', 'o', 1)
    (tmp_path / 'metrica').mkdir()
    (tmp_path / 'metrica' / 'a.csv').write_bytes(b'publisher bytes')
    with pytest.raises(S.UnverifiedInputError, match='no checksum'):
        S.verify_inputs(src, tmp_path, {})
    with pytest.raises(S.UnverifiedInputError, match='does not match'):
        S.verify_inputs(src, tmp_path, {'metrica/a.csv': {'sha256': '0' * 64}})
    S.verify_inputs(src, tmp_path, {'metrica/a.csv': {'sha256': SHA}})


def test_cli_refuses_unverified_input_before_parsing(tmp_path, monkeypatch):
    from v2.data import matches as M
    src = MatchSource('m1', 'metrica_csv', 'metrica', (RawFile('metrica/a.csv', 'https://x/a'),), 't', 'l', 'o', 1)
    (tmp_path / 'metrica').mkdir()
    (tmp_path / 'metrica' / 'a.csv').write_bytes(b'not a csv the parser could read')
    monkeypatch.setattr(S, 'load_checksums', lambda path=None: {})
    with pytest.raises(S.UnverifiedInputError):
        M.load(src, tmp_path)


def test_cli_bad_match_id_is_a_usage_error():
    from v2.data import matches as M
    with pytest.raises(SystemExit) as e:
        M.main(['summary', '--match', 'nope'])
    assert e.value.code == 2


# ---- registry and checked-in checksums ------------------------------------------------------------

def test_registry_lists_ten_matches_with_three_files_each():
    assert len(MATCHES) == 10 and len({m.match_id for m in MATCHES}) == 10
    assert all(len(m.files) == 3 for m in MATCHES)
    assert sum(m.provider == 'idsse' for m in MATCHES) == 7
    assert all(f.url.startswith('https://') for m in MATCHES for f in m.files)


def test_checked_in_checksums_cover_every_registered_file():
    files = json.loads((ROOT / 'data' / 'checksums.json').read_text(encoding='utf-8'))['files']
    known = {f.relpath for m in MATCHES for f in m.files}
    assert set(files) == known
    for rel, entry in files.items():
        assert len(entry['sha256']) == 64 and entry['url'].startswith('https://')
        if entry.get('publisher_sha256'):
            assert entry['publisher_sha256'] == entry['sha256']


# ---- hardening: linked auxiliary paths, per-destination lock, sidecar ordering -------------------

@pytest.mark.parametrize('suffix', ['.part', '.part.meta', '.seed', '.bad', '.lock'])
def test_linked_auxiliary_path_is_refused(gd, capsys, suffix):
    outside = gd.tmp / 'outside'
    outside.mkdir()
    (gd.data / 'metrica').mkdir()
    if not _link_dir(gd.data / 'metrica' / f'a.csv{suffix}', outside):
        pytest.skip('cannot create a symlink or junction here')
    assert gd.main([]) == 1
    assert 'REFUSED' in capsys.readouterr().out
    assert gd.calls == [] and list(outside.iterdir()) == []
    assert not (gd.data / 'metrica' / 'a.csv').exists()


def test_exclusive_create_and_atomic_write_refuse_links(tmp_path):
    gd = _load_script()
    outside = tmp_path / 'outside'
    outside.mkdir()
    if not _link_dir(tmp_path / 'x.part', outside) or not _link_dir(tmp_path / 'c.json.tmp', outside):
        pytest.skip('cannot create a symlink or junction here')
    with pytest.raises(S.DataBoundaryError):
        gd._open_new(tmp_path / 'x.part', tmp_path)
    with pytest.raises(S.DataBoundaryError):
        gd._write_atomic(tmp_path / 'c.json', '{}', tmp_path)  # the manifest temp file is linked
    assert list(outside.iterdir()) == [] and not (tmp_path / 'c.json').exists()
    (tmp_path / 'y.part').write_bytes(b'old')
    with pytest.raises(FileExistsError):
        gd._open_new(tmp_path / 'y.part', tmp_path)  # never truncates or reuses an existing file


def test_second_invocation_on_same_file_is_skipped_while_first_holds_lock(gd, monkeypatch, capsys):
    entered, release = threading.Event(), threading.Event()
    real = gd.download

    def slow_download(url, staging, base=None):
        entered.set()
        assert release.wait(10)
        return real(url, staging)
    monkeypatch.setattr(gd, 'download', slow_download)
    results = {}
    first = threading.Thread(target=lambda: results.__setitem__('first', gd.main([])))
    first.start()
    assert entered.wait(10)
    lock = gd.data / 'metrica' / 'a.csv.lock'
    assert lock.is_file()
    assert gd.main([]) == 1  # second invocation: same destination, lock held
    release.set()
    first.join(10)
    out = capsys.readouterr().out
    assert results['first'] == 0 and 'LOCKED metrica/a.csv' in out
    assert len(gd.calls) == 1 and lock.is_file()  # the file persists; only the OS lock is released
    assert (gd.data / 'metrica' / 'a.csv').read_bytes() == b'publisher bytes'


def test_leftover_lock_file_from_dead_run_does_not_block(gd, capsys):
    (gd.data / 'metrica').mkdir()
    lock = gd.data / 'metrica' / 'a.csv.lock'
    lock.write_text('pid=1 started=long-ago\n', encoding='utf-8')  # no live process holds the OS lock
    assert gd.main([]) == 0
    assert 'LOCKED' not in capsys.readouterr().out and len(gd.calls) == 1
    assert (gd.data / 'metrica' / 'a.csv').read_bytes() == b'publisher bytes'
    assert lock.is_file()


_CRASHING_HOLDER = r"""
import importlib.util, json, sys, time
from pathlib import Path
script, base, url, n, total = sys.argv[1], Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
spec = importlib.util.spec_from_file_location('gd_child', script)
gd = importlib.util.module_from_spec(spec); spec.loader.exec_module(gd)
target = base / 'metrica' / 'a.csv'
assert gd._acquire_lock(target, base) is not None
blob = bytes(range(256)) * 4096
part = target.with_name('a.csv.part')
part.write_bytes(blob[:n])
part.with_name('a.csv.part.meta').write_text(
    json.dumps({'url': url, 'total': total, 'etag': '"v1"', 'last_modified': None}), encoding='utf-8')
print('READY', flush=True)
time.sleep(120)
"""


def test_hard_killed_lock_holder_does_not_block_resume(gd, server, monkeypatch, capsys):
    import subprocess
    import sys
    httpd, url = server
    monkeypatch.setattr(gd, 'download', _load_script().download)  # the real network path
    src = MatchSource('m1', 'metrica_csv', 'metrica', (RawFile('metrica/a.csv', url),), 'test', 'lic', 'origin', 1)
    monkeypatch.setattr(gd, 'MATCHES', (src,))
    gd.CHECKSUMS_PATH.write_text(json.dumps({'files': {'metrica/a.csv': {'sha256': BLOB_SHA}}}), encoding='utf-8')
    child = subprocess.Popen(
        [sys.executable, '-c', _CRASHING_HOLDER, str(ROOT / 'scripts' / 'get_data.py'), str(gd.data), url,
         '300000', str(len(BLOB))], stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'READY'
        assert gd.main([]) == 1  # a live holder in another process: skipped, nothing touched
        assert 'LOCKED metrica/a.csv' in capsys.readouterr().out and httpd.cfg['requests'] == []
    finally:
        child.kill()  # hard kill: no finally/cleanup runs in the child
        child.wait(10)
        child.stdout.close()
    lock = gd.data / 'metrica' / 'a.csv.lock'
    assert lock.is_file() and (gd.data / 'metrica' / 'a.csv.part').stat().st_size == 300_000
    assert gd.main([]) == 0
    assert (gd.data / 'metrica' / 'a.csv').read_bytes() == BLOB
    req = httpd.cfg['requests'][0]
    assert req['Range'] == 'bytes=300000-' and req['If-Range'] == '"v1"' and len(httpd.cfg['requests']) == 1


def test_restart_drops_stale_bytes_before_writing_new_sidecar(server, tmp_path, monkeypatch):
    gd = _load_script()
    httpd, url = server
    httpd.cfg['etag'] = '"v2"'  # the object changed: If-Range fails and the server answers 200
    staging = tmp_path / 'f.part'
    staging.write_bytes(b'x' * 300_000)
    meta = staging.with_name('f.part.meta')
    meta.write_text(json.dumps({'url': url, 'total': len(BLOB), 'etag': '"v1"', 'last_modified': None}),
                    encoding='utf-8')

    class Interrupted(Exception):
        pass

    def crash(*args, **kwargs):
        raise Interrupted()  # interruption between dropping the stale bytes and the new sidecar
    monkeypatch.setattr(gd, '_write_meta', crash)
    with pytest.raises(Interrupted):
        gd.download(url, staging)
    assert not staging.exists()  # stale bytes already gone: no old bytes + new validator pairing
    monkeypatch.undo()
    gd2 = _load_script()
    assert gd2.download(url, staging) == BLOB_SHA and staging.read_bytes() == BLOB
