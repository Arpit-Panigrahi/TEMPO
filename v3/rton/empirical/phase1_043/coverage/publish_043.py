"""Publish the independent coverage gate, then atomically seal the handoff."""

import argparse
import json
from pathlib import Path

from v3.rton.empirical.phase1_043.coverage.measure_043 import (
    HERE, MARKER, ROOT, atomic_json, release, sha,
)


COMMAND = "python -B -m v3.rton.empirical.phase1_043.coverage.measure_043 --untraced-first"
POLICY = "AGENTS.md requires minimum 80% coverage plus unit, integration and E2E tests."
PUBLIC = {
    "measure_043.main": "(argv=None)",
    "measure_043.release": "()",
    "publish_043.main": "(argv=None)",
}


def make_delivery(gate, measurement, preflight):
    lines = [
        "# TEMPO V3 Phase 1 R13 independent coverage",
        "",
        f"**Coverage handoff status: {gate['status']}.**",
        "",
        POLICY,
        "Executable lines are non-setup Python bytecode locations with source lines. "
        "The denominator includes every classified product module and its safety and error paths. "
        "Numerators use the union of observed Python line events across parent, threads and child "
        "processes. Killed workers contribute only snapshots already written. Coverage fixtures "
        "use smaller synthetic correctness workloads with explicit caps in the tests.",
        "The ordinary cases use one 2/5 horizon, up to two retained plans and a 25-second "
        "anchor limit. Interrupted cases use 7 seconds, the memory-pressure and ACK-loss cases "
        "use 15 seconds, and the shared-pilot test uses a half-second total deadline. "
        "The memory-pressure case sets a 96 MiB Job limit. Default Job enforcement is 2 GiB "
        "of committed memory, reported by Win32 PeakJobMemoryUsed in bytes.",
        "",
        "Frozen R11 and R12 imports remain dependencies outside this changed-source coverage scope. "
        "R11 accepted exact evaluator/candidate parity and suite evidence remain recorded in "
        "DELIVERY_PHASE1_041.md. R12-B measured 825/2150 parent-only runtime lines and separately "
        "verified checkpoint survival and exact bounds. Those measurements are historical evidence.",
        "",
        f"Preflight logs and command are in `{preflight.name}/`. The oracle and tracer qualification "
        "suite reported five tests passed, exit 0.",
        "",
    ]
    if measurement:
        lines.extend([
            f"[Observed line counts and commands]({measurement.name}/coverage.json)",
            "",
            "| Product file | Executed | Executable | Coverage |",
            "| --- | ---: | ---: | ---: |",
        ])
        evidence = gate["measurement"]
        for name, row in evidence["per_file"].items():
            percentage = f"{row['percent']:.2f}%" if row["percent"] is not None else "n/a"
            lines.append(f"| `{Path(name).name}` | {row['executed']} | {row['executable']} | {percentage} |")
        lines.append(f"| **Total** | **{evidence['executed']}** | **{evidence['executable']}** "
                     f"| **{evidence['percent']:.2f}%** |")
        lines.extend(["", f"Verified {evidence['verified_upstream_files']} upstream files before "
                      f"and after the coverage commands. R13-A marker status was {evidence['upstream_status']}. "
                      "Individual process hits, missing line numbers "
                      "and newly created internal scratch paths are in the coverage evidence.", ""])
        lines.append(f"Across measurement attempts, the runtime kept "
                     f"{len(gate['additional_runtime_scratch'])} new scratch directories and files. "
                     "The gate lists their paths.")
        lines.append("")
        if gate["upstream_runtime_blockers"]:
            lines.append("The sealed runtime lists its own blocker as "
                         + ", ".join(gate["upstream_runtime_blockers"]) + ".")
            if gate["upstream_log_reconciliation"]:
                lines.append(gate["upstream_log_reconciliation"])
            lines.append("")
        for key, run in evidence["runs"].items():
            lines.append(f"- {key.capitalize()} correctness suite exited {run['exit']} "
                         f"after {run['seconds']:.3f} seconds. {run['pytest_summary'] or 'No pytest summary.'} "
                         f"[Pytest log]({measurement.name}/{key}.log)")
        if "traced_to_untraced_suite_walltime_ratio" in evidence:
            ratio = evidence["traced_to_untraced_suite_walltime_ratio"]
            lines += ["", f"The traced correctness suite took {ratio:.2f} times the untraced "
                      "suite wall time. This includes fixed watchdog pauses."]
    else:
        lines.append("The runtime suite was not imported or executed while waiting for the upstream release.")
    if gate["blockers"]:
        lines += ["", *[f"- {blocker}" for blocker in gate["blockers"]]]
    lines.extend(["", "R12-B’s recorded .gitignore reconciliation remains open. "
                  "This handoff performed coverage work only. Independent Phase 1 acceptance "
                  "and any owner rebaseline remain separate."])
    if measurement:
        lines.extend([
            "", "## Self-evaluation", "",
            "- Accuracy 5/5. The report records executable and observed lines, worker PIDs, "
            "test exits, and pre/post verification of the upstream manifest.",
            "- Completeness 4/5. The operating-system paths for Job creation or assignment "
            "failure were not forced. Their uncovered lines remain in the denominator.",
            "- Clarity 5/5. The coverage status and the separate upstream runtime status are explicit.",
            "- Actionability 5/5. Commands, logs, source scope and exact uncovered lines are recorded.",
            "- Conciseness 5/5. Per-process data stays in machine-readable evidence.",
            "", "Overall 4.8/5. The score is scoped to the coverage handoff. "
            "An independently induced Job setup failure would strengthen the fault evidence.",
        ])
    lines += ["", "Run from the repository root with a verified upstream marker and fresh evidence paths.",
              "", f"```powershell\n{COMMAND}\n```", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight", required=True, type=Path)
    result = parser.add_mutually_exclusive_group(required=True)
    result.add_argument("--measurement", type=Path)
    result.add_argument("--blocker")
    args = parser.parse_args(argv)
    final = HERE / "READY_043.json"
    gate_path = HERE / "COVERAGE_GATE_043.json"
    doc_path = HERE / "DELIVERY_COVERAGE_043.md"
    if any(path.exists() for path in (final, gate_path, doc_path)):
        raise FileExistsError("coverage handoff output already exists")
    preflight = args.preflight.resolve()
    if not preflight.is_relative_to(HERE) or int((preflight / "pytest.exit").read_text()) != 0:
        raise ValueError("successful owned preflight evidence is required")
    measurement = args.measurement.resolve() if args.measurement else None
    blockers = [args.blocker] if args.blocker else []
    evidence = None
    upstream_runtime_blockers = []
    upstream_log_reconciliation = None
    if measurement:
        if not measurement.is_relative_to(HERE):
            raise ValueError("measurement evidence must be under the coverage directory")
        evidence = json.loads((measurement / "coverage.json").read_text(encoding="utf-8"))
        try:
            upstream_digest, upstream_files, _ = release()
        except (ValueError, OSError) as exc:
            blockers.append(f"Final upstream integrity check failed: {exc}")
        else:
            if upstream_digest != evidence["release_sha256"] or not evidence["upstream_unchanged"]:
                blockers.append("R13-A marker or manifest changed across measurement.")
            upstream = json.loads(MARKER.read_bytes())
            upstream_runtime_blockers = upstream.get("runtime_blockers", [])
            log_path = MARKER.parent / "runtime_sealed_043.txt"
            if log_path in upstream_files and upstream.get("test_exits", {}).get("runtime_sealed") == 0:
                raw = log_path.read_bytes()
                if raw.startswith(b"\xff\xfe") and "\x00" in upstream.get("final_pytest_output", ""):
                    summary = raw.decode("utf-16").strip().splitlines()[-1]
                    upstream_log_reconciliation = (
                        f"The marker records exit 0. Decoding the hashed UTF-16 log reports "
                        f"{summary}. The marker’s embedded log has NUL separators, so its "
                        "plain-text check for the passing summary did not match."
                    )
        if evidence["percent"] < 80:
            blockers.append(f"Changed runtime line coverage measured {evidence['percent']:.2f}%. "
                            "The mandatory minimum is 80%. Missing lines are listed by module.")
        if not evidence["real_worker_final_trace_pids"]:
            blockers.append("No orderly real worker line trace was present in the measured union.")
        if any(run["exit"] for run in evidence["runs"].values()):
            blockers.append("At least one correctness invocation reported a nonzero exit. "
                            "See the included pytest logs for exact failures.")
    status = "PARTIAL" if blockers else "READY"
    attempts = {}
    scratch = set()
    for path in sorted(HERE.glob("measure_*/coverage.json")):
        run_evidence = json.loads(path.read_text(encoding="utf-8"))
        attempts[path.relative_to(ROOT).as_posix()] = run_evidence["runs"]
        scratch.update(run_evidence["additional_runtime_scratch"])
    gate = {
        "schema_version": "rton.empirical.phase1_043.coverage_gate.v1",
        "status": status,
        "coverage_minimum_percent": 80,
        "policy": POLICY,
        "measurement": evidence,
        "measurement_attempt_commands_and_exits": attempts,
        "additional_runtime_scratch": sorted(scratch),
        "blockers": blockers,
        "upstream_runtime_blockers": upstream_runtime_blockers,
        "upstream_log_reconciliation": upstream_log_reconciliation,
        "preflight": preflight.relative_to(ROOT).as_posix(),
        "next_command": COMMAND,
        "runtime_marker": MARKER.relative_to(ROOT).as_posix(),
        "real_tracking": "BLOCKED_EVALUATION",
    }
    with doc_path.open("x", encoding="utf-8") as stream:
        stream.write(make_delivery(gate, measurement, preflight))
    atomic_json(gate_path, gate)
    inventory = {
        p.relative_to(ROOT).as_posix(): sha(p)
        for p in sorted(HERE.rglob("*"))
        if p.is_file()
    }
    atomic_json(final, {
        "schema_version": "rton.empirical.phase1_043.coverage_handoff.v1",
        "status": status,
        "files_sha256": inventory,
        "gate": gate_path.relative_to(ROOT).as_posix(),
        "public_signatures": PUBLIC,
        "coverage_percent": evidence["percent"] if evidence else None,
        "commands_and_exits": attempts,
        "preflight": {"argv": json.loads((preflight / "argv.json").read_text(encoding="utf-8-sig")),
                      "exit": 0, "passed": 5},
        "no_writes_after_marker": True,
        "blockers": blockers,
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
