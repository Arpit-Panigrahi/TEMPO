"""Standalone FastAPI factual replay API for V2 canonical matches (V2-001C).

Exposes /api/v2/* endpoints strictly over allowlisted catalog entries with:
- Zero arbitrary client filesystem path access or raw XML/CSV leakage
- Strict finite JSON serialization (allow_nan=False)
- Same-period seek & bounded contiguous chunk truncation at period boundaries
- Honest unresolved/unsynchronized event jump gating
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import FastAPI, Query, Request
from fastapi.responses import RedirectResponse, Response
import numpy as np

from v2.contracts.events import Event
from v2.contracts.tracking import Match, VERSION
from v2.data.catalog import LoadedSnapshot, SnapshotConflict, MatchStore

API_VERSION = 'v2-001e.1'
MAX_CHUNK_FRAMES = 250
MAX_EVENTS_PAGE = 200
MAX_SEEK_GAP_S = 0.25
BOUNDARY_SNAP_TOLERANCE_S = 0.02
SAFE_ID_RE = re.compile(r'^[A-Za-z0-9_.:-]+$')
WEB_DIR = Path(__file__).resolve().parent.parent / 'web'
WEB_STATIC_MIME: Dict[str, str] = {
    'styles.css': 'text/css; charset=utf-8',
    'pitch_geometry.js': 'application/javascript; charset=utf-8',
    'frame_buffer.js': 'application/javascript; charset=utf-8',
    'playback_clock.js': 'application/javascript; charset=utf-8',
    'pitch_renderer.js': 'application/javascript; charset=utf-8',
    'event_nav.js': 'application/javascript; charset=utf-8',
    'analysis_controller.js': 'application/javascript',
    'science_layer.js': 'application/javascript',
    'direction_context.js': 'application/javascript',
    'app.js': 'application/javascript; charset=utf-8',
}
WEB_SECURITY_HEADERS: Dict[str, str] = {
    'Content-Security-Policy': (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    ),
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cache-Control': 'no-store',
}


class _MatchReadIndex:
    """Precomputed read-only lookup tables for O(1) frame/chunk/event serialization."""

    def __init__(self, match: Match) -> None:
        self.period_ranges = _period_ranges(match)
        self.period_bounds: Dict[int, Tuple[int, int, float]] = {
            pr['period']: (pr['first_index'], pr['last_index'], pr['source_start_s'])
            for pr in self.period_ranges
        }
        self.shirt_by_pid: Dict[str, Optional[str]] = {
            p.player_id: (p.jersey_number if p.jersey_number != '' else None)
            for p in match.players
        }
        self.player_by_team_label: Dict[Tuple[str, str], Optional[str]] = {
            (p.team_id, p.source_label): (p.jersey_number if p.jersey_number != '' else None)
            for p in match.players
            if p.source_label
        }
        label_matches: Dict[str, List[Tuple[str, Optional[str]]]] = defaultdict(list)
        for p in match.players:
            if p.source_label:
                label_matches[p.source_label].append((p.team_id, (p.jersey_number if p.jersey_number != '' else None)))
        self.unique_player_by_label: Dict[str, Tuple[str, Optional[str]]] = {
            lbl: vals[0]
            for lbl, vals in label_matches.items()
            if len(vals) == 1
        }
        # Derive unambiguous raw team code -> canonical team_id solely from verified roster pairings
        team_candidates: Dict[str, set[str]] = defaultdict(set)
        for ev in match.events:
            raw_d = dict(ev.raw)
            actor_lbl, team_raw = _extract_event_actor_and_team(raw_d)
            if actor_lbl and team_raw and actor_lbl in self.unique_player_by_label:
                team_candidates[team_raw].add(self.unique_player_by_label[actor_lbl][0])
        self.raw_team_map: Dict[str, str] = {
            raw_k: next(iter(tids))
            for raw_k, tids in team_candidates.items()
            if len(tids) == 1
        }
        if 'Home' not in self.raw_team_map and 'home' in match.team_ids:
            self.raw_team_map['Home'] = 'home'
        if 'Away' not in self.raw_team_map and 'away' in match.team_ids:
            self.raw_team_map['Away'] = 'away'
        ev_by_idx: Dict[int, List[str]] = defaultdict(list)
        ev_by_id: Dict[str, Event] = {}
        for ev in match.events:
            ev_by_id[ev.event_id] = ev
            if ev.start.status in ('exact', 'aligned_within_tolerance') and ev.start.index is not None:
                ev_by_idx[int(ev.start.index)].append(ev.event_id)
        self.events_by_start_idx = dict(ev_by_idx)
        self.event_by_id = ev_by_id

        bounds = (
            (match.xy[..., 0] < 0)
            | (match.xy[..., 0] > match.pitch_length_m)
            | (match.xy[..., 1] < 0)
            | (match.xy[..., 1] > match.pitch_width_m)
        )
        ev_sem = Counter(e.semantic_status for e in match.events)
        q: Dict[str, Any] = {
            'total_frames': len(match.keys),
            'roster_players': len(match.players),
            'player_valid': int(match.valid[:, :-1].sum()),
            'player_unknown': int((~match.valid[:, :-1]).sum()),
            'ball_valid': int(match.valid[:, -1].sum()),
            'ball_unknown': int((~match.valid[:, -1]).sum()),
            'ball_conflicts': int(match.ball_conflict.sum()),
            'velocity_valid': int(match.velocity_valid.sum()),
            'velocity_unknown': int((~match.velocity_valid).sum()),
            'on_pitch_unknown': int((match.on_pitch == -1).sum()),
            'on_pitch_denominator': int(match.on_pitch.size),
            'out_of_bounds_observed': int((bounds & match.valid).sum()),
            'event_count': len(match.events),
            'event_semantic_counts': dict(ev_sem),
        }
        if match.ball_z_valid is not None:
            q['ball_z_valid'] = int(match.ball_z_valid.sum())
        if match.ball_in_play is not None:
            q['ball_in_play_counts'] = {
                'active': int((match.ball_in_play == 1).sum()),
                'inactive': int((match.ball_in_play == 0).sum()),
                'unknown': int((match.ball_in_play == -1).sum()),
            }
        self.quality_summary = q
        self.team_ids = match.team_ids
        self.single_stream = match.row_present.shape[1] == 1
        self.base_provenance = {
            'source_convention': match.provenance['source_convention'],
            'transform_version': match.provenance['transform_version'],
            'velocity_method': match.provenance['kinematics'],
        }
        self.dir_prov_by_period: Dict[int, Dict[str, Dict[str, Any]]] = {
            pr['period']: {
                s: next(
                    (
                        {'kind': k, 'evidence': e}
                        for p, t, k, e in match.provenance['direction_sources']
                        if p == pr['period'] and t == s
                    ),
                    {'kind': 'unknown', 'evidence': None},
                )
                for s in self.team_ids
            }
            for pr in self.period_ranges
        }
        self.att_dir_by_period: Dict[int, Dict[str, str]] = {
            pr['period']: {s: match.directions.get((pr['period'], s), 'unknown') for s in self.team_ids}
            for pr in self.period_ranges
        }
        self.pitch_prov = {
            'status': match.provenance['pitch_status'],
            'source': match.provenance['pitch_source'],
        }


def _strict_json_response(payload: Any, status_code: int = 200) -> Response:
    body = json.dumps(payload, allow_nan=False, separators=(',', ':'))
    return Response(content=body, status_code=status_code, media_type='application/json')


def _error_response(status_code: int, code: str, message: str, **extra: Any) -> Response:
    payload: Dict[str, Any] = {'error': {'code': code, 'message': message}}
    if extra:
        payload['error']['details'] = extra
    return _strict_json_response(payload, status_code=status_code)


def _period_ranges(match: Match) -> List[Dict[str, Any]]:
    periods_arr = np.array([k[0] for k in match.keys], dtype=int)
    ranges: List[Dict[str, Any]] = []
    for p in sorted({int(x) for x in periods_arr}):
        ix = np.flatnonzero(periods_arr == p)
        first_i, last_i = int(ix[0]), int(ix[-1])
        t0 = float(match.timestamps[first_i])
        t1 = float(match.timestamps[last_i])
        cadence_s: Optional[float] = None
        if len(ix) >= 2:
            diffs = np.diff(match.timestamps[ix])
            pos = diffs[diffs > 0]
            if len(pos):
                cadence_s = round(float(np.median(pos)), 6)
        ranges.append({
            'period': p,
            'frame_count': int(len(ix)),
            'first_index': first_i,
            'last_index': last_i,
            'first_key': list(match.keys[first_i]),
            'last_key': list(match.keys[last_i]),
            'source_start_s': t0,
            'source_end_s': t1,
            'observed_span_s': float(t1 - t0),
            'nominal_cadence_s': cadence_s,
        })
    return ranges


def _period_bounds_map(match: Match) -> Dict[int, Tuple[int, int, float]]:
    out: Dict[int, Tuple[int, int, float]] = {}
    for pr in _period_ranges(match):
        out[pr['period']] = (pr['first_index'], pr['last_index'], pr['source_start_s'])
    return out


def _serialize_frame(match: Match, idx_obj: _MatchReadIndex, index: int) -> Dict[str, Any]:
    if not isinstance(index, int) or not 0 <= index < len(match.keys):
        raise IndexError('frame index outside observed match')
    period, fid = match.keys[index]
    p_start_s = idx_obj.period_bounds[period][2]

    def state(j: int) -> Dict[str, Any]:
        return {
            'xy_m': match.xy[index, j].tolist() if match.valid[index, j] else None,
            'velocity_mps': match.velocity[index, j].tolist() if match.velocity_valid[index, j] else None,
            'observed': bool(match.valid[index, j]),
        }

    z_m = (
        float(match.ball_z_m[index])
        if (match.ball_z_m is not None and match.ball_z_valid is not None and match.ball_z_valid[index])
        else None
    )
    in_play = (
        None
        if (match.ball_in_play is None or match.ball_in_play[index] == -1)
        else bool(match.ball_in_play[index])
    )
    missing_rows = (
        {team: not bool(match.row_present[index, 0]) for team in idx_obj.team_ids}
        if idx_obj.single_stream
        else {team: not bool(match.row_present[index, j]) for j, team in enumerate(idx_obj.team_ids)}
    )
    players = {
        p.player_id: {
            **state(j),
            'team_id': p.team_id,
            'on_pitch': None if match.on_pitch[index, j] == -1 else bool(match.on_pitch[index, j]),
            'shirt_number': idx_obj.shirt_by_pid[p.player_id],
        }
        for j, p in enumerate(match.players)
    }
    return {
        'index': int(index),
        'period': period,
        'source_frame_id': fid,
        'source_timestamp_s': float(match.timestamps[index]),
        'period_elapsed_s': float(match.timestamps[index] - p_start_s),
        'provider': match.provider,
        'match_id': match.match_id,
        'version': match.version,
        'pitch_dimensions_m': [match.pitch_length_m, match.pitch_width_m],
        'attacking_direction': idx_obj.att_dir_by_period[period],
        'direction_provenance': idx_obj.dir_prov_by_period[period],
        'pitch_provenance': idx_obj.pitch_prov,
        'roster_status': match.provenance.get('roster_status', 'unknown'),
        'observed_player_count': int(match.valid[index, :-1].sum()),
        'possession_team': None,
        'players': players,
        'ball': {**state(-1), 'z_m': z_m, 'source': match.provider},
        'event_ids': list(idx_obj.events_by_start_idx.get(index, ())),
        'quality_flags': {
            'missing_team_rows': missing_rows,
            'ball_conflict': bool(match.ball_conflict[index]),
            'ball_in_play': in_play,
        },
        'provenance': idx_obj.base_provenance,
    }


def _event_type_from_raw(raw_pairs: Tuple[Tuple[str, str], ...]) -> str:
    raw_d = dict(raw_pairs)
    if '__child_tag__' in raw_d:
        child = raw_d['__child_tag__']
        sub = raw_d.get('__sub_tag__')
        return f'{child}/{sub}' if sub else child
    t = raw_d.get('Type', '')
    st = raw_d.get('Subtype', '')
    return f'{t}:{st}' if (t and st) else (t or 'unknown')


def _extract_event_actor_and_team(raw_d: Dict[str, str]) -> Tuple[Optional[str], Optional[str]]:
    ct = raw_d.get('__child_tag__', '')
    actor_keys = (
        ('From',)
        + ((f'{ct}.Play.Player', f'{ct}.ShotAtGoal.Player', f'{ct}.Player', f'{ct}.PlayerIn', f'{ct}.Fouler', f'{ct}.Winner', f'{ct}.CausingPlayer') if ct else ())
    )
    team_keys = (
        ('Team',)
        + ((f'{ct}.Play.Team', f'{ct}.ShotAtGoal.Team', f'{ct}.Team', f'{ct}.TeamFouler', f'{ct}.WinnerTeam') if ct else ())
    )
    actor = next((raw_d[k] for k in actor_keys if raw_d.get(k)), None)
    team = next((raw_d[k] for k in team_keys if raw_d.get(k)), None)
    return actor, team


def _serialize_event(match: Match, ev: Event, idx_obj: Optional[_MatchReadIndex] = None) -> Dict[str, Any]:
    a = ev.start
    target_idx = a.index
    target_fid: Optional[int] = None
    target_ts: Optional[float] = None
    target_elapsed_s: Optional[float] = None
    if target_idx is not None and 0 <= target_idx < len(match.keys):
        target_period = int(match.keys[target_idx][0])
        target_fid = int(match.keys[target_idx][1])
        target_ts = float(match.timestamps[target_idx])
        if idx_obj is not None and target_period in idx_obj.period_bounds:
            target_elapsed_s = float(target_ts - idx_obj.period_bounds[target_period][2])
    jump_allowed = bool(ev.semantic_status == 'valid' and target_idx is not None)
    raw_d = dict(ev.raw)
    raw_summary = {
        k: raw_d[k]
        for k in ('Type', 'Subtype', 'Team', 'From', 'To', 'EventId', 'EventTime', '__child_tag__', '__sub_tag__')
        if k in raw_d and raw_d[k] != ''
    }
    actor_label, team_raw = _extract_event_actor_and_team(raw_d)
    team_id: Optional[str] = None
    actor_shirt: Optional[str] = None
    if idx_obj is not None:
        if team_raw and team_raw in idx_obj.raw_team_map:
            team_id = idx_obj.raw_team_map[team_raw]
        if actor_label and team_id is not None and (team_id, actor_label) in idx_obj.player_by_team_label:
            actor_shirt = idx_obj.player_by_team_label[(team_id, actor_label)]
        elif actor_label and actor_label in idx_obj.unique_player_by_label:
            u_team, u_shirt = idx_obj.unique_player_by_label[actor_label]
            if team_id is None:
                team_id = u_team
            if team_id == u_team:
                actor_shirt = u_shirt
    return {
        'event_id': ev.event_id,
        'event_type': _event_type_from_raw(ev.raw),
        'semantic_status': ev.semantic_status,
        'semantic_reasons': list(ev.semantic_reasons),
        'anchor_status': a.status,
        'period': a.period,
        'source_frame_id': a.source_frame_id,
        'source_timestamp_s': a.source_timestamp_s,
        'target_index': target_idx,
        'target_source_frame_id': target_fid,
        'target_source_timestamp_s': target_ts,
        'target_period_elapsed_s': target_elapsed_s,
        'time_delta_s': a.time_delta_s,
        'tolerance_s': a.tolerance_s,
        'jump_allowed': jump_allowed,
        'team_id': team_id,
        'actor_shirt_number': actor_shirt,
        'actor_source_label': actor_label,
        'raw_summary': raw_summary,
    }


def _sanitized_provenance(match: Match) -> Dict[str, Any]:
    p = dict(match.provenance)
    out: Dict[str, Any] = {}
    for k, v in p.items():
        if 'path' in k.lower() or 'dir' in k.lower() and k != 'direction_sources':
            continue
        if isinstance(v, tuple):
            out[k] = [list(x) if isinstance(x, tuple) else x for x in v]
        else:
            out[k] = v
    return out


def create_app(store: Optional[MatchStore] = None) -> FastAPI:
    match_store = store or MatchStore()
    app = FastAPI(
        title='TEMPO V2 Factual Replay API',
        version=API_VERSION,
        docs_url='/api/v2/docs',
        openapi_url='/api/v2/openapi.json',
    )
    app.state.store = match_store
    _index_lock = threading.Lock()
    _index_cache: Dict[Tuple[str, str], Tuple[str, _MatchReadIndex]] = {}

    def _get_index(handle: LoadedSnapshot) -> _MatchReadIndex:
        match = handle.match
        obj_id = handle.snapshot_id
        cache_key = (match.match_id, obj_id)
        with _index_lock:
            cached = _index_cache.get(cache_key)
            if cached is not None and cached[0] == obj_id:
                return cached[1]
        idx_obj = _MatchReadIndex(match)
        with _index_lock:
            _index_cache[cache_key] = (obj_id, idx_obj)
            while len(_index_cache) > match_store.max_resident:
                del _index_cache[next(iter(_index_cache))]
        return idx_obj

    def _resolve_match(match_id: str, snapshot_id: Optional[str] = None) -> Tuple[Optional[LoadedSnapshot], Optional[Response]]:
        if not match_id or not SAFE_ID_RE.match(match_id) or '..' in match_id:
            return None, _error_response(404, 'match_not_found', f'Unknown match_id {match_id!r}')
        if not match_store.has_match(match_id):
            return None, _error_response(404, 'match_not_found', f'Unknown match_id {match_id!r}')
        try:
            return match_store.capture(match_id, snapshot_id), None
        except SnapshotConflict as exc:
            return None, _error_response(409, 'snapshot_expired', str(exc))
        except TimeoutError as exc:
            return None, _error_response(503, 'match_loading_timeout', str(exc))
        except Exception as exc:
            return None, _error_response(503, 'source_unavailable_or_invalid', f'{type(exc).__name__}: {exc}')

    def _snapshot_response(handle, payload, **kwargs):
        return _strict_json_response({**payload, 'snapshot_id': handle.snapshot_id}, **kwargs)

    @app.get('/api/v2/health')
    def health() -> Response:
        snap = match_store.health_snapshot()
        return _strict_json_response({
            'status': 'ok',
            'api_version': API_VERSION,
            'snapshot_protocol': 'v2-003p.1',
            'contract_version': VERSION,
            **snap,
        })

    @app.get('/api/v2/matches')
    def list_matches() -> Response:
        return _strict_json_response({
            'api_version': API_VERSION,
            'snapshot_protocol': 'v2-003p.1',
            'contract_version': VERSION,
            'matches': match_store.list_catalog(),
        })

    @app.get('/api/v2/matches/{match_id}')
    def get_match_metadata(match_id: str, snapshot_id: Optional[str] = Query(default=None, max_length=64)) -> Response:
        handle, err = _resolve_match(match_id, snapshot_id)
        if err is not None:
            return err
        assert handle is not None
        match = handle.match
        entry = match_store.get_entry(match_id)
        idx_obj = _get_index(handle)

        return _snapshot_response(handle, {
            'api_version': API_VERSION,
            'snapshot_protocol': 'v2-003p.1',
            'contract_version': match.version,
            'match_id': match.match_id,
            'provider': match.provider,
            'display_name': entry.display_name,
            'match_date': entry.match_date,
            'competition': entry.competition,
            'validation_status': entry.validation_status,
            'official_checksum_verified': entry.official_checksum_verified,
            'units': list(match.provenance['units']),
            'pitch_dimensions_m': [match.pitch_length_m, match.pitch_width_m],
            'pitch_provenance': idx_obj.pitch_prov,
            'direction_declarations': {
                f'{p}:{t}': d for (p, t), d in match.directions.items()
            },
            'capabilities': dict(entry.capabilities),
            'periods': idx_obj.period_ranges,
            'roster': [
                {
                    'player_id': p.player_id,
                    'team_id': p.team_id,
                    'shirt_number': p.jersey_number if p.jersey_number != '' else None,
                    'source_label': p.source_label,
                }
                for p in match.players
            ],
            'quality_summary': idx_obj.quality_summary,
            'provenance': _sanitized_provenance(match),
            **handle.info(),
        })

    @app.get('/api/v2/matches/{match_id}/frames/{index}')
    def get_frame(match_id: str, index: int, snapshot_id: Optional[str] = Query(default=None, max_length=64)) -> Response:
        handle, err = _resolve_match(match_id, snapshot_id)
        if err is not None:
            return err
        assert handle is not None
        match = handle.match
        if index < 0 or index >= len(match.keys):
            return _error_response(
                404 if index >= 0 else 400,
                'frame_out_of_range',
                f'Frame index {index} outside [0, {len(match.keys) - 1}]',
            )
        return _snapshot_response(handle, _serialize_frame(match, _get_index(handle), index))

    @app.get('/api/v2/matches/{match_id}/seek')
    def seek_frame(
        match_id: str,
        snapshot_id: Optional[str] = Query(default=None, max_length=64),
        period: int = Query(..., ge=1),
        time_s: Optional[float] = Query(default=None),
        time_mode: Literal['source', 'period_elapsed'] = Query(default='source'),
        source_frame_id: Optional[int] = Query(default=None),
    ) -> Response:
        if (time_s is None) == (source_frame_id is None):
            return _error_response(
                422,
                'invalid_seek_params',
                'Provide exactly one of time_s or source_frame_id',
            )
        if time_s is not None and not math.isfinite(time_s):
            return _error_response(422, 'nonfinite_time', 'time_s must be finite')
        if source_frame_id is not None and source_frame_id < 0:
            return _error_response(422, 'negative_source_frame_id', 'source_frame_id must be >= 0')

        handle, err = _resolve_match(match_id, snapshot_id)
        if err is not None:
            return err
        assert handle is not None
        match = handle.match

        idx_obj = _get_index(handle)
        p_map = idx_obj.period_bounds
        if period not in p_map:
            return _error_response(404, 'period_not_found', f'Period {period} not present in match {match_id}')
        first_i, last_i, p_start_s = p_map[period]
        p_end_s = float(match.timestamps[last_i])

        if source_frame_id is not None:
            for idx in range(first_i, last_i + 1):
                if match.keys[idx][1] == source_frame_id:
                    return _snapshot_response(handle, {
                        'status': 'exact',
                        'match_id': match_id,
                        'period': period,
                        'index': idx,
                        'source_frame_id': source_frame_id,
                        'actual_source_timestamp_s': float(match.timestamps[idx]),
                        'actual_period_elapsed_s': float(match.timestamps[idx] - p_start_s),
                        'delta_s': 0.0,
                        'tie_break_policy': 'exact_source_key',
                    })
            return _snapshot_response(handle, {
                'status': 'missing_frame',
                'match_id': match_id,
                'period': period,
                'index': None,
                'source_frame_id': source_frame_id,
                'actual_source_timestamp_s': None,
                'actual_period_elapsed_s': None,
                'delta_s': None,
                'tie_break_policy': 'exact_source_key_no_cross_period_snap',
            })

        assert time_s is not None
        if time_mode == 'period_elapsed' and time_s < -BOUNDARY_SNAP_TOLERANCE_S:
            return _snapshot_response(handle, {
                'status': 'out_of_period_bounds',
                'match_id': match_id,
                'period': period,
                'time_mode': time_mode,
                'requested_time_s': float(time_s),
                'period_source_start_s': p_start_s,
                'period_source_end_s': p_end_s,
                'index': None,
                'source_frame_id': None,
                'actual_source_timestamp_s': None,
                'actual_period_elapsed_s': None,
                'delta_s': None,
                'tie_break_policy': 'earliest_index',
            })

        target_source_s = float(time_s) if time_mode == 'source' else float(p_start_s + time_s)
        if target_source_s < p_start_s - BOUNDARY_SNAP_TOLERANCE_S or target_source_s > p_end_s + BOUNDARY_SNAP_TOLERANCE_S:
            return _snapshot_response(handle, {
                'status': 'out_of_period_bounds',
                'match_id': match_id,
                'period': period,
                'time_mode': time_mode,
                'requested_time_s': float(time_s),
                'period_source_start_s': p_start_s,
                'period_source_end_s': p_end_s,
                'index': None,
                'source_frame_id': None,
                'actual_source_timestamp_s': None,
                'actual_period_elapsed_s': None,
                'delta_s': None,
                'tie_break_policy': 'earliest_index',
            })

        p_times = match.timestamps[first_i:last_i + 1]
        best_rel = int(np.argmin(np.abs(p_times - target_source_s)))
        idx = first_i + best_rel
        actual_source_s = float(match.timestamps[idx])
        delta_s = float(actual_source_s - target_source_s)
        if abs(delta_s) <= 1e-6:
            status = 'exact'
        elif abs(delta_s) <= MAX_SEEK_GAP_S:
            status = 'nearest_within_cadence'
        else:
            return _snapshot_response(handle, {
                'status': 'unresolved_gap',
                'match_id': match_id,
                'period': period,
                'time_mode': time_mode,
                'requested_time_s': float(time_s),
                'nearest_candidate_source_timestamp_s': actual_source_s,
                'delta_s': delta_s,
                'max_seek_gap_s': MAX_SEEK_GAP_S,
                'index': None,
                'source_frame_id': None,
                'actual_source_timestamp_s': None,
                'actual_period_elapsed_s': None,
                'tie_break_policy': 'earliest_index',
            })

        return _snapshot_response(handle, {
            'status': status,
            'match_id': match_id,
            'period': period,
            'time_mode': time_mode,
            'requested_time_s': float(time_s),
            'index': idx,
            'source_frame_id': int(match.keys[idx][1]),
            'actual_source_timestamp_s': actual_source_s,
            'actual_period_elapsed_s': float(actual_source_s - p_start_s),
            'delta_s': delta_s,
            'tie_break_policy': 'earliest_index',
        })

    @app.get('/api/v2/matches/{match_id}/frames')
    def get_frame_chunk(
        match_id: str,
        snapshot_id: Optional[str] = Query(default=None, max_length=64),
        start: int = Query(0),
        count: int = Query(50),
    ) -> Response:
        if start < 0:
            return _error_response(400, 'invalid_start', 'start must be >= 0')
        if count < 1 or count > MAX_CHUNK_FRAMES:
            return _error_response(
                422,
                'invalid_chunk_count',
                f'count must be between 1 and {MAX_CHUNK_FRAMES}',
                max_chunk_frames=MAX_CHUNK_FRAMES,
            )

        handle, err = _resolve_match(match_id, snapshot_id)
        if err is not None:
            return err
        assert handle is not None
        match = handle.match

        n_frames = len(match.keys)
        if start >= n_frames:
            return _error_response(404, 'start_out_of_range', f'start {start} >= total frames {n_frames}')

        idx_obj = _get_index(handle)
        p_map = idx_obj.period_bounds
        start_period = int(match.keys[start][0])
        _, p_last_i, _ = p_map[start_period]
        req_end = start + count
        end_excl = min(req_end, p_last_i + 1)
        truncated = req_end > (p_last_i + 1)
        next_index = end_excl if end_excl < n_frames else None
        next_period = int(match.keys[next_index][0]) if next_index is not None else None

        frames = [{**_serialize_frame(match, idx_obj, i), 'snapshot_id': handle.snapshot_id} for i in range(start, end_excl)]
        return _snapshot_response(handle, {
            'api_version': API_VERSION,
            'snapshot_protocol': 'v2-003p.1',
            'contract_version': match.version,
            'match_id': match.match_id,
            'provider': match.provider,
            'period': start_period,
            'requested_start': start,
            'requested_count': count,
            'returned_count': len(frames),
            'truncated_at_period_boundary': truncated,
            'next_index': next_index,
            'next_period': next_period,
            'frames': frames,
        })

    @app.get('/api/v2/matches/{match_id}/events')
    def list_events(
        match_id: str,
        snapshot_id: Optional[str] = Query(default=None, max_length=64),
        period: Optional[int] = Query(default=None, ge=1),
        semantic_status: Optional[Literal['valid', 'unresolved', 'invalid_source']] = Query(default=None),
        anchor_status: Optional[str] = Query(default=None),
        event_type: Optional[str] = Query(default=None),
        min_time_s: Optional[float] = Query(default=None),
        max_time_s: Optional[float] = Query(default=None),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50),
    ) -> Response:
        if limit < 1 or limit > MAX_EVENTS_PAGE:
            return _error_response(422, 'invalid_limit', f'limit must be between 1 and {MAX_EVENTS_PAGE}')
        if min_time_s is not None and not math.isfinite(min_time_s):
            return _error_response(422, 'nonfinite_time', 'min_time_s must be finite')
        if max_time_s is not None and not math.isfinite(max_time_s):
            return _error_response(422, 'nonfinite_time', 'max_time_s must be finite')

        handle, err = _resolve_match(match_id, snapshot_id)
        if err is not None:
            return err
        assert handle is not None
        match = handle.match

        idx_obj = _get_index(handle)
        filtered: List[Dict[str, Any]] = []
        for ev in match.events:
            item = _serialize_event(match, ev, idx_obj)
            if period is not None and item['period'] != period:
                continue
            if semantic_status is not None and item['semantic_status'] != semantic_status:
                continue
            if anchor_status is not None and item['anchor_status'] != anchor_status:
                continue
            if event_type is not None and event_type.lower() not in item['event_type'].lower():
                continue
            ts = item['source_timestamp_s']
            if min_time_s is not None and (ts is None or ts < min_time_s):
                continue
            if max_time_s is not None and (ts is None or ts > max_time_s):
                continue
            filtered.append(item)

        page = filtered[offset:offset + limit]
        return _snapshot_response(handle, {
            'api_version': API_VERSION,
            'snapshot_protocol': 'v2-003p.1',
            'contract_version': match.version,
            'match_id': match.match_id,
            'total_match_events': len(match.events),
            'filtered_count': len(filtered),
            'offset': offset,
            'limit': limit,
            'returned_count': len(page),
            'events': page,
        })

    @app.get('/api/v2/matches/{match_id}/events/{event_id}/jump')
    def jump_to_event(match_id: str, event_id: str, snapshot_id: Optional[str] = Query(default=None, max_length=64)) -> Response:
        if not event_id or not SAFE_ID_RE.match(event_id):
            return _error_response(404, 'event_not_found', f'Unknown event_id {event_id!r}')
        handle, err = _resolve_match(match_id, snapshot_id)
        if err is not None:
            return err
        assert handle is not None
        match = handle.match

        idx_obj = _get_index(handle)
        ev_obj = idx_obj.event_by_id.get(event_id)
        if ev_obj is None:
            return _error_response(404, 'event_not_found', f'Event {event_id!r} not found in {match_id}')

        item = _serialize_event(match, ev_obj, idx_obj)
        if not item['jump_allowed'] or item['target_index'] is None:
            return _snapshot_response(handle, 
                {
                    'jump_allowed': False,
                    'match_id': match_id,
                    'event': item,
                    'reason': 'Unresolved or unsynchronized event cannot jump to a canonical frame.',
                },
                status_code=409,
            )

        idx = int(item['target_index'])
        return _snapshot_response(handle, {
            'jump_allowed': True,
            'match_id': match_id,
            'event': item,
            'frame': {**_serialize_frame(match, idx_obj, idx), 'snapshot_id': handle.snapshot_id},
        })

    @app.get('/', include_in_schema=False)
    def root_redirect() -> Response:
        return RedirectResponse(url='/v2', status_code=307)

    @app.get('/v2', include_in_schema=False)
    @app.get('/v2/', include_in_schema=False)
    def v2_workspace() -> Response:
        index_path = WEB_DIR / 'index.html'
        if not index_path.is_file():
            return _error_response(404, 'web_asset_missing', 'V2 workspace shell is unavailable')
        return Response(
            content=index_path.read_bytes(),
            status_code=200,
            media_type='text/html; charset=utf-8',
            headers=WEB_SECURITY_HEADERS,
        )

    @app.get('/v2/static/{asset_name}', include_in_schema=False)
    def v2_static_asset(asset_name: str) -> Response:
        media_type = WEB_STATIC_MIME.get(asset_name)
        if media_type is None:
            return _error_response(404, 'web_asset_not_found', f'Unknown web asset {asset_name!r}')
        asset_path = (WEB_DIR / asset_name).resolve()
        if not asset_path.is_relative_to(WEB_DIR.resolve()) or not asset_path.is_file():
            return _error_response(404, 'web_asset_not_found', f'Unknown web asset {asset_name!r}')
        return Response(
            content=asset_path.read_bytes(),
            status_code=200,
            media_type=media_type,
            headers=WEB_SECURITY_HEADERS,
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> Response:
        return _error_response(500, 'internal_error', f'{type(exc).__name__}')

    from v2.api.science import install_science
    install_science(app, _resolve_match, _error_response)
    return app
