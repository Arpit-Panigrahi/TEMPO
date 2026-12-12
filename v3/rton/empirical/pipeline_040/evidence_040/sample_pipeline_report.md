# TEMPO R10-C Synthetic Pipeline Composition Report

- **Git HEAD:** `45337adf42b6a40a453b9628059c8e3caf78fc55`
- **Report Schema:** `rton.empirical.pipeline_report.040.v1`
- **Report Digest SHA-256:** `0e90624be005f162615fe9576e01112e9ade2b19e3c44821cc52a096b0816e71`
- **Real-Data Status:** `BLOCKED_EVALUATION`
- **Acceptance Status:** `working_composition_pending_R10D_independent_acceptance` (no independent R10-D final acceptance claimed)

## Pilot Runtime Check vs Proposed Future IDSSE Ceilings (Synthetic Only)

- Anchors: `1` / `<= 10`
- Certified pairs: `585` / `<= 17280`
- Baseline pairs: `585` / `<= 17280`
- Baseline relaxed blocks: `1008` / `<= 34560`
- Total logical bytes read: `15719`
- Max anchor walltime: `131.4786 s` / `<= 60.0 s`
- Total walltime: `131.4786 s` / `<= 1800.0 s`
- Windows OS Peak Working Set: `179380224` bytes (source: `win32_K32GetProcessMemoryInfo`)
- Python `tracemalloc` peak: `59962033` bytes

## Anchor / Horizon Runs

| Anchor | H | Status | Considered | Eligible | Retained | Omissions | Cert Pairs | Base Blocks | Joint!=Relaxed | Logical Bytes |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `synth_r10c_reachable_01|1|1030` | `2/5` | `EVALUATED_SYNTHETIC_SCENARIO_ONLY` | 5680 | 1 | 1 | 0 | 9 | 9 | 0 | 15719 |
| `synth_r10c_reachable_01|1|1030` | `1/1` | `EVALUATED_SYNTHETIC_SCENARIO_ONLY` | 114200 | 76 | 64 | 12 | 576 | 999 | 0 | 15719 |
| `synth_r10c_reachable_01|1|1030` | `2/1` | `INCOMPLETE_RESOURCE_CAP` | - | - | - | - | - | - | 0 | 15719 |
| `synth_r10c_witness_01|1|1030` | `1/1` | `EVALUATED_SYNTHETIC_SCENARIO_ONLY` | 114200 | 18 | 18 | 0 | 162 | 180 | 1 | 15745 |
| `synth_r10c_empty_01|1|1050` | `1/1` | `EVALUATED_SYNTHETIC_SCENARIO_ONLY` | 114200 | 0 | 0 | 0 | 0 | 0 | 0 | 17036 |
| `DFL-MAT-J03WMX|1|100` | `1/1` | `BLOCKED_EVALUATION` | - | - | - | - | - | - | 0 | None |

## Remaining Real-Data Blockers (`BLOCKED_EVALUATION`)

- **Index / Event-Free Sidecar Policy (`BL-3`):** Real `meta.json` embeds `Match.events`; real compressed `.npz` is blocked pending an owner-approved event-free `.npy` or `ZIP_STORED` offset index.
- **Source Rights & Checksum Binding (`BL-2`):** Official checksum verification and internal research rights sign-off required.
- **Roster, Holder, Ground & Direction Policy (`BL-2`):** Owner-signed rule for stable `11v11` roster (`on_pitch == -1` across 40 squad slots in IDSSE), hypothetical initial holder rule, causal `ball_in_play == active` & `ball_z_m <= 3/10 m` ground checks, and Euclidean direction-neutrality (`attack_direction_status == 'unknown'`).
- **Explicit Approval & Preregistered Pilot Lock (`BL-1`, `BL-4`, `BL-5`):** Owner-signed real-data amendment to `rton.empirical.provenance_admission.v1` and R10-D independent verification.
