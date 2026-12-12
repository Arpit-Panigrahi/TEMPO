"""Phase 2 canonical prefix and conditional scenario admission."""

import hmac
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from fractions import Fraction as F
from types import MappingProxyType

from v3.rton.empirical.acceptance.provenance_039 import load_json_no_duplicate_keys
from v3.rton.empirical.eligibility.ledger import _exact_margin_at_least
from v3.rton.empirical.phase1_041.evaluation.optimized_041 import evaluate_matched
from v3.rton.empirical.scenarios.candidates_040 import canonical, compute_plan_id, digest, fmt, q
from v3.rton.empirical.scenarios.trajectories_039 import (
    NINE_WORLD_SCHEDULE,
    _run_frozen_quality_diagnostics,
    _select_cv_frame_pair,
    encode_anchor_key,
    quantize_lattice,
)

from .enumeration_050 import CANDIDATE_SCHEMA, enumerate_candidates

PREFIX_SCHEMA = "rton.empirical.model_prefix.v050"
WORLD_SCHEMA = "rton.empirical.world_bundle.v050"
APPROVAL_SCHEMA = "rton.empirical.model_approval.v050"
REAL_KIND = "idsse_tracking_measurement"
REAL_MATCH = "DFL-MAT-J03WMX"
STATE_FIELDS = ("x_m", "y_m", "vx_mps", "vy_mps")
HORIZONS = ("2/5", "1/1", "2/1")
CUTOFF_KEYS = frozenset({"period", "source_frame_id", "t_s"})
CONTEXT = MappingProxyType({
    "pitch_status": "provider_documented",
    "pitch_length_m": "105/1",
    "pitch_width_m": "68/1",
    "coordinate_frame": "pitch_centered_cartesian_metres",
    "attack_direction": "unknown",
    "direction_assumption": "euclidean_neutral",
    "on_pitch": "unknown",
    "roster_assumption": "stable_observed_11v11",
    "holder_assumption": "proximal_hypothetical_only",
})


@dataclass(frozen=True, slots=True)
class SourceBinding:
    kind: str
    match_id: str
    tracking_sha256: str
    index_sha256: str
    match_fingerprint_sha256: str


@dataclass(frozen=True, slots=True)
class ValidatedPrefix:
    source: SourceBinding
    prefix_json: str
    holder_id: str
    quality_json: str


@dataclass(frozen=True, slots=True)
class ProposalBundle:
    source: SourceBinding
    world_json: str
    candidate_json: str


def _require_keys(obj, keys, label):
    if type(obj) is not dict or obj.keys() != keys:
        raise ValueError(label)


def _token(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_.:-]{1,96}", value) is not None


def _hash(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _validate_source(source):
    if type(source) is not SourceBinding or not _token(source.match_id):
        raise ValueError("SOURCE_BINDING")
    if not all(_hash(value) for value in (
        source.tracking_sha256, source.index_sha256, source.match_fingerprint_sha256
    )):
        raise ValueError("SOURCE_DIGEST")
    if source.kind == REAL_KIND and source.match_id == REAL_MATCH:
        return
    if source.kind != "synthetic_fixture" or source.match_id in {REAL_MATCH, "metrica_game_1"}:
        raise ValueError("SOURCE_KIND_MATCH")


def _coordinates(values, length):
    if type(values) is not list or len(values) != length:
        raise ValueError("COORDINATE_SHAPE")
    return tuple(q(value) for value in values)


def _key(row):
    period, frame = row["period"], row["source_frame_id"]
    time = q(row["t_s"])
    if type(period) is not int or period not in (1, 2) or type(frame) is not int or frame < 0 or time < 0:
        raise ValueError("PERIOD_FRAME_TIME")
    return period, frame, time


def _frame(frame, roster, cutoff, previous):
    _require_keys(frame, CUTOFF_KEYS | {"players", "ball"}, "FRAME_SCHEMA")
    period, frame_id, time = key = _key(frame)
    if period != cutoff[0] or frame_id > cutoff[1] or time > cutoff[2]:
        raise ValueError("DUAL_CUTOFF")
    if previous is not None and (
        frame_id <= previous[1] or not F(1, 1_000_000) <= time - previous[2] <= F(1, 4)
    ):
        raise ValueError("FRAME_CHRONOLOGY")
    _require_keys(frame["players"], roster.keys(), "ROSTER_INCOMPLETE_OR_UNSTABLE")
    players = {pid: _coordinates(xy, 2) for pid, xy in frame["players"].items()}
    ball = frame["ball"]
    _require_keys(ball, {"xyz", "active", "conflict"}, "BALL_SCHEMA")
    xyz = None if ball["xyz"] is None else _coordinates(ball["xyz"], 3)
    if (
        (ball["active"] is not None and type(ball["active"]) is not bool)
        or type(ball["conflict"]) is not bool
    ):
        raise ValueError("BALL_FLAGS")
    return key, players, xyz


def _holder(frames, positions, balls):
    ball = frames[-1]["ball"]
    xyz = balls[-1]
    if xyz is None or ball["active"] is not True or ball["conflict"] or not 0 <= xyz[2] <= F(3, 10):
        raise ValueError("ANCHOR_BALL_NOT_ACTIVE_GROUND")

    def distance_sq(xy, ball_xyz):
        return sum((a - b) ** 2 for a, b in zip(xy, ball_xyz[:2]))

    closest, second = sorted((distance_sq(xy, xyz), pid) for pid, xy in positions[-1].items())[:2]
    near_sq, holder = closest
    if not _exact_margin_at_least(near_sq, second[0], F(1, 2)):
        raise ValueError("HOLDER_AMBIGUOUS_CONTESTED")
    prior = balls[-2]
    if (
        near_sq > F(9, 4) or prior is None or frames[-2]["ball"]["conflict"]
        or distance_sq(positions[-2][holder], prior) > F(9, 4)
    ):
        raise ValueError("HOLDER_NO_TRAILING_PROXIMITY")
    return holder


def validate_prefix(prefix, source):
    """Validate the exact schema, causal observations, and conditional context."""
    _validate_source(source)
    _require_keys(prefix, {"schema_version", "source", "context", "cutoff", "roster", "frames"}, "PREFIX_SCHEMA")
    if prefix["schema_version"] != PREFIX_SCHEMA or prefix["source"] != asdict(source):
        raise ValueError("PREFIX_SOURCE_MISMATCH")
    if prefix["context"] != CONTEXT:
        raise ValueError("CONDITIONAL_CONTEXT")
    _require_keys(prefix["cutoff"], CUTOFF_KEYS, "CUTOFF_SCHEMA")
    cutoff = _key(prefix["cutoff"])
    roster, frames = prefix["roster"], prefix["frames"]
    if (
        type(roster) is not dict or not all(_token(pid) and _token(team) for pid, team in roster.items())
        or sorted(Counter(roster.values()).values()) != [11, 11]
    ):
        raise ValueError("ROSTER_NOT_11V11")
    if type(frames) is not list or not 5 <= len(frames) <= 64:
        raise ValueError("PREFIX_FRAME_COUNT")
    previous, samples, balls = None, [], []
    for frame in frames:
        previous, xy, xyz = _frame(frame, roster, cutoff, previous)
        samples.append((previous[2], xy))
        balls.append(xyz)
    if previous != cutoff or not F(7, 25) <= cutoff[2] - samples[0][0] <= 1:
        raise ValueError("PREFIX_SPAN_OR_ANCHOR_MISMATCH")
    diagnostics = [row for row in samples if row[0] >= cutoff[2] - F(7, 25)]
    reasons = []
    quality = _run_frozen_quality_diagnostics(diagnostics, roster, str(cutoff[0]), reasons)
    if quality is None:
        raise ValueError("KINEMATICS_QUALITY:" + ",".join(reasons))
    holder = _holder(frames, [xy for _, xy in samples], balls)
    return ValidatedPrefix(source, canonical(prefix), holder, canonical(quality))


def _states(prefix, cutoff):
    samples = [
        (q(row["t_s"]), {pid: _coordinates(xy, 2) for pid, xy in row["players"].items()})
        for row in prefix["frames"]
    ]
    reasons = []
    pair = _select_cv_frame_pair(samples, cutoff, reasons)
    if pair is None:
        raise ValueError("CV_PAIR:" + ",".join(reasons))
    i, j, t0, t1, dt = pair
    raw = {
        pid: (*latest, *((a - b) / dt for a, b in zip(latest, samples[i][1][pid])))
        for pid, latest in samples[j][1].items()
    }
    quantized = {pid: tuple(quantize_lattice(v, F(1, 100)) for v in state) for pid, state in raw.items()}
    return quantized, raw, {"t0_s": fmt(t0), "t1_s": fmt(t1), "dt_s": fmt(dt)}


def _worlds(roster, holder, states, horizon, quality):
    worlds = []
    for world_id, *shift in NINE_WORLD_SCHEDULE:
        paths = {}
        for pid, state in states.items():
            x, y, vx, vy = state if roster[pid] == roster[holder] else tuple(
                a + b for a, b in zip(state, shift)
            )
            paths[pid] = [
                ["0/1", fmt(x), fmt(y)],
                [fmt(horizon), fmt(x + vx * horizon), fmt(y + vy * horizon)],
            ]
        worlds.append({"id": world_id, "complete": set(paths) == set(roster), "quality_ok": quality["world_quality_ok"], "player_paths": paths})
    return worlds


def build_bundle(validated, horizon_s, *, max_candidates=64, checkpoint=None):
    """Generate immutable exact proposal artifacts from a freshly checked prefix."""
    if type(validated) is not ValidatedPrefix or horizon_s not in HORIZONS:
        raise ValueError("PREFIX_OR_HORIZON")
    if type(max_candidates) is not int or not 0 <= max_candidates <= 64:
        raise ValueError("CANDIDATE_CAP")
    if validated.source.kind == REAL_KIND and (max_candidates != 64 or not callable(checkpoint)):
        raise ValueError("REAL_CANDIDATE_WORKER_CONTRACT")
    if checkpoint is not None:
        if not callable(checkpoint):
            raise ValueError("CHECKPOINT")
        checkpoint()
    prefix = load_json_no_duplicate_keys(validated.prefix_json)
    if validate_prefix(prefix, validated.source) != validated:
        raise ValueError("VALIDATED_PREFIX_MISMATCH")
    period, frame_id, cutoff = _key(prefix["cutoff"])
    horizon, holder, roster = q(horizon_s), validated.holder_id, prefix["roster"]
    states, raw, sample_times = _states(prefix, cutoff)
    fields = STATE_FIELDS
    quality = json.loads(validated.quality_json)
    world = {
        "schema_version": WORLD_SCHEMA, "status": "PROPOSALS_READY",
        "anchor_key": encode_anchor_key(validated.source.match_id, str(period), str(frame_id)),
        "holder_id": holder, "horizon_s": horizon_s,
        "config": {"horizon": horizon_s, "roster": roster, "contact_radius": "1/2",
                   "capture_speed_limit": "12/1", "min_dwell": "1/5", "max_pair_checks": 576},
        "worlds": _worlds(roster, holder, states, horizon, quality),
        "nominal_states": {pid: dict(zip(fields, map(fmt, state))) for pid, state in states.items()},
        "provenance": {
            "source_kind": validated.source.kind, "source": asdict(validated.source),
            "derived_from_real_match": validated.source.kind == REAL_KIND,
            "source_prefix_digest": digest(validated.prefix_json),
            "cutoff": prefix["cutoff"], "context": prefix["context"],
            "cohort": "assumption_conditional_context_unknown",
            "proposal_origin": "prefix_measurement_derived", "inferred_from_measurements": True,
            "measurement_exact": False, "real_data_certified": False,
            "future_information_used": False, "events_exposed": False, "diagnostics": quality,
            "scenario_semantics": "hypothetical_assumption", "admission_review": "pending",
            "estimator_regime": "exact_rational_cv", "estimator_sample_times": sample_times,
            "quantization": {
                "position_grid_m": "1/100", "velocity_grid_mps": "1/100", "time_grid_s": "1/20",
                "rounding": "ties_to_even", "coordinate_bound_m": fmt((1 + horizon) / 200),
                "bound_scope": "relative_to_unquantized_affine_proposal_only",
                "residuals": {pid: [fmt(a - b) for a, b in zip(state, raw[pid])]
                              for pid, state in states.items()},
            },
        },
    }
    candidates = enumerate_candidates(
        world, horizon, holder, roster, states, max_candidates=max_candidates, checkpoint=checkpoint
    )
    return ProposalBundle(validated.source, canonical(world), canonical(candidates))



def _verify_proposals(bundle):
    world = load_json_no_duplicate_keys(bundle.world_json)
    candidate = load_json_no_duplicate_keys(bundle.candidate_json)
    _require_keys(world, {"schema_version", "status", "anchor_key", "holder_id", "horizon_s",
                          "config", "worlds", "nominal_states", "provenance"}, "WORLD_SCHEMA")
    _require_keys(candidate, {"schema_version", "status", "reason_codes", "plans", "ledger",
                              "provenance"}, "CANDIDATE_SCHEMA")
    if (
        world["schema_version"] != WORLD_SCHEMA or candidate["schema_version"] != CANDIDATE_SCHEMA
        or world["status"] != "PROPOSALS_READY" or candidate["status"] != "PROPOSALS_READY"
        or canonical(world) != bundle.world_json or canonical(candidate) != bundle.candidate_json
    ):
        raise ValueError("NONCANONICAL_PROPOSAL")
    _verify_provenance(bundle, world, candidate)
    _verify_world_math(world)
    plans = candidate["plans"]
    if (
        type(plans) is not list or len(plans) > 64
        or any(not _valid_plan(plan, world) for plan in plans)
        or len({plan["id"] for plan in plans}) != len(plans)
    ):
        raise ValueError("PLAN_IDENTITY")
    return world, candidate


def _verify_provenance(bundle, world, candidate):
    wp, cp = world["provenance"], candidate["provenance"]
    common = {
        "source": asdict(bundle.source), "source_kind": bundle.source.kind,
        "derived_from_real_match": bundle.source.kind == REAL_KIND,
        "proposal_origin": "prefix_measurement_derived", "inferred_from_measurements": True,
        "measurement_exact": False, "real_data_certified": False,
        "future_information_used": False, "events_exposed": False,
    }
    for key, expected in common.items():
        if canonical(wp.get(key)) != canonical(expected) or canonical(cp.get(key)) != canonical(expected):
            raise ValueError("PROPOSAL_PROVENANCE")
    _require_keys(wp["cutoff"], CUTOFF_KEYS, "CUTOFF_SCHEMA")
    period, frame_id, _ = _key(wp["cutoff"])
    if (
        world["anchor_key"] != encode_anchor_key(bundle.source.match_id, str(period), str(frame_id))
        or cp.get("anchor_key") != world["anchor_key"]
        or wp.get("context") != CONTEXT
        or wp.get("scenario_semantics") != "hypothetical_assumption"
        or wp.get("cohort") != "assumption_conditional_context_unknown"
        or not _hash(wp.get("source_prefix_digest"))
        or cp.get("source_prefix_digest_sha256") != wp["source_prefix_digest"]
        or cp.get("horizon_s") != world["horizon_s"]
        or cp.get("world_bundle_digest_sha256") != digest(bundle.world_json)
        or cp.get("config_digest_sha256") != digest(canonical(world["config"]))
        or cp.get("plans_digest_sha256") != digest(canonical(candidate["plans"]))
    ):
        raise ValueError("PROPOSAL_BINDING")


def _verify_world_math(world):
    h, config, holder = world["horizon_s"], world["config"], world["holder_id"]
    _require_keys(config, {"horizon", "roster", "contact_radius", "capture_speed_limit",
                           "min_dwell", "max_pair_checks"}, "CONFIG_SCHEMA")
    roster = config["roster"]
    if (
        h not in HORIZONS or config["horizon"] != h or config["contact_radius"] != "1/2"
        or config["capture_speed_limit"] != "12/1" or config["min_dwell"] != "1/5"
        or type(config["max_pair_checks"]) is not int or config["max_pair_checks"] != 576
        or type(roster) is not dict or not all(_token(p) and _token(t) for p, t in roster.items())
        or sorted(Counter(roster.values()).values()) != [11, 11] or holder not in roster
    ):
        raise ValueError("CONFIG_BINDING")
    _require_keys(world["nominal_states"], roster.keys(), "NOMINAL_ROSTER")
    states = {}
    for pid, state in world["nominal_states"].items():
        _require_keys(state, set(STATE_FIELDS), "STATE_SCHEMA")
        states[pid] = tuple(q(state[k]) for k in STATE_FIELDS)
        if any((v * 100).denominator != 1 for v in states[pid]):
            raise ValueError("STATE_LATTICE")
    quality = world["provenance"]["diagnostics"]
    if (
        quality.get("diagnostic_only") is not True or quality.get("certified_trajectory") is not False
        or quality.get("world_complete") is not True or quality.get("world_quality_ok") is not True
        or quality.get("gross_step_flagged") is not False
        or world["worlds"] != _worlds(roster, holder, states, q(h), quality)
    ):
        raise ValueError("WORLD_ROSTER_QUALITY_OR_SHIFT")


def _valid_plan(plan, world):
    _require_keys(plan, {"schema_version", "regime", "horizon_s", "config_digest_sha256",
                         "initial_holder", "ball_path", "passes", "id"}, "PLAN_SCHEMA")
    for row in plan["passes"]:
        _require_keys(row, {"passer", "receiver", "release", "receive"}, "PASS_SCHEMA")
    return (
        plan["schema_version"] == "rton.empirical.candidate_plan.v1"
        and plan["regime"] == "exact_rational_cv" and plan["horizon_s"] == world["horizon_s"]
        and plan["initial_holder"] == world["holder_id"] and 1 <= len(plan["passes"]) <= 2
        and plan["config_digest_sha256"] == digest(canonical(world["config"]))
        and plan["id"] == compute_plan_id(plan)
    )


def approval_payload(bundle, *, expires_at, issued_at, max_pair_checks=576, max_block_checks=1152):
    """Encode the exact scope a trusted admission decision must independently seal."""
    if (
        type(issued_at) is not int or type(expires_at) is not int
        or not 0 < expires_at - issued_at <= 1800
    ):
        raise ValueError("APPROVAL_INTERVAL")
    if (
        type(max_pair_checks) is not int or not 0 <= max_pair_checks <= 576
        or type(max_block_checks) is not int or not 0 <= max_block_checks <= 1152
    ):
        raise ValueError("APPROVAL_CAP")
    _validate_source(bundle.source)
    world, candidates = _verify_proposals(bundle)
    return canonical({
        "schema_version": APPROVAL_SCHEMA, "scope": "conditional_geometry_only",
        "source": asdict(bundle.source), "anchor_key": world["anchor_key"],
        "horizon_s": world["horizon_s"], "source_prefix_digest": world["provenance"]["source_prefix_digest"],
        "world_sha256": digest(bundle.world_json), "candidate_sha256": digest(bundle.candidate_json),
        "config_sha256": digest(canonical(world["config"])),
        "plans_sha256": digest(canonical(candidates["plans"])),
        "issued_at": issued_at, "expires_at": expires_at,
        "max_pair_checks": max_pair_checks, "max_block_checks": max_block_checks,
    })


def evaluate(bundle, approval_json, *, trusted_approval_sha256, now, checkpoint=None, emit=None):
    """Verify the trusted exact approval before evaluating the two matched methods."""
    if type(approval_json) is not str or not _hash(trusted_approval_sha256) or not hmac.compare_digest(
        digest(approval_json), trusted_approval_sha256
    ):
        raise ValueError("UNTRUSTED_APPROVAL")
    approval = load_json_no_duplicate_keys(approval_json)
    fields = ("issued_at", "expires_at", "max_pair_checks", "max_block_checks")
    if type(approval) is not dict or not all(type(approval.get(k)) is int for k in fields):
        raise ValueError("APPROVAL_SCHEMA")
    if type(now) is not int or not approval["issued_at"] <= now < approval["expires_at"]:
        raise ValueError("APPROVAL_STALE_OR_PREMATURE")
    if approval_json != approval_payload(bundle, **{k: approval[k] for k in fields}):
        raise ValueError("APPROVAL_BINDING_MISMATCH")
    if bundle.source.kind == REAL_KIND and (not callable(checkpoint) or not callable(emit)):
        raise ValueError("REAL_EVALUATION_WORKER_CONTRACT")
    world, candidates = json.loads(bundle.world_json), json.loads(bundle.candidate_json)
    return evaluate_matched(
        candidates["plans"], world["worlds"], world["config"],
        max_pair_checks=approval["max_pair_checks"], max_block_checks=approval["max_block_checks"],
        checkpoint=checkpoint, emit=emit,
    )
