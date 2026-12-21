"""Outcome labels with strict ``(tau, tau + H]`` bounds (P6's definitions, horizons as parameters).

* **Defending-team holder row:** a row whose committed possession is a player of the defending team.
* ``box_entry_<H>s`` (possession-maintained): E is the first in-play row in the window with the ball
  in the opponent's box, D the first defending-team holder row; 1 iff E exists and (no D or E < D).
* ``regain_<H>s`` (tracking possession): 1 iff a defending-team holder row is in the window.
* ``shot_<H>s`` (event clock, see ``events.SHOT_CLOCK_CAVEAT``): 1 iff an attacking-team shot has
  clock time in the window, same period.
* **Censoring:** a window that runs past the period's last tracking row gives None with reason
  ``period_end``, whatever happened in it. Each outcome counts its own exclusions (``accounting``).

``join`` is the **only public entry point**: it calls ``require(access, match_id)`` first and checks
that every moment belongs to the tracking it is given. Every helper that computes a label from raw
inputs is private (leading underscore) and is reached only through ``join``
(``experiments/core/tests/test_outcome_guards.py`` checks every public callable is guarded).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Sequence, Tuple

import numpy as np

from ..guards.devmode import OutcomeAccess, OutcomeAccessError, is_test_access, require
from ..moments import in_opp_box
from ..tracking import to_attacking
from . import events as Ev
from .windows import _in_window, _censored, _first, _period_ends, _window_rows


@dataclass(frozen=True)
class OutcomeSpec:
    box_entry_h: Optional[float] = 10.0
    regain_h: Optional[float] = 5.0
    shot_h: Optional[float] = 10.0

    def names(self) -> Tuple[str, ...]:
        out = []
        if self.box_entry_h is not None:
            out.append(f'box_entry_{self.box_entry_h:g}s')
        if self.shot_h is not None:
            out.append(f'shot_{self.shot_h:g}s')
        if self.regain_h is not None:
            out.append(f'regain_{self.regain_h:g}s')
        return tuple(out)


def _box_entry_label(entry_row: Optional[int], def_hold_row: Optional[int], is_censored: bool) -> Tuple[Optional[int], str]:
    if is_censored:
        return None, 'period_end'
    if entry_row is not None and (def_hold_row is None or entry_row < def_hold_row):
        return 1, 'entry_with_possession'
    if entry_row is not None:
        return 0, 'entry_after_defending_holder'
    return 0, 'no_entry'


def _defending_holder(trk, rows: np.ndarray, states: np.ndarray, defending: str) -> np.ndarray:
    team = np.asarray(trk.player_team)
    s = states[rows]
    return (s >= 0) & (team[np.clip(s, 0, None)] == defending)


def _box_entry(trk, m, in_play: np.ndarray, states: np.ndarray, h: float, ends) -> Dict[str, object]:
    rows = _window_rows(trk, m.idx, h)
    def_hold = _defending_holder(trk, rows, states, m.defending)
    ball = trk.xy[rows, -1].astype(float)
    tracked = trk.valid[rows, -1] & np.all(np.isfinite(ball), axis=1)
    in_box = np.zeros(len(rows), dtype=bool)
    for k in np.flatnonzero(tracked & in_play[rows]):
        x, y = to_attacking(trk.xy[int(rows[k]), -1], m.direction, trk.pitch)
        in_box[k] = in_opp_box(x, y, trk.pitch)
    e, d = _first(in_box, rows), _first(def_hold, rows)
    lab, reason = _box_entry_label(e, d, _censored(m.t, h, m.period, ends))
    name = f'box_entry_{h:g}s'
    return {name: lab, 'box_entry_reason': reason, 'entry_row': e if lab == 1 else None,
            'entry_after_s': float(trk.t[e]) - m.t if lab == 1 else None}


def _regain(trk, m, states: np.ndarray, h: float, ends) -> Dict[str, object]:
    name = f'regain_{h:g}s'
    if _censored(m.t, h, m.period, ends):
        return {name: None, 'regain_reason': 'period_end'}
    rows = _window_rows(trk, m.idx, h)
    d = _first(_defending_holder(trk, rows, states, m.defending), rows)
    if d is None:
        return {name: 0, 'regain_reason': 'no_defending_holder', 'regain_after_s': None}
    return {name: 1, 'regain_reason': 'defending_holder', 'regain_after_s': float(trk.t[d]) - m.t}


def _shot(m, shots: Sequence[Tuple[int, float, str]], h: float, ends) -> Dict[str, object]:
    name = f'shot_{h:g}s'
    if _censored(m.t, h, m.period, ends):
        return {name: None, 'shot_reason': 'period_end'}
    hit = any(p == m.period and tm == m.team and _in_window(ts, m.t, h) for p, ts, tm in shots)
    return {name: 1, 'shot_reason': 'attacking_shot'} if hit else {name: 0, 'shot_reason': 'no_shot'}


def _labels_for(trk, m, in_play: np.ndarray, states: np.ndarray, shots, ends, spec: OutcomeSpec) -> Dict[str, object]:
    out: Dict[str, object] = {}
    if spec.box_entry_h is not None:
        out.update(_box_entry(trk, m, in_play, states, spec.box_entry_h, ends))
    if spec.regain_h is not None:
        out.update(_regain(trk, m, states, spec.regain_h, ends))
    if spec.shot_h is not None:
        out.update(_shot(m, shots, spec.shot_h, ends))
    return out


def _check_provenance(trk, moments: Sequence, access=None) -> None:
    """Every moment must come from this tracking, and real tracking must be the cached match itself.

    Guards against labelling one match's moments (or a relabelled copy of its tracking) under
    another match's access. It is a check against mistakes, not a sandbox: module code runs in the
    same process.
    """
    foreign = sorted({str(getattr(m, 'match_id', None)) for m in moments} - {trk.match_id})
    if foreign:
        raise OutcomeAccessError(f'outcomes for {trk.match_id}: moments from other matches {foreign} '
                                 '(each moment must come from the tracking it is labelled on)')
    n = len(trk.t)
    for m in moments:
        if not (0 <= int(m.idx) < n) or float(trk.t[int(m.idx)]) != float(m.t) or int(trk.period[int(m.idx)]) != int(m.period):
            raise OutcomeAccessError(f'outcomes for {trk.match_id}: moment {m.key()} does not match this tracking '
                                     f'(row {m.idx}, t {m.t}, period {m.period})')
    if trk.provider != 'synthetic' and is_test_access(access):
        raise OutcomeAccessError(f'outcomes for {trk.match_id}: test-mode access is for synthetic tracking only')
    if trk.provider != 'synthetic':
        from .. import tracking as Tr
        if Tr.fingerprint(trk) != Tr.fingerprint(Tr.load(trk.match_id)):
            raise OutcomeAccessError(f'outcomes for {trk.match_id}: the tracking given is not the cached '
                                     f'{trk.match_id} tracking (checksum differs)')


def _load_inputs(trk, access: OutcomeAccess, events=None, offsets=None):
    """Events and offsets from disk (whichever is not given) as **one** guarded snapshot, with the
    SHA-256 of every input file taken before and after the reads; a change in between is refused."""
    before = Ev._input_hashes(trk.match_id, access)
    if events is None:
        events = Ev.load_events(trk.match_id, access)    # (creates the event cache on first use)
    if offsets is None:
        offsets = Ev._period_offsets(trk, Ev.load_passes(trk.match_id, access))
    provenance = Ev._input_hashes(trk.match_id, access)
    if any(h is not None and h != provenance.get(n) for n, h in before.items()):
        raise OutcomeAccessError(f'outcomes for {trk.match_id}: event / pass inputs changed while being read')
    return events, offsets, provenance


def join(trk, moments: Sequence, in_play: np.ndarray, states: np.ndarray, access: OutcomeAccess,
         spec: OutcomeSpec = OutcomeSpec(), events: Optional[Sequence[Mapping[str, object]]] = None,
         offsets: Optional[Mapping[int, float]] = None,
         provenance: Optional[Mapping[str, Optional[str]]] = None) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
    """{moment key: labels} and accounting. Loads events / offsets itself unless given.

    Given events and offsets are for synthetic tracking (tests) or must come with the ``provenance``
    digests of the snapshot they were read from (``join_at`` passes its single snapshot's)."""
    require(access, trk.match_id)
    _check_provenance(trk, moments, access)
    shots, dropped, provenance = [], 0, dict(provenance or {})
    if spec.shot_h is not None:
        if events is None or offsets is None:
            events, offsets, provenance = _load_inputs(trk, access, events, offsets)
        elif not provenance and trk.provider != 'synthetic':
            raise OutcomeAccessError(f'outcomes for {trk.match_id}: events / offsets supplied for real tracking '
                                     'without the provenance of the snapshot they were read from')
        shots, dropped = Ev._shot_times(trk, events, offsets)
    ends = _period_ends(trk)
    lab = {m.key(): _labels_for(trk, m, in_play, states, shots, ends, spec) for m in moments}
    info = {'shot_events': len(shots), 'shot_events_unsynced': dropped, 'outcome_inputs': provenance,
            'event_offsets_s': dict(offsets or {}), 'accounting': _accounting(lab, spec)}
    if spec.shot_h is not None:
        info['shot_caveat'] = Ev.SHOT_CLOCK_CAVEAT
    return lab, info


def _accounting(labels: Mapping[str, Mapping[str, object]], spec: OutcomeSpec) -> Dict[str, Dict[str, int]]:
    """Per outcome: counts of positives, negatives and each exclusion reason (censoring / unknown)."""
    reason_key = {'box_entry': 'box_entry_reason', 'regain': 'regain_reason', 'shot': 'shot_reason'}
    out = {}
    for name in spec.names():
        rk = reason_key[name.rsplit('_', 1)[0]]
        c = Counter()
        for lab in labels.values():
            v = lab.get(name)
            c['positive' if v == 1 else 'negative' if v == 0 else f'excluded:{lab.get(rk, "unknown")}'] += 1
        out[name] = dict(c)
    return out


def join_at(trk, starts: Sequence[Tuple[int, str]], in_play: np.ndarray, states: np.ndarray,
            access: OutcomeAccess, spec: OutcomeSpec = OutcomeSpec(),
            events: Optional[Sequence[Mapping[str, object]]] = None,
            offsets: Optional[Mapping[int, float]] = None) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
    """Guarded labels for windows that start at given ``(row, attacking team)`` pairs, with event rows.

    Same rules and guard as ``join`` (``require`` first, provenance, strict tick windows). Each start
    gets the labels plus ``regain_row`` (first defending-team holder row in the regain window, or
    None) and ``entry_row`` (None unless a box entry), and ``excluded`` (None, or the reason). A start
    before its period's direction evidence gets no labels, null event rows and
    ``excluded='direction_unknown'``. Rows must be integer rows of this tracking (validated, with the
    tracking provenance, before any work). Keys are ``"<match>|<row>|<team>"``.
    """
    from ..moments import Moment, direction_evidence, other, team_directions
    require(access, trk.match_id)
    n = len(trk.t)
    checked = []
    for row, team in starts:                              # validate every start before any work
        if isinstance(row, (bool, np.bool_)) or not isinstance(row, (int, np.integer)) or not 0 <= int(row) < n:
            raise ValueError(f'start row must be an integer row of this tracking (0..{n - 1}), not {row!r}')
        if team not in ('home', 'away'):
            raise ValueError(f'team must be home or away, not {team!r}')
        checked.append((int(row), team))
    _check_provenance(trk, [], access)                            # tracking provenance even if every start is unknown
    ev = direction_evidence(trk)
    dirs, since = team_directions(trk, ev), {p: r for p, (r, _) in ev.items()}
    moments, unknown = [], []
    for row, team in checked:
        per = int(trk.period[row])
        if per not in since or row < since[per]:
            unknown.append((row, team))
            continue
        moments.append(Moment(match_id=trk.match_id, idx=row, period=per, t=float(trk.t[row]), holder_col=-1,
                              holder_id='', team=team, defending=other(team), direction=dirs[(per, team)],
                              lags=(), strata=()))
    by_team: Dict[str, list] = {}
    for m in moments:
        by_team.setdefault(m.team, []).append(m)
    out: Dict[str, Dict[str, object]] = {}
    per_team: Dict[str, object] = {}
    provenance: Dict[str, Optional[str]] = {}
    if spec.shot_h is not None and by_team and (events is None or offsets is None):
        events, offsets, provenance = _load_inputs(trk, access, events, offsets)   # one snapshot, both teams
    for team, ms in by_team.items():
        lab, per_team[team] = join(trk, ms, in_play, states, access, spec, events, offsets, provenance)
        for m in ms:
            rec = dict(lab[m.key()])
            if spec.regain_h is not None:
                rows = _window_rows(trk, m.idx, spec.regain_h)
                r = _first(_defending_holder(trk, rows, states, m.defending), rows)
                rec['regain_row'] = None if rec.get(f'regain_{spec.regain_h:g}s') is None else r
            rec.setdefault('entry_row', None)
            rec['excluded'] = None
            out[f'{trk.match_id}|{m.idx}|{team}'] = rec
    for row, team in unknown:
        out[f'{trk.match_id}|{row}|{team}'] = ({name: None for name in spec.names()}
                                              | {'regain_row': None, 'entry_row': None, 'excluded': 'direction_unknown',
                                                 'reason': 'direction_unknown'})
    return out, {'per_team': per_team, 'direction_unknown': len(unknown), 'outcome_inputs': provenance}
