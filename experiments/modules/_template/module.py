"""TEMPLATE batch-runner module. Rename the class and ``name``; keep the stage structure."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from experiments.core import tracking as Tr
from experiments.core.batch.contract import ResearchModule
from experiments.core.config import RESULTS_DIR
from experiments.core.guards.devmode import require
from experiments.core.options.keys import OptionConfig
from experiments.core.possession import PossessionConfig

from . import features as F

MODULE_DIR = Path(__file__).resolve().parent
CONFIG = json.loads((MODULE_DIR / 'config.json').read_text(encoding='utf-8'))


class TemplateModule(ResearchModule):
    name = '_template'                                     # TODO
    freeze_paths = (MODULE_DIR / 'plan.md', MODULE_DIR / 'config.json')
    code_dir = MODULE_DIR

    def __init__(self, sample: Optional[int] = None):
        p = CONFIG['possession']
        self.cfg = PossessionConfig(dwell_s=p['dwell_s'], tie_margin_m=p['tie_margin_m'])
        self.n = int(sample or CONFIG['sample_per_match'])
        self.option_config = OptionConfig.frozen_p3b()     # share the registered RTON settings (and cache)

    def prepare(self, match_id: str, match_index: int) -> Dict[str, object]:
        trk = Tr.load(match_id)
        p = F.prepare(trk, Tr.feed_status(trk), self.cfg, match_index, self.n)
        return {'in_play': p['in_play'], 'states': p['states'], 'sampled': p['sampled'],
                'tasks': F.option_tasks(trk, p['sampled'], p['states']), 'grid': p['grid'],
                'exclusions': p['exclusions']}

    def option_demand(self, match_id, prep):
        return [self.option_config.key(match_id, row, h) for _, _, row, h in prep['tasks']]

    def features(self, match_id, prep, options) -> List[Dict[str, object]]:
        from experiments.core.features import rton as Rb
        trk = Tr.load(match_id)
        get = lambda mid, row, h: options.get(self.option_config.key(mid, row, h))  # noqa: E731
        rows = []
        for m in prep['sampled']:
            f = F.feature_row(trk, m, Rb.records_from(trk, m, prep['states'], get))
            if f is not None:
                rows.append({'match_id': match_id, 'key': m.key(), 'third': m.third, **f})
        return rows

    def outcomes(self, match_id, prep, rows, access):
        from . import outcomes as Out
        keep = {r['key'] for r in rows}
        return Out.label(Tr.load(match_id), [m for m in prep['sampled'] if m.key() in keep],
                         prep['in_play'], prep['states'], access)

    def evaluate(self, data, access) -> Dict[str, object]:
        from . import evaluate as V
        from .outcomes import PRIMARY
        rows = []
        for mid, d in data.items():
            require(access, mid)
            rows += [{**r, **d['labels'][r['key']]} for r in d['rows']]
        return {'matches': list(data), 'result': V.evaluate(rows, PRIMARY, list(data))}

    def report(self, payload) -> Optional[str]:
        path = RESULTS_DIR / f'{self.name}_experiment.md'   # TODO: your report
        ci = payload['result']['primary']['ci']
        path.write_text(f"# {self.name}\n\n**Decision: {payload['result']['primary']['decision']}.** "
                        f"Δ log-loss {ci['estimate']:+.4f} [{ci['lo']:+.4f}, {ci['hi']:+.4f}]\n", encoding='utf-8')
        return str(path)


def build(sample: Optional[int] = None) -> TemplateModule:
    return TemplateModule(sample)
