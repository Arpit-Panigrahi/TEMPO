"""Per-match pass tables that link each pass event to tracking frames and an outcome (P2).

The module is provider-agnostic. Provider extractors (``idsse_candidates``,
``metrica_csv_candidates``, ``metrica_epts_candidates``) turn a canonical V2 ``Match`` into
``PassCandidate`` records using only the provider's own labels. ``build_pass_table`` then
maps event clocks onto tracking frames with explicit tolerances and adds attacking-direction
coordinates.

Rules:

* ``outcome`` is ``complete``, ``incomplete`` or ``unknown``. An outcome the provider does not
  state stays ``unknown``; it is never coerced to ``incomplete``.
* Sync never crosses a period boundary. ``sync_quality`` is ``exact`` (the event identifies a
  tracking frame to within ``EXACT_TOLERANCE_S``), ``nearest_within_tolerance`` (the nearest
  frame of the same period is within ``tolerance_s``), or ``failed`` (no frame is assigned).
* Coordinates are metres with a lower-left origin, in the same fixed frame as ``Match.xy``.
  ``*_att`` columns are rotated so the passer's team attacks left to right.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from v2.contracts.tracking import transform_direction

EXACT_TOLERANCE_S = 1e-3  # 1 ms: the resolution of the coarsest event clock (IDSSE ISO 8601)
DEFAULT_TOLERANCE_S = 0.02  # half a frame at 25 Hz
TOLERANCE_EPS_S = 1e-9  # both thresholds are inclusive; absorbs float rounding of clock arithmetic
OUTCOMES = ('complete', 'incomplete', 'unknown')
SYNC_STATES = ('exact', 'nearest_within_tolerance', 'failed')
DIRECTIONS = ('left_to_right', 'right_to_left', 'unknown')
MIN_PLAYERS_FOR_DIRECTION = 7
_FLIP = {'left_to_right': 'right_to_left', 'right_to_left': 'left_to_right'}

XY = Optional[Tuple[float, float]]


@dataclass(frozen=True)
class PassCandidate:
    """A pass attempt as the provider labels it, before frame sync."""
    event_id: str
    period: int
    team: str  # 'home' | 'away'
    passer_id: Optional[str]
    outcome: str
    outcome_source: str  # provider label the outcome was read from
    kind: str
    pass_evidence: str  # 'explicit': the provider labels it a pass (the only value P2 emits)
    start_time_s: Optional[float]
    start_frame_id: Optional[int] = None
    end_time_s: Optional[float] = None
    end_frame_id: Optional[int] = None
    start_xy: XY = None
    end_xy: XY = None
    end_source: str = 'provider'
    receiver_id: Optional[str] = None
    intended_receiver_id: Optional[str] = None

    def __post_init__(self):
        if self.outcome not in OUTCOMES:
            raise ValueError(f'invalid outcome {self.outcome!r}')
        if self.team not in ('home', 'away'):
            raise ValueError(f'invalid team {self.team!r}')
        if type(self.period) is not int or self.period < 1:
            raise ValueError('invalid period')
        if self.receiver_id is not None and self.outcome != 'complete':
            raise ValueError('receiver_id is only known for complete passes')


@dataclass(frozen=True)
class PassRow:
    match_id: str
    period: int
    event_id: str
    team: str
    passer_id: Optional[str]
    receiver_id: Optional[str]
    intended_receiver_id: Optional[str]
    kind: str
    pass_evidence: str
    outcome: str
    outcome_source: str
    release_frame: Optional[int]  # provider frame id
    release_index: Optional[int]  # row in Match arrays
    release_dt_s: Optional[float]  # tracking time minus event time
    sync_quality: str
    end_frame: Optional[int]
    end_index: Optional[int]
    end_dt_s: Optional[float]
    end_sync: str
    end_source: str
    start_xy: XY
    end_xy: XY
    attack_direction: str
    start_xy_att: XY
    end_xy_att: XY
    release_ball_dist_m: Optional[float]  # tracked ball to event start location at release


@dataclass(frozen=True)
class SyncResult:
    status: str
    index: Optional[int] = None
    frame_id: Optional[int] = None
    delta_s: Optional[float] = None


@dataclass
class FrameClock:
    """Per-period view of a match clock for event-to-frame sync."""
    periods: Dict[int, Tuple[np.ndarray, np.ndarray, np.ndarray]] = field(default_factory=dict)
    lookup: Dict[Tuple[int, int], int] = field(default_factory=dict)

    @classmethod
    def from_match(cls, keys: Sequence[Tuple[int, int]], times: np.ndarray) -> 'FrameClock':
        keys = list(keys)
        times = np.asarray(times, dtype=float)
        periods = np.array([k[0] for k in keys], dtype=int)
        out = cls()
        for p in sorted(set(periods.tolist())):
            idx = np.flatnonzero(periods == p)
            fids = np.array([keys[i][1] for i in idx], dtype=np.int64)
            order = np.argsort(times[idx], kind='stable')
            out.periods[p] = (times[idx][order], idx[order], fids[order])
        out.lookup = {k: i for i, k in enumerate(keys)}
        return out

    def sync(self, period: int, time_s: Optional[float], frame_id: Optional[int] = None,
             tolerance_s: float = DEFAULT_TOLERANCE_S, times: Optional[np.ndarray] = None) -> SyncResult:
        """Map an event clock (and optional provider frame id) to a frame of the same period."""
        if tolerance_s <= 0 or not math.isfinite(tolerance_s):
            raise ValueError('tolerance_s must be positive and finite')
        if period not in self.periods:
            return SyncResult('failed')
        ptimes, pidx, pfids = self.periods[period]
        if frame_id is not None:
            i = self.lookup.get((period, frame_id))
            if i is not None:
                t_frame = float(ptimes[np.searchsorted(pidx, i)]) if times is None else float(times[i])
                if time_s is None:
                    return SyncResult('exact', i, frame_id, None)
                delta = t_frame - time_s
                if abs(delta) <= EXACT_TOLERANCE_S + TOLERANCE_EPS_S:
                    return SyncResult('exact', i, frame_id, delta)
        if time_s is None or not math.isfinite(time_s):
            return SyncResult('failed')
        j = int(np.searchsorted(ptimes, time_s))
        best = [k for k in (j - 1, j) if 0 <= k < len(ptimes)]
        k = min(best, key=lambda q: abs(ptimes[q] - time_s))
        delta = float(ptimes[k] - time_s)
        if abs(delta) <= EXACT_TOLERANCE_S + TOLERANCE_EPS_S:
            return SyncResult('exact', int(pidx[k]), int(pfids[k]), delta)
        if abs(delta) <= tolerance_s + TOLERANCE_EPS_S:
            return SyncResult('nearest_within_tolerance', int(pidx[k]), int(pfids[k]), delta)
        return SyncResult('failed', None, None, delta)


def infer_directions(match) -> Dict[Tuple[int, str], Tuple[str, str]]:
    """Attacking direction per (period, team) as (direction, source).

    Declared directions on the match win. If only one team's direction is declared, it is
    kept and the other team attacks the opposite way. Otherwise the team whose outfield
    centroid is further left at the first frame of a period with enough tracked players per
    team is taken to attack left to right (teams start in their own halves at kick-off).
    """
    teams = [p.team_id for p in match.players]
    home = np.array([t == 'home' for t in teams])
    away = np.array([t == 'away' for t in teams])
    periods = np.array([k[0] for k in match.keys], dtype=int)
    out: Dict[Tuple[int, str], Tuple[str, str]] = {}
    for p in sorted(set(periods.tolist())):
        declared = {t: match.directions.get((p, t), 'unknown') for t in ('home', 'away')}
        known = {t: d for t, d in declared.items() if d in _FLIP}
        if known:
            for t in ('home', 'away'):
                if t in known:
                    out[(p, t)] = (known[t], 'declared')
                else:
                    other = 'away' if t == 'home' else 'home'
                    out[(p, t)] = (_FLIP[known[other]], 'derived_from_declared_opponent')
            continue
        idx = np.flatnonzero(periods == p)
        found = None
        for i in idx[:250]:  # first 10 s at 25 Hz
            v = match.valid[i, :-1]
            if (v & home).sum() >= MIN_PLAYERS_FOR_DIRECTION and (v & away).sum() >= MIN_PLAYERS_FOR_DIRECTION:
                hx = float(match.xy[i, :-1][v & home, 0].mean())
                ax = float(match.xy[i, :-1][v & away, 0].mean())
                if hx != ax:
                    found = 'left_to_right' if hx < ax else 'right_to_left'
                break
        for t in ('home', 'away'):
            if found is None:
                out[(p, t)] = ('unknown', 'not_inferable')
            else:
                d = found if t == 'home' else ('right_to_left' if found == 'left_to_right' else 'left_to_right')
                out[(p, t)] = (d, 'inferred_period_start_centroid')
    return out


def _att(xy: XY, direction: str, length: float, width: float) -> XY:
    if xy is None or direction == 'unknown':
        return None
    a = transform_direction(np.array(xy, dtype=float), direction, length, width)
    return (float(a[0]), float(a[1]))


def _ball_xy(match, index: Optional[int]) -> XY:
    if index is None or not match.valid[index, -1]:
        return None
    return (float(match.xy[index, -1, 0]), float(match.xy[index, -1, 1]))


def build_pass_table(match, candidates: Iterable[PassCandidate],
                     tolerance_s: float = DEFAULT_TOLERANCE_S,
                     directions: Optional[Mapping[Tuple[int, str], Tuple[str, str]]] = None) -> Tuple[PassRow, ...]:
    """Sync candidates to tracking frames and return one immutable row per pass."""
    clock = FrameClock.from_match(match.keys, match.timestamps)
    times = np.asarray(match.timestamps, dtype=float)
    dirs = dict(directions) if directions is not None else infer_directions(match)
    rows: List[PassRow] = []
    for c in candidates:
        rel = clock.sync(c.period, c.start_time_s, c.start_frame_id, tolerance_s, times)
        if c.end_time_s is None and c.end_frame_id is None:
            end = SyncResult('failed')
        else:
            end = clock.sync(c.period, c.end_time_s, c.end_frame_id, tolerance_s, times)
        if end.index is not None and rel.index is not None and end.index < rel.index:
            end = SyncResult('failed', None, None, end.delta_s)  # never end before release
        end_xy = c.end_xy
        end_source = c.end_source
        if end_xy is None and end.index is not None:
            end_xy = _ball_xy(match, end.index)
            end_source = f'{c.end_source}+tracked_ball' if end_xy is not None else c.end_source
        direction = dirs.get((c.period, c.team), ('unknown', 'not_inferable'))[0]
        ball = _ball_xy(match, rel.index)
        dist = (None if ball is None or c.start_xy is None
                else float(math.hypot(ball[0] - c.start_xy[0], ball[1] - c.start_xy[1])))
        rows.append(PassRow(
            match_id=match.match_id, period=c.period, event_id=c.event_id, team=c.team,
            passer_id=c.passer_id, receiver_id=c.receiver_id, intended_receiver_id=c.intended_receiver_id,
            kind=c.kind, pass_evidence=c.pass_evidence, outcome=c.outcome, outcome_source=c.outcome_source,
            release_frame=rel.frame_id, release_index=rel.index, release_dt_s=rel.delta_s,
            sync_quality=rel.status,
            end_frame=end.frame_id, end_index=end.index, end_dt_s=end.delta_s, end_sync=end.status,
            end_source=end_source, start_xy=c.start_xy, end_xy=end_xy, attack_direction=direction,
            start_xy_att=_att(c.start_xy, direction, match.pitch_length_m, match.pitch_width_m),
            end_xy_att=_att(end_xy, direction, match.pitch_length_m, match.pitch_width_m),
            release_ball_dist_m=dist,
        ))
    return tuple(rows)


def summarize(rows: Sequence[PassRow]) -> Dict[str, object]:
    n = len(rows)
    by = {o: sum(r.outcome == o for r in rows) for o in OUTCOMES}
    sync = {s: sum(r.sync_quality == s for r in rows) for s in SYNC_STATES}
    dists = [r.release_ball_dist_m for r in rows if r.release_ball_dist_m is not None]
    return {
        'passes': n,
        **by,
        'explicit': sum(r.pass_evidence == 'explicit' for r in rows),
        'sync': sync,
        'sync_failure_rate': (sync['failed'] / n) if n else 0.0,
        'end_sync_failed': sum(r.end_sync == 'failed' for r in rows),
        'median_release_ball_dist_m': float(np.median(dists)) if dists else None,
        'direction_unknown': sum(r.attack_direction == 'unknown' for r in rows),
    }


def rows_as_dicts(rows: Iterable[PassRow]) -> List[Dict[str, object]]:
    return [asdict(r) for r in rows]


# --------------------------------------------------------------------------------------------
# Provider extractors. Each reads only the provider's own labels from Event.raw.
# --------------------------------------------------------------------------------------------

def _raw(event) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in event.raw:
        out.setdefault(k, v)
    return out


def _num(text: Optional[str]) -> Optional[float]:
    if text is None or text.strip() == '' or text.strip().lower() == 'nan':
        return None
    x = float(text)
    return x if math.isfinite(x) else None


def _int(text: Optional[str]) -> Optional[int]:
    x = _num(text)
    return None if x is None else int(x)


# ---- IDSSE / DFL -----------------------------------------------------------------------------

IDSSE_OUTCOMES = {
    'successfullyCompleted': 'complete',  # reached a team-mate
    'unsuccessful': 'incomplete',
    # 'successful' (rare) is not documented as reaching a team-mate: kept unknown.
}
IDSSE_SET_PIECES = ('KickOff', 'FreeKick', 'CornerKick', 'ThrowIn', 'GoalKick', 'Penalty')


def _idsse_play(raw: Dict[str, str]) -> Optional[Tuple[str, str, List[str]]]:
    """Return (attribute prefix, kind, sub tags) for an event holding a Play, else None."""
    child = raw.get('__child_tag__')
    if child == 'Play':
        return 'Play.', 'open_play', []
    if child in IDSSE_SET_PIECES and f'{child}.Play.Player' in raw:
        return f'{child}.Play.', child, []
    return None


def idsse_candidates(match, team_ids: Optional[Mapping[str, str]] = None,
                     tolerance_s: float = DEFAULT_TOLERANCE_S) -> List[PassCandidate]:
    """Pass and cross attempts (DFL ``Play`` events) from an IDSSE match.

    DFL raw events carry no end time or end location, so the end is the next event of the same
    period that is not a ``<Delete/>`` record and that syncs to a frame within ``tolerance_s``;
    the end location is the tracked ball there.
    """
    team_ids = dict(team_ids or {})
    role_of_team = {v: k for k, v in team_ids.items()}
    person_role = {p.source_label: p for p in match.players}
    events = sorted((e for e in match.events if e.semantic_status != 'invalid_source'
                     and e.start.source_timestamp_s is not None),
                    key=lambda e: (e.start.period, e.start.source_timestamp_s))
    events = [e for e in events if 'deleted_source_event' not in e.semantic_reasons
              and _raw(e).get('__child_tag__') != 'Delete']
    clock = FrameClock.from_match(match.keys, match.timestamps)
    synced = [clock.sync(e.start.period, e.start.source_timestamp_s, None, tolerance_s).status != 'failed'
              for e in events]
    out: List[PassCandidate] = []
    for n, ev in enumerate(events):
        raw = _raw(ev)
        play = _idsse_play(raw)
        if play is None:
            continue
        prefix, kind, _ = play
        if prefix == 'Play.':
            sub = raw.get('__sub_tag__', '')
            if sub == 'Cross':
                kind = 'cross'
            elif sub == 'Pass':
                kind = 'pass'
        passer = raw.get(prefix + 'Player') or None
        p = person_role.get(passer) if passer else None
        team = p.team_id if p is not None else role_of_team.get(raw.get(prefix + 'Team', ''))
        if team not in ('home', 'away'):
            continue
        evaluation = raw.get(prefix + 'Evaluation', '')
        outcome = IDSSE_OUTCOMES.get(evaluation, 'unknown')
        recipient = raw.get(prefix + 'Recipient') or None
        rec_player = person_role.get(recipient) if recipient else None
        rec_id = rec_player.player_id if rec_player is not None else None
        start_t = ev.start.source_timestamp_s
        nxt = next((e for e, ok in zip(events[n + 1:], synced[n + 1:]) if ok
                    and e.start.period == ev.start.period and start_t is not None
                    and e.start.source_timestamp_s > start_t), None)
        # X-/Y-Position agree with tracked ball better than the *-Source-* fields (P2 check).
        x, y = _num(raw.get('X-Position')), _num(raw.get('Y-Position'))
        if x is None or y is None:
            x, y = _num(raw.get('X-Source-Position')), _num(raw.get('Y-Source-Position'))
        out.append(PassCandidate(
            event_id=ev.event_id, period=ev.start.period, team=team,
            passer_id=p.player_id if p is not None else None,
            outcome=outcome, outcome_source=f'Evaluation={evaluation or "<absent>"}',
            kind=kind, pass_evidence='explicit',
            start_time_s=start_t,
            end_time_s=nxt.start.source_timestamp_s if nxt is not None else None,
            start_xy=(x, y) if x is not None and y is not None else None,
            end_xy=None, end_source='next_event',
            receiver_id=rec_id if outcome == 'complete' else None,
            intended_receiver_id=rec_id,
        ))
    return out


# ---- Metrica (CSV games 1-2, EPTS/JSON game 3 normalised to the same field names) -------------

# Subtype tokens that affirmatively label a failed BALL LOST / BALL OUT as a pass attempt.
# A bare HEAD or an empty subtype is not pass evidence (it can be a dispossession or a header).
METRICA_PASS_TOKENS = {'INTERCEPTION', 'CROSS', 'DEEP BALL', 'GOAL KICK', 'OFFSIDE', 'THROUGH BALL'}
METRICA_NON_PASS_TOKENS = {'CLEARANCE', 'THEFT', 'FORCED', 'END HALF', 'REFEREE HIT', 'WOODWORK', 'WOODWORK-GOAL'}


def metrica_xy(x: Optional[float], y: Optional[float], length: float, width: float) -> XY:
    """Metrica normalised top-left coordinates to metres, lower-left origin (as the V2 adapter)."""
    if x is None or y is None:
        return None
    return (x * length, (1.0 - y) * width)


def classify_metrica(type_: str, subtype: str) -> Optional[Tuple[str, str, str]]:
    """Return (outcome, evidence, kind) for a Metrica event, or None if it is not a pass attempt.

    Only provider labels count: ``PASS`` is complete; ``BALL LOST``/``BALL OUT`` is an
    incomplete pass only when its subtype names a pass (``METRICA_PASS_TOKENS``). Unlabelled
    turnovers are excluded, never inferred from ball travel.
    """
    t = (type_ or '').strip().upper()
    s = (subtype or '').strip().upper()
    tokens = {x.strip() for x in s.split('-') if x.strip()}
    kind = s.lower().replace(' ', '_') if s else 'pass'
    if t == 'PASS':
        return 'complete', 'explicit', kind
    if t not in ('BALL LOST', 'BALL OUT'):
        return None
    if tokens & METRICA_NON_PASS_TOKENS or s in METRICA_NON_PASS_TOKENS:
        return None
    if tokens & METRICA_PASS_TOKENS:
        return 'incomplete', 'explicit', kind
    return None


def metrica_candidates(match, fields_of: Optional[Callable[[object], Mapping[str, str]]] = None) -> List[PassCandidate]:
    """Pass attempts from a Metrica match.

    ``fields_of(event)`` returns the event's fields under the Metrica CSV column names; the
    default reads ``Event.raw`` directly (CSV games). Game 3 passes
    ``metrica_epts.epts_csv_fields``.
    """
    get = fields_of or _raw
    L, W = match.pitch_length_m, match.pitch_width_m
    fields = [(ev, get(ev)) for ev in match.events]
    set_piece_at: Dict[Tuple[int, int], str] = {}
    for _, raw in fields:
        if raw.get('Type', '').upper() == 'SET PIECE':
            fr, per = _int(raw.get('Start Frame')), _int(raw.get('Period'))
            if fr is not None and per is not None:
                set_piece_at[(per, fr)] = raw.get('Subtype', '').split('-')[0].lower().replace(' ', '_')
    out: List[PassCandidate] = []
    for ev, raw in fields:
        if ev.semantic_status == 'invalid_source':
            continue
        start = metrica_xy(_num(raw.get('Start X')), _num(raw.get('Start Y')), L, W)
        end = metrica_xy(_num(raw.get('End X')), _num(raw.get('End Y')), L, W)
        cls = classify_metrica(raw.get('Type', ''), raw.get('Subtype', ''))
        if cls is None:
            continue
        outcome, evidence, kind = cls
        team = raw.get('Team', '').strip().lower()
        period = _int(raw.get('Period'))
        if team not in ('home', 'away') or period is None or period < 1:
            continue
        sfr, efr = _int(raw.get('Start Frame')), _int(raw.get('End Frame'))
        ets = _num(raw.get('End Time [s]'))
        if efr == 0 and not ets:
            efr, ets = None, None  # provider placeholder for "no end"
        sp = set_piece_at.get((period, sfr))
        if sp and kind == 'pass':
            kind = sp
        passer, receiver = raw.get('From', '').strip(), raw.get('To', '').strip()
        pid = (lambda lab: f'metrica:{match.match_id}:{team}:{lab}' if lab else None)
        out.append(PassCandidate(
            event_id=ev.event_id, period=period, team=team, passer_id=pid(passer),
            outcome=outcome,
            outcome_source=f"{raw.get('Type', '')}/{raw.get('Subtype', '')}".rstrip('/'),
            kind=kind, pass_evidence=evidence,
            start_time_s=_num(raw.get('Start Time [s]')), start_frame_id=sfr,
            end_time_s=ets, end_frame_id=efr, start_xy=start, end_xy=end, end_source='provider',
            receiver_id=pid(receiver) if outcome == 'complete' and receiver else None,
            intended_receiver_id=pid(receiver) if receiver else None,
        ))
    return out
