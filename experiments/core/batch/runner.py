"""The queued batch runner: registered modules one after another on the evaluation matches.

Order: runner lock -> keep-awake -> registered preflight (freeze, approved params, import closure;
before any module code is imported) -> import modules -> prepare every module
on every match (outcome-blind) -> demand plan over all modules -> for each module in queue order:
its option sets (only keys not already in the shared cache; one RTON-heavy stage at a time, under
the machine-wide ``rton.lock``) -> features (a read-only view of exactly its planned keys) -> then,
only after **every** module's features: for each module, outcomes -> outcome-input check ->
post-outcome option sets (separate ``options_post`` namespace) -> evaluate (+ explore) -> report.

Resumable: each completed unit (module x stage x match) is recorded in ``state.json`` and its output
pickled; option sets are appended to the shared cache per chunk. Rerunning the same command after a
kill or a sleep continues from the last completed unit. A module whose frozen files changed since
the run started is refused (``--restart-module NAME`` clears that module's progress).
"""
from __future__ import annotations

from collections import deque
import os
from pathlib import Path
import time
import traceback
from typing import Dict, List, Optional

from ..config import RESULTS_DIR, core_dir, eval_index
from ..guards import devmode, fsdeny
from ..lock import exclusive
from ..options.cache import OptionCache, ScopedOptions
from ..options.demand import plan as make_plan
from . import power, status
from .contract import ResearchModule, load_module
from .registration import RegistrationError, preflight
from .heartbeat import Heartbeat
from .identity import run_identity
from .queue import Queue
from .state import State

STATUS_EVERY_S = 10.0
STOP_STAGES = ('prepare', 'options', 'features')


class FreezeChanged(RuntimeError):
    pass


class _AnyCache:
    def __init__(self, caches: Dict[str, OptionCache]):
        self.caches = caches

    def has(self, k) -> bool:
        c = self.caches.get(k.config_hash)
        return c is not None and c.has(k)


SUSPENDED_S = 600.0     # a single option set never takes this long: longer timings include a sleep


def status_filename(name: str, state_dir: Path, default_state: Path) -> str:
    """``batch_status.md`` (or ``batch_status.<queue>.md``) only for the canonical state root: the default
    one under the default data root (no ``TEMPO_DATA_DIR`` / ``TEMPO_CORE_CACHE_DIR`` override). Any other
    state root, including the default of another cache root, adds a digest of the resolved state root, so
    two runs never share a status file."""
    import hashlib
    canonical = (Path(state_dir).resolve() == Path(default_state).resolve()
                 and not os.environ.get('TEMPO_DATA_DIR', '').strip()
                 and not os.environ.get('TEMPO_CORE_CACHE_DIR', '').strip())
    if not canonical:
        tag = hashlib.sha256(str(Path(state_dir).resolve()).encode()).hexdigest()[:8]
        return f'batch_status.{name}.{tag}.md'
    return 'batch_status.md' if name == 'overnight' else f'batch_status.{name}.md'


class Runner:
    def __init__(self, queue: Queue, state_dir: Optional[Path] = None, status_path: Optional[Path] = None,
                 workers: Optional[int] = None, lock_wait_s: float = 12 * 3600):
        self.q = queue
        self.workers = workers or queue.workers
        default_state = core_dir('batch') / queue.name
        self.state_dir = Path(state_dir or default_state)
        self.status_path = Path(status_path or RESULTS_DIR / status_filename(queue.name, self.state_dir, default_state))
        self.heartbeat = Heartbeat(self.status_path)
        self.state: State
        self.lock_wait_s = lock_wait_s
        self.tail: deque = deque(maxlen=40)
        self.current: Dict[str, object] = {'pid': os.getpid(), 'workers': self.workers}
        self.plan: Optional[dict] = None
        self.opt = {'done': 0, 's_per_set': None, 'remaining': 0}
        self.started = time.strftime('%Y-%m-%d %H:%M:%S')
        self._last_status = 0.0
        self.modules: List[ResearchModule] = []
        self.caches: Dict[str, OptionCache] = {}
        self.post_caches: Dict[str, OptionCache] = {}
        self.access: Dict[str, devmode.OutcomeAccess] = {}
        self.registrations: Dict[str, object] = {}

    # ------------------------------------------------------------------ logging / status ---
    def log(self, msg: str, module: Optional[str] = None) -> None:
        line = f'{time.strftime("%Y-%m-%d %H:%M:%S")} {"[" + module + "] " if module else ""}{msg}'
        print(line, flush=True)
        self.tail.append(line)
        logs = self.state_dir / 'logs'
        logs.mkdir(parents=True, exist_ok=True)
        for name in ('batch', module):
            if name:
                with open(logs / f'{name}.log', 'a', encoding='utf-8') as fh:
                    fh.write(line + '\n')

    def _remaining_units(self) -> int:
        n = 0
        for m in self.modules:
            for st in status.PER_MATCH:
                n += len(self.q.matches) - self.state.count(m.name, st)
            n += sum(not self.state.done(m.name, st) for st in ('evaluate', 'report'))
        return n

    def write_status(self, run_state: str = 'running', force: bool = False) -> None:
        if not force and time.time() - self._last_status < STATUS_EVERY_S:
            return
        self._last_status = time.time()
        eta = status.eta_seconds(self.opt['remaining'], self.opt['s_per_set'], self._remaining_units())
        text = status.render(queue=self.q, state=self.state, module_names=[m.name for m in self.modules],
                             current=self.current, plan=self.plan, options_progress=self.opt, eta_s=eta,
                             log_tail=list(self.tail), run_state=run_state, started=self.started)
        self.heartbeat.write(text)

    def stage(self, module: str, stage: str, match: Optional[str] = None) -> None:
        self.current.update({'module': module, 'stage': stage, 'match': match or '-'})
        self.write_status(force=True)

    # ------------------------------------------------------------------ stages ---
    def _freeze(self, m: ResearchModule) -> None:
        self.stage(m.name, 'freeze')
        frozen = dict(self.registrations[m.name].frozen) if self.q.mode == 'registered' else {}
        rec = self.state.module(m.name)
        manifest = run_identity(self.q, m, frozen)
        if rec['stages'] and rec.get('manifest_hash') != manifest:
            raise FreezeChanged(f'{m.name}: frozen files changed since this run started; '
                                f'rerun with --restart-module {m.name} to start it again')
        rec['manifest_hash'] = manifest
        rec['frozen'] = frozen
        self.state.mark(m.name, 'freeze')
        m.workers = self.workers
        self.log(f'freeze ok: {len(frozen)} entries' if frozen else 'dev run: no freeze record', m.name)

    def _issue_access(self, m: ResearchModule) -> devmode.OutcomeAccess:
        """Outcome access is issued only here, when the outcome stage starts (freeze re-checked)."""
        if self.q.mode == 'registered':
            return devmode._registered_access(m, self.q.matches, self.registrations[m.name])
        return devmode.dev_access(m.name)

    def _prepare(self, m: ResearchModule) -> None:
        for mid in self.q.matches:
            if self.state.done(m.name, 'prepare', mid):
                continue
            self.stage(m.name, 'prepare', mid)
            t0 = time.time()
            prep = m.prepare(mid, eval_index(mid))
            self.state.put(m.name, 'prepare', prep, mid)
            self.state.put(m.name, 'demand', list(m.option_demand(mid, prep)), mid)
            self.state.mark(m.name, 'prepare', mid)
            self.log(f'prepare {mid}: {time.time() - t0:.1f} s', m.name)

    def _demand(self, m: ResearchModule) -> list:
        return [k for mid in self.q.matches for k in self.state.get(m.name, 'demand', mid)]

    def _plan(self) -> None:
        self._check_namespaces()
        for m in self.modules:
            if m.option_config is not None and m.option_config.hash not in self.caches:
                self.caches[m.option_config.hash] = OptionCache(m.option_config)
        demands = {m.name: self._demand(m) for m in self.modules}
        p = make_plan(demands, _AnyCache(self.caches), [m.name for m in self.modules])
        self.plan = {k: v for k, v in p.items() if k != 'schedule'}
        post = {m.name: int(m.post_outcome_estimate) for m in self.modules if m.post_outcome_estimate}
        self.plan['post_outcome'] = {'per_module': post, 'estimate': sum(post.values()),
                                     'computed': sum(int(self.state.module(n).get('post_computed', 0)) for n in post)}
        self.opt['remaining'] = p['to_compute'] + sum(post[n] for n in post if not self.state.done(n, 'post_options'))
        rates = [r['seconds'] for c in self.caches.values() for mid in self.q.matches
                 for r in c.records(mid).values() if r.get('seconds') and r['seconds'] < SUSPENDED_S]
        if rates:
            self.opt['s_per_set'] = sum(rates) / len(rates) / self.workers
        self.state.data['plan'] = self.plan
        self.state.save()
        self.log(f"demand plan: requested {p['requested']}, unique {p['unique']}, cached {p['cached']}, "
                 f"to compute {p['to_compute']}")

    def _options(self, m: ResearchModule) -> None:
        if self.state.done(m.name, 'options') or m.option_config is None:
            self.state.mark(m.name, 'options')
            return
        self.stage(m.name, 'options')
        cache = self.caches[m.option_config.hash]
        keys = self._demand(m)

        def progress(p):
            # reconcile with what is actually outstanding under the lock (another process may have
            # filled keys while this run waited for it)
            self.opt['done'] = self._done_before + p['done']
            self.opt['remaining'] = max(0, self._remaining_other + p['total'] - p['done'])
            if p['done'] >= 2:
                self.opt['s_per_set'] = p['wall_s_per_set']
            self.current['match'] = p['match_id']
            self.write_status()

        mine = ((self.plan or {}).get('per_module', {}).get(m.name, {}) or {}).get('new_to_compute', 0)
        self._done_before = self.opt['done']
        self._remaining_other = max(0, self.opt['remaining'] - mine)
        res = cache.ensure(keys, workers=self.workers, progress=progress, origin=f'batch:{self.q.name}:{m.name}',
                           lock_wait_s=self.lock_wait_s)
        self.opt['remaining'] = self._remaining_other
        self.state.mark(m.name, 'options')
        self.log(f'options: {res}', m.name)

    def _per_match(self, m: ResearchModule, stage: str) -> None:
        for mid in self.q.matches:
            if self.state.done(m.name, stage, mid):
                continue
            self.stage(m.name, stage, mid)
            t0 = time.time()
            prep = self.state.get(m.name, 'prepare', mid)
            if stage == 'features':
                cache = self.caches.get(m.option_config.hash) if m.option_config else None
                planned = self.state.get(m.name, 'demand', mid)
                view = None
                if cache is not None:
                    cache.verify_inputs(planned)        # bind the input bytes at feature entry
                    view = ScopedOptions(cache, planned)  # detached copies of exactly the planned keys
                with fsdeny.deny(self._feature_denied()):  # no path to caches, post sets or batch state
                    rows = m.features(mid, prep, view)
                self.state.put(m.name, 'features', rows, mid)
                note = f'{len(rows)} rows'
            else:
                rows = self.state.get(m.name, 'features', mid)
                labels, info = m.outcomes(mid, prep, rows, self.access[m.name])
                self.state.put(m.name, 'outcomes', {'labels': labels, 'info': info}, mid)
                note = f'{len(labels)} labelled'
            self.state.mark(m.name, stage, mid)
            self.log(f'{stage} {mid}: {note}, {time.time() - t0:.1f} s', m.name)

    def _feature_denied(self):
        return (core_dir('options'), core_dir('options_post'), self.state_dir)

    def _check_namespaces(self) -> None:
        """Option cache, post-outcome namespace and batch state must be physically distinct."""
        roots = self._feature_denied()
        for i, a in enumerate(roots):
            for b in roots[i + 1:]:
                fsdeny.check_distinct(a, b)

    def _post_cache(self, m: ResearchModule) -> OptionCache:
        """Post-outcome option sets live in their own namespace (``options_post/``): outcome-selected
        keys are never visible through the shared cache that feature stages read."""
        h = m.option_config.hash
        self._check_namespaces()
        if h not in self.post_caches:
            self.post_caches[h] = OptionCache(m.option_config, root=core_dir('options_post'))
        return self.post_caches[h]

    @staticmethod
    def _digests(info) -> list:
        """Every ``outcome_inputs`` map anywhere in an outcome info (match level, per team, nested)."""
        found = []
        if isinstance(info, dict):
            for k, v in info.items():
                if k == 'outcome_inputs' and isinstance(v, dict) and v:
                    found.append(v)
                else:
                    found += Runner._digests(v)
        elif isinstance(info, (list, tuple)):
            for v in info:
                found += Runner._digests(v)
        return found

    def _validate_outcomes(self, m: ResearchModule) -> None:
        """Completed outcome artifacts (possibly from an earlier run) must have been computed from the
        event / pass bytes that exist now; otherwise old and new labels would be mixed. Runs in the
        guarded phase before any missing outcome is filled, and again before evaluation."""
        from ..outcomes import events as Ev
        for mid in self.q.matches:
            if not self.state.done(m.name, 'outcomes', mid):
                continue
            stored = Runner._digests(self.state.get(m.name, 'outcomes', mid)['info'])
            if not stored:
                continue
            now = Ev._input_hashes(mid, self.access[m.name])
            if any(d != now for d in stored):
                raise FreezeChanged(f'{m.name} {mid}: outcome inputs changed since its outcomes were computed; '
                                    f'rerun with --restart-module {m.name}')

    def _load_post(self, m: ResearchModule, keys) -> dict:
        """{(frame, holder): options} for post-outcome keys: one verified read of each match file, then
        dictionary lookups (not one identity check and view lookup per key)."""
        cache = self._post_cache(m)
        out, by = {}, {}
        for k in keys:
            if k.config_hash != cache.hash:
                raise ValueError(f'{m.name}: post-outcome key {k} is not for {cache.hash}')
            by.setdefault((k.match_id, k.data_sha), []).append(k)
        for (mid, sha), ks in by.items():
            recs = cache.records(mid, sha)
            for k in ks:
                r = recs.get((int(k.frame), k.holder_id))
                out[(k.frame, k.holder_id)] = None if r is None else r['options']
        return out

    def _post_options(self, m: ResearchModule) -> None:
        """Optional option sets requested after the outcome join (exploratory; under the RTON lock)."""
        if self.state.done(m.name, 'post_options'):
            return
        keys = {}
        if m.option_config is not None and m.post_outcome_estimate:
            self.stage(m.name, 'post_options')
            for mid in self.q.matches:
                o = self.state.get(m.name, 'outcomes', mid)
                keys[mid] = list(m.post_outcome_option_demand(mid, self.state.get(m.name, 'prepare', mid), o['labels']))
            cache = self._post_cache(m)
            res = cache.ensure([k for ks in keys.values() for k in ks], workers=self.workers,
                               origin=f'batch:{self.q.name}:{m.name}:post', lock_wait_s=self.lock_wait_s)
            self.state.module(m.name)['post_computed'] = res['computed']
            self.opt['remaining'] = max(0, self.opt['remaining'] - int(m.post_outcome_estimate))
            if self.plan and self.plan.get('post_outcome'):
                self.plan['post_outcome']['computed'] = self.plan['post_outcome'].get('computed', 0) + res['computed']
            self.log(f'post-outcome options: {res}', m.name)
        self.state.put(m.name, 'post_options', keys)
        self.state.mark(m.name, 'post_options')

    def _evaluate_and_report(self, m: ResearchModule) -> None:
        if not self.state.done(m.name, 'evaluate'):
            self.stage(m.name, 'evaluate')
            data = {}
            for mid in self.q.matches:
                o = self.state.get(m.name, 'outcomes', mid)
                data[mid] = {'prep': self.state.get(m.name, 'prepare', mid), 'rows': self.state.get(m.name, 'features', mid),
                             'labels': o['labels'], 'info': o['info']}
            payload = m.evaluate(data, self.access[m.name])
            post = self.state.get(m.name, 'post_options') or {}
            if any(post.values()):                     # exploratory only: never mixed with feature rows
                explore = {mid: {**data[mid], 'post_options': self._load_post(m, post.get(mid, []))}
                           for mid in self.q.matches}
                payload = {**payload, 'exploratory': m.explore(explore, self.access[m.name])}
            self.state.put(m.name, 'evaluate', payload)
            self.state.mark(m.name, 'evaluate')
            self.log('evaluate done', m.name)
        if not self.state.done(m.name, 'report'):
            self.stage(m.name, 'report')
            path = m.report(self.state.get(m.name, 'evaluate'))
            self.state.module(m.name)['report_path'] = str(path) if path else None
            self.state.mark(m.name, 'report')
            self.log(f'report: {path}', m.name)

    # ------------------------------------------------------------------ main ---
    def run(self, plan_only: bool = False, stop_after: Optional[str] = None, restart_modules=()) -> int:
        """``stop_after`` in STOP_STAGES ends the run after that stage (outcome-free smoke: 'features')."""
        if stop_after not in (None,) + STOP_STAGES:
            raise ValueError(f'stop_after must be one of {STOP_STAGES}')
        with exclusive(self.state_dir / 'runner.lock', f'batch {self.q.name}'), self.heartbeat.active():
            self.state = State(self.state_dir)
            for name in restart_modules:
                self.state.reset_module(name)
            try:
                awake = power.keep_awake()
                self.log(f'start: queue {self.q.name} ({self.q.mode}), {len(self.q.modules)} modules, '
                         f'{len(self.q.matches)} matches, {self.workers} workers, keep-awake {"on" if awake else "unavailable"}')
                if self.q.mode == 'registered':
                    for e in self.q.modules:                     # before any module code is imported
                        reg = preflight(e.module, e.params, self.q.matches)
                        self.registrations[reg.name] = reg

                self.modules = [load_module(e.module, e.params) for e in self.q.modules]
                if self.q.mode == 'registered':
                    for m in self.modules:
                        if m.name not in self.registrations:
                            raise RegistrationError(f'{m.name}: not the registered package name')
                        self.registrations[m.name].verify_loaded(m)
                    if any(m.requires_ball_status for m in self.modules):
                        from ..tracking import require_provider_status
                        require_provider_status(self.q.matches)
                for m in self.modules:
                    self._freeze(m)
                for m in self.modules:
                    self._prepare(m)
                self._plan()
                if plan_only or stop_after == 'prepare':
                    self.current.update({'module': '-', 'stage': 'planned', 'match': '-'})
                    self.write_status('planned (no option set, feature or outcome computed)', force=True)
                    return 0
                for m in self.modules:                 # every feature stage ends before any outcome is joined
                    self._options(m)
                    if stop_after != 'options':
                        self._per_match(m, 'features')
                if stop_after not in ('options', 'features'):
                    for m in self.modules:
                        self.access[m.name] = self._issue_access(m)
                        try:
                            self._validate_outcomes(m)      # completed artifacts, before filling gaps
                            self._per_match(m, 'outcomes')
                            self._validate_outcomes(m)      # all of them, before anything uses them
                            self._post_options(m)
                            if self.q.mode == 'registered':
                                self._evaluate_and_report(m)
                        finally:
                            devmode.revoke(self.access.pop(m.name))
                done = f'stopped after {stop_after} (no outcome joined)' if stop_after else ('finished (dev outcomes)' if self.q.mode == 'dev' else 'finished')
                self.current.update({'module': '-', 'stage': done, 'match': '-'})
                self.log(done)
                self.write_status(done, force=True)
                return 0
            except BaseException as exc:
                self.log(f'FAILED: {type(exc).__name__}: {exc}', self.current.get('module'))
                with open(self.state_dir / 'logs' / 'batch.log', 'a', encoding='utf-8') as fh:
                    fh.write(traceback.format_exc())
                reason = 'blocked' if isinstance(exc, (FreezeChanged, PermissionError)) or type(exc).__name__ in ('LockBusy', 'NotFrozen', 'RegistrationError') else 'failed'
                self.write_status(f'{reason} ({type(exc).__name__}: {exc})', force=True)
                raise
            finally:
                power.release_awake()
