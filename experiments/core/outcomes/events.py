"""Event access for outcomes (guarded), the outcome-blind event-clock offsets, shot times.

* ``load_events`` / ``load_passes`` go through ``require(access, match_id)``.
* ``_period_offsets`` (private, called by ``labels.join`` after the access check) is P3b's outcome-blind per-period event-clock offset (locator fields only), as
  used by P3b, P5 and P6.
* ``_shot_times`` (private): (period, clock time, team) of shot events (IDSSE ``ShotAtGoal``, Metrica ``SHOT/...``)
  with a synced row; the clock is the frame clock plus the period offset. Events without a row are
  dropped and counted. **Caveat:** IDSSE event times carry about +-1 s of clock noise; Metrica events
  are frame-stamped.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Sequence, Tuple

from ..guards.devmode import OutcomeAccess, require_real_data

SHOT_KINDS_IDSSE = ('ShotAtGoal',)
SHOT_CLOCK_CAVEAT = ('IDSSE event times carry about +-1 s of clock noise; Metrica events are frame-stamped. '
                     'Shots are matched on the event clock (frame clock + outcome-blind period offset).')


def load_events(match_id: str, access: OutcomeAccess) -> List[Dict[str, object]]:
    require_real_data(access, match_id)
    from experiments.p3b_moments import outcomes as Out3
    Out3.extract_all([match_id], workers=1)
    return Out3.load_events(match_id)


def load_passes(match_id: str, access: OutcomeAccess) -> List[Dict[str, object]]:
    require_real_data(access, match_id)
    from experiments.p3_pass_robustness.extract import load_passes as _lp
    return _lp(match_id)


def _input_hashes(match_id: str, access: OutcomeAccess) -> Dict[str, str]:
    """SHA-256 of the event / pass caches this join read (outcome provenance, inside the guard)."""
    require_real_data(access, match_id)
    import hashlib
    from ..config import legacy_cache_dir
    out = {}
    for p in (legacy_cache_dir('p3') / f'{match_id}_passes.json', legacy_cache_dir('p3') / f'p3b_events_{match_id}.json'):
        out[p.name] = hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
    return out


def _period_offsets(trk, pass_rows: Sequence[Mapping[str, object]]) -> Dict[int, float]:
    """P3b's outcome-blind per-period event-clock offset (locator fields only)."""
    from experiments.p3b_moments import moments as M3
    _, _, diag = M3.detect_moments(trk, [M3.locator(r) for r in pass_rows])
    return {int(k): float(v) for k, v in diag['offsets_s'].items()}


def _is_shot(kind: str) -> bool:
    return kind in SHOT_KINDS_IDSSE or kind.upper().startswith('SHOT/')


def _shot_times(trk, events: Sequence[Mapping[str, object]], offsets: Mapping[int, float]) -> Tuple[List[Tuple[int, float, str]], int]:
    out, dropped = [], 0
    for e in events:
        if not _is_shot(str(e.get('kind', ''))) or e.get('team') not in ('home', 'away'):
            continue
        if e.get('row') is None:
            dropped += 1
            continue
        out.append((int(e['period']), float(trk.t[int(e['row'])]) + float(offsets.get(int(e['period']), 0.0)),
                    str(e['team'])))
    return out, dropped
