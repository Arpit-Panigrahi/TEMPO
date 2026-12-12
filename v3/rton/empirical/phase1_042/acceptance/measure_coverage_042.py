"""Read-only stdlib `trace` line-coverage measurement for Phase 1 (042) runtime sources.

Uses Python's built-in `trace` module and bytecode line-number table (`dis.findlinestarts`
recursively across all compiled code objects) to compute exact executed vs executable lines
without installing external packages or modifying any runtime files.
"""

from __future__ import annotations

import dis
import json
import sys
import trace
import types
from pathlib import Path
from typing import Dict, Set

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
ACCEPTANCE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = ACCEPTANCE_DIR / "evidence"
RUNTIME_DIR = REPO_ROOT / "v3/rton/empirical/phase1_042/runtime"

RUNTIME_MODULES = (
    "events_042.py",
    "ledger_042.py",
    "orchestrator_042.py",
    "watchdog_042.py",
    "_worker_042.py",
    "run_042.py",
    "fixtures_042.py",
)


def _executable_lines(py_path: Path) -> Set[int]:
    src = py_path.read_text(encoding="utf-8")
    code = compile(src, str(py_path), "exec")
    lines: Set[int] = set()

    def _walk(co: types.CodeType) -> None:
        for _off, ln in dis.findlinestarts(co):
            if ln is not None and ln > 0:
                lines.add(ln)
        for const in co.co_consts:
            if isinstance(const, types.CodeType):
                _walk(const)

    _walk(code)
    return lines


def main() -> int:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    basetemp = ACCEPTANCE_DIR / "_tmp_pytest_cov_042"
    pytest_args = [
        str(REPO_ROOT / "v3/rton/empirical/phase1_042/runtime/test_events_042.py"),
        str(REPO_ROOT / "v3/rton/empirical/phase1_042/runtime/test_reconstruction_042.py"),
        str(ACCEPTANCE_DIR / "test_acceptance_042.py"),
        "-k",
        "not test_dense",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--basetemp={basetemp}",
    ]

    tracer = trace.Trace(count=1, trace=0)
    exit_code = tracer.runfunc(pytest.main, pytest_args)
    results = tracer.results()

    # Map normalized resolved paths -> executed line sets
    executed_by_path: Dict[Path, Set[int]] = {}
    for (filename, lineno), count in results.counts.items():
        if count <= 0:
            continue
        try:
            rp = Path(filename).resolve()
        except OSError:
            continue
        executed_by_path.setdefault(rp, set()).add(int(lineno))

    per_file: Dict[str, Dict[str, object]] = {}
    total_exec = 0
    total_hit = 0
    inproc_exec = 0
    inproc_hit = 0
    inproc_names = {"events_042.py", "ledger_042.py", "orchestrator_042.py", "watchdog_042.py"}

    for fname in RUNTIME_MODULES:
        fpath = (RUNTIME_DIR / fname).resolve()
        exec_lines = _executable_lines(fpath)
        hit_lines = sorted(executed_by_path.get(fpath, set()) & exec_lines)
        pct = round(100.0 * len(hit_lines) / len(exec_lines), 2) if exec_lines else 0.0
        total_exec += len(exec_lines)
        total_hit += len(hit_lines)
        if fname in inproc_names:
            inproc_exec += len(exec_lines)
            inproc_hit += len(hit_lines)
        per_file[f"v3/rton/empirical/phase1_042/runtime/{fname}"] = {
            "executable_lines": len(exec_lines),
            "executed_lines": len(hit_lines),
            "line_coverage_pct": pct,
            "note": (
                "Executes in spawned child subprocess; parent stdlib trace cannot observe child PID lines."
                if fname == "_worker_042.py"
                else ("CLI entrypoint not invoked in pytest suite." if fname == "run_042.py" else "In-process measured.")
            ),
        }

    report = {
        "tool": "python_stdlib_trace_plus_dis_findlinestarts",
        "python": sys.version,
        "pytest_exit_code": exit_code,
        "pytest_scope": "test_events_042.py + test_reconstruction_042.py + test_acceptance_042.py (-k 'not test_dense')",
        "in_process_core_4_modules": {
            "modules": sorted(inproc_names),
            "executable_lines": inproc_exec,
            "executed_lines": inproc_hit,
            "line_coverage_pct": round(100.0 * inproc_hit / inproc_exec, 2) if inproc_exec else 0.0,
        },
        "all_7_runtime_source_modules_observed_parent_only": {
            "executable_lines": total_exec,
            "executed_lines": total_hit,
            "line_coverage_pct": round(100.0 * total_hit / total_exec, 2) if total_exec else 0.0,
            "limitation": "Subprocess _worker_042.py and CLI run_042.py are included in denominator (0 traced lines in parent process) because stdlib trace lacks subprocess coverage hooks without modifying source.",
        },
        "per_file": per_file,
    }
    (EVIDENCE_DIR / "coverage_report_042.json").write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
