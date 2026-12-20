from .test_batch import setup, run
import json
import pytest

def test_changed_queue_refused(setup):
    root, path, env, _ = setup
    assert run(root, path, env, '--plan-only').returncode == 0
    q = json.loads(path.read_text())
    q['modules'][0]['params']['sample'] = 1
    path.write_text(json.dumps(q))
    result = run(root, path, env)
    assert result.returncode and ('FreezeChanged' in result.stderr or 'not the approved params' in result.stderr)

def test_dev_finishes_at_outcomes_with_effective_workers(setup):
    root, path, env, _ = setup
    q = json.loads(path.read_text())
    q.update(mode='dev', matches='development')
    path.write_text(json.dumps(q))
    result = run(root, path, env, '--workers', '2')
    assert result.returncode == 0, result.stderr
    assert '2 workers' in (root/'batch_status.md').read_text()
    assert not (root/'report.json').exists()
    stages = json.loads((root/'state/state.json').read_text())['modules']['toy']['stages']
    assert stages['outcomes']['metrica_game_1'] and 'evaluate' not in stages

def test_contention_never_requests_power(setup, monkeypatch):
    from experiments.core.batch import power
    from experiments.core.batch.queue import load
    from experiments.core.batch.runner import Runner
    from experiments.core.lock import exclusive, LockBusy
    root, path, _, _ = setup
    runner = Runner(load(path), root/'state')
    monkeypatch.setattr(power, 'keep_awake', lambda: pytest.fail('requested power before lock'))
    with exclusive(root/'state/runner.lock', 'other'), pytest.raises(LockBusy):
        runner.run()

def test_artifacts_bind_to_run_manifest(tmp_path):
    from experiments.core.batch.state import State
    state = State(tmp_path)
    state.module('toy')['manifest_hash'] = 'one'
    state.put('toy', 'features', ['row'])
    state.module('toy')['manifest_hash'] = 'two'
    with pytest.raises(ValueError, match='stale artifact'):
        state.get('toy', 'features')


def test_heartbeat_refresh_and_stale_pid(tmp_path, monkeypatch):
    from experiments.core.batch import heartbeat
    import os
    import time
    path = tmp_path / 'status.md'
    monitor = heartbeat.Heartbeat(path)
    monkeypatch.setattr(heartbeat, 'INTERVAL', 0.02)
    with monitor.active():
        monitor.write(f'**State:** running (runner pid {os.getpid()})')
        first = path.stat().st_mtime_ns
        deadline = time.monotonic() + 3
        while path.stat().st_mtime_ns == first and time.monotonic() < deadline:
            time.sleep(0.01)
        assert path.stat().st_mtime_ns > first
    monkeypatch.setattr(heartbeat, 'pid_alive', lambda pid: False)
    assert '**State:** stale' in heartbeat.inspect(path)


def test_data_change_alters_identity(setup, monkeypatch):
    from experiments.core.batch.contract import load_module
    from experiments.core.batch.identity import run_identity
    from experiments.core.batch.queue import load
    _, path, _, repo = setup
    monkeypatch.syspath_prepend(str(repo))
    queue = load(path)
    entry = queue.modules[0]
    module = load_module(entry.module, entry.params)
    before = run_identity(queue, module, {})
    monkeypatch.setattr(module, 'input_checksums', lambda mid: 'changed')
    assert run_identity(queue, module, {}) != before
