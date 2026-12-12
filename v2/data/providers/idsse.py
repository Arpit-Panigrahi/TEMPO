"""IDSSE / DFL Sportec XML full-match adapter (V2-001B).

Uses defusedxml streaming (forbid_dtd=True, forbid_entities=True, forbid_external=True)
and two-pass preallocated NumPy arrays to stay well within the 1.5 GiB memory budget.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path
from types import MappingProxyType
from typing import Dict, List, Optional, Tuple

import defusedxml.ElementTree as DET
import numpy as np

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player, VERSION
from v2.features.kinematics import backward_velocity

CLOCK_TOLERANCE_S = 1e-6
EVENT_ALIGNMENT_TOLERANCE_S = 0.02  # Half of nominal 25 Hz (0.04 s) frame interval

GAME_SECTION_TO_PERIOD: Dict[str, int] = {
    'firstHalf': 1,
    'secondHalf': 2,
    'firstHalfExtra': 3,
    'secondHalfExtra': 4,
}


@dataclass(frozen=True)
class IDSSEMatchFiles:
    match_info: Path
    events: Path
    positions: Path


def _file_sha256(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _parse_iso_dt(text: Optional[str]) -> datetime:
    if not text or not text.strip():
        raise ValueError('missing ISO 8601 timestamp')
    s = text.strip()
    if s.endswith('Z'):
        s = s[:-1] + '+00:00'
    return datetime.fromisoformat(s)


def _safe_float(text: Optional[str]) -> float:
    if text is None or text.strip().lower() in ('', 'nan'):
        return np.nan
    val = float(text)
    if not np.isfinite(val):
        raise ValueError(f'nonfinite numeric value: {text!r}')
    return val


def discover_idsse_files(directory: Path, match_id: Optional[str] = None) -> IDSSEMatchFiles:
    """Finds the (matchinformation, events_raw, positions_raw_observed) trio in `directory`."""
    base = Path(directory)
    if not base.is_dir():
        raise FileNotFoundError(f'IDSSE directory does not exist: {base}')
    info_files = sorted(base.glob('*matchinformation*.xml'))
    event_files = sorted(base.glob('*events_raw*.xml'))
    pos_files = sorted(base.glob('*positions_raw*.xml'))
    if match_id:
        info_files = [p for p in info_files if match_id in p.name]
        event_files = [p for p in event_files if match_id in p.name]
        pos_files = [p for p in pos_files if match_id in p.name]
    if len(info_files) != 1 or len(event_files) != 1 or len(pos_files) != 1:
        raise ValueError(
            f'Expected 1 matchinformation/events_raw/positions_raw XML trio in {base} '
            f'(found {len(info_files)}, {len(event_files)}, {len(pos_files)})'
        )
    return IDSSEMatchFiles(info_files[0], event_files[0], pos_files[0])


def parse_match_information(path: Path) -> Dict[str, object]:
    """Parses DFL_02_01_matchinformation XML safely, excluding referees/officials."""
    tree = DET.parse(str(path), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    root = tree.getroot()
    mi = root if root.tag == 'MatchInformation' else root.find('.//MatchInformation')
    if mi is None:
        raise ValueError('missing MatchInformation element')
    general = mi.find('General')
    env = mi.find('Environment')
    teams_el = mi.find('Teams')
    if general is None or env is None or teams_el is None:
        raise ValueError('missing General, Environment, or Teams in MatchInformation')

    match_id = (general.get('MatchId') or general.get('Id') or '').strip()
    if not match_id:
        raise ValueError('missing MatchId in MatchInformation/General')

    pitch_x = _safe_float(env.get('PitchX'))
    pitch_y = _safe_float(env.get('PitchY'))
    if not (np.isfinite(pitch_x) and np.isfinite(pitch_y) and pitch_x > 0 and pitch_y > 0):
        raise ValueError('invalid or missing PitchX/PitchY in MatchInformation/Environment')

    home_id = (general.get('HomeTeamId') or '').strip()
    away_id = (general.get('AwayTeamId') or general.get('GuestTeamId') or '').strip()
    if not home_id or not away_id or home_id == away_id:
        raise ValueError('invalid HomeTeamId/AwayTeamId in MatchInformation/General')

    players_by_role: Dict[str, List[Player]] = {'home': [], 'away': []}
    team_names: Dict[str, str] = {}
    excluded_non_player_teams: List[str] = []

    for team_el in teams_el.findall('Team'):
        tid = (team_el.get('TeamId') or '').strip()
        if tid == home_id:
            role = 'home'
        elif tid == away_id:
            role = 'away'
        else:
            # Referees or non-competing team containers must be excluded from player roster
            excluded_non_player_teams.append(tid or 'unknown')
            continue
        team_names[role] = (team_el.get('TeamName') or role).strip()
        players_container = team_el.find('Players')
        if players_container is None:
            continue
        for p_el in players_container.findall('Player'):
            pid = (p_el.get('PersonId') or '').strip()
            if not pid:
                raise ValueError('missing PersonId on Player element')
            shirt = (p_el.get('ShirtNumber') or '').strip()
            players_by_role[role].append(
                Player(
                    player_id=f'idsse:{match_id}:{role}:{pid}',
                    team_id=role,
                    source_label=pid,
                    jersey_number=shirt,
                )
            )

    if not players_by_role['home'] or not players_by_role['away']:
        raise ValueError('MatchInformation must define players for both home and away teams')

    return {
        'match_id': match_id,
        'pitch_length_m': float(pitch_x),
        'pitch_width_m': float(pitch_y),
        'home_team_id': home_id,
        'away_team_id': away_id,
        'team_names': team_names,
        'players': tuple(players_by_role['home'] + players_by_role['away']),
        'excluded_non_player_teams': tuple(excluded_non_player_teams),
    }


def _stream_positions(
    path: Path,
    players: Tuple[Player, ...],
    length: float,
    width: float,
) -> Tuple[
    Tuple[Tuple[int, int], ...],
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    Dict[str, object],
]:
    """Two-pass XML streaming via defusedxml.ElementTree.iterparse."""
    player_index = {p.source_label: idx for idx, p in enumerate(players)}
    key_dt: Dict[Tuple[int, int], datetime] = {}
    ignored_framesets = 0
    seen_framesets = 0

    # Pass 1: discover unique sorted keys, verify per-frameset monotonicity & clock agreement
    for _, elem in DET.iterparse(
        str(path),
        events=('end',),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    ):
        if elem.tag != 'FrameSet':
            continue
        seen_framesets += 1
        section = (elem.get('GameSection') or '').strip()
        if section not in GAME_SECTION_TO_PERIOD:
            raise ValueError(f'unsupported GameSection {section!r}')
        period = GAME_SECTION_TO_PERIOD[section]
        team_attr = (elem.get('TeamId') or '').strip()
        person_id = (elem.get('PersonId') or '').strip()
        is_ball = team_attr.lower() == 'ball'
        if not is_ball and person_id not in player_index:
            ignored_framesets += 1
            elem.clear()
            continue

        prev_n: Optional[int] = None
        prev_dt: Optional[datetime] = None
        seen_in_set: set[int] = set()
        for f_el in elem.findall('Frame'):
            n_txt = f_el.get('N')
            if n_txt is None:
                raise ValueError('Frame missing N attribute')
            fid = int(n_txt)
            if fid < 0:
                raise ValueError(f'negative frame id {fid}')
            if fid in seen_in_set:
                raise ValueError(f'duplicate frame key {(period, fid)} inside FrameSet')
            seen_in_set.add(fid)
            dt = _parse_iso_dt(f_el.get('T'))
            if prev_n is not None:
                if fid <= prev_n or dt <= prev_dt:
                    raise ValueError(f'non-increasing frame/clock inside FrameSet at {(period, fid)}')
            prev_n, prev_dt = fid, dt
            key = (period, fid)
            existing = key_dt.get(key)
            if existing is None:
                key_dt[key] = dt
            else:
                try:
                    delta = abs((dt - existing).total_seconds())
                except TypeError as exc:
                    raise ValueError('mixed timezone-aware and naive timestamps') from exc
                if delta > CLOCK_TOLERANCE_S:
                    raise ValueError(f'conflicting timestamps across FrameSets at {key}')
        elem.clear()

    if not key_dt:
        raise ValueError('empty tracking source (no player or ball frames)')

    keys = tuple(sorted(key_dt))
    lookup = {k: i for i, k in enumerate(keys)}
    n = len(keys)
    dts = [key_dt[k] for k in keys]
    origin_dt = min(dts)
    try:
        times = np.array([(dt - origin_dt).total_seconds() for dt in dts], dtype=float)
    except TypeError as exc:
        raise ValueError('inconsistent timestamp timezones') from exc

    for i in range(1, n):
        if keys[i][0] == keys[i - 1][0] and times[i] <= times[i - 1]:
            raise ValueError(f'non-increasing joined clock at {keys[i]}')

    c = len(players) + 1
    xy = np.full((n, c, 2), np.nan, dtype=float)
    valid = np.zeros((n, c), dtype=bool)
    ball_z_m = np.full((n,), np.nan, dtype=float)
    ball_z_valid = np.zeros((n,), dtype=bool)
    ball_in_play = np.full((n,), -1, dtype=np.int8)
    half_x, half_y = length * 0.5, width * 0.5

    # Pass 2: populate preallocated arrays in place without DOM retention
    for _, elem in DET.iterparse(
        str(path),
        events=('end',),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    ):
        if elem.tag != 'FrameSet':
            continue
        period = GAME_SECTION_TO_PERIOD[(elem.get('GameSection') or '').strip()]
        team_attr = (elem.get('TeamId') or '').strip()
        person_id = (elem.get('PersonId') or '').strip()
        is_ball = team_attr.lower() == 'ball'
        col = -1 if is_ball else player_index.get(person_id)
        if col is None:
            elem.clear()
            continue

        for f_el in elem.findall('Frame'):
            idx = lookup[(period, int(f_el.get('N')))]
            x_raw = _safe_float(f_el.get('X'))
            y_raw = _safe_float(f_el.get('Y'))
            if np.isfinite(x_raw) and np.isfinite(y_raw):
                x_m = x_raw + half_x
                y_m = y_raw + half_y
                if not (np.isfinite(x_m) and np.isfinite(y_m)):
                    raise ValueError('coordinate conversion overflow')
                xy[idx, col, 0] = x_m
                xy[idx, col, 1] = y_m
                valid[idx, col] = True

            if is_ball:
                z_raw = _safe_float(f_el.get('Z'))
                if valid[idx, -1] and np.isfinite(z_raw):
                    ball_z_m[idx] = z_raw
                    ball_z_valid[idx] = True
                bs = f_el.get('BallStatus')
                if bs is not None and bs.strip() != '':
                    bs_val = int(float(bs))
                    if bs_val in (0, 1):
                        ball_in_play[idx] = bs_val
        elem.clear()

    meta = {
        'clock_origin_iso': origin_dt.isoformat(),
        'seen_framesets': seen_framesets,
        'ignored_non_roster_framesets': ignored_framesets,
    }
    return keys, times, xy, valid, ball_z_m, ball_z_valid, ball_in_play, np.ones((n, 1), dtype=bool), meta


def _parse_and_align_events(
    path: Path,
    keys: Tuple[Tuple[int, int], ...],
    times: np.ndarray,
    origin_dt: datetime,
    tolerance_s: float = EVENT_ALIGNMENT_TOLERANCE_S,
) -> Tuple[Event, ...]:
    tree = DET.parse(str(path), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    root = tree.getroot()
    periods_arr = np.array([k[0] for k in keys], dtype=int)
    period_bounds: Dict[int, Tuple[float, float]] = {}
    period_indices: Dict[int, np.ndarray] = {}
    for p in sorted({int(x) for x in periods_arr}):
        ix = np.flatnonzero(periods_arr == p)
        period_indices[p] = ix
        period_bounds[p] = (float(times[ix[0]]), float(times[ix[-1]]))

    events_out: List[Event] = []
    seen_ids: set[str] = set()
    for ordinal, ev_el in enumerate(root.findall('.//Event'), 1):
        raw_id = (ev_el.get('EventId') or '').strip()
        event_id = raw_id if raw_id else f'row:{ordinal}'
        if event_id in seen_ids:
            raise ValueError(f'duplicate EventId {event_id!r}')
        seen_ids.add(event_id)

        children = list(ev_el)
        child_tag = children[0].tag if children else ''
        raw_pairs: List[Tuple[str, str]] = [
            (str(k), str(v)) for k, v in sorted(ev_el.attrib.items())
        ]
        if child_tag:
            raw_pairs.append(('__child_tag__', child_tag))
            for k, v in sorted(children[0].attrib.items()):
                raw_pairs.append((f'{child_tag}.{k}', str(v)))
            for sub in children[0]:
                raw_pairs.append(('__sub_tag__', sub.tag))
                for k, v in sorted(sub.attrib.items()):
                    raw_pairs.append((f'{child_tag}.{sub.tag}.{k}', str(v)))

        ev_time_txt = ev_el.get('EventTime')
        sec_attr = (ev_el.get('GameSection') or (children[0].get('GameSection') if children else None) or '').strip()
        reasons: List[str] = []
        if child_tag == 'Delete':
            reasons.append('deleted_source_event')

        try:
            ev_dt = _parse_iso_dt(ev_time_txt)
            ts_sec = float((ev_dt - origin_dt).total_seconds())
        except (ValueError, TypeError):
            ts_sec = None

        if sec_attr and sec_attr in GAME_SECTION_TO_PERIOD:
            period = GAME_SECTION_TO_PERIOD[sec_attr]
        elif ts_sec is not None:
            matched_periods = [p for p, (lo, hi) in period_bounds.items() if lo <= ts_sec <= hi]
            if len(matched_periods) == 1:
                period = matched_periods[0]
            else:
                # Choose nearest period boundary strictly for reporting residual; never snaps index across periods
                period = min(
                    period_bounds,
                    key=lambda p: min(abs(ts_sec - period_bounds[p][0]), abs(ts_sec - period_bounds[p][1])),
                )
        else:
            period = min(period_bounds)

        if ts_sec is None or not np.isfinite(ts_sec):
            reasons.append('invalid_event_timestamp')
            anchor = Anchor('invalid_source', period, None, None, None, None, tolerance_s)
            sem_status = 'invalid_source'
        else:
            p_idx = period_indices.get(period)
            if p_idx is None or len(p_idx) == 0:
                reasons.append('missing_period_frames')
                anchor = Anchor('missing_frame', period, None, ts_sec, None, None, tolerance_s)
                sem_status = 'unresolved'
            else:
                diffs = np.abs(times[p_idx] - ts_sec)
                nearest_idx = int(p_idx[int(np.argmin(diffs))])
                delta = float(times[nearest_idx] - ts_sec)
                if abs(delta) <= CLOCK_TOLERANCE_S:
                    anchor = Anchor('exact', period, None, ts_sec, nearest_idx, delta, tolerance_s)
                elif abs(delta) <= tolerance_s + 1e-9:
                    anchor = Anchor('aligned_within_tolerance', period, None, ts_sec, nearest_idx, delta, tolerance_s)
                else:
                    reasons.append('unsynchronized_event_time')
                    anchor = Anchor('unsynchronized', period, None, ts_sec, None, delta, tolerance_s)

            if any(r == 'deleted_source_event' or r == 'unsynchronized_event_time' or r == 'missing_period_frames' for r in reasons):
                sem_status = 'unresolved'
            else:
                sem_status = 'valid'

        events_out.append(
            Event(
                event_id=event_id,
                raw=tuple(raw_pairs),
                start=anchor,
                end=anchor,
                semantic_status=sem_status,
                semantic_reasons=tuple(reasons),
            )
        )
    return tuple(events_out)


def load_match(
    directory: Path | str,
    match_id: Optional[str] = None,
    directions: Optional[Dict[Tuple[int, str], str]] = None,
    alignment_tolerance_s: float = EVENT_ALIGNMENT_TOLERANCE_S,
) -> Match:
    """Loads one IDSSE/DFL match directory into the canonical V2 Match contract."""
    if not np.isfinite(alignment_tolerance_s) or alignment_tolerance_s <= 0:
        raise ValueError('alignment_tolerance_s must be positive finite')
    files = discover_idsse_files(Path(directory), match_id=match_id)
    hashes = tuple((p.name, _file_sha256(p)) for p in (files.match_info, files.events, files.positions))

    info = parse_match_information(files.match_info)
    resolved_match_id = str(info['match_id'])
    length = float(info['pitch_length_m'])
    width = float(info['pitch_width_m'])
    players: Tuple[Player, ...] = info['players']  # type: ignore[assignment]

    directions_clean = dict(directions or {})
    for (period, team), direction in directions_clean.items():
        if period < 1 or team not in ('home', 'away') or direction not in ('unknown', 'left_to_right', 'right_to_left'):
            raise ValueError('invalid direction declaration')

    keys, times, xy, valid, ball_z_m, ball_z_valid, ball_in_play, row_present, pos_meta = _stream_positions(
        files.positions, players, length, width
    )
    periods_arr = np.array([k[0] for k in keys], dtype=int)
    velocity, vm = backward_velocity(xy, valid, periods_arr, times)

    origin_dt = datetime.fromisoformat(str(pos_meta['clock_origin_iso']))
    events = _parse_and_align_events(files.events, keys, times, origin_dt, tolerance_s=float(alignment_tolerance_s))

    current_hashes = tuple((p.name, _file_sha256(p)) for p in (files.match_info, files.events, files.positions))
    if hashes != current_hashes:
        raise ValueError('source changed during read')

    return Match(
        provider='idsse',
        match_id=resolved_match_id,
        pitch_length_m=length,
        pitch_width_m=width,
        keys=keys,
        timestamps=times,
        source_timestamps=times[:, None].copy(),
        players=players,
        xy=xy,
        valid=valid,
        row_present=row_present,
        ball_conflict=np.zeros((len(keys),), dtype=bool),
        on_pitch=np.full(valid[:, :-1].shape, -1, dtype=np.int8),
        velocity=velocity,
        velocity_valid=vm,
        events=events,
        directions=MappingProxyType(directions_clean),
        provenance=MappingProxyType({
            'raw_sha256': hashes,
            'transform_version': VERSION,
            'source_convention': 'dfl_center_origin_metres',
            'coordinate_transform': 'x_m = x_dfl + pitch_length_m / 2; y_m = y_dfl + pitch_width_m / 2',
            'units': ('m', 's', 'm/s'),
            'kinematics': 'backward_difference_consecutive_max_gap_0.25s_unclipped',
            'identity_scope': 'provider_match_team_person_id',
            'pitch_status': 'provider_documented',
            'pitch_source': 'DFL_02_01_matchinformation Environment/@PitchX,@PitchY',
            'direction_sources': tuple((p, t, 'manual', 'caller declaration; not independently verified') for p, t in directions_clean),
            'roster_status': 'unknown',
            'roster_evidence': None,
            'license': 'CC-BY-4.0 (DFL authorization via Bassek et al., Scientific Data 2025)',
            'clock_origin_iso': str(pos_meta['clock_origin_iso']),
            'event_alignment_tolerance_s': float(alignment_tolerance_s),
            'excluded_non_player_teams': info['excluded_non_player_teams'],
            'ignored_non_roster_framesets': int(pos_meta['ignored_non_roster_framesets']),
        }),
        ball_z_m=ball_z_m,
        ball_z_valid=ball_z_valid,
        ball_in_play=ball_in_play,
    )
