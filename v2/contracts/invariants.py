"""Construction-time invariants; independent oracle deliberately does not import this."""
import numpy as np


def check_match(m):
    if not m.provider or not m.match_id or not np.isfinite([m.pitch_length_m, m.pitch_width_m]).all() or min(m.pitch_length_m, m.pitch_width_m) <= 0:
        raise ValueError('invalid provider/match/pitch')
    keys = tuple(m.keys)
    if not keys or any(not isinstance(k, tuple) or len(k) != 2 or any(type(v) is not int for v in k) or k[0] < 1 or k[1] < 0 for k in keys):
        raise ValueError('invalid frame keys')
    if len(set(keys)) != len(keys) or keys != tuple(sorted(keys)):
        raise ValueError('duplicate or unordered keys')
    players = tuple(m.players)
    teams = tuple(dict.fromkeys(p.team_id for p in players))
    if not players or len({p.player_id for p in players}) != len(players) or len({(p.team_id,p.source_label) for p in players}) != len(players):
        raise ValueError('duplicate/empty player identities')
    n, c, s = len(keys), len(players)+1, len(teams)
    if not isinstance(m.source_timestamps, np.ndarray) or m.source_timestamps.ndim != 2 or m.source_timestamps.shape[0] != n or m.source_timestamps.shape[1] not in (1, s):
        raise ValueError('source_timestamps: shape/dtype')
    stream_cols = m.source_timestamps.shape[1]
    specs = {'timestamps': ((n,), 'f'), 'source_timestamps': ((n, stream_cols), 'f'),
             'xy': ((n,c,2), 'f'), 'velocity': ((n,c,2), 'f'),
             'valid': ((n,c), 'b'), 'velocity_valid': ((n,c), 'b'),
             'row_present': ((n, stream_cols), 'b'), 'ball_conflict': ((n,), 'b'),
             'on_pitch': ((n,c-1), 'i')}
    for name, (shape, kind) in specs.items():
        a = getattr(m, name)
        if not isinstance(a, np.ndarray) or a.shape != shape or a.dtype.kind != kind:
            raise ValueError(f'{name}: shape/dtype')
    if (m.ball_z_m is None) != (m.ball_z_valid is None):
        raise ValueError('ball_z_m and ball_z_valid must both be set or both None')
    if m.ball_z_m is not None:
        if not isinstance(m.ball_z_m, np.ndarray) or m.ball_z_m.shape != (n,) or m.ball_z_m.dtype.kind != 'f':
            raise ValueError('ball_z_m: shape/dtype')
        if not isinstance(m.ball_z_valid, np.ndarray) or m.ball_z_valid.shape != (n,) or m.ball_z_valid.dtype.kind != 'b':
            raise ValueError('ball_z_valid: shape/dtype')
        if not np.isfinite(m.ball_z_m[m.ball_z_valid]).all() or not np.isnan(m.ball_z_m[~m.ball_z_valid]).all():
            raise ValueError('ball_z_m: nonfinite observed or nonmissing invalid slot')
        if (m.ball_z_valid & ~m.valid[:, -1]).any():
            raise ValueError('ball_z_valid without valid ball xy')
    if m.ball_in_play is not None:
        if not isinstance(m.ball_in_play, np.ndarray) or m.ball_in_play.shape != (n,) or m.ball_in_play.dtype.kind != 'i':
            raise ValueError('ball_in_play: shape/dtype')
        if not np.isin(m.ball_in_play, [-1, 0, 1]).all():
            raise ValueError('invalid ball_in_play status')
    if not np.isfinite(m.timestamps).all() or (m.timestamps < 0).any():
        raise ValueError('invalid clock')
    same = np.array([a[0] == b[0] for a,b in zip(keys,keys[1:])], dtype=bool)
    if (np.diff(m.timestamps)[same] <= 0).any():
        raise ValueError('non-increasing clock')
    if not m.row_present.any(axis=1).all():
        raise ValueError('frame has no source row')
    if not np.isfinite(m.source_timestamps[m.row_present]).all() or not np.isnan(m.source_timestamps[~m.row_present]).all():
        raise ValueError('source clock validity')
    if (m.source_timestamps[m.row_present] < 0).any():
        raise ValueError('negative source clock')
    for period in {k[0] for k in keys}:
        period_mask = np.array([k[0] == period for k in keys])
        for side in range(stream_cols):
            ts = m.source_timestamps[period_mask & m.row_present[:,side],side]
            if (np.diff(ts) <= 0).any():
                raise ValueError('non-increasing source clock')
    if (np.abs(m.source_timestamps-m.timestamps[:,None])[m.row_present] > 1e-6).any():
        raise ValueError('source clock mismatch')
    for name, mask in [('xy', m.valid), ('velocity', m.velocity_valid)]:
        a = getattr(m, name)
        if not np.isfinite(a[mask]).all() or not np.isnan(a[~mask]).all():
            raise ValueError(f'{name}: nonfinite observed or nonmissing invalid slot')
    if (m.velocity_valid & ~m.valid).any() or (m.ball_conflict & m.valid[:,-1]).any():
        raise ValueError('inconsistent validity masks')
    for j,p in enumerate(players):
        col = 0 if stream_cols == 1 else teams.index(p.team_id)
        if (m.valid[:,j] & ~m.row_present[:,col]).any():
            raise ValueError('observation without source row')
    if not np.isin(m.on_pitch, [-1,0,1]).all():
        raise ValueError('invalid roster membership')
    if (m.on_pitch != -1).any() and not (m.provenance.get('roster_status') == 'provider_documented' and m.provenance.get('roster_evidence')):
        raise ValueError('roster membership requires authoritative evidence')
    for field in ('source_convention', 'transform_version', 'kinematics', 'pitch_source', 'pitch_status', 'direction_sources'):
        if field not in m.provenance:
            raise ValueError(f'missing provenance {field}')
    if m.provenance['pitch_status'] not in ('assumed', 'manual', 'provider_documented') or not m.provenance['pitch_source']:
        raise ValueError('pitch provenance')
    sources = {(p,t): (kind,evidence) for p,t,kind,evidence in m.provenance['direction_sources']}
    for (period,team), direction in m.directions.items():
        if period not in {k[0] for k in keys} or team not in teams or direction not in ('unknown','left_to_right','right_to_left'):
            raise ValueError('invalid direction')
        kind,evidence = sources.get((period,team), ('unknown',None))
        if direction != 'unknown' and (kind not in ('manual','provider_documented') or not evidence):
            raise ValueError('direction requires provenance')
    if len({e.event_id for e in m.events}) != len(m.events):
        raise ValueError('duplicate event identity')
    lookup = {k:i for i,k in enumerate(keys)}
    periods_arr = np.array([k[0] for k in keys], dtype=int)
    for event in m.events:
        for anchor in (event.start,event.end):
            _check_anchor(anchor, lookup, m.timestamps, periods_arr)


def _check_anchor(a, lookup, times, periods):
    if a.status == 'invalid_source':
        if a.source_frame_id is not None:
            bad = a.source_frame_id < 0 or (a.source_timestamp_s is not None and a.source_timestamp_s < 0)
        else:
            bad = a.source_timestamp_s is None
        if not bad or a.index is not None or a.time_delta_s is not None:
            raise ValueError('invalid-source anchor has destination')
        return
    if a.source_frame_id is not None:
        idx = lookup.get((a.period, a.source_frame_id))
        if a.index != idx:
            raise ValueError('anchor index/key mismatch')
        delta = None if idx is None or a.source_timestamp_s is None else float(times[idx]-a.source_timestamp_s)
        status = 'missing_frame' if idx is None else ('exact' if delta is not None and abs(delta) <= 1e-6 else 'clock_mismatch')
        if a.status != status or a.time_delta_s != delta:
            raise ValueError('anchor status/clock mismatch')
        return
    if a.source_timestamp_s is None or a.tolerance_s is None:
        raise ValueError('time-based anchor requires timestamp and tolerance_s')
    p_idx = np.flatnonzero(periods == a.period)
    if len(p_idx) == 0:
        if a.status != 'missing_frame' or a.index is not None or a.time_delta_s is not None:
            raise ValueError('missing-period time anchor mismatch')
        return
    diffs = np.abs(times[p_idx] - a.source_timestamp_s)
    nearest_idx = int(p_idx[int(np.argmin(diffs))])
    delta = float(times[nearest_idx] - a.source_timestamp_s)
    if abs(delta) <= 1e-6:
        status, expected_idx = 'exact', nearest_idx
    elif abs(delta) <= a.tolerance_s + 1e-9:
        status, expected_idx = 'aligned_within_tolerance', nearest_idx
    else:
        status, expected_idx = 'unsynchronized', None
    if a.status != status or a.index != expected_idx or a.time_delta_s != delta:
        raise ValueError('time anchor status/clock mismatch')
