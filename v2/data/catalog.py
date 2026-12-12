"""Provider-independent match catalog, safe disk cache, and bounded resident store (V2-001C)."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Dict, List, Literal, Mapping, Optional, Tuple
import uuid

import numpy as np

from v2.contracts.events import Anchor, Event
from v2.contracts.tracking import Match, Player, VERSION
from v2.data.providers.idsse import discover_idsse_files, load_match as load_idsse_match
from v2.data.providers.metrica import load_match as load_metrica_match

AvailabilityState = Literal['not_loaded', 'loading', 'ready', 'error']
SOURCE_CHECK_POLICY = 'verified_on_load_immutable_snapshot'
DEFAULT_RUNTIME_CACHE_DIR = Path('v2/runtime/cache')
CONVERSION_IDENTITY_FILES: Tuple[str, ...] = (
    'v2/contracts/tracking.py',
    'v2/contracts/events.py',
    'v2/contracts/invariants.py',
    'v2/data/providers/metrica.py',
    'v2/data/providers/idsse.py',
    'v2/features/kinematics.py',
    'v2/data/catalog.py',
)


@dataclass(frozen=True)
class CatalogEntry:
    match_id: str
    provider: Literal['metrica', 'idsse']
    data_dir: Path
    display_name: str
    match_date: Optional[str]
    competition: Optional[str]
    validation_status: str
    official_checksum_verified: bool
    pitch_dimensions_assumed_or_documented: str
    capabilities: Mapping[str, Any]


def default_catalog(repo_root: Optional[Path] = None) -> Tuple[CatalogEntry, ...]:
    """Explicit server-side allowlisted match catalog; never accepts client filesystem paths."""
    root = Path(repo_root) if repo_root is not None else Path('.')
    return (
        CatalogEntry(
            match_id='metrica_game_1',
            provider='metrica',
            data_dir=root / 'data' / 'metrica',
            display_name='Metrica Sample Game 1',
            match_date=None,
            competition='Metrica Open Sample',
            validation_status='validated_v2_001a_r1_and_v2_001b_r1',
            official_checksum_verified=False,
            pitch_dimensions_assumed_or_documented='assumed_105x68_m',
            capabilities={
                'ball_z_m': False,
                'ball_in_play': False,
                'attack_direction': 'unknown',
                'roster_membership': 'unknown',
                'past_only_velocity': True,
                'event_linkage': 'frame_keyed',
            },
        ),
        CatalogEntry(
            match_id='DFL-MAT-J03WMX',
            provider='idsse',
            data_dir=root,  # Owner-supplied XMLs reside in repo root; preserved in place
            display_name='1. FC Köln vs FC Bayern München',
            match_date='2023-05-27',
            competition='Bundesliga 2022/2023 (MD 34)',
            validation_status='validated_v2_001b_r1',
            official_checksum_verified=False,
            pitch_dimensions_assumed_or_documented='provider_documented_105x68_m',
            capabilities={
                'ball_z_m': True,
                'ball_in_play': True,
                'attack_direction': 'unknown',
                'roster_membership': 'unknown',
                'past_only_velocity': True,
                'event_linkage': 'iso8601_time_aligned_20ms',
            },
        ),
    )


def _sha256_file(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _source_files_for_entry(entry: CatalogEntry) -> Tuple[Path, ...]:
    if entry.provider == 'metrica':
        return (
            entry.data_dir / 'Sample_Game_1_RawTrackingData_Home_Team.csv',
            entry.data_dir / 'Sample_Game_1_RawTrackingData_Away_Team.csv',
            entry.data_dir / 'Sample_Game_1_RawEventsData.csv',
        )
    if entry.provider == 'idsse':
        files = discover_idsse_files(entry.data_dir, match_id=entry.match_id)
        return (files.match_info, files.events, files.positions)
    raise ValueError(f'unsupported provider {entry.provider!r}')


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def compute_implementation_digest(repo_root: Optional[Path] = None) -> str:
    root = Path(repo_root) if repo_root is not None else Path(__file__).resolve().parents[2]
    records: List[Tuple[str, str]] = []
    for rel in CONVERSION_IDENTITY_FILES:
        p = root / rel
        if p.is_file():
            records.append((rel, _sha256_file(p)))
    payload = json.dumps({'version': VERSION, 'files': records}, sort_keys=True).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def _entry_config_digest(entry: CatalogEntry) -> str:
    payload = json.dumps(
        {
            'match_id': entry.match_id,
            'provider': entry.provider,
            'pitch_dimensions_assumed_or_documented': entry.pitch_dimensions_assumed_or_documented,
            'validation_status': entry.validation_status,
            'official_checksum_verified': entry.official_checksum_verified,
            'capabilities': dict(entry.capabilities),
        },
        sort_keys=True,
    ).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def _source_stats(files: Tuple[Path, ...]) -> Tuple[Tuple[str, int, int], ...]:
    stats: List[Tuple[str, int, int]] = []
    for p in files:
        st = p.stat()
        stats.append((p.name, int(st.st_size), int(st.st_mtime_ns)))
    return tuple(stats)


def compute_source_fingerprint(entry: CatalogEntry) -> Tuple[Tuple[str, str], ...]:
    files = _source_files_for_entry(entry)
    missing = [p.name for p in files if not p.is_file()]
    if missing:
        raise FileNotFoundError(f'missing source files for {entry.match_id}: {missing}')
    return tuple((p.name, _sha256_file(p)) for p in files)


def _cache_key(
    entry: CatalogEntry,
    raw_hashes: Tuple[Tuple[str, str], ...],
    *,
    impl_digest: Optional[str] = None,
    config_digest: Optional[str] = None,
) -> str:
    eff_impl = impl_digest if impl_digest is not None else compute_implementation_digest()
    eff_cfg = config_digest if config_digest is not None else _entry_config_digest(entry)
    payload = json.dumps(
        {
            'match_id': entry.match_id,
            'provider': entry.provider,
            'version': VERSION,
            'raw_hashes': raw_hashes,
            'impl_digest': eff_impl,
            'config_digest': eff_cfg,
        },
        sort_keys=True,
    ).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()[:24]


def _save_match_cache(
    cache_dir: Path,
    key: str,
    match: Match,
    *,
    impl_digest: str,
    config_digest: str,
) -> None:
    """Writes provenance-keyed npz (allow_pickle=False) + json atomically."""
    target = cache_dir / f'{match.match_id}_{key}'
    target.mkdir(parents=True, exist_ok=True)
    npz_final = target / 'arrays.npz'
    meta_final = target / 'meta.json'
    if npz_final.exists() and meta_final.exists():
        return

    tmp_suffix = uuid.uuid4().hex[:8]
    npz_tmp = target / f'arrays.{tmp_suffix}.tmp.npz'
    meta_tmp = target / f'meta.{tmp_suffix}.tmp.json'

    arrays: Dict[str, np.ndarray] = {
        'keys': np.array(match.keys, dtype=np.int64),
        'timestamps': match.timestamps,
        'source_timestamps': match.source_timestamps,
        'xy': match.xy,
        'valid': match.valid,
        'row_present': match.row_present,
        'ball_conflict': match.ball_conflict,
        'on_pitch': match.on_pitch,
        'velocity': match.velocity,
        'velocity_valid': match.velocity_valid,
    }
    if match.ball_z_m is not None and match.ball_z_valid is not None:
        arrays['ball_z_m'] = match.ball_z_m
        arrays['ball_z_valid'] = match.ball_z_valid
    if match.ball_in_play is not None:
        arrays['ball_in_play'] = match.ball_in_play

    def _anchor_dict(a: Anchor) -> Dict[str, Any]:
        return {
            'status': a.status,
            'period': a.period,
            'source_frame_id': a.source_frame_id,
            'source_timestamp_s': a.source_timestamp_s,
            'index': a.index,
            'time_delta_s': a.time_delta_s,
            'tolerance_s': a.tolerance_s,
        }

    def _json_safe(v: Any) -> Any:
        if isinstance(v, Mapping):
            return {str(k): _json_safe(val) for k, val in v.items()}
        if isinstance(v, (tuple, list)):
            return [_json_safe(x) for x in v]
        return v

    meta = {
        'cache_key': key,
        'snapshot_id': key,
        'version': match.version,
        'provider': match.provider,
        'match_id': match.match_id,
        'impl_digest': impl_digest,
        'config_digest': config_digest,
        'created_at_utc': _utc_now_iso(),
        'pitch_length_m': match.pitch_length_m,
        'pitch_width_m': match.pitch_width_m,
        'players': [
            {
                'player_id': p.player_id,
                'team_id': p.team_id,
                'source_label': p.source_label,
                'jersey_number': p.jersey_number,
            }
            for p in match.players
        ],
        'directions': [[p, t, d] for (p, t), d in match.directions.items()],
        'provenance': _json_safe(match.provenance),
        'events': [
            {
                'event_id': e.event_id,
                'raw': [[k, v] for k, v in e.raw],
                'start': _anchor_dict(e.start),
                'end': _anchor_dict(e.end),
                'semantic_status': e.semantic_status,
                'semantic_reasons': list(e.semantic_reasons),
            }
            for e in match.events
        ],
    }

    with npz_tmp.open('wb') as f:
        np.savez(f, **arrays)
    meta_tmp.write_text(json.dumps(meta, allow_nan=False), encoding='utf-8')
    os.replace(npz_tmp, npz_final)
    os.replace(meta_tmp, meta_final)


def _load_match_cache(
    cache_dir: Path,
    match_id: str,
    key: str,
    *,
    expected_impl_digest: Optional[str] = None,
    expected_config_digest: Optional[str] = None,
    expected_raw_hashes: Optional[Tuple[Tuple[str, str], ...]] = None,
) -> Optional[Match]:
    target = cache_dir / f'{match_id}_{key}'
    npz_path = target / 'arrays.npz'
    meta_path = target / 'meta.json'
    if not npz_path.is_file() and not meta_path.is_file():
        return None
    if not (npz_path.is_file() and meta_path.is_file()):
        raise ValueError(f'incomplete cache entry for {match_id}_{key}')
    try:
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
    except Exception as exc:
        raise ValueError(f'corrupted cache metadata JSON: {exc}') from exc
    if not isinstance(meta, dict):
        raise ValueError('cache metadata root must be JSON object')
    if (
        meta.get('cache_key') != key
        or meta.get('snapshot_id') != key
        or meta.get('version') != VERSION
        or meta.get('match_id') != match_id
    ):
        raise ValueError('cache identity or contract version mismatch')
    if expected_impl_digest is not None and meta.get('impl_digest') != expected_impl_digest:
        raise ValueError('cache implementation digest mismatch')
    if expected_config_digest is not None and meta.get('config_digest') != expected_config_digest:
        raise ValueError('cache config digest mismatch')

    try:
        with np.load(npz_path, allow_pickle=False) as data:
            req_arrays = (
                'keys', 'timestamps', 'source_timestamps', 'xy', 'valid',
                'row_present', 'ball_conflict', 'on_pitch', 'velocity', 'velocity_valid',
            )
            for ak in req_arrays:
                if ak not in data:
                    raise ValueError(f'missing cache array {ak!r}')
            keys_arr = data['keys']
            if keys_arr.ndim != 2 or keys_arr.shape[1] != 2:
                raise ValueError('invalid cache keys array shape')
            keys = tuple((int(r[0]), int(r[1])) for r in keys_arr)
            players = tuple(
                Player(p['player_id'], p['team_id'], p['source_label'], p['jersey_number'])
                for p in meta['players']
            )
            events = tuple(
                Event(
                    e['event_id'],
                    tuple((r[0], r[1]) for r in e['raw']),
                    Anchor(**e['start']),
                    Anchor(**e['end']),
                    e['semantic_status'],
                    tuple(e['semantic_reasons']),
                )
                for e in meta['events']
            )
            directions = {(int(p), str(t)): str(d) for p, t, d in meta['directions']}
            prov = dict(meta['provenance'])
            prov['raw_sha256'] = tuple(tuple(x) for x in prov['raw_sha256'])
            if expected_raw_hashes is not None and prov['raw_sha256'] != expected_raw_hashes:
                raise ValueError('cache raw_sha256 provenance mismatch')
            prov['units'] = tuple(prov['units'])
            prov['direction_sources'] = tuple(tuple(x) for x in prov['direction_sources'])
            if 'excluded_non_player_teams' in prov:
                prov['excluded_non_player_teams'] = tuple(prov['excluded_non_player_teams'])
            return Match(
                provider=meta['provider'],
                match_id=meta['match_id'],
                pitch_length_m=float(meta['pitch_length_m']),
                pitch_width_m=float(meta['pitch_width_m']),
                keys=keys,
                timestamps=data['timestamps'],
                source_timestamps=data['source_timestamps'],
                players=players,
                xy=data['xy'],
                valid=data['valid'],
                row_present=data['row_present'],
                ball_conflict=data['ball_conflict'],
                on_pitch=data['on_pitch'],
                velocity=data['velocity'],
                velocity_valid=data['velocity_valid'],
                events=events,
                directions=directions,
                provenance=prov,
                version=meta['version'],
                ball_z_m=data['ball_z_m'] if 'ball_z_m' in data else None,
                ball_z_valid=data['ball_z_valid'] if 'ball_z_valid' in data else None,
                ball_in_play=data['ball_in_play'] if 'ball_in_play' in data else None,
            )
    except Exception as exc:
        raise ValueError(f'corrupted or invalid cache contents: {exc}') from exc


@dataclass(frozen=True)
class LoadedSnapshot:
    """A request-owned immutable association; does not retain historical snapshots."""
    match: Match
    metadata_json: str

    @property
    def snapshot_id(self) -> str:
        return self.info()['snapshot_id']

    def info(self) -> Dict[str, Any]:
        return json.loads(self.metadata_json)


class SnapshotConflict(ValueError):
    pass


@dataclass
class _SlotState:
    entry: CatalogEntry
    status: AvailabilityState = 'not_loaded'
    error_message: Optional[str] = None
    source_sha256: Optional[Tuple[Tuple[str, str], ...]] = None
    snapshot_id: Optional[str] = None
    impl_digest: Optional[str] = None
    config_digest: Optional[str] = None
    loaded_at_utc: Optional[str] = None
    verified_at_utc: Optional[str] = None
    cache_hit: Optional[bool] = None
    last_load_ms: Optional[float] = None
    cache_corruption_rebuilt: int = 0
    cond: threading.Condition = None  # initialized in __post_init__

    def __post_init__(self) -> None:
        self.cond = threading.Condition()


class MatchStore:
    """Thread-safe, single-flight, bounded-resident immutable match snapshot store."""

    def __init__(
        self,
        entries: Optional[Tuple[CatalogEntry, ...]] = None,
        *,
        max_resident: int = 2,
        cache_dir: Optional[Path] = DEFAULT_RUNTIME_CACHE_DIR,
        load_timeout_s: float = 240.0,
        loader_override: Optional[Callable[[CatalogEntry], Match]] = None,
        impl_digest: Optional[str] = None,
        allow_cache_rebuild: bool = True,
    ):
        if max_resident < 1:
            raise ValueError('max_resident must be >= 1')
        self.max_resident = int(max_resident)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.load_timeout_s = float(load_timeout_s)
        self._loader_override = loader_override
        self.impl_digest = impl_digest if impl_digest is not None else compute_implementation_digest()
        self.allow_cache_rebuild = bool(allow_cache_rebuild)
        self._meta_lock = threading.Lock()
        self._resident: OrderedDict[str, Match] = OrderedDict()
        self._slots: Dict[str, _SlotState] = {}
        for e in (entries if entries is not None else default_catalog()):
            if e.match_id in self._slots:
                raise ValueError(f'duplicate catalog match_id {e.match_id!r}')
            self._slots[e.match_id] = _SlotState(entry=e)

    def _slot_snapshot_dict(self, slot: _SlotState) -> Dict[str, Any]:
        return {
            'snapshot_id': slot.snapshot_id,
            'impl_digest': slot.impl_digest or self.impl_digest,
            'config_digest': slot.config_digest or _entry_config_digest(slot.entry),
            'loaded_at_utc': slot.loaded_at_utc,
            'verified_at_utc': slot.verified_at_utc,
            'source_check_policy': SOURCE_CHECK_POLICY,
            'source_sha256': [list(x) for x in slot.source_sha256] if slot.source_sha256 else None,
        }

    def snapshot_info(self, match_id: str) -> Dict[str, Any]:
        if match_id not in self._slots:
            raise KeyError(match_id)
        with self._meta_lock:
            return self._slot_snapshot_dict(self._slots[match_id])

    def list_catalog(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        with self._meta_lock:
            for mid, slot in self._slots.items():
                e = slot.entry
                out.append({
                    'match_id': e.match_id,
                    'provider': e.provider,
                    'display_name': e.display_name,
                    'match_date': e.match_date,
                    'competition': e.competition,
                    'availability': slot.status,
                    'error': slot.error_message,
                    'validation_status': e.validation_status,
                    'official_checksum_verified': e.official_checksum_verified,
                    'pitch_provenance': e.pitch_dimensions_assumed_or_documented,
                    'capabilities': dict(e.capabilities),
                    'contract_version': VERSION,
                    **self._slot_snapshot_dict(slot),
                })
        return out

    def health_snapshot(self) -> Dict[str, Any]:
        with self._meta_lock:
            return {
                'catalog_count': len(self._slots),
                'max_resident': self.max_resident,
                'resident_matches': list(self._resident.keys()),
                'states': {mid: slot.status for mid, slot in self._slots.items()},
                'source_check_policy': SOURCE_CHECK_POLICY,
                'impl_digest': self.impl_digest,
                'resident_snapshots': {
                    mid: self._slots[mid].snapshot_id
                    for mid in self._resident.keys()
                    if mid in self._slots
                },
            }

    def has_match(self, match_id: str) -> bool:
        return match_id in self._slots

    def get_entry(self, match_id: str) -> CatalogEntry:
        if match_id not in self._slots:
            raise KeyError(match_id)
        return self._slots[match_id].entry

    def _load_from_provider(self, entry: CatalogEntry) -> Match:
        if self._loader_override is not None:
            return self._loader_override(entry)
        if entry.provider == 'metrica':
            return load_metrica_match(entry.data_dir, match_id=entry.match_id)
        if entry.provider == 'idsse':
            return load_idsse_match(entry.data_dir, match_id=entry.match_id)
        raise ValueError(f'unsupported provider {entry.provider!r}')

    def capture(self, match_id: str, expected_snapshot_id: Optional[str] = None) -> LoadedSnapshot:
        if match_id not in self._slots:
            raise KeyError(match_id)
        # Reload takes this same per-match condition through publication. Another
        # match may evict residency, but cannot alter this slot's metadata here.
        with self._slots[match_id].cond:
            with self._meta_lock:
                current = self._slots[match_id].snapshot_id
            if expected_snapshot_id is not None and expected_snapshot_id != current:
                raise SnapshotConflict('Snapshot expired; reload metadata before navigating.')
            match = self.get_match(match_id)
            with self._meta_lock:
                info = self._slot_snapshot_dict(self._slots[match_id])
            if expected_snapshot_id is not None and expected_snapshot_id != info['snapshot_id']:
                raise SnapshotConflict('Snapshot expired; reload metadata before navigating.')
            return LoadedSnapshot(match, json.dumps(info, allow_nan=False))

    def reload_match(self, match_id: str) -> Match:
        """Explicitly drops resident snapshot and re-verifies source files on disk."""
        if match_id not in self._slots:
            raise KeyError(match_id)
        slot = self._slots[match_id]
        with slot.cond:
            with self._meta_lock:
                self._resident.pop(match_id, None)
                slot.status = 'not_loaded'
                slot.snapshot_id = None
                slot.loaded_at_utc = None
                slot.verified_at_utc = None
                slot.source_sha256 = None
                slot.cache_hit = None
                slot.error_message = None
            slot.cond.notify_all()
        return self.get_match(match_id)

    def get_match(self, match_id: str) -> Match:
        if match_id not in self._slots:
            raise KeyError(match_id)
        slot = self._slots[match_id]

        # Fast path when immutable snapshot is already resident (zero per-frame disk hashing)
        with self._meta_lock:
            if match_id in self._resident:
                self._resident.move_to_end(match_id)
                return self._resident[match_id]

        # Single-flight coordinated load & verification per match_id
        with slot.cond:
            is_leader = False
            deadline = time.monotonic() + self.load_timeout_s
            while True:
                with self._meta_lock:
                    if match_id in self._resident:
                        self._resident.move_to_end(match_id)
                        return self._resident[match_id]
                    if slot.status != 'loading':
                        slot.status = 'loading'
                        slot.error_message = None
                        is_leader = True
                        break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f'timed out waiting for {match_id} load')
                slot.cond.wait(timeout=min(remaining, 0.25))

            if is_leader:
                t0 = time.perf_counter()
                cfg_digest = _entry_config_digest(slot.entry)
                try:
                    cache_hit = False
                    if self._loader_override is not None:
                        loaded = self._loader_override(slot.entry)
                        raw_hashes = tuple(
                            tuple(x) for x in loaded.provenance.get('raw_sha256', ())
                        )
                        snap_id = _cache_key(
                            slot.entry,
                            raw_hashes,
                            impl_digest=self.impl_digest,
                            config_digest=cfg_digest,
                        )
                    else:
                        files = _source_files_for_entry(slot.entry)
                        st_before = _source_stats(files)
                        raw_hashes = compute_source_fingerprint(slot.entry)
                        snap_id = _cache_key(
                            slot.entry,
                            raw_hashes,
                            impl_digest=self.impl_digest,
                            config_digest=cfg_digest,
                        )
                        loaded = None
                        if self.cache_dir is not None:
                            try:
                                loaded = _load_match_cache(
                                    self.cache_dir,
                                    match_id,
                                    snap_id,
                                    expected_impl_digest=self.impl_digest,
                                    expected_config_digest=cfg_digest,
                                    expected_raw_hashes=raw_hashes,
                                )
                                cache_hit = loaded is not None
                            except ValueError:
                                if not self.allow_cache_rebuild:
                                    raise
                                slot.cache_corruption_rebuilt += 1
                                target_dir = self.cache_dir / f'{match_id}_{snap_id}'
                                for corrupt_name in ('arrays.npz', 'meta.json'):
                                    cp = target_dir / corrupt_name
                                    if cp.exists() and not cp.is_symlink():
                                        cp.unlink()
                                loaded = None
                        if loaded is None:
                            loaded = self._load_from_provider(slot.entry)
                            st_after = _source_stats(files)
                            if st_before != st_after:
                                raise RuntimeError(f'source files for {match_id} changed during load')
                            loaded_raw = tuple(tuple(x) for x in loaded.provenance.get('raw_sha256', ()))
                            if loaded_raw and loaded_raw != raw_hashes:
                                raise RuntimeError(f'source hash mismatch during load for {match_id}')
                            if self.cache_dir is not None:
                                _save_match_cache(
                                    self.cache_dir,
                                    snap_id,
                                    loaded,
                                    impl_digest=self.impl_digest,
                                    config_digest=cfg_digest,
                                )
                        else:
                            st_after = _source_stats(files)
                            if st_before != st_after:
                                raise RuntimeError(f'source files for {match_id} changed during cache verification')
                    verified_iso = _utc_now_iso()
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    with self._meta_lock:
                        while len(self._resident) >= self.max_resident:
                            evict_id, _ = self._resident.popitem(last=False)
                            if evict_id in self._slots and evict_id != match_id:
                                self._slots[evict_id].status = 'not_loaded'
                        self._resident[match_id] = loaded
                        slot.status = 'ready'
                        slot.source_sha256 = raw_hashes
                        slot.snapshot_id = snap_id
                        slot.impl_digest = self.impl_digest
                        slot.config_digest = cfg_digest
                        slot.loaded_at_utc = verified_iso
                        slot.verified_at_utc = verified_iso
                        slot.cache_hit = cache_hit
                        slot.last_load_ms = round(elapsed_ms, 3)
                        slot.error_message = None
                    slot.cond.notify_all()
                    return loaded
                except Exception as exc:
                    with self._meta_lock:
                        slot.status = 'error'
                        slot.error_message = f'{type(exc).__name__}: {exc}'
                    slot.cond.notify_all()
                    raise
