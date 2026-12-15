"""Import isolation: feature code can never reach outcome code.

Two checks, both usable by any module's tests:

* ``static_violations(files)``: AST scan; a file may not import (or reference as an attribute) any
  name containing "outcome", nor event / pass loaders (``load_events``, ``load_passes``,
  ``extract_events``).
* ``runtime_violations(modules)``: imports the modules in a fresh interpreter and lists any outcome
  module that ended up in ``sys.modules`` (catches indirect imports through helpers).
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys
from typing import Dict, Iterable, List, Set

from ..config import REPO_ROOT

FORBIDDEN_NAMES = ('load_events', 'load_passes', 'extract_events')
OUTCOME_MODULE_MARKERS = ('outcome',)


def names_in(path: Path) -> Set[str]:
    tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    names: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.add(node.module or '')
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def static_violations(files: Iterable[Path]) -> Dict[str, List[str]]:
    out = {}
    for f in files:
        bad = sorted(n for n in names_in(f)
                     if any(k in n.lower() for k in OUTCOME_MODULE_MARKERS) or n in FORBIDDEN_NAMES)
        if bad:
            out[str(f)] = bad
    return out


def runtime_violations(modules: Iterable[str]) -> List[str]:
    """Outcome modules loaded after importing ``modules`` in a clean interpreter."""
    code = ('import importlib, json, sys\n'
            f'for m in {list(modules)!r}: importlib.import_module(m)\n'
            'print(json.dumps(sorted(k for k in sys.modules if "outcome" in k.lower())))\n')
    res = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, cwd=str(REPO_ROOT))
    if res.returncode != 0:
        raise RuntimeError(res.stderr[-2000:])
    return json.loads(res.stdout.strip().splitlines()[-1])
