"""Durable frame chain plus transactionally committed exact partial bounds."""

import hashlib
import os
from copy import copy
from pathlib import Path

from v3.rton.empirical.phase1_041.runtime.ledger_041 import (
    ALLOWED_EVENT_TYPES,
    EXPECTED_WORLD_IDS,
    CheckpointLedger as FrozenLedger,
    IpcBudgetExceededError,
    IpcTamperError,
    _validate_json_no_nan,
)
from v3.rton.empirical.phase1_041.runtime.ledger_041 import load_json_no_duplicate_keys
from v3.rton.empirical.phase1_043.runtime.batch_043 import (
    MAX_BATCH_BYTES,
    MAX_BATCH_EVENTS,
    EventMapper,
    ack_bytes,
    encode,
)


def _invalid(detail):
    return IpcTamperError("TAMPERED_OR_INVALID_IPC", str(detail))


def _exact(value):
    if type(value) is float:
        raise ValueError("Floating-point number in exact source event")
    if type(value) is dict:
        for item in value.values():
            _exact(item)
    elif type(value) is list:
        for item in value:
            _exact(item)


def _head(previous, frame):
    return hashlib.sha256(bytes.fromhex(previous) + frame).hexdigest()


class CheckpointLedger(FrozenLedger):
    def __init__(self, *, journal_path, expected_caps=None, **kwargs):
        super().__init__(**kwargs)
        self.journal_path = Path(journal_path) if journal_path is not None else None
        self.expected_caps = expected_caps
        self.mappers = {}
        self.acknowledge = None
        self.frame_count = 0
        self._event_count = 0
        self._file_digest = hashlib.sha256()
        self._failed_write = False

    @property
    def entry_count(self):
        return self._event_count

    def _persist(self, frame, event_count):
        if self._failed_write:
            raise OSError("Checkpoint journal is no longer writable")
        head = _head(self.head_sha256, frame)
        record = head.encode("ascii") + b" " + frame + b"\n"
        if self.journal_path is not None:
            try:
                with self.journal_path.open("xb" if not self.frame_count else "ab") as stream:
                    stream.write(record)
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError:
                self._failed_write = True
                raise
        self._file_digest.update(record)
        self._head_sha256 = head
        self._total_bytes += len(frame)
        self._event_count += event_count
        self.frame_count += 1

    def append_raw_line(self, raw_line, *, elapsed_s=0.0):
        if len(raw_line) > self.max_line_bytes or self.total_bytes + len(raw_line) > self.max_total_bytes:
            raise IpcBudgetExceededError("IPC_BUDGET_EXCEEDED", "Checkpoint byte budget exhausted")
        try:
            event = load_json_no_duplicate_keys(raw_line.decode("utf-8"))
            if type(event) is not dict:
                raise ValueError("IPC frame must be an object")
            # A frame occupies exactly one journal record.
            if b"\r" in raw_line or b"\n" in raw_line:
                raise ValueError("Unexpected line delimiter within frame")
            if event.get("type") == "evaluation_batch":
                return self._batch(raw_line, event)
            self._check_count(1)
            return self._control(raw_line, event)
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError) as exc:
            if isinstance(exc, IpcTamperError):
                raise
            raise _invalid(exc) from exc

    def append_event(self, event, *, raw_bytes_len=None, elapsed_s=0.0):
        if raw_bytes_len is not None:
            raise ValueError("Submit the exact frame bytes with append_raw_line")
        return self.append_raw_line(encode(event), elapsed_s=elapsed_s)

    def _check_count(self, amount):
        if self.entry_count + amount > self.max_events:
            raise IpcBudgetExceededError("IPC_EVENT_COUNT_EXCEEDED", "Checkpoint event budget exhausted")

    def _batch(self, frame, event):
        hz = event["horizon_s"]
        hs = self.horizons_state[hz]
        sources = event["sources"]
        if set(event) != {"type", "horizon_s", "first", "sources"} or not hs["admitted"] or not hs["plan_universe_complete"] or not hs["eval_started"]:
            raise ValueError("Evaluation frame outside admitted active universe")
        if type(sources) is not list or not 1 <= len(sources) <= MAX_BATCH_EVENTS or len(frame) > MAX_BATCH_BYTES:
            raise ValueError("Evaluation frame exceeds count or byte budget")
        self._check_count(len(sources))
        _exact(sources)
        mapper = self.mappers.get(hz)
        if mapper is None:
            mapper = EventMapper(hs["plans_meta"], EXPECTED_WORLD_IDS)
        if type(event["first"]) is not int or event["first"] != mapper.sequence + 1:
            raise ValueError("Duplicate or out-of-order evaluation frame")
        trial, mapped = mapper.preview(sources)
        if self.expected_caps is not None and (trial.pair_cap, trial.block_cap) != self.expected_caps:
            raise ValueError("Evaluation caps disagree with approved runtime limits")
        pairs, blocks = {}, {}
        for item in mapped:
            item["horizon_s"] = hz
            if item["type"] in ("pair_result", "block_result"):
                key = (item["plan_id"], item["world_id"])
                target = pairs
                if item["type"] == "block_result":
                    key += (item["block_index"],)
                    target = blocks
                target[key] = {"status": item["status"], "reason": item["reason"]}
        self._persist(frame, len(sources))
        self.mappers[hz] = trial
        hs["pair_results"].update(pairs)
        hs["block_results"].update(blocks)
        if self.acknowledge is not None:
            self.acknowledge(ack_bytes(frame, trial.sequence))
        return mapped

    def _control(self, frame, event):
        kind, hz = event.get("type"), event.get("horizon_s")
        if kind in ("pair_result", "block_result") or "source" in event or "eval_sequence" in event:
            raise ValueError("Evaluation evidence requires a batch frame")
        if kind == "horizon_complete" and (hz not in self.mappers or not self.mappers[hz].done):
            raise ValueError("Final horizon before durable matrix completion")
        _validate_json_no_nan(event)
        trial = copy(self)
        trial.horizons_state = {
            key: {**state, "stages": state["stages"].copy(),
                  "stage_timings_s": state["stage_timings_s"].copy()}
            for key, state in self.horizons_state.items()
        }
        # Reuse frozen validation for controls without duplicating canonicalization.
        if type(kind) is not str or kind not in ALLOWED_EVENT_TYPES:
            raise ValueError("Unknown control frame")
        if hz is not None and (type(hz) is not str or hz not in self.horizons_state):
            raise ValueError("Unknown control horizon")
        trial._apply_event(kind, event, hz)
        self._persist(frame, 1)
        for name in ("horizons_state", "worker_started", "anchor_key", "prefix_summary",
                     "logical_bytes_read", "storage_io_stats", "worker_abort", "worker_error"):
            setattr(self, name, getattr(trial, name))
        return event

    def summary(self):
        return {
            **super().summary(), "entry_count": self.entry_count, "frame_count": self.frame_count,
            "durable_journal_path": str(self.journal_path) if self.journal_path is not None else None,
            "durable_journal_sha256": self._file_digest.hexdigest() if self.frame_count else None,
            "durable_evaluation_events": {hz: m.sequence for hz, m in self.mappers.items()},
            "in_flight_events_at_termination": "only complete validated durable frames count",
        }


def replay_journal(path, expected_sha256, *, allowed_horizons, recover_torn_tail=False, **kwargs):
    """Revalidate a bounded journal and return the exact ordered source events and ledger."""
    ledger = CheckpointLedger(journal_path=None, allowed_horizons=allowed_horizons, **kwargs)
    sources = {hz: [] for hz in allowed_horizons}
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while record := stream.readline(ledger.max_line_bytes + 67):
            digest.update(record)
            if len(record) > ledger.max_line_bytes + 66:
                raise ValueError("Journal record exceeds byte budget")
            if not record.endswith(b"\n"):
                if recover_torn_tail:
                    break
                raise ValueError("Torn final journal record")
            head, separator, frame = record[:-1].partition(b" ")
            if not separator or head != _head(ledger.head_sha256, frame).encode("ascii"):
                raise ValueError("Broken journal frame chain")
            accepted = ledger.append_raw_line(frame)
            if isinstance(accepted, list):
                # A durable batch cannot span horizons.
                hz = accepted[0]["horizon_s"]
                sources[hz].extend(item["source"] for item in accepted)
    if expected_sha256 is not None and digest.hexdigest() != expected_sha256:
        raise ValueError("Stale or tampered journal")
    return ledger, sources
