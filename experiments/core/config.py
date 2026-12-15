"""Matches, cache locations and worker defaults shared by every module.

* The **development match** is ``metrica_game_1``. It is the only match on which outcomes may be
  joined outside a registered run (``guards.devmode``), and it never enters a fit or a test.
* The **evaluation matches** are the other nine, in the registered order (the index is the
  sampling stratum seed used by P6).
* Core caches live under ``TEMPO_DATA_DIR/cache/core`` (never in git). ``TEMPO_CORE_CACHE_DIR``
  overrides the location (tests use it to run in a temporary directory).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from experiments.p3_pass_robustness.extract import ALL_MATCHES, DEV_MATCH
from experiments.p3_pass_robustness.paths import REPO_ROOT, RESULTS_DIR  # noqa: F401  (sys.path set-up)

EVAL_MATCHES = tuple(m for m in ALL_MATCHES if m != DEV_MATCH)
IDSSE_MATCHES = tuple(m for m in EVAL_MATCHES if m.startswith('DFL-'))
METRICA_MATCHES = tuple(m for m in EVAL_MATCHES if m.startswith('metrica'))
MODULES_DIR = REPO_ROOT / 'experiments' / 'modules'
CORE_ENV = 'TEMPO_CORE_CACHE_DIR'


def core_dir(sub: Optional[str] = None) -> Path:
    """``TEMPO_CORE_CACHE_DIR`` if set, else ``TEMPO_DATA_DIR/cache/core``; created on demand."""
    env = os.environ.get(CORE_ENV, '').strip()
    if env:
        base = Path(env)
    else:
        from v2.data.sources import data_dir
        base = data_dir() / 'cache' / 'core'
    d = base / sub if sub else base
    d.mkdir(parents=True, exist_ok=True)
    return d


def legacy_cache_dir(name: str) -> Path:
    """A pre-core experiment cache (``TEMPO_DATA_DIR/cache/<name>``), read-only for migration."""
    from v2.data.sources import data_dir
    return data_dir() / 'cache' / name


def physical_cores() -> int:
    try:
        import psutil
        n = psutil.cpu_count(logical=False)
        if n:
            return int(n)
    except Exception:  # pragma: no cover - psutil missing
        pass
    return max(1, (os.cpu_count() or 2) // 2)


def default_workers() -> int:
    """Physical cores minus 2 (at least 1): leaves the machine responsive overnight."""
    return max(1, physical_cores() - 2)


DEV_INDEX = 99   # sampling index of the development match (never collides with 0..8)


def eval_index(match_id: str) -> int:
    """Registered index of an evaluation match (the stratum seed component); DEV_INDEX for Game 1."""
    return DEV_INDEX if match_id == DEV_MATCH else EVAL_MATCHES.index(match_id)
