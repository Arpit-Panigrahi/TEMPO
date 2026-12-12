"""Exact proposal exchange with a D-controlled responder."""
from pathlib import Path
from time import sleep

from ...phase2_050.pilot.protocol_050 import Blocked, digest, encode, seal, strict_json


def response_for(raw, request_sha):
    payload = strict_json(raw)
    if (not isinstance(payload, dict) or set(payload) != {"request_sha256", "approval_json"}
            or payload["request_sha256"] != request_sha or type(payload["approval_json"]) is not str
            or raw != encode(payload)):
        raise Blocked("APPROVAL_RESPONSE_MISMATCH")
    approval = payload["approval_json"]
    return approval, digest(approval.encode())


def exchange(directory, out, horizon, proposal, checkpoint):
    # The responder keys the response by the exact, durable request contents.
    name = horizon.replace("/", "_")
    pending = out / f"{name}_request.pending"
    final = out / f"{name}_request.json"
    sha = seal(pending, proposal)
    pending.rename(final)
    response = Path(directory) / f"{sha}.json"
    while True:
        checkpoint()
        try:
            with response.open("rb") as stream:
                raw = stream.read(65_537)
        except FileNotFoundError:
            sleep(0.025)
            continue
        if len(raw) > 65_536:
            raise Blocked("APPROVAL_RESPONSE_SIZE")
        return response_for(raw, sha)

