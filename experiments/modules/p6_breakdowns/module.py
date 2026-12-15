"""P6 as a batch-runner module (``experiments.core.batch.contract``).

Stages map onto ``experiments/p6_breakdowns/run.py`` one to one:
prepare = possession, grid, eligibility, sample, B and D (moments without pitch control dropped,
as P6 did) and the option tasks; options = the shared cache; features = R; outcomes = the core join;
evaluate = LOMO, contrasts and the mechanism; report = ``results/p6_experiment.md`` (registered
run on all nine evaluation matches only).
"""
from __future__ import annotations

from collections import Counter
from typing import Dict, List, Mapping, Optional

from experiments.core import tracking as Tr
from experiments.core.batch.contract import ResearchModule
from experiments.core.config import EVAL_MATCHES
from experiments.core.guards.devmode import require
from experiments.core.options.cache import OptionCache
from experiments.core.options.keys import OptionConfig, OptionKey
from experiments.core.possession import PossessionConfig

from . import features as F
from . import paths as P


class P6Module(ResearchModule):
    name = 'p6_breakdowns'
    freeze_paths = P.FREEZE_PATHS
    code_dir = P.MODULE_DIR

    def __init__(self, sample: Optional[int] = None):
        fz = P.frozen()
        self.cfg = PossessionConfig.from_frozen(fz)
        self.displaced_m = float(fz['displacement']['displaced_m'])
        self.n_registered = int(fz['sampling']['per_match'])
        self.n = self.n_registered if sample is None else int(sample)
        self.option_config = OptionConfig.frozen_p3b()

    # ------------------------------------------------------------- outcome-blind ---
    def prepare(self, match_id: str, match_index: int) -> Dict[str, object]:
        trk = Tr.load(match_id)
        p = F.prepare(trk, Tr.feed_status(trk), self.cfg, self.displaced_m, match_index, self.n)
        bd = {m.key(): F.outcome_free_features(trk, m, self.displaced_m, None) for m in p['sampled']}
        missing = [k for k, v in bd.items() if v is None]
        sampled = [m for m in p['sampled'] if bd[m.key()] is not None]
        counts = {'grid': p['grid'], 'exclusions': p['exclusions'], 'eligible': len(p['eligible']),
                  'eligible_by_third': dict(Counter(m.third for m in p['eligible'])),
                  'sampled_by_third': dict(Counter(m.third for m in sampled)),
                  'pitch_control_unavailable': len(missing), 'sampled': len(sampled), 'directions': p['directions']}
        return {'in_play': p['in_play'], 'states': p['states'], 'sampled': sampled, 'bd': bd, 'counts': counts,
                'tasks': F.option_tasks(trk, sampled, p['states'])}

    def option_demand(self, match_id: str, prep) -> List[OptionKey]:
        return [self.option_config.key(match_id, row, holder) for _, _, row, holder in prep['tasks']]

    def features(self, match_id: str, prep, options: Optional[OptionCache]) -> List[Dict[str, object]]:
        trk = Tr.load(match_id)
        recs = {}
        for key, lag, row, holder in prep['tasks']:
            opts = options.get(self.option_config.key(match_id, row, holder))
            if opts is None:
                raise KeyError(f'option set missing for {key} {lag}')
            recs[(key, lag)] = {'row': row, 'holder': holder, 'options': opts}
        rows = []
        for m in prep['sampled']:
            r = F.Rb.rton(trk, m, F.records_for(m.key(), recs))
            rows.append({**F.moment_row(m), **prep['bd'][m.key()], **r})
        return rows

    # ------------------------------------------------------------- outcomes on ---
    def outcomes(self, match_id: str, prep, rows, access):
        from . import outcomes as Out
        trk = Tr.load(match_id)
        return Out.label(trk, prep['sampled'], prep['in_play'], prep['states'], access)

    def evaluate(self, data: Mapping[str, Mapping[str, object]], access) -> Dict[str, object]:
        from .analysis import payload
        for mid in data:
            require(access, mid)
        return payload(self, data, access)

    def report(self, payload: Mapping[str, object]) -> Optional[str]:
        if not payload.get('registered_sample') or tuple(payload['matches']) != EVAL_MATCHES:
            return None
        from . import report
        report.write(payload)
        return str(P.REPORT_PATH)


def build(sample: Optional[int] = None) -> P6Module:
    return P6Module(sample)


__all__ = ['P6Module', 'build']
