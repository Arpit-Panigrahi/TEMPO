"""Measure phase2_058 runtime + pilot source line coverage across parent and Job worker tests."""
import dis
import json
import os
import sys
from pathlib import Path
from types import CodeType
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parents[3]
FILES = {
    path.resolve(): path
    for sub in ("runtime", "pilot")
    for path in sorted((ROOT / sub).glob("*_058.py"))
    if not path.name.startswith(("test_", "verify_"))
}
ENV = "TEMPO_PILOT_058_VERIFICATION_DIR"


def executable(code):
    lines = {
        op.line_number
        for op in dis.get_instructions(code)
        if op.opname not in {"RESUME", "CACHE", "EXTENDED_ARG", "NOP"}
        and op.line_number is not None
        and op.line_number > 0
    }
    for child in code.co_consts:
        if isinstance(child, CodeType):
            lines.update(executable(child))
    return lines


def traced(action, report):
    hits = {str(path): set() for path in FILES}
    monitor = sys.monitoring
    tool = 4
    monitor.use_tool_id(tool, "tempo_pilot_058")

    def lines(code, line):
        if code.co_filename in hits:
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
        report.write_text(json.dumps({name: sorted(line_set) for name, line_set in hits.items()}))


def measure(root):
    import pytest

    os.environ[ENV] = str(root)
    result = traced(
        lambda: pytest.main([
            "-p", "no:cacheprovider", "-q",
            "--basetemp", str(root / "tmp"),
            str(ROOT / "runtime" / "test_handshake_058.py"),
            str(ROOT / "pilot" / "test_pilot_058.py"),
        ]),
        root / "parent.json",
    )
    merged = {str(path): set() for path in FILES}
    reports = sorted(root.glob("lines_*.json"))
    for report in [root / "parent.json", *reports]:
        for name, line_list in json.loads(report.read_text()).items():
            if name in merged:
                merged[name].update(line_list)
    files = {}
    for path in FILES:
        possible = executable(compile(path.read_bytes(), str(path), "exec"))
        executed = possible & merged[str(path)]
        files[f"{path.parent.name}/{path.name}"] = {
            "executable": len(possible),
            "covered": len(executed),
            "percent": round(100 * len(executed) / len(possible), 2) if possible else 100.0,
            "uncovered": sorted(possible - executed),
        }
    total_exec = sum(f["executable"] for f in files.values())
    total_cov = sum(f["covered"] for f in files.values())
    percent = round(100 * total_cov / total_exec, 2) if total_exec else 100.0
    print(json.dumps({
        "pytest_exit": int(result),
        "covered": total_cov,
        "executable": total_exec,
        "percent": percent,
        "worker_trace_count": len(reports),
        "files": files,
    }))
    return int(result) or int(percent < 80)


if __name__ == "__main__":
    sys.path.insert(0, str(REPO))
    directory = ROOT / "acceptance" / f"_tmp_cov_{uuid4().hex[:8]}"
    directory.mkdir(parents=True)
    raise SystemExit(measure(directory))
