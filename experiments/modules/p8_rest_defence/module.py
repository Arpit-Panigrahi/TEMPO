"""P8 as a batch-runner module (``experiments.core.batch.contract``).

The stages:
* **prepare:** possession, the grid, eligibility and the census (outcome-blind).
* **option_demand:** empty, because no predictive feature uses an option set.
* **features:** B + RD + D.
* **outcomes:** the guarded core join (turnover, then danger), plus the EXPLORATORY post-turnover
  option sets. They are computed here, after the join, through the shared cache and the RTON lock,
  because they depend on the turnover row.
* **evaluate:** LOMO, the contrasts and the minimum-events rule.
* **report:** ``results/p8_experiment.md``, written only for a registered run on all nine
  evaluation matches.
"""
from __future__ import annotations

from collections import Counter
import time
from typing import Dict, List, Mapping, Optional

from experiments.core import tracking as Tr
from experiments.core.batch.contract import ResearchModule
from experiments.core.config import EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES
from experiments.core.guards.devmode import require
from experiments.core.options.cache import OptionCache
from experiments.core.options.keys import OptionConfig, OptionKey

from . import features as F
from . import paths as P


class P8Module(ResearchModule):
    name = 'p8_rest_defence'
    freeze_paths = P.FREEZE_PATHS
    code_dir = P.MODULE_DIR

    def __init__(self, exploratory: bool = True, limit: Optional[int] = None):
        self.fz = P.frozen()
        self.exploratory = bool(exploratory)
        self.limit = None if limit is None else int(limit)      # smoke only: first N moments
        self.option_config = OptionConfig.frozen_p3b()

    # ------------------------------------------------------------- outcome-blind ---
    def prepare(self, match_id: str, match_index: int) -> Dict[str, object]:
        trk = Tr.load(match_id)
        p = F.prepare(trk, Tr.feed_status(trk), self.fz, match_index)
        sampled = p['sampled'] if self.limit is None else p['sampled'][:self.limit]
        counts = {'grid': p['grid'], 'exclusions': p['exclusions'], 'eligible': len(p['eligible']),
                  'eligible_by_third': dict(Counter(m.third for m in p['eligible'])), 'sampled': len(sampled),
                  'directions': p['directions']}
        return {'in_play': p['in_play'], 'states': p['states'], 'sampled': sampled, 'counts': counts}

    def option_demand(self, match_id: str, prep) -> List[OptionKey]:
        return []                                   # predictive features need no option set

    def features(self, match_id: str, prep, options=None) -> List[Dict[str, object]]:
        trk = Tr.load(match_id)
        rows = []
        for m in prep['sampled']:
            f = F.feature_row(trk, m, prep['states'], self.fz)
            if f is not None:                       # pitch control unavailable: dropped, counted in evaluate
                rows.append({**F.moment_row(m), **f})
        return rows

    # ------------------------------------------------------------- outcomes on ---
    def outcomes(self, match_id: str, prep, rows, access):
        from . import outcomes as Out
        trk = Tr.load(match_id)
        keep = {r['key'] for r in rows}
        ms = [m for m in prep['sampled'] if m.key() in keep]
        labels, info = Out.label(trk, ms, prep['in_play'], prep['states'], access)
        if self.exploratory:
            info['exploratory'] = self._exploratory(trk, ms, labels, prep['states'], access)
        return labels, info

    def _exploratory(self, trk, ms, labels, states, access) -> Dict[str, object]:
        from . import outcomes as Out
        tasks = Out.exploratory_tasks(trk, labels, states, access)
        cache = OptionCache(self.option_config)
        keys = [self.option_config.key(trk.match_id, d, h) for d, h in tasks]
        t0 = time.time()
        res = cache.ensure(keys, workers=self.workers, origin=f'p8:exploratory:{trk.match_id}', lock_wait_s=12 * 3600)
        get = lambda d, h: cache.get(self.option_config.key(trk.match_id, d, h))  # noqa: E731
        post = Out.exploratory(trk, ms, labels, states, get, access)
        for k, v in post.items():
            labels[k].update(v)
        return {'option_sets': len(keys), **res, 'wall_s': time.time() - t0}

    def evaluate(self, data: Mapping[str, Mapping[str, object]], access) -> Dict[str, object]:
        from . import evaluate as V
        rows = []
        for mid, d in data.items():
            require(access, mid)
            rows += [{**r, **d['labels'][r['key']]} for r in d['rows']]
        matches = [m for m in EVAL_MATCHES if m in data]
        res = V.evaluate(rows, matches, IDSSE_MATCHES, METRICA_MATCHES, self.fz['min_events'])
        res['exploratory'] = V.exploratory(rows, matches, self.fz['exploratory']['bins'])
        return {'matches': list(data), 'result': res,
                'counts': {mid: {**d['prep']['counts'], 'analysed': len(d['rows']),
                                 'pitch_control_unavailable': d['prep']['counts']['sampled'] - len(d['rows']),
                                 'outcomes': d['info'].get('accounting'),
                                 'exploratory': d['info'].get('exploratory')} for mid, d in data.items()}}

    def report(self, payload: Mapping[str, object]) -> Optional[str]:
        if tuple(payload.get('matches', ())) != EVAL_MATCHES:
            return None
        from . import report
        return report.write(payload)


def build(exploratory: bool = True, limit: Optional[int] = None) -> P8Module:
    return P8Module(exploratory, limit)


__all__ = ['P8Module', 'build']
