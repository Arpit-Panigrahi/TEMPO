"""Sequential integrated benchmark; compares exact semantic digests with frozen 041 evidence."""
import json
from pathlib import Path
from v3.rton.empirical.phase1_041.acceptance.fixtures_041 import build_independent_reachable_11v11_npz
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import build_independent_dense_reachable_11v11_npz
from v3.rton.empirical.phase1_042.runtime.test_runtime_042 import _make_spec, _approval_ctx
from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import run_anchor_042
from v3.rton.empirical.acceptance.provenance_039 import compute_canonical_sha256


def main():
    root = Path(__file__).resolve().parent
    out = root / "benchmark_final_042"
    out.mkdir(exist_ok=False)
    old = json.loads((root.parents[1] / "phase1_041/acceptance/evidence/benchmark_report_041.json").read_text())["baseline_no_tracemalloc"]["horizons"]
    reports = {}
    for name, builder in [("reachable", build_independent_reachable_11v11_npz), ("dense", build_independent_dense_reachable_11v11_npz)]:
        kwargs = {"fixture_name":"bench_reachable_11v11", "match_id":"synth_041_bench_reachable_01"} if name == "reachable" else {}
        b = builder(out / name / "fixture", allowed_roots=(out,), **kwargs)
        result = run_anchor_042(_make_spec(b, out), approval_context=_approval_ctx(), artifact_dir=out / name / "artifacts")
        (out / (name + "_full.json")).write_text(json.dumps(result, indent=2, sort_keys=True))
        horizons = {}
        for hz, h in result["horizons"].items():
            if "candidate_bundle" not in h:
                horizons[hz] = {"status": h["status"], "reason_codes": h.get("reason_codes"), "frozen_041_digest_parity": None}
                continue
            cb, ev = h["candidate_bundle"], h["evaluation"]
            digests = {"plans_digest_sha256":compute_canonical_sha256(cb["plans"]),
                       "exclusion_stream_digest_sha256":cb["ledger"]["exclusion_stream_digest_sha256"],
                       "joint_digest_sha256":compute_canonical_sha256(ev["certified_output"]),
                       "baseline_digest_sha256":compute_canonical_sha256(ev["baseline_output_json"])}
            horizons[hz] = {"retained":cb["ledger"]["retained_count"], "eligible":cb["ledger"]["eligible"], "considered":cb["ledger"]["considered"],
                             "matrix":ev["ledger"]["matrix_parity"], "digests":digests,
                             "frozen_041_digest_parity":all(v == old[hz][k] for k,v in digests.items()) if name == "reachable" else None,
                             "tracemalloc_peak_bytes":h["worker_memory"]["tracemalloc_peak_bytes"]}
        reports[name] = {"status":result["status"], "observed_resources":result["observed_resources"], "horizons":horizons}
        (out / (name + "_summary.json")).write_text(json.dumps(reports[name], indent=2))
        print(name, result["status"], result["observed_resources"]["anchor_walltime_s"], flush=True)
    (out / "benchmark_report_042.json").write_text(json.dumps(reports, indent=2))
    return 0 if all(h["frozen_041_digest_parity"] for h in reports["reachable"]["horizons"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
