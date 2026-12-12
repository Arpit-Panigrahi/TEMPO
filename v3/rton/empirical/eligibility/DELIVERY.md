# R08-B Delivery — Bounded-Window Reader & Causal Eligibility Ledger (`v3/rton/empirical/eligibility/`)

**Scope & Status:** Narrowly scoped empirical infrastructure implementation and synthetic-only verification under `v3/rton/empirical/eligibility/**` ONLY.  
**No real tracking data accessed, no `.npz` members read, no new caches created, no actual anchor selection or pilot execution.**

---

## 1. Delivered Modules & Artifacts

| Artifact | Purpose |
| :--- | :--- |
| [`__init__.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/__init__.py) | Public R08-B API exports and version constants |
| [`rationals.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/rationals.py) | Exact reduced rational parsing/formatting (`n/d`), rejecting `bool`, `float`, NaN/Inf, underscores, whitespace, zero denominators |
| [`schemas.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/schemas.py) | Dependency-free strict manual schema validators for `rton.bounded_window.v1`, `rton.empirical_prep.eligibility.v1`, and `rton.empirical.prefix.v1` |
| [`backend.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/backend.py) | `SyntheticIndexedFixtureBackend`, `TrackedSeekReader` byte-range/forbidden-region enforcement, and `BlockedRealDataAdapter` |
| [`reader.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/reader.py) | `BoundedWindowReader` (`read_prefix_window`, separated `read_posthoc_horizon_window`), immutable `BoundedWindowSlice` dataclasses |
| [`ledger.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/ledger.py) | Causal roster/ball/kinematics eligibility (bridged read-only to `v3.rton.kinematics.quality`), exact holder evidence, `seed=3504` SHA-256 ranking, `rton.empirical.prefix.v1` handoff emitter |
| [`fixtures.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/fixtures.py) | Deterministic synthetic indexed fixture builder (`source_kind="synthetic_fixture"` inside owned directory only) |
| [`example_prefix_handoff.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/example_prefix_handoff.json) | Validated `rton.empirical.prefix.v1` synthetic handoff example (IDSSE-like `assumption_conditional_context_unknown`) |
| [`test_eligibility.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/test_eligibility.py) | Synthetic-only pytest verification suite (19 tests) |
| [`integrity_manifest.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/integrity_manifest.json) | Preflight/post-run `git HEAD`, frozen-file SHA-256 hashes, and owned-deliverable SHA-256 hashes |

---

## 2. Public API Summary

- **Reader (`reader.py`):**
  - `BoundedWindowReader(backend).read_prefix_window(...) -> BoundedWindowSlice`: enforces `caller_role == "online_eligibility"`, `horizon_window_s is None`, `include_events is False`, exact `Fraction` cutoff by `(period, prefix_cutoff_source_frame_id, prefix_cutoff_timestamp_s)`, same-period chronological ordering, `io_bounds` (`requested_ranges`, `read_ranges`, `bytes_read_window`, `whole_match_loaded=False`, `future_frames_exposed=False`, `events_exposed=False`), and immutable `MappingProxyType`/`tuple`/frozen dataclass outputs.
  - `BoundedWindowReader(backend).read_posthoc_horizon_window(..., online_decision_sealed=True)`: separated offline horizon read requiring `online_decision_sealed=True` and `include_events=False`.
  - `load_full_match(...)`: explicitly refused with `FullMatchLoadingForbiddenError`.
- **Eligibility & Shared Handoff (`ledger.py`):**
  - `evaluate_prefix_window_eligibility(window_slice, ..., context_decl=...)`: returns `{"ledger_record": ..., "prefix_handoff": MappingProxyType(...)}` conforming to `rton.empirical.prefix.v1` and `rton.empirical_prep.eligibility.v1`.
  - `rank_and_build_eligibility_ledger(...)`: deterministic outcome-blind `SHA256("3504|{match_id}|{period}|{source_frame_id}")` ranking per `(match_id, cohort_assignment)`, freezing `primary_top10` (`1..10`), `reserve_frozen` (`11..20`), `unselected_eligible` (`>20`), and `excluded` (reserves never silently replace timeouts).
  - `evaluate_posthoc_horizon_availability(...)`: offline-only horizon check (`0.4s`, `1.0s`, `2.0s`) preserving sealed `online_eligible`, `cohort_rank`, and `selection_role`.
  - `build_blocked_prefix_handoff(...)`: emits `eligibility="BLOCKED"`, `cohort="excluded_ineligible"` for blocked/unsupported backends.

---

## 3. Manual Schema Validation Subset vs Full JSON Schema Draft 2020-12

`jsonschema` is **not installed** in this Python environment, and package installation is prohibited. `schemas.py` implements a strict, zero-dependency manual Draft 2020-12 subset validator (`MANUAL_SCHEMA_SUBSET_DOC`):
- **Supported:** local `#/$defs/...` `$ref`, `type` (including type lists), `const`, `enum`, `required`, `additionalProperties` (`bool` or subschema), `properties`, `minLength`, ASCII `pattern`, `minimum`/`exclusiveMinimum`/`maximum`, `minItems`/`maxItems`/`prefixItems`/`items`, `allOf` with `if`/`then`.
- **Extra Python-level safety:** rejects `bool` for `int`/`number`, rejects `NaN`/`+/-Inf`, and enforces canonical reduced `"n/d"` strings in `rton.empirical.prefix.v1`.
- **Unsupported full Draft 2020-12 features:** remote/external `$ref` URIs, `$dynamicRef`/`$dynamicAnchor`, `unevaluatedProperties`/`unevaluatedItems`, `dependentSchemas`/`dependentRequired`, `anyOf`/`oneOf`/`not`, and JSON Schema `format` assertions.

---

## 4. Explicit Real-Access Blocker & Future Adapter Requirements (`V2_REAL_ACCESS_BLOCKER_SPEC`)

Read-only inspection of `v2/data/catalog.py:203-378` (with **zero** real `.npz` or raw XML/CSV opens) establishes why bounded real-data access is **explicitly BLOCKED**:
1. **Non-mmap-sliceable `arrays.npz`:** `v2/data/catalog.py:275` writes `arrays.npz` with `np.savez(f, **arrays)` (`ZIP_STORED`, `compress_type=0`). However, `np.load(..., mmap_mode='r', allow_pickle=False)` returns an `NpzFile` whose `__getitem__` calls `read_array(ZipExtFile)` and materializes whole in-memory `np.ndarray`s (`is memmap: False`), rather than mmap-slicing.
2. **Event leakage in `meta.json`:** `v2/data/catalog.py:261-276` embeds all `Match.events` inside `meta.json` (`1.23-1.92 MiB`), so reading `meta.json` in online eligibility would expose event payloads.
3. **Missing frame byte-offset index:** `arrays.npz` lacks a `(period, source_frame_id)` byte-offset index.

**Required before any future authorized real-data adapter:**
- Build and verify an offline, event-free **uncompressed `.npy` columnar slice sidecar** (openable via `np.load(..., mmap_mode='r')`) paired with a small event-free `period_index.json` carrying `raw_sha256`, `impl_digest`, `config_digest`, and `contract_version='v2-001b.1'` (or a verified `ZIP_STORED` local-header `.npy` offset reader with event-stripped provenance header), plus owner authorization for source rights, roster/holder policy, and real-match execution.

---

## 5. Verification Summary

- `git HEAD`: `45337adf42b6a40a453b9628059c8e3caf78fc55` (unchanged pre and post).
- All 20 pre-hashed frozen V3/V2/R07-spec/acceptance source files matched pre and post with zero drift.
- Zero `__pycache__` or `.pytest_cache` directories created (`PYTHONDONTWRITEBYTECODE=1`, `python -B`, `pytest -p no:cacheprovider`).
- `pytest` synthetic suite (`v3/rton/empirical/eligibility/test_eligibility.py`): **19 passed, 0 failed** (synthetic fixtures only; no real tracking files accessed, no coverage percentage claimed).
