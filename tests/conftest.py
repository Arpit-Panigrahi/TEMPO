"""
Pytest session isolation for TEMPO.
Enforces isolation *at module load time* before any test module imports `app.server`:
- Sets TEMPO_ENV_FILE to an isolated temporary file.
- Scrubs inherited GEMINI_API_KEY / GOOGLE_API_KEY and sets non-secret test admin auth.
- Installs real-`.env` sentinel guards (open, Path.open, read/write text & bytes) at import time.
- Installs outbound network guards (urllib + non-loopback sockets) at import time and logs
  any unmocked attempt so swallowed exceptions in production code cannot cause false passes.
- Resets all shared in-memory singletons (including catalog cache/manifest) between tests.
"""

import atexit
import builtins
import contextlib
import os
import socket
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

import pytest

_TEST_TEMP_DIR = tempfile.TemporaryDirectory(prefix="tempo_pytest_isolated_")
atexit.register(_TEST_TEMP_DIR.cleanup)

TEST_ENV_FILE = (Path(_TEST_TEMP_DIR.name) / ".env.pytest").resolve()
TEST_ENV_FILE.write_text("", encoding="utf-8")
TEST_ADMIN_KEY = "tempo_pytest_admin_key_2026_isolated"

# Enforce isolated env BEFORE any test module or app.server import occurs.
os.environ["TEMPO_ENV_FILE"] = str(TEST_ENV_FILE)
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("GOOGLE_API_KEY", None)
os.environ["TEMPO_ADMIN_KEY"] = TEST_ADMIN_KEY

REAL_ENV_PATH = (ROOT_DIR / ".env").resolve()

_EXPECTED_NET_BLOCK_DEPTH = 0
_EXPECTED_ENV_SENTINEL_DEPTH = 0
UNMOCKED_NETWORK_ATTEMPTS: list[str] = []
REAL_ENV_ACCESS_ATTEMPTS: list[str] = []


class OutboundNetworkBlockedError(RuntimeError):
    """Raised when unmocked outbound network I/O is attempted during isolated tests."""


@contextlib.contextmanager
def allow_expected_network_block():
    """Marks intentional tests that directly verify the outbound network blocker."""
    global _EXPECTED_NET_BLOCK_DEPTH
    _EXPECTED_NET_BLOCK_DEPTH += 1
    try:
        yield
    finally:
        _EXPECTED_NET_BLOCK_DEPTH -= 1


@contextlib.contextmanager
def allow_expected_env_sentinel():
    """Marks intentional tests that directly verify the real-.env sentinel guard."""
    global _EXPECTED_ENV_SENTINEL_DEPTH
    _EXPECTED_ENV_SENTINEL_DEPTH += 1
    try:
        yield
    finally:
        _EXPECTED_ENV_SENTINEL_DEPTH -= 1


def _assert_not_real_env(candidate, op: str) -> None:
    if isinstance(candidate, (str, os.PathLike)):
        try:
            resolved = Path(candidate).resolve()
        except (OSError, RuntimeError, ValueError):
            return
        if resolved == REAL_ENV_PATH:
            if _EXPECTED_ENV_SENTINEL_DEPTH == 0:
                REAL_ENV_ACCESS_ATTEMPTS.append(f"{op}:{resolved}")
            raise AssertionError(
                f"Test isolation breach ({op}): attempted to access real .env at {REAL_ENV_PATH}"
            )


def _blocked_urlopen(*args, **kwargs):
    target = str(args[0]) if args else "unknown"
    if hasattr(args[0], "full_url") if args else False:
        target = args[0].full_url
    if _EXPECTED_NET_BLOCK_DEPTH == 0:
        UNMOCKED_NETWORK_ATTEMPTS.append(f"urlopen:{target[:80]}")
    raise OutboundNetworkBlockedError(
        "Unmocked outbound urllib.request.urlopen call blocked in pytest."
    )


_ORIG_OPEN = builtins.open
_ORIG_PATH_OPEN = Path.open
_ORIG_READ_TEXT = Path.read_text
_ORIG_WRITE_TEXT = Path.write_text
_ORIG_READ_BYTES = Path.read_bytes
_ORIG_WRITE_BYTES = Path.write_bytes
_ORIG_URLOPEN = urllib.request.urlopen
_ORIG_CREATE_CONN = socket.create_connection
_GUARDS_INSTALLED = False


def _guarded_open(file, *args, **kwargs):
    _assert_not_real_env(file, "open")
    return _ORIG_OPEN(file, *args, **kwargs)


def _guarded_path_open(self, *args, **kwargs):
    _assert_not_real_env(self, "Path.open")
    return _ORIG_PATH_OPEN(self, *args, **kwargs)


def _guarded_read_text(self, *args, **kwargs):
    _assert_not_real_env(self, "Path.read_text")
    return _ORIG_READ_TEXT(self, *args, **kwargs)


def _guarded_write_text(self, *args, **kwargs):
    _assert_not_real_env(self, "Path.write_text")
    return _ORIG_WRITE_TEXT(self, *args, **kwargs)


def _guarded_read_bytes(self, *args, **kwargs):
    _assert_not_real_env(self, "Path.read_bytes")
    return _ORIG_READ_BYTES(self, *args, **kwargs)


def _guarded_write_bytes(self, *args, **kwargs):
    _assert_not_real_env(self, "Path.write_bytes")
    return _ORIG_WRITE_BYTES(self, *args, **kwargs)


def _guarded_create_connection(address, *args, **kwargs):
    host = address[0] if isinstance(address, tuple) and address else ""
    if host not in ("127.0.0.1", "localhost", "::1"):
        if _EXPECTED_NET_BLOCK_DEPTH == 0:
            UNMOCKED_NETWORK_ATTEMPTS.append(f"socket:{host}")
        raise OutboundNetworkBlockedError(
            f"Unmocked outbound socket connection to '{host}' blocked in pytest."
        )
    return _ORIG_CREATE_CONN(address, *args, **kwargs)


def _install_guards() -> None:
    global _GUARDS_INSTALLED
    builtins.open = _guarded_open
    Path.open = _guarded_path_open
    Path.read_text = _guarded_read_text
    Path.write_text = _guarded_write_text
    Path.read_bytes = _guarded_read_bytes
    Path.write_bytes = _guarded_write_bytes
    urllib.request.urlopen = _blocked_urlopen
    socket.create_connection = _guarded_create_connection
    _GUARDS_INSTALLED = True


def _restore_guards() -> None:
    global _GUARDS_INSTALLED
    if not _GUARDS_INSTALLED:
        return
    builtins.open = _ORIG_OPEN
    Path.open = _ORIG_PATH_OPEN
    Path.read_text = _ORIG_READ_TEXT
    Path.write_text = _ORIG_WRITE_TEXT
    Path.read_bytes = _ORIG_READ_BYTES
    Path.write_bytes = _ORIG_WRITE_BYTES
    urllib.request.urlopen = _ORIG_URLOPEN
    socket.create_connection = _ORIG_CREATE_CONN
    _GUARDS_INSTALLED = False


# Install guards immediately before any test module collection or import.
_install_guards()
atexit.register(_restore_guards)


def pytest_unconfigure(config):
    _restore_guards()


@pytest.fixture(autouse=True)
def reset_tempo_singletons():
    """Resets singletons, catalog caches, and env state before and after every test."""
    def _reset_state():
        os.environ["TEMPO_ENV_FILE"] = str(TEST_ENV_FILE)
        os.environ["TEMPO_ADMIN_KEY"] = TEST_ADMIN_KEY
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("GOOGLE_API_KEY", None)
        TEST_ENV_FILE.write_text("", encoding="utf-8")

        if "tempo.security.auth" in sys.modules:
            auth_mod = sys.modules["tempo.security.auth"]
            auth_mod.admin_auth._failed_attempts.clear()
            auth_mod.admin_auth._revoked_tokens.clear()

        if "tempo.security.rate_limiter" in sys.modules:
            rl_mod = sys.modules["tempo.security.rate_limiter"]
            rl_mod.rate_limiter._history.clear()

        if "app.server" in sys.modules:
            srv = sys.modules["app.server"]
            srv._narration_store.clear()
            srv.catalog.clear_caches()
            srv.narrator._api_key = None
            srv.narrator._cache.clear()
            srv.narrator.last_error = None
            type(srv.narrator)._last_validation_status_code = 400
            type(srv.narrator)._last_validation_kind = "rejected"
            srv.admin_auth._failed_attempts.clear()
            srv.admin_auth._revoked_tokens.clear()
            srv.rate_limiter._history.clear()
            srv.audit_logger._events.clear()
            srv.audit_logger.total_requests = 0
            srv.audit_logger.total_errors = 0
            srv.audit_logger.total_security_blocks = 0
            srv.audit_logger.llm_invocations = 0
            srv.audit_logger.llm_cache_hits = 0

    UNMOCKED_NETWORK_ATTEMPTS.clear()
    REAL_ENV_ACCESS_ATTEMPTS.clear()
    _install_guards()
    _reset_state()
    yield
    unexpected_net = list(UNMOCKED_NETWORK_ATTEMPTS)
    unexpected_env = list(REAL_ENV_ACCESS_ATTEMPTS)
    UNMOCKED_NETWORK_ATTEMPTS.clear()
    REAL_ENV_ACCESS_ATTEMPTS.clear()
    _reset_state()
    assert not unexpected_env, f"Real .env access detected during test: {unexpected_env}"
    assert not unexpected_net, (
        "Unmocked outbound network call attempted (possibly swallowed by exception handler): "
        f"{unexpected_net}"
    )
