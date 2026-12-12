"""Durable acknowledged checkpoint journal layered over the frozen bounds implementation."""
import hashlib
import json
import os
from v3.rton.empirical.phase1_041.runtime.ledger_041 import CheckpointLedger as FrozenLedger, IpcTamperError, IpcBudgetExceededError, load_json_no_duplicate_keys
from v3.rton.empirical.phase1_042.runtime.events_042 import EventMapper, canonical


class CheckpointLedger(FrozenLedger):
    def __init__(self, *, journal_path, **kwargs):
        super().__init__(**kwargs)
        self.journal_path = journal_path
        self.mappers = {}
        self.acknowledge = None

    def append_raw_line(self, raw_line, *, elapsed_s):
        if len(raw_line) > self.max_line_bytes or self.total_bytes + len(raw_line) > self.max_total_bytes or self.entry_count >= self.max_events:
            raise IpcBudgetExceededError("IPC_BUDGET_EXCEEDED", "Checkpoint IPC budget exhausted")
        try:
            event = load_json_no_duplicate_keys(raw_line.decode("utf-8"))
            if not isinstance(event, dict):
                raise ValueError("IPC event must be an object")
        except Exception as exc:
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", str(exc)) from exc
        hz = event.get("horizon_s")
        if "source" in event:
            try:
                hs = self.horizons_state[hz]
                if not hs["plan_universe_complete"] or not hs["admitted"]:
                    raise ValueError("Evaluation before admitted universe")
                if hz not in self.mappers:
                    self.mappers[hz] = EventMapper(hs["plans_meta"], self._world_ids())
                expected = self.mappers[hz].accept(event["source"])
                if canonical({**expected, "horizon_s": hz}) != canonical(event):
                    raise ValueError("Envelope/source conflict")
            except (KeyError, TypeError, ValueError) as exc:
                raise IpcTamperError("TAMPERED_OR_INVALID_IPC", str(exc)) from exc
        result = super().append_raw_line(raw_line, elapsed_s=elapsed_s)
        # Persistence precedes acknowledgment; only acknowledged completed events are promised.
        with self.journal_path.open("ab") as stream:
            stream.write(raw_line + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        if "source" in event and self.acknowledge:
            self.acknowledge(event["eval_sequence"])
        return result

    @staticmethod
    def _world_ids():
        from v3.rton.empirical.phase1_041.runtime.ledger_041 import EXPECTED_WORLD_IDS
        return list(EXPECTED_WORLD_IDS)

    def _apply_event(self, ev_type, event, hz):
        if ev_type == "horizon_complete" and (hz not in self.mappers or not self.mappers[hz].done):
            raise IpcTamperError("TAMPERED_OR_INVALID_IPC", "Final horizon before validated matrix completion")
        return super()._apply_event(ev_type, event, hz)

    def summary(self):
        return {**super().summary(), "durable_journal_path": str(self.journal_path),
                "durable_journal_sha256": hashlib.sha256(self.journal_path.read_bytes()).hexdigest() if self.journal_path.exists() else None,
                "acknowledged_evaluation_events": {hz: m.sequence for hz, m in self.mappers.items()},
                "in_flight_events_at_termination": "not acknowledged; no completion guarantee"}


def verify_journal(path, expected_sha256, max_bytes=64*1024*1024):
    if path.stat().st_size > max_bytes:
        raise ValueError("Journal budget exceeded")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Stale or tampered journal")
    return [load_json_no_duplicate_keys(line) for line in raw.decode("utf-8").splitlines()]
