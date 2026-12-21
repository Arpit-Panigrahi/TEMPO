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

Unforgeable within the process: ``_issue`` stores **the issued object itself** in a module-private
registry keyed by a secret nonce, together with what it allows. ``require`` (not a method of the
object, so a subclass cannot override it) accepts only that exact object (``type(...) is
OutcomeAccess`` and identity ``is`` the registered one) and reads the allowed matches from the
registry, never from the object. A hand-built object, a subclass, or a copy (``copy.copy``,
``dataclasses.replace``, pickling) fails. The runner issues registered access only when it enters
the outcome stage, after re-running the freeze check. Module code runs in the same process, so this
guards against mistakes and casual misuse, not against code that deliberately reaches into the
registry.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import secrets
from typing import Dict, Optional, Sequence, Tuple

from ..config import DEV_MATCH, EVAL_MATCHES, REPO_ROOT

_ISSUED: Dict[str, Tuple['OutcomeAccess', str, Tuple[str, ...]]] = {}   # nonce -> (object, mode, allowed matches)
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
        return _allowed(self, match_id)

    def __reduce__(self):                        # an access never survives pickling (artifacts, workers)
        raise TypeError('OutcomeAccess cannot be pickled or copied')

    def __copy__(self):
        raise TypeError('OutcomeAccess cannot be copied')

    def __deepcopy__(self, memo):
        raise TypeError('OutcomeAccess cannot be copied')


def _record(access) -> Optional[Tuple['OutcomeAccess', str, Tuple[str, ...]]]:
    if type(access) is not OutcomeAccess:
        return None
    rec = _ISSUED.get(object.__getattribute__(access, 'token') or '')
    return rec if rec is not None and rec[0] is access else None


def _allowed(access, match_id: str) -> bool:
    rec = _record(access)
    return rec is not None and match_id in rec[2]


def _issue(mode: str, module: str, frozen: Dict[str, str], matches: Sequence[str]) -> OutcomeAccess:
    tok = secrets.token_hex(32)
    allowed = tuple(matches)
    acc = OutcomeAccess(mode=mode, module=module, frozen=dict(frozen), token=tok, matches=allowed)
    _ISSUED[tok] = (acc, mode, allowed)
    return acc


def revoke(access) -> None:
    """Forget an issued access (the runner revokes registered access when its outcome stage ends)."""
    rec = _record(access)
    if rec is not None:
        _ISSUED.pop(access.token, None)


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


def _registered_access(module, matches: Sequence[str], registration=None) -> OutcomeAccess:
    """Runner-only issuance at the start of the outcome stage.

    ``registration`` is the ``batch.registration.Registration`` the runner checked **before importing
    the module**; the freeze check is run again here so the bytes are still the approved ones.
    """
    from .freeze import NotFrozen
    from ..batch.registration import issued
    if registration is None or not issued(registration):
        raise NotFrozen('registered run refused: no registration from this process\'s preflight for this module')
    if registration.name != module.name:
        raise NotFrozen(f'registered run refused: registration is for {registration.name!r}, not {module.name!r}')
    paths = validate_manifest(registration.freeze_paths, registration.repo)
    ms = validate_matches(matches)
    if tuple(sorted(ms)) != registration.matches:
        raise NotFrozen(f'registered run refused: matches {list(ms)} are not the registered cohort')
    frozen = registration.recheck()
    if not paths or not frozen:
        raise NotFrozen('registered run refused: empty freeze record')
    return _issue('registered', module.name, frozen, ms)


def require(access: Optional[OutcomeAccess], match_id: str) -> None:
    if access is None:
        raise OutcomeAccessError(f'outcomes for {match_id}: no outcome access (dev mode allows {DEV_MATCH} only)')
    rec = _record(access)
    if rec is None:
        raise OutcomeAccessError(f'outcomes for {match_id} refused: this access object was not issued by this '
                                 'process (hand-built, subclassed, copied or revoked)')
    if match_id in rec[2]:
        return
    if rec[1] == 'dev':
        raise OutcomeAccessError(f'outcomes for {match_id} refused: dev mode allows only the development '
                                 f'match {DEV_MATCH}; evaluation matches need a registered run')
    raise OutcomeAccessError(f'outcomes for {match_id} refused: not in the registered match set of this run')


TEST_ACCESS_ENV = 'TEMPO_TEST_REGISTERED_ACCESS'
TEST_MODE = 'registered_test'


def registered_access_for_tests(module: str, matches: Sequence[str]) -> OutcomeAccess:
    """A registered-mode access for module outcome tests on **synthetic or fixture tracking only**.

    It can never reach real data: every real loader (``outcomes.events``) refuses mode
    ``registered_test`` (``require_real_data``) and the outcome join refuses it on any tracking whose
    provider is not ``synthetic``. It is issued only inside a running pytest test that opted in with
    ``TEMPO_TEST_REGISTERED_ACCESS=1``; the batch runner never issues or accepts it.

    The pytest / environment checks are a **convention** (plain Python can satisfy them); the safety
    property is the real-data denial above, which holds however the access was obtained.
    """
    import os
    import sys
    if not (os.environ.get('PYTEST_CURRENT_TEST') and '_pytest.runner' in sys.modules
            and os.environ.get(TEST_ACCESS_ENV) == '1'):
        raise OutcomeAccessError('registered_access_for_tests is available only inside a pytest test that sets '
                                 f'{TEST_ACCESS_ENV}=1')
    return _issue(TEST_MODE, str(module), {'<test>': 'synthetic data only'}, validate_matches(matches) + (DEV_MATCH,))


def is_test_access(access) -> bool:
    rec = _record(access)
    return rec is not None and rec[1] == TEST_MODE


def require_real_data(access: Optional[OutcomeAccess], match_id: str) -> None:
    """``require`` for a loader of real outcome data (events, passes): test-mode access is refused."""
    require(access, match_id)
    if is_test_access(access):
        raise OutcomeAccessError(f'outcomes for {match_id} refused: test-mode access never reads real outcome data')
