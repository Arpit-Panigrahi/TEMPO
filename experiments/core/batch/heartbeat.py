"""Refresh the displayed heartbeat while a long-running stage is active."""
from contextlib import contextmanager
from datetime import datetime, timezone
import re
from threading import Event, Lock, Thread
import time


from .state import atomic_write_text

INTERVAL = 10
STAMP = '**Heartbeat (UTC):** '


def _stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class Heartbeat:
    def __init__(self, path):
        self.path = path
        self._lock = Lock()
        self._text = ''

    def write(self, text):
        with self._lock:
            self._text = text
            self._publish()

    def _publish(self):
        atomic_write_text(self.path, self._text + '\n' + STAMP + _stamp() + '\n')

    @contextmanager
    def active(self):
        stop = Event()

        def tick():
            while not stop.wait(INTERVAL):
                with self._lock:
                    if self._text:
                        self._publish()

        thread = Thread(target=tick, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


def inspect(path):
    """Display a live reading of the last status, including interrupted processes."""
    text = path.read_text(encoding='utf-8')
    if '**State:** running' not in text:
        return text
    match = re.search(r'runner pid (\d+)', text)
    heartbeat = text.rpartition(STAMP)[2].strip()
    alive = match and pid_alive(int(match.group(1)))
    fresh = heartbeat and time.time() - datetime.fromisoformat(heartbeat).timestamp() < 3 * INTERVAL
    if not alive or not fresh:
        return text.replace('**State:** running', '**State:** stale (runner stopped or heartbeat expired)', 1)
    return text


def pid_alive(pid: int) -> bool:
    """psutil when installed (declared in requirements.txt); otherwise a platform fallback."""
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        pass
    import os
    if os.name == 'nt':
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return bool(ok) and code.value == 259                              # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False
