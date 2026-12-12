"""Independent IDSSE/DFL XML + Decimal oracle (no imports from idsse.py or invariants.py)."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import defusedxml.ElementTree as DET
import numpy as np

GAME_SECTION_TO_PERIOD = {
    'firstHalf': 1,
    'secondHalf': 2,
    'firstHalfExtra': 3,
    'secondHalfExtra': 4,
}


def _parse_iso(text: Optional[str]) -> Optional[datetime]:
    if not text or not text.strip():
        return None
    s = text.strip()
    if s.endswith('Z'):
        s = s[:-1] + '+00:00'
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _discover(base: Path, match_id: Optional[str] = None) -> Tuple[Path, Path, Path]:
    info = sorted(base.glob('*matchinformation*.xml'))
    ev = sorted(base.glob('*events_raw*.xml'))
    pos = sorted(base.glob('*positions_raw*.xml'))
    if match_id:
        info = [p for p in info if match_id in p.name]
        ev = [p for p in ev if match_id in p.name]
        pos = [p for p in pos if match_id in p.name]
    if len(info) != 1 or len(ev) != 1 or len(pos) != 1:
        raise ValueError('oracle requires unique matchinformation, events_raw, positions_raw XML trio')
    return info[0], ev[0], pos[0]


def _scan_meta(info_path: Path) -> Tuple[str, float, float, List[Tuple[str, str, str]]]:
    tree = DET.parse(str(info_path), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    root = tree.getroot()
    mi = root if root.tag == 'MatchInformation' else root.find('.//MatchInformation')
    gen = mi.find('General')
    env = mi.find('Environment')
    mid = (gen.get('MatchId') or gen.get('Id') or '').strip()
    length = float(env.get('PitchX'))
    width = float(env.get('PitchY'))
    home_id = (gen.get('HomeTeamId') or '').strip()
    away_id = (gen.get('AwayTeamId') or gen.get('GuestTeamId') or '').strip()
    by_role: Dict[str, List[Tuple[str, str, str]]] = {'home': [], 'away': []}
    for team_el in mi.find('Teams').findall('Team'):
        tid = (team_el.get('TeamId') or '').strip()
        if tid == home_id:
            role = 'home'
        elif tid == away_id:
            role = 'away'
        else:
            continue
        pl_el = team_el.find('Players')
        if pl_el is None:
            continue
        for p in pl_el.findall('Player'):
            by_role[role].append((role, (p.get('PersonId') or '').strip(), (p.get('ShirtNumber') or '').strip()))
    return mid, length, width, by_role['home'] + by_role['away']


def _select_golden(match) -> List[int]:
    selected = set()
    for period in sorted({k[0] for k in match.keys}):
        ix = np.array([i for i, k in enumerate(match.keys) if k[0] == period])
        selected.update(int(ix[j]) for j in np.linspace(0, len(ix) - 1, min(5, len(ix)), dtype=int))
        for missing in [~match.valid[ix, :-1].all(axis=1), ~match.valid[ix, -1]]:
            hits = np.flatnonzero(missing)
            if len(hits):
                selected.add(int(ix[hits[0]]))
    return sorted(selected)


def idsse_parity_and_quality(match, base: Path, match_id: Optional[str] = None):
    info_path, ev_path, pos_path = _discover(base, match_id=match_id)
    exp_mid, exp_len, exp_wid, exp_roster = _scan_meta(info_path)
    failures: List[str] = []

    if getattr(match, 'provider', None) != 'idsse':
        failures.append('provider identity must be idsse')
    if getattr(match, 'match_id', None) != exp_mid:
        failures.append('match_id mismatch')
    if abs(getattr(match, 'pitch_length_m', -1) - exp_len) > 1e-9 or abs(getattr(match, 'pitch_width_m', -1) - exp_wid) > 1e-9:
        failures.append('pitch dimension mismatch')
    if len(getattr(match, 'players', ())) != len(exp_roster):
        failures.append('roster length mismatch')
    else:
        for p, (role, pid, shirt) in zip(match.players, exp_roster):
            if p.team_id != role or p.source_label != pid or p.jersey_number != shirt or p.player_id != f'idsse:{exp_mid}:{role}:{pid}':
                failures.append('player identity mismatch')
                break

    p_map = {pid: j for j, (_, pid, _) in enumerate(exp_roster)}
    raw_keys: Dict[Tuple[int, int], datetime] = {}
    for _, elem in DET.iterparse(str(pos_path), events=('end',), forbid_dtd=True, forbid_entities=True, forbid_external=True):
        if elem.tag != 'FrameSet':
            continue
        sec = (elem.get('GameSection') or '').strip()
        period = GAME_SECTION_TO_PERIOD.get(sec)
        t_attr = (elem.get('TeamId') or '').strip()
        pid = (elem.get('PersonId') or '').strip()
        if period is None or (t_attr.lower() != 'ball' and pid not in p_map):
            elem.clear()
            continue
        for f in elem.findall('Frame'):
            k = (period, int(f.get('N')))
            dt = _parse_iso(f.get('T'))
            if dt is not None and k not in raw_keys:
                raw_keys[k] = dt
        elem.clear()

    keys = tuple(sorted(raw_keys))
    n = len(keys)
    c = len(exp_roster) + 1
    if tuple(getattr(match, 'keys', ())) != keys:
        failures.append('raw/canonical key identity or order')
    specs = {
        'xy': ((n, c, 2), 'f'),
        'velocity': ((n, c, 2), 'f'),
        'valid': ((n, c), 'b'),
        'velocity_valid': ((n, c), 'b'),
        'timestamps': ((n,), 'f'),
        'source_timestamps': ((n, 1), 'f'),
        'row_present': ((n, 1), 'b'),
        'ball_conflict': ((n,), 'b'),
        'on_pitch': ((n, c - 1), 'i'),
        'ball_z_m': ((n,), 'f'),
        'ball_z_valid': ((n,), 'b'),
        'ball_in_play': ((n,), 'i'),
    }
    for name, (shape, kind) in specs.items():
        arr = getattr(match, name, None)
        if not isinstance(arr, np.ndarray) or arr.shape != shape or arr.dtype.kind != kind:
            failures.append(f'{name}: shape/dtype')
    if failures:
        return [], [], failures, {'failures': ['tracking integrity failed'], 'minimum_three_status': 'BLOCKED'}, {}

    for name, mask in [('xy', match.valid), ('velocity', match.velocity_valid), ('ball_z_m', match.ball_z_valid)]:
        arr = getattr(match, name)
        if not np.isfinite(arr[mask]).all() or not np.isnan(arr[~mask]).all():
            failures.append(f'{name}: finite observed / missing invalid invariant')
    if (match.ball_z_valid & ~match.valid[:, -1]).any():
        failures.append('ball_z_valid without valid ball xy')
    if not np.isin(match.ball_in_play, [-1, 0, 1]).all():
        failures.append('invalid ball_in_play status')
    if not (match.on_pitch == -1).all():
        failures.append('IDSSE membership must be unknown without authoritative per-frame roster')

    origin_dt = min(raw_keys.values())
    exp_times = np.array([(raw_keys[k] - origin_dt).total_seconds() for k in keys], dtype=float)
    if not np.isfinite(match.timestamps).all() or np.max(np.abs(match.timestamps - exp_times)) > 1e-6:
        failures.append('canonical clock identity')
    if not np.all(match.row_present) or not np.array_equal(match.source_timestamps, match.timestamps[:, None]) or np.any(match.ball_conflict):
        failures.append('single-stream row_present / source_timestamps / ball_conflict invariant')

    exp_vm = np.zeros_like(match.valid)
    dt_arr = np.diff(match.timestamps)
    same = np.array([a[0] == b[0] for a, b in zip(keys, keys[1:])], dtype=bool)
    exp_vm[1:] = match.valid[1:] & match.valid[:-1] & (same & (dt_arr > 0) & (dt_arr <= 0.25))[:, None]
    if not np.array_equal(exp_vm, match.velocity_valid):
        failures.append('velocity validity/history')

    selected = _select_golden(match)
    selected_keys = {keys[i] for i in selected}
    lookup = {k: i for i, k in enumerate(keys)}
    half_x_d = Decimal(str(exp_len)) / Decimal('2')
    half_y_d = Decimal(str(exp_wid)) / Decimal('2')

    exp_valid = np.zeros((n, c), dtype=bool)
    golden_points: Dict[Tuple[int, int, int], Tuple[float, float]] = {}
    golden_z: Dict[int, float] = {}
    golden_bs: Dict[int, int] = {}
    groups: Dict[str, Dict[str, float]] = {}
    ball_valid_by_key: Dict[Tuple[int, int], bool] = {k: False for k in keys}

    def accum(group: str, x_m: float, y_m: float) -> None:
        entry = groups.setdefault(group, dict(observed=0, out_of_bounds=0, within_0_5m=0, within_2m=0, beyond_2m=0, max_axis_excursion_m=0.0))
        entry['observed'] += 1
        exc = max(0.0, -x_m, x_m - exp_len, -y_m, y_m - exp_wid)
        if exc > 0:
            entry['out_of_bounds'] += 1
            entry['within_0_5m'] += int(exc <= 0.5)
            entry['within_2m'] += int(exc <= 2.0)
            entry['beyond_2m'] += int(exc > 2.0)
            entry['max_axis_excursion_m'] = max(entry['max_axis_excursion_m'], exc)

    for _, elem in DET.iterparse(str(pos_path), events=('end',), forbid_dtd=True, forbid_entities=True, forbid_external=True):
        if elem.tag != 'FrameSet':
            continue
        period = GAME_SECTION_TO_PERIOD.get((elem.get('GameSection') or '').strip())
        t_attr = (elem.get('TeamId') or '').strip()
        pid = (elem.get('PersonId') or '').strip()
        is_ball = t_attr.lower() == 'ball'
        col = -1 if is_ball else p_map.get(pid)
        if period is None or col is None:
            elem.clear()
            continue
        group_label = f'Ball:P{period}' if is_ball else f'{exp_roster[col][0].capitalize()}:P{period}'
        for f in elem.findall('Frame'):
            k = (period, int(f.get('N')))
            i = lookup[k]
            xs, ys = f.get('X'), f.get('Y')
            if xs is not None and ys is not None and xs.strip().lower() not in ('', 'nan') and ys.strip().lower() not in ('', 'nan'):
                xm = float(Decimal(xs) + half_x_d)
                ym = float(Decimal(ys) + half_y_d)
                exp_valid[i, col] = True
                accum(group_label, xm, ym)
                if is_ball:
                    ball_valid_by_key[k] = True
                if k in selected_keys:
                    golden_points[(i, col if col >= 0 else c - 1, 0)] = (xm, ym)
                    if is_ball:
                        zs = f.get('Z')
                        if zs is not None and zs.strip().lower() not in ('', 'nan'):
                            golden_z[i] = float(Decimal(zs))
                        bss = f.get('BallStatus')
                        if bss is not None and bss.strip() != '':
                            golden_bs[i] = int(float(bss))
        elem.clear()

    if not np.array_equal(exp_valid, match.valid):
        failures.append('full-match valid mask mismatch')

    golden: List[Dict[str, object]] = []
    for i in selected:
        k = keys[i]
        p_errs: List[float] = []
        for col in range(c - 1):
            pt = golden_points.get((i, col, 0))
            if pt is not None:
                res = np.abs(match.xy[i, col] - pt)
                if not np.isfinite(res).all():
                    failures.append('nonfinite coordinate residual')
                else:
                    p_errs.append(float(np.max(res)))
        b_pt = golden_points.get((i, c - 1, 0))
        b_err: Optional[float] = None
        if b_pt is not None:
            bres = np.abs(match.xy[i, -1] - b_pt)
            if not np.isfinite(bres).all():
                failures.append('nonfinite ball residual')
            else:
                b_err = float(np.max(bres))
        z_err: Optional[float] = None
        if i in golden_z:
            if not match.ball_z_valid[i] or not math.isfinite(float(match.ball_z_m[i])):
                failures.append('missing/nonfinite ball z at golden frame')
            else:
                z_err = abs(float(match.ball_z_m[i]) - golden_z[i])
        if i in golden_bs and int(match.ball_in_play[i]) != golden_bs[i]:
            failures.append('ball_in_play status mismatch at golden frame')
        golden.append({
            'period': k[0],
            'source_frame_id': k[1],
            'observed_players_compared': len(p_errs),
            'max_player_error_m': max(p_errs, default=0.0),
            'ball_observed': b_pt is not None,
            'ball_error_m': b_err,
            'ball_z_error_m': z_err,
            'ball_in_play': int(match.ball_in_play[i]),
            'max_source_clock_error_s': abs(float(match.timestamps[i] - exp_times[i])),
        })

    if any((not math.isfinite(g['max_player_error_m']) or g['max_player_error_m'] > 1e-6 or (g['ball_error_m'] is not None and (not math.isfinite(g['ball_error_m']) or g['ball_error_m'] > 1e-6))) for g in golden):
        failures.append('coordinate tolerance')

    # Independent event verification
    ev_tree = DET.parse(str(ev_path), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    ev_elems = ev_tree.getroot().findall('.//Event')
    ev_failures: List[str] = []
    ev_statuses: Counter = Counter()
    ev_examples: List[Dict[str, object]] = []
    unmatched: List[Dict[str, object]] = []
    if len(ev_elems) != len(match.events):
        ev_failures.append('event count mismatch')
    periods_arr = np.array([k[0] for k in keys], dtype=int)
    p_bounds = {p: (float(exp_times[np.flatnonzero(periods_arr == p)[0]]), float(exp_times[np.flatnonzero(periods_arr == p)[-1]])) for p in sorted({int(x) for x in periods_arr})}
    tol = float(match.provenance.get('event_alignment_tolerance_s', 0.02))
    for ordinal, (el, ev) in enumerate(zip(ev_elems, match.events), 1):
        exp_id = (el.get('EventId') or '').strip() or f'row:{ordinal}'
        if ev.event_id != exp_id:
            ev_failures.append(f'event_id mismatch at {ordinal}')
        raw_dict = dict(ev.raw)
        if el.get('EventId') is not None and raw_dict.get('EventId') != el.get('EventId'):
            ev_failures.append(f'raw EventId mismatch at {exp_id}')
        if el.get('EventTime') is not None and raw_dict.get('EventTime') != el.get('EventTime'):
            ev_failures.append(f'raw EventTime mismatch at {exp_id}')
        child_tag = list(el)[0].tag if list(el) else ''
        dt = _parse_iso(el.get('EventTime'))
        ts = float((dt - origin_dt).total_seconds()) if dt is not None else None
        sec = (el.get('GameSection') or (list(el)[0].get('GameSection') if list(el) else None) or '').strip()
        if sec in GAME_SECTION_TO_PERIOD:
            p = GAME_SECTION_TO_PERIOD[sec]
        elif ts is not None:
            matched = [pp for pp, (lo, hi) in p_bounds.items() if lo <= ts <= hi]
            p = matched[0] if len(matched) == 1 else min(p_bounds, key=lambda pp: min(abs(ts - p_bounds[pp][0]), abs(ts - p_bounds[pp][1])))
        else:
            p = min(p_bounds)
        if ts is None:
            exp_status, exp_idx, exp_delta = 'invalid_source', None, None
        else:
            pix = np.flatnonzero(periods_arr == p)
            if len(pix) == 0:
                exp_status, exp_idx, exp_delta = 'missing_frame', None, None
            else:
                ni = int(pix[int(np.argmin(np.abs(exp_times[pix] - ts)))])
                d = float(exp_times[ni] - ts)
                if abs(d) <= 1e-6:
                    exp_status, exp_idx, exp_delta = 'exact', ni, d
                elif abs(d) <= tol + 1e-9:
                    exp_status, exp_idx, exp_delta = 'aligned_within_tolerance', ni, d
                else:
                    exp_status, exp_idx, exp_delta = 'unsynchronized', None, d
        exp_sem = 'invalid_source' if exp_status == 'invalid_source' else (
            'unresolved' if (child_tag == 'Delete' or exp_status in ('unsynchronized', 'missing_frame')) else 'valid'
        )
        if ev.semantic_status != exp_sem:
            ev_failures.append(f'semantic_status mismatch {exp_id}')
        ev_statuses[f'anchor:{exp_status}'] += 1
        ev_statuses[f'semantic:{ev.semantic_status}'] += 1
        if ev.start.status != exp_status or ev.start.index != exp_idx or ev.start.period != p:
            ev_failures.append(f'event alignment mismatch {exp_id}')
        if exp_delta is not None and (ev.start.time_delta_s is None or abs(ev.start.time_delta_s - exp_delta) > 1e-9):
            ev_failures.append(f'event residual mismatch {exp_id}')
        if exp_status in ('unsynchronized', 'missing_frame', 'invalid_source'):
            unmatched.append({'event_id': ev.event_id, 'status': exp_status, 'anchor': asdict(ev.start)})
        if len(ev_examples) < 3 and exp_status in ('exact', 'aligned_within_tolerance') and child_tag != 'Delete':
            ev_examples.append({'event_id': ev.event_id, 'child': child_tag, 'start': asdict(ev.start)})

    period_audits = []
    for p in sorted({k[0] for k in keys}):
        p_keys = [k for k in keys if k[0] == p]
        runs, cur = [], []
        for k in p_keys:
            if not ball_valid_by_key[k]:
                cur.append(k[1])
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        longest = max(runs, key=len, default=[])
        period_audits.append({
            'period': p,
            'frames': len(p_keys),
            'missing_ball_frames': sum(len(r) for r in runs),
            'missing_ball_runs': len(runs),
            'longest_missing_ball_frames': len(longest),
            'longest_missing_ball_start_frame': longest[0] if longest else None,
        })

    raw_audit = {
        'observed_player_count_histogram': dict(Counter(str(int(x)) for x in exp_valid[:, :-1].sum(axis=1))),
        'boundary_groups': groups,
        'periods': period_audits,
    }
    ev_report = {
        'count': len(ev_elems),
        'status_counts': dict(ev_statuses),
        'examples': ev_examples,
        'unmatched_or_unsynchronized': unmatched,
        'failures': ev_failures,
        'minimum_three_status': 'PASS' if len(ev_examples) >= 3 else 'BLOCKED',
    }
    return selected, golden, failures, ev_report, raw_audit
