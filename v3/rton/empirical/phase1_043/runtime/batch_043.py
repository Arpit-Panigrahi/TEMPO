"""Bounded worker framing and shadow validation of frozen evaluator events."""

import hashlib
import json
import sys
import time
from copy import copy

from v3.rton.empirical.phase1_041.runtime.ledger_041 import VALID_STATUSES
from v3.rton.empirical.phase1_042.runtime.events_042 import EventMapper as FrozenMapper

MAX_BATCH_EVENTS = 32
MAX_BATCH_BYTES = 256 * 1024
FLUSH_INTERVAL_S = 0.1
COMMON = frozenset(
    "event_type plan_index plan_id pass_count world_index world_id baseline_world_key "
    "blocks_attempted capped first_action_key_id second_terminal_coordinate".split()
)
FIELDS = {
    "matrix_started": frozenset(
        "event_type plan_count world_count max_pair_checks max_block_checks "
        "plan_ids world_ids baseline_world_keys".split()
    ),
    "matrix_completed": frozenset(
        "event_type complete plan_count world_count pairs_checked pairs_attempted blocks_attempted".split()
    ),
    "block_completed": COMMON | {"block_index", "block_result"},
    "pair_completed": COMMON | {"joint_pair", "baseline_world", "pairs_checked", "pairs_attempted"},
}
COUNTERS = frozenset(
    "plan_index pass_count world_index blocks_attempted block_index plan_count world_count "
    "pairs_checked pairs_attempted max_pair_checks".split()
)


class EventMapper(FrozenMapper):
    def preview(self, events):
        """Share immutable universe metadata and copy only the current pair's scratch."""
        trial = copy(self)
        trial.blocks = self.blocks.copy()
        mapped = []
        for event in events:
            if type(event) is not dict or set(event) != FIELDS.get(event.get("event_type")):
                raise ValueError("Invalid evaluation event schema")
            if any(type(event[key]) is not int for key in COUNTERS.intersection(event)):
                raise ValueError("Invalid evaluation counter type")
            kind = event["event_type"]
            if kind == "pair_completed":
                pair, baseline = event["joint_pair"], event["baseline_world"]
                if type(pair["world_index"]) is not int:
                    raise ValueError("Invalid nested world index")
                if set(baseline) != {"blocks", "joint"} or baseline["joint"] not in VALID_STATUSES:
                    raise ValueError("Invalid baseline world result")
                if type(pair["evidence"]) is not dict or type(baseline["blocks"]) is not list:
                    raise ValueError("Invalid pair evidence")
            elif kind == "block_completed" and type(event["block_result"].get("evidence", {})) is not dict:
                raise ValueError("Invalid block evidence")
            mapped.append(trial._accept(event))
        return trial, mapped


def encode(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def encode_batch(horizon, first, sources):
    return (
        b'{"type":"evaluation_batch","horizon_s":' + encode(horizon)
        + b',"first":' + str(first).encode("ascii")
        + b',"sources":[' + b",".join(sources) + b"]}"
    )


def ack_bytes(frame, last):
    return encode({"ack": last, "frame_sha256": hashlib.sha256(frame).hexdigest()})


def parse_ack(raw, frame, last):
    # Exact bytes reject duplicate keys, incorrect types, stale ACKs, and surplus data.
    if raw != ack_bytes(frame, last) + b"\n":
        raise ValueError("Missing or conflicting durable batch acknowledgment")


class BatchEmitter:
    def __init__(self, horizon, line_limit, checkpoint, *, pause_after_ack=None, pause_pending=None):
        self.horizon = horizon
        self.byte_limit = min(MAX_BATCH_BYTES, line_limit)
        self.checkpoint = checkpoint
        self.pause_after_ack = pause_after_ack
        self.pause_pending = pause_pending
        self.acknowledged = 0
        self.pending = []
        self.pending_bytes = 0
        self.last_flush = time.monotonic()

    def emit(self, event):
        source = encode(event)
        if len(source) + 128 > self.byte_limit:
            raise ValueError("Evaluation source exceeds frame byte budget")
        if self.pending and self.pending_bytes + len(source) + 129 > self.byte_limit:
            self.flush()
        self.pending.append(source)
        self.pending_bytes += len(source) + 1
        sequence = self.acknowledged + len(self.pending)
        if sequence == self.pause_pending:
            time.sleep(120)  # External watchdog must terminate with this batch still local.
        if (
            sequence in (1, self.pause_after_ack)
            or event["event_type"] == "matrix_completed"
            or len(self.pending) == MAX_BATCH_EVENTS
            or time.monotonic() - self.last_flush >= FLUSH_INTERVAL_S
        ):
            self.flush()

    def flush(self):
        if not self.pending:
            return
        self.checkpoint()
        frame = encode_batch(self.horizon, self.acknowledged + 1, self.pending)
        if len(frame) > self.byte_limit:
            raise ValueError("Evaluation frame exceeds byte budget")
        last = self.acknowledged + len(self.pending)
        sys.stdout.buffer.write(frame + b"\n")
        sys.stdout.buffer.flush()
        parse_ack(sys.stdin.buffer.readline(256), frame, last)
        self.acknowledged = last
        self.pending.clear()
        self.pending_bytes = 0
        self.last_flush = time.monotonic()
        if last == self.pause_after_ack:
            time.sleep(120)  # External watchdog must terminate after this durable ACK.
