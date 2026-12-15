"""Queue files for the batch runner (YAML; JSON is valid YAML too).

    name: overnight-2026-12-16          # state lives in cache/core/batch/<name>/
    mode: registered                    # registered (default): freeze check, 9 evaluation matches
                                        # dev: Game 1 only, dev-mode outcome access, no freeze check
    workers: auto                       # auto = physical cores - 2
    matches: evaluation                 # or a list (registered: a subset of the evaluation matches)
    modules:                            # run one after another, in this order
      - module: experiments.modules.p6_breakdowns
      - module: experiments.modules.pressing_v2
        params: {}                      # passed to the module's build(**params), if it has one
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Dict, List, Mapping, Optional, Tuple

from ..config import DEV_MATCH, EVAL_MATCHES, default_workers

NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$')


class QueueError(ValueError):
    pass


@dataclass(frozen=True)
class ModuleEntry:
    module: str
    params: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class Queue:
    name: str
    mode: str
    workers: int
    matches: Tuple[str, ...]
    modules: Tuple[ModuleEntry, ...]
    source: Optional[Path] = None


def _parse(text: str) -> Dict[str, object]:
    try:
        import yaml
        return yaml.safe_load(text)
    except ImportError:  # pragma: no cover - PyYAML missing: JSON queues still work
        return json.loads(text)


def parse(data: Mapping[str, object], source: Optional[Path] = None) -> Queue:
    if not isinstance(data, Mapping):
        raise QueueError('queue must be a mapping')
    name = str(data.get('name', ''))
    if not NAME_RE.match(name):
        raise QueueError(f'invalid queue name {name!r}')
    mode = str(data.get('mode', 'registered'))
    if mode not in ('registered', 'dev'):
        raise QueueError(f'mode must be registered or dev, not {mode!r}')
    w = data.get('workers', 'auto')
    workers = default_workers() if w in (None, 'auto') else int(w)
    if workers < 1:
        raise QueueError('workers must be >= 1')
    raw = data.get('matches', 'evaluation' if mode == 'registered' else 'development')
    if raw == 'evaluation':
        matches = EVAL_MATCHES
    elif raw == 'development':
        matches = (DEV_MATCH,)
    else:
        matches = tuple(str(m) for m in raw)
    if mode == 'registered' and not set(matches) <= set(EVAL_MATCHES):
        raise QueueError(f'a registered queue runs evaluation matches only, got {sorted(set(matches) - set(EVAL_MATCHES))}')
    if mode == 'dev' and matches != (DEV_MATCH,):
        raise QueueError(f'a dev queue runs the development match {DEV_MATCH} only')
    mods: List[ModuleEntry] = []
    for m in data.get('modules') or []:
        if isinstance(m, str):
            m = {'module': m}
        if not re.match(r'^[A-Za-z_][A-Za-z0-9_.]*$', str(m.get('module', ''))):
            raise QueueError(f'invalid module path {m!r}')
        mods.append(ModuleEntry(module=str(m['module']), params=dict(m.get('params') or {})))
    if not mods:
        raise QueueError('queue has no modules')
    if len({m.module for m in mods}) != len(mods):
        raise QueueError('a module is listed twice')
    return Queue(name=name, mode=mode, workers=workers, matches=matches, modules=tuple(mods), source=source)


def load(path: Path) -> Queue:
    path = Path(path)
    return parse(_parse(path.read_text(encoding='utf-8')), path)
