"""Outcome-free Game 1 stages, run in a clean interpreter with event, pass and outcome imports denied.

Imports nothing outcome-related (not even pytest, whose ``_pytest.outcomes`` the guard refuses).
"""
from experiments.core.config import DEV_INDEX, DEV_MATCH

LABEL_NAMES = ('danger_after_turnover', 'turnover_then_danger', 'turnover_5s', 'turnover_row', 'episode')


def run():
    from experiments.modules.p8_rest_defence.module import build
    mod = build(limit=40)
    prep = mod.prepare(DEV_MATCH, DEV_INDEX)
    assert mod.option_demand(DEV_MATCH, prep) == []
    rows = mod.features(DEV_MATCH, prep, None)
    assert rows and not any(k.startswith('post_') or k in LABEL_NAMES for r in rows for k in r)
