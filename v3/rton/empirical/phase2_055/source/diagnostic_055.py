"""R18's single approved, structural-only tracking prefix read."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from xml.parsers import expat

from ...phase2_051.source.positions_051 import digest, stamp
from ...phase2_052.source import launch_052 as prior
from ...phase2_054.source import diagnostic_054 as history

HOME = Path(__file__).resolve().parent
ATTEMPT = HOME / "diagnostic_attempt"
POLICY = "ab13920947ff520db4b8474c5fa05d52e03a275aa02f6f57f8d7bdc4ab91f582"
SAFE_TYPE = re.compile(r"[ -~]{1,48}")


def verified_policy(sha):
    if sha != POLICY:
        raise ValueError("POLICY_DIGEST")
    policy = prior.checked_file(HOME.parent / "acceptance" / "EARLY_POLICY_055.json", sha)
    if (policy["status"], policy["git_head"], policy["match_id"],
            policy["deny_all_other_payload_paths"], policy["static_metadata_allowlist"],
            policy["index"]["status"]) != (
            "TRACKING_DIAGNOSTIC_ONLY", prior.HEAD, "DFL-MAT-J03WMX", True, [], "WITHHELD"):
        raise ValueError("POLICY_SCOPE")
    limits = policy["diagnostic"]
    if tuple(limits[key] for key in (
            "max_attempts", "max_source_opens", "max_reads", "max_input_bytes",
            "monotonic_seconds", "win32_job_memory_bytes", "retries")) != (
            1, 1, 1, history.CAP, 30, prior.LIMIT, 0):
        raise ValueError("POLICY_LIMITS")
    allowed = prior.checked_file(prior.ROOT / prior.GOVERNANCE, prior.GOVERNANCE_SHA)
    if policy["tracking_allowlist"] != allowed["tracking_allowlist"]:
        raise ValueError("TRACKING_PIN")
    entry, = policy["tracking_allowlist"]
    return entry, limits


def inspect(data, audit):
    """Record structure and retain the descriptive marker separately from the receipt."""
    parser = expat.ParserCreate(namespace_separator=" ")
    path, markers, structures = [], {}, []
    seen = set()
    audit.update(markers=markers, structures=structures)
    literal = None

    def start(tag, attrs):
        nonlocal literal
        parent = path[-1] if path else None
        path.append(tag)
        signature = tuple(path), tuple(sorted(attrs))
        if signature not in seen:
            if len(seen) >= 64:
                raise ValueError("STRUCTURE_LIMIT")
            seen.add(signature)
            structures.append({"path": [history.schema_name(name) for name in path],
                               "attributes": [history.schema_name(name) for name in signature[1]],
                               "offset": parser.CurrentByteIndex})
        if tag not in history.PARENTS or history.PARENTS[tag] != parent:
            raise ValueError("UNEXPECTED_TRACKING_PATH")
        if tag == "MetaData":
            value = attrs.get("Type", "")
            if literal is not None or not SAFE_TYPE.fullmatch(value):
                raise ValueError("UNSAFE_OR_DUPLICATE_TYPE")
            literal = value.encode("ascii")
            markers["metadata_type"] = {
                "length": len(literal), "sha256": digest(literal), "local_fixture": "type.literal"
            }
        if tag == "PitchSize":
            markers["pitch"] = {axis: history.pitch(attrs.get(axis, "")) for axis in ("X", "Y")}
        if tag in {"Positions", "MetaData", "PitchSize"}:
            for field in ("Unit", "Units", "CoordinateUnit"):
                if field in attrs:
                    markers[f"{tag}.{field}"] = history.safe(attrs[field], {"m", "meter", "metre", "cm", "mm"})
        if tag == "FrameSet":
            period = history.safe(attrs.get("GameSection", ""), history.PERIODS)
            role = "ball" if attrs.get("TeamId", "").casefold() == "ball" else "non_ball"
            for key, value in (("periods", period), ("frameset_classes", role)):
                values = markers.setdefault(key, [])
                if value not in values and len(values) < 8:
                    values.append(value)

    def forbidden(*_args):
        raise ValueError("FORBIDDEN_XML_CONSTRUCT")

    def characters(value):
        if value.strip():
            raise ValueError("UNEXPECTED_XML_TEXT")

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _tag: path.pop()
    parser.CharacterDataHandler = characters
    parser.StartNamespaceDeclHandler = forbidden
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.ProcessingInstructionHandler = forbidden
    try:
        parser.Parse(data, False)
        if literal is None or markers.get("pitch") != {"X": "105.00", "Y": "68.00"}:
            raise ValueError("EXPECTED_METADATA_MISSING")
    except (ValueError, expat.ExpatError):
        audit["parser_offset"] = parser.CurrentByteIndex
        raise
    return literal


def check_path(source, entry):
    info = source.lstat()
    if (stamp(info) != entry["stat_fingerprint"] or info.st_nlink != entry["hard_link_count"]
            or info.st_file_attributes != entry["file_attributes"]
            or source.resolve(strict=True) != source):
        raise ValueError("SOURCE_PATH_PIN")


def capture(entry, limits, deadline, audit):
    source = prior.ROOT / entry["relative_path"]
    if str(source) != entry["path"]:
        raise ValueError("SOURCE_PATH_SCOPE")
    check_path(source, entry)
    history.latch(HOME / "one_diagnostic_055.lock", {"policy_sha256": POLICY, "source_pin": entry})
    prior.checkpoint(deadline)
    with source.open("rb", buffering=0) as stream:
        audit["source_opens"] = 1
        info = os.fstat(stream.fileno())
        opened = stamp(info)
        if opened[:4] != entry["stat_fingerprint"][:4] or info.st_nlink != entry["hard_link_count"]:
            raise ValueError("SOURCE_HANDLE_PIN")
        audit["source_reads"] = 1
        data = stream.read(limits["max_input_bytes"])
        audit.update(source_bytes=len(data), partial_sha256=digest(data),
                     first_65536_sha256=digest(data[:65536]))
        if stamp(os.fstat(stream.fileno())) != opened:
            raise ValueError("SOURCE_HANDLE_CHANGED")
        check_path(source, entry)
    if (len(data) != limits["max_input_bytes"]
            or any(audit[key] != limits[key] for key in ("partial_sha256", "first_65536_sha256"))):
        raise ValueError("SOURCE_PREFIX_MISMATCH")
    literal = inspect(data, audit)
    prior.checkpoint(deadline)
    with (ATTEMPT / "type.literal").open("xb") as fixture:
        fixture.write(literal)
        fixture.flush()
        os.fsync(fixture.fileno())


def worker(handle):
    request = json.loads(sys.stdin.buffer.read(4096))
    try:
        prior.require_job(handle)
    finally:
        prior._KERNEL32.CloseHandle(handle)
    started = time.monotonic()
    audit = dict(source_opens=0, source_reads=0, source_bytes=0, event_opens=0, metadata_opens=0,
                 policy_sha256=request["policy_sha"], status="BLOCKED")
    try:
        entry, limits = verified_policy(request["policy_sha"])
        capture(entry, limits, min(request["deadline"], started + 30), audit)
        audit["status"] = "COMPLETE"
    except Exception as exc:
        code = exc.args[0] if type(exc) is ValueError and exc.args else ""
        audit["reason"] = code if isinstance(code, str) and code.isidentifier() else type(exc).__name__
    audit["worker_seconds"] = time.monotonic() - started
    history.latch(ATTEMPT / "scan.json", audit)
    return int(audit["status"] != "COMPLETE")


def launch(policy_sha):
    import _winapi

    started = time.monotonic()
    verified_policy(policy_sha)
    ATTEMPT.mkdir()
    deadline = started + 30
    job = prior.Win32JobObject(prior.LIMIT)
    proc = None
    timed_out = False
    try:
        with (ATTEMPT / "worker.stdout").open("xb") as stdout, (ATTEMPT / "worker.stderr").open("xb") as stderr:
            parent = _winapi.GetCurrentProcess()
            handle = _winapi.DuplicateHandle(parent, job._handle, parent, 0, True, 2)
            try:
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-m", __spec__.name, "--worker", str(handle)],
                    cwd=prior.ROOT, stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                    startupinfo=subprocess.STARTUPINFO(lpAttributeList={"handle_list": [handle]}),
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            finally:
                _winapi.CloseHandle(handle)
            job.assign_process(int(proc._handle))
            try:
                proc.communicate(prior.encode({"policy_sha": policy_sha, "deadline": deadline}),
                                 timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        if proc is not None:
            prior._reap(proc, job)
        stats = prior._final_job_stats(job)
        job.close()
        history.latch(ATTEMPT / "job.json", {
            "exit": None if proc is None else proc.returncode, "timed_out": timed_out, "job": stats,
            "memory_limit_bytes": prior.LIMIT, "wall_seconds": time.monotonic() - started,
        })
    return int(timed_out or proc.returncode != 0)


if __name__ == "__main__":
    sys.exit(worker(int(sys.argv[2])) if len(sys.argv) == 3 and sys.argv[1] == "--worker" else launch(sys.argv[1]))

