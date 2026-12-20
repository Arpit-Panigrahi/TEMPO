"""Data ingest: build the tracking-only caches every module stage reads.

    python -B -X utf8 -m experiments.core.ingest [--matches ID ...] [--workers N]

This is the **only** core step that runs the full V2 provider loaders, and those also parse the
event files. That is why it is a separate command in its own process: run it once, before any batch,
and module stages (prepare / options / features) only ever read ``cache/core/tracking`` and
``cache/core/ballstatus`` (``experiments.core.tracking``). It is not an outcome-free module, and
feature code may not import it (``guards.isolation``).
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Dict, Sequence

import numpy as np

from .config import ALL_MATCHES
from . import tracking as Tr


def extract_status(match_id: str) -> str:
    """Cache the IDSSE BallStatus flag (reuses P6's cached copy when it exists)."""
    try:
        return Tr.import_status(match_id)
    except Tr.TrackingMissing:
        pass
    from v2.data import matches as M
    from v2.data.sources import get_source
    match = M.load(get_source(match_id))
    bip = (np.full(len(match.keys), -1, dtype=np.int8) if match.ball_in_play is None
           else np.asarray(match.ball_in_play, dtype=np.int8))
    timeline = Tr.timeline_sha(np.asarray(match.timestamps, dtype=np.float64),
                               np.asarray([k[0] for k in match.keys], dtype=np.int16))
    trk = Tr.load(match_id)
    if timeline != Tr.timeline_sha(trk.t, trk.period):
        raise RuntimeError(f'{match_id}: provider BallStatus timeline differs from the tracking cache')
    Tr.write_status(match_id, bip, timeline, 'provider')
    return 'extracted'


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
    args = ap.parse_args(argv)
    print(json.dumps(ingest(args.matches, args.workers), indent=1), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
