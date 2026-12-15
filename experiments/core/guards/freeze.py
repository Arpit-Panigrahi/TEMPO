"""Freeze check: a module's plan, configs (and code, for a registered run) committed and unchanged.

``committed(path)`` is P5's check (the file is tracked and ``git diff HEAD`` is empty) and returns the
SHA of the last commit touching it. ``check_module`` adds the module's own directory: every tracked
file unchanged and no untracked Python file, so the code that runs is the code that was reviewed.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
from typing import Dict, Iterable, Sequence

from experiments.p5_pressing.freeze import NotFrozen, committed  # noqa: F401  (re-exported)

from ..config import REPO_ROOT


def check(paths: Sequence[Path], repo: Path = REPO_ROOT) -> Dict[str, str]:
    """{relative path: last commit SHA} for every path; NotFrozen if one is untracked or modified."""
    out = {}
    for p in paths:
        out[Path(p).resolve().relative_to(repo.resolve()).as_posix()] = committed(Path(p), repo)
    return out


def code_clean(directory: Path, repo: Path = REPO_ROOT) -> str:
    """HEAD SHA if ``directory`` has no modified tracked file and no untracked .py/.json/.md file."""
    rel = Path(directory).resolve().relative_to(repo.resolve()).as_posix()
    git = ['git', '-C', str(repo)]
    if subprocess.run(git + ['diff', '--quiet', 'HEAD', '--', rel], capture_output=True).returncode != 0:
        raise NotFrozen(f'{rel} has uncommitted changes')
    untracked = subprocess.run(git + ['ls-files', '--others', '--exclude-standard', '--', rel],
                               capture_output=True, text=True, check=True).stdout.split()
    bad = [u for u in untracked if u.endswith(('.py', '.json', '.md', '.yaml', '.yml'))]
    if bad:
        raise NotFrozen(f'{rel} has untracked files: {bad}')
    tracked = subprocess.run(git + ['ls-files', '--', rel], capture_output=True, text=True, check=True).stdout.split()
    if not tracked:
        raise NotFrozen(f'{rel} is not committed')
    return subprocess.run(git + ['rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()


def check_module(freeze_paths: Iterable[Path], code_dir: Path = None, repo: Path = REPO_ROOT) -> Dict[str, str]:
    """Freeze check for a registered run: plan + configs, and the module code directory if given."""
    out = check(list(freeze_paths), repo)
    if code_dir is not None:
        out['<code> ' + Path(code_dir).resolve().relative_to(repo.resolve()).as_posix()] = code_clean(code_dir, repo)
    return out
