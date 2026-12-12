"""Run the synthetic Stage B tests and enforce scoped line coverage using Python stdlib."""

import json
import os
from pathlib import Path
import sys
import trace

import pytest


HERE = Path(__file__).resolve().parent
TARGET = HERE / "evaluator.py"


def main():
    tracer = trace.Trace(count=True, trace=False)
    exit_code = tracer.runfunc(pytest.main, ["-q", "-p", "no:cacheprovider", str(HERE / "test_evaluator.py")])
    executable = {line for line in trace._find_executable_linenos(str(TARGET)) if line}
    executed = {line for (filename, line) in tracer.results().counts
                if os.path.normcase(filename) == os.path.normcase(str(TARGET))}
    covered = len(executable & executed)
    percentage = 100 * covered / len(executable)
    result = {
        "pytest_exit": int(exit_code),
        "coverage_scope": TARGET.name,
        "executable_lines": len(executable),
        "covered_lines": covered,
        "coverage_percent": round(percentage, 2),
        "uncovered_lines": sorted(executable - executed),
    }
    print(json.dumps(result, sort_keys=True))
    return int(exit_code or percentage < 80)


if __name__ == "__main__":
    sys.exit(main())
