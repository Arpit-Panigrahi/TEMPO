"""Optional subprocess bootstrap recording actual executed Python line numbers."""

import json
import os
import sys
from pathlib import Path


def main(path):
    hits = {}
    root = Path.cwd()
    scope = str(root / "v3" / "rton" / "empirical") + os.sep

    def trace_file(frame, event, arg):
        if event == "line":
            hits[frame.f_code.co_filename].add(frame.f_lineno)
        return trace_file

    def trace_calls(frame, event, arg):
        filename = frame.f_code.co_filename
        if filename.startswith(scope):
            hits.setdefault(filename, set())
            return trace_file
        return None

    with Path(path).open("x", encoding="utf-8") as stream:
        sys.settrace(trace_calls)
        try:
            from v3.rton.empirical.phase1_043.runtime._worker_043 import main as worker_main
            return worker_main()
        finally:
            sys.settrace(None)
            json.dump({
                "pid": os.getpid(),
                "lines": {Path(name).relative_to(root).as_posix(): sorted(lines)
                          for name, lines in sorted(hits.items())},
            }, stream, sort_keys=True)


def merge_line_hits(parent_counts, worker_paths, *, repo_root):
    """Union stdlib trace.Trace counts with actual child hits, by repo-relative path."""
    repo_root = Path(repo_root).resolve()
    merged = {}
    for (filename, line), count in parent_counts.items():
        path = Path(filename).resolve()
        if count and path.is_relative_to(repo_root):
            merged.setdefault(path.relative_to(repo_root).as_posix(), set()).add(line)
    for trace_path in worker_paths:
        report = json.loads(Path(trace_path).read_text(encoding="utf-8"))
        for name, lines in report["lines"].items():
            merged.setdefault(name, set()).update(lines)
    return merged


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
