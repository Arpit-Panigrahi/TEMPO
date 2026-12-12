# TEMPO R10 / Batch 04-III Stage 1 Delivery — Synthetic NPZ Bounded-Window Bridge (`npz_bridge_040.py`)

**Scope & Status:** Additive synthetic-only bounded-window bridge under exclusive paths in `v3/rton/empirical/eligibility/` ONLY.  
**Zero edits** to earlier R08/R09 modules, frozen RTON core/V1/V2, previous evidence/tests, manifests, registries, real tracking caches, or shared `__init__.py` files.  
**Real data remains unconditionally `BLOCKED_EVALUATION`.**

---

## 1. Exclusive New Deliverables

| Artifact | Purpose |
| :--- | :--- |
| [`npz_bridge_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_040.py) | Narrow trusted adapter, versioned `NpzBoundedWindowReader`, and public R10-C bridge emitting `rton.empirical.prefix.v1` |
| [`test_npz_bridge_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/test_npz_bridge_040.py) | Focused synthetic bridge verification suite (8 test suites covering parity, positive/negative controls, isolation, caps, ZIP64, and `build_worlds`) |
| [`DELIVERY_NPZ_BRIDGE_040.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/DELIVERY_NPZ_BRIDGE_040.md) | Stage-1 bridge delivery report, R10-C callable signatures, I/O limitations, blockers, and integrity hashes |
| [`integrity_manifest.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/integrity_manifest.json) | `git HEAD`, pre/post dependency SHA-256 hashes, owned deliverable SHA-256 hashes, and test summaries |
| [`pytest_bridge_040.txt`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_bridge_040.txt) / [`.exit`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_bridge_040.exit) | Raw pytest output and exit code (`0`, 8 passed) for `test_npz_bridge_040.py` |
| [`pytest_prior_regressions.txt`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_prior_regressions.txt) / [`.exit`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_prior_regressions.exit) | Raw pytest output and exit code (`0`, 69 passed) for targeted R08-B/R09-storage/R09-A/R09-D regressions |
| [`sample_npz_prefix_handoff.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/sample_npz_prefix_handoff.json) | Sample NPZ-derived `rton.empirical.prefix.v1` conditional 11v11 handoff |
| [`sample_npz_world_bundle.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/sample_npz_world_bundle.json) | Sample `provenance_039.validate_prefix_for_admission` (`PREFIX_READY`) + `trajectories_039.build_worlds` (`PROPOSALS_READY`, 9 worlds) output |

---

## 2. Public Callable Signatures for R10-C Composition

Module: `v3.rton.empirical.eligibility.npz_bridge_040`

1. **Primary R10-C Entrypoint (`build_npz_prefix_handoff`):**
   ```python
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
       ...
   ```
   Returns `{"bridge_schema_version": str, "window_slice": BoundedWindowSlice | None, "ledger_record": dict | None, "prefix_handoff": MappingProxyType (rton.empirical.prefix.v1), "storage_io_stats": MappingProxyType | None}`.

2. **Bounded Slice Reader (`read_npz_prefix_window` and `NpzBoundedWindowReader`):**
   ```python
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
       ...
   ```
   - `TrustedSyntheticNpzAdapter(SyntheticIndexedFixtureBackend)` and `NpzBoundedWindowReader(BoundedWindowReader)` address `BoundedWindowReader.__init__`'s `isinstance` restriction using exact class-identity checks (`type(backend) is SyntheticNpzIndexedBackend` / `BlockedRealDataAdapter`), rejecting duck-typed objects, subclasses, and shadowed instance methods without monkeypatching or loosening any R08-B/R09 safety checks.
   - `NpzBoundedWindowReader` also exposes `read_posthoc_horizon_window(..., online_decision_sealed=True)` and `load_full_match(...)` (always fails closed with `FullMatchLoadingForbiddenError`).

---

## 3. Logical vs Physical OS I/O, Skipped Full CRC/Hash, & Epistemic Boundaries

1. **Logical vs Physical OS I/O:** `StorageIOStats` (`index_bytes_read`, `metadata_bytes_read`, `header_bytes_read`, `row_bytes_read`, `total_logical_bytes_read`) accounts exact user-space `seek`/`read` byte requests issued by `TrackedArchiveReader`. OS kernel page cache, filesystem metadata, disk read-ahead, and `mmap` allocation granularity (`4 KiB` pages / `64 KiB` Windows allocation granularity) operate outside user-space logical counters (`OS_PAGING_CLARIFICATION`).
2. **No Full CRC32 or Whole-Archive SHA-256 (`crc_verified=False`, `whole_archive_hashed=False`):** Computing ZIP CRC32 or whole-archive SHA-256 requires `O(archive_size)` I/O and is omitted during bounded reads. Consequently, bounded reads assert **no** standalone archive integrity claim and rely on trusted synthetic index provenance (`archive_provenance.trusted_archive_sha256` and `O(1)` `archive_size_bytes == stat().st_size`).
3. **JSON vs NPZ Parity & No False Equal Hashes:** When representing identical grid coordinates (`test_json_vs_npz_semantic_parity_and_no_false_equal_hashes`), JSON and NPZ handoffs match identically on `frames`, `roster`, `holder_id`, `cohort`, `eligibility`, `reason_codes`, and `context`, while differing honestly on transport provenance (`read_backend`, `raw_sha256`, `match_fingerprint_sha256`, `io_bounds`, `storage_io_stats`) so canonical SHA-256 digests are never falsely equal.
4. **Finite Toy Model Scope Only:** `trajectories_039.build_worlds` was executed safely on an NPZ-derived synthetic conditional 11v11 handoff (`PROPOSALS_READY`, 9 worlds: nominal + 8 opponent-only shifts, fixed shared focal paths, `proposal_origin="prefix_measurement_derived"`, `inferred_from_measurements=True`). No real engine evaluation, no real approval, and no football realism, causal, novelty, or coverage claims are made.

---

## 4. Remaining Real-Data Blockers (`BLOCKED_EVALUATION`)

1. **Synthetic Sidecar Only:** Real V2 `arrays.npz` + `meta.json` caches (`v2/runtime/cache/**`, `data/idsse/**`, `data/metrica/**`) remain unconditionally `BLOCKED_EVALUATION`.
2. **Event Leakage in `meta.json`:** `v2/data/catalog.py:261-276` embeds `Match.events` inside `meta.json`; online reading is prohibited.
3. **Pending Owner-Approved Sidecar Policy & Real Access Gate:** Any future real adapter remains blocked until an explicit owner-approved offline event-free index/provenance policy, source-rights/roster/holder sign-off, and real access authorization gate are established.

---

## 5. Verification Summary & Integrity Hashes

- **Bridge Tests:** `PYTHONDONTWRITEBYTECODE=1; python -B -m pytest v3/rton/empirical/eligibility/test_npz_bridge_040.py -v -p no:cacheprovider --basetemp=v3/rton/empirical/eligibility/_tmp_npz_bridge_040` -> **8 passed, 0 failed in 1.73s**, exit code `0`.
- **Targeted Prior Regressions:** `PYTHONDONTWRITEBYTECODE=1; python -B -m pytest v3/rton/empirical/eligibility/test_eligibility.py v3/rton/empirical/storage/test_storage.py v3/rton/empirical/scenarios/test_trajectories_039.py v3/rton/empirical/acceptance/test_provenance_039.py -v -p no:cacheprovider --basetemp=v3/rton/empirical/eligibility/_tmp_prior_reg` -> **69 passed, 0 failed in 4.08s**, exit code `0` (19 eligibility + 23 storage + 17 trajectories_039 + 10 provenance_039).
- **`git HEAD` unchanged pre/post:** `45337adf42b6a40a453b9628059c8e3caf78fc55`.
- **Dependency Drift:** `0` across all 20 pre/post-hashed dependencies (recorded in [`integrity_manifest.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/eligibility/npz_bridge_evidence_040/integrity_manifest.json)).
- **New Deliverable SHA-256 Hashes:**
  - `v3/rton/empirical/eligibility/npz_bridge_040.py`: `592cdbfb2b69d7d0df38585aaffc9f62492a198b589ae0bdd6f5b2c9e0a2e76d`
  - `v3/rton/empirical/eligibility/test_npz_bridge_040.py`: `95f22aaaa9b2392b5b261370905a1d18aecf5d3183ad8f4ab1524dd505cc03a1`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/integrity_manifest.json`: `5a73ffb38d3d431c48f0627af67677daba13c19fcbd5ec9f40fbea68510c9960`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_bridge_040.txt`: `23817da2a869728ec21b8b17b2ccbc5321e5b23d8497b28647806e4178aa26d0`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_bridge_040.exit`: `5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_prior_regressions.txt`: `9c8a15ef0c63420966793667a8f852c20c42b0791b94bb61c4d0942e458f4e8f`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/pytest_prior_regressions.exit`: `5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/sample_npz_prefix_handoff.json`: `e95d918c27e488b2d246eca2a198aa9d7aca88e2e7bb5c3f24788aade36bf0ae`
  - `v3/rton/empirical/eligibility/npz_bridge_evidence_040/sample_npz_world_bundle.json`: `7fdcd9f12d8b7a35032832a12299784b5da784239581b7cbf204b25d807d8441`
