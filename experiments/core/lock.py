"""Cross-process exclusive locks (a lock file holding the owner's pid).

``rton_lock()`` guards every RTON-heavy stage: the batch runner and any dev-mode ``ensure`` take it,
so two option-set computations never run at once on the machine. A lock whose pid is no longer
alive (a killed run) is stale and is taken over.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import time
from typing import Iterator, Optional

from .config import core_dir


class LockBusy(RuntimeError):
    pass


def _alive(pid: int) -> bool:
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:  # pragma: no cover - psutil missing
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def owner(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


@contextmanager
def exclusive(path: Path, purpose: str, wait_s: float = 0.0) -> Iterator[Path]:
    """Hold ``path`` exclusively; raise LockBusy if a live process holds it after ``wait_s``."""
    deadline = time.time() + wait_s
    while True:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            who = owner(path)
            if who is None or not _alive(int(who.get('pid', -1))):
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                continue
            if time.time() >= deadline:
                raise LockBusy(f'{path.name} is held by pid {who.get("pid")} ({who.get("purpose")})')
            time.sleep(1.0)
    with os.fdopen(fd, 'w', encoding='utf-8') as fh:
        json.dump({'pid': os.getpid(), 'purpose': purpose, 'since': time.strftime('%Y-%m-%d %H:%M:%S')}, fh)
    try:
        yield path
    finally:
        try:
            if (owner(path) or {}).get('pid') == os.getpid():
                path.unlink()
        except FileNotFoundError:
            pass


def rton_lock(purpose: str, wait_s: float = 0.0):
    return exclusive(core_dir() / 'rton.lock', purpose, wait_s)
