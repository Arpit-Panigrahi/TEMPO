# TEMPO workstation and benchmark 063

## Launch and demonstrate

From the repository root, using the existing Python environment, run this loopback factory.

```powershell
python -B -m uvicorn v3.rton.empirical.product_readiness_063.workstation:create_app --factory --host 127.0.0.1 --port 8000
```

Open [Match Center](http://127.0.0.1:8000/matches), choose **Research case** in the navigation, then choose **Match Center** to return. On a narrow screen, open the navigation menu first. The [case page](http://127.0.0.1:8000/rton-case) can also be opened directly. Returning to Match Center loads its normal entry page. For replay, scenario, Coach and Sportscode inspection, follow the existing [owner walkthrough](../product_readiness_062/INTEGRATED_REPLAY.md#owner-inspection). Stop the local server with Ctrl+C.

The factory retains the optimized 060 episode and export handlers and the 062 renderer. It adds a navigation link in memory to the hash-checked Match Center template for both existing page aliases. The 060 factory remains independently runnable. The new endpoint accepts only the fixed case. Each request verifies the two fixed 058 JSON files, checks their binding, and returns an allowlisted aggregate projection. Query parameters fail with 400. Damaged or missing evidence returns 503. The client can retry.

## What the case establishes

The pilot evaluated 303 hypothetical plans on one previously used IDSSE match, across nine modeled player-motion cases per plan. The nominal case contributes one of those nine. The aggregate does not identify nominal-only validity. Feasibility in all nine implies feasibility in at least one, so those columns overlap.

| Horizon | Evaluated plans | Valid in at least one case | Valid in all nine | Unresolved starting points |
| --- | ---: | ---: | ---: | ---: |
| 0.4 s | 0 | 0 | 0 | 0 |
| 1 s | 15 | 15 | 13 | 1 |
| 2 s | 288 | 259 | 221 | 1 |

Nine of ten planned starting points completed all horizons with at least one nonempty horizon. None of those nine had eligible plans at every horizon. The first starting point remains permanently UNKNOWN at 1 and 2 seconds. The pilot used zero retries or reselections. Each method checked 2,727 pairs. There were zero strict joint-versus-relaxed witnesses. The 30 posthoc forecast windows belong to a separate evaluation and supply no inputs to this page.

The workstation catalog and historical pilot do not have a verified common match, period, frame and coordinate transform. The sealed aggregate supplies no releaseable individual plan coordinates, first action, or pitch direction for the current replay. The dedicated page therefore presents the historical case on its own. Conditional geometry cannot establish observed possession or passes, causal impact, predictive superiority, calibration or generalization. Phase 1 retained its formal PASS. Phase 2 was exploratory with a disclosed continuation deviation. Historical tracking identity was matched locally. The publisher checksum remains unverified. [058 disposition and provenance](../phase2_058/acceptance/DELIVERY_PHASE2_058.md)

Source attribution: Bassek, Rein, Weber and Memmert (2025), *Scientific Data* 12, 195, DFL / Sportec Solutions AG, CC BY 4.0. The tables are TEMPO-derived aggregates. [Model and attribution contract](../phase2_050/model/MODEL_CONTRACT_050.md)

## Benchmark migration

Use the versioned synthetic evaluator for future engineering checks. It groups AP ties, calculates alert lead in seconds against an independently supplied target time, and reports explicit exclusions and shared denominators. It supports one alert per model per assigned window. A positive with a missing timestamp is excluded from the paired complete-case analysis. This decision affects calibration denominators as well as timing denominators. Missing or abstaining methods remove that window from both methods. Read the exact inclusion policy before comparing results. Historical receipts retain their original meaning. The successor exposes no benchmark metrics through the workstation. Shot probability and conditional xG remain withheld. [Scoring policy, tests and commands](benchmark/README.md)

## Reproduce the engineering checks

Run these from the repository root. For isolated checks, set the settings path to a nonexistent temp file and supply a fixture-only admin key.

```powershell
$d = 'v3/rton/empirical/product_readiness_063'
$env:PYTHONPATH = '.;src'
$env:PYTHONUTF8 = '1'
$env:TEMPO_ENV_FILE = "$env:TEMP/tempo-063-absent-settings"
$env:TEMPO_ADMIN_KEY = 'synthetic-test-only'
python -B -m pytest -q -p no:cacheprovider "$d/test_workstation.py" tests/test_integrated_replay_062.py tests/test_benchmark_061.py
python -B -m v3.rton.empirical.product_readiness_063.benchmark.verify
node --test "$d/ui/case_regression.cjs" v3/rton/empirical/product_readiness_062/integrated_replay_regression.cjs v3/rton/empirical/product_readiness_060/coach_replay_regression.cjs v3/rton/empirical/product_readiness_060/warroom_regression.cjs
node v3/rton/empirical/product_readiness_060/dossier_regression.cjs
python -B "$d/verify_preservation.py"
python -B "$d/browser_navigation.py" 'C:/Program Files/Google/Chrome/Application/chrome.exe'
python -B "$d/ui/browser_check.py" --chrome 'C:/Program Files/Google/Chrome/Application/chrome.exe'
```

The integrated Chrome check uses a synthetic replay catalog and the actual sealed aggregate route. The separate UI browser fixture exercises empty and 503 recovery. Chrome 158 traversed the integrated route at 1440 and 390 px with zero page exceptions or external requests. One narrow test initially clicked before page initialization. The final navigation test waits for the ready state and completed. These checks establish engineering behavior. Owner visual acceptance remains pending.

The warm endpoint sweep passed existing budgets. Standalone successor episode p95 was 20.924 ms. Under four-CPU contention it was 239.184 ms, with 5 of 20 requests reaching or exceeding the 150 ms episode threshold. The warm sweep and the stressed distribution are separate measurements. [Latency receipt](receipts/latency.json)

The independent reviewer reran the scoped tests and checked the unchanged historical live paths and archives. The verification includes 91 scientific pins and 17 sealed 057 code files. The 061 receipt reproduced byte-for-byte and the new synthetic JSON reproduced structurally. The source manifest records SHA-256 for this delivery and the exact pre-integration Match Center template. [Independent verdict](receipts/independent_review.md) · [Preservation counts](receipts/preservation.txt) · [Parity](receipts/parity.txt) · [Source and receipt hashes](manifest.json)

## Owner gates

1. Inspect the integrated replay and research case on the authorized workstation. Record a visual decision separately. The owner approved adopting the preview; historical Run 11 remains rejected.
2. For empirical evaluation, admit at least 10 distinct licensed tracking-plus-event matches and at least three qualified independent analysts. Freeze match splits, label eligibility, blinding, time alignment, calibration and the tolerance protocol before scoring. The temporal agreement gate is alpha at least 0.75. Use the existing [admission checklist](../product_readiness_061/PHASE5_BENCHMARK_READINESS.md#dataset-admission-and-annotation) and [blank annotation template](../product_readiness_061/annotation_template.csv). Status remains BLOCKED_SINGLE_EMPIRICAL_MATCH.
3. Live per-episode RTON computation requires separately approved source access, verified identity and frame alignment, independent proposal admission and the scoped execution limits in the [051 pilot contract](../phase2_051/pilot/PILOT_CONTRACT_051.md).
