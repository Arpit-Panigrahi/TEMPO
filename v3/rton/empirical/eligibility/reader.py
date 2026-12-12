"""Bounded-window read API (``rton.bounded_window.v1``) with immutable slices.

Provides:
- ``read_prefix_window(...)``: strictly causal online path (``caller_role == "online_eligibility"``,
  ``horizon_window_s is None``, ``include_events is False``).
- ``read_posthoc_horizon_window(...)``: separated offline posthoc path requiring
  ``online_decision_sealed=True``.
- ``BoundedWindowReader``: stateful wrapper enforcing backend provenance and refusing
  full-match loading or real-data access.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Any, Dict, Mapping, Optional, Tuple, Union

from v3.rton.empirical.eligibility.backend import (
    BlockedRealAccessError,
    BlockedRealDataAdapter,
    BoundedBackendError,
    CorruptSourceError,
    FullMatchLoadingForbiddenError,
    FutureLeakageError,
    IOBudgetExceededError,
    ProvenanceMismatchError,
    SyntheticIndexedFixtureBackend,
)
from v3.rton.empirical.eligibility.rationals import (
    ExactRationalError,
    format_canonical_rational,
    parse_canonical_rational_str,
    parse_exact_rational,
    require_strict_bool,
    require_strict_int,
)

BOUNDED_WINDOW_SCHEMA_VERSION = "rton.bounded_window.v1"


@dataclass(frozen=True)
class PrefixCutoff:
    period: int
    max_source_frame_id: int
    max_timestamp_s: Fraction
    inclusive: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "period": self.period,
            "max_source_frame_id": self.max_source_frame_id,
            "max_timestamp_s": float(self.max_timestamp_s),
            "inclusive": True,
        }

    def to_exact_dict(self) -> Dict[str, Any]:
        return {
            "period": self.period,
            "max_source_frame_id": self.max_source_frame_id,
            "max_timestamp_s_rational": format_canonical_rational(self.max_timestamp_s),
            "inclusive": True,
        }


@dataclass(frozen=True)
class WindowProvenance:
    contract_version: str
    source_kind: str
    provider: str
    match_id: str
    raw_sha256: Tuple[Tuple[str, str], ...]
    match_fingerprint_sha256: str
    official_checksum_verified: bool
    license_status: str
    pitch_status: str
    pitch_dimensions_m: Tuple[Fraction, Fraction]
    source_convention: str
    cache_key: Optional[str]
    impl_digest: Optional[str]
    config_digest: Optional[str]
    read_backend: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "contract_version": self.contract_version,
            "provider": self.provider,
            "match_id": self.match_id,
            "raw_sha256": [[name, digest] for name, digest in self.raw_sha256],
            "match_fingerprint_sha256": self.match_fingerprint_sha256,
            "official_checksum_verified": self.official_checksum_verified,
            "license_status": self.license_status,
            "pitch_status": self.pitch_status,
            "pitch_dimensions_m": [float(self.pitch_dimensions_m[0]), float(self.pitch_dimensions_m[1])],
            "source_convention": self.source_convention,
            "cache_key": self.cache_key,
            "impl_digest": self.impl_digest,
            "config_digest": self.config_digest,
            "read_backend": self.read_backend,
        }


@dataclass(frozen=True)
class IOBounds:
    whole_match_loaded: bool
    future_frames_exposed: bool
    events_exposed: bool
    max_exposed_period: int
    max_exposed_source_frame_id: int
    max_exposed_timestamp_s: Fraction
    frames_returned: int
    bytes_read_window: int
    peak_rss_bytes: int
    read_elapsed_ms: float
    requested_ranges: Tuple[Tuple[int, int], ...]
    read_ranges: Tuple[Tuple[int, int], ...]
    index_bytes_read: int
    seek_calls: int
    read_calls: int

    def to_dict(self) -> Dict[str, Any]:
        return {
            "whole_match_loaded": self.whole_match_loaded,
            "future_frames_exposed": self.future_frames_exposed,
            "events_exposed": self.events_exposed,
            "max_exposed_period": self.max_exposed_period,
            "max_exposed_source_frame_id": self.max_exposed_source_frame_id,
            "max_exposed_timestamp_s": float(self.max_exposed_timestamp_s),
            "frames_returned": self.frames_returned,
            "bytes_read_window": self.bytes_read_window,
            "peak_rss_bytes": self.peak_rss_bytes,
            "read_elapsed_ms": self.read_elapsed_ms,
        }

    def to_extended_dict(self) -> Dict[str, Any]:
        out = self.to_dict()
        out.update(
            {
                "max_exposed_timestamp_s_rational": format_canonical_rational(self.max_exposed_timestamp_s),
                "requested_ranges": [list(r) for r in self.requested_ranges],
                "read_ranges": [list(r) for r in self.read_ranges],
                "index_bytes_read": self.index_bytes_read,
                "seek_calls": self.seek_calls,
                "read_calls": self.read_calls,
            }
        )
        return out


@dataclass(frozen=True)
class PlayerDescriptor:
    player_id: str
    team_id: str
    source_label: str
    jersey_number: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "player_id": self.player_id,
            "team_id": self.team_id,
            "source_label": self.source_label,
            "jersey_number": self.jersey_number,
        }


@dataclass(frozen=True)
class PlayerFrameObs:
    observed: bool
    x_m: Optional[Fraction]
    y_m: Optional[Fraction]
    on_pitch: Optional[bool]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observed": self.observed,
            "xy_m": [float(self.x_m), float(self.y_m)] if (self.observed and self.x_m is not None and self.y_m is not None) else None,
            "on_pitch": self.on_pitch,
        }

    def to_exact_dict(self) -> Dict[str, Any]:
        return {
            "x_m": format_canonical_rational(self.x_m) if (self.observed and self.x_m is not None) else None,
            "y_m": format_canonical_rational(self.y_m) if (self.observed and self.y_m is not None) else None,
            "xy_valid": self.observed,
        }


@dataclass(frozen=True)
class BallFrameObs:
    observed: bool
    x_m: Optional[Fraction]
    y_m: Optional[Fraction]
    z_m: Optional[Fraction]
    z_valid: bool
    in_play: Optional[bool]
    conflict: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "observed": self.observed,
            "xy_m": [float(self.x_m), float(self.y_m)] if (self.observed and self.x_m is not None and self.y_m is not None) else None,
            "z_m": float(self.z_m) if (self.z_valid and self.z_m is not None) else None,
            "z_valid": self.z_valid,
            "in_play": self.in_play,
            "conflict": self.conflict,
        }

    def to_exact_dict(self) -> Dict[str, Any]:
        return {
            "x_m": format_canonical_rational(self.x_m) if (self.observed and self.x_m is not None) else None,
            "y_m": format_canonical_rational(self.y_m) if (self.observed and self.y_m is not None) else None,
            "xy_valid": self.observed,
            "z_m": format_canonical_rational(self.z_m) if (self.z_valid and self.z_m is not None) else None,
            "z_valid": self.z_valid,
            "in_play": self.in_play,
            "conflict": self.conflict,
        }


@dataclass(frozen=True)
class WindowFrame:
    period: int
    source_frame_id: int
    timestamp_s: Fraction
    row_present: Mapping[str, bool]
    ball: BallFrameObs
    players: Mapping[str, PlayerFrameObs]
    storage_row_index: int  # Explicit distinct metadata, never used as source_frame_id

    def to_dict(self) -> Dict[str, Any]:
        return {
            "period": self.period,
            "source_frame_id": self.source_frame_id,
            "timestamp_s": float(self.timestamp_s),
            "row_present": {"home": bool(self.row_present["home"]), "away": bool(self.row_present["away"])},
            "ball": self.ball.to_dict(),
            "players": {pid: obs.to_dict() for pid, obs in self.players.items()},
        }

    def to_exact_handoff_dict(self) -> Dict[str, Any]:
        return {
            "source_frame_id": str(self.source_frame_id),
            "period": str(self.period),
            "t_s": format_canonical_rational(self.timestamp_s),
            "players": {pid: obs.to_exact_dict() for pid, obs in self.players.items()},
            "ball": self.ball.to_exact_dict(),
        }


@dataclass(frozen=True)
class BoundedWindowSlice:
    schema_version: str
    request_id: str
    caller_role: str
    status: str
    provenance: WindowProvenance
    cutoff: PrefixCutoff
    io_bounds: IOBounds
    roster: Tuple[PlayerDescriptor, ...]
    frames: Tuple[WindowFrame, ...]

    def to_r07_response_dict(self) -> Dict[str, Any]:
        """Serialize to R07-B ``BoundedWindowSlice`` JSON-compatible dict."""
        return {
            "schema_version": self.schema_version,
            "request_id": self.request_id,
            "caller_role": self.caller_role,
            "status": self.status,
            "provenance": self.provenance.to_dict(),
            "cutoff": self.cutoff.to_dict(),
            "io_bounds": self.io_bounds.to_dict(),
            "roster": [p.to_dict() for p in self.roster],
            "frames": [f.to_dict() for f in self.frames],
        }


def _current_process_rss_bytes() -> int:
    """Best-effort current process memory in bytes without external dependencies."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.PeakWorkingSetSize)
        except Exception:
            return 0
    return 0


def _parse_frame(raw_frame: Mapping[str, Any]) -> WindowFrame:
    period = require_strict_int(raw_frame.get("period"), name="frame.period", minimum=1)
    source_frame_id = require_strict_int(raw_frame.get("source_frame_id"), name="frame.source_frame_id", minimum=0)
    t_s = parse_canonical_rational_str(raw_frame.get("t_s"), name="frame.t_s")
    if t_s < 0:
        raise CorruptSourceError("CORRUPT_SOURCE", f"Negative frame timestamp: {t_s}")

    rp = raw_frame.get("row_present")
    if not isinstance(rp, Mapping):
        raise CorruptSourceError("CORRUPT_SOURCE", "Missing frame.row_present")
    row_present = MappingProxyType(
        {
            "home": require_strict_bool(rp.get("home"), name="row_present.home"),
            "away": require_strict_bool(rp.get("away"), name="row_present.away"),
        }
    )

    b_raw = raw_frame.get("ball")
    if not isinstance(b_raw, Mapping):
        raise CorruptSourceError("CORRUPT_SOURCE", "Missing frame.ball")
    b_obs = require_strict_bool(b_raw.get("xy_valid"), name="ball.xy_valid")
    b_conflict = require_strict_bool(b_raw.get("conflict"), name="ball.conflict")
    if b_obs and b_conflict:
        raise CorruptSourceError("CORRUPT_SOURCE", "ball.xy_valid=True and ball.conflict=True are mutually inconsistent")
    if b_obs:
        bx = parse_canonical_rational_str(b_raw.get("x_m"), name="ball.x_m")
        by = parse_canonical_rational_str(b_raw.get("y_m"), name="ball.y_m")
    else:
        if b_raw.get("x_m") is not None or b_raw.get("y_m") is not None:
            raise CorruptSourceError("CORRUPT_SOURCE", "Invalid ball xy must be null (never zero-filled)")
        bx, by = None, None

    bz_valid = require_strict_bool(b_raw.get("z_valid"), name="ball.z_valid")
    if bz_valid:
        if not b_obs:
            raise CorruptSourceError("CORRUPT_SOURCE", "ball.z_valid=True requires ball.xy_valid=True")
        bz = parse_canonical_rational_str(b_raw.get("z_m"), name="ball.z_m")
    else:
        if b_raw.get("z_m") is not None:
            raise CorruptSourceError("CORRUPT_SOURCE", "ball.z_m must be null when z_valid=False")
        bz = None

    b_in_play_raw = b_raw.get("in_play")
    if b_in_play_raw is not None:
        b_in_play: Optional[bool] = require_strict_bool(b_in_play_raw, name="ball.in_play")
    else:
        b_in_play = None

    ball = BallFrameObs(
        observed=b_obs,
        x_m=bx,
        y_m=by,
        z_m=bz,
        z_valid=bz_valid,
        in_play=b_in_play,
        conflict=b_conflict,
    )

    p_raw = raw_frame.get("players")
    if not isinstance(p_raw, Mapping):
        raise CorruptSourceError("CORRUPT_SOURCE", "Missing frame.players mapping")

    players_dict: Dict[str, PlayerFrameObs] = {}
    for pid, obs in p_raw.items():
        if not isinstance(pid, str) or not pid or not isinstance(obs, Mapping):
            raise CorruptSourceError("CORRUPT_SOURCE", f"Invalid player entry {pid!r}")
        p_obs = require_strict_bool(obs.get("xy_valid"), name=f"players[{pid}].xy_valid")
        if p_obs:
            px = parse_canonical_rational_str(obs.get("x_m"), name=f"players[{pid}].x_m")
            py = parse_canonical_rational_str(obs.get("y_m"), name=f"players[{pid}].y_m")
        else:
            if obs.get("x_m") is not None or obs.get("y_m") is not None:
                raise CorruptSourceError(
                    "CORRUPT_SOURCE",
                    f"Unobserved player {pid!r} must have null coordinates (no zero-fill)",
                )
            px, py = None, None
        on_pitch_raw = obs.get("on_pitch")
        on_pitch = None if on_pitch_raw is None else require_strict_bool(on_pitch_raw, name=f"players[{pid}].on_pitch")
        players_dict[pid] = PlayerFrameObs(observed=p_obs, x_m=px, y_m=py, on_pitch=on_pitch)

    return WindowFrame(
        period=period,
        source_frame_id=source_frame_id,
        timestamp_s=t_s,
        row_present=row_present,
        ball=ball,
        players=MappingProxyType(players_dict),
        storage_row_index=require_strict_int(raw_frame.get("_storage_row_index", 0), name="storage_row_index", minimum=0),
    )


def _build_provenance(raw_prov: Mapping[str, Any]) -> WindowProvenance:
    raw_hashes = tuple((str(pair[0]), str(pair[1])) for pair in raw_prov.get("raw_sha256", ()))
    if len(raw_hashes) < 3:
        raise ProvenanceMismatchError("PROVENANCE_MISMATCH", "raw_sha256 requires at least 3 file digest pairs")
    pdims = raw_prov.get("pitch_dimensions_m")
    if not isinstance(pdims, (list, tuple)) or len(pdims) != 2:
        raise CorruptSourceError("CORRUPT_SOURCE", "pitch_dimensions_m must have 2 elements")
    plen = parse_canonical_rational_str(pdims[0], name="pitch_dimensions_m[0]")
    pwid = parse_canonical_rational_str(pdims[1], name="pitch_dimensions_m[1]")
    if plen <= 0 or pwid <= 0:
        raise CorruptSourceError("CORRUPT_SOURCE", "pitch_dimensions_m must be > 0")
    return WindowProvenance(
        contract_version=str(raw_prov.get("contract_version", "")),
        source_kind=str(raw_prov.get("source_kind", "")),
        provider=str(raw_prov.get("provider", "")),
        match_id=str(raw_prov.get("match_id", "")),
        raw_sha256=raw_hashes,
        match_fingerprint_sha256=str(raw_prov.get("match_fingerprint_sha256", "")),
        official_checksum_verified=require_strict_bool(
            raw_prov.get("official_checksum_verified"), name="official_checksum_verified"
        ),
        license_status=str(raw_prov.get("license_status", "")),
        pitch_status=str(raw_prov.get("pitch_status", "")),
        pitch_dimensions_m=(plen, pwid),
        source_convention=str(raw_prov.get("source_convention", "")),
        cache_key=raw_prov.get("cache_key"),
        impl_digest=raw_prov.get("impl_digest"),
        config_digest=raw_prov.get("config_digest"),
        read_backend=str(raw_prov.get("read_backend", "bounded_indexed_sidecar_slice")),
    )


class BoundedWindowReader:
    """Causal bounded-window reader supporting synthetic indexed fixtures only."""

    def __init__(self, backend: Union[SyntheticIndexedFixtureBackend, BlockedRealDataAdapter]) -> None:
        if isinstance(backend, BlockedRealDataAdapter):
            self._backend = backend
        elif isinstance(backend, SyntheticIndexedFixtureBackend):
            self._backend = backend
        else:
            raise BlockedRealAccessError(
                "BLOCKED_UNPROVEN_BACKEND",
                f"Unsupported or unproven backend type {type(backend).__name__!r}; failing closed.",
            )

    def load_full_match(self, *args: Any, **kwargs: Any) -> Any:
        raise FullMatchLoadingForbiddenError(
            "BLOCKED_FULL_MATCH_LOADING_FORBIDDEN",
            "BoundedWindowReader refuses whole-match loading.",
        )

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
        request_id: str = "req-online",
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> BoundedWindowSlice:
        """Read strictly causal prefix frames <= cutoff within the same period."""
        if caller_role != "online_eligibility":
            raise FutureLeakageError(
                "FUTURE_INPUT_DETECTED",
                f"read_prefix_window requires caller_role='online_eligibility', got {caller_role!r}",
            )
        if horizon_window_s is not None:
            raise FutureLeakageError(
                "FUTURE_INPUT_DETECTED",
                "horizon_window_s must be None in read_prefix_window (online eligibility).",
            )
        if include_events is not False:
            raise FutureLeakageError(
                "EVENT_LEAKAGE_FORBIDDEN",
                "include_events must be False in read_prefix_window.",
            )
        if isinstance(self._backend, BlockedRealDataAdapter):
            self._backend.open_real_source(match_id=match_id)

        p_int = require_strict_int(period, name="period", minimum=1)
        cutoff_p = require_strict_int(prefix_cutoff_period, name="prefix_cutoff_period", minimum=1)
        if cutoff_p != p_int:
            raise FutureLeakageError(
                "FUTURE_INPUT_DETECTED",
                f"prefix_cutoff_period ({cutoff_p}) != period ({p_int})",
            )
        cutoff_fid = require_strict_int(
            prefix_cutoff_source_frame_id, name="prefix_cutoff_source_frame_id", minimum=0
        )
        cutoff_ts = parse_exact_rational(prefix_cutoff_timestamp_s, name="prefix_cutoff_timestamp_s")
        if cutoff_ts < 0:
            raise CorruptSourceError("CORRUPT_SOURCE", "prefix_cutoff_timestamp_s must be >= 0")

        prior_q = parse_exact_rational(prior_window_s, name="prior_window_s")
        if prior_q <= 0 or prior_q > Fraction(30, 1):
            raise CorruptSourceError("CORRUPT_SOURCE", f"prior_window_s must be in (0, 30], got {prior_q}")

        if anchor_source_frame_id is not None:
            a_fid = require_strict_int(anchor_source_frame_id, name="anchor_source_frame_id", minimum=0)
            if a_fid > cutoff_fid:
                raise FutureLeakageError(
                    "FUTURE_INPUT_DETECTED",
                    f"anchor_source_frame_id ({a_fid}) > prefix_cutoff_source_frame_id ({cutoff_fid})",
                )
        if anchor_timestamp_s is not None:
            a_ts = parse_exact_rational(anchor_timestamp_s, name="anchor_timestamp_s")
            if a_ts > cutoff_ts:
                raise FutureLeakageError(
                    "FUTURE_INPUT_DETECTED",
                    f"anchor_timestamp_s ({a_ts}) > prefix_cutoff_timestamp_s ({cutoff_ts})",
                )

        min_ts = max(Fraction(0, 1), cutoff_ts - prior_q)
        t0 = time.perf_counter()
        raw_res = self._backend.read_indexed_window(
            match_id=match_id,
            period=p_int,
            min_timestamp_s=min_ts,
            max_timestamp_s=cutoff_ts,
            max_source_frame_id=cutoff_fid,
            allow_future_posthoc=False,
            online_decision_sealed=False,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        frames = tuple(_parse_frame(f) for f in raw_res.frames)
        for idx, fr in enumerate(frames):
            if fr.period != p_int:
                raise FutureLeakageError("FUTURE_INPUT_DETECTED", "Frame period mismatch")
            if fr.source_frame_id > cutoff_fid or fr.timestamp_s > cutoff_ts:
                raise FutureLeakageError("FUTURE_INPUT_DETECTED", "Frame exceeded prefix cutoff")
            if idx > 0:
                prev = frames[idx - 1]
                if fr.source_frame_id <= prev.source_frame_id or fr.timestamp_s <= prev.timestamp_s:
                    raise CorruptSourceError("CORRUPT_SOURCE", "Non-chronological frames in window")

        if anchor_source_frame_id is not None or anchor_timestamp_s is not None:
            anchor_matches = [
                f
                for f in frames
                if (anchor_source_frame_id is None or f.source_frame_id == anchor_source_frame_id)
                and (anchor_timestamp_s is None or f.timestamp_s == parse_exact_rational(anchor_timestamp_s, name="anchor_timestamp_s"))
            ]
            if not anchor_matches:
                # Check whether conflicting timestamp vs frame_id exists
                if anchor_source_frame_id is not None and anchor_timestamp_s is not None:
                    fid_only = [f for f in frames if f.source_frame_id == anchor_source_frame_id]
                    if fid_only:
                        raise CorruptSourceError(
                            "CORRUPT_SOURCE",
                            f"Conflicting anchor timestamp for source_frame_id={anchor_source_frame_id}",
                        )
                raise CorruptSourceError(
                    "ANCHOR_NOT_FOUND",
                    f"Requested anchor ({anchor_source_frame_id}, {anchor_timestamp_s}) not present in cutoff window",
                )

        roster = tuple(
            PlayerDescriptor(
                player_id=str(p["player_id"]),
                team_id=str(p["team_id"]),
                source_label=str(p["source_label"]),
                jersey_number=str(p.get("jersey_number", "")),
            )
            for p in raw_res.roster
        )
        prov = _build_provenance(raw_res.provenance)
        cutoff = PrefixCutoff(
            period=cutoff_p,
            max_source_frame_id=cutoff_fid,
            max_timestamp_s=cutoff_ts,
            inclusive=True,
        )
        io_bounds = IOBounds(
            whole_match_loaded=False,
            future_frames_exposed=False,
            events_exposed=False,
            max_exposed_period=raw_res.max_exposed_period,
            max_exposed_source_frame_id=raw_res.max_exposed_source_frame_id,
            max_exposed_timestamp_s=raw_res.max_exposed_timestamp_s,
            frames_returned=len(frames),
            bytes_read_window=raw_res.bytes_read_window,
            peak_rss_bytes=_current_process_rss_bytes(),
            read_elapsed_ms=elapsed_ms,
            requested_ranges=raw_res.requested_ranges,
            read_ranges=raw_res.read_ranges,
            index_bytes_read=raw_res.index_bytes_read,
            seek_calls=raw_res.seek_calls,
            read_calls=raw_res.read_calls,
        )
        return BoundedWindowSlice(
            schema_version=BOUNDED_WINDOW_SCHEMA_VERSION,
            request_id=request_id,
            caller_role="online_eligibility",
            status="OK",
            provenance=prov,
            cutoff=cutoff,
            io_bounds=io_bounds,
            roster=roster,
            frames=frames,
        )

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
        request_id: str = "req-posthoc",
        expected_match_fingerprint_sha256: Optional[str] = None,
    ) -> BoundedWindowSlice:
        """Separated offline posthoc reader for [anchor, anchor + H]; requires sealed online decision."""
        if online_decision_sealed is not True:
            raise FutureLeakageError(
                "FUTURE_INPUT_DETECTED",
                "read_posthoc_horizon_window requires online_decision_sealed=True.",
            )
        if include_events is not False:
            raise FutureLeakageError(
                "EVENT_LEAKAGE_FORBIDDEN",
                "include_events must remain False even in posthoc horizon window reads.",
            )
        if isinstance(self._backend, BlockedRealDataAdapter):
            self._backend.open_real_source(match_id=match_id)

        p_int = require_strict_int(period, name="period", minimum=1)
        a_fid = require_strict_int(anchor_source_frame_id, name="anchor_source_frame_id", minimum=0)
        a_ts = parse_exact_rational(anchor_timestamp_s, name="anchor_timestamp_s")
        h_q = parse_exact_rational(horizon_window_s, name="horizon_window_s")
        if h_q <= 0 or h_q > Fraction(10, 1):
            raise CorruptSourceError("CORRUPT_SOURCE", f"horizon_window_s must be in (0, 10], got {h_q}")

        end_ts = a_ts + h_q
        t0 = time.perf_counter()
        raw_res = self._backend.read_indexed_window(
            match_id=match_id,
            period=p_int,
            min_timestamp_s=a_ts,
            max_timestamp_s=end_ts,
            max_source_frame_id=None,
            allow_future_posthoc=True,
            online_decision_sealed=True,
            expected_match_fingerprint_sha256=expected_match_fingerprint_sha256,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        frames = tuple(_parse_frame(f) for f in raw_res.frames)

        # Anchor frame must be present and match timestamp
        anchor_matches = [f for f in frames if f.source_frame_id == a_fid and f.timestamp_s == a_ts]
        if not anchor_matches:
            raise CorruptSourceError(
                "ANCHOR_NOT_FOUND",
                f"Anchor ({a_fid}, {a_ts}) not found in posthoc horizon read",
            )

        roster = tuple(
            PlayerDescriptor(
                player_id=str(p["player_id"]),
                team_id=str(p["team_id"]),
                source_label=str(p["source_label"]),
                jersey_number=str(p.get("jersey_number", "")),
            )
            for p in raw_res.roster
        )
        prov = _build_provenance(raw_res.provenance)
        cutoff = PrefixCutoff(
            period=p_int,
            max_source_frame_id=raw_res.max_exposed_source_frame_id,
            max_timestamp_s=end_ts,
            inclusive=True,
        )
        io_bounds = IOBounds(
            whole_match_loaded=False,
            future_frames_exposed=False,
            events_exposed=False,
            max_exposed_period=raw_res.max_exposed_period,
            max_exposed_source_frame_id=raw_res.max_exposed_source_frame_id,
            max_exposed_timestamp_s=raw_res.max_exposed_timestamp_s,
            frames_returned=len(frames),
            bytes_read_window=raw_res.bytes_read_window,
            peak_rss_bytes=_current_process_rss_bytes(),
            read_elapsed_ms=elapsed_ms,
            requested_ranges=raw_res.requested_ranges,
            read_ranges=raw_res.read_ranges,
            index_bytes_read=raw_res.index_bytes_read,
            seek_calls=raw_res.seek_calls,
            read_calls=raw_res.read_calls,
        )
        return BoundedWindowSlice(
            schema_version=BOUNDED_WINDOW_SCHEMA_VERSION,
            request_id=request_id,
            caller_role="offline_posthoc_eval",
            status="OK",
            provenance=prov,
            cutoff=cutoff,
            io_bounds=io_bounds,
            roster=roster,
            frames=frames,
        )
