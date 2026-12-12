"""Independent synthetic 11v11 NPZ and world-bundle fixtures for Phase 1 (042) acceptance.

Derived independently within ``v3/rton/empirical/phase1_042/acceptance/**``.
Real tracking data is never touched.
"""

from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256
from v3.rton.empirical.eligibility.fixtures import make_default_11v11_roster
from v3.rton.empirical.storage.backend import (
    SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION,
    _ensure_owned_synthetic_path,
)
from v3.rton.empirical.storage.fixtures import (
    SyntheticNpzFixtureBundle,
    build_synthetic_tracking_arrays,
)
from v3.rton.empirical.storage.io_tracker import TrackedArchiveReader
from v3.rton.empirical.storage.zip_stored import open_stored_member, parse_zip_directory

OWNED_ACCEPTANCE_DIR = Path(__file__).resolve().parent


def _resolve_acceptance_roots(allowed_roots: Optional[Sequence[Path]]) -> Tuple[Path, ...]:
    if allowed_roots is None:
        return (OWNED_ACCEPTANCE_DIR,)
    return tuple(Path(r).resolve() for r in allowed_roots)


def write_custom_11v11_npz_fixture(
    *,
    output_dir: Path,
    fixture_name: str,
    match_id: str,
    provider: str = "idsse",
    pitch_status: str = "provider_documented",
    period: int = 1,
    start_fid: int = 1000,
    count: int = 30,
    start_ts: Fraction = Fraction(0, 1),
    dt_s: Fraction = Fraction(1, 25),
    on_pitch_fill: int = -1,
    include_events_canary: bool = False,
    state_fn: Callable[[int, str, str], Tuple[float, float, float, float]],
    ball_fn: Callable[[Fraction], Tuple[float, float]],
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Write a deterministic synthetic 11v11 ZIP_STORED NPZ + event-free index."""
    roots = _resolve_acceptance_roots(allowed_roots)
    out_dir = _ensure_owned_synthetic_path(Path(output_dir), roots)
    out_dir.mkdir(parents=True, exist_ok=True)

    roster_list = [dict(r) for r in make_default_11v11_roster()]
    arrays, index_entries = build_synthetic_tracking_arrays(
        roster=roster_list,
        period_configs=((period, start_fid, count, start_ts, dt_s),),
        holder_id="home_01",
        on_pitch_fill=on_pitch_fill,
        include_ball_z=True,
        include_ball_in_play=True,
    )

    for k in range(count):
        t_q = start_ts + k * dt_s
        t_f = float(t_q)
        bx, by = ball_fn(t_q)
        arrays["xy"][k, -1, 0] = bx
        arrays["xy"][k, -1, 1] = by
        for p_idx, p_desc in enumerate(roster_list):
            pid = str(p_desc["player_id"])
            tid = str(p_desc["team_id"])
            x0, y0, vx, vy = state_fn(p_idx, pid, tid)
            arrays["xy"][k, p_idx, 0] = x0 + vx * t_f
            arrays["xy"][k, p_idx, 1] = y0 + vy * t_f
            arrays["velocity"][k, p_idx, 0] = vx
            arrays["velocity"][k, p_idx, 1] = vy

    if include_events_canary:
        arrays["events_canary"] = np.arange(64, dtype=np.int64)

    npz_path = out_dir / f"{fixture_name}.arrays.npz"
    index_path = out_dir / f"{fixture_name}.npz_index.json"
    with npz_path.open("wb") as fh:
        np.savez(fh, **arrays)

    events_byte_range: Optional[List[int]] = None
    if include_events_canary:
        arch_size = npz_path.stat().st_size
        with npz_path.open("rb") as fh:
            tr = TrackedArchiveReader(fh, archive_size=arch_size)
            zd = parse_zip_directory(tr)
            mem = open_stored_member(tr, zd, "events_canary.npy")
            events_byte_range = [mem.meta.lfh_offset, mem.data_end]

    archive_bytes = npz_path.read_bytes()
    archive_sha256 = hashlib.sha256(archive_bytes).hexdigest()
    fp_hex = hashlib.sha256(f"synthetic_npz|{match_id}|{provider}|{archive_sha256}".encode("utf-8")).hexdigest()

    raw_sha_pairs = [
        [f"{fixture_name}_home.synthetic", hashlib.sha256(b"synth_042_home").hexdigest()],
        [f"{fixture_name}_away.synthetic", hashlib.sha256(b"synth_042_away").hexdigest()],
        [f"{fixture_name}_events.synthetic", hashlib.sha256(b"synth_042_events").hexdigest()],
    ]

    index_obj: Dict[str, Any] = {
        "schema_version": SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION,
        "source_kind": "synthetic_fixture",
        "npz_file": npz_path.name,
        "provenance": {
            "contract_version": "v2-001b.1",
            "source_kind": "synthetic_fixture",
            "provider": provider,
            "match_id": match_id,
            "raw_sha256": raw_sha_pairs,
            "match_fingerprint_sha256": fp_hex,
            "official_checksum_verified": False,
            "license_status": "synthetic_test_fixture_only",
            "pitch_status": pitch_status,
            "pitch_dimensions_m": ["105/1", "68/1"],
            "source_convention": "lower_left_metres_synthetic",
            "read_backend": "bounded_zip_stored_npy_slice",
            "archive_provenance": {
                "trusted_archive_sha256": archive_sha256,
                "archive_size_bytes": len(archive_bytes),
                "float_to_rational_policy": "round_trip_decimal_str_to_fraction",
                "real_archive_identity_limitation": (
                    "Bounded reader does not compute O(N) CRC32 or full-archive SHA-256 at query time."
                ),
            },
        },
        "roster": roster_list,
        "frames_index": index_entries,
    }
    if events_byte_range is not None:
        index_obj["events_byte_range"] = events_byte_range

    index_path.write_text(json.dumps(index_obj, indent=2, sort_keys=True), encoding="utf-8")

    return SyntheticNpzFixtureBundle(
        index_path=index_path,
        npz_path=npz_path,
        match_id=match_id,
        match_fingerprint_sha256=fp_hex,
        archive_sha256=archive_sha256,
        roster=tuple(roster_list),
        expected_arrays=arrays,
        expected_index_entries=tuple(index_entries),
    )


def build_independent_reachable_11v11_npz(
    output_dir: Path,
    *,
    fixture_name: str = "acc042_reachable_11v11",
    match_id: str = "synth_042_reachable_01",
    include_events_canary: bool = False,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Representative 11v11 fixture (same geometry as 041 bench_reachable_11v11: 1/64/64 retained)."""

    def _state(p_idx: int, pid: str, tid: str) -> Tuple[float, float, float, float]:
        if pid == "home_01":
            return (20.0, 20.0, 0.2, 0.0)
        if pid == "home_02":
            return (22.4, 20.0, 0.2, 0.0)
        if pid == "home_03":
            return (25.4, 20.0, 0.2, 0.0)
        if pid == "home_04":
            return (21.6, 22.8, 0.2, 0.0)
        if pid == "home_05":
            return (23.2, 17.6, 0.0, 0.2)
        if tid == "home":
            return (78.0 + float(p_idx) * 2.0, 12.0 + float(p_idx % 4) * 4.0, 0.0, 0.0)
        if pid == "away_01":
            return (23.8, 20.4, 0.0, 0.0)
        return (86.0 + float(p_idx - 11) * 1.5, 42.0 + float((p_idx - 11) % 4) * 4.0, 0.0, 0.0)

    def _ball(t_q: Fraction) -> Tuple[float, float]:
        return (20.1 + 0.2 * float(t_q), 20.0)

    return write_custom_11v11_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        start_ts=Fraction(0, 1),
        count=30,
        dt_s=Fraction(1, 25),
        include_events_canary=include_events_canary,
        state_fn=_state,
        ball_fn=_ball,
        allowed_roots=allowed_roots,
    )


def build_independent_dense_reachable_11v11_npz(
    output_dir: Path,
    *,
    fixture_name: str = "acc042_dense_reachable_11v11",
    match_id: str = "synth_042_dense_reachable_01",
    close_defender: bool = True,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Dense 11v11 fixture saturating H=2/5 at its true structural maximum (40) and H=1/1, 2/1 at 64.

    All 10 home teammates sit 0.55--0.58 m from stationary holder home_01 (beyond the 0.5 m
    ball contact radius for unique holder identification, and within the 12 m/s * 1/20 s = 0.60 m
    capture distance), so every 1-pass schedule on ticks 1..4 is eligible (10 * 4 = 40), while
    2-pass schedules are structurally impossible at H=2/5 under min_dwell=1/5 s and 1/20 s grid.
    """
    teammate_offsets: Dict[str, Tuple[float, float]] = {
        "home_02": (0.55, 0.00),
        "home_03": (-0.55, 0.00),
        "home_04": (0.00, 0.55),
        "home_05": (0.00, -0.55),
        "home_06": (0.56, 0.06),
        "home_07": (0.56, -0.06),
        "home_08": (-0.56, 0.06),
        "home_09": (-0.56, -0.06),
        "home_10": (0.06, 0.56),
        "home_11": (0.06, -0.56),
    }

    def _state(p_idx: int, pid: str, tid: str) -> Tuple[float, float, float, float]:
        if pid == "home_01":
            return (20.0, 20.0, 0.0, 0.0)
        if pid in teammate_offsets:
            dx, dy = teammate_offsets[pid]
            return (20.0 + dx, 20.0 + dy, 0.0, 0.0)
        if pid == "away_01" and close_defender:
            return (20.55, 20.50, 0.0, 0.0)
        return (86.0 + float(p_idx - 11) * 1.5, 42.0 + float((p_idx - 11) % 4) * 4.0, 0.0, 0.0)

    def _ball(_t_q: Fraction) -> Tuple[float, float]:
        return (20.0, 20.0)

    return write_custom_11v11_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        start_ts=Fraction(0, 1),
        count=30,
        dt_s=Fraction(1, 25),
        include_events_canary=False,
        state_fn=_state,
        ball_fn=_ball,
        allowed_roots=allowed_roots,
    )


def build_independent_witness_11v11_npz(
    output_dir: Path,
    *,
    fixture_name: str = "acc042_witness_11v11",
    match_id: str = "synth_042_witness_01",
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """11v11 fixture with exact closed contact d^2=1/4 and latent joint_E=INVALID vs relaxed_E=VALID."""

    def _state(p_idx: int, pid: str, tid: str) -> Tuple[float, float, float, float]:
        if pid == "home_01":
            return (20.0, 20.0, 0.0, 0.0)
        if pid == "home_02":
            return (23.6, 20.0, 0.0, 0.0)
        if pid == "home_03":
            return (27.2, 20.0, 0.0, 0.0)
        if tid == "home":
            return (80.0 + float(p_idx) * 2.0, 10.0 + float(p_idx % 4) * 4.0, 0.0, 0.0)
        if pid == "away_01":
            return (21.8, 20.37, 0.0, 0.0)
        if pid == "away_02":
            return (27.2, 19.74, 0.0, 0.0)
        if pid == "away_03":
            return (22.6, 20.50, 0.0, 0.0)
        return (92.0 + float(p_idx - 11) * 1.2, 44.0 + float((p_idx - 11) % 4) * 4.0, 0.0, 0.0)

    def _ball(_t_q: Fraction) -> Tuple[float, float]:
        return (20.1, 20.0)

    return write_custom_11v11_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        start_ts=Fraction(0, 1),
        count=30,
        dt_s=Fraction(1, 25),
        include_events_canary=False,
        state_fn=_state,
        ball_fn=_ball,
        allowed_roots=allowed_roots,
    )


def build_independent_empty_11v11_npz(
    output_dir: Path,
    *,
    fixture_name: str = "acc042_empty_11v11",
    match_id: str = "synth_042_empty_01",
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """11v11 fixture where all teammates are > 60m away -> 0 eligible candidates."""

    def _state(p_idx: int, pid: str, tid: str) -> Tuple[float, float, float, float]:
        if pid == "home_01":
            return (10.0, 20.0, 0.0, 0.0)
        if tid == "home":
            return (75.0 + float(p_idx) * 2.0, 20.0 + float(p_idx % 3) * 3.0, 0.0, 0.0)
        return (88.0 + float(p_idx - 11) * 1.5, 45.0, 0.0, 0.0)

    def _ball(_t_q: Fraction) -> Tuple[float, float]:
        return (10.1, 20.0)

    return write_custom_11v11_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        start_ts=Fraction(0, 1),
        count=30,
        dt_s=Fraction(1, 25),
        include_events_canary=False,
        state_fn=_state,
        ball_fn=_ball,
        allowed_roots=allowed_roots,
    )


def build_synthetic_world_bundle(
    *,
    anchor_key: str = "synth_direct_02|1|1030",
    horizon_s: str = "1/1",
    nominal_states: Dict[str, Dict[str, str]],
    roster: Dict[str, str],
    holder_id: str = "home_01",
    max_pair_checks: int = 576,
    estimator_regime: str = "cv_lattice_042",
) -> Dict[str, Any]:
    """Construct a valid exact-rational 9-world ``rton.empirical.world_bundle.v1`` directly."""
    shifts = (
        ("nominal", "nominal", Fraction(0), Fraction(0)),
        ("pos_px", "position", Fraction(1, 4), Fraction(0)),
        ("pos_nx", "position", Fraction(-1, 4), Fraction(0)),
        ("pos_py", "position", Fraction(0), Fraction(1, 4)),
        ("pos_ny", "position", Fraction(0), Fraction(-1, 4)),
        ("vel_px", "velocity", Fraction(1, 4), Fraction(0)),
        ("vel_nx", "velocity", Fraction(-1, 4), Fraction(0)),
        ("vel_py", "velocity", Fraction(0), Fraction(1, 4)),
        ("vel_ny", "velocity", Fraction(0), Fraction(-1, 4)),
    )
    h_q = Fraction(horizon_s)
    focal_team = roster[holder_id]
    worlds: List[Dict[str, Any]] = []
    for wid, skind, dx, dy in shifts:
        pp: Dict[str, List[List[str]]] = {}
        for pid in sorted(roster.keys()):
            st = nominal_states[pid]
            x0 = Fraction(st["x_m"])
            y0 = Fraction(st["y_m"])
            vx = Fraction(st["vx_mps"])
            vy = Fraction(st["vy_mps"])
            if roster[pid] != focal_team:
                if skind == "position":
                    x0 += dx
                    y0 += dy
                elif skind == "velocity":
                    vx += dx
                    vy += dy
            x1 = x0 + vx * h_q
            y1 = y0 + vy * h_q
            pp[pid] = [
                ["0/1", f"{x0.numerator}/{x0.denominator}", f"{y0.numerator}/{y0.denominator}"],
                [horizon_s, f"{x1.numerator}/{x1.denominator}", f"{y1.numerator}/{y1.denominator}"],
            ]
        worlds.append({"id": wid, "complete": True, "quality_ok": True, "player_paths": pp})

    pref_digest = compute_canonical_sha256({"synthetic_prefix": anchor_key})
    prov: Dict[str, Any] = {
        "source_kind": "synthetic_fixture",
        "derived_from_real_match": False,
        "proposal_origin": "prefix_measurement_derived",
        "inferred_from_measurements": True,
        "measurement_exact": False,
        "future_information_used": False,
        "events_exposed": False,
        "anchor_key": anchor_key,
        "estimator_regime": estimator_regime,
        "source_prefix_digest_sha256": pref_digest,
        "diagnostics": {
            "diagnostic_only": True,
            "certified_trajectory": False,
            "gross_step_flagged": False,
            "complete": True,
            "quality_ok": True,
        },
    }

    return {
        "schema_version": "rton.empirical.world_bundle.v1",
        "status": "PROPOSALS_READY",
        "anchor_key": anchor_key,
        "horizon_s": horizon_s,
        "holder_id": holder_id,
        "config": {
            "horizon": horizon_s,
            "contact_radius": "1/2",
            "capture_speed_limit": "12/1",
            "min_dwell": "1/5",
            "roster": dict(roster),
            "max_pair_checks": max_pair_checks,
        },
        "nominal_states": nominal_states,
        "worlds": worlds,
        "provenance": prov,
    }


__all__ = [
    "OWNED_ACCEPTANCE_DIR",
    "build_independent_dense_reachable_11v11_npz",
    "build_independent_empty_11v11_npz",
    "build_independent_reachable_11v11_npz",
    "build_independent_witness_11v11_npz",
    "build_synthetic_world_bundle",
    "write_custom_11v11_npz_fixture",
]
