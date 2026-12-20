"""Dev mode: who may join outcomes on which match. Fails closed.

* ``dev_access()`` allows outcomes **only on the development match** (``metrica_game_1``).
* ``_registered_access(module, matches)`` issues an access for a registered
  run, and only if **all** of these hold (anything else raises ``NotFrozen`` / ``OutcomeAccessError``):

  - the freeze manifest is a non-empty list of distinct files inside the repository, with at least
    one plan (``.md``) and one config (``.json`` / ``.yaml``); no manifest, an empty manifest or an
    invalid one is refused;
  - the module code directory is given, and every manifest file, the module code and the shared
    execution dependencies pass the content-hash freeze check (``guards.freeze``);
  - ``matches`` is a non-empty, duplicate-free list of evaluation matches. The access then allows
    exactly those matches and no others.

* Every outcome entry point calls ``require(access, match_id)`` first. Anything else (no access, a
  dev access on an evaluation match, a match outside the registered set, an access object built or
  edited by hand) raises ``OutcomeAccessError``.

An issued access carries a random token. What the token allows is recorded in this process when it
is issued, and ``require`` checks that record, not the fields of the object it is handed, so a
hand-built or modified object cannot widen its own access.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import secrets
from typing import Dict, Optional, Sequence, Tuple

from ..config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT

_ISSUED: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {}     # token -> (mode, module, allowed matches)
PLAN_SUFFIXES = ('.md',)
CONFIG_SUFFIXES = ('.json', '.yaml', '.yml')


class OutcomeAccessError(PermissionError):
    pass


@dataclass(frozen=True)
class OutcomeAccess:
    mode: str                                   # 'dev' or 'registered'
    module: str
    frozen: Dict[str, str] = field(default_factory=dict)
    token: str = ''
    matches: Tuple[str, ...] = ()

    def allows(self, match_id: str) -> bool:
        rec = _ISSUED.get(self.token) if self.token else None
        if rec is None or rec != (self.mode, self.module, tuple(self.matches)):
            return False
        return match_id in rec[2]


def _issue(mode: str, module: str, frozen: Dict[str, str], matches: Sequence[str]) -> OutcomeAccess:
    tok = secrets.token_hex(16)
    allowed = tuple(matches)
    _ISSUED[tok] = (mode, module, allowed)
    return OutcomeAccess(mode=mode, module=module, frozen=dict(frozen), token=tok, matches=allowed)


def dev_access(module: str = 'dev') -> OutcomeAccess:
    """Outcomes on the development match only (Game 1); never on an evaluation match."""
    return _issue('dev', module, {}, (DEV_MATCH,))


def validate_manifest(freeze_paths, repo: Path = REPO_ROOT) -> Tuple[Path, ...]:
    """The manifest as resolved paths; NotFrozen if it is missing, empty or invalid."""
    from .freeze import NotFrozen
    if freeze_paths is None or isinstance(freeze_paths, (str, bytes, Path)):
        raise NotFrozen('registered run refused: no freeze manifest (a list of plan and config files is required)')
    paths = tuple(Path(p) for p in freeze_paths)
    if not paths:
        raise NotFrozen('registered run refused: the freeze manifest is empty')
    root = Path(repo).resolve()
    out = []
    for p in paths:
        r = (p if p.is_absolute() else root / p).resolve()
        try:
            r.relative_to(root)
        except ValueError:
            raise NotFrozen(f'registered run refused: manifest file {p} is outside the repository') from None
        if not r.is_file():
            raise NotFrozen(f'registered run refused: manifest file {p} does not exist')
        out.append(r)
    if len(set(out)) != len(out):
        raise NotFrozen('registered run refused: the freeze manifest lists a file twice')
    if not any(p.suffix.lower() in PLAN_SUFFIXES for p in out):
        raise NotFrozen('registered run refused: the freeze manifest has no plan (.md)')
    if not any(p.suffix.lower() in CONFIG_SUFFIXES for p in out):
        raise NotFrozen('registered run refused: the freeze manifest has no config (.json / .yaml)')
    return tuple(out)


def validate_matches(matches) -> Tuple[str, ...]:
    if matches is None or isinstance(matches, str):
        raise OutcomeAccessError('registered run refused: no match list')
    ms = tuple(str(m) for m in matches)
    if not ms:
        raise OutcomeAccessError('registered run refused: empty match list')
    if len(set(ms)) != len(ms):
        raise OutcomeAccessError('registered run refused: duplicate matches')
    bad = [m for m in ms if m not in EVAL_MATCHES]
    if bad:
        raise OutcomeAccessError(f'registered run refused: not evaluation matches: {bad}')
    return ms


def _registered_access(module, matches: Sequence[str]) -> OutcomeAccess:
    """Runner-only issuance, bound to the selected module's complete declared manifest and matches."""
    from .freeze import NotFrozen, check_module
    paths = validate_manifest(module.freeze_paths, module.repo)
    if module.code_dir is None or not Path(module.code_dir).is_dir():
        raise NotFrozen('registered run refused: the module code directory is required')
    directory = Path(module.code_dir).resolve()
    local_plan = directory / 'plan.md'
    if local_plan not in paths or not any(p.parent == directory and p.suffix.lower() in CONFIG_SUFFIXES for p in paths):
        raise NotFrozen('registered run refused: manifest must include the selected module plan and config')
    ms = validate_matches(matches)
    frozen = check_module(paths, directory, module.repo)
    return _issue('registered', module.name, frozen, ms)


def require(access: Optional[OutcomeAccess], match_id: str) -> None:
    if access is None or not isinstance(access, OutcomeAccess):
        raise OutcomeAccessError(f'outcomes for {match_id}: no outcome access (dev mode allows {DEV_MATCH} only)')
    if access.allows(match_id):
        return
    rec = _ISSUED.get(access.token) if access.token else None
    if rec is None or rec != (access.mode, access.module, tuple(access.matches)):
        raise OutcomeAccessError(f'outcomes for {match_id} refused: access {access.mode!r} for {access.module!r} '
                                 'was not issued by this process (or was modified)')
    if rec[0] == 'dev':
        raise OutcomeAccessError(f'outcomes for {match_id} refused: dev mode allows only the development '
                                 f'match {DEV_MATCH}; evaluation matches need a registered run')
    raise OutcomeAccessError(f'outcomes for {match_id} refused: not in the registered match set of this run')
