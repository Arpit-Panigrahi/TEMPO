"""Reconcile sealed A logs and recompute B coverage from the recorded trace files."""
import dis
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from types import CodeType

from v3.rton.empirical.phase1_043.acceptance.preservation_review import PHASE, REPO_ROOT, read, write

RUNTIME = PHASE / "runtime"
COVERAGE = PHASE / "coverage"
MEASURE = COVERAGE / "measure_24lp7na6"
PRODUCT = {"_worker_043.py", "batch_043.py", "benchmark_043.py", "ledger_043.py",
           "orchestrator_043.py", "trace_043.py", "watchdog_043.py"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def log(path):
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return {"sha256": sha(data), "leading_hex": data[:12].hex(),
            "nul_byte_count": data.count(b"\x00"), "encoding": encoding}, data.decode(encoding)


def nodeids(content):
    return sorted(set(re.findall(r"(?m)^([^\r\n ]+::test_[^\r\n ]+)", content)))


def reconcile(output):
    marker = RUNTIME / "READY_043.json"
    a = read(marker)
    log_info, body = log(RUNTIME / "runtime_sealed_043.txt")
    exit_info, exit_body = log(RUNTIME / "runtime_sealed_043.exit")
    collect_info, collect_body = log(RUNTIME / "pytest_collection_043.txt")
    exit_collect_info, exit_collect = log(RUNTIME / "pytest_collection_043.exit")
    bench_info, bench_body = log(RUNTIME / "benchmark_sealed_043.txt")
    bench_exit_info, bench_exit = log(RUNTIME / "benchmark_sealed_043.exit")
    result = {
        "reviewer_attestation": "R13-C independent Codex GPT-6.2 Sol evidence review",
        "marker_sha256": sha(marker.read_bytes()), "sealed_status": a["status"],
        "blockers": a["runtime_blockers"], "test_log": log_info,
        "test_exit_file": {**exit_info, "exit": int(exit_body)},
        "decoded_summary": body.strip().splitlines()[-1],
        "collection": {**collect_info, "nodeids": nodeids(collect_body),
                       "summary": collect_body.strip().splitlines()[-1]},
        "collection_exit_file": {**exit_collect_info, "exit": int(exit_collect)},
        "benchmark_log": {**bench_info, "summary_lines": bench_body.splitlines()},
        "benchmark_exit_file": {**bench_exit_info, "exit": int(bench_exit)},
        "other_finalizer_checks": {"scoped_preservation": a["preservation"],
                                   "original_timeout_reproduction": a["original_042_reproduction"],
                                   "sealed_benchmark": a["benchmark"]},
        "reason": "The sealed parser searched undecoded UTF-16LE PowerShell output. NUL separators prevented a literal 19 passed match and its node ID extraction.",
    }
    result["pass"] = (
        a["status"] == "PARTIAL" and a["runtime_blockers"] == ["Final targeted runtime tests failed"]
        and int(exit_body) == int(exit_collect) == int(bench_exit) == 0
        and len(nodeids(collect_body)) == 19 and "19 passed in 35.33s" in body
        and not a["preservation"]["changed"] and a["original_042_reproduction"]["timeout"]
        and all(row["pass"] for row in a["benchmark"].values()))
    result["classification"] = "FALSE_TEST_SUMMARY_BLOCKER" if result["pass"] else "UNRESOLVED"
    write(output / "R13A_RECONCILIATION_043.json", result)
    return result["pass"]


def locations(code):
    ignored = {"RESUME", "RETURN_GENERATOR", "COPY_FREE_VARS", "MAKE_CELL"}
    lines = {instruction.positions.lineno for instruction in dis.get_instructions(code)
             if instruction.opname not in ignored and instruction.positions.lineno}
    for child in code.co_consts:
        if isinstance(child, CodeType):
            lines |= locations(child)
    return lines


def coverage(output):
    record = read(MEASURE / "coverage.json")
    scope = record["source_scope"]
    traces = [read(path) for path in sorted((MEASURE / "trace").glob("process-*.json"))]
    ids = {trace["pid"] for trace in traces}
    files = {}
    consistent = (set(scope["product"]) == PRODUCT
                  and {p.name for p in RUNTIME.glob("*.py")} == PRODUCT | set(scope["support"])
                  and len(ids) == len(traces))
    for name in sorted(PRODUCT):
        path = RUNTIME / name
        key = path.relative_to(REPO_ROOT).as_posix()
        expected = locations(compile(path.read_bytes(), str(path), "exec"))
        hit_by_pid = {t["pid"]: set(t["hits"].get(os.path.normcase(str(path)), [])) for t in traces}
        observed = set().union(*hit_by_pid.values())
        row = {"executable": len(expected), "executed": len(expected & observed),
               "uncovered_lines": sorted(expected - observed),
               "hits_outside_denominator": sorted(observed - expected),
               "per_pid": {str(pid): len(hits & expected)
                           for pid, hits in hit_by_pid.items() if hits}}
        consistent &= all(record["per_file"][key][field] == value for field, value in row.items())
        files[name] = row
    parent = [t["pid"] for t in traces if not t["argv"][0].endswith("_043") and t["ppid"] not in ids]
    workers = [t["pid"] for t in traces if t["final"] and t["ppid"] in parent
               and (t["argv"][0].endswith("._worker_043") or Path(t["argv"][0]).name == "_worker_043.py")
               and str(t["pid"]) in files["_worker_043.py"]["per_pid"]]
    runs = {}
    for name, run in record["runs"].items():
        info, body = log(MEASURE / f"{name}.log")
        runs[name] = {**info, "exit": run["exit"], "summary": run["pytest_summary"],
                      "passed_nodeids": nodeids("\n".join(line for line in body.splitlines()
                                                          if " PASSED " in line))}
        consistent &= run["exit"] == 0 and run["pytest_summary"] in body
    consistent &= runs["traced"]["passed_nodeids"] == runs["untraced"]["passed_nodeids"]
    executed = sum(row["executed"] for row in files.values())
    executable = sum(row["executable"] for row in files.values())
    percent = 100 * executed / executable
    passed = (consistent and len(runs["traced"]["passed_nodeids"]) == 51
              and set(workers) == set(record["real_worker_final_trace_pids"])
              and bool(parent and workers) and (executed, executable) == (1289, 1603) and percent >= 80)
    write(output / "coverage_recomputed.json",
          {"pass": passed, "evidence": "independent recomputation from sealed B traces",
           "executed": executed, "executable": executable, "percent": percent,
           "parent_pids": parent, "final_worker_pids": workers, "support_classification": scope["support"],
           "processes": [{k: v for k, v in t.items() if k != "hits"} for t in traces],
           "files": files, "runs": runs})
    return passed


if __name__ == "__main__":
    output = Path(sys.argv[1]).resolve()
    a = reconcile(output)
    b = coverage(output)
    print("A summary reconciliation", a, "B trace recomputation", b)
    raise SystemExit(0 if a and b else 1)

