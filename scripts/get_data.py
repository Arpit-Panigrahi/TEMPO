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
from typing import Dict, Iterable, List, Optional, Tuple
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
    _write_atomic(path, json.dumps(doc, indent=2, ensure_ascii=False) + '\n', path.parent)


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


# ---- writable paths: boundary-checked, never through a link, created exclusively ---------------
#
# Every file this script writes (final target, .part/.verify/.seed staging, .meta sidecars and
# their .tmp, .bad, .lock, the checksums temp file) goes through _guard: the path itself must not
# be a symlink or junction, and its real location must stay inside the allowed base directory.
# New files are created with O_EXCL (and O_NOFOLLOW where the OS has it), so a link planted at
# the path makes creation fail instead of writing through it.

AUX_SUFFIXES = ('.part', '.part.meta', '.part.meta.tmp', '.verify', '.verify.meta', '.verify.meta.tmp',
                '.seed', '.bad', '.lock')
_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_BINARY = getattr(os, 'O_BINARY', 0)


def _is_link(path: Path) -> bool:
    return os.path.islink(path) or bool(getattr(os.path, 'isjunction', lambda _: False)(path))


def _guard(path: Path, base: Optional[Path] = None) -> Path:
    """Refuse a writable path that is a link/junction or whose real location leaves ``base``."""
    root = Path(os.path.realpath(base if base is not None else path.parent))
    if _is_link(path):
        raise DataBoundaryError(f'{path} is a link or junction; refusing to write through it')
    real = Path(os.path.realpath(path.parent)) / path.name
    try:
        real.relative_to(root)
    except ValueError:
        raise DataBoundaryError(f'{path} resolves to {real}, outside {root}') from None
    return path


def _open_new(path: Path, base: Optional[Path] = None):
    """Create ``path`` exclusively for binary writing; fails if anything (even a link) is there."""
    _guard(path, base)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY | _NOFOLLOW, 0o644)
    return os.fdopen(fd, 'wb')


def _open_append(path: Path, base: Optional[Path] = None):
    """Open an existing regular staging file for appending, without following links."""
    _guard(path, base)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | _BINARY | _NOFOLLOW)
    st, lst = os.fstat(fd), os.lstat(path)
    if (st.st_ino, st.st_dev) != (lst.st_ino, lst.st_dev) or _is_link(path):
        os.close(fd)
        raise DataBoundaryError(f'{path} changed while opening; refusing to append')
    return os.fdopen(fd, 'ab')


def _remove(path: Path, base: Optional[Path] = None) -> None:
    _guard(path, base)
    path.unlink(missing_ok=True)


def _replace(src: Path, dst: Path, base: Optional[Path] = None) -> None:
    _guard(src, base)
    _guard(dst, base)
    os.replace(src, dst)


def _write_atomic(path: Path, text: str, base: Optional[Path] = None) -> None:
    tmp = path.with_name(path.name + '.tmp')
    _remove(tmp, base)
    with _open_new(tmp, base) as f:
        f.write(text.encode('utf-8'))
    _replace(tmp, path, base)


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


def _discard(staging: Path, base: Optional[Path] = None) -> None:
    _remove(staging, base)
    _remove(_meta_path(staging), base)


def _write_meta(staging: Path, meta: dict, base: Optional[Path] = None) -> None:
    _write_atomic(_meta_path(staging), json.dumps(meta), base)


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


def _stream_once(url: str, staging: Path, base: Optional[Path] = None) -> str:
    """One HTTP attempt. Returns the SHA-256 of the complete staged file."""
    _guard(staging, base)
    _guard(_meta_path(staging), base)
    have = staging.stat().st_size if staging.is_file() else 0
    meta = _read_meta(staging, url) if have else None
    if have and (meta is None or have >= meta['total']):
        _discard(staging, base)  # no way to prove the staged bytes belong to the current object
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
                _discard(staging, base)
                raise RestartDownload(f'Content-Range {resp.headers.get("Content-Range")!r} does not continue '
                                      f'{have} of {meta["total"]} bytes')
            total = meta['total']
            h, done = _hash_file(staging), have
            out = _open_append(staging, base)
            print(f'    resuming {staging.name} at {have / 1e6:.1f} MB', flush=True)
        elif resp.status == 200:
            # Fresh start, or the object changed (If-Range mismatch): start from zero.
            # Order matters: drop the stale bytes BEFORE recording the new validator, so an
            # interruption can never leave old bytes paired with the new object's validator.
            total = int(resp.headers.get('Content-Length') or 0)
            staging.parent.mkdir(parents=True, exist_ok=True)
            _remove(staging, base)
            _write_meta(staging, {'url': url, 'total': total, **_validator(resp.headers)}, base)
            h, done = hashlib.sha256(), 0
            out = _open_new(staging, base)
        else:
            _discard(staging, base)
            raise RestartDownload(f'unexpected HTTP status {resp.status}')
        shown = -1
        with out:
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
    _remove(_meta_path(staging), base)
    return h.hexdigest()


def download(url: str, staging: Path, base: Optional[Path] = None) -> str:
    """Stream ``url`` into ``staging`` (resuming when provably safe) and return its SHA-256.

    The caller verifies the digest and promotes the staging file; this function never writes
    the final destination.
    """
    last: Optional[Exception] = None
    for attempt in range(1, RETRIES + 2):
        try:
            return _stream_once(url, staging, base)
        except RestartDownload as exc:
            last = exc
            continue  # immediate retry from zero
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code == 416:
                _discard(staging, base)
                continue
            if exc.code in (401, 403, 404):
                break
        except (urllib.error.URLError, TimeoutError, IOError, OSError) as exc:
            last = exc
        if attempt <= RETRIES:
            time.sleep(5 * attempt)  # rides out short network or DNS outages
    raise RuntimeError(f'download failed: {last} (partial data kept in {staging.name} for resume)')


# ---- per-file processing ---------------------------------------------------------------------

def _promote(staging: Path, target: Path, base: Optional[Path] = None) -> None:
    _replace(staging, target, base)


def seed_from(candidates: Iterable[Path], name: str, expected: Optional[str], target: Path,
              base: Optional[Path] = None) -> bool:
    """Link or copy a local copy into staging, verify it, then promote it."""
    if not expected:
        return False
    staging = target.with_name(target.name + '.seed')
    for d in candidates:
        src = d / name
        if not src.is_file() or os.path.realpath(src) == os.path.realpath(target):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        _remove(staging, base)
        try:
            os.link(src, staging)  # creates a new entry; fails if anything exists at staging
            how = 'hard-linked'
        except OSError:
            with src.open('rb') as s, _open_new(staging, base) as d_out:
                shutil.copyfileobj(s, d_out, CHUNK)
            how = 'copied'
        if sha256_file(staging) != expected:
            _remove(staging, base)
            continue
        _promote(staging, target, base)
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


def _os_lock(fd: int) -> bool:
    """Non-blocking exclusive OS lock on byte 0 of ``fd``; released by the OS if the process dies."""
    try:
        if os.name == 'nt':
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _os_unlock(fd: int) -> None:
    if os.name == 'nt':
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire_lock(target: Path, base: Path) -> Optional[Tuple[int, Path]]:
    """OS-held lock on the persistent ``<target>.lock``, or None if a live process holds it.

    The lock file itself may be left over from a crashed run; that never blocks, because the
    lock is the OS byte-range/flock lock on it, which the OS drops when its holder exits.
    """
    lock = target.with_name(target.name + '.lock')
    target.parent.mkdir(parents=True, exist_ok=True)
    _guard(lock, base)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | _BINARY | _NOFOLLOW, 0o644)
    st, lst = os.fstat(fd), os.lstat(lock)
    if (st.st_ino, st.st_dev) != (lst.st_ino, lst.st_dev) or _is_link(lock):
        os.close(fd)
        raise DataBoundaryError(f'{lock} changed while opening; refusing to use it')
    if not _os_lock(fd):
        os.close(fd)
        return None
    info = f'pid={os.getpid()} started={datetime.now(timezone.utc).isoformat()}\n'.encode()
    os.lseek(fd, 0, os.SEEK_SET)
    os.write(fd, info)
    os.ftruncate(fd, len(info))
    return fd, lock


def _release_lock(handle: Tuple[int, Path]) -> None:
    fd, _ = handle
    try:
        _os_unlock(fd)
    finally:
        os.close(fd)  # the .lock file stays; it carries no state once unlocked


def process(match: MatchSource, f: RawFile, base: Path, checksums: Dict[str, dict], lfs: Dict[str, str],
            seeds: List[Path], check_only: bool) -> str:
    """Return one of ok | fetched | seeded | recorded | missing | unverified | mismatch | failed | locked.

    Outside --check, every auxiliary path is boundary-checked first, and the whole pipeline
    (staging, verify, promote) runs under an exclusive ``<target>.lock``.
    """
    target = safe_target(base, f.relpath)
    if check_only:
        return _process(match, f, base, target, checksums, lfs, seeds, True)
    for suffix in AUX_SUFFIXES:
        _guard(target.with_name(target.name + suffix), base)
    lock = _acquire_lock(target, base)
    if lock is None:
        print(f'  LOCKED {f.relpath}: {target.name} is in use by another live get_data.py process; '
              'skipped. Rerun after it finishes.')
        return 'locked'
    try:
        return _process(match, f, base, target, checksums, lfs, seeds, False)
    finally:
        _release_lock(lock)


def _process(match: MatchSource, f: RawFile, base: Path, target: Path, checksums: Dict[str, dict],
             lfs: Dict[str, str], seeds: List[Path], check_only: bool) -> str:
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
            fresh = download(f.url, staging, base)
        except RuntimeError as exc:
            print(manual_instructions(match, f, base, None, str(exc)))
            return 'failed'
        _discard(staging, base)
        if fresh != sha:
            print(f'  MISMATCH {f.relpath}: local {sha} differs from publisher {fresh}')
            return 'mismatch'
        record(fresh, 'download')
        return 'recorded'

    if check_only:
        print(f'  missing {f.relpath}')
        return 'missing'
    if seed_from(seeds, Path(f.relpath).name, expected, target, base):
        record(expected, 'seeded_local_copy_matching_publisher_sha256')
        return 'seeded'
    print(f'  downloading {f.url}')
    staging = target.with_name(target.name + '.part')
    try:
        sha = download(f.url, staging, base)
    except RuntimeError as exc:
        print(manual_instructions(match, f, base, expected, str(exc)))
        return 'failed'
    if expected and sha != expected:
        bad = target.with_name(target.name + '.bad')
        _replace(staging, bad, base)
        print(f'  MISMATCH after download {f.relpath}: got {sha}, expected {expected} (kept as {bad.name})')
        return 'mismatch'
    _promote(staging, target, base)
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
    bad = sum(results.get(k, 0) for k in ('missing', 'unverified', 'mismatch', 'failed', 'locked'))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
