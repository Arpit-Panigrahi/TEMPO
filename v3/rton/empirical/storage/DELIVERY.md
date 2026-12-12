# R09 / Batch 04-II Delivery — Synthetic Bounded `ZIP_STORED` `.npz` Storage (`v3/rton/empirical/storage/`)

**Scope & Status:** Additive synthetic-only storage investigation and bounded reader under `v3/rton/empirical/storage/**` ONLY.  
**No real tracking caches (`v2/runtime/cache/**`), raw XML/CSV files, frozen RTON core, V1/V2 modules, or R08-B/C/D files were modified or read (other than V2 metadata code `v2/data/catalog.py`, `v2/contracts/tracking.py`, `v2/contracts/invariants.py`).**

---

## 1. Investigation Findings: Direct `np.savez` `ZIP_STORED` `.npy` Access

1. **Observed `np.savez` Layout (`numpy.lib._npyio_impl._savez`, NumPy 2.3.5; `v2/data/catalog.py:274-275`):**
   - `np.savez(f, **arrays)` writes `ZIP_STORED` (`method=0`) entries using `zipfile.ZipFile.open(fname, 'w', force_zip64=True)`.
   - On a seekable file handle (as in `catalog.py:274`), `zipfile` backpatches `flag_bits=0x0000` (no data descriptor), writes the CRC32, sets 32-bit Local File Header (LFH) sizes to `0xFFFFFFFF`, and appends a 20-byte ZIP64 Extended Information extra field (`0x0001`) to each LFH.
   - `np.load(npz_path, mmap_mode='r', allow_pickle=False)` returns an `NpzFile` whose `__getitem__` reads whole arrays through `ZipExtFile` into heap memory rather than mmap-slicing.
2. **Direct Bounded C-Order Slicing Is Safe for Validated Synthetic Archives, With Explicit Real-Data Limitations:**
   - By parsing EOCD (+ optional ZIP64 EOCD/Locator), the Central Directory, the target member's LFH (verifying central/local header consistency), and a bounded `.npy` header (`ast.literal_eval`, zero `pickle`), exact C-order row slices `[row_start, row_end)` can be read directly via `seek`/`read` (or `mmap_limited`) in `O(window_rows)` logical bytes.
   - **Logical I/O vs OS Paging Clarification:** `TrackedArchiveReader` tracks exact user-space logical bytes (`index_bytes_read`, `metadata_bytes_read`, `header_bytes_read`, `row_bytes_read`). OS kernel page cache, read-ahead, filesystem metadata, and `mmap` allocation granularity (`mmap.ALLOCATIONGRANULARITY`, 64 KiB on Windows) operate outside user-space logical counters.
   - **No CRC / Full-Member Scan:** Computing ZIP CRC32 or whole-archive SHA-256 requires `O(archive_size)` bytes and is intentionally omitted during bounded reads (`crc_verified=False`, `whole_archive_hashed=False`). Consequently, a raw `.npz` archive has **no** `O(window)` cryptographic identity proof without an external trusted index/provenance header; real unindexed archives remain **`BLOCKED`**.

---

## 2. Delivered Modules (`v3/rton/empirical/storage/`)

| Artifact | Purpose |
| :--- | :--- |
| [`__init__.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/__init__.py) | Public R09 storage API and spec exports |
| [`errors.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/errors.py) | Fail-closed error hierarchy (`BlockedStorageAccessError`, `ZipFormatError`, `NpyFormatError`, `StorageBudgetExceededError`, `StorageLeakageError`, `StorageIndexError`) |
| [`io_tracker.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/io_tracker.py) | `TrackedArchiveReader`, `ByteRange`, `StorageIOStats` separating `index`/`metadata`/`header`/`row` logical bytes, enforcing caps & forbidden regions |
| [`zip_stored.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/zip_stored.py) | Zero-`zipfile` bounded `ZIP_STORED` parser: EOCD + ZIP64 EOCD/Locator + `0x0001` extra fields, central/local header consistency, duplicate/traversal/encryption/data-descriptor/compression/overlap rejections |
| [`npy_slice.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/npy_slice.py) | Bounded `.npy` v1.0/v2.0/v3.0 header parser (header cap enforced before reading dict, strict primitive scalar allowlist, zero `pickle`/object/structured/Fortran/big-endian) and read-only C-order row slicing (`seek_read` and `mmap_limited`) |
| [`backend.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/backend.py) | `SyntheticNpzArchiveReader` and `SyntheticNpzIndexedBackend` (dual `(period, max_source_frame_id, max_timestamp_s)` cutoff, future-row isolation, R08-B `IndexReadResult` emission) |
| [`fixtures.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/fixtures.py) | Deterministic synthetic `.npz` + event-free `.npz_index.json` (`rton.synthetic_npz_indexed_fixture.v1`) builder |
| [`sidecar_spec.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/sidecar_spec.py) | Machine-readable `OFFLINE_SIDECAR_SPEC` (`rton.empirical.storage.sidecar_spec.v1`) and `B_INTEGRATION_CONTRACT` |
| [`test_storage.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/test_storage.py) | 23 synthetic-only tests covering parity, ZIP64, security/corruption rejections, forbidden-tool monkeypatches, future sentinels, caps, and 10,000-frame byte/memory bounds |
| [`integrity_manifest.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/storage/integrity_manifest.json) | `git HEAD`, pre/post dependency SHA-256 hashes, and owned file SHA-256 hashes |

---

## 3. Minimal Offline Sidecar Spec & Integration Needs for R08-B

- **Why Real `v2/runtime/cache/**/arrays.npz` + `meta.json` Remains Blocked:**
  1. `v2/data/catalog.py:261-276` embeds `Match.events` inside `meta.json` (event leakage risk if loaded online).
  2. `arrays.npz` lacks an event-free `(period, source_frame_id, t_s, storage_row_index)` index.
  3. Bounded reads cannot hash the full `.npz` or run CRC32; an owner-approved offline provenance digest/header is required.
- **Proposed Offline Sidecar Options (`sidecar_spec.py`):**
  - *Option 1 (Event-Free NPZ Index Sidecar):* Offline-verified `<match_id>.npz_index.json` paired with existing `ZIP_STORED` `arrays.npz` carrying `raw_sha256`, `impl_digest`, `config_digest`, `archive_sha256`, roster, and sorted event-free frame index (compact/columnar or period-chunked for 145k-frame scale).
  - *Option 2 (Uncompressed `.npy` Columnar Sidecar):* Extract arrays once offline into individual uncompressed `.npy` files openable via `np.load(..., mmap_mode='r', allow_pickle=False)` + event-free `period_index.json`.
- **R08-B Integration Needs (`v3/rton/empirical/eligibility/reader.py`, unedited here):**
  - `BoundedWindowReader.__init__` (`reader.py:438-447`) currently restricts backends via `isinstance` to `SyntheticIndexedFixtureBackend | BlockedRealDataAdapter`.
  - When R08-B is unfrozen, generalize `BoundedWindowReader.__init__` to accept a structural backend protocol (`read_indexed_window`, `load_full_match`) or explicitly register `SyntheticNpzIndexedBackend` for synthetic fixtures; `SyntheticNpzIndexedBackend.read_indexed_window` already returns `v3.rton.empirical.eligibility.backend.IndexReadResult` and passes `BoundedWindowReader._parse_frame` + `evaluate_prefix_window_eligibility` + `validate_prefix_handoff_payload`.

---

## 4. Verification Summary

- Command: `$env:PYTHONDONTWRITEBYTECODE="1"; python -B -m pytest v3/rton/empirical/storage/test_storage.py -v -p no:cacheprovider --basetemp=v3/rton/empirical/storage/_tmp_r09_final`
- Outcome: **23 passed, 0 failed in 4.06s**, exit code `0` (temporary `--basetemp` directory removed cleanly after run; zero `__pycache__` / `.pytest_cache` created; no coverage percentage claimed).
- `git HEAD` unchanged pre/post: `45337adf42b6a40a453b9628059c8e3caf78fc55`.
- All 17 pre-hashed dependency/frozen/spec files matched pre/post SHA-256 with zero drift.
