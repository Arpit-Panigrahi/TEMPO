"""P5 cache location: TEMPO_DATA_DIR/cache/p5 (never inside git)."""
from __future__ import annotations

from pathlib import Path

from experiments.p3_pass_robustness.paths import REPO_ROOT, RESULTS_DIR  # noqa: F401  (sys.path set-up)
from v2.data.sources import data_dir

PLAN_PATH = RESULTS_DIR / 'p5_plan.md'
FROZEN_PATH = RESULTS_DIR / 'p3b_frozen_config.json'
REVIEW_PATH = RESULTS_DIR / 'p5_review.md'
REPORT_PATH = RESULTS_DIR / 'p5_experiment.md'


def cache_dir() -> Path:
    d = data_dir() / 'cache' / 'p5'
    d.mkdir(parents=True, exist_ok=True)
    return d
