"""Additive synthetic NPZ fixture builders strictly confined to pipeline_040 owned paths."""

from __future__ import annotations

import hashlib
import json
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from v3.rton.empirical.eligibility.fixtures import make_default_11v11_roster
from v3.rton.empirical.eligibility.rationals import format_canonical_rational
from v3.rton.empirical.storage.backend import (
    SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION,
    _ensure_owned_synthetic_path,
)
from v3.rton.empirical.storage.fixtures import (
    SyntheticNpzFixtureBundle,
    build_synthetic_tracking_arrays,
    write_synthetic_npz_fixture,
)

OWNED_PIPELINE_DIR = Path(__file__).resolve().parent


def _resolve_pipeline_roots(allowed_roots: Optional[Sequence[Path]]) -> Tuple[Path, ...]:
    if allowed_roots is None:
        return (OWNED_PIPELINE_DIR,)
    roots = tuple(Path(r).resolve() for r in allowed_roots)
    for r in roots:
        # Ensure all roots remain strictly inside OWNED_PIPELINE_DIR
        try:
            r.relative_to(OWNED_PIPELINE_DIR)
        except ValueError as exc:
            raise ValueError(f"Fixture allowed_root {str(r)!r} escapes owned pipeline_040 subtree") from exc
    return roots


def _write_custom_11v11_npz_fixture(
    *,
    output_dir: Path,
    fixture_name: str,
    match_id: str,
    provider: str = "idsse",
    pitch_status: str = "provider_documented",
    period: int = 1,
    start_fid: int = 1000,
    count: int = 40,
    start_ts: Fraction = Fraction(10, 1),
    dt_s: Fraction = Fraction(1, 25),
    on_pitch_fill: int = -1,
    include_events_canary: bool = False,
    state_fn: Callable[[int, str, str], Tuple[float, float, float, float]],
    ball_fn: Callable[[Fraction], Tuple[float, float]],
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Write a deterministic synthetic 11v11 ZIP_STORED NPZ + event-free index under owned pipeline_040."""
    roots = _resolve_pipeline_roots(allowed_roots)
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
        from v3.rton.empirical.storage.io_tracker import TrackedArchiveReader
        from v3.rton.empirical.storage.zip_stored import open_stored_member, parse_zip_directory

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
        [f"{fixture_name}_home.synthetic", hashlib.sha256(b"synth_npz_home").hexdigest()],
        [f"{fixture_name}_away.synthetic", hashlib.sha256(b"synth_npz_away").hexdigest()],
        [f"{fixture_name}_events.synthetic", hashlib.sha256(b"synth_npz_events").hexdigest()],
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
                    "Bounded reader does not compute O(N) CRC32 or full-archive SHA-256 at query time; "
                    "real unindexed archives remain BLOCKED pending owner-approved offline index provenance."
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


def build_reachable_11v11_npz_fixture(
    output_dir: Path,
    *,
    fixture_name: str = "reachable_11v11",
    match_id: str = "synth_r10c_reachable_01",
    on_pitch_fill: int = -1,
    include_events_canary: bool = False,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Build 11v11 fixture with reachable focal trio (H=2/5 1-pass only, H=1/1 & H=2/1 1-pass+2-pass VALID)."""
    def _state(p_idx: int, pid: str, tid: str) -> Tuple[float, float, float, float]:
        if pid == "home_01":
            return (20.0, 20.0, 0.2, 0.0)
        if pid == "home_02":
            return (22.4, 20.0, 0.2, 0.0)
        if pid == "home_03":
            return (25.4, 20.0, 0.2, 0.0)
        if tid == "home":
            return (75.0 + float(p_idx) * 2.0, 10.0 + float(p_idx % 4) * 4.0, 0.0, 0.0)
        return (85.0 + float(p_idx - 11) * 1.5, 42.0 + float((p_idx - 11) % 4) * 4.0, 0.0, 0.0)

    def _ball(t_q: Fraction) -> Tuple[float, float]:
        # Strictly nearest to home_01 (0.1 m offset) across entire prefix
        return (20.1 + 0.2 * float(t_q), 20.0)

    return _write_custom_11v11_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        start_ts=Fraction(0, 1),
        count=30,
        dt_s=Fraction(1, 25),
        on_pitch_fill=on_pitch_fill,
        include_events_canary=include_events_canary,
        state_fn=_state,
        ball_fn=_ball,
        allowed_roots=allowed_roots,
    )


def build_joint_vs_relaxed_witness_11v11_npz_fixture(
    output_dir: Path,
    *,
    fixture_name: str = "joint_vs_relaxed_11v11",
    match_id: str = "synth_r10c_witness_01",
    on_pitch_fill: int = -1,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Build 11v11 fixture with exact closed contact (d^2=1/4) and latent joint!=relaxed 2-pass witness."""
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
            # Blocks Block 0 flight 1 midpoint (21.8, 20.0) in all worlds except pos_py (+0.25 y -> 20.62)
            # while keeping home_01's holder proximity unambiguous and staying >=1.8 m clear of Block 1.
            return (21.8, 20.37, 0.0, 0.0)
        if pid == "away_02":
            # Blocks Block 1 at home_03 in all worlds except pos_ny (-0.25 y -> 19.49)
            return (27.2, 19.74, 0.0, 0.0)
        if pid == "away_03":
            # Exact closed contact boundary d^2 = 1/4 (0.50 m) along Block 0 flight 1 in nominal; clears in pos_py
            return (22.6, 20.50, 0.0, 0.0)
        return (92.0 + float(p_idx - 11) * 1.2, 44.0 + float((p_idx - 11) % 4) * 4.0, 0.0, 0.0)

    def _ball(_t_q: Fraction) -> Tuple[float, float]:
        return (20.1, 20.0)

    return _write_custom_11v11_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        start_ts=Fraction(0, 1),
        count=30,
        dt_s=Fraction(1, 25),
        on_pitch_fill=on_pitch_fill,
        include_events_canary=False,
        state_fn=_state,
        ball_fn=_ball,
        allowed_roots=allowed_roots,
    )


def build_empty_candidate_11v11_npz_fixture(
    output_dir: Path,
    *,
    fixture_name: str = "empty_candidates_11v11",
    match_id: str = "synth_r10c_empty_01",
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Build clean 11v11 fixture where all teammates are >= 55m away (0 eligible plans)."""
    roots = _resolve_pipeline_roots(allowed_roots)
    return write_synthetic_npz_fixture(
        output_dir=output_dir,
        fixture_name=fixture_name,
        match_id=match_id,
        provider="idsse",
        pitch_status="provider_documented",
        period_configs=((1, 1000, 40, Fraction(99, 1), Fraction(1, 25)),),
        holder_id="home_01",
        on_pitch_fill=-1,
        allowed_roots=roots,
    )


__all__ = [
    "OWNED_PIPELINE_DIR",
    "build_empty_candidate_11v11_npz_fixture",
    "build_joint_vs_relaxed_witness_11v11_npz_fixture",
    "build_reachable_11v11_npz_fixture",
]
