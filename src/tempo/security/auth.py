"""
TEMPO Security: Admin Authentication & Timing-Safe Token Manager.
Protects administrative telemetry and controls with constant-time verification,
cryptographic session tokens, and automated brute-force lockout protection.
"""

import os
import time
import hmac
import hashlib
import secrets
from pathlib import Path
from typing import Dict, List, Optional, Tuple


class AdminAuthManager:
    """Manages administrative authentication and prevents side-channel timing attacks."""

    MAX_FAILED_ATTEMPTS = 5
    LOCKOUT_DURATION_SEC = 900  # 15 minutes
    SESSION_LIFETIME_SEC = 14400  # 4 hours

    def __init__(self, admin_key: Optional[str] = None):
        env_key = os.getenv("TEMPO_ADMIN_KEY")
        if not env_key:
            # Check configured or local .env file
            env_file = Path(os.getenv("TEMPO_ENV_FILE", ".env"))
            if env_file.exists():
                for line in env_file.read_text().splitlines():
                    line = line.strip()
                    if line.startswith("TEMPO_ADMIN_KEY="):
                        env_key = line.split("=", 1)[1].strip().strip("'\"")

        if admin_key:
            self._admin_key = admin_key.strip()
        elif env_key and len(env_key.strip()) >= 8:
            self._admin_key = env_key.strip()
        else:
            # Generate high-entropy 256-bit token
            self._admin_key = secrets.token_urlsafe(32)
            print("=" * 72)
            print("[TEMPO SECURITY ALERT] No TEMPO_ADMIN_KEY configured.")
            print(f"Generated Ephemeral Admin Secret: {self._admin_key}")
            print("Use this secret or set TEMPO_ADMIN_KEY in your environment/.env")
            print("=" * 72)

        # IP lockout tracker: client_ip -> list of failure timestamps
        self._failed_attempts: Dict[str, List[float]] = {}
        # Active revoked tokens
        self._revoked_tokens = set()

    @property
    def has_configured_key(self) -> bool:
        return bool(self._admin_key)

    def is_ip_locked(self, client_ip: str) -> Tuple[bool, int]:
        """Checks if the client IP is temporarily locked out due to failed attempts."""
        now = time.time()
        attempts = self._failed_attempts.get(client_ip, [])
        # Filter attempts within lockout window
        recent_attempts = [t for t in attempts if (now - t) < self.LOCKOUT_DURATION_SEC]
        self._failed_attempts[client_ip] = recent_attempts

        if len(recent_attempts) >= self.MAX_FAILED_ATTEMPTS:
            oldest_relevant = min(recent_attempts)
            remaining = int(self.LOCKOUT_DURATION_SEC - (now - oldest_relevant))
            return True, max(1, remaining)
        return False, 0

    def record_failure(self, client_ip: str):
        now = time.time()
        if client_ip not in self._failed_attempts:
            self._failed_attempts[client_ip] = []
        self._failed_attempts[client_ip].append(now)

    def reset_failures(self, client_ip: str):
        if client_ip in self._failed_attempts:
            self._failed_attempts[client_ip] = []

    def verify_direct_key(self, candidate_key: str, client_ip: str) -> bool:
        """Constant-time comparison of candidate admin key to mitigate timing attacks."""
        locked, _ = self.is_ip_locked(client_ip)
        if locked:
            return False

        if not candidate_key or not self._admin_key:
            self.record_failure(client_ip)
            return False

        is_valid = secrets.compare_digest(candidate_key.strip(), self._admin_key)
        if is_valid:
            self.reset_failures(client_ip)
        else:
            self.record_failure(client_ip)
        return is_valid

    def create_session_token(self) -> str:
        """Generates a cryptographically signed, timestamped session token."""
        ts = int(time.time())
        nonce = secrets.token_hex(8)
        payload = f"{ts}:{nonce}"
        signature = hmac.new(
            self._admin_key.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        return f"{payload}:{signature}"

    def validate_session_token(self, token: str) -> bool:
        """Verifies the cryptographic integrity and expiration of a session token."""
        if not token or token in self._revoked_tokens:
            return False

        parts = token.split(":")
        if len(parts) != 3:
            # Fallback: check if token is the raw admin key
            return secrets.compare_digest(token.strip(), self._admin_key)

        ts_str, nonce, signature = parts
        try:
            ts = int(ts_str)
        except ValueError:
            return False

        # Check expiration (4 hours)
        now = time.time()
        if (now - ts) > self.SESSION_LIFETIME_SEC or ts > (now + 60):
            return False

        # Verify HMAC signature in constant time
        payload = f"{ts_str}:{nonce}"
        expected_signature = hmac.new(
            self._admin_key.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()

        return secrets.compare_digest(signature, expected_signature)

    def authenticate_header(self, raw_header: Optional[str], client_ip: str) -> bool:
        """Authenticates from Authorization: Bearer <token> or X-TEMPO-ADMIN-KEY."""
        if not raw_header:
            return False

        token = raw_header.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()

        locked, _ = self.is_ip_locked(client_ip)
        if locked:
            return False

        if self.validate_session_token(token):
            return True

        # Fall back to checking direct key
        return self.verify_direct_key(token, client_ip)

    def set_admin_key(self, new_key: str):
        """Safely updates the active admin key and revokes existing sessions."""
        if new_key and len(new_key.strip()) >= 8:
            self._admin_key = new_key.strip()
            self._revoked_tokens.clear()


# Global singleton instance
admin_auth = AdminAuthManager()
