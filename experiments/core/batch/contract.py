"""The contract every research module implements so the batch runner can run it.

A module package exposes ``MODULE`` (an instance) or ``build(**params) -> instance`` in
``experiments/modules/<name>/module.py``. Stages, in the order the runner calls them:

1. ``freeze``     (runner) plan + configs + code committed and unchanged -> registered access.
2. ``prepare(match_id, match_index)``: outcome-blind moments of one match (picklable dict).
3. ``option_demand(match_id, prep)``: ``OptionKey`` per option-set task (duplicates allowed).
4. ``features(match_id, prep, options)``: one row dict per analysed moment (no outcome field).
5. ``outcomes(match_id, prep, rows, access)``: ``(labels by moment key, info)``; must call
   ``experiments.core.outcomes.labels.join`` (or ``guards.devmode.require``) with ``access``.
6. ``evaluate(data, access)``: payload dict from ``{match: {'prep', 'rows', 'labels', 'info'}}``.
7. ``report(payload)``: writes the module's report; returns its path (or None).

``prepare``, ``option_demand`` and ``features`` must not read outcomes or events; the module's
tests run ``guards.leakage`` and ``guards.isolation`` on them.
"""
from __future__ import annotations

import importlib
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from ..config import REPO_ROOT
from ..options.cache import OptionCache
from ..options.keys import OptionConfig, OptionKey


class ResearchModule:
    name: str = 'unnamed'
    freeze_paths: Sequence[Path] = ()
    code_dir: Optional[Path] = None
    repo: Path = REPO_ROOT
    option_config: Optional[OptionConfig] = None
    workers: Optional[int] = None          # set by the runner (for the report)

    def input_checksums(self, match_id: str):
        """Fingerprint all match inputs. Modules with custom data sources override this method."""
        from .. import tracking
        from ..config import legacy_cache_dir
        from .identity import file_hash
        tracking.import_tracking(match_id)
        inputs = [tracking.tracking_path(match_id)]
        if tracking.provider_of(match_id) == 'idsse':
            tracking.import_status(match_id)
            inputs.append(tracking.status_path(match_id))
        cache = legacy_cache_dir('p3')
        inputs.extend([cache / f'{match_id}_passes.json', cache / f'p3b_events_{match_id}.json'])
        return {p.name: file_hash(p) if p.exists() else None for p in inputs}

    def prepare(self, match_id: str, match_index: int) -> Dict[str, object]:
        raise NotImplementedError

    def option_demand(self, match_id: str, prep: Mapping[str, object]) -> List[OptionKey]:
        return []

    def features(self, match_id: str, prep: Mapping[str, object], options: Optional[OptionCache]) -> List[Dict[str, object]]:
        raise NotImplementedError

    def outcomes(self, match_id: str, prep: Mapping[str, object], rows: Sequence[Mapping[str, object]],
                 access) -> Tuple[Dict[str, Dict[str, object]], Dict[str, object]]:
        raise NotImplementedError

    def evaluate(self, data: Mapping[str, Mapping[str, object]], access) -> Dict[str, object]:
        raise NotImplementedError

    def report(self, payload: Mapping[str, object]) -> Optional[Path]:
        return None


def load_module(entry: str, params: Optional[Mapping[str, object]] = None) -> ResearchModule:
    """Import ``entry`` (a package or its ``.module``) and return its module instance."""
    mod = importlib.import_module(entry)
    if not hasattr(mod, 'MODULE') and not hasattr(mod, 'build'):
        mod = importlib.import_module(entry + '.module')
    if hasattr(mod, 'build'):
        inst = mod.build(**dict(params or {}))
    else:
        if params:
            raise ValueError(f'{entry} takes no params (no build function)')
        inst = mod.MODULE
    if not isinstance(inst, ResearchModule):
        raise TypeError(f'{entry}: module object is not a ResearchModule')
    return inst
