"""Cross-process exclusive locks held by the operating system.

``exclusive(path)`` opens ``path`` and takes a kernel lock on it (``msvcrt.locking`` on Windows,
``fcntl.flock`` elsewhere). Taking the lock is one atomic system call, so there is no window between
"check" and "create", and nothing to clean up: the kernel releases the lock when the holder closes
the file **or dies**, so a killed run never leaves a stale lock and a stale lock can never be taken
over while its owner is alive. The lock file is never deleted (deleting it would let two processes
lock two different files). Who holds it is written to ``<path>.owner`` for messages only; it is
never used to decide anything.

``rton_lock()`` guards every RTON-heavy stage machine-wide: it lives at
``TEMPO_DATA_DIR/cache/core/rton.lock`` whatever ``TEMPO_CORE_CACHE_DIR`` says, so two cache roots
cannot run option sets at the same time. ``TEMPO_RTON_LOCK`` names another file (tests only).
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import time
from typing import Iterator, Optional

RTON_LOCK_ENV = 'TEMPO_RTON_LOCK'


class LockBusy(RuntimeError):
    pass


def _try_lock(fd: int) -> bool:
    if os.name == 'nt':
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fd: int) -> None:
    if os.name == 'nt':
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_UN)


def owner(path: Path) -> Optional[dict]:
    """Last recorded holder (informational only)."""
    try:
        return json.loads(Path(str(path) + '.owner').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


@contextmanager
def exclusive(path: Path, purpose: str, wait_s: float = 0.0, poll_s: float = 0.5) -> Iterator[Path]:
    """Hold ``path`` exclusively; LockBusy if another process still holds it after ``wait_s``."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        deadline = time.time() + wait_s
        while not _try_lock(fd):
            if time.time() >= deadline:
                who = owner(path) or {}
                raise LockBusy(f'{path.name} is held by another process (last recorded: pid {who.get("pid")}, '
                               f'{who.get("purpose")}, since {who.get("since")})')
            time.sleep(poll_s)
        try:
            Path(str(path) + '.owner').write_text(json.dumps(
                {'pid': os.getpid(), 'purpose': purpose, 'since': time.strftime('%Y-%m-%d %H:%M:%S')}),
                encoding='utf-8')
        except OSError:
            pass
        try:
            yield path
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def rton_lock_path() -> Path:
    env = os.environ.get(RTON_LOCK_ENV, '').strip()
    if env:
        return Path(env)
    from v2.data.sources import data_dir
    return data_dir() / 'cache' / 'core' / 'rton.lock'


def rton_lock(purpose: str, wait_s: float = 0.0):
    return exclusive(rton_lock_path(), purpose, wait_s)
