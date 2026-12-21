"""A tiny module on synthetic tracking for batch-runner tests (no real data, no RTON).

Option sets come from ``fake_options`` (deterministic labels from a hash of the key). Test hooks via
environment variables, all read in this process (the tests run the runner with ``--workers 1``):

* ``TOY_CALL_LOG``: append ``match frame holder`` per option-set computation;
* ``TOY_KILL_OPTIONS_AFTER=N``: ``os._exit(9)`` when computing the (N+1)-th option set in this process;
* ``TOY_KILL_FEATURES_MATCH=<match>``: ``os._exit(9)`` in the features stage of that match;
* ``TOY_POST_OUTCOME=N``: request up to N exploratory option sets per match after the outcome join.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Optional

from experiments.core import moments as Mo
from experiments.core.batch.contract import ResearchModule
from experiments.core.features import rton as Rb
from experiments.core.options.keys import OptionConfig
from experiments.core.outcomes.labels import OutcomeSpec, join
from experiments.core.possession import PossessionConfig
from experiments.p6_breakdowns.tests import synth6

CFG = PossessionConfig(dwell_s=0.32, tie_margin_m=0.5)
SPEC = Mo.MomentSpec(lags_s=(1.0, 2.0))
OUTCOMES = OutcomeSpec(box_entry_h=10.0, regain_h=5.0, shot_h=None)
LABELS = ('robust', 'fragile', 'closed')
_calls = {'n': 0}


def synthetic(match_id: str):
    trk = synth6.match()
    return synth6.with_arrays(trk, match_id=match_id)


@lru_cache(maxsize=32)
def synthetic_checksum(match_id):
    from experiments.core.tracking import fingerprint
    return fingerprint(synthetic(match_id))


def fake_options(match_id: str, frame: int, holder_id: str, settings) -> Dict[str, Dict[str, object]]:
    _calls['n'] += 1
    kill = os.environ.get('TOY_KILL_OPTIONS_AFTER')
    if kill and _calls['n'] > int(kill):
        os._exit(9)
    log = os.environ.get('TOY_CALL_LOG')
    if log:
        with open(log, 'a', encoding='utf-8') as fh:
            fh.write(f'{match_id} {frame} {holder_id}\n')
    trk = synthetic(match_id)
    mates = [p for p, t in zip(trk.player_ids, trk.player_team) if t == holder_id.split(':')[0] and p != holder_id]
    out = {}
    for mate in mates:
        h = int(hashlib.sha256(f'{match_id}|{frame}|{holder_id}|{mate}'.encode()).hexdigest(), 16)
        out[mate] = {'label': LABELS[h % 3], 'reason': None, 'n_plans': h % 7}
    return out


class ToyModule(ResearchModule):
    name = 'toy'
    requires_ball_status = False                     # synthetic tracking only

    def __init__(self, repo: str, freeze: List[str], report_path: str, sample: int = 4, name: str = 'toy'):
        self.name = name
        self.repo = Path(repo)
        self.freeze_paths = tuple(self.repo / f for f in freeze)
        self.code_dir = self.repo / 'toypkg'
        self.report_path = Path(report_path)
        self.sample = sample
        self.post_n = int(os.environ.get('TOY_POST_OUTCOME', '0'))
        self.post_outcome_estimate = 3 * self.post_n
        self.option_config = OptionConfig(settings={'toy': 1},
                                          backend='experiments.core.tests.toy_module:fake_options', input_checksum=synthetic_checksum)

    def input_checksums(self, match_id):
        return synthetic_checksum(match_id)

    def prepare(self, match_id: str, match_index: int):
        trk = synthetic(match_id)
        p = Mo.prepare(trk, synth6.status(trk), CFG, SPEC, match_index, self.sample)
        tasks = [(m.key(), lag, row, h) for m in p['sampled'] for lag, row, h in Rb.demand(trk, m, p['states'])]
        return {'sampled': p['sampled'], 'states': p['states'], 'in_play': p['in_play'], 'tasks': tasks}

    def option_demand(self, match_id: str, prep):
        return [self.option_config.key(match_id, row, h) for _, _, row, h in prep['tasks']]

    def post_outcome_option_demand(self, match_id: str, prep, labels):
        # exploratory sets one row after each labelled moment's row (rows only known post-join here)
        keyed = [t for t in prep['tasks'] if t[0] in labels][:self.post_n]
        return [self.option_config.key(match_id, row + 1, h) for _, _, row, h in keyed]

    def features(self, match_id: str, prep, options) -> List[Dict[str, object]]:
        if os.environ.get('TOY_KILL_FEATURES_MATCH') == match_id:
            os._exit(9)
        probe = os.environ.get('TOY_PROBE_LOG')
        if probe:                                     # cross-module probe: an unplanned key, enumeration
            planned = {self.option_config.key(match_id, row, h) for _, _, row, h in prep['tasks']}
            res = []
            for _, _, row, h in prep['tasks'][:2]:
                k = self.option_config.key(match_id, row + 1, h)
                if k in planned:
                    continue
                try:
                    options.get(k)
                    res.append('served')
                except PermissionError:
                    res.append('refused')
            root = os.environ.get('TEMPO_CORE_CACHE_DIR')
            for target in ([Path(root) / 'options_post', Path(root) / 'options'] if root else []):
                visible = list(target.rglob('*.jsonl'))        # pathlib swallows the denial: sees nothing
                try:
                    os.listdir(target)
                    denied = False
                except PermissionError:
                    denied = True
                res.append('listed' if visible or not denied else 'fs_denied')
            res.append('enumerable' if any(hasattr(options, a) for a in ('records', 'has', 'missing', 'root', '_view'))
                       else 'opaque')
            with open(probe, 'a', encoding='utf-8') as fh:
                fh.write(f'{self.name} features {" ".join(res)}\n')
        trk = synthetic(match_id)
        get = lambda mid, row, h: options.get(self.option_config.key(mid, row, h))  # noqa: E731
        return [{'match_id': match_id, 'key': m.key(), **Rb.rton(trk, m, Rb.records_from(trk, m, prep['states'], get))}
                for m in prep['sampled']]

    def outcomes(self, match_id: str, prep, rows, access):
        probe = os.environ.get('TOY_PROBE_LOG')
        if probe:
            with open(probe, 'a', encoding='utf-8') as fh:
                fh.write(f'{self.name} outcomes\n')
        trk = synthetic(match_id)
        return join(trk, prep['sampled'], prep['in_play'], prep['states'], access, OUTCOMES)

    def evaluate(self, data, access) -> Dict[str, object]:
        out = {}
        for mid, d in data.items():
            ys = [d['labels'][r['key']]['regain_5s'] for r in d['rows']]
            out[mid] = {'rows': len(d['rows']), 'n_safe': [r['n_safe'] for r in d['rows']], 'regain_5s': ys}
            assert 'post_options' not in d                     # registered evaluation never sees them
        return out

    def explore(self, data, access):
        return {mid: len(d['post_options']) for mid, d in data.items()}

    def report(self, payload) -> Optional[str]:
        self.report_path.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding='utf-8')
        return str(self.report_path)


def build(**params) -> ToyModule:
    return ToyModule(**params)
