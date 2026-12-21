"""Data ingest: build the tracking-only caches every module stage reads.

    python -B -X utf8 -m experiments.core.ingest [--matches ID ...] [--workers N]

Tracking comes from P3's extraction (full V2 provider loaders, which also parse the event files);
IDSSE BallStatus is read from the provider positions file only (``provider_status``). That is why
this is a separate command in its own process: run it once, before any batch,
and module stages (prepare / options / features) only ever read ``cache/core/tracking`` and
``cache/core/ballstatus`` (``experiments.core.tracking``). It is not an outcome-free module, and
feature code may not import it (``guards.isolation``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from typing import Dict, Sequence, Tuple

import numpy as np

from .config import ALL_MATCHES
from . import tracking as Tr


def provider_status(match_id: str) -> Tuple[np.ndarray, str, Dict[str, str]]:
    """BallStatus straight from the IDSSE **positions** file (match information + positions only; the
    event file is never opened). Both files are checked against data/checksums.json before parsing and
    re-hashed after, and the row timeline must equal the core tracking cache's."""
    from v2.data.providers import idsse as I
    from v2.data.sources import data_dir, get_source, load_checksums, sha256_file
    src, root, sums = get_source(match_id), data_dir(), load_checksums()
    info_f = [f for f in src.files if 'matchinformation' in f.relpath]
    pos_f = [f for f in src.files if 'positions_raw' in f.relpath]
    if len(info_f) != 1 or len(pos_f) != 1:
        raise RuntimeError(f'{match_id}: expected one match information and one positions file')
    paths = {f.relpath: root / f.relpath for f in info_f + pos_f}

    def digests():
        out = {}
        for rel, path in paths.items():
            got, want = sha256_file(path), (sums.get(rel) or {}).get('sha256')
            if got != want:
                raise RuntimeError(f'{rel}: sha256 {got} is not the recorded {want}')
            out[rel] = got
        return out

    before = digests()
    info = I.parse_match_information(paths[info_f[0].relpath])
    keys, times, _xy, _v, _z, _zv, bip, _rp, _meta = I._stream_positions(
        paths[pos_f[0].relpath], info['players'], float(info['pitch_length_m']), float(info['pitch_width_m']))
    if digests() != before:
        raise RuntimeError(f'{match_id}: provider files changed while being read')
    timeline = Tr.timeline_sha(np.asarray(times, dtype=np.float64), np.asarray([k[0] for k in keys], dtype=np.int16))
    trk = Tr.load(match_id)
    if timeline != Tr.timeline_sha(trk.t, trk.period) or len(bip) != len(trk.t):
        raise RuntimeError(f'{match_id}: provider BallStatus timeline differs from the tracking cache')
    return np.asarray(bip, dtype=np.int8), timeline, before


def extract_status(match_id: str) -> str:
    """Provider-derived BallStatus for an IDSSE match.

    A core file that is already ``source = provider`` is kept. Anything else (missing, legacy P6-bound,
    unbound) is re-extracted from the provider positions file; the previous file is **kept** as
    ``<match>.<old source>.npz`` beside it, and the new file (with provider-file checksums and a payload
    checksum) atomically replaces the active one. Never reads P6's legacy BallStatus.
    """
    old = Tr.status_source(match_id)
    if old == 'provider':
        return 'cached'
    bip, timeline, files = provider_status(match_id)
    path = Tr.status_path(match_id)
    if path.exists():
        keep = path.with_name(f'{match_id}.{old}.npz')
        if not keep.exists():
            shutil.copy2(path, keep)
    payload = hashlib.sha256(bip.tobytes()).hexdigest()
    tmp = path.with_name(path.name + f'.tmp{os.getpid()}.npz')
    np.savez_compressed(tmp, ball_in_play=bip, n=np.int64(len(bip)), match_id=np.asarray(match_id),
                        timeline=np.asarray(timeline), source=np.asarray('provider'),
                        provider_files=np.asarray(json.dumps(files, sort_keys=True)),
                        payload_sha256=np.asarray(payload))
    os.replace(tmp, path)
    return f'extracted (was {old})' if old else 'extracted'


def ingest(match_ids: Sequence[str], workers: int = 4) -> Dict[str, Dict[str, str]]:
    from experiments.p3_pass_robustness import extract as E
    E.extract_all(match_ids, workers=workers)
    out = {}
    for mid in match_ids:
        out[mid] = {'tracking': Tr.import_tracking(mid)}
        if Tr.provider_of(mid) == 'idsse':
            out[mid]['ballstatus'] = extract_status(mid)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m experiments.core.ingest')
    ap.add_argument('--matches', nargs='*', default=list(ALL_MATCHES))
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--status-only', action='store_true',
                    help='only (re)derive IDSSE BallStatus from the provider positions files (tracking-only)')
    args = ap.parse_args(argv)
    if args.status_only:
        res = {m: {'ballstatus': extract_status(m)} for m in args.matches if Tr.provider_of(m) == 'idsse'}
    else:
        res = ingest(args.matches, args.workers)
    print(json.dumps(res, indent=1), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
