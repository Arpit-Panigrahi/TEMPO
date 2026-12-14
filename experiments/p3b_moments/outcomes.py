"""Outcomes for P3b, joined to moments only at the end (``join``).

``turnover_3s`` (primary): the carrier's team loses possession within 3 s after t*.
``completion`` (secondary): the pass's own P2 outcome (complete = 1, incomplete = 0).

Possession events (results/p3b_plan.md, "Outcome") are provider events that show a team
playing the ball. Each event is mapped to a tracking row by the P2 frame clock; its time in
the tracking clock is that row's time plus the period clock offset estimated outcome-blind
in ``moments.period_offsets``.

Loss time L for a moment (all candidates must come after the pass in stream order and lie in
the same period):

(a) the pass itself is incomplete: the time of its end frame (P2 ``end_index``);
(b) the first later possession event of the opposing team;
(c) a later pass by the carrier's team that is incomplete: the time of its end frame.

``turnover_3s = 1`` iff L <= t(t*) + 3 s. If no loss is found by then:

* the window runs past the end of the period -> excluded, ``period_end``;
* the pass's own outcome is ``unknown`` -> excluded, ``outcome_unknown`` (the stream cannot
  say whether possession was kept);
* otherwise ``turnover_3s = 0``.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
import math
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from experiments.p3_pass_robustness.paths import cache_dir

HORIZON_S = 3.0
EVENTS_CACHE_VERSION = 1

METRICA_POSSESSION = {'PASS', 'BALL LOST', 'BALL OUT', 'RECOVERY', 'SHOT', 'SET PIECE', 'CARRY'}
IDSSE_POSSESSION = ('Play', 'ShotAtGoal', 'OtherBallAction', 'BallClaiming', 'ThrowIn', 'FreeKick',
                    'GoalKick', 'CornerKick', 'Penalty')  # KickOff: restart after a goal or break, not a loss


# ---------------------------------------------------------------- event extraction (cached) ---

def metrica_possession_team(fields: Mapping[str, str]) -> Optional[str]:
    """Team in possession shown by a Metrica event, or None if the event shows no possession."""
    typ = (fields.get('Type') or '').strip().upper()
    sub = (fields.get('Subtype') or '').strip().upper()
    team = (fields.get('Team') or '').strip().lower()
    if typ not in METRICA_POSSESSION or team not in ('home', 'away'):
        return None
    if typ == 'SET PIECE' and 'KICK OFF' in sub:
        return None
    return team


def idsse_possession_team(raw: Mapping[str, str], role_of_team: Mapping[str, str]) -> Optional[str]:
    """Team in possession shown by a DFL event, or None."""
    tag = raw.get('__child_tag__')
    if tag == 'TacklingGame':
        if raw.get('TacklingGame.PossessionChange') != 'true':
            return None
        return role_of_team.get(raw.get('TacklingGame.WinnerTeam', ''))
    if tag not in IDSSE_POSSESSION:
        return None
    team = raw.get(f'{tag}.Team') or raw.get(f'{tag}.Play.Team') or raw.get(f'{tag}.ShotAtGoal.Team')
    return role_of_team.get(team or '')


def _events_path(match_id: str):
    return cache_dir() / f'p3b_events_{match_id}.json'


def extract_events(match_id: str) -> Dict[str, object]:
    """Load one match (hash-verified) and cache its event stream with possession teams and rows."""
    path = _events_path(match_id)
    if path.exists() and json.loads(path.read_text(encoding='utf-8')).get('version') == EVENTS_CACHE_VERSION:
        return {'match_id': match_id, 'status': 'cached'}
    from v2.data import matches as M
    from v2.data import passes as P
    from v2.data.sources import get_source
    src = get_source(match_id)
    match = M.load(src)
    clock = P.FrameClock.from_match(match.keys, match.timestamps)
    out: List[Dict[str, object]] = []
    if src.provider == 'idsse':
        from v2.data.providers.idsse import discover_idsse_files, parse_match_information
        info = parse_match_information(discover_idsse_files(src.directory(), match_id).match_info)
        role = {info['home_team_id']: 'home', info['away_team_id']: 'away'}
        evs = sorted((e for e in match.events if e.semantic_status != 'invalid_source'
                      and e.start.source_timestamp_s is not None
                      and 'deleted_source_event' not in e.semantic_reasons
                      and P._raw(e).get('__child_tag__') != 'Delete'),
                     key=lambda e: (e.start.period, e.start.source_timestamp_s))
        for e in evs:
            raw = P._raw(e)
            s = clock.sync(e.start.period, e.start.source_timestamp_s, None, 0.5)
            out.append({'event_id': e.event_id, 'period': int(e.start.period), 'row': s.index,
                        'kind': raw.get('__child_tag__', ''), 'team': idsse_possession_team(raw, role)})
    else:
        if src.provider == 'metrica_epts':
            from v2.data.providers.metrica_epts import epts_csv_fields
            home = match.provenance['home_team_id']
            get = lambda ev: epts_csv_fields(ev, home)  # noqa: E731
        else:
            get = P._raw
        for e in match.events:
            if e.semantic_status == 'invalid_source':
                continue
            f = get(e)
            per = P._int(f.get('Period'))
            if per is None or per < 1:
                continue
            s = clock.sync(per, P._num(f.get('Start Time [s]')), P._int(f.get('Start Frame')), 0.5,
                           match.timestamps)
            out.append({'event_id': e.event_id, 'period': per, 'row': s.index,
                        'kind': f"{f.get('Type', '')}/{f.get('Subtype', '')}",
                        'team': metrica_possession_team(f)})
    path.write_text(json.dumps({'version': EVENTS_CACHE_VERSION, 'match_id': match_id, 'events': out}),
                    encoding='utf-8')
    return {'match_id': match_id, 'status': 'extracted', 'events': len(out)}


def extract_all(match_ids: Sequence[str], workers: int = 4) -> List[Dict[str, object]]:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(extract_events, match_ids))


def load_events(match_id: str) -> List[Dict[str, object]]:
    return json.loads(_events_path(match_id).read_text(encoding='utf-8'))['events']


# ----------------------------------------------------------------------------- labelling ---

def other(team: str) -> str:
    return 'away' if team == 'home' else 'home'


def turnover_label(*, pass_event_id: str, team: str, period: int, outcome: str, end_time: Optional[float],
                   tstar_time: float, period_end_time: float, events: Sequence[Mapping[str, object]],
                   event_time: Mapping[str, float], later_own_incomplete_end_times: Iterable[float],
                   horizon_s: float = HORIZON_S) -> Tuple[Optional[int], str, Optional[float]]:
    """(label, reason, loss_time) for one moment. Pure function of its arguments.

    ``events`` is the match's ordered event stream; ``event_time`` maps event_id -> tracking-clock
    time (offset applied) for events that sync to a row.
    """
    deadline = tstar_time + horizon_s
    cands: List[float] = []
    if outcome == 'incomplete' and end_time is not None and math.isfinite(end_time):
        cands.append(float(end_time))
    cands.extend(float(x) for x in later_own_incomplete_end_times if x is not None and math.isfinite(x))
    after = False
    for e in events:
        if not after:
            after = e['event_id'] == pass_event_id
            continue
        if int(e['period']) != period:
            break
        if e['team'] == other(team) and e['event_id'] in event_time:
            cands.append(float(event_time[e['event_id']]))
            break
    loss = min(cands) if cands else None
    if loss is not None and loss <= deadline:
        return 1, 'loss_within_horizon', loss
    if deadline > period_end_time:
        return None, 'period_end', loss
    if outcome not in ('complete', 'incomplete'):
        return None, 'outcome_unknown', loss
    return 0, 'no_loss_within_horizon', loss


def completion_label(outcome: str) -> Optional[int]:
    return {'complete': 1, 'incomplete': 0}.get(outcome)


def join(trk, moments: Sequence, pass_rows: Sequence[Mapping[str, object]], events: Sequence[Mapping[str, object]],
         offsets: Mapping[int, float]) -> Dict[str, Dict[str, object]]:
    """Outcome labels for every moment of one match: key -> {turnover_3s, reason, completion, ...}.

    This is the only place where outcome, end and next-event fields are read.
    """
    period_end = {}
    for p in sorted(set(int(x) for x in trk.period)):
        idx = (trk.period == p).nonzero()[0]
        period_end[p] = float(trk.t[idx[-1]])

    def clock(row, period):
        return None if row is None else float(trk.t[int(row)]) + float(offsets.get(int(period), 0.0))

    ev_time = {e['event_id']: clock(e['row'], e['period']) for e in events if e['row'] is not None}
    by_id = {str(r['event_id']): (i, r) for i, r in enumerate(pass_rows)}
    out: Dict[str, Dict[str, object]] = {}
    for m in moments:
        i, r = by_id[m.event_id]
        later = [clock(q['end_index'], q['period']) for q in pass_rows[i + 1:]
                 if int(q['period']) == m.period and q['team'] == m.team and q['outcome'] == 'incomplete'
                 and q.get('end_index') is not None]
        end_time = clock(r.get('end_index'), m.period)
        lab, reason, loss = turnover_label(
            pass_event_id=m.event_id, team=m.team, period=m.period, outcome=r['outcome'], end_time=end_time,
            tstar_time=float(trk.t[m.tstar_idx]), period_end_time=period_end[m.period], events=events,
            event_time=ev_time, later_own_incomplete_end_times=later)
        out[m.key()] = {'turnover_3s': lab, 'turnover_reason': reason,
                        'loss_after_tstar_s': None if loss is None else loss - float(trk.t[m.tstar_idx]),
                        'completion': completion_label(r['outcome']), 'outcome': r['outcome']}
    return out
