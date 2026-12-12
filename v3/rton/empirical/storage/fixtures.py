"""Deterministic synthetic NPZ + event-free index fixture builder for R09 storage tests.

All fixtures carry ``source_kind="synthetic_fixture"`` and are restricted to
owned paths under ``v3/rton/empirical/storage/`` (or explicit test roots).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from v3.rton.empirical.eligibility.fixtures import make_default_11v11_roster
from v3.rton.empirical.eligibility.rationals import format_canonical_rational
from v3.rton.empirical.storage.backend import (
    OWNED_STORAGE_DIR,
    SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION,
    _ensure_owned_synthetic_path,
)


@dataclass(frozen=True)
class SyntheticNpzFixtureBundle:
    """Paths and separately known ground-truth expectations for a synthetic NPZ fixture."""

    index_path: Path
    npz_path: Path
    match_id: str
    match_fingerprint_sha256: str
    archive_sha256: str
    roster: Tuple[Dict[str, str], ...]
    expected_arrays: Dict[str, np.ndarray]
    expected_index_entries: Tuple[Dict[str, Any], ...]


def build_synthetic_tracking_arrays(
    *,
    roster: Sequence[Mapping[str, str]],
    period_configs: Sequence[Tuple[int, int, int, Fraction, Fraction]],
    holder_id: Optional[str] = "home_01",
    on_pitch_fill: int = -1,
    include_ball_z: bool = True,
    include_ball_in_play: bool = True,
) -> Tuple[Dict[str, np.ndarray], List[Dict[str, Any]]]:
    """Build deterministic synthetic V2-layout arrays and index rows.

    ``period_configs`` entries: ``(period, start_fid, count, start_t_s, dt_s)``.
    """
    num_players = len(roster)
    num_entities = num_players + 1
    total_rows = sum(cfg[2] for cfg in period_configs)

    keys = np.zeros((total_rows, 2), dtype=np.int64)
    timestamps = np.zeros((total_rows,), dtype=np.float64)
    source_timestamps = np.zeros((total_rows, 1), dtype=np.float64)
    xy = np.zeros((total_rows, num_entities, 2), dtype=np.float64)
    velocity = np.zeros((total_rows, num_entities, 2), dtype=np.float64)
    valid = np.ones((total_rows, num_entities), dtype=bool)
    velocity_valid = np.ones((total_rows, num_entities), dtype=bool)
    row_present = np.ones((total_rows, 1), dtype=bool)
    ball_conflict = np.zeros((total_rows,), dtype=bool)
    on_pitch = np.full((total_rows, num_players), on_pitch_fill, dtype=np.int64)
    ball_z_m = np.full((total_rows,), 0.12, dtype=np.float64)
    ball_z_valid = np.ones((total_rows,), dtype=bool)
    ball_in_play = np.ones((total_rows,), dtype=np.int64)

    index_entries: List[Dict[str, Any]] = []
    row_idx = 0
    for period, start_fid, count, start_ts, dt_s in period_configs:
        for k in range(count):
            fid = start_fid + k * 2  # Non-contiguous stride=2 vs storage_row_index
            t_q = start_ts + k * dt_s
            t_f = float(t_q)
            keys[row_idx, 0] = period
            keys[row_idx, 1] = fid
            timestamps[row_idx] = t_f
            source_timestamps[row_idx, 0] = t_f

            # Ball at exact grid coordinates (10 + 0.04*k, 20)
            bx = float(Fraction(10, 1) + k * Fraction(1, 25))
            by = 20.0
            xy[row_idx, -1, 0] = bx
            xy[row_idx, -1, 1] = by
            velocity[row_idx, -1, 0] = 1.0
            velocity[row_idx, -1, 1] = 0.0

            for p_idx, p_desc in enumerate(roster):
                pid = str(p_desc["player_id"])
                if pid == holder_id:
                    px = float(Fraction(10, 1) + k * Fraction(1, 25) - Fraction(1, 5))
                    py = 20.0
                    vx, vy = 1.0, 0.0
                else:
                    team_off = 0.0 if p_desc["team_id"] == "home" else 30.0
                    px = 15.0 + team_off + float(p_idx % 6) * 4.0 + 0.5 * t_f
                    py = 5.0 + float((p_idx // 6) + 1) * 8.0
                    vx, vy = 0.5, 0.0
                xy[row_idx, p_idx, 0] = px
                xy[row_idx, p_idx, 1] = py
                velocity[row_idx, p_idx, 0] = vx
                velocity[row_idx, p_idx, 1] = vy

            index_entries.append(
                {
                    "period": period,
                    "source_frame_id": fid,
                    "t_s": format_canonical_rational(t_q),
                    "storage_row_index": row_idx,
                }
            )
            row_idx += 1

    arrays: Dict[str, np.ndarray] = {
        "keys": keys,
        "timestamps": timestamps,
        "source_timestamps": source_timestamps,
        "xy": xy,
        "valid": valid,
        "row_present": row_present,
        "ball_conflict": ball_conflict,
        "on_pitch": on_pitch,
        "velocity": velocity,
        "velocity_valid": velocity_valid,
    }
    if include_ball_z:
        arrays["ball_z_m"] = ball_z_m
        arrays["ball_z_valid"] = ball_z_valid
    if include_ball_in_play:
        arrays["ball_in_play"] = ball_in_play
    return arrays, index_entries


def write_synthetic_npz_fixture(
    *,
    output_dir: Path,
    fixture_name: str,
    match_id: str = "SYNTH_NPZ_001",
    provider: str = "idsse",
    pitch_status: str = "provider_documented",
    pitch_dimensions_m: Tuple[Fraction, Fraction] = (Fraction(105, 1), Fraction(68, 1)),
    roster: Optional[Sequence[Mapping[str, str]]] = None,
    period_configs: Sequence[Tuple[int, int, int, Fraction, Fraction]] = (
        (1, 1000, 40, Fraction(99, 1), Fraction(1, 25)),
    ),
    holder_id: Optional[str] = "home_01",
    on_pitch_fill: int = -1,
    include_ball_z: bool = True,
    include_ball_in_play: bool = True,
    extra_arrays: Optional[Mapping[str, np.ndarray]] = None,
    include_events_canary: bool = False,
    allowed_roots: Optional[Sequence[Path]] = None,
) -> SyntheticNpzFixtureBundle:
    """Write a synthetic ``ZIP_STORED`` ``.npz`` and event-free ``.npz_index.json``."""
    roots = tuple(allowed_roots) if allowed_roots is not None else (OWNED_STORAGE_DIR,)
    out_dir = _ensure_owned_synthetic_path(Path(output_dir), roots)
    out_dir.mkdir(parents=True, exist_ok=True)

    roster_list = [dict(r) for r in (roster if roster is not None else make_default_11v11_roster())]
    arrays, index_entries = build_synthetic_tracking_arrays(
        roster=roster_list,
        period_configs=period_configs,
        holder_id=holder_id,
        on_pitch_fill=on_pitch_fill,
        include_ball_z=include_ball_z,
        include_ball_in_play=include_ball_in_play,
    )
    if extra_arrays:
        for k, v in extra_arrays.items():
            arrays[k] = v
    if include_events_canary:
        arrays["events_canary"] = np.arange(64, dtype=np.int64)

    npz_path = out_dir / f"{fixture_name}.arrays.npz"
    index_path = out_dir / f"{fixture_name}.npz_index.json"

    with npz_path.open("wb") as f:
        np.savez(f, **arrays)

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
            "pitch_dimensions_m": [
                format_canonical_rational(pitch_dimensions_m[0]),
                format_canonical_rational(pitch_dimensions_m[1]),
            ],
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

    if len(index_entries) > 200:
        index_text = json.dumps(index_obj, separators=(",", ":"), sort_keys=True)
    else:
        index_text = json.dumps(index_obj, indent=2, sort_keys=True)
    index_path.write_text(index_text, encoding="utf-8")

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
