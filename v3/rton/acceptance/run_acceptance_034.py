"""Explicit final gates. Run only after writers freeze; never overwrites output."""
import argparse
import hashlib
import json
from pathlib import Path
from v3.rton.acceptance.gates_034 import run_policy
from v3.rton.acceptance.quality_034 import run_quality
from v3.rton.acceptance.baseline_034 import run_baseline
from v3.rton.acceptance.candidate_034 import run_callbacks, run_networks
from v3.rton.acceptance.raw_034 import collect

ROOT=Path(__file__).resolve().parents[3]


def preservation():
    baseline=json.loads((ROOT/'v3/rton/acceptance/preflight_baseline_hashes.json').read_text())
    rows=[]
    for group in ('oracle_hashes','protected_hashes'):
        for name,record in baseline[group].items():
            p=ROOT/name; actual=hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None
            rows.append(dict(path=name,passed=actual==record['sha256'],actual=actual,expected=record['sha256']))
    return rows


def code_hashes():
    roots=['engine','integration','physics','baselines','quality_gate','kinematics','oracle','acceptance']
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for root in roots for p in (ROOT/'v3/rton'/root).glob('*.py')}


def classify_raw(raw,policy):
    """Only one exact frozen input may differ, with both results independently checked."""
    chain=next((p for p in policy if p['case']=='broken_chain'),None)
    allowed=bool(chain and chain['passed'] and chain['candidate']=='INVALID' and chain['oracle']=='ValueError')
    failures=[r for r in raw['rows'] if r['error']]
    complete_counts=(len(raw['rows'])==86 and raw.get('frozen_count')==52 and raw.get('additional_count')==34)
    return dict(passed=complete_counts and all(allowed and r.get('policy_case') is True for r in failures),
                expected_differences=[r['case'] for r in failures if allowed and r.get('policy_case') is True],
                unexpected=[r.get('case') for r in failures if not (allowed and r.get('policy_case') is True)],
                raw_exit=raw['raw_exit'])


def run_all(candidate,quality,baseline):
    report={'contract':'RTON-toy.1.1','final_acceptance':False,'historical_raw_engine':'36/37, exit 1; not rewritten','gates':{}}
    calls=[('preservation_pre',preservation),('policy',lambda:run_policy(candidate)),
           ('raw',lambda:collect(candidate)),('provenance_networks',lambda:run_networks(candidate)),
           ('callbacks',lambda:run_callbacks(candidate)),('quality',lambda:run_quality(quality,candidate.evaluate_execution)),
           ('baseline',lambda:run_baseline(baseline,candidate)),('preservation_post',preservation)]
    for name,fn in calls:
        try: report['gates'][name]=fn()
        except Exception as exc: report['gates'][name]={'passed':False,'error':type(exc).__name__+': '+str(exc)}
    gates=report['gates']
    if isinstance(gates.get('raw'),dict) and 'rows' in gates['raw'] and isinstance(gates.get('policy'),list):
        gates['raw_policy_classification']=classify_raw(gates['raw'],gates['policy'])
    else: gates['raw_policy_classification']={'passed':False,'error':'raw or policy enumeration failed'}
    checks=[]
    for name,value in gates.items():
        if name=='raw': continue
        checks.append((bool(value) and all(r.get('passed',r.get('pass',False)) is True for r in value)) if isinstance(value,list) else (isinstance(value,dict) and value.get('passed') is True))
    report['passed']=all(checks)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--enable-candidate',action='store_true',help='explicit assertion that all writers are frozen')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not args.enable_candidate: parser.error('all gates require explicit --enable-candidate after writer freeze')
    # Reserve destination before executing any gate; refuse all previous evidence paths.
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as stream:
        before=code_hashes()
        from v3.rton.integration import certified_v1_1
        from v3.rton.quality_gate import adapter
        from v3.rton.baselines.production_adapter import compare_production
        report=run_all(certified_v1_1,adapter,compare_production)
        after=code_hashes()
        report['source_hashes_pre']=before; report['source_hashes_post']=after
        report['source_stable']=before==after
        report['passed']=report['passed'] and report['source_stable']
        json.dump(report,stream,indent=2,allow_nan=False)
    return 0 if report['passed'] else 1

if __name__=='__main__': raise SystemExit(main())
