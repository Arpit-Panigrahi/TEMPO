"""Strict ordered adapter for frozen optimized evaluator events; retains source evidence."""
from fractions import Fraction
import copy
import json


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class EventMapper:
    def __init__(self, plans, world_ids):
        self.plans = [(p["id"], p.get("pass_count", len(p.get("passes", [])))) for p in plans]
        self.worlds = list(world_ids)
        self.metadata = copy.deepcopy(plans)
        self.blocks_attempted = 0
        self.started = False
        self.done = False
        self.pair = 0
        self.block = 0
        self.sequence = 0
        self.blocks = []

    def accept(self, event):
        # Validate transactionally: rejected events cannot advance the stream.
        trial = copy.deepcopy(self)
        mapped = trial._accept(copy.deepcopy(event))
        self.__dict__ = trial.__dict__
        return mapped

    def _accept(self, e):
        kind = e.get("event_type")
        if self.done:
            raise ValueError("Event after matrix completion")
        out = {"type": "stage", "stage": "evaluation_events_042", "status": kind, "source": e}
        if kind == "matrix_started":
            if self.started or e["plan_ids"] != [p[0] for p in self.plans] or e["world_ids"] != self.worlds:
                raise ValueError("Duplicate or mismatched matrix universe")
            if e["plan_count"] != len(self.plans) or e["world_count"] != len(self.worlds):
                raise ValueError("Mismatched matrix dimensions")
            self.pair_cap = e["max_pair_checks"]
            self.block_cap = e["max_block_checks"]
            if type(self.pair_cap) is not int or self.pair_cap < 0 or (self.block_cap is not None and (type(self.block_cap) is not int or self.block_cap < 0)):
                raise ValueError("Invalid caps")
            if canonical(e["baseline_world_keys"]) != canonical([["id", w] for w in self.worlds]):
                raise ValueError("World-key identity conflict")
            self.started = True
        elif kind == "matrix_completed":
            if not self.started or self.pair != len(self.plans)*len(self.worlds) or self.block or e.get("complete") is not True:
                raise ValueError("Premature matrix completion")
            if (e["pairs_checked"], e["pairs_attempted"], e["blocks_attempted"]) != (min(self.pair, self.pair_cap), min(self.pair, self.pair_cap), self.blocks_attempted):
                raise ValueError("Conflicting matrix counters")
            if (e["plan_count"], e["world_count"]) != (len(self.plans), len(self.worlds)):
                raise ValueError("Conflicting matrix dimensions")
            self.done = True
        elif kind in ("block_completed", "pair_completed"):
            if not self.started or not self.worlds or self.pair >= len(self.plans)*len(self.worlds):
                raise ValueError("Event outside active matrix")
            pi, wi = divmod(self.pair, len(self.worlds))
            pid, count = self.plans[pi]
            wid = self.worlds[wi]
            if (e["plan_index"], e["world_index"], e["plan_id"], e["world_id"], e["pass_count"]) != (pi, wi, pid, wid, count):
                raise ValueError("Conflicting identity or event order")
            if canonical(e["baseline_world_key"]) != canonical(["id", wid]):
                raise ValueError("Conflicting baseline world identity")
            for field in ("first_action_key_id", "second_terminal_coordinate"):
                expected = self.metadata[pi].get(field)
                actual = e[field]
                if field == "second_terminal_coordinate" and expected is not None and actual is not None:
                    expected = [Fraction(x) for x in expected]
                    actual = [Fraction(x) for x in actual]
                if field in self.metadata[pi] and expected != actual:
                    raise ValueError("Conflicting plan metadata")
            pair_allowed = self.pair < self.pair_cap
            block_allowed = pair_allowed and (self.block_cap is None or self.blocks_attempted < self.block_cap)
            expected_capped = not (block_allowed if kind == "block_completed" else pair_allowed)
            if e["capped"] != expected_capped:
                raise ValueError("Conflicting cap flag")
            out.update(plan_id=pid, world_id=wid)
            if kind == "block_completed":
                if e["block_index"] != self.block or self.block >= count:
                    raise ValueError("Conflicting block order")
                result = e["block_result"]
                out.update(type="block_result", block_index=self.block)
                self.blocks_attempted += int(block_allowed)
                self.block += 1
                self.blocks.append(result)
            else:
                if self.block != count or canonical(e["baseline_world"]["blocks"]) != canonical(self.blocks):
                    raise ValueError("Pair before blocks or conflicting block evidence")
                result = e["joint_pair"]
                if (result["plan_id"], result["world_id"], result["world_index"]) != (pid, wid, wi):
                    raise ValueError("Conflicting nested identity")
                out.update(type="pair_result")
                self.pair += 1
                self.block = 0
                self.blocks = []
            if e["blocks_attempted"] != self.blocks_attempted:
                raise ValueError("Conflicting block counter")
            if kind == "pair_completed" and (e["pairs_checked"], e["pairs_attempted"]) != (min(self.pair, self.pair_cap), min(self.pair, self.pair_cap)):
                raise ValueError("Conflicting pair counters")
            if result.get("status") not in ("VALID", "INVALID", "UNKNOWN") or type(result.get("reason")) is not str:
                raise ValueError("Malformed result")
            if type(e.get("capped")) is not bool:
                raise ValueError("Missing computation flag")
            if e["capped"] and result["status"] != "UNKNOWN":
                raise ValueError("Fabricated capped result")
            out.update(status=result["status"], reason=result["reason"], computed=not e["capped"])
            if e["capped"]:
                out.update(type="stage", stage="evaluation_events_042")
        else:
            raise ValueError("Unknown evaluation event type")
        self.sequence += 1
        return {**out, "eval_sequence": self.sequence}
