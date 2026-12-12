"""Run independent tests with real worker tracing after a verified release."""

import argparse
import dis
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from types import CodeType


HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parent / "runtime"
ROOT = HERE.parents[4]
MARKER = RUNTIME / "READY_043.json"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_json(path, value):
    temporary = path.with_suffix(".tmp")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def release():
    raw = MARKER.read_bytes()
    data = json.loads(raw)
    status = data["status"]
    if status != "READY" and not (status == "PARTIAL" and data.get("no_writes_after_marker") is True):
        raise ValueError(f"R13-A marker status {status!r} does not identify a sealed runtime")
    declared = data["files_sha256"]
    if not declared:
        raise ValueError("empty upstream sha256 manifest")
    files = {}
    for name, expected in declared.items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"unsafe manifest path: {name}")
        root_prefix = RUNTIME.relative_to(ROOT)
        path = (ROOT / relative if relative.is_relative_to(root_prefix)
                else RUNTIME / relative).resolve()
        if not path.is_relative_to(RUNTIME) or not path.is_file():
            raise ValueError(f"invalid upstream manifest path: {name}")
        if path in files:
            raise ValueError(f"duplicate resolved upstream path: {name}")
        actual = sha(path)
        if actual != expected:
            raise ValueError(f"upstream sha256 mismatch: {name}")
        files[path] = actual
    if MARKER.read_bytes() != raw:
        raise ValueError("upstream marker changed during verification")
    return hashlib.sha256(raw).hexdigest(), files, status


def executable_lines(code):
    # Exclude interpreter setup opcodes that cannot produce line trace events.
    ignored = {"RESUME", "RETURN_GENERATOR", "COPY_FREE_VARS", "MAKE_CELL"}
    lines = set()
    for instruction in dis.get_instructions(code):
        if instruction.opname not in ignored and instruction.positions.lineno:
            lines.add(instruction.positions.lineno)
    for constant in code.co_consts:
        if isinstance(constant, CodeType):
            lines.update(executable_lines(constant))
    return lines


def report(sources, output):
    processes = [json.loads(p.read_text(encoding="utf-8"))
                 for p in sorted(output.glob("process-*.json"))]
    per_file = {}
    for path in sources:
        name = os.path.normcase(str(path))
        expected = executable_lines(compile(path.read_bytes(), str(path), "exec"))
        hits = {entry["pid"]: set(entry["hits"].get(name, [])) for entry in processes}
        observed = set().union(*hits.values())
        key = path.relative_to(ROOT).as_posix()
        covered = len(observed & expected)
        per_file[key] = {
            "executed": covered,
            "executable": len(expected),
            "percent": 100 * covered / len(expected) if expected else None,
            "uncovered_lines": sorted(expected - observed),
            "hits_outside_denominator": sorted(observed - expected),
            "per_pid": {pid: len(lines & expected) for pid, lines in hits.items() if lines},
        }
    counts = {kind: sum(row[kind] for row in per_file.values())
              for kind in ("executed", "executable")}
    return {
        **counts,
        "percent": 100 * counts["executed"] / counts["executable"],
        "per_file": per_file,
        "processes": [{key: value for key, value in entry.items() if key != "hits"}
                      for entry in processes],
    }


def run_tests(command, env, log):
    started = time.monotonic()
    with log.open("xb") as stream:
        try:
            code = subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                                  stderr=subprocess.STDOUT, check=False, timeout=120).returncode
        except subprocess.TimeoutExpired:
            stream.write(b"\nCoverage suite exceeded its 120-second harness cap.\n")
            code = 124
    summary = re.findall(r"^=+ (.+? in \d+\.\d+s) =+$",
                         log.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
    return {"argv": command, "exit": code, "seconds": time.monotonic() - started,
            "pytest_summary": summary[-1] if summary else None,
            "harness_timeout_seconds": 120}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--untraced-first", action="store_true")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    release_before = release()
    scope = json.loads((HERE / "source_scope.json").read_text(encoding="utf-8"))
    sources = [(RUNTIME / name).resolve() for name in scope["product"]]
    excluded = {(RUNTIME / name).resolve() for name in scope["support"]}
    declared_python = {path for path in release_before[1] if path.suffix == ".py"}
    if (not sources or len(set(sources)) != len(sources) or set(sources) & excluded
            or set(sources) | excluded != declared_python):
        raise ValueError("source scope must classify every marker-listed Python file exactly once")
    extra = args.pytest_args
    if extra and extra[0] == "--":
        extra = extra[1:]
    output = Path(tempfile.mkdtemp(prefix="measure_", dir=HERE))
    print(output, flush=True)
    trace_output = output / "trace"
    trace_output.mkdir()
    manifest = output / "trace_manifest.json"
    atomic_json(manifest, {
        "sources": [os.path.normcase(str(path)) for path in sources],
        "output": str(trace_output),
    })
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
           "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "TEMPO_043_TEST_OUTPUT": str(output)}
    env.pop("TEMPO_043_TRACE_MANIFEST", None)
    trace_env = {**env, "TEMPO_043_TRACE_MANIFEST": str(manifest),
                 "PYTHONPATH": os.pathsep.join(
                     part for part in (str(HERE / "instrumentation"), str(ROOT),
                                       env.get("PYTHONPATH")) if part)}
    base = [sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-vv", "--durations=0"]
    if not extra:
        extra = [str(HERE / name) for name in (
            "test_runtime_043.py", "test_ledger_043.py", "test_oracle_042.py")]
    runs = {}
    scratch = RUNTIME / "_worker_scratch"
    scratch_before = set(scratch.rglob("*"))
    if args.untraced_first:
        runs["untraced"] = run_tests(base + [f"--basetemp={output / 'plain_tmp'}"] + extra,
                                    env, output / "untraced.log")
    runs["traced"] = run_tests(base + [f"--basetemp={output / 'traced_tmp'}"] + extra,
                               trace_env, output / "traced.log")
    evidence = report(sources, trace_output)
    evidence.update({"runs": runs, "release_sha256": release_before[0],
                     "upstream_status": release_before[2], "source_scope": scope})
    worker = scope["worker"]
    worker_key = (RUNTIME / worker).relative_to(ROOT).as_posix()
    worker_module = (RUNTIME / worker).relative_to(ROOT).with_suffix("").as_posix().replace("/", ".")
    worker_pids = evidence["per_file"][worker_key]["per_pid"]
    evidence["real_worker_final_trace_pids"] = [
        process["pid"] for process in evidence["processes"]
        if process["pid"] in worker_pids and process["final"]
        and process["argv"]
        and (process["argv"][0] == worker_module
             or Path(process["argv"][0]).name == Path(worker).name)
    ]
    if "untraced" in runs:
        evidence["traced_to_untraced_suite_walltime_ratio"] = (
            runs["traced"]["seconds"] / runs["untraced"]["seconds"])
    try:
        evidence["upstream_unchanged"] = release() == release_before
    except (OSError, ValueError) as exc:
        evidence.update(upstream_unchanged=False, upstream_error=str(exc))
    evidence["verified_upstream_files"] = len(release_before[1])
    evidence["additional_runtime_scratch"] = sorted(
        path.relative_to(ROOT).as_posix() for path in set(scratch.rglob("*")) - scratch_before
    )
    atomic_json(output / "coverage.json", evidence)
    return int(not evidence["upstream_unchanged"] or evidence["percent"] < 80
               or not evidence["real_worker_final_trace_pids"]
               or any(result["exit"] for result in runs.values()))


if __name__ == "__main__":
    raise SystemExit(main())
