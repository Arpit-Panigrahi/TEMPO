"""Full-match Metrica CSV reader. Reads only three explicitly named data files."""
import csv
import hashlib
from pathlib import Path
from types import MappingProxyType

import numpy as np

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player, VERSION
from v2.features.kinematics import backward_velocity

CLOCK_TOLERANCE = 1e-6


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def number(text):
    if text.strip().lower() in ('', 'nan'):
        return np.nan
    x = float(text)
    if not np.isfinite(x):
        raise ValueError('nonfinite coordinate')
    return x


def read_team(path, team, match_id, length, width):
    rows = {}
    with path.open(newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        teams, jerseys, header = next(reader), next(reader), next(reader)
        if header[:3] != ['Period', 'Frame', 'Time [s]'] or header[-2:] != ['Ball', '']:
            raise ValueError('unsupported tracking header')
        labels = header[3:-2:2]
        if not labels or len(set(labels)) != len(labels) or any(not x for x in labels):
            raise ValueError('invalid roster identity')
        if any(teams[j].lower() != team for j in range(3, len(header)-2, 2)):
            raise ValueError('team header mismatch')
        players = tuple(Player(f'metrica:{match_id}:{team}:{label}', team, label, jerseys[3+2*j])
                        for j, label in enumerate(labels))
        for row in reader:
            if len(row) != len(header):
                raise ValueError('tracking row width mismatch')
            key = int(row[0]), int(row[1])
            time = float(row[2])
            if key[0] < 1 or key[1] < 0 or not np.isfinite(time) or time < 0:
                raise ValueError('invalid key/clock')
            if key in rows:
                raise ValueError(f'duplicate tracking key {key}')
            raw = np.array([number(x) for x in row[3:]], dtype=float).reshape(-1, 2)
            xy = raw * [length, -width] + [0, width]
            if np.isinf(xy).any():
                raise ValueError('coordinate conversion overflow')
            rows[key] = (time, xy)
    if not rows:
        raise ValueError('empty tracking source')
    ordered = sorted(rows)
    for a, b in zip(ordered, ordered[1:]):
        if a[0] == b[0] and rows[b][0] <= rows[a][0]:
            raise ValueError('non-increasing source clock')
    return players, rows


def align(raw, endpoint, lookup, times):
    period = int(raw['Period'])
    fid_text, ts_text = raw[f'{endpoint} Frame'], raw[f'{endpoint} Time [s]']
    fid = int(fid_text) if fid_text else None
    ts = float(ts_text) if ts_text else None
    if period < 1 or (ts is not None and not np.isfinite(ts)):
        raise ValueError('invalid event period/clock')
    if (fid is not None and fid < 0) or (ts is not None and ts < 0):
        return Anchor('invalid_source', period, fid, ts)
    idx = lookup.get((period, fid))
    if idx is None:
        return Anchor('missing_frame', period, fid, ts)
    delta = None if ts is None else float(times[idx] - ts)
    status = 'exact' if delta is not None and abs(delta) <= CLOCK_TOLERANCE else 'clock_mismatch'
    return Anchor(status, period, fid, ts, idx, delta)


def read_events(path, keys, times):
    lookup = {key: i for i, key in enumerate(keys)}
    with path.open(newline='', encoding='utf-8-sig') as f:
        return tuple(make_event(i, row, lookup, times) for i, row in enumerate(csv.DictReader(f), 1))


def make_event(i, row, lookup, times):
    start, end = align(row, 'Start', lookup, times), align(row, 'End', lookup, times)
    reasons = []
    if 'invalid_source' in (start.status, end.status):
        reasons.append('negative_bound')
    unresolved = end.source_frame_id == 0 and end.source_timestamp_s == 0 and end.status == 'missing_frame'
    if unresolved:
        reasons.append('unresolved_end_zero')
    elif start.source_frame_id is not None and end.source_frame_id is not None and end.source_frame_id < start.source_frame_id:
        reasons.append('reversed_frame_interval')
    if not unresolved and start.source_timestamp_s is not None and end.source_timestamp_s is not None and end.source_timestamp_s < start.source_timestamp_s:
        reasons.append('reversed_time_interval')
    status = 'invalid_source' if any(r != 'unresolved_end_zero' for r in reasons) else ('unresolved' if reasons else 'valid')
    return Event(f'row:{i}', tuple(row.items()), start, end, status, tuple(reasons))


def join_teams(home, away, keys, nh, na):
    n = len(keys)
    xy = np.full((n, nh+na+1, 2), np.nan)
    clocks = np.full((n, 2), np.nan)
    present = np.zeros((n, 2), dtype=bool)
    conflicts = np.zeros(n, dtype=bool)
    for i, key in enumerate(keys):
        balls = []
        for side, rows, offset, count in [(0, home, 0, nh), (1, away, nh, na)]:
            if key not in rows:
                continue
            time, coords = rows[key]
            clocks[i, side], present[i, side] = time, True
            xy[i, offset:offset+count] = coords[:-1]
            if np.isfinite(coords[-1]).all():
                balls.append(coords[-1])
        if present[i].all() and abs(clocks[i, 0]-clocks[i, 1]) > CLOCK_TOLERANCE:
            raise ValueError(f'incompatible source clocks at {key}')
        if len(balls) == 2 and np.max(np.abs(balls[0]-balls[1])) > 1e-6:
            conflicts[i] = True
        elif balls:
            xy[i, -1] = balls[0]
    times = np.where(present[:, 0], clocks[:, 0], clocks[:, 1])
    for i in range(1, n):
        if keys[i][0] == keys[i-1][0] and times[i] <= times[i-1]:
            raise ValueError('non-increasing joined clock')
    return xy, times, clocks, present, conflicts


def load_match(directory, match_id=None, length=105., width=68., directions=None, game=1):
    if type(game) is not int or game < 1:
        raise ValueError('invalid Metrica sample game number')
    if match_id is None:
        match_id = f'metrica_game_{game}'
    if not match_id or not np.isfinite([length, width]).all() or min(length, width) <= 0:
        raise ValueError('invalid match identity/pitch dimensions')
    directions = dict(directions or {})
    for (period, team), direction in directions.items():
        if period < 1 or team not in ('home', 'away') or direction not in ('unknown', 'left_to_right', 'right_to_left'):
            raise ValueError('invalid direction declaration')
    base = Path(directory)
    paths = [base/f'Sample_Game_{game}_RawTrackingData_{s}_Team.csv' for s in ('Home', 'Away')]
    paths.append(base/f'Sample_Game_{game}_RawEventsData.csv')
    hashes = tuple((p.name, digest(p)) for p in paths)
    hp, home = read_team(paths[0], 'home', match_id, length, width)
    ap, away = read_team(paths[1], 'away', match_id, length, width)
    keys = tuple(sorted(home.keys() | away.keys()))
    xy, times, clocks, present, conflicts = join_teams(home, away, keys, len(hp), len(ap))
    valid = np.isfinite(xy).all(axis=2)
    xy[~valid] = np.nan  # whole unavailable vector; raw partial fields retained in source
    velocity, vm = backward_velocity(xy, valid, np.array([k[0] for k in keys]), times)
    events = read_events(paths[2], keys, times)
    if hashes != tuple((p.name, digest(p)) for p in paths):
        raise ValueError('source changed during read')
    return Match('metrica', match_id, length, width, keys, times, clocks, hp+ap,
                 xy, valid, present, conflicts,
                 np.full(valid[:, :-1].shape, -1, dtype=np.int8),
                 velocity, vm, events, MappingProxyType(directions),
                 MappingProxyType({'raw_sha256': hashes, 'transform_version': VERSION,
                                   'source_convention': 'normalized_top_left', 'units': ('m', 's', 'm/s'),
                                   'kinematics': 'backward_difference_consecutive_max_gap_0.25s_unclipped',
                                   'identity_scope': 'provider_match_team_source_label',
                                   'pitch_status': 'assumed', 'pitch_source': 'caller supplied dimensions; physical dimensions unverified',
                                   'direction_sources': tuple((p,t,'manual','caller declaration; not independently verified') for p,t in directions),
                                   'roster_status': 'unknown', 'roster_evidence': None,
                                   'license': 'unknown_local_evidence_absent'}))
