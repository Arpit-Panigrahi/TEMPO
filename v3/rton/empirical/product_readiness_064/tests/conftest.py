"""Isolation for the 064 tests: no real settings file, fixture-only admin key, fresh rate limiter.

Synthetic matches reuse real match ids so the committed risk model applies, but every
position, label and outcome is invented here.
"""
import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[5]
for _p in (ROOT, ROOT / 'src'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

_TMP = tempfile.TemporaryDirectory(prefix='tempo_064_tests_')
os.environ['TEMPO_ENV_FILE'] = str(Path(_TMP.name) / 'absent-settings')
os.environ.setdefault('TEMPO_ADMIN_KEY', 'synthetic-test-only')
for _k in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
    os.environ.pop(_k, None)

EVAL = 'metrica_game_2'       # evaluation match: scored by its held-out fold
DEV = 'metrica_game_1'        # calibration match: scored by the 9-match model
EMPTY = 'DFL-MAT-J03WMX'      # built, but no analysed moments
UNBUILT = 'metrica_game_3'    # known to the store, nothing built
FPS = 25.0
PLAYERS = [('home', '9'), ('home', '7'), ('home', '4'), ('away', '1'), ('away', '5')]
DIRECTIONS = {'1': {'home': 'left_to_right', 'away': 'right_to_left'},
              '2': {'home': 'right_to_left', 'away': 'left_to_right'}}


def features(seed):
    rng = np.random.default_rng(seed)
    return {'carrier_goal_dist_m': float(rng.uniform(10, 80)), 'carrier_x_att_m': float(rng.uniform(20, 95)),
            'carrier_speed_mps': float(rng.uniform(0, 6)), 'opp_within_5m': float(rng.integers(0, 3)),
            'opp_within_10m': float(rng.integers(0, 5)), 'pc_max': float(rng.uniform(0.5, 1)),
            'pc_n_above_half': float(rng.integers(1, 10)), 'pc_fwd_max': float(rng.uniform(0, 1)),
            'n_robust': 1.0, 'n_fragile': 1.0, 'n_closed': 0.0, 'n_robust_fwd': 1.0}


def write_tracking(directory: Path, match_id: str, seconds_per_period=(50.0, 45.0)):
    n1, n2 = int(seconds_per_period[0] * FPS), int(seconds_per_period[1] * FPS)
    t = np.concatenate([np.arange(n1) / FPS, 3000.0 + np.arange(n2) / FPS])
    period = np.array([1] * n1 + [2] * n2, dtype=np.int16)
    n, cols = len(t), len(PLAYERS) + 1
    xy = np.zeros((n, cols, 2), dtype=np.float32)
    for c in range(cols):
        xy[:, c, 0] = 10 + 8 * c + 0.1 * np.arange(n) % 50
        xy[:, c, 1] = 5 + 9 * c
    valid = np.ones((n, cols), dtype=bool)
    valid[: int(2 * FPS), 4] = False          # player 4 untracked for the first 2 s
    np.savez_compressed(directory / f'{match_id}_tracking.npz', xy=xy, valid=valid, vel=np.zeros_like(xy),
                        vel_valid=valid, t=t, period=period,
                        player_ids=np.array([f'p:{match_id}:{tm}:{i}' for i, (tm, _) in enumerate(PLAYERS)]),
                        player_team=np.array([tm for tm, _ in PLAYERS]), pitch=np.array([105.0, 68.0]))
    return n1, n2


def moment(n, period, idx, clock, carrier, team, labels, after, seed):
    return {'n': n, 'key': f'k{n}', 'event_id': f'e{n}', 'period': period, 'tstar_idx': idx,
            'release_idx': idx + 5, 'clock_s': clock, 'carrier': carrier, 'team': team,
            'direction': DIRECTIONS[str(period)][team], 'features': features(seed), 'labels': labels,
            'after': after}


def write_moments(directory: Path, match_id: str, role: str, moments, n1, n2):
    data = {'version': 1, 'match_id': match_id, 'label': f'Synthetic {match_id}', 'provider': 'metrica',
            'role': role, 'pitch': [105.0, 68.0], 'fps': FPS,
            'periods': [{'period': 1, 'start_idx': 0, 'end_idx': n1 - 1, 't0': 0.0, 'duration_s': (n1 - 1) / FPS},
                        {'period': 2, 'start_idx': n1, 'end_idx': n1 + n2 - 1, 't0': 3000.0,
                         'duration_s': (n2 - 1) / FPS}],
            'directions': DIRECTIONS, 'teams': {'home': 'Reds', 'away': 'Blues'},
            'players': [{'team': tm, 'shirt': s, 'name': ''} for tm, s in PLAYERS], 'moments': moments}
    (directory / f'{match_id}_moments.json').write_text(json.dumps(data), encoding='utf-8')


AFTER_COMPLETE = {'receiver': 1, 'outcome': 'complete', 'end_xy': [30.0, 20.0], 'turnover_3s': 0,
                  'turnover_reason': 'no_loss_within_horizon', 'loss_after_tstar_s': 9.5}
AFTER_LOST = {'receiver': None, 'outcome': 'incomplete', 'end_xy': [70.0, 40.0], 'turnover_3s': 1,
              'turnover_reason': 'loss_within_horizon', 'loss_after_tstar_s': 1.2}


@pytest.fixture()
def data_dirs(tmp_path):
    tracking, moments = tmp_path / 'p3', tmp_path / 'p4'
    tracking.mkdir()
    moments.mkdir()
    n1, n2 = write_tracking(tracking, EVAL)
    write_moments(moments, EVAL, 'evaluation', [
        moment(0, 1, 100, 4.0, 0, 'home', {'1': 'robust', '2': 'fragile'}, AFTER_COMPLETE, 1),
        moment(1, 1, 30, 1.2, 3, 'away', {'4': 'closed'}, AFTER_LOST, 2),
        moment(2, 2, n1 + 250, 10.0, 0, 'home', {'1': 'closed', '2': None}, AFTER_COMPLETE, 3),
        moment(3, 2, n1 + 500, 20.0, 3, 'away', {'4': 'robust'}, AFTER_LOST, 4),
    ], n1, n2)
    n1, n2 = write_tracking(tracking, DEV)
    write_moments(moments, DEV, 'development',
                  [moment(0, 1, 300, 12.0, 0, 'home', {'1': 'robust'}, AFTER_COMPLETE, 5)], n1, n2)
    n1, n2 = write_tracking(tracking, EMPTY)
    write_moments(moments, EMPTY, 'evaluation', [], n1, n2)
    return tracking, moments


@pytest.fixture()
def store(data_dirs):
    from v3.rton.empirical.product_readiness_064.risk import RiskModel
    from v3.rton.empirical.product_readiness_064.store import MatchStore
    tracking, moments = data_dirs
    return MatchStore(moments, tracking, RiskModel.load(), matches=(DEV, EVAL, UNBUILT, EMPTY))


@pytest.fixture()
def client(store):
    from fastapi.testclient import TestClient
    from tempo.security import rate_limiter
    from v3.rton.empirical.product_readiness_064.workstation import create_app
    rate_limiter._history.clear()
    with TestClient(create_app(store)) as c:
        yield c
    rate_limiter._history.clear()
