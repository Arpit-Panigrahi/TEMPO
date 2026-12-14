"""Latency of the 064 endpoints on the real cached data, standalone and under 4-CPU contention.

    python -B -X utf8 v3/rton/empirical/product_readiness_064/measure_latency.py

Uses the Phase 059 harness (same as the 063 receipt): in-process ASGI client, wall and
process-CPU time per request, and for the contended run the process pinned to four logical
CPUs with four busy-loop workers on the same CPUs. Writes receipts/latency_064.json.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / 'src')]

from v3.rton.empirical.product_readiness_059 import workstation_latency as harness  # noqa: E402

N = 20
RUNS = 3
harness.WORKER_TIME_S = 150   # a full sweep outlasts the harness default of 25 s
BUDGET_MS = 150.0
MATCHES = ('DFL-MAT-J03WMX', 'DFL-MAT-J03WOY', 'metrica_game_2')


def summary(values):
    s = sorted(values)
    p95 = s[max(0, int(round(0.95 * len(s))) - 1)]
    return {'n': len(s), 'p50': round(s[len(s) // 2], 3), 'p95': round(p95, 3), 'max': round(s[-1], 3),
            'over_budget': sum(v >= BUDGET_MS for v in s)}


def main() -> int:
    with TemporaryDirectory(prefix='tempo-064-latency-') as tmp:
        work = Path(tmp)
        os.environ.update(TEMPO_ENV_FILE=str(work / 'absent-settings'), TEMPO_ADMIN_KEY='synthetic-test-only')
        for key in ('GEMINI_API_KEY', 'GOOGLE_API_KEY'):
            os.environ.pop(key, None)
        from fastapi.testclient import TestClient
        from tempo.security import rate_limiter
        from v3.rton.empirical.product_readiness_064.workstation import create_app
        client = TestClient(create_app())

        def get(url):
            rate_limiter._history.clear()          # the global 120/min limiter is not under test
            return harness.measured_request(client, 'GET', url)

        endpoints = {'catalog': '/api/p4/matches', 'page': '/matches'}
        for m in MATCHES:
            endpoints[f'moments:{m}'] = f'/api/p4/matches/{m}/moments'
            endpoints[f'after:{m}'] = f'/api/p4/matches/{m}/moments/10/after'
            endpoints[f'frames:{m}'] = f'/api/p4/matches/{m}/frames?period=1&chunk=40'
        cold = {}
        for name, url in endpoints.items():
            response, timing = get(url)
            assert response.headers['content-type'].startswith(('application/json', 'text/html')), name
            cold[name] = {**timing, 'bytes': len(response.content)}

        def sweep():
            out = {}
            for name, url in endpoints.items():
                out[name] = summary([get(url)[1]['wall_ms'] for _ in range(N)])
            # First request for a chunk not yet encoded (a jump to a new place in the match).
            for m in MATCHES:
                out[f'frames_new_chunk:{m}'] = summary(
                    [get(f'/api/p4/matches/{m}/frames?period=2&chunk={c}')[1]['wall_ms'] for c in range(N)])
            return out

        standalone = sweep()
        runs = []
        with harness.four_cpu_affinity() as cpus:
            for _ in range(RUNS):
                client.app.state.p4_store._frames.clear()
                with harness.competing_workers(len(cpus), work) as masks:
                    # Settle: the first requests after the workers start pay a scheduling transient.
                    # They are recorded separately (not hidden) and excluded from the steady-state sweep.
                    settle = summary([get(endpoints['catalog'])[1]['wall_ms'] for _ in range(N)])
                    runs.append({'settle_catalog': settle, 'sweep': sweep()})
        contended = {k: {'p95_per_run': [r['sweep'][k]['p95'] for r in runs],
                         'max_per_run': [r['sweep'][k]['max'] for r in runs],
                         'over_budget_per_run': [r['sweep'][k]['over_budget'] for r in runs],
                         'n_per_run': N} for k in standalone}
        receipt = {
            'platform': platform.platform(), 'python': platform.python_version(), 'logical_cpus': os.cpu_count(),
            'method': 'Phase 059 harness, in-process ASGI client; warm = after one cold request per endpoint; '
                      'contended = process pinned to 4 logical CPUs shared with 4 busy-loop workers',
            'contended_cpus': cpus, 'worker_time_limit_s': harness.WORKER_TIME_S, 'worker_masks': masks, 'requests_per_endpoint': N, 'budget_ms': BUDGET_MS,
            'cold': cold, 'standalone_warm': standalone,
            'contended_runs': RUNS, 'contended_settle_catalog': [r['settle_catalog'] for r in runs],
            'contended_warm': contended,
            'all_standalone_p95_under_budget': all(v['p95'] < BUDGET_MS for v in standalone.values()),
            'contended_requests_total': RUNS * N * len(standalone),
            'contended_requests_over_budget': sum(sum(v['over_budget_per_run']) for v in contended.values()),
        }
    path = HERE / 'receipts' / 'latency_064.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(receipt, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({k: receipt[k] for k in ('all_standalone_p95_under_budget', 'contended_requests_total',
                                               'contended_requests_over_budget')}))
    for k in standalone:
        c = contended[k]
        print(f"{k:34s} warm p95 {standalone[k]['p95']:7.2f} | contended p95 {c['p95_per_run']} "
              f"over {c['over_budget_per_run']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
