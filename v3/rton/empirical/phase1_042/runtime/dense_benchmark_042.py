"""Separate synthetic dense fixture with unique causal holder; fixed toy parameters."""
import json
from pathlib import Path
from v3.rton.empirical.phase1_042.acceptance.fixtures_042 import write_custom_11v11_npz_fixture
from v3.rton.empirical.phase1_042.runtime.test_runtime_042 import _make_spec, _approval_ctx
from v3.rton.empirical.phase1_042.runtime.orchestrator_042 import run_anchor_042


def state(index, pid, team):
    if pid == "home_01": return (20.,20.,0.,0.)
    if team == "home": return (20.55 + index*.003,20. + (index%3-1)*.03,0.,0.)
    return (86.+index,42.,0.,0.)


def main():
    root=Path(__file__).resolve().parent / "dense_unique_holder_042"
    root.mkdir(exist_ok=False)
    b=write_custom_11v11_npz_fixture(output_dir=root/"fixture",fixture_name="dense_unique_holder",match_id="synth_042_dense_unique_holder",state_fn=state,ball_fn=lambda t:(20.,20.),allowed_roots=(root,))
    r=run_anchor_042(_make_spec(b,root),approval_context=_approval_ctx(),artifact_dir=root/"artifacts")
    (root/"report.json").write_text(json.dumps(r,indent=2,sort_keys=True))
    print(r["status"],r["observed_resources"]["anchor_walltime_s"])
    for hz,h in r["horizons"].items():
        print(hz,h["status"], {k:h.get("candidate_ledger",{}).get(k) for k in ("considered","eligible","retained_count")})
    return 0 if r["status"]=="EVALUATED_SYNTHETIC_SCENARIO_ONLY" else 1


if __name__=="__main__": raise SystemExit(main())
