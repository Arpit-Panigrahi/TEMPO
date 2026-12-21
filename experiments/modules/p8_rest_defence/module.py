"""P8 as a batch-runner module (``experiments.core.batch.contract``).

The stages:
* **prepare:** possession, the grid, eligibility and the census (outcome-blind).
* **option_demand:** empty, because no predictive feature uses an option set.
* **features:** B + RD + D.
* **outcomes:** the guarded core ``join`` / ``join_at`` (turnover, then danger).
* **post-outcome options (core stage):** the EXPLORATORY option sets at each distinct turnover row,
  computed by the runner after the join under the RTON lock and counted in the plan and ETA
  (``post_outcome_estimate``). They never feed a feature or a model.
* **evaluate:** LOMO, the contrasts and the minimum-events rule; on a dev run (Game 1 only) a
  descriptive smoke summary instead (Game 1 never enters a fit).
* **report:** ``results/p8_experiment.md``, written only for a registered run on all nine
  evaluation matches.
"""
from __future__ import annotations

from collections import Counter
from typing import Dict, List, Mapping, Optional

from experiments.core import tracking as Tr
from experiments.core.batch.contract import ResearchModule
from experiments.core.config import DEV_MATCH, EVAL_MATCHES, IDSSE_MATCHES, METRICA_MATCHES
from experiments.core.guards.devmode import require
from experiments.core.options.keys import OptionConfig, OptionKey

from . import features as F
from . import paths as P


class P8Module(ResearchModule):
    name = 'p8_rest_defence'
    freeze_paths = P.FREEZE_PATHS
    code_dir = P.MODULE_DIR

    def __init__(self, exploratory: bool = True, limit: Optional[int] = None, post_matches: int = len(EVAL_MATCHES)):
        self.fz = P.frozen()
        self.exploratory = bool(exploratory)
        self.limit = None if limit is None else int(limit)      # smoke only: first N moments
        self.option_config = OptionConfig.frozen_p3b()
        # planned exploratory sets (plan and ETA): Game 1's distinct turnovers x matches in the queue
        self.post_outcome_estimate = (int(post_matches) * int(self.fz['dev_estimate']['distinct_turnovers'])
                                      if self.exploratory else 0)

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
        return Out.label(trk, ms, prep['in_play'], prep['states'], access)

    def post_outcome_option_demand(self, match_id: str, prep, labels) -> List[OptionKey]:
        """EXPLORATORY: one option set per distinct turnover row D, anchored on the opponent holder there."""
        if not self.exploratory:
            return []
        from .outcomes import TURNOVER
        ids = Tr.load(match_id).player_ids
        rows = sorted({int(v['turnover_row']) for v in labels.values() if v.get(TURNOVER) == 1})
        return [self.option_config.key(match_id, d, ids[int(prep['states'][d])]) for d in rows]

    def evaluate(self, data: Mapping[str, Mapping[str, object]], access) -> Dict[str, object]:
        """Registered analysis on feature rows and labels only (post-outcome sets never reach it)."""
        from . import evaluate as V
        rows = []
        for mid, d in data.items():
            require(access, mid)
            rows += [{**r, **d['labels'][r['key']]} for r in d['rows']]
        counts = {mid: {**d['prep']['counts'], 'analysed': len(d['rows']),
                        'pitch_control_unavailable': d['prep']['counts']['sampled'] - len(d['rows']),
                        'outcomes': d['info'].get('accounting'), 'distinct_turnovers': d['info'].get('distinct_turnovers')}
                  for mid, d in data.items()}
        if tuple(data) == (DEV_MATCH,):
            return {'matches': [DEV_MATCH], 'dev_smoke': V.dev_summary(rows), 'counts': counts}
        matches = [m for m in EVAL_MATCHES if m in data]
        res = V.evaluate(rows, matches, IDSSE_MATCHES, METRICA_MATCHES, self.fz['min_events'])
        return {'matches': list(data), 'result': res, 'counts': counts}

    def explore(self, data: Mapping[str, Mapping[str, object]], access) -> Optional[Dict[str, object]]:
        """EXPLORATORY: post_opp_n_safe from the runner's post-outcome option sets (``options_post``).

        Uses information after t; descriptive correlates only, never a feature or a model input."""
        from . import evaluate as V
        from . import outcomes as Out
        if not self.exploratory:
            return None
        rows = []
        for mid, d in data.items():
            require(access, mid)
            sets = d.get('post_options') or {}
            keep = {r['key'] for r in d['rows']}
            ms = [m for m in d['prep']['sampled'] if m.key() in keep]
            post = Out.exploratory(Tr.load(mid), ms, d['labels'], d['prep']['states'],
                                   lambda r, h: sets.get((r, h)), access)
            rows += [{'match_id': mid, **d['labels'][k], **v} for k, v in post.items()]
        bins = self.fz['exploratory']['bins']
        if tuple(data) == (DEV_MATCH,):
            return V.dev_exploratory(rows, bins)
        return V.exploratory(rows, [m for m in EVAL_MATCHES if m in data], bins)

    def report(self, payload: Mapping[str, object]) -> Optional[str]:
        if tuple(payload.get('matches', ())) != EVAL_MATCHES:
            return None
        from . import report
        return report.write(payload)


def build(exploratory: bool = True, limit: Optional[int] = None, post_matches: int = len(EVAL_MATCHES)) -> P8Module:
    return P8Module(exploratory, limit, post_matches)


__all__ = ['P8Module', 'build']
