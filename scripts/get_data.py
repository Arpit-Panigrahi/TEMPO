"""Download and verify the raw IDSSE and Metrica match files TEMPO uses.

Files go under TEMPO_DATA_DIR (see v2/data/sources.py). Every file is checked against
data/checksums.json, which is checked in. A file with no recorded checksum is hashed
from the publisher's bytes on first download and recorded together with its source URL.
For IDSSE files stored in Git LFS on the Hugging Face mirror, the mirror's published
SHA-256 is verified as well.

Nothing unverified is published under its final name. Each download (or local seed copy)
goes to a staging file next to the destination, its SHA-256 is checked against the expected
value, and only then is it atomically renamed into place.

An interrupted download resumes on the next run only when the server confirms it is the same
object: the request carries ``If-Range`` with the ETag or Last-Modified recorded when the
download began, and the ``Content-Range`` start and total must match what is already on disk.
Any mismatch restarts the file from zero.

The script is idempotent. Files already present with the right hash are skipped. If a
download fails, it prints manual instructions and exits non-zero. ``--check`` only reads:
it never downloads, seeds, creates or records anything.

    python scripts/get_data.py            # fetch what is missing, verify everything
    python scripts/get_data.py --check    # verify only, no network, no writes
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Dict, Iterable, List, Optional
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from v2.data.sources import (  # noqa: E402
    CHECKSUMS_PATH, IDSSE_CITATION, IDSSE_FIGSHARE_DOI, IDSSE_MIRROR_TREE_API, MATCHES,
    DataBoundaryError, MatchSource, RawFile, data_dir, safe_target, sha256_file,
)

USER_AGENT = 'tempo-get-data/1.0'
CHUNK = 1 << 20
RETRIES = 5
TIMEOUT_S = 60
CONTENT_RANGE = re.compile(r'^bytes (\d+)-(\d+)/(\d+|\*)$')


class RestartDownload(Exception):
    """The server's answer does not continue the staged bytes; start the file again."""


def load_checksums(path: Path) -> Dict[str, dict]:
    if not path.is_file():
        return {}
    doc = json.loads(path.read_text(encoding='utf-8'))
    return dict(doc.get('files', {}))


def save_checksums(path: Path, files: Dict[str, dict]) -> None:
    doc = {
        'schema': 1,
        'note': ('SHA-256 of the publisher files as downloaded by scripts/get_data.py. '
                 'Paths are relative to TEMPO_DATA_DIR. Raw data is never committed.'),
        'idsse_original': IDSSE_FIGSHARE_DOI,
        'idsse_citation': IDSSE_CITATION,
        'files': {k: files[k] for k in sorted(files)},
    }
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(tmp, path)


def fetch_mirror_lfs_hashes() -> Dict[str, str]:
    """SHA-256 values the Hugging Face mirror publishes for its LFS files (best effort)."""
    try:
        req = urllib.request.Request(IDSSE_MIRROR_TREE_API, headers={'User-Agent': USER_AGENT})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            tree = json.load(resp)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f'  note: could not read mirror LFS hashes ({exc}); recorded checksums still apply')
        return {}
    return {f'idsse/{e["path"]}': e['lfs']['oid'] for e in tree if e.get('lfs', {}).get('oid')}


# ---- streaming download with validated resume ------------------------------------------------

def _meta_path(staging: Path) -> Path:
    return staging.with_name(staging.name + '.meta')


def _read_meta(staging: Path, url: str) -> Optional[dict]:
    try:
        meta = json.loads(_meta_path(staging).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if meta.get('url') != url or not (meta.get('etag') or meta.get('last_modified')) or not meta.get('total'):
        return None
    return meta


def _discard(staging: Path) -> None:
    staging.unlink(missing_ok=True)
    _meta_path(staging).unlink(missing_ok=True)


def _validator(headers) -> Dict[str, Optional[str]]:
    etag = headers.get('ETag')
    if etag and etag.startswith('W/'):
        etag = None  # weak validators cannot be used with If-Range
    return {'etag': etag, 'last_modified': headers.get('Last-Modified')}


def _hash_file(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h


def _stream_once(url: str, staging: Path) -> str:
    """One HTTP attempt. Returns the SHA-256 of the complete staged file."""
    have = staging.stat().st_size if staging.is_file() else 0
    meta = _read_meta(staging, url) if have else None
    if have and (meta is None or have >= meta['total']):
        _discard(staging)  # no way to prove the staged bytes belong to the current object
        have, meta = 0, None
    headers = {'User-Agent': USER_AGENT}
    if have:
        headers['Range'] = f'bytes={have}-'
        headers['If-Range'] = meta['etag'] or meta['last_modified']
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        if have and resp.status == 206:
            m = CONTENT_RANGE.match(resp.headers.get('Content-Range', '').strip())
            if not m or int(m.group(1)) != have or m.group(3) == '*' or int(m.group(3)) != meta['total']:
                _discard(staging)
                raise RestartDownload(f'Content-Range {resp.headers.get("Content-Range")!r} does not continue '
                                      f'{have} of {meta["total"]} bytes')
            total = meta['total']
            h, mode, done = _hash_file(staging), 'ab', have
            print(f'    resuming {staging.name} at {have / 1e6:.1f} MB', flush=True)
        elif resp.status == 200:
            # Fresh start, or the object changed (If-Range mismatch): start from zero.
            total = int(resp.headers.get('Content-Length') or 0)
            v = _validator(resp.headers)
            staging.parent.mkdir(parents=True, exist_ok=True)
            _meta_path(staging).write_text(json.dumps({'url': url, 'total': total, **v}), encoding='utf-8')
            h, mode, done = hashlib.sha256(), 'wb', 0
        else:
            _discard(staging)
            raise RestartDownload(f'unexpected HTTP status {resp.status}')
        shown = -1
        with staging.open(mode) as out:
            for block in iter(lambda: resp.read(CHUNK), b''):
                out.write(block)
                h.update(block)
                done += len(block)
                if total and (done * 10 // total) != shown:
                    shown = done * 10 // total
                    print(f'    {done * 100 // total:3d}%  {done / 1e6:8.1f} / {total / 1e6:.1f} MB  '
                          f'{staging.name}', flush=True)
    if total and done != total:
        raise IOError(f'truncated download: {done} of {total} bytes')
    _meta_path(staging).unlink(missing_ok=True)
    return h.hexdigest()


def download(url: str, staging: Path) -> str:
    """Stream ``url`` into ``staging`` (resuming when provably safe) and return its SHA-256.

    The caller verifies the digest and promotes the staging file; this function never writes
    the final destination.
    """
    last: Optional[Exception] = None
    for attempt in range(1, RETRIES + 2):
        try:
            return _stream_once(url, staging)
        except RestartDownload as exc:
            last = exc
            continue  # immediate retry from zero
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code == 416:
                _discard(staging)
                continue
            if exc.code in (401, 403, 404):
                break
        except (urllib.error.URLError, TimeoutError, IOError, OSError) as exc:
            last = exc
        if attempt <= RETRIES:
            time.sleep(5 * attempt)  # rides out short network or DNS outages
    raise RuntimeError(f'download failed: {last} (partial data kept in {staging.name} for resume)')


# ---- per-file processing ---------------------------------------------------------------------

def _promote(staging: Path, target: Path) -> None:
    os.replace(staging, target)


def seed_from(candidates: Iterable[Path], name: str, expected: Optional[str], target: Path) -> bool:
    """Link or copy a local copy into staging, verify it, then promote it."""
    if not expected:
        return False
    staging = target.with_name(target.name + '.seed')
    for d in candidates:
        src = d / name
        if not src.is_file() or os.path.realpath(src) == os.path.realpath(target):
            continue
        staging.unlink(missing_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(src, staging)
            how = 'hard-linked'
        except OSError:
            shutil.copy2(src, staging)
            how = 'copied'
        if sha256_file(staging) != expected:
            staging.unlink(missing_ok=True)
            continue
        _promote(staging, target)
        print(f'  {how} from {src}')
        return True
    return False


def manual_instructions(match: MatchSource, f: RawFile, base: Path, expected: Optional[str], err: str) -> str:
    lines = [
        f'MANUAL DOWNLOAD NEEDED for {match.match_id}: {f.relpath}',
        f'  reason   : {err}',
        f'  1. Open  : {f.url}',
    ]
    if match.provider == 'idsse':
        lines.append(f'     or the original Figshare record {IDSSE_FIGSHARE_DOI} (same file name)')
    lines += [
        f'  2. Save as: {base / f.relpath}',
        f'  3. Expect SHA-256: {expected or "(none recorded yet; rerun this script to record it)"}',
        '  4. Rerun: python scripts/get_data.py --check',
    ]
    return '\n'.join(lines)


def process(match: MatchSource, f: RawFile, base: Path, checksums: Dict[str, dict], lfs: Dict[str, str],
            seeds: List[Path], check_only: bool) -> str:
    """Return one of ok | fetched | seeded | recorded | missing | unverified | mismatch | failed."""
    target = safe_target(base, f.relpath)
    entry = checksums.get(f.relpath)
    publisher = lfs.get(f.relpath) or (entry or {}).get('publisher_sha256')
    expected = (entry or {}).get('sha256') or publisher
    if entry and entry.get('sha256') and publisher and entry['sha256'] != publisher:
        print(f'  MISMATCH {f.relpath}: recorded {entry["sha256"]} differs from publisher {publisher}')
        return 'mismatch'

    def record(sha: str, how: str) -> None:
        if check_only or (entry and entry.get('sha256')):
            return
        checksums[f.relpath] = {
            'match_id': match.match_id,
            'url': f.url,
            'origin': match.origin,
            'license': match.license,
            'size_bytes': target.stat().st_size,
            'sha256': sha,
            'publisher_sha256': publisher,
            'recorded_utc': datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            'recorded_from': how,
        }

    if target.is_file():
        sha = sha256_file(target)
        if expected and sha != expected:
            print(f'  MISMATCH {f.relpath}: have {sha}, expected {expected}')
            return 'mismatch'
        if expected:
            record(sha, 'publisher_sha256_match')
            return 'ok'
        if check_only:
            print(f'  unverified {f.relpath}: no checksum recorded (run without --check)')
            return 'unverified'
        # No recorded hash: fetch the publisher's bytes and compare, so the record comes from them.
        staging = target.with_name(target.name + '.verify')
        try:
            fresh = download(f.url, staging)
        except RuntimeError as exc:
            print(manual_instructions(match, f, base, None, str(exc)))
            return 'failed'
        _discard(staging)
        if fresh != sha:
            print(f'  MISMATCH {f.relpath}: local {sha} differs from publisher {fresh}')
            return 'mismatch'
        record(fresh, 'download')
        return 'recorded'

    if check_only:
        print(f'  missing {f.relpath}')
        return 'missing'
    if seed_from(seeds, Path(f.relpath).name, expected, target):
        record(expected, 'seeded_local_copy_matching_publisher_sha256')
        return 'seeded'
    print(f'  downloading {f.url}')
    staging = target.with_name(target.name + '.part')
    try:
        sha = download(f.url, staging)
    except RuntimeError as exc:
        print(manual_instructions(match, f, base, expected, str(exc)))
        return 'failed'
    if expected and sha != expected:
        bad = target.with_name(target.name + '.bad')
        os.replace(staging, bad)
        print(f'  MISMATCH after download {f.relpath}: got {sha}, expected {expected} (kept as {bad.name})')
        return 'mismatch'
    _promote(staging, target)
    record(sha, 'download')
    return 'fetched'


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help='verify only; no network and no writes')
    ap.add_argument('--match', action='append', choices=[m.match_id for m in MATCHES], metavar='MATCH_ID',
                    help='limit to these match ids (repeatable)')
    ap.add_argument('--jobs', type=int, default=4, help='parallel downloads (default 4)')
    ap.add_argument('--seed-dir', action='append', type=Path, default=[],
                    help='directory holding local copies to link instead of downloading '
                         '(default: the parent of TEMPO_DATA_DIR)')
    args = ap.parse_args(argv)

    try:
        base = data_dir()
    except DataBoundaryError as exc:
        print(f'refusing: {exc}')
        return 2
    seeds = args.seed_dir or [base.parent]
    checksums = load_checksums(CHECKSUMS_PATH)
    before = json.dumps(checksums, sort_keys=True)
    lfs = {} if args.check else fetch_mirror_lfs_hashes()
    print(f'TEMPO_DATA_DIR = {base}')
    print(f'checksums      = {CHECKSUMS_PATH}')

    todo = [(m, f) for m in MATCHES if not args.match or m.match_id in args.match for f in m.files]
    results: Dict[str, int] = {}
    # Small files first so a slow link still yields complete event/metadata sets early.
    todo.sort(key=lambda mf: ('positions_raw' in mf[1].relpath or 'tracking' in mf[1].relpath.lower()))
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = {pool.submit(process, m, f, base, checksums, lfs, seeds, args.check): (m, f) for m, f in todo}
        for fut in as_completed(futures):
            m, f = futures[fut]
            try:
                status = fut.result()
            except DataBoundaryError as exc:
                print(f'  REFUSED {f.relpath}: {exc}')
                status = 'failed'
            except Exception as exc:  # report, keep going, fail at the end
                print(f'  ERROR {f.relpath}: {exc}')
                status = 'failed'
            results[status] = results.get(status, 0) + 1
            print(f'  {status:8s} [{m.match_id}] {f.relpath}', flush=True)

    if not args.check and json.dumps(checksums, sort_keys=True) != before:
        save_checksums(CHECKSUMS_PATH, checksums)
        print(f'updated {CHECKSUMS_PATH}')
    print('summary: ' + ', '.join(f'{k}={v}' for k, v in sorted(results.items())))
    bad = sum(results.get(k, 0) for k in ('missing', 'unverified', 'mismatch', 'failed'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
