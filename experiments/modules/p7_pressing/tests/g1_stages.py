"""Outcome-free Game 1 stages, run in a clean interpreter with event, pass and outcome imports denied.

Imports nothing outcome-related (not even pytest). Option sets are not computed here: the stage
checks prepare, the holder-anchored demand and the B + P features.
"""
from experiments.core.config import DEV_INDEX, DEV_MATCH

LABEL_NAMES = ('loss_5s', 'loss_3s')


def run():
    from experiments.modules.p7_pressing.module import build
    mod = build(sample=20)
    prep = mod.prepare(DEV_MATCH, DEV_INDEX)
    keys = mod.option_demand(DEV_MATCH, prep)
    assert len(prep['sampled']) == 20 and len(keys) == len(prep['tasks']) >= 20
    assert all(k.holder_id == h for k, (_, _, _, h) in zip(keys, prep['tasks']))
    assert not any(k.startswith('loss') or k in LABEL_NAMES for v in prep['bp'].values() for k in v)
