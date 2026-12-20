"""Import isolation: outcome-free code (moments, options, features) can never reach outcome code.

Three checks, all usable by any module's tests:

* ``static_violations(files)``: AST scan of each file **and, transitively, of every repository module
  it imports**. Imports anywhere in the scanned files count: module level, inside functions,
  ``importlib.import_module('...')`` and ``__import__('...')`` with a literal name. For the scanned
  files themselves, references to event / pass loaders (``load_events``, ``load_passes``,
  ``extract_one``, ``pass_table`` ...) are violations too. For repository modules reached through
  them, only module-level imports are followed (what importing them executes).
* ``runtime_violations(modules, call=None)``: in a fresh interpreter, installs an import hook that
  refuses every forbidden module and an audit hook that refuses opening event or pass files, then
  imports ``modules`` and optionally runs ``call`` (``"pkg.mod:function"``). It returns every
  attempt, so a lazy import through a helper shows up as soon as the helper runs.

Forbidden: any module whose name contains ``outcome``, the legacy label/outcome/run modules of P3,
P3b, P5 and P6, the V2 pass and event loaders, and the ingest step. Forbidden files: P3's
``*_passes.json`` (the pass table), ``*_events*`` / ``events_raw`` provider files, Metrica event CSV
or JSON, and the P3b event cache.

``experiments.p3_pass_robustness.extract`` is imported by the legacy P3b feature code for its
``Tracking`` dataclass, so the module itself cannot be forbidden without editing P3b; its pass
loaders are covered by the name check and the file audit instead.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys
from typing import Dict, Iterable, List, Optional, Set, Tuple

from ..config import REPO_ROOT

FORBIDDEN_NAMES = ('load_events', 'load_passes', 'extract_events', 'extract_one', 'extract_all', 'pass_table',
                   'read_events', 'rows_as_dicts')
OUTCOME_MARKERS = ('outcome',)
FORBIDDEN_MODULES = (
    'experiments.core.outcomes', 'experiments.core.ingest',
    'experiments.p3_pass_robustness.dataset', 'experiments.p3_pass_robustness.labelrun',
    'experiments.p3_pass_robustness.run', 'experiments.p3_pass_robustness.calibrate',
    'experiments.p3_pass_robustness.secondary', 'experiments.p3_pass_robustness.report',
    'experiments.p3b_moments.outcomes', 'experiments.p3b_moments.dataset', 'experiments.p3b_moments.run',
    'experiments.p3b_moments.calibrate', 'experiments.p3b_moments.secondary', 'experiments.p3b_moments.report',
    'experiments.p3b_moments.moments',
    'experiments.p5_pressing.outcomes', 'experiments.p5_pressing.dataset', 'experiments.p5_pressing.run',
    'experiments.p5_pressing.report', 'experiments.p5_pressing.evaluate', 'experiments.p5_pressing.mechanism',
    'experiments.p6_breakdowns.outcomes', 'experiments.p6_breakdowns.dataset', 'experiments.p6_breakdowns.run',
    'experiments.p6_breakdowns.calibrate', 'experiments.p6_breakdowns.report', 'experiments.p6_breakdowns.evaluate',
    'experiments.p6_breakdowns.inplay',
    'v2.data.matches', 'v2.data.passes', 'v2.data.providers', 'v2.contracts.events',
)
FORBIDDEN_FILE_MARKERS = ('_passes.json', 'events_raw', '_events', 'rawevents', 'event_data', 'events.json',
                          'p3b_events')


def forbidden_module(name: str) -> bool:
    n = name.lower()
    if any(k in n for k in OUTCOME_MARKERS):
        return True
    return any(name == f or name.startswith(f + '.') for f in FORBIDDEN_MODULES)


def forbidden_file(path: str) -> bool:
    p = str(path).replace('\\', '/').lower()
    name = p.rsplit('/', 1)[-1]
    if name.endswith(('.py', '.pyc', '.pyd', '.dll', '.so')):
        return False
    return any(k in name for k in FORBIDDEN_FILE_MARKERS)


def _resolve_from(node: ast.ImportFrom, module: Optional[str]) -> str:
    if not node.level:
        return node.module or ''
    base = (module or '').split('.')
    pkg = base[:len(base) - node.level] if len(base) >= node.level else []
    return '.'.join(pkg + ([node.module] if node.module else []))


def imports_in(path: Path, module: Optional[str] = None, top_level_only: bool = False) -> Set[str]:
    """Imported module names (absolute) in ``path``; with ``top_level_only`` only executed-on-import ones."""
    tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    out: Set[str] = set()
    nodes = _top_level(tree) if top_level_only else ast.walk(tree)
    for node in nodes:
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from(node, module)
            out.add(base)
            out.update(f'{base}.{a.name}' for a in node.names if a.name != '*')
        elif isinstance(node, ast.Call) and not top_level_only:
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else ''
            if name in ('import_module', '__import__') and node.args and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str):
                out.add(node.args[0].value)
    return out


def _top_level(tree: ast.Module):
    """Statements executed on import (module body, including if/try blocks, not function bodies)."""
    stack = list(tree.body)
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.ClassDef):
            stack.extend(n for n in node.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
            continue
        stack.extend(ast.iter_child_nodes(node))


def names_in(path: Path) -> Set[str]:
    """Attribute and bare names referenced in ``path`` (for the loader-name check)."""
    tree = ast.parse(Path(path).read_text(encoding='utf-8'))
    out: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            out.add(node.attr)
        elif isinstance(node, ast.Name):
            out.add(node.id)
        elif isinstance(node, ast.ImportFrom):
            out.update(a.name for a in node.names)
    return out


def module_file(name: str, root: Path = REPO_ROOT) -> Optional[Path]:
    for base in (root, root / 'src'):
        p = base.joinpath(*name.split('.'))
        if (p / '__init__.py').is_file():
            return p / '__init__.py'
        if p.with_suffix('.py').is_file():
            return p.with_suffix('.py')
    return None


def module_name(path: Path, root: Path = REPO_ROOT) -> Optional[str]:
    path = Path(path).resolve()
    for base in (root / 'src', root):
        try:
            rel = path.relative_to(base.resolve())
        except ValueError:
            continue
        parts = list(rel.with_suffix('').parts)
        if parts and parts[-1] == '__init__':
            parts = parts[:-1]
        return '.'.join(parts)
    return None


def static_violations(files: Iterable[Path], root: Path = REPO_ROOT) -> Dict[str, List[str]]:
    """{file: [violations]}; a violation reached transitively reads ``module <- importer``."""
    out: Dict[str, List[str]] = {}
    for f in files:
        f = Path(f)
        bad: List[str] = sorted(n for n in names_in(f) if n in FORBIDDEN_NAMES)
        own = module_name(f, root)
        seen: Set[str] = set()
        queue: List[Tuple[str, str, bool]] = [(m, own or str(f), False) for m in imports_in(f, own)]
        while queue:
            name, via, _ = queue.pop()
            if name in seen:
                continue
            seen.add(name)
            parts = name.split('.')
            for i in range(1, len(parts)):                    # importing a.b.c runs a/__init__ and a/b/__init__
                queue.append(('.'.join(parts[:i]), via, True))
            if forbidden_module(name) or name.rsplit('.', 1)[-1] in FORBIDDEN_NAMES:
                bad.append(name if via == (own or str(f)) else f'{name} <- {via}')
                continue
            if name.endswith('.load_tracking') and 'p3_pass_robustness.extract' in name:
                bad.append(f'{name} <- {via}')
                continue
            mf = module_file(name, root)
            if mf is None:
                continue
            for sub in imports_in(mf, name if mf.name != '__init__.py' else name + '.__init__', top_level_only=name.startswith(('experiments.p3', 'experiments.p5', 'experiments.p6', 'v2.', 'v3.', 'tempo.'))):
                queue.append((sub, name, True))
        if bad:
            out[str(f)] = sorted(set(bad))
    return out


_RUNTIME = r'''
import importlib, importlib.abc, json, sys
cfg = json.loads(sys.argv[1])
sys.path[:0] = cfg['paths']
from experiments.core.guards import isolation as I
hits = []

class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if I.forbidden_module(name):
            hits.append('import ' + name)
            raise ImportError('isolation: ' + name + ' is forbidden in outcome-free code')
        return None

def audit(event, args):
    if event == 'open' and args and isinstance(args[0], (str, bytes)):
        p = args[0].decode(errors='replace') if isinstance(args[0], bytes) else args[0]
        if I.forbidden_file(p):
            hits.append('open ' + p)
            raise PermissionError('isolation: opening ' + p + ' is forbidden in outcome-free code')

already = sorted(k for k in sys.modules if I.forbidden_module(k))
sys.meta_path.insert(0, Deny())
sys.addaudithook(audit)
error = None
try:
    for m in cfg['modules']:
        importlib.import_module(m)
    if cfg['call']:
        mod, _, fn = cfg['call'].partition(':')
        getattr(importlib.import_module(mod), fn)()
except BaseException as exc:
    error = type(exc).__name__ + ': ' + str(exc)
loaded = sorted(k for k in sys.modules if I.forbidden_module(k))
print('ISOLATION ' + json.dumps({'hits': hits, 'loaded': loaded, 'already': already, 'error': error}))
'''


def runtime_report(modules: Iterable[str], call: Optional[str] = None, env: Optional[dict] = None,
                   timeout_s: float = 900) -> Dict[str, object]:
    """Run the import + file guard in a fresh interpreter: {'hits', 'loaded', 'already', 'error'}."""
    cfg = {'paths': [str(REPO_ROOT), str(REPO_ROOT / 'src')], 'modules': list(modules), 'call': call}
    res = subprocess.run([sys.executable, '-B', '-c', _RUNTIME, json.dumps(cfg)], capture_output=True, text=True,
                         cwd=str(REPO_ROOT), env=env, timeout=timeout_s)
    line = [ln for ln in res.stdout.splitlines() if ln.startswith('ISOLATION ')]
    if not line:
        raise RuntimeError(f'isolation probe failed (rc {res.returncode}): {res.stderr[-3000:]}')
    return json.loads(line[-1][len('ISOLATION '):])


def runtime_violations(modules: Iterable[str], call: Optional[str] = None, env: Optional[dict] = None) -> List[str]:
    """Every refused import / file open, plus forbidden modules loaded at all (empty = isolated)."""
    r = runtime_report(modules, call, env)
    if r['error'] and not r['hits']:
        raise RuntimeError(f"isolation probe failed: {r['error']}")
    out = list(r['hits']) + [m for m in r['loaded'] if f'import {m}' not in r['hits']]
    return sorted(set(out))
