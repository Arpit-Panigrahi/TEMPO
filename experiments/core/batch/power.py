"""Keep-awake and detached launch for overnight runs.

* ``keep_awake()``: asks Windows not to sleep while this process runs
  (``SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)``; released when it exits). It does
  **not** override closing the lid on battery: set the lid action to "Do nothing" and keep the laptop
  plugged in (docs/RESEARCH_PLATFORM.md). A no-op elsewhere.
* ``detach(argv, log_path)``: relaunches the runner as a process that survives the terminal closing.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import List

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake() -> bool:
    if os.name != 'nt':
        return False
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
    except Exception:  # pragma: no cover - best effort only
        return False


def release_awake() -> None:
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        except Exception:  # pragma: no cover
            pass


def detach(argv: List[str], log_path: Path, cwd: Path) -> int:
    """Start ``python -B -X utf8 -m experiments.core.batch <argv>`` detached; returns its pid."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    out = open(log_path, 'ab')
    cmd = [sys.executable, '-B', '-X', 'utf8', '-m', 'experiments.core.batch', *argv]
    kw = {'stdout': out, 'stderr': subprocess.STDOUT, 'stdin': subprocess.DEVNULL, 'cwd': str(cwd)}
    if os.name == 'nt':
        kw['creationflags'] = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                               | subprocess.CREATE_NO_WINDOW)
    else:
        kw['start_new_session'] = True
    return subprocess.Popen(cmd, **kw).pid
