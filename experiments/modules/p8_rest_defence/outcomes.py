"""P8 outcomes through the core outcome library (results/p8_plan.md, "Outcomes"). Guarded.

For a moment m (in-possession team A, opponent B, tau = t):

* **Censoring:** m is excluded from every outcome (``period_end``) iff tau + 15 s is after its
  period's last tracking row (core ``windows.censored``); it depends on tau only.
* ``turnover_5s``: D is the first row in ``(tau, tau + 5 s]`` (core ``window_rows``) whose committed
  holder is a B player; 1 iff D exists. It is checked against the core ``regain_5s`` label.
* ``danger_after_turnover`` (PRIMARY, defined only if ``turnover_5s = 1``): the core ``box_entry``
  (possession maintained) and ``shot`` labels with horizon 10 s, evaluated on a **reference moment
  at row D with B attacking**. B entering A's box before any A holder row, or a B shot in
  ``(tau_D, tau_D + 10 s]``.
* ``turnover_then_danger``: turnover and danger (0 when there is no turnover).
* ``episode``: ``match|D``. Moments sharing a turnover row share their danger label.

**Exploratory (``post_*``; information after t).** ``exploratory_keys`` / ``exploratory`` give the
opponent's RTON safe-option count at row D, anchored on the B holder committed there. They take an
``OutcomeAccess`` and are never part of a feature row or a model.
"""
from __future__ import annotations

from collections import Counter
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from experiments.core import moments as Mo
from experiments.core.features import rton as Rb
from experiments.core.guards.devmode import OutcomeAccess, require
from experiments.core.outcomes import events as Ev
from experiments.core.outcomes.labels import OutcomeSpec, join
from experiments.core.outcomes.windows import censored, first, period_ends, window_rows

TURNOVER_H, DANGER_H, CENSOR_SPAN = 5.0, 10.0, 15.0
PRIMARY = 'danger_after_turnover'
JOINT = 'turnover_then_danger'
TURNOVER = 'turnover_5s'
Y_COLS = (PRIMARY, JOINT, TURNOVER)
POST_PREFIX = 'post_'
POST_COLUMNS = ('post_opp_n_safe', 'post_opp_n_safe_fwd')
OUTCOME_COLUMNS = Y_COLS + ('turnover_row', 'turnover_after_s', 'turnover_via_dead', 'episode',
                            'danger_box_entry', 'danger_shot', 'censor_reason') + POST_COLUMNS


def flip(direction: str) -> str:
    return 'right_to_left' if direction == 'left_to_right' else 'left_to_right'


def turnover_row(trk, m, states: np.ndarray, h: float = TURNOVER_H) -> Optional[int]:
    """First row in (tau, tau + h] whose committed holder plays for the opponent (m.defending)."""
    rows = window_rows(trk, m.idx, h)
    teams = np.asarray(trk.player_team)
    s = states[rows]
    return first((s >= 0) & (teams[np.clip(s, 0, None)] == m.defending), rows)


def reference(trk, m, d: int, states: np.ndarray) -> Mo.Moment:
    """The moment at row d with the opponent B attacking (input to the core label functions)."""
    s = int(states[d])
    return Mo.Moment(match_id=m.match_id, idx=int(d), period=int(trk.period[d]), t=float(trk.t[d]), holder_col=s,
                     holder_id=trk.player_ids[s], team=m.defending, defending=m.team, direction=flip(m.direction),
                     lags=(), strata=())


def _censored_label() -> Dict[str, object]:
    return {PRIMARY: None, JOINT: None, TURNOVER: None, 'turnover_row': None, 'turnover_after_s': None,
            'turnover_via_dead': None, 'episode': None, 'danger_box_entry': None, 'danger_shot': None,
            'censor_reason': 'period_end'}


def label(trk, moments: Sequence, in_play: np.ndarray, states: np.ndarray, access: OutcomeAccess,
          events: Optional[Sequence[Mapping[str, object]]] = None,
          offsets: Optional[Mapping[int, float]] = None) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
    """{moment key: labels} and accounting. Loads events / offsets itself unless given (tests)."""
    require(access, trk.match_id)
    if events is None:
        events = Ev.load_events(trk.match_id, access)
    if offsets is None:
        offsets = Ev.period_offsets(trk, Ev.load_passes(trk.match_id, access))
    ends = period_ends(trk)
    keep = [m for m in moments if not censored(m.t, CENSOR_SPAN, m.period, ends)]
    core_regain, _ = join(trk, keep, in_play, states, access, OutcomeSpec(box_entry_h=None, regain_h=TURNOVER_H, shot_h=None),
                          events, offsets)
    rows: Dict[str, Optional[int]] = {}
    refs: Dict[int, Mo.Moment] = {}
    for m in keep:
        d = turnover_row(trk, m, states)
        if (d is not None) != (core_regain[m.key()]['regain_5s'] == 1):
            raise AssertionError(f'{m.key()}: turnover row disagrees with the core regain label')
        rows[m.key()] = d
        if d is not None and d not in refs:
            refs[d] = reference(trk, m, d, states)
    after, info = join(trk, list(refs.values()), in_play, states, access,
                       OutcomeSpec(box_entry_h=DANGER_H, regain_h=None, shot_h=DANGER_H), events, offsets)
    out: Dict[str, Dict[str, object]] = {}
    for m in moments:
        if m.key() not in rows:
            out[m.key()] = _censored_label()
            continue
        d = rows[m.key()]
        if d is None:
            out[m.key()] = {PRIMARY: None, JOINT: 0, TURNOVER: 0, 'turnover_row': None, 'turnover_after_s': None,
                            'turnover_via_dead': None, 'episode': None, 'danger_box_entry': None,
                            'danger_shot': None, 'censor_reason': None}
            continue
        a = after[refs[d].key()]
        box, shot = a[f'box_entry_{DANGER_H:g}s'], a[f'shot_{DANGER_H:g}s']
        danger = int(box == 1 or shot == 1)
        out[m.key()] = {PRIMARY: danger, JOINT: danger, TURNOVER: 1, 'turnover_row': int(d),
                        'turnover_after_s': float(trk.t[d]) - m.t,
                        'turnover_via_dead': bool((~in_play[m.idx + 1:d]).any()),
                        'episode': f'{m.match_id}|{d}', 'danger_box_entry': int(box == 1), 'danger_shot': int(shot == 1),
                        'censor_reason': None}
    info = {**info, 'accounting': accounting(out), 'distinct_turnovers': len(refs)}
    return out, info


def accounting(labels: Mapping[str, Mapping[str, object]]) -> Dict[str, object]:
    c = Counter()
    eps, pos_eps = set(), set()
    for lab in labels.values():
        if lab[TURNOVER] is None:
            c['excluded:period_end'] += 1
            continue
        c['uncensored'] += 1
        if lab[TURNOVER] == 1:
            c['turnover'] += 1
            c['turnover_via_dead'] += int(bool(lab['turnover_via_dead']))
            c['danger'] += lab[PRIMARY]
            eps.add(lab['episode'])
            if lab[PRIMARY] == 1:
                pos_eps.add(lab['episode'])
    return {**dict(c), 'episodes': len(eps), 'danger_episodes': len(pos_eps)}


# ----------------------------------------------------------------------------- exploratory ---
def exploratory_tasks(trk, labels: Mapping[str, Mapping[str, object]], states: np.ndarray,
                      access: OutcomeAccess) -> List[Tuple[int, str]]:
    """Distinct (row D, opponent holder id) option-set tasks for the exploratory count."""
    require(access, trk.match_id)
    rows = sorted({int(v['turnover_row']) for v in labels.values() if v.get(TURNOVER) == 1})
    return [(d, trk.player_ids[int(states[d])]) for d in rows]


def exploratory(trk, moments: Sequence, labels: Mapping[str, Mapping[str, object]], states: np.ndarray,
                get: Callable[[int, str], Optional[dict]], access: OutcomeAccess) -> Dict[str, Dict[str, float]]:
    """{moment key: post_* counts} for turnover moments, from option sets ``get(row, holder)``.

    EXPLORATORY: uses information after t; never a feature, never a model input.
    """
    require(access, trk.match_id)
    out = {}
    for m in moments:
        lab = labels.get(m.key())
        if not lab or lab.get(TURNOVER) != 1:
            continue
        d = int(lab['turnover_row'])
        holder = trk.player_ids[int(states[d])]
        opts = get(d, holder)
        if opts is None:
            raise KeyError(f'exploratory option set missing: {trk.match_id} row {d} holder {holder}')
        c = Rb.counts(trk, d, holder, flip(m.direction), opts)
        out[m.key()] = {'post_opp_n_safe': float(c['n_safe']), 'post_opp_n_safe_fwd': float(c['n_safe_fwd'])}
    return out
