"""Test-only: inject a Registration into this process's preflight registry (pytest fixtures only).

Production code has no test issuer; outcome access always needs a Registration that ``preflight``
returned, so tests that exercise ``_registered_access`` register a fixture one here."""
from pathlib import Path

from experiments.core.batch import registration as Rg


def injected(name, repo, paths, code_dir, matches, frozen=()):
    reg = Rg.Registration(name=name, entry=name, repo=Path(repo).resolve(), code_dir=Path(code_dir).resolve(),
                          freeze_paths=tuple(Path(p).resolve() for p in paths), params=(), closure=(),
                          frozen=tuple(sorted(dict(frozen).items())), matches=tuple(sorted(matches)))
    Rg._PREFLIGHTED[id(reg)] = reg
    return reg
