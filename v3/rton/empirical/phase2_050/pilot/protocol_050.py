"""Outcome-blind selection and canonical on-disk bindings for pilot 050."""
import hashlib
import json
import os
from bisect import bisect_left
from dataclasses import astuple, dataclass
from fractions import Fraction
from itertools import groupby
from pathlib import Path
from time import monotonic

HZ = ("2/5", "1/1", "2/1")
MEMORY = 2**31
IO_LIMIT = 5 * 2**20
MATCH = "DFL-MAT-J03WMX"
ATTRIBUTION = (
    "Bassek, Rein, Weber and Memmert (2025), Scientific Data 12, 195. "
    "Article DOI 10.1038/s41597-025-04505-y. Dataset DOI 10.6084/m9.figshare.28196177. "
    "CC BY 4.0, DFL / Sportec Solutions AG. Local fingerprints, publisher checksum unverified."
)


class Blocked(ValueError):
    """Fail-closed protocol or dependency rejection."""


@dataclass(frozen=True, order=True)
class Anchor:
    period: int
    cutoff_us: int
    source_frame_id: int


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(raw):
    def pairs(items):
        result = dict(items)
        if len(result) != len(items):
            raise Blocked("DUPLICATE_JSON_KEY")
        return result

    def invalid(_value):
        raise Blocked("NONFINITE_JSON")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def verify_file_digest(path, expected, limit):
    result = hashlib.sha256()
    size = 0
    with Path(path).open("rb") as stream:
        while block := stream.read(2**20):
            size += len(block)
            if size > limit:
                raise Blocked("SEALED_ARTIFACT_SIZE_CAP")
            result.update(block)
    if result.hexdigest() != expected:
        raise Blocked("SEALED_ARTIFACT_DIGEST_MISMATCH")


def append_record(path, value):
    with Path(path).open("ab") as stream:
        stream.write(encode(value) + b"\n")
        stream.flush()
        os.fsync(stream.fileno())


def seal(path, value):
    raw = encode(value)
    with Path(path).open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return digest(raw)


def read_seal(path, expected):
    with Path(path).open("rb") as stream:
        raw = stream.read(64 * 2**20 + 1)
    if len(raw) > 64 * 2**20:
        raise Blocked("SEALED_ARTIFACT_SIZE_CAP")
    if digest(raw) != expected:
        raise Blocked("SEALED_ARTIFACT_DIGEST_MISMATCH")
    value = strict_json(raw)
    if encode(value) != raw:
        raise Blocked("NONCANONICAL_SEALED_ARTIFACT")
    return value, raw


def rank_digest(match_id, anchor):
    return digest(f"3504|{match_id}|{anchor.period}|{anchor.source_frame_id}".encode())


def candidate_grid(clocks):
    """Snap five-second period grid forward by at most one 25 Hz tick."""
    return tuple(anchor for _, anchor in grid_entries(clocks) if anchor is not None)


def grid_entries(clocks):
    rows = sorted(clocks)
    if len({(a.period, a.source_frame_id) for a in rows}) != len(rows):
        raise Blocked("DUPLICATE_CLOCK_IDENTITY")
    for period, group in groupby(rows, key=lambda a: a.period):
        frames = tuple(group)
        times = tuple(a.cutoff_us for a in frames)
        if any(a >= b or x.source_frame_id >= y.source_frame_id
               for a, b, x, y in zip(times, times[1:], frames, frames[1:])):
            raise Blocked("INVALID_CLOCK_ORDER")
        for nominal in range(times[0], times[-1] + 1, 5_000_000):
            idx = bisect_left(times, nominal)
            anchor = frames[idx] if times[idx] - nominal <= 40_000 else None
            yield (period, nominal), anchor


def freeze_selection(match_id, anchors, check, byte_limit=MEMORY, *, deadline=float("inf"),
                     append=None, clock=monotonic):
    ordered = sorted((rank_digest(match_id, a), a) for a in anchors)
    if len(set(ordered)) != len(ordered):
        raise Blocked("DUPLICATE_ANCHOR_IDENTITY")
    records, eligible, spent = [], [], 0
    for rank, anchor in ordered:
        if clock() >= deadline:
            break
        reason, cost, prefix_digest = check(anchor)
        if type(cost) is not int or not 0 <= cost <= IO_LIMIT:
            raise Blocked("WINDOW_IO_BUDGET_VIOLATION")
        spent += cost
        record = {"rank_sha256": rank, "anchor": astuple(anchor), "reason": reason,
                  "logical_bytes": cost, "prefix_sha256": prefix_digest}
        if reason == "eligible":
            eligible.append(rank)
            record["eligible_rank"] = len(eligible)
        if append is not None:
            append(record)
        records.append(record)
        if spent > byte_limit:
            break
    complete = len(records) == len(ordered) and spent <= byte_limit and clock() < deadline
    return {
        "checked": len(records), "candidate_count": len(ordered), "complete": complete,
        "eligible_checked": len(eligible), "eligible": len(eligible) if complete else None,
        "primary": eligible[:10], "reserve": eligible[10:20],
        "deficit": max(0, 10 - len(eligible)) if complete else None,
        "logical_bytes": spent, "records": records, "strict_count": 0,
        "strict_context": "unavailable_under_unknown_membership_and_neutral_direction",
    }


def verify_prefix(anchor, frames):
    keys = {"period", "source_frame_id", "t_s", "players", "ball"}
    cutoff = Fraction(anchor.cutoff_us, 1_000_000)
    last = None
    for frame in frames:
        if set(frame) != keys or frame["period"] != anchor.period:
            raise Blocked("EVENT_OR_FOREIGN_PERIOD_INPUT")
        index = frame["source_frame_id"]
        timestamp = Fraction(frame["t_s"])
        if index > anchor.source_frame_id or timestamp > cutoff or timestamp < cutoff - 1:
            raise Blocked("PREFIX_CUTOFF_EXCEEDED")
        if last is not None and (last[0] >= index or last[1] >= timestamp):
            raise Blocked("NONMONOTONE_PREFIX")
        last = index, timestamp
    if last != (anchor.source_frame_id, cutoff):
        raise Blocked("MISSING_EXACT_ANCHOR")
