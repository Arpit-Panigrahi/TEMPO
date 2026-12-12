"""Purpose-specific 051 windows delivered under independently pinned admission."""
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

from ...phase2_050.pilot.adapters_050 import kwargs
from ...phase2_050.pilot.protocol_050 import Anchor, Blocked, digest, read_seal, verify_prefix
from .admission_051 import verify_admission, verify_model


def access_spec(request):
    task = request["task"]
    if task not in {"selection", "tactics", "posthoc"}:
        raise Blocked("UNKNOWN_WORKER_TASK")
    path = Path(request["access"])
    if not path.is_absolute() or path.suffix.lower() != ".json":
        raise Blocked("ABSOLUTE_ACCESS_PATH_REQUIRED")
    _, raw = read_seal(path, request["access_sha256"])
    return raw


class Adapter:
    def __init__(self, request, checkpoint):
        admission = verify_admission(request)
        verify_model()
        access = access_spec(request)
        checkpoint()
        from ..source.index_051 import load_index
        from ...phase2_050.model import model_050

        index = load_index(Path(request["index"]), trusted_manifest_sha256=admission["manifest_sha256"],
                           trusted_access_sha256=request["access_sha256"])
        if (asdict(index.binding) != admission["source_binding"]
                or index.manifest["source_bytes"] != admission["index_source_bytes"]
                or index.manifest["events_read"] != 0):
            raise Blocked("INDEX_ADMISSION_MISMATCH")
        self.index, self.access, self.model = index, access, model_050
        self.binding = index.binding

    def clocks(self, checkpoint):
        for period, frame, cutoff in self.index.rank_keys(self.access):
            checkpoint()
            yield Anchor(period, cutoff, frame)

    def prefix(self, anchor):
        prefix, receipt = self.index.read_prefix(self.access, **kwargs(anchor))
        verify_prefix(anchor, prefix["frames"])
        keys = [[row["period"], row["source_frame_id"], int(Fraction(row["t_s"]) * 1_000_000)]
                for row in prefix["frames"]]
        if keys != [row[:3] for row in receipt["rows"]]:
            raise Blocked("PREFIX_RECEIPT_ROW_MISMATCH")
        return prefix, receipt

    def future(self, anchor, horizon, decision):
        rows, receipt = self.index.read_posthoc(self.access, **kwargs(anchor), horizon_us=horizon,
                                               decision=decision)
        observations = [
            (r["source_frame_id"], r["cutoff_us"], r["period"],
             {pid: tuple(map(Fraction, xy)) for pid, xy in r["players"].items()})
            for r in rows
        ]
        return observations, receipt


def verify_receipt(receipt, anchor, *, horizon=0):
    period, frame, cutoff = anchor.period, anchor.source_frame_id, anchor.cutoff_us
    observed = receipt["rows"]
    consumed = receipt["logical_bytes"]
    if (type(consumed) is not int or not 0 <= consumed <= 5 * 2**20
            or consumed != sum(row[4] for row in observed)
            or (not horizon and (not observed or observed[-1][:3] != [period, frame, cutoff]))):
        raise Blocked("WINDOW_RECEIPT_MISMATCH")
    for row_period, row_frame, row_clock, sha, _ in observed:
        causal = cutoff - 280_000 <= row_clock <= cutoff and row_frame <= frame
        future = cutoff < row_clock <= cutoff + horizon and row_frame > frame
        if (row_period != period or not (future if horizon else causal)
                or len(sha) != 64):
            raise Blocked("WINDOW_RECEIPT_CUTOFF")
    return digest_bytes(receipt)


def digest_bytes(value):
    from ...phase2_050.pilot.protocol_050 import encode
    return digest(encode(value))

