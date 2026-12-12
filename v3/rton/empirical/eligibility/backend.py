"""Bounded-window backends, byte-range instrumentation, and real-access blockers.

Implements:
- ``SyntheticIndexedFixtureBackend``: byte-seekable indexed NDJSON synthetic
  fixture reader restricted strictly to files inside
  ``v3/rton/empirical/eligibility/``.
- ``TrackedSeekReader``: instruments requested/read byte ranges and bytes read,
  enforces I/O caps, and fails closed if any future-sentinel or events byte
  range is touched.
- ``BlockedRealDataAdapter``: explicit fail-closed blocker for V2 ``arrays.npz``
  caches and raw IDSSE/Metrica files, documenting the exact V2 cache
  non-mmap-slicing and event-exposure gaps observed in ``v2/data/catalog.py``.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from v3.rton.empirical.eligibility.rationals import (
    ExactRationalError,
    format_canonical_rational,
    parse_canonical_rational_str,
    require_strict_bool,
    require_strict_int,
)

OWNED_ELIGIBILITY_DIR = Path(__file__).resolve().parent
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)


class BoundedBackendError(RuntimeError):
    """Base error for bounded-window backend failures with structured reason code."""

    def __init__(self, reason_code: str, message: str):
        self.reason_code = reason_code
        super().__init__(f"{reason_code}: {message}")


class BlockedRealAccessError(BoundedBackendError):
    """Raised when real tracking files, V2 .npz caches, or unproven backends are requested."""


class FutureLeakageError(BoundedBackendError):
    """Raised when future frames, future sentinel bytes, or events are accessed."""


class IOBudgetExceededError(BoundedBackendError):
    """Raised when frame count, byte count, or read-range count exceeds bounded caps."""


class CorruptSourceError(BoundedBackendError):
    """Raised on malformed, non-chronological, or conflicting synthetic source payloads."""


class ProvenanceMismatchError(BoundedBackendError):
    """Raised when expected match fingerprint or provenance metadata mismatches."""


class FullMatchLoadingForbiddenError(BoundedBackendError):
    """Raised when whole-match loading is attempted."""


V2_REAL_ACCESS_BLOCKER_SPEC: Dict[str, Any] = {
    "status": "BLOCKED",
    "reason_codes": [
        "BLOCKED_REAL_DATA_EXECUTION_NOT_AUTHORIZED",
        "BLOCKED_NPZ_NOT_MMAP_SLICEABLE",
        "BLOCKED_META_JSON_EMBEDS_EVENTS",
    ],
    "observed_v2_cache_architecture": {
        "source_citation": "v2/data/catalog.py:203-279, 281-378",
        "npz_writer": "np.savez(f, **arrays) at v2/data/catalog.py:275 (ZIP_STORED compress_type=0)",
        "npz_loader_gap": (
            "np.load(npz_path, mmap_mode='r', allow_pickle=False) returns NpzFile; "
            "NpzFile.__getitem__ calls read_array(ZipExtFile) returning an in-memory "
            "np.ndarray (is memmap: False), materializing full arrays instead of mmap-slicing."
        ),
        "meta_json_leakage_gap": (
            "v2/data/catalog.py:261-276 embeds all Match.events directly inside meta.json "
            "(1.23-1.92 MiB); reading meta.json in online eligibility exposes event payloads."
        ),
        "index_gap": "No (period, source_frame_id) -> byte_offset frame index exists in V2 cache.",
    },
    "required_future_adapter_contract": {
        "option_a_uncompressed_npy_sidecar": (
            "Offline-verified build of event-free uncompressed .npy columnar arrays "
            "(openable via np.load(..., mmap_mode='r')) + small event-free period_index.json "
            "carrying raw_sha256, impl_digest, config_digest, contract_version='v2-001b.1'."
        ),
        "option_b_zip_stored_local_header_reader": (
            "Verified ZIP_STORED (compress_type==0) local-header .npy offset reader "
            "paired with an event-stripped provenance header file (still blocked until implemented and reviewed)."
        ),
        "no_new_caches_created_in_r08b": True,
    },
}


class BlockedRealDataAdapter:
    """Fail-closed guard refusing real tracking files and V2 ``arrays.npz`` caches."""

    def load_full_match(self, *args: Any, **kwargs: Any) -> Any:
        raise FullMatchLoadingForbiddenError(
            "BLOCKED_FULL_MATCH_LOADING_FORBIDDEN",
            "Whole-match loading is forbidden by R08-B bounded-window invariants.",
        )

    def open_real_source(
        self,
        *,
        match_id: str,
        path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Always fails closed with explicit BLOCKER payload/exception."""
        detail = (
            f"Real data access for match_id={match_id!r}"
            + (f" path={str(path)!r}" if path is not None else "")
            + " is BLOCKED: R08-B permits synthetic fixtures only, and V2 arrays.npz "
            "is not mmap-sliceable via np.load while meta.json embeds events."
        )
        raise BlockedRealAccessError("BLOCKED_NPZ_NOT_MMAP_SLICEABLE", detail)

    @staticmethod
    def blocker_summary() -> Dict[str, Any]:
        return json.loads(json.dumps(V2_REAL_ACCESS_BLOCKER_SPEC))


@dataclass(frozen=True)
class ByteRange:
    """Half-open byte range ``[start, end)`` in a seekable fixture file."""

    start: int
    end: int

    def overlaps(self, other: "ByteRange") -> bool:
        return self.start < other.end and other.start < self.end

    @property
    def length(self) -> int:
        return max(0, self.end - self.start)

    def to_list(self) -> List[int]:
        return [self.start, self.end]


@dataclass(frozen=True)
class IndexedFrameRef:
    """Index entry for one frame in a synthetic indexed fixture."""

    period: int
    source_frame_id: int
    t_s_str: str
    t_s: Fraction
    byte_offset: int
    byte_length: int
    storage_row_index: int  # Explicitly distinct from source_frame_id

    @property
    def byte_range(self) -> ByteRange:
        return ByteRange(self.byte_offset, self.byte_offset + self.byte_length)


class TrackedSeekReader:
    """Binary seek+read wrapper enforcing bounded byte/range caps and forbidden-range isolation."""

    def __init__(
        self,
        file_obj: Any,
        *,
        forbidden_ranges: Sequence[ByteRange] = (),
        max_bytes_cap: Optional[int] = None,
        max_read_ranges_cap: Optional[int] = None,
    ) -> None:
        self._file = file_obj
        self._forbidden = tuple(forbidden_ranges)
        self._max_bytes_cap = max_bytes_cap
        self._max_read_ranges_cap = max_read_ranges_cap
        self.requested_ranges: List[ByteRange] = []
        self.read_ranges: List[ByteRange] = []
        self.bytes_read: int = 0
        self.seek_calls: int = 0
        self.read_calls: int = 0

    def read_range(self, byte_range: ByteRange) -> bytes:
        """Seek to ``byte_range.start`` and read ``byte_range.length`` bytes safely."""
        if byte_range.start < 0 or byte_range.end < byte_range.start:
            raise CorruptSourceError(
                "CORRUPT_SOURCE",
                f"Invalid byte range [{byte_range.start}, {byte_range.end})",
            )
        self.requested_ranges.append(byte_range)

        for forb in self._forbidden:
            if byte_range.overlaps(forb):
                raise FutureLeakageError(
                    "FUTURE_INPUT_DETECTED",
                    f"Attempted byte read [{byte_range.start}, {byte_range.end}) "
                    f"overlaps forbidden future/events region [{forb.start}, {forb.end})",
                )

        if self._max_read_ranges_cap is not None and len(self.read_ranges) + 1 > self._max_read_ranges_cap:
            raise IOBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Read ranges count {len(self.read_ranges) + 1} exceeds cap {self._max_read_ranges_cap}",
            )

        if self._max_bytes_cap is not None and self.bytes_read + byte_range.length > self._max_bytes_cap:
            raise IOBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Bytes read {self.bytes_read + byte_range.length} exceeds cap {self._max_bytes_cap}",
            )

        self._file.seek(byte_range.start, os.SEEK_SET)
        self.seek_calls += 1
        data = self._file.read(byte_range.length)
        self.read_calls += 1
        if len(data) != byte_range.length:
            raise CorruptSourceError(
                "CORRUPT_SOURCE",
                f"Short read at [{byte_range.start}, {byte_range.end}): got {len(data)} bytes",
            )
        self.read_ranges.append(byte_range)
        self.bytes_read += len(data)
        return data


def _ensure_owned_synthetic_path(path: Path, allowed_roots: Sequence[Path]) -> Path:
    resolved = path.resolve()
    for root in allowed_roots:
        root_resolved = root.resolve()
        try:
            resolved.relative_to(root_resolved)
            return resolved
        except ValueError:
            continue
    raise BlockedRealAccessError(
        "BLOCKED_OUTSIDE_OWNED_SYNTHETIC_DIR",
        f"Path {str(resolved)!r} is outside owned synthetic eligibility directory; real data access is blocked.",
    )


def _validate_forbidden_suffix_name(path: Path) -> None:
    suffix = path.suffix.lower()
    if suffix in (".npz", ".npy", ".xml", ".csv", ".parquet"):
        raise BlockedRealAccessError(
            "BLOCKED_UNSUPPORTED_REAL_FORMAT",
            f"Format {suffix!r} at {str(path)!r} is blocked on synthetic bounded reader.",
        )


@dataclass(frozen=True)
class IndexReadResult:
    """Low-level result returned by ``SyntheticIndexedFixtureBackend.read_indexed_window``."""

    provenance: Dict[str, Any]
    roster: Tuple[Dict[str, str], ...]
    frames: Tuple[Dict[str, Any], ...]
    requested_ranges: Tuple[Tuple[int, int], ...]
    read_ranges: Tuple[Tuple[int, int], ...]
    bytes_read_window: int
    index_bytes_read: int
    seek_calls: int
    read_calls: int
    max_exposed_period: int
    max_exposed_source_frame_id: int
    max_exposed_timestamp_s: Fraction


class SyntheticIndexedFixtureBackend:
    """Bounded seek-only reader for synthetic indexed fixtures inside owned dir."""

    def __init__(
        self,
        index_path: Path,
        *,
        allowed_roots: Optional[Sequence[Path]] = None,
        max_frames_cap: int = 1024,
        max_bytes_cap: int = 5 * 1024 * 1024,
        max_read_ranges_cap: int = 1024,
    ) -> None:
        roots = tuple(allowed_roots) if allowed_roots is not None else (OWNED_ELIGIBILITY_DIR,)
        _validate_forbidden_suffix_name(Path(index_path))
        self.index_path = _ensure_owned_synthetic_path(Path(index_path), roots)
        self.allowed_roots = roots
        self.max_frames_cap = require_strict_int(max_frames_cap, name="max_frames_cap", minimum=1)
        self.max_bytes_cap = require_strict_int(max_bytes_cap, name="max_bytes_cap", minimum=1)
        self.max_read_ranges_cap = require_strict_int(max_read_ranges_cap, name="max_read_ranges_cap", minimum=1)

        if not self.index_path.is_file():
            raise CorruptSourceError("CORRUPT_SOURCE", f"Missing synthetic index file: {self.index_path}")

    def load_full_match(self, *args: Any, **kwargs: Any) -> Any:
        raise FullMatchLoadingForbiddenError(
            "BLOCKED_FULL_MATCH_LOADING_FORBIDDEN",
            "Refusing full-match load on SyntheticIndexedFixtureBackend; only bounded window reads are permitted.",
        )

    def _load_and_validate_index(
        self,
        *,
        expected_match_id: Optional[str] = None,
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Path, List[IndexedFrameRef], Tuple[ByteRange, ...], Optional[ByteRange], int]:
        raw_bytes = self.index_path.read_bytes()
        index_bytes_read = len(raw_bytes)
        if index_bytes_read > self.max_bytes_cap:
            raise IOBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Index size {index_bytes_read} exceeds max_bytes_cap {self.max_bytes_cap}",
            )
        try:
            meta = json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise CorruptSourceError("CORRUPT_SOURCE", f"Corrupt synthetic index JSON: {exc}") from exc

        if not isinstance(meta, dict):
            raise CorruptSourceError("CORRUPT_SOURCE", "Index root must be JSON object")
        if "events" in meta:
            raise FutureLeakageError(
                "EVENT_LEAKAGE_FORBIDDEN",
                "Synthetic index file must not embed events payloads.",
            )
        if meta.get("source_kind") != "synthetic_fixture":
            raise BlockedRealAccessError(
                "BLOCKED_NON_SYNTHETIC_SOURCE",
                f"source_kind must be 'synthetic_fixture', got {meta.get('source_kind')!r}",
            )
        if meta.get("schema_version") != "rton.synthetic_indexed_fixture.v1":
            raise CorruptSourceError(
                "CORRUPT_SOURCE",
                f"Unsupported fixture schema_version: {meta.get('schema_version')!r}",
            )

        prov = meta.get("provenance")
        if not isinstance(prov, dict):
            raise CorruptSourceError("CORRUPT_SOURCE", "Missing provenance object in index")
        if prov.get("source_kind") != "synthetic_fixture":
            raise BlockedRealAccessError(
                "BLOCKED_NON_SYNTHETIC_SOURCE",
                f"provenance.source_kind must be 'synthetic_fixture', got {prov.get('source_kind')!r}",
            )
        if expected_match_id is not None and prov.get("match_id") != expected_match_id:
            raise ProvenanceMismatchError(
                "PROVENANCE_MISMATCH",
                f"Expected match_id={expected_match_id!r}, got {prov.get('match_id')!r}",
            )
        fp = prov.get("match_fingerprint_sha256")
        if not isinstance(fp, str) or not _SHA256_RE.fullmatch(fp):
            raise ProvenanceMismatchError("PROVENANCE_MISMATCH", "Invalid match_fingerprint_sha256 in index")
        if expected_match_fingerprint_sha256 is not None and fp != expected_match_fingerprint_sha256:
            raise ProvenanceMismatchError(
                "PROVENANCE_MISMATCH",
                f"Fingerprint mismatch: expected {expected_match_fingerprint_sha256}, got {fp}",
            )

        data_rel = meta.get("frames_file")
        if not isinstance(data_rel, str) or not data_rel:
            raise CorruptSourceError("CORRUPT_SOURCE", "Missing frames_file in index")
        data_path = _ensure_owned_synthetic_path(self.index_path.parent / data_rel, self.allowed_roots)
        _validate_forbidden_suffix_name(data_path)
        if not data_path.is_file():
            raise CorruptSourceError("CORRUPT_SOURCE", f"Missing frames data file: {data_path}")

        roster = meta.get("roster")
        if not isinstance(roster, list) or not roster:
            raise CorruptSourceError("CORRUPT_SOURCE", "Missing or empty roster in index")

        raw_entries = meta.get("frames_index")
        if not isinstance(raw_entries, list):
            raise CorruptSourceError("CORRUPT_SOURCE", "Missing frames_index list in index")

        entries: List[IndexedFrameRef] = []
        seen_keys: set[Tuple[int, int]] = set()
        for row_idx, item in enumerate(raw_entries):
            if not isinstance(item, Mapping):
                raise CorruptSourceError("CORRUPT_SOURCE", f"frames_index[{row_idx}] must be mapping")
            p = require_strict_int(item.get("period"), name=f"frames_index[{row_idx}].period", minimum=1)
            fid = require_strict_int(item.get("source_frame_id"), name=f"frames_index[{row_idx}].source_frame_id", minimum=0)
            if (p, fid) in seen_keys:
                raise CorruptSourceError("CORRUPT_SOURCE", f"Duplicate (period, source_frame_id) {(p, fid)}")
            seen_keys.add((p, fid))
            t_q = parse_canonical_rational_str(item.get("t_s"), name=f"frames_index[{row_idx}].t_s")
            if t_q < 0:
                raise CorruptSourceError("CORRUPT_SOURCE", f"Negative timestamp in index: {t_q}")
            off = require_strict_int(item.get("byte_offset"), name=f"frames_index[{row_idx}].byte_offset", minimum=0)
            blen = require_strict_int(item.get("byte_length"), name=f"frames_index[{row_idx}].byte_length", minimum=1)
            if entries and entries[-1].period == p:
                if fid <= entries[-1].source_frame_id or t_q <= entries[-1].t_s:
                    raise CorruptSourceError(
                        "CORRUPT_SOURCE",
                        f"Non-chronological index at period={p}, source_frame_id={fid}",
                    )
            entries.append(
                IndexedFrameRef(
                    period=p,
                    source_frame_id=fid,
                    t_s_str=format_canonical_rational(t_q),
                    t_s=t_q,
                    byte_offset=off,
                    byte_length=blen,
                    storage_row_index=row_idx,
                )
            )

        sentinel_ranges: List[ByteRange] = []
        for region_key in ("future_sentinel_byte_range", "events_byte_range"):
            reg = meta.get(region_key)
            if reg is not None:
                if (
                    not isinstance(reg, (list, tuple))
                    or len(reg) != 2
                    or type(reg[0]) is not int
                    or type(reg[1]) is not int
                    or reg[0] < 0
                    or reg[1] < reg[0]
                ):
                    raise CorruptSourceError("CORRUPT_SOURCE", f"Invalid {region_key}: {reg!r}")
                if reg[1] > reg[0]:
                    sentinel_ranges.append(ByteRange(reg[0], reg[1]))

        events_reg = meta.get("events_byte_range")
        events_range = (
            ByteRange(events_reg[0], events_reg[1])
            if isinstance(events_reg, (list, tuple)) and len(events_reg) == 2 and events_reg[1] > events_reg[0]
            else None
        )
        return meta, data_path, entries, tuple(sentinel_ranges), events_range, index_bytes_read

    def inspect_index_only(
        self,
        *,
        expected_match_id: Optional[str] = None,
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Tuple[IndexedFrameRef, ...]]:
        """Read ONLY the synthetic index metadata without touching frame payloads."""
        meta, _, entries, _, _, _ = self._load_and_validate_index(
            expected_match_id=expected_match_id,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        return meta, tuple(entries)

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
        """Read only the bounded byte ranges matching the causal/posthoc window."""
        if allow_future_posthoc and not online_decision_sealed:
            raise FutureLeakageError(
                "FUTURE_INPUT_DETECTED",
                "Posthoc horizon read requires online_decision_sealed=True.",
            )

        meta, data_path, entries, sentinel_ranges, events_range, index_bytes_read = self._load_and_validate_index(
            expected_match_id=match_id,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )

        # Build forbidden ranges dynamically:
        # 1. Any declared events_byte_range is ALWAYS forbidden (include_events=False).
        # 2. In online mode, any frame outside the requested period or > cutoff is forbidden,
        #    plus any declared future_sentinel_byte_range.
        forbidden: List[ByteRange] = []
        if events_range is not None:
            forbidden.append(events_range)
        if not allow_future_posthoc:
            forbidden.extend(sentinel_ranges)

        selected: List[IndexedFrameRef] = []
        for ref in entries:
            is_beyond_cutoff = (
                ref.period != period
                or ref.t_s > max_timestamp_s
                or (max_source_frame_id is not None and ref.source_frame_id > max_source_frame_id)
            )
            if not allow_future_posthoc and is_beyond_cutoff:
                forbidden.append(ref.byte_range)
                continue
            if ref.period == period and min_timestamp_s <= ref.t_s <= max_timestamp_s:
                if max_source_frame_id is not None and ref.source_frame_id > max_source_frame_id:
                    continue
                selected.append(ref)

        if len(selected) > self.max_frames_cap:
            raise IOBudgetExceededError(
                "IO_BUDGET_EXCEEDED",
                f"Selected frame count {len(selected)} exceeds max_frames_cap {self.max_frames_cap}",
            )

        frames_out: List[Dict[str, Any]] = []
        with data_path.open("rb") as fh:
            reader = TrackedSeekReader(
                fh,
                forbidden_ranges=forbidden,
                max_bytes_cap=self.max_bytes_cap - index_bytes_read,
                max_read_ranges_cap=self.max_read_ranges_cap,
            )
            for ref in selected:
                raw_line = reader.read_range(ref.byte_range)
                try:
                    frame_obj = json.loads(raw_line.decode("utf-8"))
                except Exception as exc:
                    raise CorruptSourceError("CORRUPT_SOURCE", f"Corrupt frame JSON: {exc}") from exc
                if not isinstance(frame_obj, dict):
                    raise CorruptSourceError("CORRUPT_SOURCE", "Frame payload must be JSON object")

                f_period = require_strict_int(frame_obj.get("period"), name="frame.period", minimum=1)
                f_fid = require_strict_int(frame_obj.get("source_frame_id"), name="frame.source_frame_id", minimum=0)
                f_ts_q = parse_canonical_rational_str(frame_obj.get("t_s"), name="frame.t_s")

                if f_period != ref.period or f_fid != ref.source_frame_id or f_ts_q != ref.t_s:
                    raise CorruptSourceError(
                        "CORRUPT_SOURCE",
                        f"Frame payload ({f_period}, {f_fid}, {f_ts_q}) conflicts with index ({ref.period}, {ref.source_frame_id}, {ref.t_s})",
                    )
                if not allow_future_posthoc:
                    if f_ts_q > max_timestamp_s or (max_source_frame_id is not None and f_fid > max_source_frame_id):
                        raise FutureLeakageError(
                            "FUTURE_INPUT_DETECTED",
                            f"Decoded frame exceeds prefix cutoff: {f_fid}, {f_ts_q}",
                        )
                frame_obj["_storage_row_index"] = ref.storage_row_index
                frames_out.append(frame_obj)

        max_fid = max((f["source_frame_id"] for f in frames_out), default=0)
        max_ts = max((parse_canonical_rational_str(f["t_s"]) for f in frames_out), default=Fraction(0, 1))
        max_per = max((f["period"] for f in frames_out), default=period)

        return IndexReadResult(
            provenance=dict(meta["provenance"]),
            roster=tuple(dict(r) for r in meta["roster"]),
            frames=tuple(frames_out),
            requested_ranges=tuple((r.start, r.end) for r in reader.requested_ranges),
            read_ranges=tuple((r.start, r.end) for r in reader.read_ranges),
            bytes_read_window=index_bytes_read + reader.bytes_read,
            index_bytes_read=index_bytes_read,
            seek_calls=reader.seek_calls,
            read_calls=reader.read_calls,
            max_exposed_period=max_per,
            max_exposed_source_frame_id=max_fid,
            max_exposed_timestamp_s=max_ts,
        )
