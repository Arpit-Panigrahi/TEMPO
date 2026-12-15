"""P6 module locations. The registered plan and frozen configs stay in results/ (unchanged)."""
from __future__ import annotations

import json
from pathlib import Path

from experiments.core.config import RESULTS_DIR, core_dir

MODULE_DIR = Path(__file__).resolve().parent
PLAN_PATH = RESULTS_DIR / 'p6_plan.md'
FROZEN_PATH = RESULTS_DIR / 'p6_frozen_config.json'
P3B_FROZEN_PATH = RESULTS_DIR / 'p3b_frozen_config.json'
REVIEW_PATH = RESULTS_DIR / 'p6_review.md'
REPORT_PATH = RESULTS_DIR / 'p6_experiment.md'
MODULE_PLAN = MODULE_DIR / 'plan.md'
MODULE_CONFIG = MODULE_DIR / 'config.json'
FREEZE_PATHS = (PLAN_PATH, FROZEN_PATH, P3B_FROZEN_PATH, MODULE_PLAN, MODULE_CONFIG)


def frozen() -> dict:
    return json.loads(FROZEN_PATH.read_text(encoding='utf-8'))


def module_config() -> dict:
    return json.loads(MODULE_CONFIG.read_text(encoding='utf-8'))


def cache_dir() -> Path:
    return core_dir('modules/p6_breakdowns')
