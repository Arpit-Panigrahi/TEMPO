"""``regain_5s`` (primary) and ``regain_3s`` (secondary), joined only after every feature exists.

Regain candidates (results/p5_plan.md, "Outcomes"), each after the pass in stream order and in
the same period: (a) the pass itself incomplete: its end time; (b) any later possession event of
the defending team; (c) any later incomplete pass of the carrier's team: its end time.

With tau = t(t*): a candidate at or before tau excludes the moment (``loss_clock_at_or_before_tstar``);
otherwise R = the earliest candidate, which is strictly after tau, and the label is 1 iff R <= tau + H.
Without a regain: ``period_end`` if tau + H is past the period's last row, ``outcome_unknown`` if
the pass outcome is unknown, else 0.

Possession events and the event clock are P3b's (``experiments.p3b_moments.outcomes``).
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from experiments.p3b_moments.outcomes import other

HORIZONS_S = (5.0, 3.0)
PRE_TSTAR = 'loss_clock_at_or_before_tstar'


def candidates(*, pass_event_id: str, team: str, period: int, outcome: str, end_time: Optional[float],
               events: Sequence[Mapping[str, object]], event_time: Mapping[str, float],
               later_own_incomplete_end_times: Iterable[Optional[float]]) -> List[float]:
    """Times of every regain candidate (a), (b), (c) for one moment."""
    out: List[float] = []
    if outcome == 'incomplete' and end_time is not None and math.isfinite(end_time):
        out.append(float(end_time))
    out.extend(float(x) for x in later_own_incomplete_end_times if x is not None and math.isfinite(x))
    after = False
    for e in events:
        if not after:
            after = e['event_id'] == pass_event_id
            continue
        if int(e['period']) != period:
            continue
        if e['team'] == other(team) and e['event_id'] in event_time:
            out.append(float(event_time[e['event_id']]))
    return out


def regain_label(cands: Sequence[float], *, tstar_time: float, horizon_s: float, period_end_time: float,
                 outcome: str, drop_pre_tstar: bool = True) -> Tuple[Optional[int], str, Optional[float]]:
    """(label, reason, regain time) under the strict lower bound. Pure function of its arguments.

    ``drop_pre_tstar=False`` is the pre-registered sensitivity: pre-t* candidates are ignored
    instead of excluding the moment.
    """
    if drop_pre_tstar and any(c <= tstar_time for c in cands):
        return None, PRE_TSTAR, None
    post = [c for c in cands if c > tstar_time]
    r = min(post) if post else None
    if r is not None and r <= tstar_time + horizon_s:
        return 1, 'regain_within_horizon', r
    if tstar_time + horizon_s > period_end_time:
        return None, 'period_end', r
    if outcome not in ('complete', 'incomplete'):
        return None, 'outcome_unknown', r
    return 0, 'no_regain_within_horizon', r


def join(trk, moments: Sequence, pass_rows: Sequence[Mapping[str, object]], events: Sequence[Mapping[str, object]],
         offsets: Mapping[int, float]) -> Dict[str, Dict[str, object]]:
    """Labels for every moment of one match. The only P5 code that reads outcome / end / next-event fields."""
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
        cands = candidates(pass_event_id=m.event_id, team=m.team, period=m.period, outcome=r['outcome'],
                           end_time=clock(r.get('end_index'), m.period), events=events, event_time=ev_time,
                           later_own_incomplete_end_times=later)
        tau = float(trk.t[m.tstar_idx])
        rec: Dict[str, object] = {'outcome': r['outcome']}
        for h in HORIZONS_S:
            name = f'regain_{int(h)}s'
            lab, reason, rt = regain_label(cands, tstar_time=tau, horizon_s=h, period_end_time=period_end[m.period],
                                           outcome=r['outcome'])
            rec[name], rec[f'{name}_reason'] = lab, reason
            if h == HORIZONS_S[0]:
                rec['regain_after_tstar_s'] = None if rt is None else rt - tau
                s_lab, s_reason, _ = regain_label(cands, tstar_time=tau, horizon_s=h,
                                                  period_end_time=period_end[m.period], outcome=r['outcome'],
                                                  drop_pre_tstar=False)
                rec[f'{name}_keep_pre'], rec[f'{name}_keep_pre_reason'] = s_lab, s_reason
        out[m.key()] = rec
    return out
