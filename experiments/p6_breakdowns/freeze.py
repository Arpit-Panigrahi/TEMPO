"""The run refuses unless the P6 plan, the P6 frozen config and the P3b frozen config are committed and unchanged."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Sequence

from experiments.p5_pressing.freeze import NotFrozen, committed  # noqa: F401  (re-exported)

from .paths import FROZEN_PATH, P3B_FROZEN_PATH, PLAN_PATH, REPO_ROOT

REQUIRED = (PLAN_PATH, FROZEN_PATH, P3B_FROZEN_PATH)


def check(paths: Sequence[Path] = REQUIRED, repo: Path = REPO_ROOT) -> Dict[str, str]:
    return {p.name: committed(p, repo) for p in paths}
