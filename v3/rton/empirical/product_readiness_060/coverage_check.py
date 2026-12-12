"""Measure line coverage for explicitly selected Python modules without installing tools."""

import argparse
import dis
import json
from pathlib import Path
import sys
import threading
from types import CodeType


def lines(code):
    executable = {line for _, line in dis.findlinestarts(code) if line is not None and line > 0}
    for value in code.co_consts:
        if isinstance(value, CodeType):
            executable.update(lines(value))
    return executable


def run(modules, pytest_args):
    import pytest

    paths = {str(path.resolve()): path for path in modules}
    hits = {filename: set() for filename in paths}

    def trace_line(frame, event, _arg):
        if event == "line":
            hits[frame.f_code.co_filename].add(frame.f_lineno)
        return trace_line

    def trace_call(frame, event, _arg):
        if event == "call" and frame.f_code.co_filename in hits:
            return trace_line

    sys.settrace(trace_call)
    threading.settrace(trace_call)
    try:
        exit_code = pytest.main(pytest_args)
    finally:
        sys.settrace(None)
        threading.settrace(None)
    result = {}
    for filename, path in paths.items():
        targets = lines(compile(path.read_bytes(), filename, "exec"))
        covered = hits[filename] & targets
        result[path.as_posix()] = {
            "covered": len(covered), "executable": len(targets),
            "percent": round(100 * len(covered) / len(targets), 2),
            "uncovered_lines": sorted(targets - covered),
        }
    return int(exit_code), result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    exit_code, modules = run(args.module, args.pytest_args[1:])
    with args.output.open("x", encoding="utf-8") as report:
        json.dump({"pytest_exit": exit_code, "modules": modules}, report, indent=2)
        report.write("\n")
    raise SystemExit(exit_code)
