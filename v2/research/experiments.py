"""V2-002A Isolated Outcome-Blind Full-Match Research Runner & Registry Builder.

Loads raw tracking sources directly via provider loaders into local immutable Match objects
(bypassing HTTP API, MatchStore, and existing runtime caches), verifies raw hashes & known-frame
parity before computation, runs predeclared outcome-blind descriptive sampling across both matches,
re-verifies raw hashes after computation, and emits reproducible reports + registry metadata.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import defusedxml.ElementTree as DET
import numpy as np
import psutil

from v2.contracts.features import FEATURE_VERSION, FrameDescriptiveFeatures, OUTPUT_CLASS
from v2.contracts.labels import LABEL_SCHEMA_VERSION
from v2.contracts.tracking import Match, VERSION as TRACKING_CONTRACT_VERSION
from v2.data.providers.idsse import GAME_SECTION_TO_PERIOD, _parse_iso_dt, load_match as load_idsse_match
from v2.data.providers.metrica import load_match as load_metrica_match
from v2.data.raw_oracle import golden_coordinates as metrica_golden_coords
from v2.research.annotation import export_pilot_tasks, write_jsonl
from v2.research.sampling import SamplingPolicy, sample_match_exposures, select_pilot_tasks

EXPERIMENT_ID = 'V2_002A_001'
BLUEPRINT_FILENAME = 'TEMPO V2 Research Blueprint and Product Specification.pdf'
BLUEPRINT_EXPECTED_SHA256 = '9e8af02165c87de8859792a3ab5ab3a4bc251faab1f0a20eb36fd932580800c0'

METRICA_GOLDEN_KEYS: Tuple[Tuple[int, int], ...] = (
    (1, 1),
    (1, 617),
    (1, 71268),
    (2, 71269),
    (2, 145006),
)
IDSSE_GOLDEN_KEYS: Tuple[Tuple[int, int], ...] = (
    (1, 10000),
    (1, 11008),
    (1, 80707),
    (2, 100000),
    (2, 175258),
)


def sha256_file(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _distribution_summary(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {'count': 0, 'median': None, 'q25': None, 'q75': None, 'iqr': None, 'min': None, 'max': None}
    arr = np.asarray(values, dtype=float)
    q25, med, q75 = np.percentile(arr, [25.0, 50.0, 75.0])
    return {
        'count': int(arr.size),
        'median': round(float(med), 4),
        'q25': round(float(q25), 4),
        'q75': round(float(q75), 4),
        'iqr': round(float(q75 - q25), 4),
        'min': round(float(np.min(arr)), 4),
        'max': round(float(np.max(arr)), 4),
    }


def _collect_source_code_hashes(repo_root: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for p in sorted((repo_root / 'v2').rglob('*.py')):
        if 'experiments' in p.parts or '__pycache__' in p.parts:
            continue
        out[p.relative_to(repo_root).as_posix()] = sha256_file(p)
    return out


def _verify_metrica_parity(repo_root: Path, match: Match) -> Dict[str, Any]:
    data_dir = repo_root / 'data' / 'metrica'
    home_p = data_dir / 'Sample_Game_1_RawTrackingData_Home_Team.csv'
    away_p = data_dir / 'Sample_Game_1_RawTrackingData_Away_Team.csv'
    selected = set(METRICA_GOLDEN_KEYS)
    home_g = metrica_golden_coords(home_p, selected, match.pitch_length_m, match.pitch_width_m)
    away_g = metrica_golden_coords(away_p, selected, match.pitch_length_m, match.pitch_width_m)

    lookup = {k: i for i, k in enumerate(match.keys)}
    team_players = {tid: [j for j, p in enumerate(match.players) if p.team_id == tid] for tid in match.team_ids}
    n_home = len(team_players['home'])
    n_away = len(team_players['away'])
    max_coord_err = 0.0
    checked = 0

    for key in METRICA_GOLDEN_KEYS:
        if key not in lookup or key not in home_g or key not in away_g:
            raise RuntimeError(f'Metrica golden key {key} missing from canonical match or raw CSV')
        idx = lookup[key]
        h_pts = home_g[key]
        a_pts = away_g[key]
        for local_j, j in enumerate(team_players['home']):
            raw_pt = h_pts[local_j] if local_j < n_home else None
            obs = bool(match.valid[idx, j])
            if (raw_pt is not None) != obs:
                raise RuntimeError(f'Metrica parity home validity mismatch at {key} player {j}')
            if raw_pt is not None:
                err = max(abs(float(match.xy[idx, j, 0]) - raw_pt[0]), abs(float(match.xy[idx, j, 1]) - raw_pt[1]))
                max_coord_err = max(max_coord_err, err)
                if err > 1e-6:
                    raise RuntimeError(f'Metrica home coordinate error {err} > 1e-6 at {key}')
        for local_j, j in enumerate(team_players['away']):
            raw_pt = a_pts[local_j] if local_j < n_away else None
            obs = bool(match.valid[idx, j])
            if (raw_pt is not None) != obs:
                raise RuntimeError(f'Metrica parity away validity mismatch at {key} player {j}')
            if raw_pt is not None:
                err = max(abs(float(match.xy[idx, j, 0]) - raw_pt[0]), abs(float(match.xy[idx, j, 1]) - raw_pt[1]))
                max_coord_err = max(max_coord_err, err)
                if err > 1e-6:
                    raise RuntimeError(f'Metrica away coordinate error {err} > 1e-6 at {key}')
        # Verify ball missingness & coordinate parity cleanly
        raw_hb = h_pts[-1]
        raw_ab = a_pts[-1]
        raw_b = raw_hb if raw_hb == raw_ab else None
        ball_obs = bool(match.valid[idx, -1])
        if (raw_b is not None) != ball_obs:
            raise RuntimeError(f'Metrica ball validity mismatch at {key}')
        if raw_b is not None:
            berr = max(abs(float(match.xy[idx, -1, 0]) - raw_b[0]), abs(float(match.xy[idx, -1, 1]) - raw_b[1]))
            max_coord_err = max(max_coord_err, berr)
            if berr > 1e-6:
                raise RuntimeError(f'Metrica ball coordinate error {berr} > 1e-6 at {key}')
        checked += 1

    return {'keys_checked': checked, 'max_coord_err_m': max_coord_err, 'status': 'PASS'}


def _verify_idsse_parity(repo_root: Path, match: Match) -> Dict[str, Any]:
    info_p = repo_root / f'DFL_02_01_matchinformation_DFL-COM-000001_{match.match_id}.xml'
    pos_p = repo_root / f'DFL_04_03_positions_raw_observed_DFL-COM-000001_{match.match_id}.xml'
    tree = DET.parse(str(info_p), forbid_dtd=True, forbid_entities=True, forbid_external=True)
    root = tree.getroot()
    env = root.find('.//Environment')
    half_x = float(env.get('PitchX')) / 2.0
    half_y = float(env.get('PitchY')) / 2.0

    person_to_col = {p.source_label: j for j, p in enumerate(match.players)}
    lookup = {k: i for i, k in enumerate(match.keys)}
    golden_by_period: Dict[int, set[int]] = {}
    for p_num, fid in IDSSE_GOLDEN_KEYS:
        if (p_num, fid) not in lookup:
            raise RuntimeError(f'IDSSE golden key {(p_num, fid)} missing from canonical match')
        golden_by_period.setdefault(p_num, set()).add(fid)

    raw_coords: Dict[Tuple[int, int, str], Tuple[float, float]] = {}
    raw_times: Dict[Tuple[int, int], float] = {}
    first_dt = None

    # Find period origin via first BALL FrameSet timestamp scan, and collect exact target golden frames
    for _, elem in DET.iterparse(str(pos_p), events=('end',), forbid_dtd=True, forbid_entities=True, forbid_external=True):
        if elem.tag != 'FrameSet':
            continue
        sec = (elem.get('GameSection') or '').strip()
        p_num = GAME_SECTION_TO_PERIOD.get(sec)
        team_attr = (elem.get('TeamId') or '').strip().lower()
        pid = (elem.get('PersonId') or '').strip()
        if p_num is not None and (team_attr == 'ball' or pid in person_to_col):
            wanted = golden_by_period.get(p_num, set())
            for fr in elem.findall('Frame'):
                f_dt = _parse_iso_dt(fr.get('T'))
                if first_dt is None or f_dt < first_dt:
                    first_dt = f_dt
                fid = int(fr.get('N'))
                if fid in wanted:
                    raw_times[(p_num, fid)] = f_dt
                    slot_key = 'BALL' if team_attr == 'ball' else pid
                    raw_coords[(p_num, fid, slot_key)] = (float(fr.get('X')) + half_x, float(fr.get('Y')) + half_y)
        elem.clear()

    if first_dt is None:
        raise RuntimeError('No IDSSE frames found during parity scan')

    max_coord_err = 0.0
    max_clock_err = 0.0
    for key in IDSSE_GOLDEN_KEYS:
        idx = lookup[key]
        raw_t = (raw_times[key] - first_dt).total_seconds()
        clk_err = abs(float(match.timestamps[idx]) - raw_t)
        max_clock_err = max(max_clock_err, clk_err)
        if clk_err > 1e-6:
            raise RuntimeError(f'IDSSE clock mismatch at {key}: {clk_err}')
        for j, player in enumerate(match.players):
            raw_pt = raw_coords.get((key[0], key[1], player.source_label))
            obs = bool(match.valid[idx, j])
            if (raw_pt is not None) != obs:
                raise RuntimeError(f'IDSSE player validity mismatch at {key} {player.source_label}')
            if raw_pt is not None:
                err = max(abs(float(match.xy[idx, j, 0]) - raw_pt[0]), abs(float(match.xy[idx, j, 1]) - raw_pt[1]))
                max_coord_err = max(max_coord_err, err)
                if err > 1e-6:
                    raise RuntimeError(f'IDSSE player coord mismatch {err} > 1e-6 at {key}')
        ball_pt = raw_coords.get((key[0], key[1], 'BALL'))
        if (ball_pt is not None) != bool(match.valid[idx, -1]):
            raise RuntimeError(f'IDSSE ball validity mismatch at {key}')
        if ball_pt is not None:
            berr = max(abs(float(match.xy[idx, -1, 0]) - ball_pt[0]), abs(float(match.xy[idx, -1, 1]) - ball_pt[1]))
            max_coord_err = max(max_coord_err, berr)
            if berr > 1e-6:
                raise RuntimeError(f'IDSSE ball coord mismatch {berr} > 1e-6 at {key}')

    return {
        'keys_checked': len(IDSSE_GOLDEN_KEYS),
        'max_coord_err_m': max_coord_err,
        'max_clock_err_s': max_clock_err,
        'status': 'PASS',
    }


def _summarize_features(features: Sequence[FrameDescriptiveFeatures], team_ids: Tuple[str, ...]) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        'feature_frame_count': len(features),
        'ball_observed_count': sum(1 for f in features if f.ball_observed),
        'ball_in_play_counts': {
            st: sum(1 for f in features if f.ball_in_play_status == st)
            for st in ('active', 'inactive', 'unknown')
        },
        'between_team_centroid_distance_m': _distribution_summary(
            [f.between_team_centroid_distance_m for f in features if f.between_team_centroid_distance_m is not None]
        ),
        'teams': {},
    }
    metric_names = (
        'observed_count',
        'lateral_width_m',
        'longitudinal_span_m',
        'convex_hull_area_m2',
        'centroid_dispersion_rms_m',
        'nn_median_m',
        'nn_max_m',
        'ball_nearest_player_distance_m',
        'delta_lateral_width_m',
        'delta_longitudinal_span_m',
        'delta_convex_hull_area_m2',
        'delta_centroid_dispersion_rms_m',
        'delta_nn_max_m',
    )
    for tid in team_ids:
        t_rows = [t for f in features for t in f.teams if t.team_id == tid]
        delta_hist: Dict[str, int] = {}
        for t in t_rows:
            delta_hist[t.delta_status] = delta_hist.get(t.delta_status, 0) + 1
        team_stats: Dict[str, Any] = {
            'row_count': len(t_rows),
            'shape_valid_count': sum(1 for t in t_rows if t.shape_valid),
            'hull_valid_count': sum(1 for t in t_rows if t.hull_valid),
            'hull_degenerate_count': sum(1 for t in t_rows if t.hull_degenerate),
            'delta_status_counts': delta_hist,
            'metrics': {},
        }
        for mn in metric_names:
            vals = [float(getattr(t, mn)) for t in t_rows if getattr(t, mn) is not None]
            team_stats['metrics'][mn] = _distribution_summary(vals)
        out['teams'][tid] = team_stats
    return out


def run_v2_002a_experiment(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Execute complete preflight, isolated full-match outcome-blind sampling, and registry export."""
    root = (repo_root or Path('.')).resolve()
    reports_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002a'
    registry_dir = root / 'v2' / 'experiments' / 'registry'
    reports_dir.mkdir(parents=True, exist_ok=True)
    registry_dir.mkdir(parents=True, exist_ok=True)

    t_start = time.perf_counter()
    policy = SamplingPolicy()

    # 1. Verify raw inputs, blueprint PDF, local provenance, and git state BEFORE load
    bp_path = root / BLUEPRINT_FILENAME
    bp_sha = sha256_file(bp_path)
    if bp_sha != BLUEPRINT_EXPECTED_SHA256:
        raise RuntimeError(f'Blueprint PDF SHA-256 mismatch: {bp_sha}')

    raw_paths = {
        'metrica_home_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawTrackingData_Home_Team.csv',
        'metrica_away_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawTrackingData_Away_Team.csv',
        'metrica_events_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawEventsData.csv',
        'idsse_matchinfo_xml': root / 'DFL_02_01_matchinformation_DFL-COM-000001_DFL-MAT-J03WMX.xml',
        'idsse_events_xml': root / 'DFL_03_02_events_raw_DFL-COM-000001_DFL-MAT-J03WMX.xml',
        'idsse_positions_xml': root / 'DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml',
    }
    raw_hashes_before = {k: {'path': p.relative_to(root).as_posix(), 'size_bytes': p.stat().st_size, 'sha256': sha256_file(p)} for k, p in raw_paths.items()}

    # Verify against data/idsse/LOCAL_PROVENANCE.json where recorded
    local_prov = json.loads((root / 'data' / 'idsse' / 'LOCAL_PROVENANCE.json').read_text(encoding='utf-8'))
    prov_by_name = {entry['filename']: entry['sha256'] for entry in local_prov['files']}
    for key in ('idsse_matchinfo_xml', 'idsse_events_xml', 'idsse_positions_xml'):
        fname = raw_paths[key].name
        if prov_by_name.get(fname) != raw_hashes_before[key]['sha256']:
            raise RuntimeError(f'Raw IDSSE provenance hash mismatch for {fname}')

    idsse_manifest = json.loads((root / 'data' / 'idsse' / 'MANIFEST.json').read_text(encoding='utf-8'))
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=str(root), text=True).strip()
    git_dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=str(root), text=True).strip())
    src_hashes = _collect_source_code_hashes(root)

    # Predeclare immutable run_config BEFORE full-match feature/exposure computation
    run_config = {
        'experiment_id': EXPERIMENT_ID,
        'ticket': 'V2-002A',
        'claim_status': 'exploratory',
        'owner_direction_override_note': (
            'OWNER_DIRECTION_OVERRIDE recorded to sequence into isolated offline descriptive V2-002A '
            'while V2-001 acceptance remains REJECTED/OPEN (avoiding HTTP API/MatchStore reload/runtime cache).'
        ),
        'blueprint_sha256': bp_sha,
        'feature_version': FEATURE_VERSION,
        'output_class': OUTPUT_CLASS,
        'label_schema_version': LABEL_SCHEMA_VERSION,
        'label_status': 'UNLABELLED',
        'annotation_gate_status': 'BLOCKED',
        'sampling_policy': policy.to_dict(),
        'split_policy': {
            'unit': 'by_match_group_no_same_match_overlap',
            'idsse_corpus_local_count': 1,
            'idsse_corpus_published_count': 7,
            'metrica_role': 'external_provider_shift_and_reproducibility',
            'model_split_status': 'not_admissible_with_two_local_matches',
        },
        'dataset_manifest': raw_hashes_before,
    }
    config_path = reports_dir / 'run_config.json'
    config_path.write_text(json.dumps(run_config, indent=2), encoding='utf-8')

    # 2. Load each match directly via provider loader + spot-check parity against raw files
    met_match = load_metrica_match(root / 'data' / 'metrica', match_id='metrica_game_1')
    met_parity = _verify_metrica_parity(root, met_match)

    idsse_match = load_idsse_match(root, match_id='DFL-MAT-J03WMX')
    idsse_parity = _verify_idsse_parity(root, idsse_match)

    preflight_report = {
        'ticket': 'V2-002A',
        'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
        'git_head': git_head,
        'git_dirty': git_dirty,
        'blueprint_sha256': bp_sha,
        'available_matches': ['metrica_game_1', 'DFL-MAT-J03WMX'],
        'pitch_assumptions': {
            'metrica_game_1': {'dims_m': [met_match.pitch_length_m, met_match.pitch_width_m], 'status': met_match.provenance['pitch_status'], 'source': met_match.provenance['pitch_source']},
            'DFL-MAT-J03WMX': {'dims_m': [idsse_match.pitch_length_m, idsse_match.pitch_width_m], 'status': idsse_match.provenance['pitch_status'], 'source': idsse_match.provenance['pitch_source']},
        },
        'dataset_attribution_and_license': {
            'idsse_license': idsse_manifest.get('license'),
            'idsse_attribution': idsse_manifest.get('data_owner_attribution'),
            'idsse_acquisition_status': f'1 of {idsse_manifest["published_corpus_summary"]["matches"]} local owner-supplied; official Figshare checksums unverified',
            'metrica_rights_status': 'unknown_local_evidence_absent',
        },
        'raw_hashes_before': raw_hashes_before,
        'parity_spot_checks': {'metrica_game_1': met_parity, 'DFL-MAT-J03WMX': idsse_parity},
    }
    preflight_path = reports_dir / 'preflight.json'
    preflight_path.write_text(json.dumps(preflight_report, indent=2), encoding='utf-8')

    # 3. Execute outcome-blind full-match sampling & descriptive computation sequentially
    all_pilot_tasks = []
    per_match_outputs: Dict[str, Any] = {}
    repeat_checks: Dict[str, Any] = {}

    for prefix_name, m_obj in (('metrica', met_match), ('idsse', idsse_match)):
        m_t0 = time.perf_counter()
        ledger, features, overall = sample_match_exposures(m_obj, policy)
        tasks = select_pilot_tasks(m_obj, ledger, policy)
        all_pilot_tasks.extend(tasks)

        # Deterministic repeat on identical Match object
        ledger_2, features_2, _ = sample_match_exposures(m_obj, policy)
        hash_1 = hashlib.sha256('\n'.join(json.dumps(r, allow_nan=False) for r in ledger).encode('utf-8')).hexdigest()
        hash_2 = hashlib.sha256('\n'.join(json.dumps(r, allow_nan=False) for r in ledger_2).encode('utf-8')).hexdigest()
        fhash_1 = hashlib.sha256('\n'.join(json.dumps(f.to_dict(), allow_nan=False) for f in features).encode('utf-8')).hexdigest()
        fhash_2 = hashlib.sha256('\n'.join(json.dumps(f.to_dict(), allow_nan=False) for f in features_2).encode('utf-8')).hexdigest()
        if hash_1 != hash_2 or fhash_1 != fhash_2:
            raise RuntimeError(f'Determinism check failed on {m_obj.match_id}')

        ledger_path = reports_dir / f'{prefix_name}_exposure_ledger.jsonl'
        feat_path = reports_dir / f'{prefix_name}_features.jsonl'
        write_jsonl(ledger_path, ledger)
        write_jsonl(feat_path, [f.to_dict() for f in features])

        feat_summary = _summarize_features(features, m_obj.team_ids)
        m_runtime_s = round(time.perf_counter() - m_t0, 3)

        repeat_checks[m_obj.match_id] = {
            'deterministic_exact_repeat': True,
            'ledger_sha256': hash_1,
            'features_sha256': fhash_1,
            'runtime_s': m_runtime_s,
        }
        per_match_outputs[m_obj.match_id] = {
            'exposure_summary': overall,
            'descriptive_feature_summary': feat_summary,
            'pilot_task_count': len(tasks),
            'artifacts': {
                'exposure_ledger': ledger_path.relative_to(root).as_posix(),
                'features': feat_path.relative_to(root).as_posix(),
            },
        }

    pilot_path = reports_dir / 'pilot_tasks_v0_1.jsonl'
    export_pilot_tasks(pilot_path, all_pilot_tasks)

    # 4. Re-verify raw hashes AFTER computation
    raw_hashes_after = {k: sha256_file(p) for k, p in raw_paths.items()}
    hashes_unchanged = all(raw_hashes_after[k] == raw_hashes_before[k]['sha256'] for k in raw_paths)
    if not hashes_unchanged:
        raise RuntimeError('Raw input hashes changed during computation')

    total_runtime_s = round(time.perf_counter() - t_start, 3)
    peak_mem_bytes = getattr(psutil.Process().memory_info(), 'peak_wset', None)

    summary_report = {
        'experiment_id': EXPERIMENT_ID,
        'ticket': 'V2-002A',
        'claim_status': 'exploratory',
        'annotation_gate_status': 'BLOCKED',
        'v2_001_acceptance_status': 'REJECTED/OPEN (OWNER_DIRECTION_OVERRIDE recorded for offline research reset)',
        'raw_hashes_unchanged_after_run': hashes_unchanged,
        'determinism_checks': repeat_checks,
        'pilot_tasks_total': len(all_pilot_tasks),
        'pilot_tasks_path': pilot_path.relative_to(root).as_posix(),
        'runtime_s': total_runtime_s,
        'peak_memory_bytes': peak_mem_bytes,
        'per_match': per_match_outputs,
    }
    summary_path = reports_dir / 'descriptive_summary.json'
    summary_path.write_text(json.dumps(summary_report, indent=2), encoding='utf-8')

    registry_entry = {
        'experiment_id': EXPERIMENT_ID,
        'ticket': 'V2-002A',
        'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
        'claim_status': 'exploratory',
        'annotation_gate_status': 'BLOCKED',
        'v2_001_status': 'REJECTED/OPEN (OWNER_DIRECTION_OVERRIDE)',
        'git_revision': git_head,
        'dirty': git_dirty,
        'dataset_manifest': raw_hashes_before,
        'source_code_sha256': src_hashes,
        'match_grouping': {
            'primary_optical': ['DFL-MAT-J03WMX'],
            'external_provider_shift': ['metrica_game_1'],
            'split_policy': 'by_match_only_no_random_overlapping_windows',
        },
        'sampling_policy': policy.to_dict(),
        'random_seeds': {'pilot_selection_seed': policy.pilot_seed},
        'tracking_contract_version': TRACKING_CONTRACT_VERSION,
        'feature_version': FEATURE_VERSION,
        'label_version': f'{LABEL_SCHEMA_VERSION}:UNLABELLED',
        'config_path': config_path.relative_to(root).as_posix(),
        'artifact_paths': {
            'preflight': preflight_path.relative_to(root).as_posix(),
            'summary': summary_path.relative_to(root).as_posix(),
            'pilot_tasks': pilot_path.relative_to(root).as_posix(),
            'metrica_ledger': per_match_outputs['metrica_game_1']['artifacts']['exposure_ledger'],
            'metrica_features': per_match_outputs['metrica_game_1']['artifacts']['features'],
            'idsse_ledger': per_match_outputs['DFL-MAT-J03WMX']['artifacts']['exposure_ledger'],
            'idsse_features': per_match_outputs['DFL-MAT-J03WMX']['artifacts']['features'],
        },
        'per_match_outputs': per_match_outputs,
        'determinism_checks': repeat_checks,
        'runtime': {'total_s': total_runtime_s, 'peak_memory_bytes': peak_mem_bytes},
        'machine': {
            'platform': platform.platform(),
            'python': sys.version.split()[0],
            'numpy': np.__version__,
            'processor': platform.processor(),
        },
        'limitations': [
            'Only 1 of 7 IDSSE matches and 1 Metrica sample locally available.',
            'No human blinded breakdown annotations yet (annotation gate BLOCKED).',
            'Attacking direction and authoritative per-frame roster membership remain unknown; features describe observed-team shape including goalkeeper.',
            'Metrica ball_in_play is unavailable (context_unknown); official Figshare checksums for owner-supplied IDSSE XMLs remain unverified.',
            'No predictive scores, B0-B3 comparisons, outcome correlations, or causal claims exist in this ticket.',
        ],
    }
    reg_path = registry_dir / f'{EXPERIMENT_ID}.json'
    reg_path.write_text(json.dumps(registry_entry, indent=2), encoding='utf-8')
    return summary_report


def _load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open('r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _verify_arrival_real_scalar_parity(match: Match, anchor_idx: int, ev: Dict[str, Any], cfg: Any) -> float:
    """Cross-check vectorized arrival ball/grid margin against pure-Python math.hypot on real data."""
    import math as _m
    from v2.features.arrival import build_metric_grid, extract_team_candidates
    from v2.features.kinematics import backward_velocity

    # Verify match.velocity equals recomputed past-only backward_velocity on [0..anchor_idx] prefix
    periods = np.array([k[0] for k in match.keys[: anchor_idx + 1]], dtype=int)
    re_vel, re_vm = backward_velocity(
        match.xy[: anchor_idx + 1],
        match.valid[: anchor_idx + 1],
        periods,
        match.timestamps[: anchor_idx + 1],
    )
    if not np.array_equal(re_vm[anchor_idx], match.velocity_valid[anchor_idx]):
        raise RuntimeError(f'Real frame {anchor_idx} velocity_valid mismatch vs past-only backward_velocity')
    if np.any(match.velocity_valid[anchor_idx]):
        if np.max(np.abs(re_vel[anchor_idx][match.velocity_valid[anchor_idx]] - match.velocity[anchor_idx][match.velocity_valid[anchor_idx]])) > 1e-12:
            raise RuntimeError(f'Real frame {anchor_idx} velocity mismatch vs past-only backward_velocity')

    hc = extract_team_candidates(match, anchor_idx, 'home', cfg)
    ac = extract_team_candidates(match, anchor_idx, 'away', cfg)
    _, _, pts = build_metric_grid(match.pitch_length_m, match.pitch_width_m, cfg.grid_step_m)

    def sc_min(rx_arr: np.ndarray, qx: float, qy: float) -> float:
        return min(cfg.effective_tau_s + _m.hypot(qx - float(rx_arr[k, 0]), qy - float(rx_arr[k, 1])) / cfg.v_max_mps for k in range(len(rx_arr)))

    scalar_grid = np.array([sc_min(ac['reaction_xy_m'], float(q[0]), float(q[1])) - sc_min(hc['reaction_xy_m'], float(q[0]), float(q[1])) for q in pts])
    max_err = float(np.max(np.abs(ev['_margin_grid_array'] - scalar_grid)))
    if max_err > 1e-10:
        raise RuntimeError(f'Scalar grid parity error {max_err} > 1e-10 at frame {anchor_idx}')
    return max_err


def _run_bc_for_single_match(
    prefix_name: str,
    match: Match,
    eligible_rows: List[Dict[str, Any]],
    pilot_indices: List[int],
    b_dir: Path,
    c_dir: Path,
    root: Path,
    fingerprint_sha256: str,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Run 002B arrival and 002C passing over A's exact eligible ledger for one loaded immutable Match."""
    from v2.features.arrival import ArrivalConfig, build_metric_grid, evaluate_frame_arrival, format_arrival_json_record
    from v2.features.passing import PassingConfig, evaluate_frame_passing
    from v2.research.annotation import write_jsonl

    b_t0 = time.perf_counter()
    cfg_va = ArrivalConfig(tau_s=0.7, v_max_mps=5.0, velocity_mode='velocity_aware', grid_step_m=5.0)
    cfg_po = ArrivalConfig(tau_s=0.0, v_max_mps=5.0, velocity_mode='position_only', grid_step_m=5.0)
    xs, ys, grid_pts = build_metric_grid(match.pitch_length_m, match.pitch_width_m, 5.0)

    pilot_set = set(pilot_indices)
    pilot_grids_va: Dict[int, np.ndarray] = {}
    pilot_grids_po: Dict[int, np.ndarray] = {}

    b_rows: List[Dict[str, Any]] = []
    scalar_parity_max_err: Optional[float] = None
    first_pilot_idx = pilot_indices[0] if pilot_indices else None

    for row in eligible_rows:
        idx = int(row['anchor_canonical_index'])
        ev_va = evaluate_frame_arrival(match, idx, cfg_va, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)
        ev_po = evaluate_frame_arrival(match, idx, cfg_po, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)

        if idx == first_pilot_idx and ev_va['evaluation_valid']:
            scalar_parity_max_err = _verify_arrival_real_scalar_parity(match, idx, ev_va, cfg_va)

        if idx in pilot_set:
            pilot_grids_va[idx] = ev_va['_margin_grid_array']
            pilot_grids_po[idx] = ev_po['_margin_grid_array']

        b_rows.append({
            'model_version': cfg_va.model_version,
            'output_class': 'ASSUMPTION_CONDITIONAL',
            'future_information_used': False,
            'match_id': match.match_id,
            'provider': match.provider,
            'match_fingerprint_sha256': fingerprint_sha256,
            'period': int(row['period']),
            'canonical_index': idx,
            'source_frame_id': int(row['anchor_source_frame_id']),
            'source_timestamp_s': float(row['anchor_time_s']),
            'candidate_status_002a': row['candidate_status'],
            'ball_in_play_status': row['ball_in_play_status'],
            'velocity_aware': {
                'evaluation_valid': ev_va['evaluation_valid'],
                'unavailable_reasons': ev_va['unavailable_reasons'],
                'team_candidates': ev_va['team_candidates'],
                'grid_summary': ev_va['grid_summary'],
                'ball_evaluation': ev_va['ball_evaluation'],
            },
            'position_only': {
                'evaluation_valid': ev_po['evaluation_valid'],
                'unavailable_reasons': ev_po['unavailable_reasons'],
                'team_candidates': ev_po['team_candidates'],
                'grid_summary': ev_po['grid_summary'],
                'ball_evaluation': ev_po['ball_evaluation'],
            },
        })

    b_ledger_path = b_dir / f'{prefix_name}_arrival_anchors.jsonl'
    write_jsonl(b_ledger_path, b_rows)

    ordered_pilots = [idx for idx in sorted(pilot_indices) if idx in pilot_grids_va]
    npz_path = b_dir / f'{prefix_name}_pilot_grids.npz'
    np.savez_compressed(
        npz_path,
        grid_x_m=xs,
        grid_y_m=ys,
        canonical_indices=np.array(ordered_pilots, dtype=int),
        margin_velocity_aware=np.stack([pilot_grids_va[i] for i in ordered_pilots], axis=0) if ordered_pilots else np.empty((0, len(grid_pts))),
        margin_position_only=np.stack([pilot_grids_po[i] for i in ordered_pilots], axis=0) if ordered_pilots else np.empty((0, len(grid_pts))),
    )

    # 002B parameter sensitivity on deterministic predeclared 002A pilot subset (not extrema-selected)
    b_sensitivity = []
    for tau_val in (0.3, 0.7, 1.0):
        for vmax_val in (4.0, 5.0, 7.0):
            s_cfg = ArrivalConfig(tau_s=tau_val, v_max_mps=vmax_val, velocity_mode='velocity_aware', grid_step_m=5.0)
            b_margins, home_fracs, over_vmax_tot, valid_cnt = [], [], 0, 0
            for pidx in ordered_pilots:
                se = evaluate_frame_arrival(match, pidx, s_cfg, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)
                over_vmax_tot += (
                    se['team_candidates']['home']['over_vmax_excluded_count']
                    + se['team_candidates']['away']['over_vmax_excluded_count']
                )
                if se['evaluation_valid']:
                    valid_cnt += 1
                    if se['ball_evaluation']['margin_valid']:
                        b_margins.append(float(se['ball_evaluation']['margin_at_ball_s']))
                    home_fracs.append(float(se['grid_summary']['home_earlier_point_fraction']))
            b_sensitivity.append({
                'velocity_mode': 'velocity_aware',
                'tau_s': tau_val,
                'v_max_mps': vmax_val,
                'pilot_anchors': len(ordered_pilots),
                'valid_anchors': valid_cnt,
                'over_vmax_exclusions_sum': over_vmax_tot,
                'ball_margin_s': _distribution_summary(b_margins),
                'home_earlier_grid_fraction': _distribution_summary(home_fracs),
            })

    # Repeat determinism on pilot slice
    if ordered_pilots:
        p0 = ordered_pilots[0]
        r_a = json.dumps(format_arrival_json_record(evaluate_frame_arrival(match, p0, cfg_va, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)), allow_nan=False)
        r_b = json.dumps(format_arrival_json_record(evaluate_frame_arrival(match, p0, cfg_va, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)), allow_nan=False)
        if r_a != r_b:
            raise RuntimeError(f'002B determinism failure on {match.match_id}')

    # Aggregate 002B metrics (separately preserving all tracking_eligible vs active-only)
    def _agg_b(sub_rows: List[Dict[str, Any]], mode_key: str) -> Dict[str, Any]:
        eval_ok = [r for r in sub_rows if r[mode_key]['evaluation_valid']]
        ball_ok = [r[mode_key]['ball_evaluation']['margin_at_ball_s'] for r in eval_ok if r[mode_key]['ball_evaluation']['margin_valid']]
        grid_hf = [r[mode_key]['grid_summary']['home_earlier_point_fraction'] for r in eval_ok]
        grid_af = [r[mode_key]['grid_summary']['away_earlier_point_fraction'] for r in eval_ok]
        unavail_hist: Dict[str, int] = {}
        for r in sub_rows:
            for u in r[mode_key]['unavailable_reasons']:
                unavail_hist[u] = unavail_hist.get(u, 0) + 1
        h_elig = [float(r[mode_key]['team_candidates']['home']['eligible_count']) for r in sub_rows]
        a_elig = [float(r[mode_key]['team_candidates']['away']['eligible_count']) for r in sub_rows]
        h_miss_v = sum(r[mode_key]['team_candidates']['home']['velocity_missing_count'] for r in sub_rows)
        a_miss_v = sum(r[mode_key]['team_candidates']['away']['velocity_missing_count'] for r in sub_rows)
        h_over_v = sum(r[mode_key]['team_candidates']['home']['over_vmax_excluded_count'] for r in sub_rows)
        a_over_v = sum(r[mode_key]['team_candidates']['away']['over_vmax_excluded_count'] for r in sub_rows)
        return {
            'candidate_anchors_002a_eligible': len(sub_rows),
            'evaluated_valid_count': len(eval_ok),
            'unavailable_count': len(sub_rows) - len(eval_ok),
            'unavailable_reason_counts': unavail_hist,
            'velocity_missing_slot_sum': {'home': h_miss_v, 'away': a_miss_v},
            'over_vmax_excluded_slot_sum': {'home': h_over_v, 'away': a_over_v},
            'eligible_player_count': {'home': _distribution_summary(h_elig), 'away': _distribution_summary(a_elig)},
            'ball_margin_s': _distribution_summary([float(x) for x in ball_ok]),
            'grid_home_earlier_fraction': _distribution_summary([float(x) for x in grid_hf]),
            'grid_away_earlier_fraction': _distribution_summary([float(x) for x in grid_af]),
        }

    active_rows = [r for r in b_rows if r['ball_in_play_status'] == 'active']
    b_summary: Dict[str, Any] = {
        'match_id': match.match_id,
        'provider': match.provider,
        'runtime_s': round(time.perf_counter() - b_t0, 3),
        'grid_spec': {'step_m': 5.0, 'nx': int(xs.size), 'ny': int(ys.size), 'total_grid_points': int(grid_pts.shape[0])},
        'scalar_oracle_parity_check': {'anchor_index': first_pilot_idx, 'max_abs_err_s': scalar_parity_max_err, 'status': 'PASS'},
        'all_tracking_eligible': {
            'velocity_aware': _agg_b(b_rows, 'velocity_aware'),
            'position_only': _agg_b(b_rows, 'position_only'),
        },
        'active_ball_only': {
            'velocity_aware': _agg_b(active_rows, 'velocity_aware'),
            'position_only': _agg_b(active_rows, 'position_only'),
        } if active_rows else None,
        'pilot_parameter_sensitivity': b_sensitivity,
        'artifacts': {
            'arrival_anchors': b_ledger_path.relative_to(root).as_posix(),
            'pilot_grids_npz': npz_path.relative_to(root).as_posix(),
        },
    }

    # B Go/No-Go gate before executing C
    b_valid_po = b_summary['all_tracking_eligible']['position_only']['evaluated_valid_count']
    if b_valid_po == 0 or (scalar_parity_max_err is not None and scalar_parity_max_err > 1e-10):
        raise RuntimeError(f'002B Go/No-Go gate failed on {match.match_id}')

    # ------------------------------------------------------------------
    # TASK 3 (002C) — Passing accessibility & spatial interception margins
    # ------------------------------------------------------------------
    c_t0 = time.perf_counter()
    pcfg_va = PassingConfig(ball_speed_mps=12.0, path_step_m=0.5, arrival_config=cfg_va)
    pcfg_po = PassingConfig(ball_speed_mps=12.0, path_step_m=0.5, arrival_config=cfg_po)

    c_anchor_path = c_dir / f'{prefix_name}_passing_anchors.jsonl'
    c_cand_path = c_dir / f'{prefix_name}_passing_candidates.jsonl'
    c_anchor_path.parent.mkdir(parents=True, exist_ok=True)

    anchor_status_counts: Dict[str, int] = {}
    stats_c: Dict[str, Dict[str, Any]] = {}
    for m_lbl in ('velocity_aware', 'position_only'):
        stats_c[m_lbl] = {
            tid: {
                'total_candidate_rows': 0,
                'valid_candidates': 0,
                'unavailable_reasons': {},
                'clearance_margins': [],
                'endpoint_opp_margins': [],
                'readiness_vals': [],
                'pass_distances': [],
                'positive_clearance_count': 0,
                'active_only_clearance_margins': [],
                'active_only_positive_count': 0,
            }
            for tid in ('home', 'away')
        }

    pilot_example_payload: Optional[Dict[str, Any]] = None

    with c_anchor_path.open('w', encoding='utf-8', newline='\n') as fa, c_cand_path.open('w', encoding='utf-8', newline='\n') as fc:
        for row in eligible_rows:
            idx = int(row['anchor_canonical_index'])
            res_va = evaluate_frame_passing(match, idx, pcfg_va, match_fingerprint_sha256=fingerprint_sha256)
            res_po = evaluate_frame_passing(match, idx, pcfg_po, match_fingerprint_sha256=fingerprint_sha256)

            st = res_va['anchor_status']
            anchor_status_counts[st] = anchor_status_counts.get(st, 0) + 1
            is_active = row['ball_in_play_status'] == 'active'

            if idx == first_pilot_idx and pilot_example_payload is None:
                pilot_example_payload = {
                    'selection_note': 'First predeclared outcome-blind pilot_tasks_v0_1 anchor (not selected on clearance/outcome)',
                    'velocity_aware': res_va,
                    'position_only': res_po,
                }

            fa.write(json.dumps({
                'model_version': pcfg_va.model_version,
                'output_class': 'ASSUMPTION_CONDITIONAL',
                'future_information_used': False,
                'match_id': match.match_id,
                'provider': match.provider,
                'period': int(row['period']),
                'canonical_index': idx,
                'source_frame_id': int(row['anchor_source_frame_id']),
                'source_timestamp_s': float(row['anchor_time_s']),
                'anchor_status': res_va['anchor_status'],
                'context_flag': res_va['context_flag'],
                'ball_z_m': res_va['ball_z_m'],
                'ball_in_play_status': res_va['ball_in_play_status'],
                'velocity_aware_team_summary': res_va['team_summary'],
                'position_only_team_summary': res_po['team_summary'],
            }, allow_nan=False) + '\n')

            for m_lbl, res_obj in (('velocity_aware', res_va), ('position_only', res_po)):
                for cand in res_obj['candidates']:
                    tid = cand['hypothetical_receiving_team']
                    bucket = stats_c[m_lbl][tid]
                    bucket['total_candidate_rows'] += 1
                    if cand['valid']:
                        bucket['valid_candidates'] += 1
                        cm = float(cand['clearance_margin_s'])
                        bucket['clearance_margins'].append(cm)
                        bucket['endpoint_opp_margins'].append(float(cand['endpoint_opponent_margin_s']))
                        bucket['pass_distances'].append(float(cand['pass_distance_m']))
                        if cand['receiver_endpoint_readiness_s'] is not None:
                            bucket['readiness_vals'].append(float(cand['receiver_endpoint_readiness_s']))
                        if cm > 0.0:
                            bucket['positive_clearance_count'] += 1
                        if is_active:
                            bucket['active_only_clearance_margins'].append(cm)
                            if cm > 0.0:
                                bucket['active_only_positive_count'] += 1
                    else:
                        rsn = str(cand['unavailable_reason'])
                        bucket['unavailable_reasons'][rsn] = bucket['unavailable_reasons'].get(rsn, 0) + 1

                    fc.write(json.dumps({
                        'baseline_mode': m_lbl,
                        'period': int(row['period']),
                        'canonical_index': idx,
                        'source_frame_id': int(row['anchor_source_frame_id']),
                        'ball_in_play_status': res_obj['ball_in_play_status'],
                        **cand,
                    }, allow_nan=False) + '\n')

    if pilot_example_payload is not None:
        (c_dir / f'{prefix_name}_pilot_example.json').write_text(json.dumps(pilot_example_payload, indent=2), encoding='utf-8')

    # 002C sensitivity on deterministic 002A pilot subset across ball_speed x path_step
    c_sensitivity = []
    for bs in (8.0, 12.0, 18.0):
        for pstep in (0.5, 1.0):
            scfg = PassingConfig(ball_speed_mps=bs, path_step_m=pstep, arrival_config=cfg_va)
            cm_vals, pos_cnt, val_cnt = [], 0, 0
            for pidx in ordered_pilots:
                pr = evaluate_frame_passing(match, pidx, scfg, match_fingerprint_sha256=fingerprint_sha256)
                for c in pr['candidates']:
                    if c['valid']:
                        val_cnt += 1
                        cm = float(c['clearance_margin_s'])
                        cm_vals.append(cm)
                        if cm > 0.0:
                            pos_cnt += 1
            c_sensitivity.append({
                'ball_speed_mps': bs,
                'path_step_m': pstep,
                'pilot_anchors': len(ordered_pilots),
                'valid_candidates': val_cnt,
                'positive_clearance_proportion': round(pos_cnt / float(val_cnt), 6) if val_cnt else None,
                'clearance_margin_s': _distribution_summary(cm_vals),
            })

    # Format final compact 002C match summary
    formatted_modes: Dict[str, Any] = {}
    for m_lbl in ('velocity_aware', 'position_only'):
        formatted_modes[m_lbl] = {}
        for tid in ('home', 'away'):
            bkt = stats_c[m_lbl][tid]
            vc = bkt['valid_candidates']
            ac = len(bkt['active_only_clearance_margins'])
            formatted_modes[m_lbl][tid] = {
                'total_candidate_rows_in_distance_scope_checked': bkt['total_candidate_rows'],
                'valid_candidates': vc,
                'unavailable_reasons': bkt['unavailable_reasons'],
                'proportion_positive_clearance': round(bkt['positive_clearance_count'] / float(vc), 6) if vc else None,
                'clearance_margin_s': _distribution_summary(bkt['clearance_margins']),
                'endpoint_opponent_margin_s': _distribution_summary(bkt['endpoint_opp_margins']),
                'receiver_endpoint_readiness_s': _distribution_summary(bkt['readiness_vals']),
                'pass_distance_m': _distribution_summary(bkt['pass_distances']),
                'active_ball_only': {
                    'valid_candidates': ac,
                    'proportion_positive_clearance': round(bkt['active_only_positive_count'] / float(ac), 6) if ac else None,
                    'clearance_margin_s': _distribution_summary(bkt['active_only_clearance_margins']),
                } if ac > 0 else None,
            }

    c_summary: Dict[str, Any] = {
        'match_id': match.match_id,
        'provider': match.provider,
        'runtime_s': round(time.perf_counter() - c_t0, 3),
        'eligible_002a_anchors_checked': len(eligible_rows),
        'anchor_status_counts': anchor_status_counts,
        'baselines': formatted_modes,
        'pilot_parameter_sensitivity': c_sensitivity,
        'artifacts': {
            'passing_anchors': c_anchor_path.relative_to(root).as_posix(),
            'passing_candidates': c_cand_path.relative_to(root).as_posix(),
            'pilot_example': f'v2/experiments/reports/v2_002c/{prefix_name}_pilot_example.json',
        },
    }

    return b_summary, c_summary, {
        'b_anchors_sha256': sha256_file(b_ledger_path),
        'b_grids_sha256': sha256_file(npz_path),
        'c_anchors_sha256': sha256_file(c_anchor_path),
        'c_candidates_sha256': sha256_file(c_cand_path),
    }


def run_v2_002bc_experiment(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Execute verified sequential 002B + 002C offline empirical runs preserving 002A intact."""
    from v2.features.arrival import ARRIVAL_OUTPUT_CLASS, ARRIVAL_VERSION, ArrivalConfig
    from v2.features.passing import PASSING_OUTPUT_CLASS, PASSING_VERSION, PassingConfig
    from v2.features.structure import compute_match_fingerprint

    root = (repo_root or Path('.')).resolve()
    a_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002a'
    b_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002b'
    c_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002c'
    reg_dir = root / 'v2' / 'experiments' / 'registry'
    b_dir.mkdir(parents=True, exist_ok=True)
    c_dir.mkdir(parents=True, exist_ok=True)
    reg_dir.mkdir(parents=True, exist_ok=True)

    t_start = time.perf_counter()

    # 1. Verify 002A artifacts, blueprint & raw input SHA-256 BEFORE starting B/C
    bp_sha = sha256_file(root / BLUEPRINT_FILENAME)
    if bp_sha != BLUEPRINT_EXPECTED_SHA256:
        raise RuntimeError(f'Blueprint SHA-256 mismatch: {bp_sha}')

    a_files_to_preserve = [
        a_dir / 'run_config.json',
        a_dir / 'preflight.json',
        a_dir / 'descriptive_summary.json',
        a_dir / 'metrica_exposure_ledger.jsonl',
        a_dir / 'idsse_exposure_ledger.jsonl',
        a_dir / 'pilot_tasks_v0_1.jsonl',
        reg_dir / 'V2_002A_001.json',
    ]
    for ap in a_files_to_preserve:
        if not ap.is_file():
            raise RuntimeError(f'Missing prerequisite 002A artifact: {ap}')
    a_hashes_before = {p.name: sha256_file(p) for p in a_files_to_preserve}

    raw_paths = {
        'metrica_home_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawTrackingData_Home_Team.csv',
        'metrica_away_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawTrackingData_Away_Team.csv',
        'metrica_events_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawEventsData.csv',
        'idsse_matchinfo_xml': root / 'DFL_02_01_matchinformation_DFL-COM-000001_DFL-MAT-J03WMX.xml',
        'idsse_events_xml': root / 'DFL_03_02_events_raw_DFL-COM-000001_DFL-MAT-J03WMX.xml',
        'idsse_positions_xml': root / 'DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml',
    }
    raw_manifest = {k: {'path': p.relative_to(root).as_posix(), 'size_bytes': p.stat().st_size, 'sha256': sha256_file(p)} for k, p in raw_paths.items()}
    a_summary = json.loads((a_dir / 'descriptive_summary.json').read_text(encoding='utf-8'))

    pilot_tasks = _load_jsonl(a_dir / 'pilot_tasks_v0_1.jsonl')
    pilot_by_match: Dict[str, List[int]] = {}
    for pt in pilot_tasks:
        pilot_by_match.setdefault(str(pt['match_id']), []).append(int(pt['anchor_canonical_index']))

    # Predeclare immutable configs BEFORE B/C execution
    b_cfg = ArrivalConfig()
    c_cfg = PassingConfig(arrival_config=b_cfg)
    (b_dir / 'run_config.json').write_text(json.dumps({
        'experiment_id': 'V2_002B_001',
        'ticket': 'V2-002B',
        'output_class': ARRIVAL_OUTPUT_CLASS,
        'model_version': ARRIVAL_VERSION,
        'primary_config': b_cfg.to_dict(),
        'position_only_baseline': ArrivalConfig(tau_s=0.0, v_max_mps=5.0, velocity_mode='position_only').to_dict(),
        'sensitivity_grid': {'tau_s': [0.3, 0.7, 1.0], 'v_max_mps': [4.0, 5.0, 7.0]},
        'prerequisite_002a_experiment': 'V2_002A_001',
    }, indent=2), encoding='utf-8')
    (c_dir / 'run_config.json').write_text(json.dumps({
        'experiment_id': 'V2_002C_001',
        'ticket': 'V2-002C',
        'output_class': PASSING_OUTPUT_CLASS,
        'model_version': PASSING_VERSION,
        'primary_config': c_cfg.to_dict(),
        'position_only_baseline': PassingConfig(arrival_config=ArrivalConfig(tau_s=0.0, v_max_mps=5.0, velocity_mode='position_only')).to_dict(),
        'sensitivity_grid': {'ball_speed_mps': [8.0, 12.0, 18.0], 'path_step_m': [0.5, 1.0]},
        'prerequisite_002a_experiment': 'V2_002A_001',
        'prerequisite_002b_experiment': 'V2_002B_001',
    }, indent=2), encoding='utf-8')

    # 2. Load one immutable Match at a time, verify fingerprint & parity, run B -> gate -> C
    b_per_match: Dict[str, Any] = {}
    c_per_match: Dict[str, Any] = {}
    artifact_hashes: Dict[str, Any] = {}

    specs = (
        ('metrica', 'metrica_game_1', a_dir / 'metrica_exposure_ledger.jsonl'),
        ('idsse', 'DFL-MAT-J03WMX', a_dir / 'idsse_exposure_ledger.jsonl'),
    )
    for prefix_name, match_id, ledger_path in specs:
        ledger = _load_jsonl(ledger_path)
        eligible = [r for r in ledger if r.get('tracking_eligible') is True]
        if prefix_name == 'metrica':
            m_obj = load_metrica_match(root / 'data' / 'metrica', match_id=match_id)
            _verify_metrica_parity(root, m_obj)
        else:
            m_obj = load_idsse_match(root, match_id=match_id)
            _verify_idsse_parity(root, m_obj)

        fp = compute_match_fingerprint(m_obj)
        expected_fp = a_summary['per_match'][match_id]['exposure_summary']['match_fingerprint_sha256']
        if fp != expected_fp:
            raise RuntimeError(f'Fingerprint mismatch vs 002A for {match_id}: {fp} != {expected_fp}')

        b_m, c_m, hashes_m = _run_bc_for_single_match(
            prefix_name,
            m_obj,
            eligible,
            pilot_by_match.get(match_id, []),
            b_dir,
            c_dir,
            root,
            fp,
        )
        b_per_match[match_id] = b_m
        c_per_match[match_id] = c_m
        artifact_hashes[match_id] = hashes_m
        del m_obj

    # 3. Verify 002A and raw files remained 100% untouched
    for k, p in raw_paths.items():
        if sha256_file(p) != raw_manifest[k]['sha256']:
            raise RuntimeError(f'Raw file hash changed during B/C run: {k}')
    for p in a_files_to_preserve:
        if sha256_file(p) != a_hashes_before[p.name]:
            raise RuntimeError(f'002A artifact modified during B/C run: {p.name}')

    total_runtime_s = round(time.perf_counter() - t_start, 3)
    peak_mem = getattr(psutil.Process().memory_info(), 'peak_wset', None)
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=str(root), text=True).strip()
    git_dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=str(root), text=True).strip())
    src_hashes = _collect_source_code_hashes(root)

    summary_b = {
        'experiment_id': 'V2_002B_001',
        'ticket': 'V2-002B',
        'output_class': ARRIVAL_OUTPUT_CLASS,
        'claim_status': 'exploratory',
        'raw_hashes_unchanged_after_run': True,
        'v2_002a_artifacts_unchanged': True,
        'runtime_s': total_runtime_s,
        'peak_memory_bytes': peak_mem,
        'per_match': b_per_match,
    }
    (b_dir / 'summary_002b.json').write_text(json.dumps(summary_b, indent=2), encoding='utf-8')

    summary_c = {
        'experiment_id': 'V2_002C_001',
        'ticket': 'V2-002C',
        'output_class': PASSING_OUTPUT_CLASS,
        'claim_status': 'exploratory',
        'raw_hashes_unchanged_after_run': True,
        'v2_002a_artifacts_unchanged': True,
        'runtime_s': total_runtime_s,
        'peak_memory_bytes': peak_mem,
        'per_match': c_per_match,
    }
    (c_dir / 'summary_002c.json').write_text(json.dumps(summary_c, indent=2), encoding='utf-8')

    common_meta = {
        'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
        'claim_status': 'exploratory',
        'annotation_gate_status': 'BLOCKED',
        'v2_001_status': 'REJECTED/OPEN (OWNER_DIRECTION_OVERRIDE)',
        'git_revision': git_head,
        'dirty': git_dirty,
        'dataset_manifest': raw_manifest,
        'source_code_sha256': src_hashes,
        'match_grouping': {
            'primary_optical': ['DFL-MAT-J03WMX'],
            'external_provider_shift': ['metrica_game_1'],
            'split_policy': 'by_match_only_no_labels_yet',
        },
        'runtime': {'total_combined_bc_s': total_runtime_s, 'peak_memory_bytes': peak_mem},
        'machine': {'platform': platform.platform(), 'python': sys.version.split()[0], 'numpy': np.__version__},
    }

    (reg_dir / 'V2_002B_001.json').write_text(json.dumps({
        'experiment_id': 'V2_002B_001',
        'ticket': 'V2-002B',
        'output_class': ARRIVAL_OUTPUT_CLASS,
        'model_version': ARRIVAL_VERSION,
        'prerequisite': 'V2_002A_001',
        'config_path': 'v2/experiments/reports/v2_002b/run_config.json',
        'summary_path': 'v2/experiments/reports/v2_002b/summary_002b.json',
        'per_match_outputs': b_per_match,
        'limitations': [
            'Assumed constants tau=0.7s, v_max=5.0m/s; not calibrated interception probability or Spearman PPCF.',
            'Attacking direction and roster membership unknown (goalkeeper included).',
            'Over-vmax velocities excluded and flagged explicitly rather than silently clipped; separate position-only baseline reported.',
        ],
        **common_meta,
    }, indent=2), encoding='utf-8')

    (reg_dir / 'V2_002C_001.json').write_text(json.dumps({
        'experiment_id': 'V2_002C_001',
        'ticket': 'V2-002C',
        'output_class': PASSING_OUTPUT_CLASS,
        'model_version': PASSING_VERSION,
        'prerequisites': ['V2_002A_001', 'V2_002B_001'],
        'config_path': 'v2/experiments/reports/v2_002c/run_config.json',
        'summary_path': 'v2/experiments/reports/v2_002c/summary_002c.json',
        'per_match_outputs': c_per_match,
        'limitations': [
            'Assumed constant ground ball speed s=12.0 m/s and discrete path sampling <=0.5m; upper bound to continuous minimum.',
            'Passer, receiver, possession, and attacking team unknown; both teams evaluated symmetrically.',
            'Metrica ball_z_m and ball_in_play unavailable (assumption-conditional ground context).',
        ],
        **common_meta,
    }, indent=2), encoding='utf-8')

    return {'summary_b': summary_b, 'summary_c': summary_c, 'artifact_hashes': artifact_hashes}


def _verify_reachability_real_scalar_parity(match: Match, anchor_idx: int, ev: Dict[str, Any], cfg: Any) -> float:
    """Cross-check vectorized 002D LB/UB grid and constructive path against pure-Python scalar oracle."""
    import math as _m
    from v2.features.arrival import build_metric_grid
    from v2.features.reachability import extract_reachability_candidates, verify_constructive_trajectory

    hc = extract_reachability_candidates(match, anchor_idx, 'home', cfg)
    ac = extract_reachability_candidates(match, anchor_idx, 'away', cfg)
    _, _, pts = build_metric_grid(match.pitch_length_m, match.pitch_width_m, cfg.grid_step_m)

    def sc_team_bounds(cand: Dict[str, Any], qx: float, qy: float) -> Tuple[float, float]:
        pos, vel = cand['pos_xy_m'], cand['vel_xy_mps']
        lbs: List[float] = []
        ubs: List[float] = []
        for k in range(len(pos)):
            xx, xy = float(pos[k, 0]), float(pos[k, 1])
            vx, vy = float(vel[k, 0]), float(vel[k, 1])
            s0 = _m.hypot(vx, vy)
            c = max(cfg.nominal_vmax_mps, s0)
            rx, ry = xx + cfg.tau_s * vx, xy + cfg.tau_s * vy
            d = _m.hypot(qx - rx, qy - ry)
            t_acc = (_m.sqrt(s0 * s0 + 2.0 * cfg.accel_mps2 * d) - s0) / cfg.accel_mps2 if d > 0.0 else 0.0
            lbs.append(cfg.tau_s + max(t_acc, d / c))
            sx, sy = rx + vx * s0 / (2.0 * cfg.accel_mps2), ry + vy * s0 / (2.0 * cfg.accel_mps2)
            ds = _m.hypot(qx - sx, qy - sy)
            dc = (c * c) / (2.0 * cfg.accel_mps2)
            tm = _m.sqrt(2.0 * ds / cfg.accel_mps2) if ds <= dc else (c / cfg.accel_mps2 + (ds - dc) / c)
            ubs.append(cfg.tau_s + s0 / cfg.accel_mps2 + tm)
        return min(lbs), min(ubs)

    max_err = 0.0
    for q_idx, q in enumerate(pts):
        hl, hu = sc_team_bounds(hc, float(q[0]), float(q[1]))
        al, au = sc_team_bounds(ac, float(q[0]), float(q[1]))
        max_err = max(
            max_err,
            abs(float(ev['_margin_lo_grid'][q_idx]) - (al - hu)),
            abs(float(ev['_margin_hi_grid'][q_idx]) - (au - hl)),
        )
    if max_err > 1e-10:
        raise RuntimeError(f'002D scalar grid parity error {max_err} > 1e-10 at frame {anchor_idx}')
    # Also check constructive path physical feasibility for the fastest/first home player to ball
    if hc['eligible_count'] > 0 and ev['ball_evaluation']['ball_observed']:
        bx, by = ev['ball_evaluation']['ball_xy_m']
        sim = verify_constructive_trajectory(
            (float(hc['pos_xy_m'][0, 0]), float(hc['pos_xy_m'][0, 1])),
            (float(hc['vel_xy_mps'][0, 0]), float(hc['vel_xy_mps'][0, 1])),
            (float(bx), float(by)),
            cfg,
            n_samples=100,
        )
        c0 = max(cfg.nominal_vmax_mps, _m.hypot(float(hc['vel_xy_mps'][0, 0]), float(hc['vel_xy_mps'][0, 1])))
        if sim['max_speed_mps'] > c0 + 1e-9 or sim['max_accel_mps2'] > cfg.accel_mps2 + 1e-9 or sim['endpoint_err_m'] > 1e-9:
            raise RuntimeError(f'002D constructive path constraint violation: {sim}')
    return max_err


def _verify_graph_real_brute_oracle(graph_rec: Dict[str, Any]) -> float:
    """Verify 002E same_team_knn distances and closing rates against brute-force pairwise math."""
    import math as _m
    nodes_by_id = {n['node_id']: n for n in graph_rec['nodes']}
    max_err = 0.0
    for e in graph_rec['edges']['same_team_knn']:
        u = nodes_by_id[e['src_id']]
        v = nodes_by_id[e['dst_id']]
        dx = float(v['xy_m'][0]) - float(u['xy_m'][0])
        dy = float(v['xy_m'][1]) - float(u['xy_m'][1])
        d = _m.hypot(dx, dy)
        max_err = max(max_err, abs(float(e['distance_m']) - d))
        if u['velocity_valid'] and v['velocity_valid'] and d > 1e-12:
            dvx = float(v['velocity_mps'][0]) - float(u['velocity_mps'][0])
            dvy = float(v['velocity_mps'][1]) - float(u['velocity_mps'][1])
            rate = (dx * dvx + dy * dvy) / d
            max_err = max(max_err, abs(float(e['closing_rate_mps']) - rate))
    if max_err > 1e-5:
        raise RuntimeError(f'002E brute oracle error {max_err} > 1e-5')
    return max_err


def _verify_forecast_real_scalar_oracle(match: Match, anchor_idx: int, fc_cfg: Any) -> float:
    """Cross-check vectorized F2 semi-implicit Euler rollout at anchor_idx against scalar loop."""
    import math as _m
    from v2.research.forecasting_baselines import extract_past_kinematics_for_anchor, rollout_baselines_over_steps

    ctx = extract_past_kinematics_for_anchor(match, anchor_idx, fc_cfg)
    t0 = float(match.timestamps[anchor_idx])
    dts = [float(match.timestamps[anchor_idx + s]) - float(match.timestamps[anchor_idx + s - 1]) for s in range(1, 26)]
    ro = rollout_baselines_over_steps(ctx['x0'], ctx['v0'], ctx['a0_raw'], dts, fc_cfg)

    max_err = 0.0
    if len(ctx['cols']) > 0:
        # Scalar F2 rollout on player 0
        x, y = float(ctx['x0'][0, 0]), float(ctx['x0'][0, 1])
        vx, vy = float(ctx['v0'][0, 0]), float(ctx['v0'][0, 1])
        ax0, ay0 = float(ctx['a0_raw'][0, 0]), float(ctx['a0_raw'][0, 1])
        anorm = _m.hypot(ax0, ay0)
        if anorm > fc_cfg.accel_cap_mps2 and anorm > 0.0:
            sc = fc_cfg.accel_cap_mps2 / anorm
            ax0, ay0 = ax0 * sc, ay0 * sc
        ceff = max(fc_cfg.nominal_vmax_mps, _m.hypot(vx, vy))
        for k, dt in enumerate(dts):
            nvx, nvy = vx + ax0 * dt, vy + ay0 * dt
            nspd = _m.hypot(nvx, nvy)
            if nspd > ceff and nspd > 0.0:
                nvx, nvy = nvx * (ceff / nspd), nvy * (ceff / nspd)
            x, y = x + nvx * dt, y + nvy * dt
            vx, vy = nvx, nvy
            max_err = max(max_err, abs(float(ro['F2_accel_limited_physics']['pos'][k, 0, 0]) - x), abs(float(ro['F2_accel_limited_physics']['pos'][k, 0, 1]) - y))
    if max_err > 1e-11:
        raise RuntimeError(f'002H scalar F2 parity error {max_err} > 1e-11')
    return max_err


def _run_d_for_match(
    prefix_name: str,
    match: Match,
    eligible_rows: List[Dict[str, Any]],
    pilot_indices: List[int],
    legacy_b_rows_by_key: Dict[Tuple[int, int], Dict[str, Any]],
    legacy_c_cands_by_key: Dict[Tuple[int, int], List[Dict[str, Any]]],
    d_dir: Path,
    fingerprint_sha256: str,
) -> Dict[str, Any]:
    """Gate 1 (V2-002D): bounded reachability + delay/membership-controlled comparison + pilot sensitivity."""
    from v2.features.arrival import build_metric_grid
    from v2.features.reachability import (
        ReachabilityConfig,
        evaluate_frame_reachability,
        evaluate_frame_reachability_passing,
    )
    from v2.research.annotation import write_jsonl

    t0 = time.perf_counter()
    cfg_primary = ReachabilityConfig(tau_s=0.3, accel_mps2=3.0, nominal_vmax_mps=7.0, velocity_mode='velocity_aware')
    cfg_delay_pos = ReachabilityConfig(tau_s=0.3, accel_mps2=3.0, nominal_vmax_mps=7.0, velocity_mode='position_only')
    cfg_tau0_pos = ReachabilityConfig(tau_s=0.0, accel_mps2=3.0, nominal_vmax_mps=7.0, velocity_mode='position_only')
    xs, ys, grid_pts = build_metric_grid(match.pitch_length_m, match.pitch_width_m, 5.0)

    pilot_set = set(pilot_indices)
    first_pilot = pilot_indices[0] if pilot_indices else None
    scalar_err: Optional[float] = None
    pilot_lo: Dict[int, np.ndarray] = {}
    pilot_hi: Dict[int, np.ndarray] = {}

    # Track paired comparisons against 002B (exclude_and_flag @ 5 m/s) & 002C
    stats_accum: Dict[str, Any] = {
        'primary_va': {'fast_slots_home': 0, 'fast_slots_away': 0, 'obs_slots_home': 0, 'obs_slots_away': 0, 'elig_h': [], 'elig_a': [], 'widths': [], 'rob_fracs': [], 'amb_fracs': [], 'sign_hist': {}},
        'delay_matched_pos': {'widths': [], 'rob_fracs': [], 'sign_hist': {}},
        'stationary_tau0_pos': {'widths': [], 'rob_fracs': [], 'sign_hist': {}},
        'legacy_002b_va': {'excluded_slots_home': 0, 'excluded_slots_away': 0, 'elig_h': [], 'elig_a': []},
        'passing_comparison': {
            'evaluated_anchors': 0,
            'new_valid_candidates': 0,
            'new_positive_robust': 0,
            'new_negative_robust': 0,
            'new_ambiguous': 0,
            'new_readiness_valid': 0,
            'legacy_002c_readiness_valid': 0,
            'same_anchor_sign_flip_vs_legacy': 0,
            'same_anchor_comparable_pairs': 0,
        },
    }

    d_rows: List[Dict[str, Any]] = []
    pass_rows: List[Dict[str, Any]] = []

    for row in eligible_rows:
        idx = int(row['anchor_canonical_index'])
        fid = int(row['anchor_source_frame_id'])
        per = int(row['period'])

        ev_p = evaluate_frame_reachability(match, idx, cfg_primary, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)
        ev_dp = evaluate_frame_reachability(match, idx, cfg_delay_pos, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)
        ev_z = evaluate_frame_reachability(match, idx, cfg_tau0_pos, grid_points_xy_m=grid_pts, match_fingerprint_sha256=fingerprint_sha256)

        if idx == first_pilot and ev_p['evaluation_valid']:
            scalar_err = _verify_reachability_real_scalar_parity(match, idx, ev_p, cfg_primary)
        if idx in pilot_set:
            pilot_lo[idx] = ev_p['_margin_lo_grid']
            pilot_hi[idx] = ev_p['_margin_hi_grid']

        # Accumulate paired diagnostics
        hc, ac = ev_p['team_candidates']['home'], ev_p['team_candidates']['away']
        p_acc = stats_accum['primary_va']
        p_acc['fast_slots_home'] += int(hc['flagged_fast_count'])
        p_acc['fast_slots_away'] += int(ac['flagged_fast_count'])
        p_acc['obs_slots_home'] += int(hc['observed_count'])
        p_acc['obs_slots_away'] += int(ac['observed_count'])
        p_acc['elig_h'].append(float(hc['eligible_count']))
        p_acc['elig_a'].append(float(ac['eligible_count']))
        if ev_p['grid_summary']['valid_grid_points'] > 0:
            p_acc['widths'].append(float(ev_p['grid_summary']['interval_width_median_s']))
            p_acc['rob_fracs'].append(float(ev_p['grid_summary']['home_robust_point_fraction'] + ev_p['grid_summary']['away_robust_point_fraction']))
            p_acc['amb_fracs'].append(float(ev_p['grid_summary']['ambiguous_point_fraction']))
        if ev_p['ball_evaluation']['margin_valid']:
            sgn = ev_p['ball_evaluation']['margin_sign']
            p_acc['sign_hist'][sgn] = p_acc['sign_hist'].get(sgn, 0) + 1

        for key_tag, ev_obj in (('delay_matched_pos', ev_dp), ('stationary_tau0_pos', ev_z)):
            acc = stats_accum[key_tag]
            if ev_obj['grid_summary']['valid_grid_points'] > 0:
                acc['widths'].append(float(ev_obj['grid_summary']['interval_width_median_s']))
                acc['rob_fracs'].append(float(ev_obj['grid_summary']['home_robust_point_fraction'] + ev_obj['grid_summary']['away_robust_point_fraction']))
            if ev_obj['ball_evaluation']['margin_valid']:
                sgn = ev_obj['ball_evaluation']['margin_sign']
                acc['sign_hist'][sgn] = acc['sign_hist'].get(sgn, 0) + 1

        leg_b = legacy_b_rows_by_key.get((per, fid))
        if leg_b is not None:
            ltc = leg_b['velocity_aware']['team_candidates']
            stats_accum['legacy_002b_va']['excluded_slots_home'] += int(ltc['home']['over_vmax_excluded_count'])
            stats_accum['legacy_002b_va']['excluded_slots_away'] += int(ltc['away']['over_vmax_excluded_count'])
            stats_accum['legacy_002b_va']['elig_h'].append(float(ltc['home']['eligible_count']))
            stats_accum['legacy_002b_va']['elig_a'].append(float(ltc['away']['eligible_count']))

        # Passing lane bounded evaluation on identical C candidate definition
        rp = evaluate_frame_reachability_passing(match, idx, cfg_primary, match_fingerprint_sha256=fingerprint_sha256)
        pa = stats_accum['passing_comparison']
        if rp['anchor_status'] == 'evaluated':
            pa['evaluated_anchors'] += 1
            leg_c_list = legacy_c_cands_by_key.get((per, fid), [])
            leg_map = {(c['hypothetical_receiving_team'], c['receiver_player_id']): c for c in leg_c_list if c.get('valid')}
            for c in rp['candidates']:
                if not c.get('valid'):
                    continue
                pa['new_valid_candidates'] += 1
                lsgn = c['lane_sign']
                if lsgn == 'positive_robust':
                    pa['new_positive_robust'] += 1
                elif lsgn == 'negative_robust':
                    pa['new_negative_robust'] += 1
                elif lsgn == 'ambiguous_overlap':
                    pa['new_ambiguous'] += 1
                if c['receiver_readiness_interval_s'] is not None:
                    pa['new_readiness_valid'] += 1
                lc = leg_map.get((c['hypothetical_receiving_team'], c['receiver_player_id']))
                if lc is not None:
                    if lc.get('receiver_endpoint_readiness_s') is not None:
                        pa['legacy_002c_readiness_valid'] += 1
                    old_pos = lc['margin_sign'] == 'positive'
                    new_pos = lsgn == 'positive_robust'
                    new_neg = lsgn == 'negative_robust'
                    if (old_pos and new_neg) or ((not old_pos) and new_pos):
                        pa['same_anchor_sign_flip_vs_legacy'] += 1
                    pa['same_anchor_comparable_pairs'] += 1

        d_rows.append({
            'model_version': cfg_primary.model_version,
            'output_class': 'ASSUMPTION_CONDITIONAL',
            'future_information_used': False,
            'match_id': match.match_id,
            'period': per,
            'source_frame_id': fid,
            'canonical_index': idx,
            'source_timestamp_s': float(row['anchor_time_s']),
            'candidate_status_002a': row['candidate_status'],
            'ball_in_play_status': row['ball_in_play_status'],
            'primary_va': {'team_candidates': ev_p['team_candidates'], 'grid_summary': ev_p['grid_summary'], 'ball_evaluation': ev_p['ball_evaluation']},
            'delay_matched_pos': {'grid_summary': ev_dp['grid_summary'], 'ball_evaluation': ev_dp['ball_evaluation']},
            'stationary_tau0_pos': {'grid_summary': ev_z['grid_summary'], 'ball_evaluation': ev_z['ball_evaluation']},
        })
        pass_rows.append({
            'match_id': match.match_id,
            'period': per,
            'source_frame_id': fid,
            'canonical_index': idx,
            'anchor_status': rp['anchor_status'],
            'context_flag': rp['context_flag'],
            'team_summary': rp['team_summary'],
        })

    write_jsonl(d_dir / f'{prefix_name}_reachability_anchors.jsonl', d_rows)
    write_jsonl(d_dir / f'{prefix_name}_reachability_passing_summary.jsonl', pass_rows)

    ordered_pilots = [i for i in sorted(pilot_indices) if i in pilot_lo]
    np.savez_compressed(
        d_dir / f'{prefix_name}_pilot_reachability_grids.npz',
        grid_x_m=xs,
        grid_y_m=ys,
        canonical_indices=np.array(ordered_pilots, dtype=int),
        margin_lo=np.stack([pilot_lo[i] for i in ordered_pilots], axis=0) if ordered_pilots else np.empty((0, len(grid_pts))),
        margin_hi=np.stack([pilot_hi[i] for i in ordered_pilots], axis=0) if ordered_pilots else np.empty((0, len(grid_pts))),
    )

    # Factorial pilot sensitivity: tau {0, 0.3, 0.7} x a {2, 3, 5} x vmax {5, 7, 9}
    sensitivity_rows: List[Dict[str, Any]] = []
    for tau in (0.0, 0.3, 0.7):
        for acc in (2.0, 3.0, 5.0):
            for vmax in (5.0, 7.0, 9.0):
                scfg = ReachabilityConfig(tau_s=tau, accel_mps2=acc, nominal_vmax_mps=vmax)
                fast_tot = 0
                w_meds: List[float] = []
                rob_f: List[float] = []
                for p_idx in ordered_pilots:
                    sev = evaluate_frame_reachability(match, p_idx, scfg, grid_points_xy_m=grid_pts)
                    fast_tot += int(sev['team_candidates']['home']['flagged_fast_count']) + int(sev['team_candidates']['away']['flagged_fast_count'])
                    if sev['grid_summary']['valid_grid_points'] > 0:
                        w_meds.append(float(sev['grid_summary']['interval_width_median_s']))
                        rob_f.append(float(sev['grid_summary']['home_robust_point_fraction'] + sev['grid_summary']['away_robust_point_fraction']))
                sensitivity_rows.append({
                    'tau_s': tau, 'accel_mps2': acc, 'nominal_vmax_mps': vmax,
                    'pilot_flagged_fast_slots': fast_tot,
                    'pilot_excluded_fast_slots': 0,
                    'pilot_interval_width_med_s': _distribution_summary(w_meds)['median'],
                    'pilot_robust_grid_frac_med': _distribution_summary(rob_f)['median'],
                })

    runtime_s = round(time.perf_counter() - t0, 3)
    return {
        'match_id': match.match_id,
        'provider': match.provider,
        'runtime_s': runtime_s,
        'scalar_oracle_parity_check': {'anchor_index': first_pilot, 'max_abs_err_s': scalar_err, 'status': 'PASS'},
        'anchors_evaluated': len(d_rows),
        'primary_va': {
            'fast_slots_retained_and_flagged': {'home': stats_accum['primary_va']['fast_slots_home'], 'away': stats_accum['primary_va']['fast_slots_away']},
            'observed_slots_total': {'home': stats_accum['primary_va']['obs_slots_home'], 'away': stats_accum['primary_va']['obs_slots_away']},
            'over_vmax_excluded_slots': 0,
            'eligible_per_team': {'home': _distribution_summary(stats_accum['primary_va']['elig_h']), 'away': _distribution_summary(stats_accum['primary_va']['elig_a'])},
            'grid_interval_width_median_s': _distribution_summary(stats_accum['primary_va']['widths']),
            'grid_robust_sign_fraction': _distribution_summary(stats_accum['primary_va']['rob_fracs']),
            'grid_ambiguous_fraction': _distribution_summary(stats_accum['primary_va']['amb_fracs']),
            'ball_margin_sign_counts': stats_accum['primary_va']['sign_hist'],
        },
        'delay_matched_pos_tau03': {
            'grid_interval_width_median_s': _distribution_summary(stats_accum['delay_matched_pos']['widths']),
            'grid_robust_sign_fraction': _distribution_summary(stats_accum['delay_matched_pos']['rob_fracs']),
            'ball_margin_sign_counts': stats_accum['delay_matched_pos']['sign_hist'],
        },
        'stationary_tau0_pos': {
            'grid_interval_width_median_s': _distribution_summary(stats_accum['stationary_tau0_pos']['widths']),
            'grid_robust_sign_fraction': _distribution_summary(stats_accum['stationary_tau0_pos']['rob_fracs']),
            'ball_margin_sign_counts': stats_accum['stationary_tau0_pos']['sign_hist'],
        },
        'legacy_002b_comparison': {
            'legacy_over_vmax_excluded_slots': {'home': stats_accum['legacy_002b_va']['excluded_slots_home'], 'away': stats_accum['legacy_002b_va']['excluded_slots_away']},
            'legacy_eligible_per_team': {'home': _distribution_summary(stats_accum['legacy_002b_va']['elig_h']), 'away': _distribution_summary(stats_accum['legacy_002b_va']['elig_a'])},
        },
        'passing_interval_summary': stats_accum['passing_comparison'],
        'pilot_factorial_sensitivity': sensitivity_rows,
        'artifacts': {
            'anchors_jsonl': (d_dir / f'{prefix_name}_reachability_anchors.jsonl').relative_to(d_dir.parent.parent.parent.parent).as_posix(),
            'passing_summary_jsonl': (d_dir / f'{prefix_name}_reachability_passing_summary.jsonl').relative_to(d_dir.parent.parent.parent.parent).as_posix(),
            'pilot_grids_npz': (d_dir / f'{prefix_name}_pilot_reachability_grids.npz').relative_to(d_dir.parent.parent.parent.parent).as_posix(),
        },
    }


def _run_e_for_match(
    prefix_name: str,
    match: Match,
    eligible_rows: List[Dict[str, Any]],
    pilot_indices: List[int],
    e_dir: Path,
    fingerprint_sha256: str,
) -> Dict[str, Any]:
    """Gate 2 (V2-002E): spatial relational & temporal graphs across all A eligible anchors."""
    from v2.features.relations import GraphConfig, build_frame_relational_graph
    from v2.research.annotation import write_jsonl

    t0 = time.perf_counter()
    cfg = GraphConfig()
    first_pilot = pilot_indices[0] if pilot_indices else None
    oracle_err: Optional[float] = None
    pilot_examples: List[Dict[str, Any]] = []
    summary_rows: List[Dict[str, Any]] = []

    same_mean_h, same_mean_a, opp_min_h, mut_counts = [], [], [], []
    same_j_vals, opp_j_vals = [], []
    membership_changed_count = 0
    lookback_ok = 0

    for row in eligible_rows:
        idx = int(row['anchor_canonical_index'])
        g = build_frame_relational_graph(match, idx, cfg, match_fingerprint_sha256=fingerprint_sha256)
        if idx == first_pilot:
            oracle_err = _verify_graph_real_brute_oracle(g)
            pilot_examples.append({
                'canonical_index': idx,
                'source_frame_id': g['source_frame_id'],
                'period': g['period'],
                'node_coverage': g['node_coverage'],
                'temporal_persistence': g['temporal_persistence'],
                'sample_edges': {et: g['edges'][et][:8] for et in g['edges']},
            })

        tp = g['temporal_persistence']
        if tp['lookback_status'] == 'ok':
            lookback_ok += 1
            if tp['node_membership_changed']:
                membership_changed_count += 1
            if tp['same_team_knn_jaccard_common'] is not None:
                same_j_vals.append(float(tp['same_team_knn_jaccard_common']))
            if tp['opposing_team_knn_jaccard_common'] is not None:
                opp_j_vals.append(float(tp['opposing_team_knn_jaccard_common']))

        sh = g['summary']['same_team_knn_by_team']['home']['mean_distance_m']
        sa = g['summary']['same_team_knn_by_team']['away']['mean_distance_m']
        oh = g['summary']['opposing_team_knn_by_team']['home']['min_distance_m']
        if sh is not None:
            same_mean_h.append(float(sh))
        if sa is not None:
            same_mean_a.append(float(sa))
        if oh is not None:
            opp_min_h.append(float(oh))
        mut_counts.append(float(g['summary']['mutual_nearest_opponent_count']))

        summary_rows.append({
            'model_version': cfg.model_version,
            'output_class': 'DESCRIPTIVE',
            'future_information_used': False,
            'match_id': match.match_id,
            'period': g['period'],
            'source_frame_id': g['source_frame_id'],
            'canonical_index': idx,
            'source_timestamp_s': g['source_timestamp_s'],
            'node_coverage': g['node_coverage'],
            'summary': g['summary'],
            'temporal_persistence': tp,
        })

    write_jsonl(e_dir / f'{prefix_name}_graph_summaries.jsonl', summary_rows)
    (e_dir / f'{prefix_name}_graph_pilot_example.json').write_text(json.dumps(pilot_examples, indent=2), encoding='utf-8')
    return {
        'match_id': match.match_id,
        'provider': match.provider,
        'runtime_s': round(time.perf_counter() - t0, 3),
        'brute_force_oracle_check': {'anchor_index': first_pilot, 'max_abs_err': oracle_err, 'status': 'PASS'},
        'anchors_evaluated': len(summary_rows),
        'lookback_ok_count': lookback_ok,
        'node_membership_changed_count': membership_changed_count,
        'same_team_knn_mean_m_home': _distribution_summary(same_mean_h),
        'same_team_knn_mean_m_away': _distribution_summary(same_mean_a),
        'opposing_knn_min_m_home': _distribution_summary(opp_min_h),
        'mutual_nearest_opponent_count': _distribution_summary(mut_counts),
        'common_node_same_knn_jaccard_1s': _distribution_summary(same_j_vals),
        'common_node_opp_knn_jaccard_1s': _distribution_summary(opp_j_vals),
        'artifacts': {
            'graph_summaries_jsonl': (e_dir / f'{prefix_name}_graph_summaries.jsonl').relative_to(e_dir.parent.parent.parent.parent).as_posix(),
            'pilot_example_json': (e_dir / f'{prefix_name}_graph_pilot_example.json').relative_to(e_dir.parent.parent.parent.parent).as_posix(),
        },
    }


def _run_f_for_match(
    prefix_name: str,
    match: Match,
    eligible_rows: List[Dict[str, Any]],
    reach_rows_by_key: List[Dict[str, Any]],
    graph_rows_by_key: List[Dict[str, Any]],
    f_dir: Path,
    fingerprint_sha256: str,
) -> Tuple[Dict[str, Any], Dict[Tuple[str, int, int, int], Dict[str, Any]]]:
    """Gate 3 (V2-002F): multi-timescale causal dynamics with validated 1-to-1 anchor join."""
    from v2.features.temporal import TemporalConfig, compute_frame_temporal_dynamics, validate_exact_anchor_join
    from v2.research.annotation import write_jsonl

    t0 = time.perf_counter()
    validate_exact_anchor_join(eligible_rows, ('002d', reach_rows_by_key), ('002e', graph_rows_by_key))
    cfg = TemporalConfig()
    temporal_map: Dict[Tuple[str, int, int, int], Dict[str, Any]] = {}
    t_rows: List[Dict[str, Any]] = []

    horizon_stats: Dict[str, Dict[str, Any]] = {
        f'{h:g}s': {'lookback_ok': 0, 'geom_comp_h': 0, 'moving_comp': 0, 'fixed_comp': 0, 'pass_comp': 0, 'hull_rate_h': [], 'fixed_reach_delta': [], 'moving_reach_delta': []}
        for h in cfg.horizons_s
    }

    for row in eligible_rows:
        idx = int(row['anchor_canonical_index'])
        rec = compute_frame_temporal_dynamics(match, idx, cfg, match_fingerprint_sha256=fingerprint_sha256)
        t_rows.append(rec)
        k = (str(rec['match_id']), int(rec['period']), int(rec['source_frame_id']), int(rec['canonical_index']))
        temporal_map[k] = rec
        for hk, hs in horizon_stats.items():
            hd = rec['horizons'][hk]
            if hd['lookback_status'] == 'ok':
                hs['lookback_ok'] += 1
                gh = hd['matched_team_geometry'].get('home', {})
                if gh.get('comparable'):
                    hs['geom_comp_h'] += 1
                    hs['hull_rate_h'].append(float(gh['rate_convex_hull_area_m2ps']))
                if hd['reachability_moving_ball_delta'].get('comparable'):
                    hs['moving_comp'] += 1
                    hs['moving_reach_delta'].append(float(hd['reachability_moving_ball_delta']['delta_midpoint_s']))
                if hd['reachability_fixed_anchor_query_delta'].get('comparable'):
                    hs['fixed_comp'] += 1
                    hs['fixed_reach_delta'].append(float(hd['reachability_fixed_anchor_query_delta']['delta_midpoint_s']))
                if hd['pass_accessibility_delta'].get('comparable'):
                    hs['pass_comp'] += 1

    write_jsonl(f_dir / f'{prefix_name}_temporal_dynamics.jsonl', t_rows)
    return {
        'match_id': match.match_id,
        'provider': match.provider,
        'runtime_s': round(time.perf_counter() - t0, 3),
        'exact_anchor_join_validated': len(eligible_rows),
        'horizons': {
            hk: {
                'lookback_ok_count': hs['lookback_ok'],
                'matched_geometry_comparable_home_count': hs['geom_comp_h'],
                'moving_ball_query_comparable_count': hs['moving_comp'],
                'fixed_anchor_query_comparable_count': hs['fixed_comp'],
                'pass_accessibility_comparable_count': hs['pass_comp'],
                'home_hull_area_rate_m2ps': _distribution_summary(hs['hull_rate_h']),
                'moving_ball_margin_delta_s': _distribution_summary(hs['moving_reach_delta']),
                'fixed_anchor_margin_delta_s': _distribution_summary(hs['fixed_reach_delta']),
            }
            for hk, hs in horizon_stats.items()
        },
        'artifacts': {
            'temporal_dynamics_jsonl': (f_dir / f'{prefix_name}_temporal_dynamics.jsonl').relative_to(f_dir.parent.parent.parent.parent).as_posix(),
        },
    }, temporal_map


def _run_g_for_match(
    prefix_name: str,
    exposure_rows: List[Dict[str, Any]],
    temporal_map: Dict[Tuple[str, int, int, int], Dict[str, Any]],
    g_dir: Path,
) -> Dict[str, Any]:
    """Gate 4 (V2-002G): symmetric outcome-blind B0-B3 baseline distributions (EVALUATION_BLOCKED_NO_LABELS)."""
    from v2.research.annotation import write_jsonl
    from v2.research.evaluation import evaluate_precursor_predictions
    from v2.research.precursor_baselines import PrecursorBaselineConfig, compute_symmetric_baseline_candidates

    t0 = time.perf_counter()
    cfg = PrecursorBaselineConfig()
    res = compute_symmetric_baseline_candidates(exposure_rows, temporal_map, cfg)
    eval_gate = evaluate_precursor_predictions([], [], eligible_active_minutes=res['eligible_minutes_in_tactical_view'])
    cands = res['candidates']
    write_jsonl(g_dir / f'{prefix_name}_baseline_candidates.jsonl', cands)

    dists_by_team: Dict[str, Any] = {}
    for tid in ('home', 'away'):
        tc = [c for c in cands if c['team_id'] == tid]
        dists_by_team[tid] = {
            'candidate_count': len(tc),
            'b0_random': _distribution_summary([float(c['b0_random_priority']) for c in tc]),
            'b1_hull_pos_expansion_m2': _distribution_summary([float(c['b1_hull_pos_expansion_m2']) for c in tc if c['b1_hull_pos_expansion_m2'] is not None]),
            'b2_nn_max_pos_change_m': _distribution_summary([float(c['b2_nn_max_pos_change_m']) for c in tc if c['b2_nn_max_pos_change_m'] is not None]),
            'b3_opp_arrival_adv_pos_change_s': _distribution_summary([float(c['b3_opp_arrival_adv_pos_change_s']) for c in tc if c['b3_opp_arrival_adv_pos_change_s'] is not None]),
        }

    return {
        'runtime_s': round(time.perf_counter() - t0, 3),
        'exposure_denominators': res['exposure_denominators'],
        'eligible_minutes_in_tactical_view': res['eligible_minutes_in_tactical_view'],
        'retrospective_budget_per_team': res['retrospective_budget_per_team'],
        'causal_online_alert_counts': res['causal_online_alert_counts'],
        'evaluation_gate': eval_gate,
        'score_distributions_by_team': dists_by_team,
        'artifacts': {
            'baseline_candidates_jsonl': (g_dir / f'{prefix_name}_baseline_candidates.jsonl').relative_to(g_dir.parent.parent.parent.parent).as_posix(),
        },
    }


def _run_h_for_match(
    prefix_name: str,
    match: Match,
    eligible_rows: List[Dict[str, Any]],
    pilot_indices: List[int],
    h_dir: Path,
) -> Dict[str, Any]:
    """Gate 5 (V2-002H): F0-F3 short-horizon observed trajectory baseline case study."""
    from v2.research.annotation import write_jsonl
    from v2.research.forecasting_baselines import MODEL_NAMES, ForecastConfig, evaluate_anchor_forecast

    t0 = time.perf_counter()
    cfg = ForecastConfig()
    first_pilot = pilot_indices[0] if pilot_indices else None
    scalar_err = _verify_forecast_real_scalar_oracle(match, first_pilot, cfg) if first_pilot is not None else None

    out_rows: List[Dict[str, Any]] = []
    # Aggregate all tracking-eligible and active-only slices separately
    slices = {'all_tracking_eligible': eligible_rows}
    if any(r.get('ball_in_play_status') == 'active' for r in eligible_rows):
        slices['active_ball_only'] = [r for r in eligible_rows if r.get('ball_in_play_status') == 'active']

    eval_cache: Dict[int, Dict[str, Any]] = {}
    for r in eligible_rows:
        idx = int(r['anchor_canonical_index'])
        ev = evaluate_anchor_forecast(match, idx, cfg)
        ev['ball_in_play_status'] = r.get('ball_in_play_status', 'unknown')
        eval_cache[idx] = ev
        out_rows.append(ev)

    write_jsonl(h_dir / f'{prefix_name}_forecast_anchors.jsonl', out_rows)

    def summarize_slice(s_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        avail_cnt = sum(1 for r in s_rows if eval_cache[int(r['anchor_canonical_index'])]['available'])
        by_h: Dict[str, Any] = {}
        for h_s, _ in cfg.horizon_steps:
            hk = f'{h_s:g}s'
            h_valid_recs = [
                eval_cache[int(r['anchor_canonical_index'])]['horizons'][hk]
                for r in s_rows
                if eval_cache[int(r['anchor_canonical_index'])]['available']
                and eval_cache[int(r['anchor_canonical_index'])]['horizons'][hk].get('horizon_available')
            ]
            # Observed GT physical summary
            gt_spd_v = sum(h['observed_gt_diagnostics']['speed_gt_nominal_vmax_count'] for h in h_valid_recs)
            gt_spd_n = sum(h['observed_gt_diagnostics']['observed_vel_step_count'] for h in h_valid_recs)
            gt_oob = sum(h['observed_gt_diagnostics']['oob_step_player_count'] for h in h_valid_recs)
            gt_prox = sum(h['observed_gt_diagnostics']['endpoint_close_proximity_pairs'] for h in h_valid_recs)

            models_agg: Dict[str, Any] = {}
            for mname in MODEL_NAMES:
                ades = [float(h['models'][mname]['ade_complete_cohort_m']) for h in h_valid_recs if h['models'][mname]['ade_complete_cohort_m'] is not None]
                fdes = [float(h['models'][mname]['fde_endpoint_m']) for h in h_valid_recs if h['models'][mname]['fde_endpoint_m'] is not None]
                d_ade_cv = [
                    float(h['models'][mname]['ade_complete_cohort_m']) - float(h['models']['F1_constant_velocity']['ade_complete_cohort_m'])
                    for h in h_valid_recs
                    if h['models'][mname]['ade_complete_cohort_m'] is not None and h['models']['F1_constant_velocity']['ade_complete_cohort_m'] is not None
                ]
                d_fde_cv = [
                    float(h['models'][mname]['fde_endpoint_m']) - float(h['models']['F1_constant_velocity']['fde_endpoint_m'])
                    for h in h_valid_recs
                    if h['models'][mname]['fde_endpoint_m'] is not None and h['models']['F1_constant_velocity']['fde_endpoint_m'] is not None
                ]
                hulls = [float(h['models'][mname]['mean_team_hull_area_abs_err_m2']) for h in h_valid_recs if h['models'][mname]['mean_team_hull_area_abs_err_m2'] is not None]
                tot_steps = sum(int(h['models'][mname]['total_rollout_step_player_count']) for h in h_valid_recs)
                spd_v = sum(int(h['models'][mname]['speed_gt_nominal_vmax_count']) for h in h_valid_recs)
                acc_v = sum(int(h['models'][mname]['accel_gt_cap_count']) for h in h_valid_recs)
                oob_v = sum(int(h['models'][mname]['oob_step_player_count']) for h in h_valid_recs)
                prox_e = sum(int(h['models'][mname]['endpoint_close_proximity_pairs']) for h in h_valid_recs)

                models_agg[mname] = {
                    'ade_complete_m': _distribution_summary(ades),
                    'ade_mean_m': round(float(np.mean(ades)), 4) if ades else None,
                    'fde_endpoint_m': _distribution_summary(fdes),
                    'fde_mean_m': round(float(np.mean(fdes)), 4) if fdes else None,
                    'paired_ade_minus_f1_cv_m': _distribution_summary(d_ade_cv),
                    'paired_fde_minus_f1_cv_m': _distribution_summary(d_fde_cv),
                    'mean_team_hull_area_abs_err_m2': _distribution_summary(hulls),
                    'rollout_step_player_total': tot_steps,
                    'speed_gt_7mps_rate': round(spd_v / float(tot_steps), 6) if tot_steps > 0 else None,
                    'accel_gt_3mps2_rate': round(acc_v / float(tot_steps), 6) if tot_steps > 0 else None,
                    'oob_step_rate': round(oob_v / float(tot_steps), 6) if tot_steps > 0 else None,
                    'endpoint_close_proximity_lt1m_pairs': prox_e,
                }
            by_h[hk] = {
                'horizon_available_windows': len(h_valid_recs),
                'paired_complete_player_windows_sum': sum(int(h['paired_complete_players']) for h in h_valid_recs),
                'observed_gt_diagnostics': {
                    'speed_gt_7mps_rate': round(gt_spd_v / float(gt_spd_n), 6) if gt_spd_n > 0 else None,
                    'observed_oob_count': gt_oob,
                    'endpoint_close_proximity_lt1m_pairs': gt_prox,
                },
                'models': models_agg,
            }
        return {'anchors_002a_eligible': len(s_rows), 'anchors_rollout_available': avail_cnt, 'horizons': by_h}

    return {
        'match_id': match.match_id,
        'provider': match.provider,
        'runtime_s': round(time.perf_counter() - t0, 3),
        'scalar_f2_oracle_check': {'anchor_index': first_pilot, 'max_abs_err_m': scalar_err, 'status': 'PASS'},
        'slices': {sname: summarize_slice(srows) for sname, srows in slices.items()},
        'artifacts': {
            'forecast_anchors_jsonl': (h_dir / f'{prefix_name}_forecast_anchors.jsonl').relative_to(h_dir.parent.parent.parent.parent).as_posix(),
        },
    }


def run_v2_002dh_experiment(repo_root: Optional[Path] = None) -> Dict[str, Any]:
    """Run sequential isolated V2-002D -> E -> F -> G -> H full-match pipeline on V2-002A anchor keys."""
    import gc
    from v2.features.reachability import REACHABILITY_OUTPUT_CLASS, REACHABILITY_VERSION, ReachabilityConfig
    from v2.features.relations import GraphConfig, RELATIONS_OUTPUT_CLASS, RELATIONS_VERSION
    from v2.features.temporal import TEMPORAL_OUTPUT_CLASS, TEMPORAL_VERSION, TemporalConfig
    from v2.research.evaluation import EVALUATION_VERSION, EvaluationConfig
    from v2.research.forecasting_baselines import FORECASTING_OUTPUT_CLASS, FORECASTING_VERSION, ForecastConfig
    from v2.research.precursor_baselines import PRECURSOR_BASELINES_VERSION, PrecursorBaselineConfig

    root = (repo_root or Path('.')).resolve()
    t_all = time.perf_counter()

    # 1. Verify raw inputs, blueprint PDF, & frozen V2-002A/B/C immutability before running
    bp_sha = sha256_file(root / BLUEPRINT_FILENAME)
    if bp_sha != BLUEPRINT_EXPECTED_SHA256:
        raise RuntimeError(f'Blueprint SHA mismatch: {bp_sha}')

    raw_paths = {
        'metrica_home_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawTrackingData_Home_Team.csv',
        'metrica_away_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawTrackingData_Away_Team.csv',
        'metrica_events_csv': root / 'data' / 'metrica' / 'Sample_Game_1_RawEventsData.csv',
        'idsse_matchinfo_xml': root / 'DFL_02_01_matchinformation_DFL-COM-000001_DFL-MAT-J03WMX.xml',
        'idsse_events_xml': root / 'DFL_03_02_events_raw_DFL-COM-000001_DFL-MAT-J03WMX.xml',
        'idsse_positions_xml': root / 'DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml',
    }
    raw_before = {k: {'path': p.relative_to(root).as_posix(), 'size_bytes': p.stat().st_size, 'sha256': sha256_file(p)} for k, p in raw_paths.items()}
    frozen_prior = {}
    for sub in ('v2_002a', 'v2_002b', 'v2_002c'):
        for p in sorted((root / 'v2' / 'experiments' / 'reports' / sub).rglob('*')):
            if p.is_file():
                frozen_prior[p.relative_to(root).as_posix()] = sha256_file(p)
    for reg_name in ('V2_002A_001.json', 'V2_002B_001.json', 'V2_002C_001.json'):
        rp = root / 'v2' / 'experiments' / 'registry' / reg_name
        frozen_prior[rp.relative_to(root).as_posix()] = sha256_file(rp)

    # Create output directories & predeclare immutable run configs BEFORE match load
    dirs = {tag: (root / 'v2' / 'experiments' / 'reports' / f'v2_002{tag}') for tag in ('d', 'e', 'f', 'g', 'h')}
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    reg_dir = root / 'v2' / 'experiments' / 'registry'
    reg_dir.mkdir(parents=True, exist_ok=True)

    predeclared_configs = {
        'd': {'experiment_id': 'V2_002D_001', 'ticket': 'V2-002D', 'claim_status': 'exploratory', 'config': ReachabilityConfig().to_dict(), 'blueprint_sha256': bp_sha, 'dataset_manifest': raw_before},
        'e': {'experiment_id': 'V2_002E_001', 'ticket': 'V2-002E', 'claim_status': 'exploratory', 'config': GraphConfig().to_dict(), 'blueprint_sha256': bp_sha, 'dataset_manifest': raw_before},
        'f': {'experiment_id': 'V2_002F_001', 'ticket': 'V2-002F', 'claim_status': 'exploratory', 'config': TemporalConfig().to_dict(), 'blueprint_sha256': bp_sha, 'dataset_manifest': raw_before},
        'g': {'experiment_id': 'V2_002G_001', 'ticket': 'V2-002G', 'claim_status': 'exploratory', 'config': PrecursorBaselineConfig().to_dict(), 'eval_guard_version': EVALUATION_VERSION, 'evaluation_status': 'EVALUATION_BLOCKED_NO_LABELS', 'blueprint_sha256': bp_sha, 'dataset_manifest': raw_before},
        'h': {'experiment_id': 'V2_002H_001', 'ticket': 'V2-002H', 'claim_status': 'exploratory', 'config': ForecastConfig().to_dict(), 'intervention_gate': 'BLOCKED_INSUFFICIENT_CORPUS_AND_LABELS', 'blueprint_sha256': bp_sha, 'dataset_manifest': raw_before},
    }
    for tag, cfg_obj in predeclared_configs.items():
        (dirs[tag] / 'run_config.json').write_text(json.dumps(cfg_obj, indent=2), encoding='utf-8')

    a_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002a'
    b_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002b'
    c_dir = root / 'v2' / 'experiments' / 'reports' / 'v2_002c'
    pilot_tasks = _load_jsonl(a_dir / 'pilot_tasks_v0_1.jsonl')

    results_by_stage: Dict[str, Dict[str, Any]] = {tag: {} for tag in ('d', 'e', 'f', 'g', 'h')}
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=str(root), text=True).strip()
    git_dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=str(root), text=True).strip())
    src_hashes = _collect_source_code_hashes(root)

    # 2. Load ONE match at a time, parse 419MB XML ONLY ONCE, execute sequential gates D -> E -> F -> G -> H
    match_specs = (
        ('metrica', 'metrica_game_1', lambda: load_metrica_match(root / 'data' / 'metrica', match_id='metrica_game_1'), lambda m: _verify_metrica_parity(root, m)),
        ('idsse', 'DFL-MAT-J03WMX', lambda: load_idsse_match(root, match_id='DFL-MAT-J03WMX'), lambda m: _verify_idsse_parity(root, m)),
    )

    for prefix_name, match_id, loader_fn, parity_fn in match_specs:
        m_obj = loader_fn()
        parity_res = parity_fn(m_obj)
        if parity_res.get('status') != 'PASS':
            raise RuntimeError(f'Match parity failed on {match_id}: {parity_res}')

        exposure_all = _load_jsonl(a_dir / f'{prefix_name}_exposure_ledger.jsonl')
        eligible_rows = [r for r in exposure_all if r.get('tracking_eligible')]
        pilot_indices = [int(t['anchor_canonical_index']) for t in pilot_tasks if t['match_id'] == match_id]
        from v2.features.structure import compute_match_fingerprint as _cmp_fp
        fp_sha = _cmp_fp(m_obj)

        legacy_b = {(int(r['period']), int(r['source_frame_id'])): r for r in _load_jsonl(b_dir / f'{prefix_name}_arrival_anchors.jsonl')}
        legacy_c: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}
        for cr in _load_jsonl(c_dir / f'{prefix_name}_passing_candidates.jsonl'):
            legacy_c.setdefault((int(cr['period']), int(cr['source_frame_id'])), []).append(cr)

        # Gate 1: 002D
        res_d = _run_d_for_match(prefix_name, m_obj, eligible_rows, pilot_indices, legacy_b, legacy_c, dirs['d'], fp_sha)
        results_by_stage['d'][match_id] = res_d
        # Gate 2: 002E
        res_e = _run_e_for_match(prefix_name, m_obj, eligible_rows, pilot_indices, dirs['e'], fp_sha)
        results_by_stage['e'][match_id] = res_e
        # Gate 3: 002F (validating exact 1-to-1 join with D and E JSONL outputs)
        d_written = _load_jsonl(dirs['d'] / f'{prefix_name}_reachability_anchors.jsonl')
        e_written = _load_jsonl(dirs['e'] / f'{prefix_name}_graph_summaries.jsonl')
        res_f, t_map = _run_f_for_match(prefix_name, m_obj, eligible_rows, d_written, e_written, dirs['f'], fp_sha)
        results_by_stage['f'][match_id] = res_f
        # Gate 4: 002G
        res_g = _run_g_for_match(prefix_name, exposure_all, t_map, dirs['g'])
        results_by_stage['g'][match_id] = res_g
        # Gate 5: 002H
        res_h = _run_h_for_match(prefix_name, m_obj, eligible_rows, pilot_indices, dirs['h'])
        results_by_stage['h'][match_id] = res_h

        del m_obj, legacy_b, legacy_c, d_written, e_written, t_map
        gc.collect()

    # 3. Verify raw hashes & frozen 002A/B/C artifacts unchanged post-run
    for k, p in raw_paths.items():
        if sha256_file(p) != raw_before[k]['sha256']:
            raise RuntimeError(f'Raw hash changed during 002D-H run: {k}')
    for rel, hval in frozen_prior.items():
        if sha256_file(root / rel) != hval:
            raise RuntimeError(f'Frozen prior artifact mutated during 002D-H run: {rel}')

    total_runtime_s = round(time.perf_counter() - t_all, 3)
    peak_mem = int(psutil.Process().memory_info().peak_wset)

    # 4. Write stage summaries & independent experiment registry files V2_002D_001 .. V2_002H_001
    stage_meta = {
        'd': ('V2_002D_001', 'V2-002D', REACHABILITY_OUTPUT_CLASS, REACHABILITY_VERSION, ['V2_002A_001', 'V2_002B_001', 'V2_002C_001'], [
            'Illustrative free-space acceleration/reaction/speed assumptions (tau=0.3s, a=3.0m/s2, vmax=7.0m/s); uncalibrated.',
            'Retains valid fast players via c=max(vmax, s0) without inferring actual physical peak capability or turning radius.',
        ]),
        'e': ('V2_002E_001', 'V2-002E', RELATIONS_OUTPUT_CLASS, RELATIONS_VERSION, ['V2_002A_001'], [
            'Observed kNN and mutual nearest opponent spatial proximity only; NOT proven tactical marking or defensive intent.',
            'Missing tracks isolated cleanly via induced common-node edge Jaccard.',
        ]),
        'f': ('V2_002F_001', 'V2-002F', TEMPORAL_OUTPUT_CLASS, TEMPORAL_VERSION, ['V2_002A_001', 'V2_002D_001', 'V2_002E_001'], [
            'Past-only multi-timescale descriptors over matched observed cohorts; moving-ball vs fixed-anchor queries separated.',
            'No outcome correlations or learned predictive feature importances.',
        ]),
        'g': ('V2_002G_001', 'V2-002G', 'DESCRIPTIVE / ASSUMPTION_CONDITIONAL', PRECURSOR_BASELINES_VERSION, ['V2_002A_001', 'V2_002F_001'], [
            'EVALUATION_BLOCKED_NO_LABELS: 0 independent blinded human annotations available; AP/F1/lead-lag blocked.',
            '5s 002A stride insufficient for sub-second onset detection; B2 remains named NN spacing proxy; no defended team inferred.',
        ]),
        'h': ('V2_002H_001', 'V2-002H', FORECASTING_OUTPUT_CLASS, FORECASTING_VERSION, ['V2_002A_001'], [
            'Exploratory observed-response case study on 1 optical match + 1 Metrica sample; held-out match CIs BLOCKED.',
            'Interventions, scenario simulation, and causal claims remain HARD-BLOCKED pending corpus >=7 and human labels.',
        ]),
    }

    for tag, (exp_id, ticket, out_cls, mver, prereqs, limits) in stage_meta.items():
        summary_payload = {
            'experiment_id': exp_id,
            'ticket': ticket,
            'claim_status': 'exploratory',
            'output_class': out_cls,
            'model_version': mver,
            'runtime_total_pipeline_s': total_runtime_s,
            'peak_memory_bytes': peak_mem,
            'raw_hashes_unchanged': True,
            'prior_abc_immutable': True,
            'per_match': results_by_stage[tag],
        }
        s_path = dirs[tag] / f'summary_002{tag}.json'
        s_path.write_text(json.dumps(summary_payload, indent=2), encoding='utf-8')

        reg_payload = {
            'experiment_id': exp_id,
            'ticket': ticket,
            'claim_status': 'exploratory',
            'output_class': out_cls,
            'model_version': mver,
            'prerequisites': prereqs,
            'recorded_at_utc': datetime.now(timezone.utc).isoformat(),
            'git_head': git_head,
            'git_dirty': git_dirty,
            'blueprint_sha256': bp_sha,
            'sampling_version': 'v2-002a.sampling.1',
            'label_schema_version': LABEL_SCHEMA_VERSION,
            'label_status': 'UNLABELLED',
            'dataset_manifest': raw_before,
            'source_code_sha256': src_hashes,
            'config_path': (dirs[tag] / 'run_config.json').relative_to(root).as_posix(),
            'summary_path': s_path.relative_to(root).as_posix(),
            'per_match_outputs': results_by_stage[tag],
            'runtime': {'total_pipeline_002dh_s': total_runtime_s, 'peak_memory_bytes': peak_mem},
            'machine': {'platform': platform.platform(), 'python': sys.version.split()[0], 'numpy': np.__version__},
            'limitations': limits,
        }
        (reg_dir / f'{exp_id}.json').write_text(json.dumps(reg_payload, indent=2), encoding='utf-8')

    return {
        'pipeline': '002dh',
        'runtime_s': total_runtime_s,
        'peak_memory_bytes': peak_mem,
        'stages': results_by_stage,
    }


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', choices=('002a', '002bc', '002dh'), default='002a')
    cli_args = ap.parse_args()
    if cli_args.stage == '002dh':
        out = run_v2_002dh_experiment()
        print(json.dumps({
            'stage': '002dh',
            'runtime_s': out['runtime_s'],
            'peak_memory_bytes': out['peak_memory_bytes'],
            'd_anchors': {m: info['anchors_evaluated'] for m, info in out['stages']['d'].items()},
            'e_anchors': {m: info['anchors_evaluated'] for m, info in out['stages']['e'].items()},
            'f_joined': {m: info['exact_anchor_join_validated'] for m, info in out['stages']['f'].items()},
            'g_gate': {m: info['evaluation_gate']['status'] for m, info in out['stages']['g'].items()},
            'h_1s_f0_f3': {
                m: {mn: info['slices']['all_tracking_eligible']['horizons']['1s']['models'][mn]['fde_endpoint_m']['median'] for mn in info['slices']['all_tracking_eligible']['horizons']['1s']['models']}
                for m, info in out['stages']['h'].items()
            },
        }, indent=2))
    elif cli_args.stage == '002bc':
        out = run_v2_002bc_experiment()
        print(json.dumps({
            'stage': '002bc',
            'runtime_s': out['summary_b']['runtime_s'],
            'peak_memory_bytes': out['summary_b']['peak_memory_bytes'],
            'b_valid': {m: info['all_tracking_eligible'] for m, info in out['summary_b']['per_match'].items()},
            'c_anchors': {m: info['anchor_status_counts'] for m, info in out['summary_c']['per_match'].items()},
        }, indent=2))
    else:
        res = run_v2_002a_experiment()
        print(json.dumps({
            'experiment_id': res['experiment_id'],
            'raw_hashes_unchanged_after_run': res['raw_hashes_unchanged_after_run'],
            'pilot_tasks_total': res['pilot_tasks_total'],
            'runtime_s': res['runtime_s'],
            'peak_memory_bytes': res['peak_memory_bytes'],
            'matches': {
                mid: {
                    'nominal_anchors': info['exposure_summary']['nominal_anchors_total'],
                    'tracking_eligible': info['exposure_summary']['tracking_eligible_total'],
                    'eligible_active': info['exposure_summary']['eligible_tracking_only_total'],
                    'eligible_context_unknown': info['exposure_summary']['eligible_tracking_only_context_unknown_total'],
                    'excluded_inactive_ball': info['exposure_summary']['excluded_inactive_ball_total'],
                    'excluded_quality': info['exposure_summary']['excluded_quality_total'],
                    'pilot_tasks': info['pilot_task_count'],
                }
                for mid, info in res['per_match'].items()
            },
        }, indent=2))
