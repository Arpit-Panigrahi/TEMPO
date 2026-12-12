# Phase 2 model delivery 050

The model implementation and synthetic verification are complete. Real-source indexing and pilot evaluation remain blocked by the separate source and measurement-provenance admission requirements. The Phase 1 technical PASS is recorded in the independent 043 gate. Formal preservation approval for the six existing .gitignore additions remains pending. No real tracking payload was opened in this workstream.

## Engineering evidence

- The causal prefix model enforces exact source and index digests supplied by its trusted caller, an inclusive same-period time and source-frame cutoff, the frozen kinematics diagnostics, explicit neutral and roster assumptions, and exact anchor ground-ball and proximity checks. Its input schema carries only tracking measurements.
- The model records the hypothetical holder and keeps the ball path fixed across nine worlds with all 22 players. The position and velocity quantization residuals are relative to the affine proposal. Source kind and measurement-derived status are retained throughout.
- The frozen synthetic-only candidate API couples provenance checks with enumeration. The additive enumeration module copies the bounded R10 scheduling body and imports the original exact plan, timing, speed, dwell, ranking and witness primitives. It adds a checkpoint between schedules and retains the full exclusion stream digest and a bounded witness sample.
- Equivalent synthetic inputs under the same canonical anchor key matched R09/R10 world paths, nominal states, plan IDs and order, candidate counts and the exclusion digest at all three horizons. When source IDs differ, the same plan payload still has the same plan ID. The anchor-key rank can select a different top 64.
- The separate evaluator approval binds the full source, prefix, anchor, horizon, config, worlds, ordered plans, exclusion ledger, caps and expiry. The model checks the independently supplied approval digest and rejects world drift, roster changes and source provenance mismatches. Frozen matched evaluation and production baseline agreed with their direct synthetic outputs. The witness exercises closed contact at squared distance 1/4 and joint E invalid with block-relaxed E valid. A cap leaves uncomputed checks unknown. The model consumes a governed checkpoint and event writer for real evaluation. The external caller remains responsible for approval authenticity, the worker Job cap and pilot-wide limits.

Run the checks from the repository root with `PYTHONDONTWRITEBYTECODE=1` and `python -B v3/rton/empirical/phase2_050/model/verify_050.py`. The local runner measures executable line coverage for the two model modules. The READY marker records observed exits and hashes.

## Scope and attribution

The mock source-discriminator test uses generated coordinates and placeholder digests to exercise type and provenance rejection. It supplies no evidence of local IDSSE identity, actual observations, access authorization, physical accuracy or runtime under a real Job. Scientific and operational closure depend on independently admitted data and an actual governed run.

IDSSE attribution goes to Bassek, Rein, Weber and Memmert (2025), Scientific Data 12, 195, and DFL / Sportec Solutions AG. The published dataset is CC BY 4.0. Publisher checksum remains unverified. [Article](https://doi.org/10.1038/s41597-025-04505-y) · [Dataset](https://doi.org/10.6084/m9.figshare.28196177)

## Self-evaluation

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 4/5 | Exact synthetic parity covers all horizons. Local IDSSE identity and semantics remain unverified. |
| Completeness | 4/5 | Prefix, proposal and approval APIs are exercised with synthetic fixtures. Verification against admitted IDSSE measurements remains blocked. |
| Clarity | 5/5 | The contract defines units, source tags, exact keys, cutoff and trust requirements. |
| Actionability | 4/5 | The manifest and local verifier support synthetic integration. Real invocation still requires the separate authority and source adapter. |
| Conciseness | 5/5 | API details live in the contract and measured verification lives in the marker. |
