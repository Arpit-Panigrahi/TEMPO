"""Qualify trace transport without loading the unreleased runtime."""

import json
import os
from pathlib import Path
import subprocess
import sys

from v3.rton.empirical.phase1_043.coverage.measure_043 import HERE, executable_lines


def test_subprocess_line_trace_and_executable_denominator(tmp_path):
    target = tmp_path / "probe.py"
    target.write_text(
        "import subprocess, sys\n"
        "def branch(child):\n"
        "    if child:\n"
        "        return 6\n"
        "    return 7\n"
        "if len(sys.argv) == 1:\n"
        "    subprocess.run([sys.executable, '-B', __file__, 'child'], check=True)\n"
        "    assert branch(False) == 7\n"
        "else:\n"
        "    assert branch(True) == 6\n"
        "    if False:\n"
        "        raise AssertionError('compiler-eliminated body')\n",
        encoding="utf-8",
    )
    name = os.path.normcase(str(target))
    output = tmp_path / "processes"
    output.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sources": [name], "output": str(output)}), encoding="utf-8")
    env = {**os.environ, "TEMPO_043_TRACE_MANIFEST": str(manifest),
           "PYTHONPATH": str(HERE / "instrumentation"), "PYTHONDONTWRITEBYTECODE": "1"}
    process = subprocess.run([sys.executable, "-B", str(target)], env=env,
                             capture_output=True, check=False, timeout=15)
    assert process.returncode == 0, process.stderr.decode(errors="replace")
    reports = [json.loads(path.read_text(encoding="utf-8")) for path in output.glob("process-*.json")]
    parent, child = sorted(reports, key=lambda data: len(data["argv"]))
    assert parent["final"] and child["final"] and child["ppid"] == parent["pid"]
    parent_hits, child_hits = set(parent["hits"][name]), set(child["hits"][name])
    denominator = executable_lines(compile(target.read_bytes(), str(target), "exec"))
    assert 5 in parent_hits - child_hits
    assert 4 in child_hits - parent_hits
    assert 12 not in denominator
    assert parent_hits | child_hits == denominator
