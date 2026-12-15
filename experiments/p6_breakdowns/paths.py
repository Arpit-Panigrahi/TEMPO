"""P6 locations: cache under TEMPO_DATA_DIR/cache/p6 (never inside git), plan and configs in results/."""
from __future__ import annotations

from pathlib import Path

from experiments.p3_pass_robustness.paths import REPO_ROOT, RESULTS_DIR  # noqa: F401  (sys.path set-up)
from v2.data.sources import data_dir

PLAN_PATH = RESULTS_DIR / 'p6_plan.md'
FROZEN_PATH = RESULTS_DIR / 'p6_frozen_config.json'
P3B_FROZEN_PATH = RESULTS_DIR / 'p3b_frozen_config.json'
REVIEW_PATH = RESULTS_DIR / 'p6_review.md'
REPORT_PATH = RESULTS_DIR / 'p6_experiment.md'


def cache_dir() -> Path:
    d = data_dir() / 'cache' / 'p6'
    d.mkdir(parents=True, exist_ok=True)
    return d
