"""Core additions requested by P8: post-outcome option stage, join_at, census sampling, min_events,
and the test-only registered access. Each keeps the existing guards intact."""
import copy
import json
import os
import pickle
import subprocess
import sys

import numpy as np
import pytest

from experiments.core import evaluation as E
from experiments.core import moments as Mo
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT
from experiments.core.guards import devmode as guard
from experiments.core.guards.devmode import OutcomeAccessError
from experiments.core.outcomes import labels as L
from experiments.core.possession import PossessionConfig
from experiments.p6_breakdowns.tests import synth6

from .test_batch import calls, run, setup  # noqa: F401  (fixture)

CFG = PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
SPEC = L.OutcomeSpec(box_entry_h=10.0, regain_h=5.0, shot_h=None)


def _trk(mid=DEV_MATCH):
    return synth6.with_arrays(synth6.match(), match_id=mid)


def _prep(trk, n):
    return Mo.prepare(trk, synth6.status(trk), CFG, Mo.MomentSpec(lags_s=(1.0, 2.0)), 0, n)


# 1. post-outcome option stage ------------------------------------------------------------------
def test_post_outcome_option_stage_is_planned_computed_and_reported(setup):  # noqa: F811
    tmp_path, qpath, env, _ = setup
    r = run(tmp_path, qpath, env, '--plan-only', TOY_POST_OUTCOME='2')
    assert r.returncode == 0, r.stdout + r.stderr
    status = (tmp_path / 'batch_status.md').read_text(encoding='utf-8')
    assert 'Post-outcome option sets' in status and 'estimated 6' in status
    assert not calls(tmp_path)                                    # planning computes nothing
    r = run(tmp_path, qpath, env, TOY_POST_OUTCOME='2')
    assert r.returncode == 0, r.stdout + r.stderr
    rep = json.loads((tmp_path / 'report.json').read_text(encoding='utf-8'))
    assert all(v['post_options'] == 2 for v in rep.values())
    c = calls(tmp_path)
    assert max(c.values()) == 1                                   # each set computed exactly once
    assert 'computed 6' in (tmp_path / 'batch_status.md').read_text(encoding='utf-8')
    r2 = run(tmp_path, qpath, env, TOY_POST_OUTCOME='2')          # rerun: nothing recomputed
    assert r2.returncode == 0 and calls(tmp_path) == c


def test_post_outcome_demand_defaults_to_none():
    from experiments.core.batch.contract import ResearchModule
    assert ResearchModule.post_outcome_estimate == 0
    assert ResearchModule.post_outcome_option_demand(None, 'm', {}, {}) == []


# 2. join_at --------------------------------------------------------------------------------------
def test_join_at_is_guarded_before_any_work():
    trk = _trk(EVAL_MATCHES[0])
    with pytest.raises(OutcomeAccessError):
        L.join_at(trk, [(0, 'home')], None, None, guard.dev_access())


def test_join_at_returns_rows_and_direction_unknown():
    trk = _trk()
    p = _prep(trk, 40)
    since = {per: r for per, (r, _) in Mo.direction_evidence(trk).items()}
    m = p['sampled'][0]
    early = int(np.flatnonzero(trk.period == m.period)[0])
    starts = [(m.idx, m.team), (m.idx, Mo.other(m.team))]
    if early < since[m.period]:
        starts.append((early, 'home'))
    out, info = L.join_at(trk, starts, p['in_play'], p['states'], guard.dev_access(), SPEC)
    rec = out[f'{DEV_MATCH}|{m.idx}|{m.team}']
    lab, _ = L.join(trk, [m], p['in_play'], p['states'], guard.dev_access(), SPEC)
    for k, v in lab[m.key()].items():                             # same labels as join for the same start
        assert rec[k] == v
    if rec['regain_5s'] == 1:
        assert rec['regain_row'] > m.idx
        assert rec['regain_after_s'] == pytest.approx(float(trk.t[rec['regain_row']]) - m.t)
    else:
        assert rec['regain_row'] is None
    assert info['direction_unknown'] == (len(starts) == 3)
    with pytest.raises(ValueError):
        L.join_at(trk, [(m.idx, 'both')], p['in_play'], p['states'], guard.dev_access(), SPEC)


def test_join_at_direction_unknown_gets_no_labels():
    base = _trk()
    valid = base.valid.copy()
    valid[:5, :-1] = False                                        # no team centroids on the first rows
    trk = synth6.with_arrays(base, valid=valid)
    p = _prep(trk, 4)
    assert Mo.direction_evidence(trk)[int(trk.period[0])][0] >= 5
    out, info = L.join_at(trk, [(2, 'home')], p['in_play'], p['states'], guard.dev_access(), SPEC)
    rec = out[f'{DEV_MATCH}|2|home']
    assert rec['reason'] == 'direction_unknown' and all(rec[n] is None for n in SPEC.names())
    assert info['direction_unknown'] == 1


# 3. census ---------------------------------------------------------------------------------------
def test_census_returns_every_eligible_moment_in_stream_order():
    trk = _trk()
    p = _prep(trk, None)
    census = p['sampled']
    assert [m.idx for m in census] == sorted(m.idx for m in census)
    assert len(census) >= len(_prep(trk, 10)['sampled'])
    assert len(census) == len(p['eligible'])
    assert Mo.sample(census, 0, None) == census
    with pytest.raises(ValueError):
        Mo.sample(census, 0, -1)


# 4. min_events -----------------------------------------------------------------------------------
def test_min_events_verdict():
    assert E.min_events([1, 0, 1, 0, None], 2) is None
    v = E.min_events([1, 0, 0, 0, None], 2, 'regain_5s')
    assert v['verdict'] == E.UNDERPOWERED and v['decision'] == E.NOT_ESTABLISHED
    assert (v['n'], v['n_positive'], v['n_negative'], v['minimum']) == (4, 1, 3, 2)
    assert 'regain_5s' in v['reason']
    with pytest.raises(ValueError):
        E.min_events([1, 0], 0)


# 5. test-only registered access ------------------------------------------------------------------
def test_registered_access_for_tests_requires_opt_in(monkeypatch):
    monkeypatch.delenv(guard.TEST_ACCESS_ENV, raising=False)
    with pytest.raises(OutcomeAccessError):
        guard.registered_access_for_tests('p8', [EVAL_MATCHES[0]])
    monkeypatch.setenv(guard.TEST_ACCESS_ENV, '1')
    with pytest.raises(OutcomeAccessError):
        guard.registered_access_for_tests('p8', ['not_a_match'])
    acc = guard.registered_access_for_tests('p8', [EVAL_MATCHES[0]])
    guard.require(acc, EVAL_MATCHES[0])
    guard.require(acc, DEV_MATCH)
    with pytest.raises(OutcomeAccessError):
        guard.require(acc, EVAL_MATCHES[1])
    for f in (copy.copy, copy.deepcopy, pickle.dumps):
        with pytest.raises(TypeError):
            f(acc)
    guard.revoke(acc)
    with pytest.raises(OutcomeAccessError):
        guard.require(acc, EVAL_MATCHES[0])


def test_registered_access_for_tests_refused_outside_pytest():
    code = ('import os; os.environ["TEMPO_TEST_REGISTERED_ACCESS"]="1"; os.environ["PYTEST_CURRENT_TEST"]="x";'
            'from experiments.core.guards import devmode as g\n'
            'try:\n g.registered_access_for_tests("p8", [%r])\nexcept g.OutcomeAccessError: print("refused")' % EVAL_MATCHES[0])
    r = subprocess.run([sys.executable, '-B', '-c', code], cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, PYTHONPATH=str(REPO_ROOT)))
    assert r.stdout.strip() == 'refused', r.stdout + r.stderr
