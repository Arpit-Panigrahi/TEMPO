"""P7 outcome side and module contract: censoring, strict bounds, dev-mode guard, freeze, evaluation, report."""
from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from experiments.core import evaluation as Ev
from experiments.core.batch import registration as Rg
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, REPO_ROOT
from experiments.core.guards import devmode as Dm
from experiments.core.guards import freeze as Fz
from experiments.core.tracking import with_arrays
from experiments.p6_breakdowns.tests import synth6

from .. import evaluate as V
from .. import features as F
from .. import outcomes as Out
from .. import paths as Pa
from .. import report as Rp
from ..module import P7Module, describe

D = F.design()


@pytest.fixture(scope='module')
def g1():
    """Synthetic match relabelled as the development match (dev access allows it)."""
    trk = with_arrays(synth6.match(), match_id=DEV_MATCH)
    st = synth6.status(trk)
    p = F.prepare(trk, st, D, 99, 400)
    return trk, p, {m.idx: m for m in p['eligible']}


def first_defending_row(trk, states, m):
    team = np.asarray(trk.player_team)
    rows = np.arange(m.idx + 1, len(trk.t))
    s = states[rows]
    hit = rows[(s >= 0) & (team[np.clip(s, 0, None)] == m.defending)]
    return int(hit[0])


def labels(trk, p, ms):
    return Out.label(trk, ms, p['in_play'], p['states'], Dm.dev_access('p7-test'))


def test_loss_labels_and_after_times(g1):
    trk, p, ms = g1
    lab, info = labels(trk, p, [ms[350], ms[600], ms[650], ms[700]])
    r = first_defending_row(trk, p['states'], ms[700])               # away:3 committed after the tackle
    assert 700 < r < 725
    assert lab[ms[350].key()]['loss_5s'] == 0 and lab[ms[350].key()]['loss_3s'] == 0
    assert lab[ms[600].key()]['loss_5s'] == 1 and lab[ms[600].key()]['loss_3s'] == 0
    assert lab[ms[650].key()]['loss_5s'] == 1 and lab[ms[650].key()]['loss_3s'] == 1
    assert lab[ms[700].key()]['loss_5s_after_s'] == pytest.approx(trk.t[r] - trk.t[700])
    assert info['accounting']['loss_5s'] == {'positive': 3, 'negative': 1}


def test_strict_window_bounds(g1):
    """A defending holder exactly at tau + h counts; just after tau + h it does not (25 Hz rows)."""
    trk, p, ms = g1
    r = first_defending_row(trk, p['states'], ms[700])
    def at(row):
        return replace(ms[700], idx=row, t=float(trk.t[row]))
    for h, name in ((3.0, 'loss_3s'), (5.0, 'loss_5s')):
        k = int(round(h * 25))
        lab, _ = labels(trk, p, [at(r - k), at(r - k - 1)])
        assert lab[at(r - k).key()][name] == 1          # window (t, t + h] ends exactly at the holder row
        assert lab[at(r - k - 1).key()][name] == 0      # the holder row is 1 row after t + h


def test_attacking_team_holders_are_not_a_loss(g1):
    trk, p, ms = g1
    lab, _ = labels(trk, p, [ms[100], ms[250]])                      # home:0 then home:1 hold: own team only
    assert lab[ms[100].key()]['loss_5s'] == 0 and lab[ms[250].key()]['loss_5s'] == 0


def test_period_end_censoring_whatever_happened(g1):
    """home:2 wins the ball at ~38 s; the period ends at 39.96 s. 36 s: 3 s labelled 1, 5 s censored."""
    trk, p, ms = g1
    xy = trk.xy.copy()
    ball = xy[940:, 2] + np.array([0.3, 0.0], dtype=np.float32)
    xy[940:, -1] = ball
    t2 = with_arrays(trk, xy=xy)
    q = F.prepare(t2, synth6.status(t2), D, 99, 400)
    m = {x.idx: x for x in q['eligible']}[900]
    assert m.team == 'away'
    lab, info = Out.label(t2, [m], q['in_play'], q['states'], Dm.dev_access('p7-test'))
    assert lab[m.key()]['loss_3s'] == 1
    assert lab[m.key()]['loss_5s'] is None and lab[m.key()]['loss_5s_reason'] == 'period_end'
    assert info['accounting']['loss_5s'] == {'excluded:period_end': 1}
    late, _ = labels(trk, p, [ms[975]])
    assert late[ms[975].key()]['loss_3s'] is None and late[ms[975].key()]['loss_5s'] is None


def test_outcomes_refused_on_evaluation_matches_in_dev_mode(g1):
    trk, p, ms = g1
    for mid in (EVAL_MATCHES[0], EVAL_MATCHES[-1]):
        t = with_arrays(trk, match_id=mid)
        with pytest.raises(Dm.OutcomeAccessError):
            Out.label(t, [ms[350]], p['in_play'], p['states'], Dm.dev_access('p7-test'))
    with pytest.raises(Dm.OutcomeAccessError):
        Out.label(trk, [ms[350]], p['in_play'], p['states'], None)
    with pytest.raises(Dm.OutcomeAccessError):
        Out.label(trk, [ms[350]], p['in_play'], p['states'], Dm.OutcomeAccess('registered', 'p7_pressing', token='forged'))


def test_module_evaluate_refuses_evaluation_matches_with_dev_access():
    mod = P7Module(sample=8)
    with pytest.raises(Dm.OutcomeAccessError):
        mod.evaluate({EVAL_MATCHES[0]: {'rows': [], 'labels': {}, 'prep': {}, 'info': {}}}, Dm.dev_access('p7-test'))


def test_evaluation_refuses_the_development_match():
    t = {'match_id': np.array([DEV_MATCH] * 4), 'loss_5s': np.array([0., 1., 0., 1.])}
    with pytest.raises(Ev.DevMatchInEvaluation):
        Ev.labelled(t, 'loss_5s', [DEV_MATCH])


def test_freeze_paths_cover_plan_configs_and_code():
    rel = [p.relative_to(REPO_ROOT).as_posix() for p in P7Module.freeze_paths]
    assert rel == ['results/p7_plan.md', 'results/p7_frozen_config.json', 'results/p6_frozen_config.json',
                   'results/p3b_frozen_config.json', 'experiments/modules/p7_pressing/plan.md',
                   'experiments/modules/p7_pressing/config.json']
    assert P7Module.code_dir == Pa.MODULE_DIR


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)


def test_freeze_check_refuses_changed_plan_config_or_code(tmp_path):
    """The module's freeze layout copied into a scratch repo: committed passes; any change is refused."""
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'config', 'user.email', 't@t')
    _git(tmp_path, 'config', 'user.name', 't')
    files = [p.relative_to(REPO_ROOT) for p in P7Module.freeze_paths]
    code = Pa.MODULE_DIR.relative_to(REPO_ROOT)
    for rel in files + [code / 'features.py', code / 'module.py']:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / rel, tmp_path / rel)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'freeze')
    paths = tuple((tmp_path / r).resolve() for r in files)
    code_dir = (tmp_path / code).resolve()
    mod = SimpleNamespace(name='p7_pressing', freeze_paths=paths, repo=tmp_path, code_dir=code_dir)
    ok = Fz.check_module(paths, code_dir, tmp_path)
    assert set(ok) == {r.as_posix() for r in files} | {f'<code> {code.as_posix()}'}
    from experiments.core.tests.regfix import injected
    reg = injected('p7_pressing', tmp_path, paths, code_dir, EVAL_MATCHES, ok)   # stands in for this process's preflight
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(mod, EVAL_MATCHES)                     # no preflight registration: refused
    acc = Dm._registered_access(mod, EVAL_MATCHES, reg)              # runner-only issuance after preflight
    assert acc.allows(EVAL_MATCHES[0]) and not acc.allows(DEV_MATCH)
    for victim in (files[0], files[1], files[2], code / 'features.py'):
        target = tmp_path / victim
        orig = target.read_bytes()
        target.write_bytes(orig + b'\nchanged\n')
        with pytest.raises(Fz.NotFrozen):
            Dm._registered_access(mod, EVAL_MATCHES, reg)
        target.write_bytes(orig)
    (tmp_path / code / 'sneaky.py').write_text('x = 1\n', encoding='utf-8')
    with pytest.raises(Fz.NotFrozen):
        Dm._registered_access(mod, EVAL_MATCHES, reg)


def test_registration_manifest_and_unapproved_params_refused_before_import():
    import json
    import sys
    reg = json.loads((Pa.MODULE_DIR / 'registration.json').read_text(encoding='utf-8'))
    assert reg['freeze'] == [p.relative_to(REPO_ROOT).as_posix() for p in P7Module.freeze_paths]
    assert reg['approved_params'] == {} and sorted(reg['matches']) == sorted(EVAL_MATCHES)
    sys.modules.pop('experiments.modules.p7_pressing.evaluate', None)
    with pytest.raises(Rg.RegistrationError, match='not the approved params'):
        Rg.preflight('experiments.modules.p7_pressing', {'sample': 100}, EVAL_MATCHES)   # the smoke size is never a registered run
    closure = {p.relative_to(REPO_ROOT).as_posix() for p in Rg.import_closure(Pa.MODULE_DIR, REPO_ROOT)}
    assert 'experiments/core/outcomes/labels.py' in closure and 'experiments/core/features/rton.py' in closure


def test_decision_wording_and_model_nesting():
    assert V.SUPPORTED.endswith('add value under this design')
    assert V.decision({'lo': -0.01, 'hi': -1e-9}) == "the ball-holder's option features add value under this design"
    assert V.decision({'lo': -0.01, 'hi': 0.0}) == 'an increment was not established'
    m = V.MODELS
    assert m['BP'] == m['B'] + F.P_FEATURES and m['BPR'] == m['BP'] + F.R_FEATURES
    assert set(m['BP']) < set(m['BPRs']) < set(m['BPR'])
    assert set(m['BPR']) - set(m['BPRs']) == set(F.R_DELTA) and {'r_avail_1s', 'r_avail_2s'} <= set(F.R_DELTA)
    assert V.PRIMARY == ('BPR', 'BP') and V.PRIMARY_OUTCOME == 'loss_5s'
    assert not set(F.DESCRIPTIVE) & set(V.ALL_FEATURES)


def fake_rows(seed=0, n=60):
    rng = np.random.default_rng(seed)
    rows = []
    for mid in EVAL_MATCHES:
        for i in range(n):
            r = {'match_id': mid, 'key': f'{mid}|{i}'}
            r.update({f: float(rng.normal()) for f in V.ALL_FEATURES + F.DESCRIPTIVE})
            r['r_avail_1s'] = float(rng.random() < 0.7)
            r['r_avail_2s'] = float(rng.random() < 0.6)
            r['n_safe_d1s'] = float(rng.integers(-3, 4))
            r['loss_5s'] = int(rng.random() < 0.3)
            r['loss_3s'] = None if i == 0 else int(rng.random() < 0.2)
            rows.append(r)
    return rows


def test_evaluate_on_a_synthetic_nine_match_table():
    rows = fake_rows()
    t = V.table(rows, ('loss_5s', 'loss_3s'))
    res = {y: V.evaluate(t, y, list(EVAL_MATCHES), IDSSE_MATCHES, METRICA_MATCHES) for y in ('loss_5s', 'loss_3s')}
    prim = res['loss_5s']['BPR_vs_BP']
    assert prim['decision'] in (V.SUPPORTED, V.NOT_ESTABLISHED)
    assert res['loss_3s']['BPR_vs_BP']['decision'].startswith(V.DESCRIPTIVE_PREFIX)
    assert res['loss_5s']['BP_vs_B']['decision'].startswith(V.DESCRIPTIVE_PREFIX)
    assert res['loss_3s']['n'] == 9 * 59 and res['loss_5s']['n'] == 9 * 60
    assert len(prim['per_match']) == 9
    again = V.evaluate(t, 'loss_5s', list(EVAL_MATCHES), IDSSE_MATCHES, METRICA_MATCHES)['BPR_vs_BP']['ci']
    assert again == prim['ci']                                       # fixed bootstrap seed
    payload = {'matches': list(EVAL_MATCHES), 'results': res,
               'descriptive': {mid: {'counts': {'grid': 1, 'eligible': 1, 'eligible_p6_population': 1,
                                                'eligible_extra': 0, 'sampled': 1, 'analysed': 1,
                                                'p6_sampled_in_sample': 1, 'p6_sampled': 1},
                                     'r_avail_1s': .5, 'r_avail_2s': .5, 'holder_changed_1s': .1,
                                     'holder_changed_2s': .2} for mid in EVAL_MATCHES}}
    text = Rp.text(payload)
    assert f"Registered decision (BPR − BP, `loss_5s`): {prim['decision']}." in text
    assert text.count('descriptive (not a decision)') >= 5


def test_report_only_for_a_registered_nine_match_run(tmp_path, monkeypatch):
    mod = P7Module(sample=8)
    assert mod.report({'mode': 'registered', 'registered_sample': False, 'matches': list(EVAL_MATCHES)}) is None
    assert mod.report({'mode': 'registered', 'registered_sample': True, 'matches': [EVAL_MATCHES[0]]}) is None
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path))
    path = mod.report({'mode': 'dev (Game 1 only; no model is fitted)', 'matches': [DEV_MATCH]})
    assert Path(path).parent == tmp_path / 'modules' / 'p7_pressing'


def test_describe_counts_availability_and_base_rates():
    rows = [{'match_id': DEV_MATCH, 'key': f'k{i}', 'r_avail_1s': float(i % 2), 'r_avail_2s': 1.0,
             'holder_changed_1s': 0.0, 'holder_changed_2s': float(i == 0), 'loss_5s': [1, 0, 0, None][i],
             'loss_3s': [0, 0, 0, None][i]} for i in range(4)]
    data = {DEV_MATCH: {'prep': {'counts': {'analysed': 4}, 'tasks': [('k0', 't', 5, 'a'), ('k1', 'm1', 5, 'a')]},
                        'info': {'accounting': {}}}}
    d = describe(data, rows, ('loss_5s', 'loss_3s'))[DEV_MATCH]
    assert d['rows'] == 4 and d['option_tasks'] == 2 and d['option_sets_unique'] == 1
    assert d['r_avail_1s'] == 0.5 and d['holder_changed_2s'] == 0.25
    assert d['loss_5s'] == {'n': 3, 'positives': 1, 'rate': 1 / 3, 'censored': 1}


def _registered(rows):
    from ..module import registered_results
    t = V.table(rows, ('loss_5s', 'loss_3s'))
    return registered_results(t, list(EVAL_MATCHES), persist=False)


def test_sparse_both_lags_subset_fails_soft_and_keeps_the_primary():
    """Only negatives have both lags available: the descriptive refit is not estimable, the primary stands."""
    rows = fake_rows(seed=3)
    for r in rows:
        both = r['loss_5s'] == 0 and r['key'].endswith(('|1', '|2', '|3'))
        r['r_avail_1s'] = r['r_avail_2s'] = 1.0 if both else 0.0
    res = _registered(rows)
    prim = res['loss_5s']['BPR_vs_BP']
    assert prim['estimable'] is True and prim['decision'] in (V.SUPPORTED, V.NOT_ESTABLISHED)
    sub = res['loss_5s']['both_lags_available']
    assert sub['estimable'] is False and sub['decision'].startswith('not estimable (')
    assert 'single outcome class' in sub['reason'] or 'match(es)' in sub['reason']
    assert res['loss_5s']['BP_vs_B']['estimable'] is True
    empty = [{**r, 'r_avail_1s': 0.0, 'r_avail_2s': 0.0} for r in rows]
    assert _registered(empty)['loss_5s']['both_lags_available']['estimable'] is False
    text = Rp.text({'matches': list(EVAL_MATCHES), 'results': res, 'descriptive': {}})
    assert 'not estimable (' in text and f"`loss_5s`): {prim['decision']}." in text


def test_primary_not_estimable_without_every_registered_match_or_with_a_one_class_fold():
    rows = [r for r in fake_rows(seed=4) if r['match_id'] != EVAL_MATCHES[3]]
    res = _registered(rows)
    prim = res['loss_5s']['BPR_vs_BP']
    assert prim['estimable'] is False and EVAL_MATCHES[3] in prim['reason']
    assert prim['decision'].startswith('not estimable (') and prim['decision'] not in (V.SUPPORTED, V.NOT_ESTABLISHED)
    assert res['loss_5s']['BP_vs_B']['estimable'] is False                 # nothing fitted, nothing aborted
    one = fake_rows(seed=5)
    for r in one:
        r['loss_5s'] = 1 if r['match_id'] == EVAL_MATCHES[0] and r['key'].endswith('|0') else 0
    assert 'single outcome class' in _registered(one)['loss_5s']['BPR_vs_BP']['reason']
    text = Rp.text({'matches': list(EVAL_MATCHES), 'results': res,
                    'descriptive': {EVAL_MATCHES[0]: {'counts': {}, 'r_avail_1s': None}}})
    assert 'Registered decision (BPR − BP, `loss_5s`): not estimable (' in text and '| – |' in text


def test_descriptive_fit_failure_cannot_block_the_persisted_primary(tmp_path, monkeypatch):
    """B / BPRs fits raise: they run only after primary.json exists, and the primary and decision survive."""
    import json
    from ..module import registered_results
    monkeypatch.setenv('TEMPO_CORE_CACHE_DIR', str(tmp_path))
    primary_file = tmp_path / 'modules' / 'p7_pressing' / 'primary.json'
    real, seen = Ev.lomo_predict, []

    def lomo(t, features, y, matches):
        if tuple(features) in (tuple(V.MODELS['B']), tuple(V.MODELS['BPRs'])):
            seen.append((y, primary_file.exists()))
            raise RuntimeError('injected descriptive failure')
        return real(t, features, y, matches)

    monkeypatch.setattr(Ev, 'lomo_predict', lomo)
    res = registered_results(V.table(fake_rows(seed=6), ('loss_5s', 'loss_3s')), list(EVAL_MATCHES))
    assert seen and all(existed for _, existed in seen)               # never before the primary is on disk
    saved = json.loads(primary_file.read_text(encoding='utf-8'))
    prim = res['loss_5s']['BPR_vs_BP']
    assert prim['estimable'] is True and saved['decision'] == prim['decision'] in (V.SUPPORTED, V.NOT_ESTABLISHED)
    assert not list(primary_file.parent.glob('*.tmp'))
    for k in ('BP_vs_B', 'BPR_vs_BPRs'):
        assert res['loss_5s'][k]['estimable'] is False and 'injected descriptive failure' in res['loss_5s'][k]['reason']
    assert res['loss_5s']['scores']['B']['estimable'] is False and res['loss_5s']['scores']['BPR']['estimable'] is True
    assert res['loss_5s']['idsse_only']['estimable'] is True
    monkeypatch.setattr(V, 'secondary', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('all extras fail')))
    res = registered_results(V.table(fake_rows(seed=6), ('loss_5s', 'loss_3s')), list(EVAL_MATCHES))
    assert res['loss_5s']['BPR_vs_BP']['decision'] == prim['decision']
    assert json.loads(primary_file.read_text(encoding='utf-8'))['decision'] == prim['decision']


def test_provider_contrast_uses_held_out_rows_not_subset_class_support():
    """A Metrica match with no losses still has valid held-out predictions: the Metrica contrast stands."""
    rows = fake_rows(seed=7)
    for r in rows:
        if r['match_id'] == METRICA_MATCHES[0]:
            r['loss_5s'] = 0
    res = _registered(rows)['loss_5s']
    assert res['BPR_vs_BP']['estimable'] is True
    met = res['metrica_only']
    assert met['estimable'] is True and met['decision'].startswith(V.DESCRIPTIVE_PREFIX)
    assert [row['match_id'] for row in met['per_match']] == list(METRICA_MATCHES)
    assert res['idsse_only']['estimable'] is True and len(res['idsse_only']['per_match']) == len(IDSSE_MATCHES)
    t = V.table(rows, ('loss_5s',))
    preds = {n: np.full(len(t['loss_5s']), 0.3) for n in V.PRIMARY}
    assert V.heldout_check(t, preds, V.PRIMARY, METRICA_MATCHES) is None
    gone = V.subset(t, t['match_id'] != METRICA_MATCHES[1])
    assert 'no held-out rows' in V.heldout_check(gone, {n: p[:len(gone['loss_5s'])] for n, p in preds.items()},
                                                 V.PRIMARY, METRICA_MATCHES)
    preds['BPR'][t['match_id'] == METRICA_MATCHES[0]] = np.nan
    assert 'finite' in V.heldout_check(t, preds, V.PRIMARY, METRICA_MATCHES)
    text = Rp.text({'matches': list(EVAL_MATCHES), 'results': {'loss_5s': res}, 'descriptive': {}})
    assert '| moments | positives | model | log-loss | Brier | AUC | ECE |' in text
