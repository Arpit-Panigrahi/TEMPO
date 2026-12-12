"""Additive bounded-window bridge from R09 SyntheticNpzIndexedBackend to R08-B/R09-A/R09-D.

Provides:
- ``TrustedSyntheticNpzAdapter``: narrow trusted ``SyntheticIndexedFixtureBackend``
  subclass wrapping ONLY a genuine validated ``SyntheticNpzIndexedBackend`` (no
  monkeypatching, no broad duck typing, never loosening safety checks).
- ``NpzBoundedWindowReader``: versioned ``BoundedWindowReader`` subclass accepting
  only genuine validated ``SyntheticNpzIndexedBackend`` (or fail-closed
  ``BlockedRealDataAdapter``), enforcing dual ``(period, max_source_frame_id,
  max_timestamp_s)`` cutoffs, byte/metadata/header/range/frame caps, and
  event/future isolation.
- ``read_npz_prefix_window`` / ``build_npz_prefix_handoff``: public R10-C entrypoints
  emitting immutable ``rton.empirical.prefix.v1`` handoffs compatible with
  ``v3.rton.empirical.scenarios.trajectories_039`` and
  ``v3.rton.empirical.acceptance.provenance_039``.

Synthetic fixtures only. Real tracking archives (including V2 ``arrays.npz`` and
``meta.json``) remain strictly ``BLOCKED_EVALUATION``. Bounded reads intentionally
omit O(N) ZIP CRC32 and full-archive SHA-256 scans (``crc_verified=False``,
``whole_archive_hashed=False``) and account logical user-space I/O only.
"""

from __future__ import annotations

import math
import re
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from v3.rton.empirical.eligibility.backend import (
    BlockedRealAccessError,
    BlockedRealDataAdapter,
    CorruptSourceError,
    FullMatchLoadingForbiddenError,
    FutureLeakageError,
    IndexedFrameRef,
    IndexReadResult,
    ProvenanceMismatchError,
    SyntheticIndexedFixtureBackend,
)
from v3.rton.empirical.eligibility.ledger import (
    ContextDeclaration,
    build_blocked_prefix_handoff,
    evaluate_prefix_window_eligibility,
    freeze_mapping,
    unfreeze_to_json_dict,
)
from v3.rton.empirical.eligibility.rationals import format_canonical_rational
from v3.rton.empirical.eligibility.reader import BoundedWindowReader, BoundedWindowSlice
from v3.rton.empirical.eligibility.schemas import validate_prefix_handoff_payload
from v3.rton.empirical.storage.backend import (
    SyntheticNpzIndexedBackend,
    _ensure_owned_synthetic_path as _ensure_owned_npz_path,
)
from v3.rton.empirical.storage.errors import (
    StorageBudgetExceededError,
    StorageLeakageError,
)
from v3.rton.empirical.storage.io_tracker import OS_PAGING_CLARIFICATION, StorageIOStats
from v3.rton.kinematics.quality import QualityConfig

NPZ_BRIDGE_SCHEMA_VERSION = "rton.empirical.eligibility.npz_bridge.040.v1"
SUPPORTED_NPZ_READ_BACKEND = "bounded_zip_stored_npy_slice"
FORBIDDEN_REAL_MATCH_IDS = frozenset({"DFL-MAT-J03WMX", "metrica_game_1"})

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$", re.ASCII)
_CANONICAL_RATIONAL_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)/[1-9][0-9]*$", re.ASCII)

NPZ_BRIDGE_BLOCKER_SPEC = freeze_mapping(
    {
        "bridge_schema_version": NPZ_BRIDGE_SCHEMA_VERSION,
        "real_data_status": "BLOCKED_EVALUATION",
        "synthetic_only": True,
        "crc_verified": False,
        "whole_archive_hashed": False,
        "logical_vs_physical_os_io": OS_PAGING_CLARIFICATION,
        "remaining_real_blockers": [
            "BLOCKED_REAL_DATA_EXECUTION_NOT_AUTHORIZED: Real match reads and real pilot execution remain blocked pending explicit owner access gate.",
            "BLOCKED_META_JSON_EMBEDS_EVENTS: V2 meta.json embeds Match.events and must never be opened online.",
            "BLOCKED_MISSING_APPROVED_REAL_SIDECAR_POLICY: Real adapter remains blocked pending explicit owner-approved event-free index and offline archive provenance policy.",
            "NO_ARCHIVE_INTEGRITY_OR_RIGHTS_CLAIM: Bounded reads skip O(N) CRC32 and full-archive SHA-256; synthetic fixtures carry no real archive integrity, source rights, or realism/causal claims.",
        ],
    }
)


def _contains_events_key(obj: Any) -> bool:
    """Recursively detect forbidden ``'events'`` keys in provenance/index/frame structures."""
    if isinstance(obj, Mapping):
        if "events" in obj:
            return True
        return any(_contains_events_key(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return any(_contains_events_key(item) for item in obj)
    return False


def _validate_match_id_not_real(match_id: Any) -> str:
    if type(match_id) is not str or not match_id or match_id.strip() != match_id:
        raise CorruptSourceError("CORRUPT_SOURCE", f"Invalid match_id: {match_id!r}")
    if match_id in FORBIDDEN_REAL_MATCH_IDS:
        raise BlockedRealAccessError(
            "BLOCKED_REAL_DATA_NOT_AUTHORIZED",
            f"Real match_id {match_id!r} is strictly blocked in R10 synthetic NPZ bridge.",
        )
    return match_id


def _validate_genuine_npz_backend(backend: Any) -> SyntheticNpzIndexedBackend:
    """Verify ``backend`` is an authentic, unshadowed ``SyntheticNpzIndexedBackend``."""
    if type(backend) is not SyntheticNpzIndexedBackend:
        raise BlockedRealAccessError(
            "BLOCKED_UNPROVEN_BACKEND",
            f"Expected exact SyntheticNpzIndexedBackend, got {type(backend).__name__!r}; failing closed.",
        )

    for protected_attr in ("read_indexed_window", "load_full_match", "_load_and_validate_index"):
        if protected_attr in backend.__dict__:
            raise BlockedRealAccessError(
                "BLOCKED_UNPROVEN_BACKEND",
                f"Shadowed method {protected_attr!r} on SyntheticNpzIndexedBackend is forbidden.",
            )

    if not isinstance(backend.allowed_roots, tuple) or not backend.allowed_roots:
        raise BlockedRealAccessError("BLOCKED_UNPROVEN_BACKEND", "Invalid allowed_roots on NPZ backend.")

    resolved_index = _ensure_owned_npz_path(Path(backend.index_path), backend.allowed_roots)
    if not resolved_index.is_file():
        raise CorruptSourceError("CORRUPT_SOURCE", f"Missing synthetic NPZ index file: {resolved_index}")

    for cap_name, min_val in (
        ("max_frames_cap", 1),
        ("max_bytes_cap", 1),
        ("max_metadata_bytes_cap", 1),
        ("max_read_ranges_cap", 1),
        ("max_npy_header_bytes", 16),
    ):
        cap_val = getattr(backend, cap_name, None)
        if type(cap_val) is not int or cap_val < min_val:
            raise CorruptSourceError("CORRUPT_SOURCE", f"Invalid {cap_name}={cap_val!r} on NPZ backend.")

    if backend.slice_mode not in ("seek_read", "mmap_limited"):
        raise CorruptSourceError("CORRUPT_SOURCE", f"Unsupported slice_mode={backend.slice_mode!r}")

    return backend


def _validate_raw_sha256_pairs(raw_sha256: Any) -> None:
    if not isinstance(raw_sha256, (list, tuple)) or len(raw_sha256) < 3:
        raise ProvenanceMismatchError("PROVENANCE_MISMATCH", "raw_sha256 requires at least 3 file digest pairs")
    for idx, pair in enumerate(raw_sha256):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ProvenanceMismatchError("PROVENANCE_MISMATCH", f"raw_sha256[{idx}] must be [name, sha256]")
        fname, digest = pair[0], pair[1]
        if type(fname) is not str or not fname.strip():
            raise ProvenanceMismatchError("PROVENANCE_MISMATCH", f"raw_sha256[{idx}] invalid filename")
        if type(digest) is not str or not _SHA256_RE.fullmatch(digest):
            raise ProvenanceMismatchError("PROVENANCE_MISMATCH", f"raw_sha256[{idx}] invalid SHA-256 digest")


def _validate_json_safe_value(value: Any, *, path: str = "$") -> None:
    """Reject non-finite floats or non-string dict keys before handoff serialization."""
    if value is None or type(value) in (bool, int, str):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise CorruptSourceError("CORRUPT_SOURCE", f"Non-finite float at {path}")
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            if type(k) is not str:
                raise CorruptSourceError("CORRUPT_SOURCE", f"Non-string key at {path}: {k!r}")
            _validate_json_safe_value(v, path=f"{path}.{k}")
        return
    if isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            _validate_json_safe_value(item, path=f"{path}[{idx}]")
        return
    raise CorruptSourceError("CORRUPT_SOURCE", f"Unsupported type at {path}: {type(value).__name__}")


def _validate_npz_read_result_and_stats(
    backend: SyntheticNpzIndexedBackend,
    raw_res: IndexReadResult,
    *,
    match_id: str,
) -> StorageIOStats:
    """Validate ``IndexReadResult`` and ``StorageIOStats`` emitted by ``SyntheticNpzIndexedBackend``."""
    if type(raw_res) is not IndexReadResult:
        raise BlockedRealAccessError(
            "BLOCKED_UNPROVEN_BACKEND",
            f"Expected exact IndexReadResult, got {type(raw_res).__name__!r}.",
        )

    io_stats = backend.last_io_stats
    if type(io_stats) is not StorageIOStats:
        raise CorruptSourceError("CORRUPT_SOURCE", "SyntheticNpzIndexedBackend did not record StorageIOStats.")

    if io_stats.crc_verified is not False or io_stats.whole_archive_hashed is not False:
        raise CorruptSourceError(
            "CORRUPT_SOURCE",
            "Bounded NPZ read must report crc_verified=False and whole_archive_hashed=False.",
        )

    if io_stats.total_logical_bytes_read > backend.max_bytes_cap:
        raise StorageBudgetExceededError(
            "IO_BUDGET_EXCEEDED",
            f"Logical bytes {io_stats.total_logical_bytes_read} exceeds cap {backend.max_bytes_cap}",
        )
    meta_family = io_stats.index_bytes_read + io_stats.metadata_bytes_read + io_stats.header_bytes_read
    if meta_family > backend.max_metadata_bytes_cap:
        raise StorageBudgetExceededError(
            "METADATA_BUDGET_EXCEEDED",
            f"Index+metadata+header bytes {meta_family} exceeds cap {backend.max_metadata_bytes_cap}",
        )
    if len(io_stats.read_ranges) > backend.max_read_ranges_cap:
        raise StorageBudgetExceededError(
            "IO_BUDGET_EXCEEDED",
            f"Read ranges {len(io_stats.read_ranges)} exceeds cap {backend.max_read_ranges_cap}",
        )
    if len(raw_res.frames) > backend.max_frames_cap:
        raise StorageBudgetExceededError(
            "FRAMES_BUDGET_EXCEEDED",
            f"Frame count {len(raw_res.frames)} exceeds cap {backend.max_frames_cap}",
        )

    if _contains_events_key(raw_res.provenance) or _contains_events_key(raw_res.roster) or _contains_events_key(raw_res.frames):
        raise FutureLeakageError("EVENT_LEAKAGE_FORBIDDEN", "Forbidden 'events' key found in NPZ read result.")

    prov = raw_res.provenance
    _validate_json_safe_value(prov, path="provenance")
    if prov.get("source_kind") != "synthetic_fixture":
        raise BlockedRealAccessError(
            "BLOCKED_REAL_DATA_NOT_AUTHORIZED",
            f"provenance.source_kind must be 'synthetic_fixture', got {prov.get('source_kind')!r}",
        )
    if prov.get("derived_from_real_match") is True or prov.get("blocked") is True:
        raise BlockedRealAccessError(
            "BLOCKED_REAL_DATA_NOT_AUTHORIZED",
            "Provenance indicates real-match derivation or upstream block.",
        )
    if prov.get("match_id") != match_id or match_id in FORBIDDEN_REAL_MATCH_IDS:
        raise ProvenanceMismatchError("PROVENANCE_MISMATCH", f"Unexpected provenance match_id={prov.get('match_id')!r}")
    if prov.get("official_checksum_verified") is not False:
        raise ProvenanceMismatchError(
            "PROVENANCE_MISMATCH",
            "Synthetic NPZ fixtures must declare official_checksum_verified=False.",
        )
    if prov.get("read_backend") != SUPPORTED_NPZ_READ_BACKEND:
        raise ProvenanceMismatchError(
            "PROVENANCE_MISMATCH",
            f"Expected read_backend={SUPPORTED_NPZ_READ_BACKEND!r}, got {prov.get('read_backend')!r}",
        )
    _validate_raw_sha256_pairs(prov.get("raw_sha256"))

    pdims = prov.get("pitch_dimensions_m")
    if not isinstance(pdims, (list, tuple)) or len(pdims) != 2:
        raise CorruptSourceError("CORRUPT_SOURCE", "pitch_dimensions_m must be a 2-element list")
    for idx, dim in enumerate(pdims):
        if type(dim) is not str or not _CANONICAL_RATIONAL_RE.fullmatch(dim) or Fraction(dim) <= 0:
            raise CorruptSourceError("CORRUPT_SOURCE", f"pitch_dimensions_m[{idx}] must be positive canonical rational str")

    arch_prov = prov.get("archive_provenance")
    if not isinstance(arch_prov, Mapping):
        raise BlockedRealAccessError(
            "BLOCKED_PROVENANCE_UNVERIFIED_FOR_BOUNDED_READ",
            "Missing provenance.archive_provenance in NPZ read result.",
        )
    trusted_sha = arch_prov.get("trusted_archive_sha256")
    if type(trusted_sha) is not str or not _SHA256_RE.fullmatch(trusted_sha):
        raise ProvenanceMismatchError("PROVENANCE_MISMATCH", "Invalid archive_provenance.trusted_archive_sha256")
    if "archive_size_bytes" in arch_prov:
        arch_size_decl = arch_prov["archive_size_bytes"]
        if type(arch_size_decl) is not int or arch_size_decl != io_stats.archive_size_bytes:
            raise ProvenanceMismatchError(
                "PROVENANCE_MISMATCH",
                f"archive_size_bytes mismatch: index={arch_size_decl!r}, stat={io_stats.archive_size_bytes}",
            )

    return io_stats


class TrustedSyntheticNpzAdapter(SyntheticIndexedFixtureBackend):
    """Explicit narrow adapter allowing ``BoundedWindowReader`` to read ``SyntheticNpzIndexedBackend`` safely."""

    def __init__(self, npz_backend: SyntheticNpzIndexedBackend) -> None:
        validated = _validate_genuine_npz_backend(npz_backend)
        super().__init__(
            validated.index_path,
            allowed_roots=validated.allowed_roots,
            max_frames_cap=validated.max_frames_cap,
            max_bytes_cap=validated.max_bytes_cap,
            max_read_ranges_cap=validated.max_read_ranges_cap,
        )
        self._npz_backend = validated
        self.last_io_stats: Optional[StorageIOStats] = None
        self.last_provenance: Optional[Dict[str, Any]] = None

    @property
    def npz_backend(self) -> SyntheticNpzIndexedBackend:
        return self._npz_backend

    def load_full_match(self, *args: Any, **kwargs: Any) -> Any:
        raise FullMatchLoadingForbiddenError(
            "BLOCKED_FULL_MATCH_LOADING_FORBIDDEN",
            "Refusing full-match load on TrustedSyntheticNpzAdapter; only bounded NPZ row slices are permitted.",
        )

    def _load_and_validate_index(self, *args: Any, **kwargs: Any) -> Any:
        raise BlockedRealAccessError(
            "BLOCKED_DIRECT_INDEX_INTERNALS",
            "Use inspect_index_only() or read_indexed_window() on TrustedSyntheticNpzAdapter.",
        )

    def inspect_index_only(
        self,
        *,
        expected_match_id: Optional[str] = None,
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Tuple[IndexedFrameRef, ...]]:
        """Read ONLY the event-free synthetic NPZ index metadata without touching NPZ row payloads."""
        _validate_genuine_npz_backend(self._npz_backend)
        if expected_match_id is not None:
            _validate_match_id_not_real(expected_match_id)

        meta, _npz_path, entries, _sentinels, _idx_bytes = self._npz_backend._load_and_validate_index(
            expected_match_id=expected_match_id,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        if _contains_events_key(meta):
            raise StorageLeakageError("EVENT_LEAKAGE_FORBIDDEN", "Index metadata must not contain 'events'.")
        _validate_match_id_not_real(meta["provenance"].get("match_id"))

        refs = tuple(
            IndexedFrameRef(
                period=p,
                source_frame_id=fid,
                t_s_str=t_str,
                t_s=t_q,
                byte_offset=0,
                byte_length=1,
                storage_row_index=row_idx,
            )
            for p, fid, t_str, t_q, row_idx in entries
        )
        return meta, refs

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
        _validate_genuine_npz_backend(self._npz_backend)
        _validate_match_id_not_real(match_id)

        raw_res = self._npz_backend.read_indexed_window(
            match_id=match_id,
            period=period,
            min_timestamp_s=min_timestamp_s,
            max_timestamp_s=max_timestamp_s,
            max_source_frame_id=max_source_frame_id,
            allow_future_posthoc=allow_future_posthoc,
            online_decision_sealed=online_decision_sealed,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        io_stats = _validate_npz_read_result_and_stats(self._npz_backend, raw_res, match_id=match_id)
        self.last_io_stats = io_stats
        self.last_provenance = dict(raw_res.provenance)
        return raw_res


class NpzBoundedWindowReader(BoundedWindowReader):
    """Bounded-window reader restricted to genuine ``SyntheticNpzIndexedBackend`` or ``BlockedRealDataAdapter``."""

    def __init__(
        self,
        backend: Union[SyntheticNpzIndexedBackend, TrustedSyntheticNpzAdapter, BlockedRealDataAdapter],
    ) -> None:
        self._last_storage_io_stats: Optional[StorageIOStats] = None
        self._last_provenance: Optional[Dict[str, Any]] = None

        if type(backend) is BlockedRealDataAdapter:
            super().__init__(backend)
            self._adapter: Optional[TrustedSyntheticNpzAdapter] = None
            return

        if type(backend) is SyntheticNpzIndexedBackend:
            adapter = TrustedSyntheticNpzAdapter(backend)
        elif type(backend) is TrustedSyntheticNpzAdapter:
            _validate_genuine_npz_backend(backend.npz_backend)
            adapter = backend
        else:
            raise BlockedRealAccessError(
                "BLOCKED_UNPROVEN_BACKEND",
                f"NpzBoundedWindowReader accepts only SyntheticNpzIndexedBackend, "
                f"TrustedSyntheticNpzAdapter, or BlockedRealDataAdapter; got {type(backend).__name__!r}.",
            )

        super().__init__(adapter)
        self._adapter = adapter

    @property
    def last_storage_io_stats(self) -> Optional[StorageIOStats]:
        return self._last_storage_io_stats

    @property
    def last_raw_provenance(self) -> Optional[Mapping[str, Any]]:
        if self._last_provenance is None:
            return None
        return freeze_mapping(self._last_provenance)

    def read_prefix_window(
        self,
        *,
        match_id: str,
        period: int,
        anchor_source_frame_id: Optional[int] = None,
        anchor_timestamp_s: Optional[Union[int, str, Fraction]] = None,
        prefix_cutoff_period: int,
        prefix_cutoff_source_frame_id: int,
        prefix_cutoff_timestamp_s: Union[int, str, Fraction],
        prior_window_s: Union[int, str, Fraction],
        horizon_window_s: Optional[Any] = None,
        include_events: bool = False,
        caller_role: str = "online_eligibility",
        request_id: str = "req-npz-online",
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> BoundedWindowSlice:
        if self._adapter is not None:
            _validate_match_id_not_real(match_id)

        wslice = super().read_prefix_window(
            match_id=match_id,
            period=period,
            anchor_source_frame_id=anchor_source_frame_id,
            anchor_timestamp_s=anchor_timestamp_s,
            prefix_cutoff_period=prefix_cutoff_period,
            prefix_cutoff_source_frame_id=prefix_cutoff_source_frame_id,
            prefix_cutoff_timestamp_s=prefix_cutoff_timestamp_s,
            prior_window_s=prior_window_s,
            horizon_window_s=horizon_window_s,
            include_events=include_events,
            caller_role=caller_role,
            request_id=request_id,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        if self._adapter is not None:
            self._last_storage_io_stats = self._adapter.last_io_stats
            self._last_provenance = (
                dict(self._adapter.last_provenance) if self._adapter.last_provenance is not None else None
            )
        return wslice

    def read_posthoc_horizon_window(
        self,
        *,
        match_id: str,
        period: int,
        anchor_source_frame_id: int,
        anchor_timestamp_s: Union[int, str, Fraction],
        horizon_window_s: Union[int, str, Fraction],
        online_decision_sealed: bool,
        include_events: bool = False,
        request_id: str = "req-npz-posthoc",
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> BoundedWindowSlice:
        if self._adapter is not None:
            _validate_match_id_not_real(match_id)

        wslice = super().read_posthoc_horizon_window(
            match_id=match_id,
            period=period,
            anchor_source_frame_id=anchor_source_frame_id,
            anchor_timestamp_s=anchor_timestamp_s,
            horizon_window_s=horizon_window_s,
            online_decision_sealed=online_decision_sealed,
            include_events=include_events,
            request_id=request_id,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        if self._adapter is not None:
            self._last_storage_io_stats = self._adapter.last_io_stats
            self._last_provenance = (
                dict(self._adapter.last_provenance) if self._adapter.last_provenance is not None else None
            )
        return wslice


def read_npz_prefix_window(
    backend: Union[SyntheticNpzIndexedBackend, TrustedSyntheticNpzAdapter, BlockedRealDataAdapter],
    *,
    match_id: str,
    period: int,
    prefix_cutoff_period: int,
    prefix_cutoff_source_frame_id: int,
    prefix_cutoff_timestamp_s: Union[int, str, Fraction],
    prior_window_s: Union[int, str, Fraction],
    anchor_source_frame_id: Optional[int] = None,
    anchor_timestamp_s: Optional[Union[int, str, Fraction]] = None,
    horizon_window_s: Optional[Any] = None,
    include_events: bool = False,
    caller_role: str = "online_eligibility",
    request_id: str = "req-npz-online",
    expected_match_fingerprint_sha256: Optional[str] = None,
) -> BoundedWindowSlice:
    """Read a strictly causal online ``BoundedWindowSlice`` from ``SyntheticNpzIndexedBackend``."""
    reader = NpzBoundedWindowReader(backend)
    return reader.read_prefix_window(
        match_id=match_id,
        period=period,
        anchor_source_frame_id=anchor_source_frame_id,
        anchor_timestamp_s=anchor_timestamp_s,
        prefix_cutoff_period=prefix_cutoff_period,
        prefix_cutoff_source_frame_id=prefix_cutoff_source_frame_id,
        prefix_cutoff_timestamp_s=prefix_cutoff_timestamp_s,
        prior_window_s=prior_window_s,
        horizon_window_s=horizon_window_s,
        include_events=include_events,
        caller_role=caller_role,
        request_id=request_id,
        expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
    )


def build_npz_prefix_handoff(
    backend: Union[SyntheticNpzIndexedBackend, TrustedSyntheticNpzAdapter, BlockedRealDataAdapter],
    *,
    match_id: str,
    period: int,
    prefix_cutoff_period: int,
    prefix_cutoff_source_frame_id: int,
    prefix_cutoff_timestamp_s: Union[int, str, Fraction],
    prior_window_s: Union[int, str, Fraction],
    anchor_source_frame_id: Optional[int] = None,
    anchor_timestamp_s: Optional[Union[int, str, Fraction]] = None,
    nominal_step: int = 0,
    nominal_time_s: Optional[Fraction] = None,
    context_decl: ContextDeclaration = ContextDeclaration(),
    quality_config: QualityConfig = QualityConfig(),
    request_id: str = "req-npz-online",
    expected_match_fingerprint_sha256: Optional[str] = None,
    return_blocked_on_real_adapter: bool = False,
) -> Dict[str, Any]:
    """Primary R10-C callable: read bounded NPZ prefix and emit validated ``rton.empirical.prefix.v1`` handoff."""
    if type(backend) is BlockedRealDataAdapter:
        if not return_blocked_on_real_adapter:
            backend.open_real_source(match_id=match_id)
        blocked_handoff = build_blocked_prefix_handoff(
            match_id=match_id,
            period=period,
            source_frame_id=prefix_cutoff_source_frame_id,
            cutoff_s=prefix_cutoff_timestamp_s,
            reason_codes=[
                "BLOCKED_REAL_DATA_EXECUTION_NOT_AUTHORIZED",
                "BLOCKED_NPZ_NOT_MMAP_SLICEABLE",
                "BLOCKED_META_JSON_EMBEDS_EVENTS",
            ],
            detail="Real tracking archives remain BLOCKED pending owner-approved index/provenance policy and access gate.",
        )
        return {
            "bridge_schema_version": NPZ_BRIDGE_SCHEMA_VERSION,
            "window_slice": None,
            "ledger_record": None,
            "prefix_handoff": blocked_handoff,
            "storage_io_stats": None,
        }

    reader = NpzBoundedWindowReader(backend)
    wslice = reader.read_prefix_window(
        match_id=match_id,
        period=period,
        anchor_source_frame_id=anchor_source_frame_id,
        anchor_timestamp_s=anchor_timestamp_s,
        prefix_cutoff_period=prefix_cutoff_period,
        prefix_cutoff_source_frame_id=prefix_cutoff_source_frame_id,
        prefix_cutoff_timestamp_s=prefix_cutoff_timestamp_s,
        prior_window_s=prior_window_s,
        request_id=request_id,
        expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
    )

    elig = evaluate_prefix_window_eligibility(
        wslice,
        nominal_step=nominal_step,
        nominal_time_s=nominal_time_s,
        context_decl=context_decl,
        quality_config=quality_config,
    )

    io_stats = reader.last_storage_io_stats
    raw_prov = reader.last_raw_provenance
    handoff_dict = unfreeze_to_json_dict(elig["prefix_handoff"])
    src_prov = dict(handoff_dict["source_provenance"])
    src_prov["bridge_schema_version"] = NPZ_BRIDGE_SCHEMA_VERSION
    if io_stats is not None:
        src_prov["storage_io_stats"] = io_stats.to_dict()
    if raw_prov is not None and "archive_provenance" in raw_prov:
        src_prov["archive_provenance"] = unfreeze_to_json_dict(raw_prov["archive_provenance"])
    handoff_dict["source_provenance"] = src_prov

    validate_prefix_handoff_payload(handoff_dict)

    return {
        "bridge_schema_version": NPZ_BRIDGE_SCHEMA_VERSION,
        "window_slice": wslice,
        "ledger_record": elig["ledger_record"],
        "prefix_handoff": freeze_mapping(handoff_dict),
        "storage_io_stats": freeze_mapping(io_stats.to_dict()) if io_stats is not None else None,
    }


__all__ = [
    "FORBIDDEN_REAL_MATCH_IDS",
    "NPZ_BRIDGE_BLOCKER_SPEC",
    "NPZ_BRIDGE_SCHEMA_VERSION",
    "NpzBoundedWindowReader",
    "SUPPORTED_NPZ_READ_BACKEND",
    "TrustedSyntheticNpzAdapter",
    "build_npz_prefix_handoff",
    "read_npz_prefix_window",
]
