"""P7 as a batch-runner module (``experiments.core.batch.contract``).

prepare = possession, both eligibility passes, P6's draw, the nested sample, B and P (moments without
pitch control dropped and counted) and the holder-anchored option tasks; options = the shared cache;
features = R; outcomes = ``loss_5s`` / ``loss_3s`` through the core join; evaluate = LOMO and the
contrasts (registered run on the nine evaluation matches) or, in dev mode on Game 1 only, descriptive
counts and the outcome base rate with no fit; report = ``results/p7_experiment.md`` (registered
nine-match run only) or a dev-smoke JSON in the module's cache directory.
"""
from __future__ import annotations

from collections import Counter
import json
import os
from typing import Dict, List, Mapping, Optional

import numpy as np

from experiments.core import tracking as Tr
from experiments.core.batch.contract import ResearchModule
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES, core_dir
from experiments.core.guards.devmode import require
from experiments.core.options.cache import OptionCache
from experiments.core.options.keys import OptionConfig, OptionKey

from . import features as F
from . import paths as Pa


class P7Module(ResearchModule):
    name = 'p7_pressing'
    freeze_paths = Pa.FREEZE_PATHS
    code_dir = Pa.MODULE_DIR

    def __init__(self, sample: Optional[int] = None):
        self.design = F.design()
        self.n = self.design.n if sample is None else int(sample)
        self.option_config = OptionConfig.frozen_p3b()

    # ------------------------------------------------------------- outcome-blind ---
    def prepare(self, match_id: str, match_index: int) -> Dict[str, object]:
        trk = Tr.load(match_id)
        p = F.prepare(trk, Tr.feed_status(trk), self.design, match_index, self.n)
        bp = {m.key(): F.bp_features(trk, m, p['states']) for m in p['sampled']}
        sampled = [m for m in p['sampled'] if bp[m.key()] is not None]
        p6_pop = set(p['p6_population'])
        counts = {'grid': p['grid'], 'exclusions': p['exclusions'], 'eligible': len(p['eligible']),
                  'eligible_p6_population': len(p6_pop), 'eligible_extra': len(p['eligible']) - len(p6_pop),
                  'eligible_by_stratum': dict(Counter('|'.join(F.stratum(m, p6_pop)) for m in p['eligible'])),
                  'allocation': p['allocation'], 'sampled': len(p['sampled']),
                  'p6_sampled': p['p6_sampled'], 'p6_sampled_in_sample': p['p6_sampled_in_sample'],
                  'p6_exclusions': p['p6_exclusions'],
                  'pitch_control_unavailable': len(p['sampled']) - len(sampled), 'analysed': len(sampled),
                  'directions': p['directions']}
        return {'in_play': p['in_play'], 'states': p['states'], 'sampled': sampled, 'p6_population': p6_pop,
                'bp': {k: v for k, v in bp.items() if v is not None}, 'counts': counts,
                'tasks': F.option_tasks(trk, sampled, p['states'])}

    def option_demand(self, match_id: str, prep) -> List[OptionKey]:
        return [self.option_config.key(match_id, row, holder) for _, _, row, holder in prep['tasks']]

    def features(self, match_id: str, prep, options: Optional[OptionCache]) -> List[Dict[str, object]]:
        from experiments.core.features import rton as Rb
        trk = Tr.load(match_id)
        recs = {}
        for key, lag, row, holder in prep['tasks']:
            opts = options.get(self.option_config.key(match_id, row, holder))
            if opts is None:
                raise KeyError(f'option set missing for {key} {lag}')
            recs[(key, lag)] = {'row': row, 'holder': holder, 'options': opts}
        return [{**F.moment_row(m, prep['p6_population']), **prep['bp'][m.key()],
                 **Rb.rton(trk, m, F.records_for(m.key(), recs))} for m in prep['sampled']]

    # ------------------------------------------------------------- outcomes on ---
    def outcomes(self, match_id: str, prep, rows, access):
        from . import outcomes as Out
        keep = {r['key'] for r in rows}
        return Out.label(Tr.load(match_id), [m for m in prep['sampled'] if m.key() in keep],
                         prep['in_play'], prep['states'], access)

    def evaluate(self, data: Mapping[str, Mapping[str, object]], access) -> Dict[str, object]:
        from .outcomes import Y_COLS
        rows = []
        for mid, d in data.items():
            require(access, mid)
            rows += [{**r, **d['labels'][r['key']]} for r in d['rows']]
        out = {'matches': list(data), 'sample_per_match': self.n,
               'registered_sample': self.n == self.design.n, 'descriptive': describe(data, rows, Y_COLS)}
        if tuple(data) == (DEV_MATCH,):
            out['mode'] = 'dev (Game 1 only; no model is fitted)'
            return out
        from . import evaluate as V
        t = V.table(rows, Y_COLS)
        out['mode'] = 'registered'
        out['results'] = registered_results(t, list(data))
        out['decision'] = out['results'][V.PRIMARY_OUTCOME]['BPR_vs_BP']['decision']
        return out

    def report(self, payload: Mapping[str, object]) -> Optional[str]:
        if payload.get('mode', '').startswith('dev'):
            path = core_dir('modules/p7_pressing') / 'dev_smoke.json'
            path.write_text(json.dumps(payload, indent=1, default=float), encoding='utf-8')
            return str(path)
        if not payload.get('registered_sample') or tuple(payload['matches']) != EVAL_MATCHES:
            return None
        from . import report
        report.write(payload, Pa.REPORT_PATH)
        return str(Pa.REPORT_PATH)


def persist_primary(prim: Mapping[str, object], matches: List[str]) -> str:
    """Write the primary result atomically (temporary file, then ``os.replace``)."""
    from . import evaluate as V
    path = core_dir('modules/p7_pressing') / 'primary.json'
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps({'outcome': V.PRIMARY_OUTCOME, 'matches': matches, **prim}, indent=1, default=str),
                   encoding='utf-8')
    os.replace(tmp, path)
    return str(path)


def registered_results(t, matches: List[str], persist: bool = True) -> Dict[str, Dict[str, object]]:
    """Only BP and BPR are fitted before the primary is persisted; every other fit runs after, fail-soft."""
    from . import evaluate as V
    from .outcomes import Y_COLS
    prim = V.primary(t, V.PRIMARY_OUTCOME, matches)
    if persist:
        persist_primary(prim['BPR_vs_BP'], matches)
    res = {V.PRIMARY_OUTCOME: {'BPR_vs_BP': prim['BPR_vs_BP']}}
    res[V.PRIMARY_OUTCOME].update(V.rest(prim, V.PRIMARY_OUTCOME, IDSSE_MATCHES, METRICA_MATCHES))
    for y in Y_COLS:
        if y != V.PRIMARY_OUTCOME:
            res[y] = V.soft(lambda y=y: V.evaluate(t, y, matches, IDSSE_MATCHES, METRICA_MATCHES))
    return res


def describe(data: Mapping[str, Mapping[str, object]], rows: List[Mapping[str, object]], y_cols) -> Dict[str, object]:
    """Counts, lag availability, holder changes, outcome base rates and exclusions (no fit)."""
    per_match = {}
    for mid, d in data.items():
        rr = [r for r in rows if r['match_id'] == mid]
        tasks = d['prep']['tasks']
        rec = {'counts': d['prep']['counts'], 'rows': len(rr), 'option_tasks': len(tasks),
               'option_sets_unique': len({(row, h) for _, _, row, h in tasks}),
               'outcome_accounting': d['info'].get('accounting', {})}
        for f in ('r_avail_1s', 'r_avail_2s', 'holder_changed_1s', 'holder_changed_2s'):
            rec[f] = float(np.mean([r[f] for r in rr])) if rr else None
        for y in y_cols:
            v = [r[y] for r in rr if r.get(y) is not None]
            rec[y] = {'n': len(v), 'positives': int(sum(v)), 'rate': float(np.mean(v)) if v else None,
                      'censored': sum(r.get(y) is None for r in rr)}
        per_match[mid] = rec
    return per_match


def build(sample: Optional[int] = None) -> P7Module:
    return P7Module(sample)


__all__ = ['P7Module', 'build', 'describe']
