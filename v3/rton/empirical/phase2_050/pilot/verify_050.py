"""Measure this workstream's source lines in pytest and its real Job children."""
import dis
import json
import os
import runpy
import sys
from pathlib import Path
from types import CodeType
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[4]
FILES = {path.resolve(): path for path in ROOT.glob("*_050.py")
         if not path.name.startswith(("test_", "verify_"))}
ENV = "TEMPO_PILOT_050_VERIFICATION_DIR"


def executable(code):
    lines = {op.line_number for op in dis.get_instructions(code)
             if op.opname not in {"RESUME", "CACHE", "EXTENDED_ARG", "NOP"}
             and op.line_number is not None and op.line_number > 0}
    for child in code.co_consts:
        if isinstance(child, CodeType):
            lines.update(executable(child))
    return lines


def traced(action, report):
    hits = {str(path): set() for path in FILES}
    monitor = sys.monitoring
    tool = 4
    monitor.use_tool_id(tool, "tempo_pilot_050")

    def lines(code, line):
        hits[code.co_filename].add(line)
        return monitor.DISABLE

    def started(code, _offset):
        if code.co_filename in hits:
            monitor.set_local_events(tool, code, monitor.events.LINE)
        return monitor.DISABLE

    monitor.register_callback(tool, monitor.events.PY_START, started)
    monitor.register_callback(tool, monitor.events.LINE, lines)
    monitor.set_events(tool, monitor.events.PY_START)
    try:
        return action()
    finally:
        monitor.set_events(tool, 0)
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)
        report.write_text(json.dumps({name: sorted(lines) for name, lines in hits.items()}))


def measure(root):
    import pytest

    os.environ[ENV] = str(root)
    result = traced(lambda: pytest.main(
        ["-p", "no:cacheprovider", "-q", "--basetemp", str(root / "tmp"),
         str(ROOT / "test_protocol_050.py"), str(ROOT / "test_runner_050.py")]),
        root / "parent.json")
    merged = {str(path): set() for path in FILES}
    reports = sorted(root.glob("lines_*.json"))
    for report in [root / "parent.json", *reports]:
        for name, lines in json.loads(report.read_text()).items():
            merged[name].update(lines)
    files = {}
    for path in FILES:
        possible = executable(compile(path.read_bytes(), str(path), "exec"))
        executed = possible & merged[str(path)]
        files[path.name] = {"executable": len(possible), "covered": len(executed),
                            "uncovered": sorted(possible - executed)}
    percent = 100 * sum(f["covered"] for f in files.values()) / sum(f["executable"] for f in files.values())
    print(json.dumps({"pytest_exit": int(result), "percent": percent,
                      "worker_trace_count": len(reports), "files": files}))
    return int(result) or int(percent < 80)


if __name__ == "__main__":
    sys.path.insert(0, str(REPO))
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        target = "v3.rton.empirical.phase2_050.pilot.worker_050"
        traced(lambda: runpy.run_module(target, run_name="__main__"), Path(sys.argv[2]))
    else:
        directory = ROOT / f"_tmp_cov_{uuid4().hex[:8]}"
        directory.mkdir()
        raise SystemExit(measure(directory))
