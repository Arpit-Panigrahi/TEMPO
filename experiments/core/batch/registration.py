"""Registered-run preflight: everything is checked **before** a module's code is imported or run.

A registered module package carries ``registration.json`` next to its code::

    {"freeze": ["results/<plan>.md", "results/<frozen config>.json", "<module dir>/plan.md", ...],
     "approved_params": {}, "matches": ["metrica_game_2", ...]}

``preflight(entry, params, matches)`` locates the package by path on ``sys.path`` without executing
it or any parent package, then requires, in order:

1. ``registration.json`` exists and lists a valid manifest (``devmode.validate_manifest``), which
   must include the module's own ``plan.md``;
2. the queue's params equal ``approved_params`` exactly (a sample override or any other unapproved
   parameter is refused here, not discovered at report time), and the queue's matches are exactly
   the registered ``matches`` cohort;
3. the content-hash freeze check (``guards.freeze``) on the manifest, ``registration.json``, the
   module directory and the module's **resolved import closure** (every repository source file the
   module's code can import, at module level or inside functions, plus the parent package
   initialisers), together with the default shared dependencies.

Only then does the runner import the module. After import it checks the module object declares the
same manifest and code directory (``verify_loaded``). ``recheck()`` repeats the freeze check when
the runner enters the outcome stage. Only a ``Registration`` returned by ``preflight`` in this process
is accepted for outcome access (``issued``).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import sys
from typing import Dict, Mapping, Optional, Set, Tuple

from ..config import REPO_ROOT
from ..guards import freeze as Fz
from ..guards import isolation as Iso
from ..guards.devmode import validate_manifest

REGISTRATION = 'registration.json'


class RegistrationError(Fz.NotFrozen):
    pass


def _repo_of(path: Path) -> Path:
    res = subprocess.run(['git', '-C', str(path), 'rev-parse', '--show-toplevel'], capture_output=True, text=True)
    if res.returncode != 0:
        raise RegistrationError(f'{path} is not inside a git repository')
    return Path(res.stdout.strip()).resolve()


def locate(entry: str) -> Path:
    """Package directory of ``entry`` found by path on ``sys.path``; nothing (not even a parent
    package initialiser) is executed. ``verify_loaded`` later checks the imported module is this one."""
    parts = str(entry).split('.')
    if not all(p.isidentifier() for p in parts):
        raise RegistrationError(f'{entry}: not a module path')
    for base in sys.path:
        d = (Path(base) if base else Path.cwd()).joinpath(*parts)
        if (d / '__init__.py').is_file():
            return d.resolve()
        if d.with_suffix('.py').is_file():
            break
    raise RegistrationError(f'{entry}: a registered module must be a package directory on sys.path')


def import_closure(pkg_dir: Path, repo: Path) -> Tuple[Path, ...]:
    """Every repository source file reachable by import from the package (any import site)."""
    files: Set[Path] = set()
    queue = sorted(pkg_dir.rglob('*.py'))
    seen: Set[str] = set()
    while queue:
        f = Path(queue.pop()).resolve()
        if f in files or '__pycache__' in f.parts:
            continue
        files.add(f)
        mod = Iso.module_name(f, repo)
        for name in Iso.imports_in(f, mod if f.name != '__init__.py' else (mod or '') + '.__init__'):
            parts = name.split('.')
            for i in range(1, len(parts) + 1):            # parent package initialisers run too
                sub = '.'.join(parts[:i])
                if sub in seen:
                    continue
                seen.add(sub)
                mf = Iso.module_file(sub, repo)
                if mf is not None:
                    queue.append(mf)
    return tuple(sorted(p for p in files if p.is_relative_to(repo)))


@dataclass(frozen=True)
class Registration:
    name: str
    entry: str
    repo: Path
    code_dir: Path
    freeze_paths: Tuple[Path, ...]
    params: Tuple[Tuple[str, str], ...]
    closure: Tuple[Path, ...]
    frozen: Tuple[Tuple[str, str], ...]
    matches: Tuple[str, ...] = ()

    def recheck(self) -> Dict[str, str]:
        now = _freeze(self.repo, self.freeze_paths, self.code_dir, self.closure)
        if tuple(sorted(now.items())) != self.frozen:
            raise Fz.NotFrozen(f'{self.name}: files changed since the preflight freeze check')
        return now

    def verify_loaded(self, module) -> None:
        declared = {Path(p).resolve() for p in module.freeze_paths}
        if declared != set(self.freeze_paths) - {self.code_dir / REGISTRATION}:
            raise RegistrationError(f'{self.name}: module.freeze_paths differ from {REGISTRATION}')
        if module.code_dir is None or Path(module.code_dir).resolve() != self.code_dir:
            raise RegistrationError(f'{self.name}: module.code_dir differs from the registered package')


def _freeze(repo, paths, code_dir, closure) -> Dict[str, str]:
    deps = list(closure)
    if repo == Path(REPO_ROOT).resolve():
        deps += [REPO_ROOT / d for d in Fz.DEFAULT_DEPENDENCIES]
    return Fz.check_module(paths, code_dir, repo, deps)


def _canon(params: Optional[Mapping[str, object]]) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted((str(k), json.dumps(v, sort_keys=True)) for k, v in dict(params or {}).items()))


_PREFLIGHTED: Dict[int, 'Registration'] = {}


def issued(registration) -> bool:
    """True only for a Registration that ``preflight`` returned in this process."""
    return type(registration) is Registration and _PREFLIGHTED.get(id(registration)) is registration


def preflight(entry: str, params: Optional[Mapping[str, object]] = None, matches=None) -> Registration:
    pkg = locate(entry)
    repo = _repo_of(pkg)
    reg_path = pkg / REGISTRATION
    if not reg_path.is_file():
        raise RegistrationError(f'{entry}: no {REGISTRATION}; a registered module must declare its manifest')
    try:
        reg = json.loads(reg_path.read_text(encoding='utf-8'))
    except ValueError as exc:
        raise RegistrationError(f'{entry}: invalid {REGISTRATION}: {exc}') from None
    if not isinstance(reg, dict) or not isinstance(reg.get('freeze'), list):
        raise RegistrationError(f'{entry}: {REGISTRATION} needs a "freeze" list')
    paths = validate_manifest([repo / p for p in reg['freeze']], repo)
    if pkg / 'plan.md' not in paths:
        raise RegistrationError(f'{entry}: the manifest must include the module plan {pkg / "plan.md"}')
    approved = reg.get('approved_params', {})
    if _canon(params) != _canon(approved):
        raise RegistrationError(f'{entry}: queue params {dict(params or {})} are not the approved params {approved}')
    cohort = reg.get('matches')
    if not isinstance(cohort, list) or not cohort:
        raise RegistrationError(f'{entry}: {REGISTRATION} needs the approved "matches" cohort')
    if matches is None or sorted(map(str, matches)) != sorted(map(str, cohort)) or len(set(matches)) != len(matches):
        raise RegistrationError(f'{entry}: queue matches {list(matches or [])} are not the approved cohort {cohort}')
    paths = tuple(paths) + (reg_path.resolve(),)
    closure = import_closure(pkg, repo)
    frozen = _freeze(repo, paths, pkg, closure)
    out = Registration(name=str(reg.get('name') or pkg.name), entry=entry, repo=repo, code_dir=pkg,
                       freeze_paths=paths, params=_canon(params), closure=closure,
                       frozen=tuple(sorted(frozen.items())), matches=tuple(sorted(map(str, cohort))))
    _PREFLIGHTED[id(out)] = out
    return out
