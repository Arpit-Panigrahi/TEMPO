"""Hardened Windows proposal/approval exchange for pilot 058."""

from pathlib import Path
from time import monotonic, sleep

from v3.rton.empirical.phase2_050.pilot.protocol_050 import Blocked, digest, encode, seal, strict_json

MAX_RESPONSE_BYTES = 65_536


def response_for(raw, request_sha):
    """Strictly validate canonical approval response bytes against request_sha."""
    try:
        payload = strict_json(raw)
    except (UnicodeDecodeError, ValueError) as exc:
        if isinstance(exc, Blocked):
            raise
        raise Blocked("APPROVAL_RESPONSE_MISMATCH") from exc
    if (
        not isinstance(payload, dict)
        or set(payload) != {"request_sha256", "approval_json"}
        or payload["request_sha256"] != request_sha
        or type(payload["approval_json"]) is not str
        or raw != encode(payload)
    ):
        raise Blocked("APPROVAL_RESPONSE_MISMATCH")
    approval = payload["approval_json"]
    return approval, digest(approval.encode())


def exchange(directory, out, horizon, proposal, checkpoint, *, transient_retry_s=2.0, poll_s=0.015):
    """Seal request atomically and poll response, tolerating transient Windows PermissionError."""
    out_dir = Path(out)
    exchange_dir = Path(directory)
    name = horizon.replace("/", "_")
    pending = out_dir / f"{name}_request.pending"
    final = out_dir / f"{name}_request.json"
    sha = seal(pending, proposal)
    pending.replace(final)
    response = exchange_dir / f"{sha}.json"
    first_perm = None
    checkpoint()
    while True:
        try:
            with response.open("rb") as stream:
                raw = stream.read(MAX_RESPONSE_BYTES + 1)
        except FileNotFoundError:
            first_perm = None
            checkpoint()
            sleep(poll_s)
            continue
        except PermissionError:
            now = monotonic()
            if first_perm is None:
                first_perm = now
            if now - first_perm > transient_retry_s:
                raise
            checkpoint()
            sleep(poll_s)
            continue
        if len(raw) > MAX_RESPONSE_BYTES:
            raise Blocked("APPROVAL_RESPONSE_SIZE")
        checkpoint()
        return response_for(raw, sha)
