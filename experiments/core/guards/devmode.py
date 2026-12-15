"""Dev mode: who may join outcomes on which match.

* ``dev_access()`` allows outcomes **only on the development match** (``metrica_game_1``).
* ``registered_access(...)`` runs the freeze check and, if it passes, issues an access that also
  allows the nine evaluation matches. Only the batch runner calls it for a registered run.
* Every outcome entry point calls ``require(access, match_id)`` first. Anything else (no access, a
  dev access on an evaluation match, an access object built by hand) raises ``OutcomeAccessError``.

An issued access carries a random token recorded in this process; a hand-built object does not
have one, so it cannot pass ``require``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import secrets
from typing import Dict, Iterable, Optional

from ..config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT

_ISSUED: Dict[str, str] = {}


class OutcomeAccessError(PermissionError):
    pass


@dataclass(frozen=True)
class OutcomeAccess:
    mode: str                                   # 'dev' or 'registered'
    module: str
    frozen: Dict[str, str] = field(default_factory=dict)
    token: str = ''

    def allows(self, match_id: str) -> bool:
        if _ISSUED.get(self.token) != self.mode or not self.token:
            return False
        if match_id == DEV_MATCH:
            return True
        return self.mode == 'registered' and match_id in EVAL_MATCHES


def _issue(mode: str, module: str, frozen: Dict[str, str]) -> OutcomeAccess:
    tok = secrets.token_hex(16)
    _ISSUED[tok] = mode
    return OutcomeAccess(mode=mode, module=module, frozen=dict(frozen), token=tok)


def dev_access(module: str = 'dev') -> OutcomeAccess:
    """Outcomes on the development match only (Game 1); never on an evaluation match."""
    return _issue('dev', module, {})


def registered_access(module: str, freeze_paths: Iterable[Path], code_dir: Optional[Path] = None,
                      repo: Path = REPO_ROOT) -> OutcomeAccess:
    """Run the freeze check (NotFrozen propagates) and issue a registered-run access."""
    from .freeze import check_module
    frozen = check_module(freeze_paths, code_dir, repo)
    return _issue('registered', module, frozen)


def require(access: Optional[OutcomeAccess], match_id: str) -> None:
    if access is None or not isinstance(access, OutcomeAccess):
        raise OutcomeAccessError(f'outcomes for {match_id}: no outcome access (dev mode allows {DEV_MATCH} only)')
    if not access.allows(match_id):
        if access.mode == 'dev' and _ISSUED.get(access.token) == 'dev':
            raise OutcomeAccessError(f'outcomes for {match_id} refused: dev mode allows only the development '
                                     f'match {DEV_MATCH}; evaluation matches need a registered run')
        raise OutcomeAccessError(f'outcomes for {match_id} refused: access {access.mode!r} for {access.module!r} '
                                 'was not issued by a registered run')
