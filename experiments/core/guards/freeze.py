"""Freeze check: the bytes that run are the bytes that were committed (content hashes, not git status).

For a registered run every file is compared with the blob recorded in ``HEAD``'s tree:

* each **manifest file** (plan, configs) must be in ``HEAD`` and its working bytes must hash to the
  committed blob (``modified`` / ``removed`` / ``not committed`` otherwise);
* the **module code directory** and the **shared execution dependencies** (the core, the legacy
  experiment code it reuses, ``v3/rton``, ``src/tempo``, ``v2/data``; ``DEFAULT_DEPENDENCIES``) must match ``HEAD`` exactly:
  no tracked file modified or removed, and no extra file on disk, ignored files included (only
  ``__pycache__`` / ``.pytest_cache`` contents are skipped).

The working bytes are hashed directly (``blob <size>\\0<bytes>``, CRLF normalised to LF when the
committed blob has LF), so flags such as ``skip-worktree`` or ``assume-unchanged`` cannot hide an
edit and an equal mtime does not matter. The result maps each manifest file to its blob id and each
directory to a digest of its (path, blob) list; the batch runner binds it into the run identity.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from experiments.p5_pressing.freeze import NotFrozen  # noqa: F401  (re-exported)

from ..config import REPO_ROOT

SKIP_DIRS = ('__pycache__', '.pytest_cache', '.git')
# The code a module stage can execute: the core, the legacy experiment code it reuses, the RTON
# source packages the option backend imports (not v3/rton's acceptance evidence), src/tempo, v2/data.
DEFAULT_DEPENDENCIES = ('experiments/__init__.py', 'experiments/modules/__init__.py', 'experiments/core',
                        'experiments/p3_pass_robustness', 'experiments/p3b_moments', 'experiments/p5_pressing',
                        'experiments/p6_breakdowns', 'v3/rton/engine', 'v3/rton/integration', 'v3/rton/physics',
                        'src/tempo', 'v2/data')


def blob_id(data: bytes) -> str:
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def head_tree(repo: Path = REPO_ROOT) -> Dict[str, str]:
    """{posix path: blob id} for every file in HEAD."""
    res = subprocess.run(['git', '-C', str(repo), 'ls-tree', '-r', '-z', '--full-tree', 'HEAD'],
                         capture_output=True, check=False)
    if res.returncode != 0:
        raise NotFrozen(f'no committed tree in {repo}: {res.stderr.decode(errors="replace").strip()}')
    out = {}
    for entry in res.stdout.split(b'\0'):
        if not entry:
            continue
        meta, _, path = entry.partition(b'\t')
        mode, kind, sha = meta.split()
        if kind == b'blob':
            out[path.decode('utf-8')] = sha.decode()
    return out


def _matches(path: Path, sha: str) -> bool:
    data = path.read_bytes()
    if blob_id(data) == sha:
        return True
    return b'\r\n' in data and blob_id(data.replace(b'\r\n', b'\n')) == sha


def _rel(path: Path, repo: Path) -> str:
    return Path(path).resolve().relative_to(Path(repo).resolve()).as_posix()


def check(paths: Sequence[Path], repo: Path = REPO_ROOT, tree: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """{relative path: committed blob id} for every path; NotFrozen if one is uncommitted, removed or modified."""
    tree = head_tree(repo) if tree is None else tree
    out = {}
    for p in paths:
        rel = _rel(p, repo)
        if rel not in tree:
            raise NotFrozen(f'{rel} is not committed')
        full = Path(repo) / rel
        if not full.is_file():
            raise NotFrozen(f'{rel} was removed from the working tree')
        if not _matches(full, tree[rel]):
            raise NotFrozen(f'{rel} was modified since it was committed')
        out[rel] = tree[rel]
    return out


def _walk(directory: Path) -> List[Path]:
    out = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        out.extend(Path(root) / f for f in files)
    return out


def code_clean(directory: Path, repo: Path = REPO_ROOT, tree: Optional[Dict[str, str]] = None) -> str:
    """Digest of ``directory`` (a file or a directory) if it is exactly as committed, else NotFrozen."""
    tree = head_tree(repo) if tree is None else tree
    rel = _rel(directory, repo)
    full = Path(repo) / rel
    if full.is_file() or rel in tree:
        entries = [(rel, check([full], repo, tree)[rel])]
    else:
        prefix = '' if rel == '.' else rel + '/'
        tracked = {p: s for p, s in tree.items() if p.startswith(prefix)}
        if not tracked:
            raise NotFrozen(f'{rel} is not committed')
        on_disk = {_rel(f, repo) for f in _walk(full)} if full.is_dir() else set()
        added = sorted(on_disk - set(tracked))
        if added:
            raise NotFrozen(f'{rel} has files that are not committed (added): {added[:10]}')
        removed = sorted(set(tracked) - on_disk)
        if removed:
            raise NotFrozen(f'{rel} has committed files that are missing (removed): {removed[:10]}')
        modified = sorted(p for p, s in tracked.items() if not _matches(Path(repo) / p, s))
        if modified:
            raise NotFrozen(f'{rel} has files modified since they were committed: {modified[:10]}')
        entries = sorted(tracked.items())
    return hashlib.sha256('\n'.join(f'{p} {s}' for p, s in entries).encode()).hexdigest()


def check_module(freeze_paths: Iterable[Path], code_dir: Optional[Path] = None, repo: Path = REPO_ROOT,
                 dependencies: Optional[Sequence[Path]] = None) -> Dict[str, str]:
    """Freeze record for a registered run: manifest blobs, module code digest, dependency digests.

    ``dependencies`` defaults to ``DEFAULT_DEPENDENCIES`` for this repository (none for another repo).
    """
    repo = Path(repo)
    tree = head_tree(repo)
    out = check(list(freeze_paths), repo, tree)
    if code_dir is not None:
        out['<code> ' + _rel(code_dir, repo)] = code_clean(code_dir, repo, tree)
    if dependencies is None:
        dependencies = ([REPO_ROOT / d for d in DEFAULT_DEPENDENCIES]
                        if repo.resolve() == Path(REPO_ROOT).resolve() else [])
    for d in dependencies:
        out['<dep> ' + _rel(d, repo)] = code_clean(d, repo, tree)
    return out


def identity(record: Dict[str, str]) -> str:
    """One digest of a freeze record (bound into the batch run identity)."""
    return hashlib.sha256('\n'.join(f'{k} {v}' for k, v in sorted(record.items())).encode()).hexdigest()


def as_tuple(record: Dict[str, str]) -> Tuple[Tuple[str, str], ...]:
    return tuple(sorted(record.items()))
