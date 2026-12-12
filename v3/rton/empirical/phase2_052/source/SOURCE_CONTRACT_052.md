# Source contract 052

Import the online API from `v3.rton.empirical.phase2_052.source.index_052`. The adapter preserves the sealed 051 SQLite schema, canonical row digests and frozen 050 SourceBinding. Call `verify_database(directory, *, trusted_manifest_sha256)` offline, then `load_index(directory, *, trusted_manifest_sha256, trusted_access_sha256)` online with independent digests. The session provides `rank_keys(access)`, `read_prefix(access, *, period, source_frame_id, cutoff_us)` and `read_posthoc(access, *, period, source_frame_id, cutoff_us, horizon_us, decision)`.

Access and posthoc decision use the 051 schemas. Cutoffs are integer microseconds since the first measured UTC clock. Ranking hashes UTF-8 `3504|match_id|period|source_frame_id`. Prefix uses the same-period 280 ms window with source ID and timestamp bounded above by the anchor. Posthoc separately binds the decision and applies both lower cutoffs and the requested time horizon. Receipts report actual row keys, digests and logical payload bytes.

SQLite can fetch pages containing adjacent rows and routing metadata. Physical page isolation is unverified. The adapter issues bounded logical payload queries and never hashes the complete database online. Real use requires the source readiness marker and independent admission. Authoritative lineup and direction remain unknown.
