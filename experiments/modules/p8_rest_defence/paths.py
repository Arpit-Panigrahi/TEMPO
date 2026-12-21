"""P8 module locations and the frozen config (results/p8_plan.md, results/p8_frozen_config.json)."""
from __future__ import annotations

import json
from pathlib import Path

from experiments.core.config import RESULTS_DIR

MODULE_DIR = Path(__file__).resolve().parent
PLAN_PATH = RESULTS_DIR / 'p8_plan.md'
FROZEN_PATH = RESULTS_DIR / 'p8_frozen_config.json'
P3B_FROZEN_PATH = RESULTS_DIR / 'p3b_frozen_config.json'
REPORT_PATH = RESULTS_DIR / 'p8_experiment.md'
REVIEW_PATH = RESULTS_DIR / 'p8_review.md'
MODULE_PLAN = MODULE_DIR / 'plan.md'
MODULE_CONFIG = MODULE_DIR / 'config.json'
FREEZE_PATHS = (PLAN_PATH, FROZEN_PATH, P3B_FROZEN_PATH, MODULE_PLAN, MODULE_CONFIG)


def frozen() -> dict:
    return json.loads(FROZEN_PATH.read_text(encoding='utf-8'))
