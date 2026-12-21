"""Feature-phase filesystem denial: while a module's feature callback runs, the option cache roots,
the post-outcome namespace and the batch state (artifacts, labels, logs) are unreachable.

A process-wide audit hook (installed once; inert outside ``deny``) refuses ``open``, ``os.listdir``,
``os.scandir`` (``Path.iterdir`` / ``os.walk``), ``glob.glob`` and the common rename / copy / remove
events on any path whose real location (junctions and symlinks resolved) is inside a denied root.
It complements, not replaces, the scoped option view: the runner hands features detached values, so
they never need those roots. In-process code could still bypass an audit hook deliberately; this is
a hard stop for accidental and casual access, not a sandbox.
"""
from __future__ import annotations

from contextlib import contextmanager
import os
import sys
import threading
from typing import Iterable, Iterator, Tuple

_EVENTS = {'open', 'os.listdir', 'os.scandir', 'glob.glob', 'glob.glob/2', 'os.rename', 'os.replace',
           'os.remove', 'os.rmdir', 'os.mkdir', 'shutil.copyfile', 'shutil.copytree', 'shutil.rmtree'}
_DENY: Tuple[str, ...] = ()
_state = threading.local()
_installed = False


def real(path) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


def _inside(rp: str, root: str) -> bool:
    return rp == root or rp.startswith(root.rstrip(os.sep) + os.sep)


def _target(event: str, args) -> object:
    if not args:
        return None
    p = args[0]
    if event.startswith('glob.glob') and isinstance(p, (str, bytes)):
        p = os.fsdecode(p)
        cut = min([i for i, ch in enumerate(p) if ch in '*?['] or [len(p)])
        p = os.path.dirname(p[:cut]) or '.'
    return p


def _hook(event: str, args) -> None:
    if not _DENY or event not in _EVENTS or getattr(_state, 'busy', False):
        return
    p = _target(event, args)
    if p is None or isinstance(p, int):
        return
    _state.busy = True
    try:
        rp = real(p)
    except (TypeError, ValueError, OSError):
        return
    finally:
        _state.busy = False
    for root in _DENY:
        if _inside(rp, root):
            raise PermissionError(f'feature stage may not access {os.fsdecode(p)!r} ({event}): '
                                  'option caches, post-outcome sets and batch state are denied here')


def _install() -> None:
    global _installed
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True


@contextmanager
def deny(roots: Iterable) -> Iterator[None]:
    """Deny every path under ``roots`` (resolved) for the duration of the block."""
    global _DENY
    _install()
    prev = _DENY
    _DENY = tuple(sorted(set(prev) | {real(r) for r in roots}))
    try:
        yield
    finally:
        _DENY = prev


def check_distinct(a, b) -> None:
    """Two cache namespaces must be physically separate (no junction / symlink aliasing, no nesting)."""
    ra, rb = real(a), real(b)
    if _inside(ra, rb) or _inside(rb, ra):
        raise PermissionError(f'cache namespaces alias each other: {a} -> {ra}, {b} -> {rb}')


__all__ = ['deny', 'check_distinct', 'real']
