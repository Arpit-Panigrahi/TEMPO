"""Bounded synthetic NPZ storage backend with dual-cutoff and byte-cap enforcement.

Provides:
- ``SyntheticNpzArchiveReader``: direct bounded ``ZIP_STORED`` + NPY row-slice
  reader restricted strictly to owned synthetic paths.
- ``SyntheticNpzIndexedBackend``: event-free indexed prefix/posthoc reader
  returning ``IndexReadResult`` compatible with R08-B ``BoundedWindowReader``.
"""

from __future__ import annotations

import json
import math
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from v3.rton.empirical.eligibility.backend import IndexReadResult
from v3.rton.empirical.eligibility.rationals import (
    format_canonical_rational,
    parse_canonical_rational_str,
    require_strict_int,
)
from v3.rton.empirical.storage.errors import (
    BlockedStorageAccessError,
    NpyFormatError,
    StorageBudgetExceededError,
    StorageIndexError,
    StorageLeakageError,
)
from v3.rton.empirical.storage.io_tracker import ByteRange, StorageIOStats, TrackedArchiveReader
from v3.rton.empirical.storage.npy_slice import (
    NpyMemberLayout,
    SliceReadMode,
    parse_npy_member_header,
    read_npy_row_slice,
)
from v3.rton.empirical.storage.zip_stored import (
    ZipArchiveDirectory,
    build_forbidden_member_ranges,
    open_stored_member,
    parse_zip_directory,
    refuse_full_archive_load,
)

OWNED_STORAGE_DIR = Path(__file__).resolve().parent
SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION = "rton.synthetic_npz_indexed_fixture.v1"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)

_FORBIDDEN_REAL_PATH_SEGMENTS = (
    "v2/runtime/cache",
    "v2/experiments",
    "data/metrica",
    "data/idsse",
)

_REQUIRED_NPZ_MEMBERS = (
    "keys.npy",
    "timestamps.npy",
    "xy.npy",
    "valid.npy",
    "row_present.npy",
    "ball_conflict.npy",
    "on_pitch.npy",
)
_OPTIONAL_NPZ_MEMBERS = ("ball_z_m.npy", "ball_z_valid.npy", "ball_in_play.npy")


def _ensure_owned_synthetic_path(path: Path, allowed_roots: Sequence[Path]) -> Path:
    resolved = path.resolve()
    normalized = resolved.as_posix().lower()
    for seg in _FORBIDDEN_REAL_PATH_SEGMENTS:
        if seg in normalized:
            raise BlockedStorageAccessError(
                "BLOCKED_REAL_DATA_NOT_AUTHORIZED",
                f"Access to real tracking/cache path {str(resolved)!r} is strictly blocked.",
            )
    for root in allowed_roots:
        root_resolved = root.resolve()
        try:
            resolved.relative_to(root_resolved)
            return resolved
        except ValueError:
            continue
    raise BlockedStorageAccessError(
        "BLOCKED_OUTSIDE_OWNED_SYNTHETIC_DIR",
        f"Path {str(resolved)!r} is outside owned synthetic storage directory.",
    )


def _float_to_canonical_rational_str(val: float, *, name: str) -> str:
    """Convert finite float64 measurement to canonical rational via shortest round-trip decimal str."""
    fval = float(val)
    if not math.isfinite(fval):
        raise StorageIndexError("CORRUPT_INDEX", f"Nonfinite coordinate {val!r} in {name}")
    return format_canonical_rational(Fraction(str(fval)))


class SyntheticNpzArchiveReader:
    """Low-level direct bounded reader for synthetic ``np.savez`` ``ZIP_STORED`` archives."""

    def __init__(
        self,
        archive_path: Path,
        *,
        allowed_roots: Optional[Sequence[Path]] = None,
        max_bytes_cap: Optional[int] = 5 * 1024 * 1024,
        max_metadata_bytes_cap: Optional[int] = 1024 * 1024,
        max_read_ranges_cap: Optional[int] = 256,
        max_npy_header_bytes: int = 10_000,
    ) -> None:
        roots = tuple(allowed_roots) if allowed_roots is not None else (OWNED_STORAGE_DIR,)
        self.archive_path = _ensure_owned_synthetic_path(Path(archive_path), roots)
        self.allowed_roots = roots
        self.max_bytes_cap = max_bytes_cap
        self.max_metadata_bytes_cap = max_metadata_bytes_cap
        self.max_read_ranges_cap = max_read_ranges_cap
        self.max_npy_header_bytes = require_strict_int(
            max_npy_header_bytes, name="max_npy_header_bytes", minimum=16
        )
        if not self.archive_path.is_file():
            raise StorageIndexError("CORRUPT_INDEX", f"Missing synthetic NPZ archive: {self.archive_path}")

    def load_full_archive(self, *args: Any, **kwargs: Any) -> Any:
        refuse_full_archive_load(*args, **kwargs)

    def read_member_rows(
        self,
        member_name: str,
        row_start: int,
        row_end: int,
        *,
        mode: SliceReadMode = "seek_read",
        forbidden_ranges: Sequence[ByteRange] = (),
        isolate_unrequested_rows: bool = True,
    ) -> Tuple[np.ndarray, NpyMemberLayout, StorageIOStats]:
        """Read C-order rows ``[row_start, row_end)`` from a single ``ZIP_STORED`` ``.npy`` member."""
        archive_size = self.archive_path.stat().st_size
        with self.archive_path.open("rb") as fh:
            reader = TrackedArchiveReader(
                fh,
                archive_size=archive_size,
                forbidden_ranges=forbidden_ranges,
                max_bytes_cap=self.max_bytes_cap,
                max_metadata_bytes_cap=self.max_metadata_bytes_cap,
                max_read_ranges_cap=self.max_read_ranges_cap,
            )
            directory = parse_zip_directory(reader)
            member = open_stored_member(reader, directory, member_name)
            layout = parse_npy_member_header(
                reader, member, max_header_bytes=self.max_npy_header_bytes
            )
            if isolate_unrequested_rows:
                reader.add_forbidden_ranges(
                    build_forbidden_member_ranges(
                        member,
                        payload_offset=layout.data_offset,
                        row_stride_bytes=layout.row_stride_bytes,
                        total_rows=layout.num_rows,
                        allowed_row_start=row_start,
                        allowed_row_end=row_end,
                    )
                )
            arr = read_npy_row_slice(
                reader,
                layout,
                row_start,
                row_end,
                mode=mode,
                file_obj=fh,
            )
            return arr, layout, reader.snapshot()

    def inspect_directory_and_headers(
        self,
        *,
        member_names: Optional[Sequence[str]] = None,
    ) -> Tuple[ZipArchiveDirectory, Dict[str, NpyMemberLayout], StorageIOStats]:
        """Read ONLY ZIP metadata and NPY headers (zero row payload bytes)."""
        archive_size = self.archive_path.stat().st_size
        with self.archive_path.open("rb") as fh:
            reader = TrackedArchiveReader(
                fh,
                archive_size=archive_size,
                max_bytes_cap=self.max_bytes_cap,
                max_metadata_bytes_cap=self.max_metadata_bytes_cap,
                max_read_ranges_cap=self.max_read_ranges_cap,
            )
            directory = parse_zip_directory(reader)
            targets = list(member_names) if member_names is not None else [m.name for m in directory.ordered_members]
            layouts: Dict[str, NpyMemberLayout] = {}
            for name in targets:
                member = open_stored_member(reader, directory, name)
                layouts[name] = parse_npy_member_header(
                    reader, member, max_header_bytes=self.max_npy_header_bytes
                )
            return directory, layouts, reader.snapshot()


class SyntheticNpzIndexedBackend:
    """Bounded seek-only ``np.savez`` backend paired with an event-free synthetic index."""

    def __init__(
        self,
        index_path: Path,
        *,
        allowed_roots: Optional[Sequence[Path]] = None,
        max_frames_cap: int = 1024,
        max_bytes_cap: int = 5 * 1024 * 1024,
        max_metadata_bytes_cap: int = 1024 * 1024,
        max_read_ranges_cap: int = 256,
        max_npy_header_bytes: int = 10_000,
        slice_mode: SliceReadMode = "seek_read",
    ) -> None:
        roots = tuple(allowed_roots) if allowed_roots is not None else (OWNED_STORAGE_DIR,)
        self.index_path = _ensure_owned_synthetic_path(Path(index_path), roots)
        self.allowed_roots = roots
        self.max_frames_cap = require_strict_int(max_frames_cap, name="max_frames_cap", minimum=1)
        self.max_bytes_cap = require_strict_int(max_bytes_cap, name="max_bytes_cap", minimum=1)
        self.max_metadata_bytes_cap = require_strict_int(
            max_metadata_bytes_cap, name="max_metadata_bytes_cap", minimum=1
        )
        self.max_read_ranges_cap = require_strict_int(
            max_read_ranges_cap, name="max_read_ranges_cap", minimum=1
        )
        self.max_npy_header_bytes = require_strict_int(
            max_npy_header_bytes, name="max_npy_header_bytes", minimum=16
        )
        if slice_mode not in ("seek_read", "mmap_limited"):
            raise ValueError(f"Unsupported slice_mode: {slice_mode!r}")
        self.slice_mode: SliceReadMode = slice_mode
        self.last_io_stats: Optional[StorageIOStats] = None

        if not self.index_path.is_file():
            raise StorageIndexError("CORRUPT_INDEX", f"Missing synthetic NPZ index file: {self.index_path}")

    def load_full_match(self, *args: Any, **kwargs: Any) -> Any:
        refuse_full_archive_load(*args, **kwargs)

    def _load_and_validate_index(
        self,
        *,
        expected_match_id: Optional[str] = None,
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Path, List[Tuple[int, int, str, Fraction, int]], Tuple[ByteRange, ...], int]:
        raw_bytes = self.index_path.read_bytes()
        index_bytes_read = len(raw_bytes)
        if index_bytes_read > self.max_metadata_bytes_cap:
            raise StorageBudgetExceededError(
                "METADATA_BUDGET_EXCEEDED",
                f"Index size {index_bytes_read} exceeds max_metadata_bytes_cap {self.max_metadata_bytes_cap}",
            )
        if index_bytes_read > self.max_bytes_cap:
            raise StorageBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Index size {index_bytes_read} exceeds max_bytes_cap {self.max_bytes_cap}",
            )
        try:
            meta = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise StorageIndexError("CORRUPT_INDEX", f"Corrupt index JSON: {exc}") from exc

        if not isinstance(meta, dict):
            raise StorageIndexError("CORRUPT_INDEX", "Index root must be JSON object")
        if "events" in meta:
            raise StorageLeakageError("EVENT_LEAKAGE_FORBIDDEN", "Index must not embed events payloads")
        if meta.get("source_kind") != "synthetic_fixture":
            raise BlockedStorageAccessError(
                "BLOCKED_REAL_DATA_NOT_AUTHORIZED",
                f"source_kind must be 'synthetic_fixture', got {meta.get('source_kind')!r}",
            )
        if meta.get("schema_version") != SYNTHETIC_NPZ_INDEX_SCHEMA_VERSION:
            raise StorageIndexError(
                "CORRUPT_INDEX",
                f"Unsupported index schema_version: {meta.get('schema_version')!r}",
            )

        prov = meta.get("provenance")
        if not isinstance(prov, dict):
            raise StorageIndexError("CORRUPT_INDEX", "Missing provenance in index")
        if prov.get("source_kind") != "synthetic_fixture":
            raise BlockedStorageAccessError(
                "BLOCKED_REAL_DATA_NOT_AUTHORIZED",
                f"provenance.source_kind must be 'synthetic_fixture', got {prov.get('source_kind')!r}",
            )
        if expected_match_id is not None and prov.get("match_id") != expected_match_id:
            raise StorageIndexError(
                "PROVENANCE_MISMATCH",
                f"Expected match_id={expected_match_id!r}, got {prov.get('match_id')!r}",
            )
        fp = prov.get("match_fingerprint_sha256")
        if not isinstance(fp, str) or not _SHA256_RE.fullmatch(fp):
            raise StorageIndexError("PROVENANCE_MISMATCH", "Invalid match_fingerprint_sha256 in index")
        if expected_match_fingerprint_sha256 is not None and fp != expected_match_fingerprint_sha256:
            raise StorageIndexError(
                "PROVENANCE_MISMATCH",
                f"Fingerprint mismatch: expected {expected_match_fingerprint_sha256}, got {fp}",
            )

        arch_prov = prov.get("archive_provenance")
        if not isinstance(arch_prov, dict) or not isinstance(arch_prov.get("trusted_archive_sha256"), str):
            raise BlockedStorageAccessError(
                "BLOCKED_PROVENANCE_UNVERIFIED_FOR_BOUNDED_READ",
                "Missing archive_provenance.trusted_archive_sha256 in index",
            )
        if not _SHA256_RE.fullmatch(arch_prov["trusted_archive_sha256"]):
            raise StorageIndexError("PROVENANCE_MISMATCH", "Invalid trusted_archive_sha256 format")

        npz_rel = meta.get("npz_file")
        if not isinstance(npz_rel, str) or not npz_rel or not npz_rel.lower().endswith(".npz"):
            raise StorageIndexError("CORRUPT_INDEX", "Missing or invalid npz_file in index")
        npz_path = _ensure_owned_synthetic_path(self.index_path.parent / npz_rel, self.allowed_roots)
        if not npz_path.is_file():
            raise StorageIndexError("CORRUPT_INDEX", f"Missing synthetic NPZ archive: {npz_path}")

        roster = meta.get("roster")
        if not isinstance(roster, list) or not roster:
            raise StorageIndexError("CORRUPT_INDEX", "Missing or empty roster in index")

        raw_entries = meta.get("frames_index")
        if not isinstance(raw_entries, list) or not raw_entries:
            raise StorageIndexError("CORRUPT_INDEX", "Missing or empty frames_index in index")

        entries: List[Tuple[int, int, str, Fraction, int]] = []
        seen_keys: set[Tuple[int, int]] = set()
        seen_rows: set[int] = set()
        for idx, item in enumerate(raw_entries):
            if not isinstance(item, Mapping):
                raise StorageIndexError("CORRUPT_INDEX", f"frames_index[{idx}] must be mapping")
            p = require_strict_int(item.get("period"), name=f"frames_index[{idx}].period", minimum=1)
            fid = require_strict_int(item.get("source_frame_id"), name=f"frames_index[{idx}].source_frame_id", minimum=0)
            row_idx = require_strict_int(
                item.get("storage_row_index"), name=f"frames_index[{idx}].storage_row_index", minimum=0
            )
            t_q = parse_canonical_rational_str(item.get("t_s"), name=f"frames_index[{idx}].t_s")
            if t_q < 0:
                raise StorageIndexError("CORRUPT_INDEX", f"Negative timestamp in index: {t_q}")
            if (p, fid) in seen_keys:
                raise StorageIndexError("CORRUPT_INDEX", f"Duplicate (period, source_frame_id) {(p, fid)}")
            if row_idx in seen_rows:
                raise StorageIndexError("CORRUPT_INDEX", f"Duplicate storage_row_index {row_idx}")
            seen_keys.add((p, fid))
            seen_rows.add(row_idx)
            if entries:
                prev_p, prev_fid, _, prev_t, prev_row = entries[-1]
                if row_idx <= prev_row:
                    raise StorageIndexError("CORRUPT_INDEX", "Non-increasing storage_row_index in index")
                if prev_p == p and (fid <= prev_fid or t_q <= prev_t):
                    raise StorageIndexError(
                        "CORRUPT_INDEX",
                        f"Non-chronological index at period={p}, source_frame_id={fid}",
                    )
            entries.append((p, fid, format_canonical_rational(t_q), t_q, row_idx))

        sentinel_ranges: List[ByteRange] = []
        for key in ("future_sentinel_byte_range", "events_byte_range"):
            reg = meta.get(key)
            if reg is not None:
                if (
                    not isinstance(reg, (list, tuple))
                    or len(reg) != 2
                    or type(reg[0]) is not int
                    or type(reg[1]) is not int
                    or reg[0] < 0
                    or reg[1] < reg[0]
                ):
                    raise StorageIndexError("CORRUPT_INDEX", f"Invalid {key}: {reg!r}")
                if reg[1] > reg[0]:
                    sentinel_ranges.append(ByteRange(reg[0], reg[1], label=key))

        return meta, npz_path, entries, tuple(sentinel_ranges), index_bytes_read

    def read_indexed_window(
        self,
        *,
        match_id: str,
        period: int,
        min_timestamp_s: Fraction,
        max_timestamp_s: Fraction,
        max_source_frame_id: Optional[int],
        allow_future_posthoc: bool = False,
        online_decision_sealed: bool = False,
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> IndexReadResult:
        """Read ONLY the bounded row slice matching the causal or posthoc window."""
        if allow_future_posthoc and not online_decision_sealed:
            raise StorageLeakageError(
                "FUTURE_INPUT_DETECTED",
                "Posthoc horizon read requires online_decision_sealed=True.",
            )

        meta, npz_path, entries, sentinel_ranges, index_bytes_read = self._load_and_validate_index(
            expected_match_id=match_id,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )

        selected: List[Tuple[int, int, str, Fraction, int]] = []
        max_allowed_row_online: Optional[int] = None
        for entry in entries:
            e_period, e_fid, _e_t_str, e_t, e_row = entry
            if e_period == period and min_timestamp_s <= e_t <= max_timestamp_s:
                if max_source_frame_id is None or e_fid <= max_source_frame_id:
                    selected.append(entry)
            if e_period == period and e_t <= max_timestamp_s and (
                max_source_frame_id is None or e_fid <= max_source_frame_id
            ):
                max_allowed_row_online = e_row

        if len(selected) > self.max_frames_cap:
            raise StorageBudgetExceededError(
                "FRAMES_BUDGET_EXCEEDED",
                f"Selected frame count {len(selected)} exceeds max_frames_cap {self.max_frames_cap}",
            )

        roster = tuple(dict(r) for r in meta["roster"])
        num_players = len(roster)
        teams = tuple(dict.fromkeys(str(r["team_id"]) for r in roster))
        if len(teams) != 2:
            raise StorageIndexError("CORRUPT_INDEX", f"Expected exactly 2 teams in roster, got {teams!r}")

        archive_size = npz_path.stat().st_size
        frames_out: List[Dict[str, Any]] = []

        if not selected:
            self.last_io_stats = StorageIOStats(
                archive_size_bytes=archive_size,
                index_bytes_read=index_bytes_read,
                metadata_bytes_read=0,
                header_bytes_read=0,
                row_bytes_read=0,
                total_logical_bytes_read=index_bytes_read,
                seek_calls=0,
                read_calls=0,
                requested_ranges=(),
                read_ranges=(),
                os_mapped_ranges=(),
                crc_verified=False,
                whole_archive_hashed=False,
            )
            return IndexReadResult(
                provenance=dict(meta["provenance"]),
                roster=roster,
                frames=(),
                requested_ranges=(),
                read_ranges=(),
                bytes_read_window=index_bytes_read,
                index_bytes_read=index_bytes_read,
                seek_calls=0,
                read_calls=0,
                max_exposed_period=period,
                max_exposed_source_frame_id=0,
                max_exposed_timestamp_s=Fraction(0, 1),
            )

        row_indices = [e[4] for e in selected]
        if row_indices != list(range(row_indices[0], row_indices[-1] + 1)):
            raise StorageIndexError(
                "CORRUPT_INDEX",
                "Selected period window is not contiguous in storage_row_index",
            )
        row_start = row_indices[0]
        row_end = row_indices[-1] + 1

        # In online mode, forbid every byte outside [row_start, row_end) (especially all future rows).
        # In posthoc mode, still forbid declared sentinel/events ranges and rows outside [row_start, row_end).
        initial_forbidden = list(sentinel_ranges)
        max_index_row = entries[-1][4]

        with npz_path.open("rb") as fh:
            reader = TrackedArchiveReader(
                fh,
                archive_size=archive_size,
                initial_index_bytes=index_bytes_read,
                forbidden_ranges=initial_forbidden,
                max_bytes_cap=self.max_bytes_cap,
                max_metadata_bytes_cap=self.max_metadata_bytes_cap,
                max_read_ranges_cap=self.max_read_ranges_cap,
            )
            directory = parse_zip_directory(reader)

            member_names = list(_REQUIRED_NPZ_MEMBERS)
            for opt_name in _OPTIONAL_NPZ_MEMBERS:
                if opt_name in directory.members:
                    member_names.append(opt_name)

            layouts: Dict[str, NpyMemberLayout] = {}
            for mname in member_names:
                member = open_stored_member(reader, directory, mname)
                layout = parse_npy_member_header(
                    reader, member, max_header_bytes=self.max_npy_header_bytes
                )
                if layout.num_rows <= max_index_row:
                    raise StorageIndexError(
                        "CORRUPT_INDEX",
                        f"Member {mname!r} num_rows={layout.num_rows} <= max_index_row={max_index_row}",
                    )
                layouts[mname] = layout
                reader.add_forbidden_ranges(
                    build_forbidden_member_ranges(
                        member,
                        payload_offset=layout.data_offset,
                        row_stride_bytes=layout.row_stride_bytes,
                        total_rows=layout.num_rows,
                        allowed_row_start=row_start,
                        allowed_row_end=row_end,
                    )
                )

            # Validate expected shapes/dtypes of required tracking arrays before reading rows.
            n_rows = layouts["keys.npy"].num_rows
            for mname, lay in layouts.items():
                if lay.num_rows != n_rows:
                    raise NpyFormatError("INVALID_NPY_SHAPE", f"Row count mismatch in {mname!r}")
            if layouts["keys.npy"].shape != (n_rows, 2) or layouts["keys.npy"].dtype.kind not in ("i", "u"):
                raise NpyFormatError("INVALID_NPY_SHAPE", "keys.npy must have integer shape (N, 2)")
            if layouts["xy.npy"].shape != (n_rows, num_players + 1, 2) or layouts["xy.npy"].dtype.kind != "f":
                raise NpyFormatError("INVALID_NPY_SHAPE", "xy.npy shape/dtype mismatch with roster")
            if layouts["valid.npy"].shape != (n_rows, num_players + 1) or layouts["valid.npy"].dtype.kind != "b":
                raise NpyFormatError("INVALID_NPY_SHAPE", "valid.npy shape/dtype mismatch")
            if layouts["timestamps.npy"].shape != (n_rows,) or layouts["timestamps.npy"].dtype.kind != "f":
                raise NpyFormatError("INVALID_NPY_SHAPE", "timestamps.npy shape/dtype mismatch")
            if layouts["ball_conflict.npy"].shape != (n_rows,) or layouts["ball_conflict.npy"].dtype.kind != "b":
                raise NpyFormatError("INVALID_NPY_SHAPE", "ball_conflict.npy shape/dtype mismatch")
            if layouts["on_pitch.npy"].shape != (n_rows, num_players) or layouts["on_pitch.npy"].dtype.kind != "i":
                raise NpyFormatError("INVALID_NPY_SHAPE", "on_pitch.npy shape/dtype mismatch")

            slices: Dict[str, np.ndarray] = {
                mname: read_npy_row_slice(
                    reader,
                    layouts[mname],
                    row_start,
                    row_end,
                    mode=self.slice_mode,
                    file_obj=fh,
                )
                for mname in member_names
            }
            io_stats = reader.snapshot()

        self.last_io_stats = io_stats

        keys_s = slices["keys.npy"]
        ts_s = slices["timestamps.npy"]
        xy_s = slices["xy.npy"]
        valid_s = slices["valid.npy"]
        rp_s = slices["row_present.npy"]
        bc_s = slices["ball_conflict.npy"]
        op_s = slices["on_pitch.npy"]
        bz_s = slices.get("ball_z_m.npy")
        bzv_s = slices.get("ball_z_valid.npy")
        bip_s = slices.get("ball_in_play.npy")

        stream_cols = rp_s.shape[1]
        if stream_cols not in (1, 2):
            raise NpyFormatError("INVALID_NPY_SHAPE", f"row_present.npy columns must be 1 or 2, got {stream_cols}")

        for local_i, (e_period, e_fid, e_t_str, e_t, e_row) in enumerate(selected):
            row_p = int(keys_s[local_i, 0])
            row_fid = int(keys_s[local_i, 1])
            row_ts_f = float(ts_s[local_i])
            if row_p != e_period or row_fid != e_fid:
                raise StorageIndexError(
                    "CORRUPT_INDEX",
                    f"NPZ keys[{e_row}]=({row_p}, {row_fid}) != index ({e_period}, {e_fid})",
                )
            if not math.isfinite(row_ts_f) or abs(row_ts_f - float(e_t)) > 1e-6:
                raise StorageIndexError(
                    "CORRUPT_INDEX",
                    f"NPZ timestamps[{e_row}]={row_ts_f} conflicts with index {e_t_str}",
                )
            if not allow_future_posthoc:
                if e_t > max_timestamp_s or (max_source_frame_id is not None and e_fid > max_source_frame_id):
                    raise StorageLeakageError(
                        "FUTURE_INPUT_DETECTED",
                        f"Decoded row exceeds prefix cutoff: ({e_period}, {e_fid}, {e_t_str})",
                    )
                if max_allowed_row_online is not None and e_row > max_allowed_row_online:
                    raise StorageLeakageError("FUTURE_INPUT_DETECTED", "Row exceeds online cutoff row")

            rp_home = bool(rp_s[local_i, 0])
            rp_away = bool(rp_s[local_i, 0] if stream_cols == 1 else rp_s[local_i, 1])

            b_valid = bool(valid_s[local_i, -1])
            b_conflict = bool(bc_s[local_i])
            if b_valid and b_conflict:
                raise StorageIndexError("CORRUPT_INDEX", "ball valid=True and conflict=True inconsistent")
            if b_valid:
                bx_str = _float_to_canonical_rational_str(xy_s[local_i, -1, 0], name="ball.x_m")
                by_str = _float_to_canonical_rational_str(xy_s[local_i, -1, 1], name="ball.y_m")
            else:
                bx_str, by_str = None, None

            if bz_s is not None and bzv_s is not None and bool(bzv_s[local_i]):
                if not b_valid:
                    raise StorageIndexError("CORRUPT_INDEX", "ball_z_valid=True without valid ball xy")
                bz_valid = True
                bz_str = _float_to_canonical_rational_str(bz_s[local_i], name="ball.z_m")
            else:
                bz_valid = False
                bz_str = None

            if bip_s is None or int(bip_s[local_i]) == -1:
                b_in_play: Optional[bool] = None
            elif int(bip_s[local_i]) in (0, 1):
                b_in_play = bool(int(bip_s[local_i]))
            else:
                raise StorageIndexError("CORRUPT_INDEX", f"Invalid ball_in_play={int(bip_s[local_i])}")

            players_dict: Dict[str, Dict[str, Any]] = {}
            for p_idx, p_desc in enumerate(roster):
                pid = str(p_desc["player_id"])
                p_obs = bool(valid_s[local_i, p_idx])
                if p_obs:
                    px_str = _float_to_canonical_rational_str(xy_s[local_i, p_idx, 0], name=f"{pid}.x_m")
                    py_str = _float_to_canonical_rational_str(xy_s[local_i, p_idx, 1], name=f"{pid}.y_m")
                else:
                    px_str, py_str = None, None
                op_raw = int(op_s[local_i, p_idx])
                if op_raw == -1:
                    on_pitch: Optional[bool] = None
                elif op_raw in (0, 1):
                    on_pitch = bool(op_raw)
                else:
                    raise StorageIndexError("CORRUPT_INDEX", f"Invalid on_pitch={op_raw} for {pid!r}")
                players_dict[pid] = {
                    "x_m": px_str,
                    "y_m": py_str,
                    "xy_valid": p_obs,
                    "on_pitch": on_pitch,
                }

            frames_out.append(
                {
                    "period": row_p,
                    "source_frame_id": row_fid,
                    "t_s": e_t_str,
                    "row_present": {"home": rp_home, "away": rp_away},
                    "ball": {
                        "x_m": bx_str,
                        "y_m": by_str,
                        "xy_valid": b_valid,
                        "z_m": bz_str,
                        "z_valid": bz_valid,
                        "in_play": b_in_play,
                        "conflict": b_conflict,
                    },
                    "players": players_dict,
                    "_storage_row_index": e_row,
                }
            )

        max_fid = max((f["source_frame_id"] for f in frames_out), default=0)
        max_ts = max((parse_canonical_rational_str(f["t_s"]) for f in frames_out), default=Fraction(0, 1))
        max_per = max((f["period"] for f in frames_out), default=period)

        return IndexReadResult(
            provenance=dict(meta["provenance"]),
            roster=roster,
            frames=tuple(frames_out),
            requested_ranges=io_stats.requested_ranges,
            read_ranges=io_stats.read_ranges,
            bytes_read_window=io_stats.total_logical_bytes_read,
            index_bytes_read=io_stats.index_bytes_read,
            seek_calls=io_stats.seek_calls,
            read_calls=io_stats.read_calls,
            max_exposed_period=max_per,
            max_exposed_source_frame_id=max_fid,
            max_exposed_timestamp_s=max_ts,
        )
