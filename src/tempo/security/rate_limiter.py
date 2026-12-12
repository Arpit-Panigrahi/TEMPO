"""
TEMPO Security: High-Speed In-Memory Sliding Window Rate Limiter.
Mitigates Denial-of-Service (DoS), credential stuffing, and AI quota exhaustion.
"""

import time
import threading
from typing import Dict, List, Tuple


class RateLimiter:
    """Thread-safe sliding window rate limiter with per-category thresholds."""

    DEFAULT_LIMITS = {
        "global": (120, 60),   # 120 requests per 60 seconds
        "llm": (15, 60),        # 15 AI generations per 60 seconds
        "admin": (6, 60),       # 6 admin login attempts per 60 seconds
    }

    def __init__(self, limits: Dict[str, Tuple[int, int]] = None):
        self.limits = limits or self.DEFAULT_LIMITS
        # ip -> category -> list of timestamps
        self._history: Dict[str, Dict[str, List[float]]] = {}
        self._lock = threading.Lock()
        self._last_cleanup = time.time()

    def check(self, client_ip: str, category: str = "global") -> Tuple[bool, int, int]:
        """
        Evaluates whether a request from client_ip under category is permitted.
        Returns: (allowed: bool, current_count: int, retry_after_seconds: int)
        """
        max_requests, window_sec = self.limits.get(category, (120, 60))
        now = time.time()

        with self._lock:
            # Periodic cleanup every 300 seconds
            if now - self._last_cleanup > 300:
                self._cleanup(now)

            if client_ip not in self._history:
                self._history[client_ip] = {}
            if category not in self._history[client_ip]:
                self._history[client_ip][category] = []

            timestamps = self._history[client_ip][category]
            # Prune timestamps outside window
            cutoff = now - window_sec
            active_timestamps = [t for t in timestamps if t > cutoff]
            self._history[client_ip][category] = active_timestamps

            if len(active_timestamps) >= max_requests:
                oldest_in_window = min(active_timestamps)
                retry_after = max(1, int(window_sec - (now - oldest_in_window)))
                return False, len(active_timestamps), retry_after

            # Allow and append
            active_timestamps.append(now)
            return True, len(active_timestamps), 0

    def _cleanup(self, now: float):
        """Removes stale IP records to keep memory footprint bounded."""
        self._last_cleanup = now
        stale_ips = []
        for ip, cat_dict in self._history.items():
            all_empty = True
            for cat, times in cat_dict.items():
                _, win = self.limits.get(cat, (120, 60))
                fresh = [t for t in times if t > (now - win)]
                cat_dict[cat] = fresh
                if fresh:
                    all_empty = False
            if all_empty:
                stale_ips.append(ip)
        for ip in stale_ips:
            del self._history[ip]


# Global singleton instance
rate_limiter = RateLimiter()
