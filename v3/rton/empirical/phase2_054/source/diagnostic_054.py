"""One bounded, structural-only scan under the unconsumed 053 grant."""
import json
import os
import re
import subprocess
import sys
import time
from decimal import Decimal, InvalidOperation
from xml.parsers import expat

from v3.rton.empirical.phase2_052.source import launch_052 as prior
from v3.rton.empirical.phase2_051.source.positions_051 import digest, stamp

from pathlib import Path

HOME = Path(__file__).resolve().parent
GRANT = "6f5c29013a4c1bfdf5b7c9d4dc35c7c0/authorize-source-053"
OLD = HOME.parents[1] / "phase2_053" / "diagnostic"
LATCH = OLD / "source_attempt.lock"
CAP = 4 * 1024 * 1024
POLICY = "ed6f02e5f1b780f2ca22745b5675968bb2904e30eeb63cc6900fbc1e33c50bd8"
PREFIX = "1e05e0bbe89a5829baabd63f1a354609741454724a0974b82073ac6805cda822"
RECEIPT = "b76238c59094bd434c9375969fdc926da6ec2b7deffec7666ed3889ee799a90c"
TYPES = {"Tracking", "Positions", "Position", "Raw", "Observed", "RawObserved",
         "Raw_Observed", "Player", "Players", "Ball", "Match", "Live", "Full",
         "Official", "Final", "PostMatch", "Real", "Measured"}
PERIODS = {"firstHalf", "secondHalf", "firstHalfExtra", "secondHalfExtra"}
SAFE_NAMES = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,47}\Z')
PARENTS = {"PutDataRequest": None, "Positions": "PutDataRequest", "MetaData": "Positions",
           "PitchSize": "MetaData", "FrameSet": "Positions", "Frame": "FrameSet"}
NAMESPACES = {"http://www.w3.org/2001/XMLSchema-instance",
              "http://www.w3.org/2001/XMLSchema"}


def safe(value, accepted):
    if value in accepted:
        return value
    return {"redacted": True, "sha256": digest(value.encode()), "length": len(value)}


def schema_name(value):
    if SAFE_NAMES.fullmatch(value) or value == "":
        return value
    return safe(value, ())


def pitch(value):
    try:
        parsed = Decimal(value)
        if parsed.is_finite() and 20 <= parsed <= 150 and len(value) <= 16:
            return str(parsed)
    except InvalidOperation:
        pass
    return safe(value, ())


def inspect(data, audit):
    parser = expat.ParserCreate(namespace_separator=" ")
    path = []
    seen = set()
    markers = {}
    namespaces = []
    structures = []
    audit.update(structures=structures, markers=markers, namespaces=namespaces)
    role = None

    def namespace(_, uri):
        marker = safe(uri or "", NAMESPACES | {""})
        if marker not in namespaces:
            namespaces.append(marker)

    def start(name, attrs):
        nonlocal role
        parent = path[-1] if path else None
        path.append(name)
        signature = tuple(path), tuple(sorted(attrs))
        if signature not in seen:
            if len(seen) >= 64:
                raise ValueError("STRUCTURE_LIMIT")
            seen.add(signature)
            structures.append({"path": [schema_name(tag) for tag in path],
                               "attributes": [schema_name(key) for key in sorted(attrs)],
                               "offset": parser.CurrentByteIndex})
        if name not in PARENTS or PARENTS[name] != parent:
            raise ValueError("UNEXPECTED_TRACKING_PATH")
        if name == "MetaData":
            markers["metadata_type"] = safe(attrs.get("Type", ""), TYPES | {s.lower() for s in TYPES})
        if name == "PitchSize":
            markers["pitch"] = {axis: pitch(attrs.get(axis, "")) for axis in ("X", "Y")}
        if name in {"MetaData", "PitchSize", "Positions"}:
            for key in ("Unit", "Units", "CoordinateUnit"):
                if key in attrs:
                    markers[f"{name}.{key}"] = safe(attrs[key], {"m", "meter", "metre", "cm", "mm"})
        if name == "FrameSet":
            role = "ball" if attrs.get("TeamId", "").lower() == "ball" else "non_ball"
            period = safe(attrs.get("GameSection", ""), PERIODS)
            for key, item in (("periods", period), ("frameset_classes", role)):
                values = markers.setdefault(key, [])
                if item not in values and len(values) < 8:
                    values.append(item)
        if name == "Frame" and role == "ball" and "BallStatus" in attrs:
            status = safe(attrs["BallStatus"], {"0", "1"})
            values = markers.setdefault("ball_status", [])
            if status not in values and len(values) < 8:
                values.append(status)

    def forbidden(*_):
        raise ValueError("FORBIDDEN_XML_CONSTRUCT")

    def character_data(value):
        if value.strip():
            raise ValueError("UNEXPECTED_XML_TEXT")

    parser.StartNamespaceDeclHandler = namespace
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _: path.pop()
    parser.CharacterDataHandler = character_data
    parser.StartDoctypeDeclHandler = forbidden
    parser.EntityDeclHandler = forbidden
    parser.ExternalEntityRefHandler = forbidden
    parser.ProcessingInstructionHandler = forbidden
    try:
        parser.Parse(data, False)
    except (ValueError, expat.ExpatError):
        audit["parser_offset"] = parser.CurrentByteIndex
        raise


def latch(path, record):
    with path.open("xb") as stream:
        stream.write(prior.encode(record))
        stream.flush()
        os.fsync(stream.fileno())


def capture(source, entry, deadline, audit):
    expected = entry["stat_fingerprint"]
    prior.checkpoint(deadline)
    with source.open("rb", buffering=0) as stream:
        audit["source_opens"] = 1
        info = os.fstat(stream.fileno())
        opened = stamp(info)
        # Windows CRT fstat can omit part of the path stat identity.
        if (opened[:4] != expected[:4] or info.st_nlink != 1
                or stamp(source.lstat()) != expected):
            raise ValueError("SOURCE_HANDLE_PIN")
        prior.checkpoint(deadline)
        audit["source_reads"] = 1
        data = stream.read(CAP)
        audit.update(source_bytes=len(data), partial_sha256=digest(data),
                     first_65536_sha256=digest(data[:65536]))
        if stamp(os.fstat(stream.fileno())) != opened or stamp(source.lstat()) != expected:
            raise ValueError("SOURCE_PIN_CHANGED")
    if len(data) != min(CAP, expected[2]) or audit["first_65536_sha256"] != PREFIX:
        raise ValueError("SOURCE_PREFIX_MISMATCH")
    inspect(data, audit)
    prior.checkpoint(deadline)


def worker(mode, deadline, directory, audit):
    if mode == "canary":
        path = directory / "canary.lock"
        latch(path, {"canary": True})
        try:
            latch(path, {})
        except FileExistsError:
            audit["latch_exclusive"] = True
        inspect(b'<PutDataRequest><Positions><MetaData Type="Tracking"/>'
                b'<FrameSet PersonId="SECRET-PLAYER" GameSection="firstHalf">'
                b'<Frame N="12" T="private" X="1" Y="2"/></FrameSet></Positions></PutDataRequest>', audit)
        return
    if prior.file_digest(OLD / "coordinator_receipt.json") != RECEIPT:
        raise ValueError("COORDINATOR_RECEIPT_PIN")
    source, entry, policy = prior.grant(POLICY, "diagnostic")
    pin = {"grant": GRANT, "policy_sha256": policy, "source_pin": entry}
    audit.update(pin)
    prior.checkpoint(deadline)
    latch(LATCH, pin)
    capture(source, entry, deadline, audit)


def run_worker(handle):
    request = json.loads(sys.stdin.buffer.read(4096))
    try:
        prior.require_job(handle)
    finally:
        prior._KERNEL32.CloseHandle(handle)
    mode = request["mode"]
    if mode not in {"canary", "diagnostic"}:
        return 1
    directory = HOME / ("canary_054" if mode == "canary" else "diagnostic_054")
    output = directory / "scan.json" if mode == "canary" else HOME / "DIAGNOSTIC_054.json"
    started = time.monotonic()
    audit = {"source_opens": 0, "source_reads": 0, "source_bytes": 0,
             "event_opens": 0, "metadata_opens": 0}
    try:
        worker(mode, request["deadline"], directory, audit)
        audit["status"] = "COMPLETE"
    except Exception as exc:
        audit["status"] = "BLOCKED"
        code = exc.args[0] if type(exc) is ValueError and exc.args else ""
        audit["reason"] = code if isinstance(code, str) and code.isidentifier() else type(exc).__name__
    audit["worker_seconds"] = time.monotonic() - started
    latch(output, audit)
    return int(audit["status"] != "COMPLETE")


def launch(mode):
    import _winapi

    if mode not in {"diagnostic", "canary"}:
        raise ValueError("UNKNOWN_MODE")
    if mode == "diagnostic" and LATCH.exists():
        raise FileExistsError("ORIGINAL_GRANT_LATCH")
    started = time.monotonic()
    deadline = started + 30
    directory = HOME / (mode + "_054")
    directory.mkdir()
    job = prior.Win32JobObject(prior.LIMIT)
    proc = None
    timed_out = False
    try:
        with (directory / "worker.stdout").open("xb") as stdout, (directory / "worker.stderr").open("xb") as stderr:
            parent = _winapi.GetCurrentProcess()
            handle = _winapi.DuplicateHandle(parent, job._handle, parent, 0, True, 2)
            try:
                startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [handle]})
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-m", "v3.rton.empirical.phase2_054.source.diagnostic_054",
                     "--worker", str(handle)], cwd=prior.ROOT, stdin=subprocess.PIPE,
                    stdout=stdout, stderr=stderr, startupinfo=startup,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            finally:
                _winapi.CloseHandle(handle)
            job.assign_process(int(proc._handle))
            try:
                proc.communicate(prior.encode({"mode": mode, "deadline": deadline}),
                                 timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
    finally:
        if proc is not None:
            prior._reap(proc, job)
        stats = prior._final_job_stats(job)
        job.close()
        latch(directory / "job.json", {"exit": None if proc is None else proc.returncode,
                                       "timed_out": timed_out, "memory_limit_bytes": prior.LIMIT,
                                       "wall_seconds": time.monotonic() - started, "job": stats})
    return int(timed_out or proc.returncode != 0)


if __name__ == "__main__":
    sys.exit(run_worker(int(sys.argv[2])) if sys.argv[1] == "--worker" else launch(sys.argv[1]))
