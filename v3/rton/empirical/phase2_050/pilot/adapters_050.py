"""Translate the sealed synthetic reader contract into canonical model inputs."""
from dataclasses import asdict, astuple
from fractions import Fraction
from pathlib import Path

from .protocol_050 import Blocked, IO_LIMIT, digest, encode, verify_prefix

KIND = "synthetic_fixture"
FIELDS = ("x_m", "y_m", "vx_mps", "vy_mps")


def rational(value):
    fraction = Fraction(str(value))
    return f"{fraction.numerator}/{fraction.denominator}"


def observed(row):
    return {
        f"{team}{slot:02}": row.player_xy[20 * index + slot]
        for index, team in enumerate(("home", "away"))
        for slot in range(20) if row.observed_masks[index] & (1 << slot)
    }


def kwargs(anchor):
    return {"period": anchor.period, "cutoff_us": anchor.cutoff_us,
            "source_frame_id": anchor.source_frame_id}


class SyntheticAdapter:
    def __init__(self, source, model, spec):
        self.source = source
        self.model = model
        self.index_sha256 = spec["index_sha256"]
        token = source.Approval(KIND, self.index_sha256, "prefix", (1, 0, 0))
        self.index = source.load_index_050(Path(spec["source_root"]), token)
        if self.index.source_sha256 != spec["source_sha256"] or self.index.match_id != spec["match_id"]:
            raise Blocked("SOURCE_IDENTITY_MISMATCH")
        fingerprint = digest(encode({"match_id": self.index.match_id,
                                     "tracking_sha256": self.index.source_sha256}))
        self.binding = model.SourceBinding(KIND, self.index.match_id, self.index.source_sha256,
                                           self.index_sha256, fingerprint)

    def token(self, anchor, purpose, decision_sha256=None):
        return self.source.Approval(KIND, self.index_sha256, purpose, astuple(anchor), decision_sha256)

    def prefix(self, anchor):
        rows, io = self.source.read_prefix_050(self.index, self.token(anchor, "prefix"),
                                               **kwargs(anchor), lookback_us=280_000)
        if io.logical_bytes > IO_LIMIT:
            raise Blocked("WINDOW_IO_BUDGET_VIOLATION")
        frames = [self.frame(row) for row in rows]
        verify_prefix(anchor, frames)
        cutoff = {field: frames[-1][field] for field in ("period", "source_frame_id", "t_s")}
        roster = {key: key[:-2] for key in frames[-1]["players"]}
        prefix = {"schema_version": self.model.PREFIX_SCHEMA, "source": asdict(self.binding),
                  "cutoff": cutoff, "context": dict(self.model.CONTEXT), "roster": roster, "frames": frames}
        return prefix, io

    @staticmethod
    def frame(row):
        return {
            "period": row.period, "t_s": rational(Fraction(row.time_us, 1_000_000)),
            "source_frame_id": row.source_frame_id,
            "players": {pid: list(map(rational, xy)) for pid, xy in observed(row).items()},
            "ball": {"xyz": list(map(rational, row.ball_xyz)), "active": row.ball_active, "conflict": False},
        }

    def future(self, anchor, horizon_us, decision, expected):
        if digest(decision) != expected:
            raise Blocked("POSTHOC_SEAL_DIGEST_MISMATCH")
        rows, io = self.source.read_posthoc_050(
            self.index, self.token(anchor, "posthoc", expected), **kwargs(anchor),
            horizon_us=horizon_us, decision=decision,
        )
        if io.logical_bytes > IO_LIMIT:
            raise Blocked("WINDOW_IO_BUDGET_VIOLATION")
        return [(r.source_frame_id, r.time_us, r.period, observed(r)) for r in rows], io
