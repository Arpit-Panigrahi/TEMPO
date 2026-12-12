"""Metrica EPTS (FIFA EPTS metadata XML + tracking TXT) and JSON events adapter (P2).

Covers Metrica Sample Game 3. It produces the same canonical ``Match`` as the CSV adapter in
``metrica.py`` and reuses that adapter's coordinate convention and frame-key alignment:

* tracking line: ``frame:x,y;x,y;...:bx,by`` in normalised top-left coordinates; the
  player order per frame range comes from ``DataFormatSpecification`` blocks, which change
  when substitutions happen;
* ``time = frame / FrameRate`` (the same clock as the CSV games and the JSON events);
* event ``raw`` holds the JSON fields flattened to dotted keys with unmodified values.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Dict, List, Optional, Tuple

import defusedxml.ElementTree as DET
import numpy as np

from v2.contracts.events import Event
from v2.contracts.tracking import Match, Player, VERSION
from v2.data.providers.metrica import align
from v2.features.kinematics import backward_velocity

PERIOD_PARAMS = (
    (1, 'first_half_start', 'first_half_end'),
    (2, 'second_half_start', 'second_half_end'),
    (3, 'first_extra_half_start', 'first_extra_half_end'),
    (4, 'second_extra_half_start', 'second_extra_half_end'),
)
FLIP = {'left_to_right': 'right_to_left', 'right_to_left': 'left_to_right'}


def _digest(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _strip_ns(root) -> None:
    for el in root.iter():
        if isinstance(el.tag, str) and '}' in el.tag:
            el.tag = el.tag.split('}', 1)[1]


def _params(el) -> Dict[str, str]:
    out = {}
    if el is None:
        return out
    for p in el.findall('ProviderParameter'):
        out[(p.findtext('Name') or '').strip()] = (p.findtext('Value') or '').strip()
    return out


def parse_metadata(path: Path) -> Dict[str, object]:
    root = DET.parse(str(path), forbid_dtd=True, forbid_entities=True, forbid_external=True).getroot()
    _strip_ns(root)
    meta = root.find('Metadata')
    if meta is None:
        raise ValueError('missing EPTS Metadata')
    rate = float(meta.findtext('GlobalConfig/FrameRate') or 'nan')
    if not np.isfinite(rate) or rate <= 0:
        raise ValueError('invalid FrameRate')
    gp = _params(meta.find('GlobalConfig/ProviderGlobalParameters'))
    periods: List[Tuple[int, int, int]] = []
    for period, a, b in PERIOD_PARAMS:
        if gp.get(a) and gp.get(b):
            periods.append((period, int(gp[a]), int(gp[b])))
    if not periods:
        raise ValueError('no period frame ranges in metadata')
    session = meta.find('Sessions/Session')
    length = float(session.findtext('FieldSize/Width'))
    width = float(session.findtext('FieldSize/Height'))
    score = session.find('MatchParameters/Score')
    home_id, away_id = score.get('idLocalTeam'), score.get('idVisitingTeam')
    if not home_id or not away_id or home_id == away_id:
        raise ValueError('invalid local/visiting team ids')
    role = {home_id: 'home', away_id: 'away'}
    first_half_dir: Dict[str, str] = {}
    for team in meta.findall('Teams/Team'):
        d = _params(team.find('ProviderTeamsParameters')).get('attack_direction_first_half', '')
        if team.get('id') in role and d in FLIP:
            first_half_dir[role[team.get('id')]] = d
    players: List[Tuple[str, str, str]] = []
    for p in meta.findall('Players/Player'):
        if p.get('teamId') not in role:
            continue
        players.append((p.get('id'), role[p.get('teamId')], (p.findtext('ShirtNumber') or '').strip()))
    channel_player = {pc.get('id'): pc.get('playerId') for pc in root.iter('PlayerChannel')}
    specs: List[Tuple[int, int, Tuple[str, ...]]] = []
    for spec in root.iter('DataFormatSpecification'):
        refs = [r.get('playerChannelId') for r in spec.iter('PlayerChannelRef')]
        order = tuple(channel_player[r] for r in refs[0::2])
        if any(not channel_player[r].strip() for r in refs) or [r[:-2] for r in refs[0::2]] != [r[:-2] for r in refs[1::2]]:
            raise ValueError('unsupported channel layout')
        specs.append((int(spec.get('startFrame')), int(spec.get('endFrame')), order))
    if not specs:
        raise ValueError('no DataFormatSpecification')
    return {'rate': rate, 'periods': tuple(periods), 'length': length, 'width': width,
            'home_id': home_id, 'away_id': away_id, 'players': tuple(players),
            'specs': tuple(sorted(specs)), 'first_half_direction': first_half_dir}


def _num(text: str) -> float:
    t = text.strip()
    if t == '' or t.lower() == 'nan':
        return np.nan
    x = float(t)
    if not np.isfinite(x):
        raise ValueError('nonfinite coordinate')
    return x


def read_tracking(path: Path, meta: Dict[str, object], players: Tuple[Player, ...]):
    col = {p.source_label: j for j, p in enumerate(players)}
    periods = meta['periods']
    specs = meta['specs']
    rows: List[Tuple[int, int, np.ndarray]] = []
    spec_i = 0
    L, W = meta['length'], meta['width']
    with path.open(encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            frame_txt, rest = line.split(':', 1)
            frame = int(frame_txt)
            period = next((p for p, a, b in periods if a <= frame <= b), None)
            if period is None:
                raise ValueError(f'frame {frame} outside declared periods')
            while spec_i < len(specs) and frame > specs[spec_i][1]:
                spec_i += 1
            if spec_i >= len(specs) or frame < specs[spec_i][0]:
                raise ValueError(f'frame {frame} outside data format specifications')
            order = specs[spec_i][2]
            ppart, bpart = rest.rsplit(':', 1)
            coords = np.full((len(players) + 1, 2), np.nan)
            pairs = ppart.split(';')
            if len(pairs) != len(order):
                raise ValueError(f'frame {frame}: {len(pairs)} player slots, expected {len(order)}')
            for pid, pair in zip(order, pairs):
                x, y = pair.split(',')
                coords[col[pid]] = (_num(x), _num(y))
            bx, by = bpart.split(',')[:2]
            coords[-1] = (_num(bx), _num(by))
            xy = coords * [L, -W] + [0, W]
            rows.append((period, frame, xy))
    if not rows:
        raise ValueError('empty tracking source')
    rows.sort(key=lambda r: (r[0], r[1]))
    keys = tuple((p, fr) for p, fr, _ in rows)
    if len(set(keys)) != len(keys):
        raise ValueError('duplicate tracking key')
    xy = np.stack([r[2] for r in rows])
    times = np.array([fr / meta['rate'] for _, fr, _ in rows], dtype=float)
    return keys, times, xy


def _flatten(prefix: str, value, out: List[Tuple[str, str]]) -> None:
    if isinstance(value, dict):
        for k in sorted(value):
            _flatten(f'{prefix}.{k}' if prefix else str(k), value[k], out)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _flatten(f'{prefix}.{i}', v, out)
    elif value is None:
        out.append((prefix, ''))
    else:
        out.append((prefix, str(value)))


def _subtype(ev: dict) -> str:
    s = ev.get('subtypes')
    items = s if isinstance(s, list) else ([s] if s else [])
    return '-'.join(str(x.get('name', '')) for x in items)


def csv_fields(ev: dict, home_id: str) -> Dict[str, str]:
    """The JSON event expressed with the Metrica CSV column names (used for alignment)."""
    def g(part, key):
        v = (ev.get(part) or {}).get(key)
        return '' if v is None else str(v)
    team_id = (ev.get('team') or {}).get('id')
    return {
        'Team': 'Home' if team_id == home_id else ('Away' if team_id else ''),
        'Type': str((ev.get('type') or {}).get('name', '')),
        'Subtype': _subtype(ev),
        'Period': str(ev.get('period', '')),
        'Start Frame': g('start', 'frame'), 'Start Time [s]': g('start', 'time'),
        'End Frame': g('end', 'frame'), 'End Time [s]': g('end', 'time'),
        'From': g('from', 'id'), 'To': g('to', 'id'),
        'Start X': g('start', 'x'), 'Start Y': g('start', 'y'),
        'End X': g('end', 'x'), 'End Y': g('end', 'y'),
    }


def read_events(path: Path, keys, times, home_id: str) -> Tuple[Event, ...]:
    doc = json.loads(path.read_text(encoding='utf-8'))
    lookup = {k: i for i, k in enumerate(keys)}
    out = []
    for i, ev in enumerate(doc.get('data', []), 1):
        fields = csv_fields(ev, home_id)
        start = align(fields, 'Start', lookup, times)
        end = align(fields, 'End', lookup, times)
        reasons = []
        if 'invalid_source' in (start.status, end.status):
            reasons.append('negative_bound')
        if (start.source_frame_id is not None and end.source_frame_id is not None
                and end.source_frame_id < start.source_frame_id):
            reasons.append('reversed_frame_interval')
        raw: List[Tuple[str, str]] = []
        _flatten('', ev, raw)
        out.append(Event(f'index:{ev.get("index", i)}', tuple(raw), start, end,
                         'invalid_source' if reasons else 'valid', tuple(reasons)))
    return tuple(out)


def epts_csv_fields(event, home_id: str) -> Dict[str, str]:
    """Rebuild the CSV-named fields from a flattened Event.raw (for pass extraction)."""
    raw = dict(event.raw)
    subs = [raw[k] for k in sorted(raw) if k.startswith('subtypes.') and k.endswith('.name')]
    if 'subtypes.name' in raw:
        subs = [raw['subtypes.name']]
    team_id = raw.get('team.id', '')
    return {
        'Team': 'Home' if team_id == home_id else ('Away' if team_id else ''),
        'Type': raw.get('type.name', ''), 'Subtype': '-'.join(s for s in subs if s),
        'Period': raw.get('period', ''),
        'Start Frame': raw.get('start.frame', ''), 'Start Time [s]': raw.get('start.time', ''),
        'End Frame': raw.get('end.frame', ''), 'End Time [s]': raw.get('end.time', ''),
        'From': raw.get('from.id', ''), 'To': raw.get('to.id', ''),
        'Start X': raw.get('start.x', ''), 'Start Y': raw.get('start.y', ''),
        'End X': raw.get('end.x', ''), 'End Y': raw.get('end.y', ''),
    }


def load_match(directory, match_id: str = 'metrica_game_3', game: int = 3) -> Match:
    base = Path(directory)
    paths = (base / f'Sample_Game_{game}_metadata.xml', base / f'Sample_Game_{game}_tracking.txt',
             base / f'Sample_Game_{game}_events.json')
    hashes = tuple((p.name, _digest(p)) for p in paths)
    meta = parse_metadata(paths[0])
    players = tuple(Player(f'metrica:{match_id}:{role}:{pid}', role, pid, shirt)
                    for pid, role, shirt in meta['players'])
    keys, times, xy = read_tracking(paths[1], meta, players)
    valid = np.isfinite(xy).all(axis=2)
    xy[~valid] = np.nan
    periods_arr = np.array([k[0] for k in keys], dtype=int)
    velocity, vm = backward_velocity(xy, valid, periods_arr, times)
    events = read_events(paths[2], keys, times, meta['home_id'])
    if hashes != tuple((p.name, _digest(p)) for p in paths):
        raise ValueError('source changed during read')
    directions = {}
    sources = []
    for role, d in meta['first_half_direction'].items():
        if 1 in {k[0] for k in keys}:
            directions[(1, role)] = d
            sources.append((1, role, 'provider_documented', 'EPTS metadata Team/attack_direction_first_half'))
    n = len(keys)
    return Match(
        'metrica', match_id, meta['length'], meta['width'], keys, times, times[:, None].copy(), players,
        xy, valid, np.ones((n, 1), dtype=bool), np.zeros(n, dtype=bool),
        np.full(valid[:, :-1].shape, -1, dtype=np.int8), velocity, vm, events,
        MappingProxyType(directions),
        MappingProxyType({'raw_sha256': hashes, 'transform_version': VERSION,
                          'source_convention': 'normalized_top_left', 'source_format': 'fifa_epts_txt+metrica_json',
                          'units': ('m', 's', 'm/s'),
                          'kinematics': 'backward_difference_consecutive_max_gap_0.25s_unclipped',
                          'identity_scope': 'provider_match_team_player_id',
                          'pitch_status': 'provider_documented',
                          'pitch_source': 'EPTS metadata Session/FieldSize',
                          'direction_sources': tuple(sources),
                          'roster_status': 'unknown', 'roster_evidence': None,
                          'home_team_id': meta['home_id'], 'away_team_id': meta['away_id'],
                          'frame_rate_hz': meta['rate'],
                          'license': 'unknown_local_evidence_absent'}))
