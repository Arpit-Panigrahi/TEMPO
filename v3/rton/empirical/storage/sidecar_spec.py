"""Offline sidecar specification and R08-B integration contract for bounded storage.

No real tracking archives or caches are read or enabled by this module.
"""

from __future__ import annotations

from typing import Any, Dict

SIDECAR_SPEC_VERSION = "rton.empirical.storage.sidecar_spec.v1"

OFFLINE_SIDECAR_SPEC: Dict[str, Any] = {
    "schema_version": SIDECAR_SPEC_VERSION,
    "status": "PROPOSED_SPEC_ONLY_REAL_DATA_BLOCKED",
    "findings_from_v2_catalog_and_numpy_savez": {
        "v2_catalog_citation": "v2/data/catalog.py:203-279, 281-378",
        "savez_behavior": (
            "np.savez(file, **arrays) writes ZIP_STORED (compress_type=0) members with "
            "force_zip64=True. On a seekable file handle, Python zipfile backpatches "
            "flag_bits=0x0000 and writes a 20-byte ZIP64 extra field (0x0001) into each "
            "Local File Header while setting 32-bit LFH size fields to 0xFFFFFFFF."
        ),
        "np_load_materialization_gap": (
            "np.load(npz_path, mmap_mode='r', allow_pickle=False) returns NpzFile, whose "
            "__getitem__ reads through ZipExtFile and materializes whole arrays in RAM."
        ),
        "why_direct_real_npz_remains_blocked": [
            "BLOCKED_REAL_DATA_EXECUTION_NOT_AUTHORIZED: No owner approval for real match reads.",
            "BLOCKED_META_JSON_EMBEDS_EVENTS: v2/data/catalog.py:261-276 embeds all Match.events in meta.json.",
            "BLOCKED_MISSING_EVENT_FREE_INDEX: arrays.npz lacks an event-free (period, source_frame_id, t_s, row_index) index.",
            "BLOCKED_PROVENANCE_UNVERIFIED_FOR_BOUNDED_READ: Without a trusted offline index/header provenance digest, "
            "a raw .npz archive cannot cryptographically verify whole-archive identity in O(window) bytes without a full-file scan.",
        ],
    },
    "logical_io_vs_os_paging": {
        "logical_io": (
            "TrackedArchiveReader measures exact user-space seek+read byte counts separated into "
            "index_bytes_read, metadata_bytes_read, header_bytes_read, and row_bytes_read."
        ),
        "os_paging_and_metadata": (
            "OS page cache, disk read-ahead, filesystem metadata, and mmap allocation granularity "
            "(4 KiB pages; 64 KiB Windows allocation granularity) may fetch surrounding bytes into kernel "
            "memory outside user-space logical counters."
        ),
        "no_crc_or_full_scan_rule": (
            "Bounded reads must NOT run ZIP member CRC32 verification or whole-file SHA-256 hashing "
            "because both require O(archive_size) byte scans."
        ),
    },
    "minimal_offline_sidecar_options": {
        "option_1_event_free_npz_index_sidecar": {
            "description": (
                "An offline-verified, owner-approved build writes a small event-free "
                "<match_id>.npz_index.json alongside the existing ZIP_STORED arrays.npz, "
                "NEVER reading meta.json at online eligibility time."
            ),
            "required_index_fields": [
                "schema_version == 'rton.synthetic_npz_indexed_fixture.v1' (or owner-approved real version)",
                "provenance: {match_id, provider, contract_version='v2-001b.1', raw_sha256, impl_digest, config_digest, archive_sha256, archive_size_bytes}",
                "roster: event-free player descriptor list matching Match.players column order",
                "frames_index: sorted [{period, source_frame_id, t_s (canonical n/d), storage_row_index}] with zero events",
                "optional archive_member_headers_digest for bounded header consistency",
            ],
            "float_to_rational_policy": (
                "V2 tracking arrays store float64 coordinates; index t_s is exact canonical rational, "
                "and float64 coordinates convert via shortest round-trip decimal string -> Fraction "
                "(documented limitation per scenarios/SPECIFICATION.md:19)."
            ),
        },
        "option_2_uncompressed_npy_columnar_sidecar": {
            "description": (
                "Alternative if direct ZIP_STORED reading is disallowed by policy: extract arrays once "
                "offline into individual uncompressed .npy files per array (memmap-sliceable via "
                "np.load(..., mmap_mode='r', allow_pickle=False)) paired with the same event-free "
                "period/frame index and provenance digests."
            ),
            "tradeoff": (
                "Eliminates ZIP container parsing and 64 KiB Windows mmap alignment coupling across members, "
                "at the cost of one-time offline sidecar storage duplication."
            ),
        },
    },
}

B_INTEGRATION_CONTRACT: Dict[str, Any] = {
    "target_module": "v3/rton/empirical/eligibility/reader.py",
    "current_constraint": (
        "BoundedWindowReader.__init__ (lines 438-447) accepts only "
        "Union[SyntheticIndexedFixtureBackend, BlockedRealDataAdapter] via isinstance."
    ),
    "required_minimal_changes_in_b_when_unfrozen": [
        "Define or accept a structural BoundedWindowBackendProtocol requiring read_indexed_window(...) and load_full_match(...), or explicitly allow SyntheticNpzIndexedBackend alongside SyntheticIndexedFixtureBackend.",
        "Preserve BlockedRealDataAdapter fail-closed guard for all non-synthetic sources until BL-1..BL-5 and offline sidecar provenance policy are owner-approved.",
        "SyntheticNpzIndexedBackend.read_indexed_window(...) already returns v3.rton.empirical.eligibility.backend.IndexReadResult so BoundedWindowReader._parse_frame and ledger.evaluate_prefix_window_eligibility work without payload translation.",
    ],
}
