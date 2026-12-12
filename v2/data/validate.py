"""Run: python -B -m v2.data.validate --output <new-report.json>.

Read-only input; exclusive report creation, no raw observations exported.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

import numpy as np
import psutil

from v2.data.providers.metrica import load_match
from v2.data.providers.idsse import load_match as load_idsse_match
from v2.data.raw_oracle import scan_tracking, golden_coordinates, raw_events, raw_quality
from v2.data.idsse_oracle import idsse_parity_and_quality
from v2.data.integrity import check_columns


def select_frames(match):
    selected = set()
    for period in sorted({k[0] for k in match.keys}):
        ix = np.array([i for i, k in enumerate(match.keys) if k[0] == period])
        selected.update(int(ix[j]) for j in np.linspace(0, len(ix)-1, 5, dtype=int))
        for missing in [~match.valid[ix, :-1].all(axis=1), ~match.valid[ix, -1]]:
            hits = np.flatnonzero(missing)
            if len(hits):
                selected.add(int(ix[hits[0]]))
    return sorted(selected)


def parity(match, base):
    scanned = [scan_tracking(base/f'Sample_Game_1_RawTrackingData_{s}_Team.csv', match.pitch_length_m, match.pitch_width_m) for s in ('Home','Away')]
    failures = check_columns(match, [x[2] for x in scanned], [x[0] for x in scanned])
    if failures:
        return [], [], failures
    selected = select_frames(match)
    selected_keys = {match.keys[i] for i in selected}
    lookup = {k: i for i, k in enumerate(match.keys)}
    sources, golden, failures = [], [], []
    offset = 0
    for side, name in enumerate(('Home', 'Away')):
        path = base/f'Sample_Game_1_RawTrackingData_{name}_Team.csv'
        labels, jerseys, records = scanned[side]
        sources.append(records)
        expected_keys = {match.keys[i] for i in np.flatnonzero(match.row_present[:, side])}
        if set(records) != expected_keys:
            failures.append(f'{name}: key coverage')
        roster = match.players[offset:offset+len(labels)]
        if tuple(p.source_label for p in roster) != labels or tuple(p.jersey_number for p in roster) != jerseys:
            failures.append(f'{name}: identities')
        if match.provider != 'metrica' or any(p.team_id != name.lower() or p.player_id != f'metrica:{match.match_id}:{name.lower()}:{label}' for p,label in zip(roster,labels)):
            failures.append(f'{name}: provider/team/player identity')
        max_clock = 0.
        for key, (ts, mask, _) in records.items():
            i = lookup[key]
            max_clock = max(max_clock, abs(match.source_timestamps[i, side]-ts))
            if tuple(match.valid[i, offset:offset+len(labels)]) != mask[:-1]:
                failures.append(f'{name}: player masks {key}')
        if max_clock > 1e-6:
            failures.append(f'{name}: clocks')
        points = golden_coordinates(path, selected_keys, match.pitch_length_m, match.pitch_width_m)
        for key, coords in points.items():
            i, errors = lookup[key], []
            for j, point in enumerate(coords[:-1]):
                if point is not None:
                    residual = np.abs(match.xy[i, offset+j]-point)
                    if not np.isfinite(residual).all():
                        failures.append('nonfinite coordinate residual')
                    else:
                        errors.append(float(np.max(residual)))
            golden.append({'team': name, 'period': key[0], 'source_frame_id': key[1],
                           'observed_players_compared': len(errors), 'missing_player_count': sum(p is None for p in coords[:-1]),
                           'source_ball_observed': coords[-1] is not None,
                           'canonical_ball_observed': bool(match.valid[i, -1]),
                           'identity_and_mask_comparison': 'exact' if not failures else 'see_failures',
                           'max_coordinate_error_m': max(errors, default=0.), 'max_source_clock_error_s': max_clock})
        offset += len(labels)
    for key, i in lookup.items():
        balls = [r[key][2] for r in sources if key in r and r[key][2] is not None]
        conflict = len(balls) == 2 and max(abs(a-b) for a,b in zip(*balls)) > 1e-6
        expected_valid = bool(balls) and not conflict
        if bool(match.valid[i, -1]) != expected_valid or bool(match.ball_conflict[i]) != conflict:
            failures.append(f'ball mask {key}')
        if i in selected and expected_valid:
            golden.append({'team': 'ball', 'period': key[0], 'source_frame_id': key[1],
                           'max_coordinate_error_m': float(np.max(np.abs(match.xy[i, -1]-balls[0])))})
    if any(not np.isfinite(g['max_coordinate_error_m']) or g['max_coordinate_error_m'] > 1e-6 for g in golden):
        failures.append('coordinate tolerance')
    return selected, golden, failures


def event_parity(match, base):
    rows = raw_events(base/'Sample_Game_1_RawEventsData.csv')
    raw_sources = [scan_tracking(base/f'Sample_Game_1_RawTrackingData_{s}_Team.csv', match.pitch_length_m, match.pitch_width_m)[2] for s in ('Home','Away')]
    keys = sorted(set(raw_sources[0]) | set(raw_sources[1]))
    lookup = {k: (i, next(s[k][0] for s in raw_sources if k in s)) for i,k in enumerate(keys)}
    failures, examples, statuses, unmatched, anomalies = [], [], Counter(), [], []
    if len(rows) != len(match.events):
        failures.append('event count')
    for ordinal, (raw, event) in enumerate(zip(rows, match.events), 1):
        if tuple(raw.items()) != event.raw or event.event_id != f'row:{ordinal}':
            failures.append(f'raw event {ordinal}')
        for end, anchor in [('Start', event.start), ('End', event.end)]:
            key = int(raw['Period']), int(raw[f'{end} Frame'])
            ts = float(raw[f'{end} Time [s]'])
            invalid = key[1] < 0 or ts < 0
            idx, clock = lookup.get(key, (None,None))
            if invalid:
                idx, clock = None, None
            delta = clock-ts if clock is not None else None
            expected = 'invalid_source' if invalid else ('missing_frame' if delta is None else ('exact' if abs(delta) <= 1e-6 else 'clock_mismatch'))
            statuses[f'{end}:{expected}'] += 1
            if expected != 'exact':
                unmatched.append({'event_id': event.event_id, 'endpoint': end, 'anchor': asdict(anchor)})
            expected_anchor = {'status': expected, 'period': key[0], 'source_frame_id': key[1], 'source_timestamp_s': ts, 'index': idx, 'time_delta_s': delta, 'tolerance_s': None}
            if asdict(anchor) != expected_anchor:
                failures.append(f'event alignment {ordinal}:{end}')
            if idx is not None and (idx >= len(match.keys) or match.keys[idx] != key or not np.isfinite(match.timestamps[idx]) or abs(match.timestamps[idx]-clock) > 1e-6):
                failures.append(f'canonical event destination {ordinal}:{end}')
        reasons = []
        sf,ef = int(raw['Start Frame']),int(raw['End Frame'])
        st,et = float(raw['Start Time [s]']),float(raw['End Time [s]'])
        if min(sf,ef,st,et) < 0:
            reasons.append('negative_bound')
        unresolved = ef == 0 and et == 0 and (int(raw['Period']),0) not in lookup
        if unresolved:
            reasons.append('unresolved_end_zero')
        elif ef < sf:
            reasons.append('reversed_frame_interval')
        if not unresolved and et < st:
            reasons.append('reversed_time_interval')
        sem = 'invalid_source' if any(r != 'unresolved_end_zero' for r in reasons) else ('unresolved' if reasons else 'valid')
        if event.semantic_status != sem or event.semantic_reasons != tuple(reasons):
            failures.append(f'event source semantics {ordinal}')
        statuses[f'semantic:{sem}'] += 1
        if reasons:
            anomalies.append({'event_id':event.event_id,'status':sem,'reasons':reasons})
        if len(examples) < 3 and event.start.status == event.end.status == 'exact':
            examples.append({'event_id': event.event_id, 'id_origin': 'one-based CSV record, not provider-assigned ID',
                             'type': raw['Type'], 'start': asdict(event.start), 'end': asdict(event.end)})
    return {'count': len(rows), 'endpoint_status_counts': dict(statuses), 'examples': examples,
            'unmatched_endpoints': unmatched,
            'source_semantic_anomalies': anomalies,
            'failures': failures, 'minimum_three_status': 'PASS' if len(examples) >= 3 else 'BLOCKED'}


def quality(match):
    periods = []
    for p in sorted({k[0] for k in match.keys}):
        ix = [i for i,k in enumerate(match.keys) if k[0] == p]
        times = match.timestamps[ix]
        missing = ~match.valid[ix,-1]
        transitions = np.diff(np.r_[False,missing,False].astype(int))
        starts, ends = np.flatnonzero(transitions == 1), np.flatnonzero(transitions == -1)
        lengths = ends-starts
        periods.append({'period': p, 'frames': len(ix), 'first_key': match.keys[ix[0]],
                        'last_key': match.keys[ix[-1]], 'source_start_s': float(times[0]),
                        'source_end_s': float(times[-1]), 'observed_span_s': float(times[-1]-times[0]),
                        'cadence_s': dict(Counter(str(round(float(x), 8)) for x in np.diff(times))),
                        'missing_ball_frames':int(missing.sum()), 'missing_ball_runs':len(starts),
                        'longest_missing_ball_frames':int(lengths.max()) if len(lengths) else 0,
                        'longest_missing_ball_start_frame':match.keys[ix[int(starts[np.argmax(lengths)])]][1] if len(lengths) else None})
    bounds = (match.xy[..., 0] < 0) | (match.xy[..., 0] > match.pitch_length_m) | (match.xy[..., 1] < 0) | (match.xy[..., 1] > match.pitch_width_m)
    single_stream = match.row_present.shape[1] == 1
    out = {'periods': periods, 'frames': len(match.keys), 'roster_players': len(match.players),
           'source_rows': match.row_present.sum(axis=0).tolist(),
           'unmatched_home_rows': 0 if single_stream else int(np.sum(match.row_present[:, 0] & ~match.row_present[:, 1])),
           'unmatched_away_rows': 0 if single_stream else int(np.sum(match.row_present[:, 1] & ~match.row_present[:, 0])),
           'duplicate_keys': 0, 'player_valid': int(match.valid[:, :-1].sum()),
           'player_unknown': int((~match.valid[:, :-1]).sum()), 'ball_valid': int(match.valid[:, -1].sum()),
           'ball_unknown': int((~match.valid[:, -1]).sum()), 'ball_conflicts': int(match.ball_conflict.sum()),
           'velocity_valid': int(match.velocity_valid.sum()), 'velocity_unknown': int((~match.velocity_valid).sum()),
           'on_pitch_unknown': int((match.on_pitch == -1).sum()),
           'on_pitch_denominator':int(match.on_pitch.size),
           'observed_player_count_histogram':dict(Counter(str(int(x)) for x in match.valid[:,:-1].sum(axis=1))),
           'out_of_bounds_observed': int((bounds & match.valid).sum()),
           'direction': 'unknown; no authoritative direction metadata in source headers',
           'substitution_status': 'unknown for every roster slot, including observed; no authoritative membership source',
           'pitch_status':match.provenance['pitch_status'], 'pitch_source':match.provenance['pitch_source']}
    if match.ball_z_valid is not None:
        out['ball_z_valid'] = int(match.ball_z_valid.sum())
    if match.ball_in_play is not None:
        out['ball_in_play_counts'] = {
            'active': int((match.ball_in_play == 1).sum()),
            'inactive': int((match.ball_in_play == 0).sum()),
            'unknown': int((match.ball_in_play == -1).sum()),
        }
    return out


ALLOWED_REPORT_DIRS = (
    'v2_001a', 'v2_001a_r1', 'v2_001b', 'v2_001b_r1',
    'v2_001c', 'v2_001d2', 'v2_001d3', 'v2_001e_r1', 'v2_001e_review',
)


def _validate_output_path(output: Path) -> Path:
    reports_root = Path('v2/experiments/reports').resolve()
    allowed = [reports_root / name for name in ALLOWED_REPORT_DIRS]
    if output.is_symlink():
        raise ValueError('output must be new within ticket report directory')
    cur = output.parent
    while True:
        if cur.exists() and cur.is_symlink():
            raise ValueError('output must be new within ticket report directory')
        if cur.parent == cur:
            break
        cur = cur.parent
    resolved = output.resolve()
    if not any(resolved.is_relative_to(root) and resolved != root for root in allowed):
        raise ValueError('output must be new within ticket report directory')
    if output.exists() or resolved.exists():
        raise ValueError('output must be new within ticket report directory')
    return resolved


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--provider', choices=('metrica', 'idsse'), default='metrica')
    parser.add_argument('--data', type=Path, default=None)
    parser.add_argument('--match-id', default=None)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    data_dir = args.data if args.data is not None else Path('data' if args.provider == 'metrica' else 'data/idsse') / ('metrica' if args.provider == 'metrica' else '')
    _validate_output_path(args.output)
    started = time.perf_counter()
    if args.provider == 'idsse':
        match = load_idsse_match(data_dir, match_id=args.match_id)
        selected, golden, failures, events, raw_audit = idsse_parity_and_quality(match, data_dir, match_id=args.match_id)
        canonical_quality = quality(match) if not failures else {'status':'untrusted; quality skipped'}
        if not failures and raw_audit['observed_player_count_histogram'] != canonical_quality['observed_player_count_histogram']:
            failures.append('raw quality observed-count mismatch')
        if not failures and sum(g['out_of_bounds'] for g in raw_audit['boundary_groups'].values()) != canonical_quality['out_of_bounds_observed']:
            failures.append('raw quality boundary mismatch')
        for raw_period, canonical_period in zip(raw_audit['periods'], canonical_quality.get('periods', [])):
            for key in ('period','frames','missing_ball_frames','missing_ball_runs','longest_missing_ball_frames','longest_missing_ball_start_frame'):
                if raw_period[key] != canonical_period[key]:
                    failures.append(f'raw quality {key}')
        scope = 'IDSSE conversion parity only; not research validation or product acceptance'
    else:
        match = load_match(data_dir)
        selected, golden, failures = parity(match, data_dir)
        events = event_parity(match, data_dir) if not failures else {'failures':['tracking integrity failed; event destinations untrusted'], 'minimum_three_status':'BLOCKED'}
        raw_audit = raw_quality(data_dir,match.pitch_length_m,match.pitch_width_m)
        canonical_quality = quality(match) if not failures else {'status':'untrusted; quality skipped'}
        if not failures and raw_audit['observed_player_count_histogram'] != canonical_quality['observed_player_count_histogram']:
            failures.append('raw quality observed-count mismatch')
        if not failures and sum(g['out_of_bounds'] for g in raw_audit['boundary_groups'].values()) != canonical_quality['out_of_bounds_observed']:
            failures.append('raw quality boundary mismatch')
        for raw_period, canonical_period in zip(raw_audit['periods'],canonical_quality.get('periods',[])):
            for key in ('period','frames','missing_ball_frames','missing_ball_runs','longest_missing_ball_frames','longest_missing_ball_start_frame'):
                if raw_period[key] != canonical_period[key]: failures.append(f'raw quality {key}')
        scope = 'Metrica conversion parity only; not research validation, IDSSE or product acceptance'
    report = {'claim_status': 'exploratory', 'version': match.version,
              'status': 'PASS' if not failures and not events['failures'] and len(selected) >= 10 and events['minimum_three_status'] == 'PASS' else 'FAIL',
              'scope': scope,
              'provenance': dict(match.provenance), 'quality': canonical_quality, 'independent_raw_quality':raw_audit,
              'golden_frame_count': len(selected), 'golden_comparisons': golden,
              'tracking_failures': failures, 'events': events,
              'git_head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip(),
              'dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], text=True).strip()),
              'machine': {'platform': platform.platform(), 'python': sys.version, 'numpy': np.__version__},
              'runtime_s': time.perf_counter()-started,
              'peak_memory_bytes': getattr(psutil.Process().memory_info(), 'peak_wset', None),
              'source_code_sha256': {str(p).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in Path('v2').rglob('*.py') if 'experiments' not in p.parts}}
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
    print(json.dumps({k:report[k] for k in ['status', 'quality', 'golden_frame_count', 'events', 'runtime_s', 'peak_memory_bytes']}, indent=2))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
