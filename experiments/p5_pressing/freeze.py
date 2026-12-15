"""The run refuses unless the P5 plan and the P3b frozen config are committed and unchanged."""
from __future__ import annotations

from pathlib import Path
import subprocess
from typing import Dict, Sequence

from .paths import FROZEN_PATH, PLAN_PATH, REPO_ROOT


class NotFrozen(RuntimeError):
    pass


def committed(path: Path, repo: Path = REPO_ROOT) -> str:
    """Full SHA of the last commit touching ``path``; raises NotFrozen if untracked or modified."""
    rel = path.resolve().relative_to(repo.resolve()).as_posix()
    git = ['git', '-C', str(repo)]
    if subprocess.run(git + ['ls-files', '--error-unmatch', rel], capture_output=True).returncode != 0:
        raise NotFrozen(f'{rel} is not committed')
    if subprocess.run(git + ['diff', '--quiet', 'HEAD', '--', rel], capture_output=True).returncode != 0:
        raise NotFrozen(f'{rel} differs from HEAD: commit it first')
    return subprocess.run(git + ['log', '-1', '--format=%H', '--', rel], check=True, capture_output=True,
                          text=True).stdout.strip()


def check(paths: Sequence[Path] = (PLAN_PATH, FROZEN_PATH), repo: Path = REPO_ROOT) -> Dict[str, str]:
    return {p.name: committed(p, repo) for p in paths}
