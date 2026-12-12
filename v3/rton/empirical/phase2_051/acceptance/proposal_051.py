"""Independent D checks over sealed dependencies and exact proposal inputs."""

import hashlib
import re
from pathlib import Path

from v3.rton.empirical.phase2_050.model import model_050 as model
from v3.rton.empirical.phase2_050.pilot.protocol_050 import strict_json
from math import comb
from v3.rton.empirical.scenarios.candidates_040 import (
    RANKING_SEED, _flight_with_witness, make_plan, position,
)


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_marker(marker, *, verify_file=file_sha256):
    """Verify a stable, closed owner manifest without importing owner modules."""
    raw = marker.read_bytes()
    record = strict_json(raw.decode("utf-8-sig"))
    if record.get("status") not in {"READY", "PARTIAL", "BLOCKED"}:
        raise ValueError("MARKER_STATUS")
    files = next((record[k] for k in ("files_sha256", "owned_files_sha256", "sha256")
                  if k in record), None)
    if not isinstance(files, dict) or not files:
        raise ValueError("MARKER_FILE_MAP")
    owner = marker.parent.resolve()
    covered = set()
    for name, digest in files.items():
        relative = Path(name)
        if relative.parts[:1] == ("v3",):
            relative = Path(*relative.parts[5:])
            if Path(name).parts[:5] != ("v3", "rton", "empirical", "phase2_051", owner.name):
                raise ValueError("MARKER_FILE_SCOPE")
        path = (owner / relative).resolve()
        if (
            not relative.parts or relative.is_absolute() or ".." in relative.parts
            or not path.is_relative_to(owner) or path == marker.resolve() or path in covered
            or path.suffix.lower() in {".xml", ".zip", ".env"}
            or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
        ):
            raise ValueError("MARKER_FILE_SCOPE")
        if verify_file(path) != digest:
            raise ValueError(f"MARKER_DIGEST_MISMATCH:{relative.as_posix()}")
        covered.add(path)
    if not {path.resolve() for path in owner.glob("*.py")}.issubset(covered):
        raise ValueError("UNSEALED_OWNER_MODULE")
    if marker.read_bytes() != raw:
        raise ValueError("MOVING_MARKER")
    return record, hashlib.sha256(raw).hexdigest()


def verify_world(prefix, validated, wire_world):
    horizon = model.q(wire_world["horizon_s"])
    state, raw, times = model._states(prefix, model.q(prefix["cutoff"]["t_s"]))
    provenance = wire_world["provenance"]
    quantization = {
        "position_grid_m": "1/100", "velocity_grid_mps": "1/100", "time_grid_s": "1/20",
        "rounding": "ties_to_even", "coordinate_bound_m": model.fmt((1 + horizon) / 200),
        "bound_scope": "relative_to_unquantized_affine_proposal_only",
        "residuals": {p: [model.fmt(a - b) for a, b in zip(row, raw[p])] for p, row in state.items()},
    }
    expected_states = {
        p: dict(zip(model.STATE_FIELDS, map(model.fmt, row))) for p, row in state.items()
    }
    if (
        wire_world["holder_id"] != validated.holder_id
        or wire_world["config"]["roster"] != prefix["roster"]
        or wire_world["nominal_states"] != expected_states
        or provenance["cutoff"] != prefix["cutoff"]
        or provenance["diagnostics"] != strict_json(validated.quality_json)
        or provenance["estimator_sample_times"] != times
        or provenance["quantization"] != quantization
    ):
        raise ValueError("WORLD_PREFIX_MISMATCH")


def verify_order(world, candidate):
    ledger, plans = candidate["ledger"], candidate["plans"]
    serial = [model.canonical({k: v for k, v in plan.items() if k != "id"}) for plan in plans]
    rank = [(model.digest(f"{RANKING_SEED}|{world['anchor_key']}|{item}"), item) for item in serial]
    eligible, duplicates = ledger["eligible"], ledger["duplicates"]
    if (
        rank != sorted(rank) or ledger["anchor_key"] != world["anchor_key"]
        or ledger["horizon_s"] != world["horizon_s"]
        or not re.fullmatch("[a-f0-9]{64}", ledger["exclusion_stream_digest_sha256"])
        or ledger["considered"] != eligible + ledger["excluded_count"]
        or ledger["excluded_count"] != sum(ledger["exclusions"].values())
        or not 0 <= duplicates <= eligible
        or len(plans) != min(64, eligible - duplicates)
        or ledger["retained_count"] != len(plans)
        or ledger["cap_omissions"] != eligible - duplicates - len(plans)
    ):
        raise ValueError("PLAN_ORDER_OR_EXCLUSION_ACCOUNTING")


def approve(prefix, source, world_json, candidate_json, frozen_prefix_sha256, horizon, *, now, expires_at):
    """Issue only after comparison against trusted source and frozen selection."""
    if source.kind != model.REAL_KIND or source.match_id != model.REAL_MATCH:
        raise ValueError("D_REAL_SOURCE_REQUIRED")
    if not 0 < expires_at - now <= 60 or horizon not in model.HORIZONS:
        raise ValueError("D_APPROVAL_SCOPE")
    validated = model.validate_prefix(prefix, source)
    world, candidate = strict_json(world_json), strict_json(candidate_json)
    if (
        model.digest(validated.prefix_json) != frozen_prefix_sha256
        or world["provenance"]["source_prefix_digest"] != frozen_prefix_sha256
        or world["horizon_s"] != horizon
    ):
        raise ValueError("FROZEN_PREFIX_OR_HORIZON_MISMATCH")
    verify_world(prefix, validated, world)
    verify_order(world, candidate)
    verify_plans(world, candidate)
    bundle = model.ProposalBundle(source, world_json, candidate_json)
    return model.approval_payload(bundle, issued_at=now, expires_at=expires_at)


def verify_receipt(prefix, receipt, anchor):
    period, cutoff_us, source_id = anchor
    frames, rows = prefix["frames"], receipt["rows"]
    if (
        not frames or len(frames) != len(rows)
        or (frames[-1]["period"], model.q(frames[-1]["t_s"]) * 1_000_000,
            frames[-1]["source_frame_id"]) != (period, cutoff_us, source_id)
    ):
        raise ValueError("RECEIPT_ANCHOR")
    logical = 0
    for frame, (p, fid, t, sha, count) in zip(frames, rows):
        if (
            (p, fid, t) != (frame["period"], frame["source_frame_id"], model.q(frame["t_s"]) * 1_000_000)
            or p != period or not cutoff_us - 280_000 <= t <= cutoff_us or fid > source_id
            or not isinstance(sha, str) or not re.fullmatch("[a-f0-9]{64}", sha)
            or type(count) is not int or count <= 0
        ):
            raise ValueError("RECEIPT_ROW")
        logical += count
    if (
        logical != receipt["logical_bytes"] or logical > 5 * 2**20
        or not logical <= receipt["session_logical_bytes"] <= 2**31
    ):
        raise ValueError("RECEIPT_BYTES")
    return logical


def verify_selection(selection, *, expected_candidates):
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import rank_digest

    expected = sorted((rank_digest(model.REAL_MATCH, a), [a.period, a.cutoff_us, a.source_frame_id])
                      for a in expected_candidates)
    records = selection["records"]
    actual = [(row["rank_sha256"], list(row["anchor"])) for row in records]
    if (
        selection["complete"] is not True or expected != actual
        or len(set(key for key, _ in actual)) != len(actual)
        or selection["checked"] != len(actual) or selection["candidate_count"] != len(expected)
        or selection["nominal_grid_count"] != len(actual) + len(selection["missing_snaps"])
        or not 0 <= selection["logical_bytes"] <= 2**31
        or selection["logical_bytes"] != sum(row["logical_bytes"] for row in records)
        or selection["strict_count"] != 0
    ):
        raise ValueError("SELECTION_DENOMINATOR")
    eligible = [row for row in records if row["reason"] == "eligible"]
    rank = [row["rank_sha256"] for row in eligible]
    if (
        selection["primary"] != rank[:10] or selection["reserve"] != rank[10:20]
        or selection["eligible"] != len(eligible) or selection["eligible_checked"] != len(eligible)
        or selection["deficit"] != max(0, 10 - len(eligible))
        or any(row["eligible_rank"] != i or not re.fullmatch("[a-f0-9]{64}", row["prefix_sha256"])
               for i, row in enumerate(eligible, 1))
    ):
        raise ValueError("SELECTION_RANK_OR_ROLE")
    return {row["rank_sha256"]: row for row in eligible[:10]}



def verify_plans(world, candidate):
    holder, roster = world["holder_id"], world["config"]["roster"]
    h = model.q(world["horizon_s"])
    nodes = int(h * 20)
    if candidate["ledger"]["considered"] != 10 * nodes + 100 * comb(nodes, 3):
        raise ValueError("ENUMERATION_DENOMINATOR")
    states = {pid: tuple(model.q(row[key]) for key in model.STATE_FIELDS)
              for pid, row in world["nominal_states"].items()}
    config_sha = model.digest(model.canonical(world["config"]))
    for plan in candidate["plans"]:
        chain, times = validate_schedule(plan, h, holder, roster, states)
        expected = make_plan(holder, chain, times, states, h, regime="exact_rational_cv",
                             horizon_str=world["horizon_s"], config_digest_sha256=config_sha)
        if plan != {"id": model.compute_plan_id(expected), **expected}:
            raise ValueError("PLAN_PATH")


def validate_schedule(plan, horizon, holder, roster, states):
    chain = [holder]
    times = []
    end = None
    for n, row in enumerate(plan["passes"], 1):
        passer, receiver = row["passer"], row["receiver"]
        release, receive = model.q(row["release"]), model.q(row["receive"])
        if (
            passer != chain[-1] or receiver == passer or roster.get(receiver) != roster[holder]
            or not 0 <= release < receive <= horizon
            or (release * 20).denominator != 1 or (receive * 20).denominator != 1
            or (release != 0 if end is None else release - end < model.F(1, 5))
        ):
            raise ValueError("PLAN_SCHEDULE")
        violation = _flight_with_witness(
            position(states[passer], release), position(states[receiver], receive), states[receiver][2:],
            receive - release, pass_index=n, passer=passer, receiver=receiver,
            release_str=row["release"], receive_str=row["receive"],
        )
        if violation is not None:
            raise ValueError("PLAN_SPEED_OR_CAPTURE")
        chain.append(receiver)
        times.append((release, receive))
        end = receive
    if end is None or horizon - end < model.F(1, 5):
        raise ValueError("PLAN_FINAL_DWELL")
    return chain, times


def approve_request(raw, source, frozen, frozen_receipt, *, admission_sha256,
                    selection_sha256, now, monotonic_now):
    """Validate a C exchange request against D-pinned admission and frozen selection."""
    from math import floor
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import encode, digest

    if len(raw) > 5 * 2**20:
        raise ValueError("PROPOSAL_SIZE")
    request = strict_json(raw)
    required = {"schema", "run_id", "anchor", "rank_sha256", "admission_sha256",
                "selection_sha256", "prefix_sha256", "prefix", "prefix_receipt",
                "prefix_receipt_sha256", "horizon_s", "world_json", "candidate_json",
                "max_pair_checks", "max_block_checks", "deadline_monotonic"}
    if (
        request.keys() != required or raw != encode(request)
        or request["schema"] != "rton.empirical.pilot_proposal.v051"
        or not re.fullmatch("[a-f0-9]{32}", request["run_id"])
        or any(request[key] != frozen[key] for key in ("anchor", "rank_sha256", "prefix_sha256"))
        or (request["admission_sha256"], request["selection_sha256"]) != (admission_sha256, selection_sha256)
        or (request["max_pair_checks"], request["max_block_checks"]) != (576, 1152)
    ):
        raise ValueError("PROPOSAL_REQUEST_BINDING")
    duration = request["deadline_monotonic"] - monotonic_now
    if not 1 <= duration <= 60:
        raise ValueError("PROPOSAL_DEADLINE")
    receipt = request["prefix_receipt"]
    verify_receipt(request["prefix"], receipt, frozen["anchor"])
    if (
        digest(encode(receipt)) != request["prefix_receipt_sha256"]
        or receipt["rows"] != frozen_receipt["rows"]
        or receipt["logical_bytes"] != frozen_receipt["logical_bytes"]
    ):
        raise ValueError("PROPOSAL_FROZEN_RECEIPT_MISMATCH")
    approval = approve(request["prefix"], source, request["world_json"], request["candidate_json"],
                       frozen["prefix_sha256"], request["horizon_s"],
                       now=now, expires_at=now + floor(duration))
    return {"request_sha256": digest(raw), "approval_json": approval}
