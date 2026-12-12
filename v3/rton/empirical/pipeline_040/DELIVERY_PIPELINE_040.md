# TEMPO R10-C Delivery — End-to-End Synthetic Pipeline Composition (`v3/rton/empirical/pipeline_040/`)

**Scope & Status:** Exclusive additive composition under `v3/rton/empirical/pipeline_040/**` ONLY.  
**Zero edits** to any R08/R09/R10 files, frozen RTON-toy.1.1 core, V1/V2, shared `__init__.py` files, or caches.  
**Real-Data Status:** **Unconditionally `BLOCKED_EVALUATION`** (no real tracking reads or pilot execution).  
**Acceptance Status:** Working synthetic pipeline composition and honest delivery; **no independent final acceptance claimed** (awaits R10-D).

---

## 1. Exclusive Deliverables (`v3/rton/empirical/pipeline_040/`)

| File | Purpose |
| :--- | :--- |
| [`__init__.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/__init__.py) | Package exports for R10-C composition |
| [`translation_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/translation_040.py) | Versioned checked world-provenance translation (`rton.empirical.world_provenance_translation.040.v1`) |
| [`metrics_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/metrics_040.py) | Stage timing, `ResourceLimits`, pilot ceilings, Windows `K32GetProcessMemoryInfo` working-set + `tracemalloc` instrumentation |
| [`fixtures_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/fixtures_040.py) | Additive 11v11 synthetic NPZ fixture builders confined to `pipeline_040` |
| [`pipeline_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/pipeline_040.py) | Actual 5-layer + frozen dual-evaluator composition (`run_anchor_horizon`, `run_synthetic_pilot`, `build_pipeline_report`) |
| [`run_sample_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/run_sample_040.py) | One-command runnable sample CLI (`python -B -m v3.rton.empirical.pipeline_040.run_sample_040`) |
| [`test_pipeline_040.py`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/test_pipeline_040.py) | Focused pytest suite (9 tests covering translation, positive/negative/witness/empty controls, real-source block, tamper, canary, caps) |
| [`sample_pipeline_report.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/evidence_040/sample_pipeline_report.json) / [`.md`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/evidence_040/sample_pipeline_report.md) | Sample pipeline report with stage timings, memory, candidate ledgers, witness ledger, E/R bounds, and ordered SHA-256 digests |
| [`integrity_manifest.json`](file:///C:/Users/arpit/Desktop/fcie/v3/rton/empirical/pipeline_040/evidence_040/integrity_manifest.json) | `git HEAD`, pre/post SHA-256 across 28 dependencies (`dependency_drift: false`), owned deliverable hashes, and test summaries |

---

## 2. World Provenance Schema Translation (`translation_040.py`)

`trajectories_039.build_worlds` emits `provenance.diagnostics.{world_complete, world_quality_ok}` and `provenance.source_prefix_digest`, whereas `provenance_039.validate_world_bundle_provenance` expects `provenance.diagnostics.{complete, quality_ok}` and `provenance.source_prefix_digest_sha256`.

`translate_world_bundle_for_provenance_039(raw_world_bundle, *, prefix=None)` resolves this in additive pipeline code without mutating inputs or existing R09/R10 modules:
- Verifies `trajectories_039.compute_prefix_digest(prefix) == provenance_039.compute_canonical_sha256(prefix) == source_prefix_digest`.
- Rejects duplicate aliases (`complete`/`world_complete`, `quality_ok`/`world_quality_ok`, multiple prefix digest keys), disagreements, missing diagnostic evidence, forced/non-bool/False flags, and any recasting of measurement-derived paths as `explicit_rational_declaration` or `inferred_from_measurements=False`.
- Preserves raw original bundle/digest, normalized bundle/digest, and a transformation manifest confirming `config`, `worlds`, and `nominal_states` digests and candidate plan identity (`build_candidates(raw)["plans"] == build_candidates(normalized)["plans"]`) are unchanged.

---

## 3. Observed Runtime, Memory & Walltime-Cap Behavior (Synthetic Only)

- **Sample CLI (`python -B -m v3.rton.empirical.pipeline_040.run_sample_040`, exit `0`):**
  - `synth_r10c_reachable_01|1|1030` (`H=2/5`): `EVALUATED_SYNTHETIC_SCENARIO_ONLY`, 5,680 considered, 1 eligible, 1 retained (1-pass only; 2-pass impossible), 9 certified pairs, 9 baseline blocks, `15,719` logical bytes read.
  - `synth_r10c_reachable_01|1|1030` (`H=1/1`): `EVALUATED_SYNTHETIC_SCENARIO_ONLY`, 114,200 considered, 76 eligible, 64 retained, 12 cap omissions, 576 certified pairs, 999 baseline blocks, `52.44 s` total (`1.58 s` candidates, `24.35 s` `certified_v1_1`, `26.24 s` `production_adapter`).
  - `synth_r10c_reachable_01|1|1030` (`H=2/1`): Stopped fail-closed at `INCOMPLETE_RESOURCE_CAP` (`PER_ANCHOR_WALLTIME_CAP_EXCEEDED`, `60 s` cap) without truncating or adapting the 64-plan universe (`21.25 s` candidates + `24.76 s` `certified_v1_1` + `35.37 s` `production_adapter`). This demonstrates both that the cap guard stops cleanly and that single-worker exact `Fraction` geometry over 64 plans x 9 worlds x 11v11 at `H=2/1` exceeds `60 s/anchor` on this hardware.
  - `synth_r10c_witness_01|1|1030` (`H=1/1`): `EVALUATED_SYNTHETIC_SCENARIO_ONLY`, 18 retained, `joint_vs_relaxed_diffs: 1` (`joint_E='INVALID'` vs `relaxed_E='VALID'`, block witnesses `pos_py` vs `pos_ny`, plus exact closed contact `d^2 = 1/4` from `away_03` in `nominal`).
  - `synth_r10c_empty_01|1|1050` (`H=1/1`): `EVALUATED_SYNTHETIC_SCENARIO_ONLY`, 114,200 considered, 0 eligible, 0 retained, 0 pairs, 0 blocks.
  - `DFL-MAT-J03WMX|1|100`: `BLOCKED_EVALUATION` without opening any real file.
  - Peak OS working set (`win32_K32GetProcessMemoryInfo`): `179,380,224` bytes (`~171.1 MiB`); Python `tracemalloc` peak: `59,962,033` bytes (`~57.2 MiB`).
- **Focused Pytest Suite (`test_pipeline_040.py`):** `9 passed in 226.54s`, exit code `0` (with `max_candidates=16` in the 3-horizon positive-control test so `H=2/5`, `H=1/1`, and `H=2/1` all complete within the `60 s` per-anchor ceiling).
- **Dependency Integrity:** `git HEAD` unchanged (`45337adf42b6a40a453b9628059c8e3caf78fc55`); `0` drift across all 28 pre/post-hashed dependencies.

---

## 4. Remaining Real-Data Blockers (`BLOCKED_EVALUATION`)

Real tracking evaluation (including any future IDSSE pilot) remains **unconditionally blocked** until separate owner sign-off satisfies:
1. **Index / Event-Free Sidecar Policy (`BL-3`):** Real `meta.json` embeds `Match.events`; real compressed `.npz` is blocked pending an owner-approved event-free `.npy` or `ZIP_STORED` offset index.
2. **Source Rights & Checksum Binding (`BL-2`):** Official checksum verification and internal research rights sign-off required.
3. **Roster, Holder, Ground & Direction Policy (`BL-2`):** Owner-signed rule for stable `11v11` roster (`on_pitch == -1` across 40 squad slots in IDSSE), hypothetical initial holder rule (authoritative possession absent), causal `ball_in_play == active` & `ball_z_m <= 3/10 m` ground checks, and Euclidean direction-neutrality (`attack_direction_status == 'unknown'`).
4. **Explicit Approval & Preregistered Pilot Lock (`BL-1`, `BL-4`, `BL-5`):** Owner-signed real-data amendment to `rton.empirical.provenance_admission.v1`, preregistered IDSSE-only ceilings (`<= 10` anchors, `<= 17,280` pairs/method, `<= 34,560` relaxed blocks, `1` worker, `2 GiB`, `60 s/anchor`, `30 min`), and R10-D independent verification.
