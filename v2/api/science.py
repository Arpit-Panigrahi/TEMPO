"""Exact-snapshot read-only adapters to frozen research functions (003P-A)."""
from collections import OrderedDict
import hashlib
import json
import math
from pathlib import Path
import threading
from typing import Literal, Optional

import numpy as np
from fastapi import Query, Request
from fastapi.responses import Response
from v2.features.structure import compute_frame_descriptive_features
from v2.features.geometry import convex_hull_2d
from v2.features.relations import build_frame_relational_graph
from v2.features.arrival import build_metric_grid
from v2.features.passing import DEFAULT_BALL_SPEED_MPS, DEFAULT_PATH_STEP_M, DEFAULT_GRACE_START_M
from v2.features.reachability import evaluate_frame_reachability, evaluate_frame_reachability_passing
from v2.features.temporal import compute_frame_temporal_dynamics
from v2.research.forecasting_baselines import ForecastConfig, MODEL_NAMES, extract_past_kinematics_for_anchor, rollout_baselines_over_steps

VERSION = 'v2-003p.science.1'
MAX_ENTRIES = 64
MAX_BYTES = 8 * 1024 * 1024
MAX_PAYLOAD = 512 * 1024
# Conservative display gate, not a calibrated biomechanical classifier.
GROSS_SPEED_MPS = 15.0
LAYERS = ('shape', 'space', 'passing', 'relations', 'changes', 'forecast', 'candidates', 'benchmark')


def finite(value):
    if isinstance(value, np.ndarray):
        return finite(value.tolist())
    if isinstance(value, np.generic):
        return finite(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [finite(v) for v in value]
    return value


def quality(match, index):
    observed = match.valid[index, :-1]
    velocities = match.velocity_valid[index, :-1] & observed
    speeds = np.linalg.norm(match.velocity[index, :-1], axis=1)
    return {
        'observed_player_count': int(observed.sum()),
        'observed_mask': observed.tolist(),
        'velocity_valid_mask': velocities.tolist(),
        'missing_velocity_count': int((observed & ~velocities).sum()),
        'ball_observed': bool(match.valid[index, -1]),
        'gross_speed_threshold_mps': GROSS_SPEED_MPS,
        'gross_speed_player_ids': [p.player_id for j, p in enumerate(match.players)
                                  if velocities[j] and (not np.isfinite(speeds[j]) or speeds[j] > GROSS_SPEED_MPS)],
        'max_observed_speed_mps': float(speeds[velocities].max()) if velocities.any() else None,
    }


def compute(handle, index, layer, player_id, team_id, horizon_s, baseline):
    m = handle.match
    q = quality(m, index)
    result = {
        'api_version': VERSION, 'match_id': m.match_id, 'snapshot_id': handle.snapshot_id,
        'period': int(m.keys[index][0]), 'canonical_index': index,
        'source_frame_id': int(m.keys[index][1]), 'source_timestamp_s': float(m.timestamps[index]),
        'actual_source_timestamp': float(m.timestamps[index]),
        'source_timestamp_channels_s': finite(m.source_timestamps[index]),
        'model_version': {'shape': 'v2-002a.features.1', 'relations': 'v2-002e.relations.1', 'space': 'v2-002d.reachability.1', 'passing': 'v2-002d.reachability.1', 'changes': 'v2-002f.temporal.1', 'forecast': 'v2-002h.forecasting.1', 'candidates': 'v2-002g.baselines.1', 'benchmark': 'v2-002h.forecasting.1'}[layer], 'layer': layer, 'units': {'distance': 'm', 'time': 's', 'speed': 'm/s', 'area': 'm2'},
        'quality': q, 'claim_class': 'DESCRIPTIVE' if layer in ('shape', 'relations') else 'ASSUMPTION_CONDITIONAL',
        'assumptions': ['Observed cohort only; membership and attacking direction unknown.',
                        'Exploratory; uncalibrated models; no probability, marking, or causal claim.'],
        'available': True, 'reason': None, 'data': None, 'future_information_used': False,
    }
    if layer in ('candidates', 'benchmark'):
        return {**result, 'available': False, 'reason': 'artifact_provenance_not_verified',
                'remediation': 'Verify saved artifact bytes, source/config hashes and exact keys against registry or regenerate in new evidence before enabling.'}
    if layer in ('space', 'passing', 'changes', 'forecast'):
        if q['gross_speed_player_ids'] or q['missing_velocity_count']:
            return {**result, 'available': False, 'reason': 'gross_velocity_anomaly' if q['gross_speed_player_ids'] else 'observed_cohort_velocity_incomplete'}
    if layer == 'shape':
        features = compute_frame_descriptive_features(m, index).to_dict()
        hulls = {}
        for team in m.team_ids:
            cols = [j for j, p in enumerate(m.players) if p.team_id == team and m.valid[index, j]]
            hulls[team] = convex_hull_2d(m.xy[index, cols])
        data = {'features': features, 'hulls_xy_m': hulls}
    elif layer == 'relations':
        data = build_frame_relational_graph(m, index)
        if player_id:
            data = {**data, 'edges': {k: [e for e in edges if player_id in (e['src_id'], e['dst_id'])]
                                     for k, edges in data['edges'].items()}}
    elif layer == 'space':
        xs, ys, points = build_metric_grid(m.pitch_length_m, m.pitch_width_m, 5.0)
        if len(points) > 1000:
            return {**result, 'available': False, 'reason': 'grid_limit_exceeded'}
        raw = evaluate_frame_reachability(m, index, grid_points_xy_m=points)
        data = {k: v for k, v in raw.items() if not k.startswith('_')}
        data = {**data, 'grid_points_xy_m': points, 'grid_x_m': xs, 'grid_y_m': ys,
                'margin_lower_s': raw['_margin_lo_grid'], 'margin_upper_s': raw['_margin_hi_grid']}
        result = {**result, 'available': raw['evaluation_valid'], 'reason': '+'.join(raw['unavailable_reasons']) or None}
    elif layer == 'passing':
        raw = evaluate_frame_reachability_passing(m, index)
        candidates = [c for c in raw['candidates'] if (not team_id or c['hypothetical_receiving_team'] == team_id)
                      and (not player_id or c['receiver_player_id'] == player_id)]
        data = {**raw, 'candidates': candidates[:32], 'ball_speed_mps': DEFAULT_BALL_SPEED_MPS, 'path_step_m': DEFAULT_PATH_STEP_M, 'grace_start_m': DEFAULT_GRACE_START_M,
                'hypothesis': 'Straight hypothetical ground pass; not an observed pass or receiver inference.'}
        if player_id and q['ball_observed']:
            j = next(j for j, p in enumerate(m.players) if p.player_id == player_id)
            if m.valid[index, j] and raw['anchor_status'] == 'evaluated':
                data = {**data, 'lane_xy_m': [m.xy[index, -1], m.xy[index, j]]}
        result = {**result, 'available': raw['anchor_status'] == 'evaluated' and any(c['valid'] for c in candidates),
                  'reason': None if any(c['valid'] for c in candidates) else raw['anchor_status'] if raw['anchor_status'] != 'evaluated' else 'no_eligible_receiver'}
    elif layer == 'changes':
        # Guard the entire 5-second prefix used by F, not just the current frame.
        k = index
        while k >= 0 and m.keys[k][0] == m.keys[index][0] and m.timestamps[index] - m.timestamps[k] <= 5.08:
            pq = quality(m, k)
            if pq['gross_speed_player_ids']:
                return {**result, 'available': False, 'reason': 'gross_velocity_anomaly_in_lookback'}
            k -= 1
        data = compute_frame_temporal_dynamics(m, index)
    else:
        cfg = ForecastConfig()
        past = extract_past_kinematics_for_anchor(m, index, cfg)
        if not player_id or player_id not in past['player_ids']:
            return {**result, 'available': False, 'reason': 'select_player_with_two_valid_past_velocities'}
        if len(past['player_ids']) != q['observed_player_count']:
            return {**result, 'available': False, 'reason': 'forecast_common_cohort_incomplete'}
        if index and quality(m, index - 1)['gross_speed_player_ids']:
            return {**result, 'available': False, 'reason': 'gross_velocity_anomaly_in_lookback'}
        steps = int(round(horizon_s / 0.04))
        rollouts = rollout_baselines_over_steps(past['x0'], past['v0'], past['a0_raw'], [0.04] * steps, cfg)
        j = past['player_ids'].index(player_id)
        data = {'model_version': cfg.model_version, 'config': cfg.to_dict(), 'baseline': baseline,
                'player_id': player_id, 'horizon_s': horizon_s, 'step_s': 0.04,
                'predicted_xy_m': rollouts[baseline]['pos'][:, j], 'ground_truth_included': False,
                'integration_assumption': 'Fixed 0.04s forward steps; no future cadence read.'}
    return {**result, 'model_version': data.get('model_version', data.get('features', {}).get('feature_version', VERSION)), 'data': data}


def install_science(app, resolve, error):
    cache = OrderedDict()
    lock = threading.Lock()
    root = Path(__file__).resolve().parents[2]
    files = [Path(__file__), *sorted((root / 'v2/features').glob('*.py')), root / 'v2/research/forecasting_baselines.py']
    implementation = hashlib.sha256(b''.join(p.read_bytes() for p in files)).hexdigest()
    app.state.science_cache = cache

    @app.get('/api/v2/science/capabilities')
    def capabilities():
        return {'api_version': VERSION, 'layers': list(LAYERS), 'pause_to_inspect': True,
                'artifact_layers_unavailable': ['candidates', 'benchmark'], 'max_cache_entries': MAX_ENTRIES,
                'max_cache_bytes': MAX_BYTES, 'implementation_sha256': implementation}

    @app.get('/api/v2/matches/{match_id}/science/{layer}')
    def science(request: Request, match_id: str,
                layer: Literal['shape', 'space', 'passing', 'relations', 'changes', 'forecast', 'candidates', 'benchmark'],
                snapshot_id: str = Query(..., min_length=1, max_length=64),
                frame_index: int = Query(..., ge=0), player_id: Optional[str] = Query(None, max_length=128),
                team_id: Optional[Literal['home', 'away']] = None,
                horizon_s: float = Query(1.0, ge=0.4, le=2.0),
                baseline: Literal['F0_stationary', 'F1_constant_velocity', 'F2_accel_limited_physics', 'F3_reactive_proximity'] = 'F1_constant_velocity'):
        if horizon_s not in (0.4, 1.0, 2.0):
            return error(422, 'invalid_horizon', 'Use 0.4, 1.0 or 2.0 seconds')
        allowed = {'snapshot_id', 'frame_index', 'player_id', 'team_id', 'horizon_s', 'baseline'}
        if set(request.query_params) - allowed:
            return error(422, 'unknown_parameter', 'Unsupported scientific query parameter')
        handle, err = resolve(match_id, snapshot_id)
        if err is not None:
            return err
        if frame_index >= len(handle.match.keys):
            return error(404, 'frame_out_of_range', 'Frame not present')
        if player_id and player_id not in {p.player_id for p in handle.match.players}:
            return error(422, 'unknown_player', 'Player not present in snapshot')
        key = (match_id, snapshot_id, frame_index, layer, player_id, team_id, horizon_s, baseline, implementation)
        # At most one active computation and no queued scientific work. Cache hits
        # and in-flight duplicates retry explicitly rather than consuming threads.
        if not lock.acquire(blocking=False):
            return error(503, 'science_busy', 'Analysis busy; retry while paused')
        try:
            if key in cache:
                payload = cache[key]
                cache.move_to_end(key)
            else:
                result = {**compute(handle, frame_index, layer, player_id, team_id, horizon_s, baseline),
                          'implementation_sha256': implementation}
                payload = json.dumps(finite(result), allow_nan=False, separators=(',', ':')).encode()
                if len(payload) > MAX_PAYLOAD:
                    return error(503, 'analysis_payload_limit', 'Analysis exceeds bounded response size')
                cache[key] = payload
                while len(cache) > MAX_ENTRIES or sum(map(len, cache.values())) > MAX_BYTES:
                    cache.popitem(last=False)
            return Response(payload, media_type='application/json')
        finally:
            lock.release()
