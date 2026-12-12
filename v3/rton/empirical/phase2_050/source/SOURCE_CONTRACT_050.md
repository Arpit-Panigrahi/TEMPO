# Phase 2 source contract 050

Real indexing and reads are **BLOCKED**. See PREFLIGHT_050.md. The executable interface is a synthetic preparation backend with an empty real-source allowlist.

Import from `v3.rton.empirical.phase2_050.source.adapter_050`.

- `build_index_050(root, match_id, *, expected_source_sha256, kind)` streams the fixed-width synthetic source and returns canonical sidecar bytes and a scan ledger. Store the bytes as `index_050.json` in the same fixture directory and seal their digest separately.
- `load_index_050(root, approval)` verifies the sealed index SHA-256, exact schema, derived offsets, source fingerprint and size. It returns an immutable index with source identity and per-row commitments.
- `read_prefix_050(index, approval, *, period, cutoff_us, source_frame_id, lookback_us)` requires an exact match on both cutoff fields. The inclusive lookback is at most one second. The approval binds one exact anchor.
- `read_posthoc_050(index, approval, *, period, cutoff_us, source_frame_id, horizon_us, decision)` requires a distinct posthoc token with the SHA-256 of sealed decision bytes and the same exact anchor. Only 400000, 1000000 and 2000000 microseconds are accepted. The interval is open at the anchor and closed at the horizon.
- `rank_digest_050(match_id, period, source_frame_id)` provides the frozen R07 digest. The caller owns cohort eligibility and sorting of eligible records.

Reads return immutable rows and a ledger of logical source byte ranges. The synthetic row clock uses integer microseconds at 40 ms intervals, independent of source frame IDs. Records contain two ordered 20-slot team masks, player XY in metres, ball XYZ in metres, and an active flag. Full stable observed 11v11 is required for a prefix. Fixture tokens are content bindings supplied by the trusted caller. Real approval and production decision schemas require a separate admission review.

Source attribution for the blocked real path is Bassek, Rein, Weber and Memmert (2025), Scientific Data 12, 195, [article](https://doi.org/10.1038/s41597-025-04505-y) and [IDSSE dataset](https://doi.org/10.6084/m9.figshare.28196177), CC BY 4.0, DFL / Sportec Solutions AG.
