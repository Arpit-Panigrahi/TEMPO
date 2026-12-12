# Independent review — 063

Reviewer: Codex, GPT-6 family (exact runtime model identifier is not exposed to this agent).
Verdict: PASS for the read-only evidence explorer and synthetic engineering benchmark. No blocking findings. This is not empirical predictive validation or a launch-readiness certification.

## Findings

- The actual workstation projection verifies both pinned 058 files and the READY-to-gate binding before serving aggregate fields. The 058 gate yields evaluated/possible/robust counts of 0/0/0 at 0.4 seconds, 15/15/13 at 1 second, and 288/259/221 at 2 seconds. Its prior-failed-primary policy supports unresolved-anchor counts 0, 1, 1. The summary preserves nine completed primaries out of ten and disclaims any verified connection to the current replay.
- The actual HTML identifies existential results as working in at least one modeled case and robust results as working in all nine. It distinguishes unresolved anchors from plans and counts from probabilities, correctly reflecting the frozen finite-world contract. Empty horizons, unavailable evidence, retry, injection-safe text rendering, and out-of-order responses have regression coverage.
- API scope is fixed: query parameters fail with 400, POST fails with 405, missing or altered seals fail with 503, and the legacy factory does not acquire the added route. Match Center navigation is injected into a digest-pinned template without modifying its historical source. There is no benchmark route or raw evidence response.
- The benchmark computes paired eligibility before either model's metrics; exclusions and eligible seconds remain explicit. Tied AP scores are grouped. Detection lead comes from event minus alert time with inclusive 0.4–10 second limits. Late alerts count as false alerts and leave the event missed. Null/unknown/censored labels are not negatives. Match split overlap, noncausal feature mode, invalid units, and invalid probabilities fail. Synthetic fitting remains unregistered and empirical validation remains BLOCKED_SINGLE_EMPIRICAL_MATCH.
- Preservation verification passes: 91 scientific pins, 20 reports, 11 seals, 3 READY_062 entries, 16 live 062 files, 16 archived 062 files, 7 original 060 archives, 17 source 057 files, and the 063 before-image. This verifies the manifest-defined preservation surface, not an unrestricted filesystem diff.

## Commands and results

Before Python application imports, set TEMPO_ENV_FILE to a nonexistent temporary path, TEMPO_ADMIN_KEY to synthetic-test-only, and PYTHONDONTWRITEBYTECODE to 1.

```powershell
python -m pytest -q -p no:cacheprovider v3/rton/empirical/product_readiness_063/test_workstation.py v3/rton/empirical/product_readiness_063/benchmark/test_evaluator.py
python v3/rton/empirical/product_readiness_063/verify_preservation.py
node v3/rton/empirical/product_readiness_063/ui/case_regression.cjs
```

Results: 15 Python tests passed (one preexisting FastAPI/httpx deprecation warning); preservation passed; 7 JavaScript tests passed. Read-only inspection used Get-Content and rg over the implementation, UI, benchmark, relevant frozen contract/source documentation, 058 acceptance gate, and retained receipts. The benchmark coverage receipt reports 241/246 executable lines (97.97%); that coverage run was inspected, not independently rerun. Browser navigation and screenshot receipts are supplementary producer evidence; this review independently reran the JavaScript DOM regression suite, not Chrome.

## Limits

The evaluator is deliberately synthetic-only and does not establish causal provenance merely from caller-supplied metadata. Its candidate scores and alert schedule are fixtures, not a trained RTON predictor. The one-match historical case cannot establish calibration, generalization, causal effects, or live replay alignment. Guide and final verification logs were still being assembled concurrently and are outside this verdict. No external network, raw data/cache/XML/event/roster access, installations, or git mutations were performed by this review.
