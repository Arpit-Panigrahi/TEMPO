"""Local stdlib line-coverage runner for the two Phase 2 model modules."""

import dis
import json
import sys
from pathlib import Path
from types import CodeType

import pytest

ROOT = Path(__file__).resolve().parent
FILES = {str(ROOT / name) for name in ("model_050.py", "enumeration_050.py")}


def executable_lines(code):
    lines = {
        instruction.line_number for instruction in dis.get_instructions(code)
        if instruction.opname not in {"RESUME", "CACHE", "EXTENDED_ARG", "NOP"}
        and instruction.line_number is not None and instruction.line_number > 0
    }
    for child in code.co_consts:
        if isinstance(child, CodeType):
            lines |= executable_lines(child)
    return lines


def main():
    actual = {filename: set() for filename in FILES}

    def trace_lines(frame, event, arg):
        if event == "line":
            actual[frame.f_code.co_filename].add(frame.f_lineno)
        return trace_lines

    def trace_calls(frame, event, arg):
        if frame.f_code.co_filename in FILES:
            return trace_lines
        return None

    sys.path.insert(0, str(ROOT.parents[4]))
    sys.settrace(trace_calls)
    try:
        test_exit = pytest.main(["-p", "no:cacheprovider", "-q", str(ROOT / "test_model_050.py")])
    finally:
        sys.settrace(None)

    files = {}
    for filename, executed in sorted(actual.items()):
        possible = executable_lines(compile(Path(filename).read_text(encoding="utf-8"), filename, "exec"))
        files[Path(filename).name] = {
            "executable": len(possible), "covered": len(executed & possible),
            "uncovered": sorted(possible - executed),
        }
    coverage = 100 * sum(f["covered"] for f in files.values()) / sum(f["executable"] for f in files.values())
    print(json.dumps({"test_exit": int(test_exit), "line_coverage_percent": coverage, "files": files}))
    return int(test_exit) or int(coverage < 80)


if __name__ == "__main__":
    raise SystemExit(main())
