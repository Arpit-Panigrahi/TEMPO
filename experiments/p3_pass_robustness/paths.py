"""Repository and cache locations. Intermediate tables live outside git."""
from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = REPO_ROOT / 'results'
FIG_DIR = RESULTS_DIR / 'p3_figures'

for _p in (REPO_ROOT, REPO_ROOT / 'src'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from v2.data.sources import data_dir  # noqa: E402  (needs REPO_ROOT on sys.path)


def cache_dir() -> Path:
    """TEMPO_DATA_DIR/cache/p3, created on demand. Never inside the repository's git tree."""
    d = data_dir() / 'cache' / 'p3'
    d.mkdir(parents=True, exist_ok=True)
    return d
