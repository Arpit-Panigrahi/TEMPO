"""Opt-in correctness tracing inherited by Python worker subprocesses."""

import atexit
import json
import os
from pathlib import Path
import sys
import threading
import time


def install(manifest_path):
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    hits = {path: set() for path in manifest["sources"]}
    output = Path(manifest["output"]) / f"process-{os.getpid()}.json"
    scratch = output.with_suffix(".tmp")
    started = time.monotonic()
    last_flush = started
    lock = threading.Lock()
    pending = 0

    def save(final=False):
        nonlocal last_flush
        with lock:
            snapshot = {path: sorted(lines.copy()) for path, lines in hits.items() if lines}
            scratch.write_text(json.dumps({
                "pid": os.getpid(), "ppid": os.getppid(), "argv": sys.argv,
                "seconds": time.monotonic() - started,
                "final": final, "hits": snapshot,
            }), encoding="utf-8")
            os.replace(scratch, output)
            last_flush = time.monotonic()

    filenames = {}

    def global_trace(frame, event, arg):
        if event != "call":
            return None
        name = frame.f_code.co_filename
        if name not in filenames:
            filenames[name] = hits.get(os.path.normcase(os.path.abspath(name)))
        lines = filenames[name]
        if lines is None:
            return None

        def local_trace(frame, event, arg):
            nonlocal pending
            if event == "line":
                lines.add(frame.f_lineno)
                pending += 1
                if pending >= 128:
                    pending = 0
                    if time.monotonic() - last_flush >= 0.25:
                        save()
            return local_trace

        return local_trace

    atexit.register(save, True)
    threading.settrace(global_trace)
    sys.settrace(global_trace)


if manifest := os.environ.get("TEMPO_043_TRACE_MANIFEST"):
    install(manifest)
