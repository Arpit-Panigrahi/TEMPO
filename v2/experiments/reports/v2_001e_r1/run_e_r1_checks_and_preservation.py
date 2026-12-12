"""V2-001E-R1 Clean Pytest, Standalone CLI Validation, XML Event Substantiation, Cold/Warm Benchmark & Preservation Proof."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
OUT_DIR = Path(__file__).resolve().parent
PREFLIGHT_PATH = OUT_DIR / 'preflight_before.json'
FROZEN_PATH = OUT_DIR / 'audit_criteria_and_frozen_hashes.json'
V1_BEFORE_PATH = ROOT / 'v2' / 'experiments' / 'reports' / 'v2_001a' / 'preservation_before.json'


def sha256_file(p: Path) -> str:
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify_raw_xml_event_counts() -> dict:
    xml_path = ROOT / 'DFL_03_02_events_raw_DFL-COM-000001_DFL-MAT-J03WMX.xml'
    root = ET.parse(xml_path).getroot()
    ev_els = root.findall('.//Event')
    total_raw = len(ev_els)
    subs_count = sum(1 for ev in ev_els if len(ev) and ev[0].tag == 'Substitution')
    delete_count = sum(1 for ev in ev_els if len(ev) and ev[0].tag == 'Delete')
    from v2.data.catalog import MatchStore
    cat = MatchStore(cache_dir=OUT_DIR / 'cache')
    m = cat.get_match('DFL-MAT-J03WMX')
    return {
        'raw_xml_event_elements': total_raw,
        'delete_elements': delete_count,
        'non_delete_elements': total_raw - delete_count,
        'substitution_elements': subs_count,
        'canonical_v2_events_count': len(m.events),
    }


def benchmark_cold_warm_catalog() -> dict:
    from v2.data.catalog import MatchStore, SOURCE_CHECK_POLICY
    res = {}
    with tempfile.TemporaryDirectory(prefix='v2_e_r1_bench_') as td:
        cdir = Path(td)
        for mid in ('metrica_game_1', 'DFL-MAT-J03WMX'):
            cat_cold = MatchStore(cache_dir=cdir)
            t0 = time.perf_counter()
            cat_cold.get_match(mid)
            cold_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            cat_warm = MatchStore(cache_dir=cdir)
            t1 = time.perf_counter()
            cat_warm.get_match(mid)
            warm_ms = round((time.perf_counter() - t1) * 1000.0, 2)
            s_info = cat_warm.snapshot_info(mid)

            res[mid] = {
                'cold_load_and_cache_write_ms': cold_ms,
                'warm_validated_cache_load_ms': warm_ms,
                'snapshot_id': s_info['snapshot_id'],
                'impl_digest': s_info['impl_digest'],
                'source_check_policy': SOURCE_CHECK_POLICY,
            }
    return res


def run_cli_checks() -> dict:
    out_pass = OUT_DIR / 'cli_metrica_pass.json'
    out_fail = OUT_DIR / 'cli_synthetic_fail.json'
    for p in (out_pass, out_fail):
        if p.exists():
            p.unlink()

    # 1. Clean Metrica PASS CLI into v2_001e_r1
    p_pass = subprocess.run(
        [
            sys.executable, '-B', '-m', 'v2.data.validate',
            '--provider', 'metrica',
            '--data', 'data/metrica',
            '--output', str(out_pass.relative_to(ROOT)),
        ],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )

    # 2. Synthetic corrupt Metrica CLI expecting non-zero FAIL (corrupt/broken dataset raises or exits non-zero)
    with tempfile.TemporaryDirectory(prefix='v2_e_r1_clifail_') as td:
        tdir = Path(td)
        # Non-monotonic frames / missing period alignment triggers FAIL exit 1 in validate.py
        (tdir / 'Sample_Game_1_RawTrackingData_Home_Team.csv').write_text(
            ',,Home,,,,Home,,,,Ball,\n,,11,,,,1,,,,,\nPeriod,Frame,Time [s],X,Y,X,Y,X,Y\n'
            '1,2,0.08,0.5,0.5,0.6,0.6,0.5,0.5\n1,1,0.04,0.5,0.5,0.6,0.6,0.5,0.5\n',
            encoding='utf-8',
        )
        (tdir / 'Sample_Game_1_RawTrackingData_Away_Team.csv').write_text(
            ',,Away,,,,Away,,,,\n,,25,,,,2,,,,\nPeriod,Frame,Time [s],X,Y,X,Y\n'
            '1,2,0.08,0.4,0.4,0.3,0.3\n1,1,0.04,0.4,0.4,0.3,0.3\n',
            encoding='utf-8',
        )
        (tdir / 'Sample_Game_1_RawEventsData.csv').write_text(
            'Team,Type,Subtype,Period,Start Frame,Start Time [s],End Frame,End Time [s],From,To,Start X,Start Y,End X,End Y\n',
            encoding='utf-8',
        )
        p_fail = subprocess.run(
            [
                sys.executable, '-B', '-m', 'v2.data.validate',
                '--provider', 'metrica',
                '--data', str(tdir),
                '--output', str(out_fail.relative_to(ROOT)),
            ],
            cwd=str(ROOT), capture_output=True, text=True, check=False,
        )

    # 3. Traversal / disallowed / overwrite checks
    p_trav = subprocess.run(
        [
            sys.executable, '-B', '-m', 'v2.data.validate',
            '--provider', 'metrica',
            '--data', 'data/metrica',
            '--output', 'v2/experiments/reports/v2_001e_r1/../escape.json',
        ],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )
    p_over = subprocess.run(
        [
            sys.executable, '-B', '-m', 'v2.data.validate',
            '--provider', 'metrica',
            '--data', 'data/metrica',
            '--output', str(out_pass.relative_to(ROOT)),
        ],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )

    return {
        'metrica_pass_exit': p_pass.returncode,
        'metrica_pass_status': json.loads(out_pass.read_text(encoding='utf-8')).get('status') if out_pass.exists() else None,
        'synthetic_fail_exit': p_fail.returncode,
        'synthetic_fail_stderr_tail': p_fail.stderr.strip().splitlines()[-1] if p_fail.stderr.strip() else '',
        'traversal_refused_exit': p_trav.returncode,
        'overwrite_refused_exit': p_over.returncode,
    }


def main() -> int:
    # Clean temporary mid pytest folders
    for d in ('pytest_mid', 'pytest_mid2', 'pytest_final'):
        p = OUT_DIR / d
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)

    # 1. Clean unfiltered pytest
    pt = subprocess.run(
        [sys.executable, '-B', '-m', 'pytest', 'v2/tests', '-q', '-p', 'no:cacheprovider', '--basetemp=v2/experiments/reports/v2_001e_r1/pytest_final'],
        cwd=str(ROOT), capture_output=True, text=True, check=False,
    )

    # 2. JS syntax checks + in-memory py compile
    js_results = {}
    for jp in sorted((ROOT / 'v2' / 'web').glob('*.js')):
        jr = subprocess.run(['node', '--check', str(jp)], cwd=str(ROOT), capture_output=True, text=True, check=False)
        js_results[jp.relative_to(ROOT).as_posix()] = jr.returncode

    py_checked = []
    for pp in sorted((ROOT / 'v2').rglob('*.py')):
        if 'experiments' in pp.parts:
            continue
        compile(pp.read_text(encoding='utf-8'), str(pp), 'exec')
        py_checked.append(pp.relative_to(ROOT).as_posix())

    # 3. CLI, XML event counts, Cold/Warm timings
    cli_res = run_cli_checks()
    xml_ev = verify_raw_xml_event_counts()
    cold_warm = benchmark_cold_warm_catalog()

    # 4. Preservation proof
    preflight = json.loads(PREFLIGHT_PATH.read_text(encoding='utf-8'))
    frozen = json.loads(FROZEN_PATH.read_text(encoding='utf-8'))
    v1_before = json.loads(V1_BEFORE_PATH.read_text(encoding='utf-8'))

    v1_missing = []
    v1_mismatches = {}
    for rel, expected_h in v1_before['sha256'].items():
        fp = ROOT / rel
        if not fp.is_file():
            v1_missing.append(rel)
        else:
            actual_h = sha256_file(fp)
            if actual_h != expected_h:
                v1_mismatches[rel] = {'before': expected_h, 'after': actual_h}

    raw_pdf_diffs = {}
    for rel, expected_h in preflight['raw_and_pdf_hashes'].items():
        actual_h = sha256_file(ROOT / rel)
        if actual_h != expected_h:
            raw_pdf_diffs[rel] = {'before': expected_h, 'after': actual_h}

    docs_diffs = {}
    for rel, expected_h in preflight['docs_v2_hashes'].items():
        actual_h = sha256_file(ROOT / rel)
        if actual_h != expected_h:
            docs_diffs[rel] = {'before': expected_h, 'after': actual_h}

    prior_report_diffs = {}
    for rel, expected_h in preflight['prior_report_hashes'].items():
        fp = ROOT / rel
        if not fp.is_file():
            prior_report_diffs[rel] = 'MISSING'
        else:
            actual_h = sha256_file(fp)
            if actual_h != expected_h:
                prior_report_diffs[rel] = {'before': expected_h, 'after': actual_h}

    frozen_diffs = {}
    for rel, expected_h in frozen['frozen_source_hashes'].items():
        actual_h = sha256_file(ROOT / rel)
        if actual_h != expected_h:
            frozen_diffs[rel] = {'before': expected_h, 'after': actual_h}

    pyc_after = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / 'v2').rglob('*.pyc'))
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=str(ROOT), text=True).strip()

    report = {
        'ticket': 'V2-001E-R1',
        'pytest': {
            'returncode': pt.returncode,
            'stdout': pt.stdout.strip(),
            'stderr': pt.stderr.strip(),
        },
        'js_syntax_check': js_results,
        'py_in_memory_compile_count': len(py_checked),
        'cli_validation': cli_res,
        'raw_xml_1840_substantiation': xml_ev,
        'cold_vs_warm_catalog_ms': cold_warm,
        'preservation': {
            'git_head': git_head,
            'git_head_preserved': git_head == preflight['git_head'],
            'v1_checked': len(v1_before['sha256']),
            'v1_missing': v1_missing,
            'v1_mismatches': v1_mismatches,
            'raw_and_pdf_diffs': raw_pdf_diffs,
            'prior_docs_diffs': docs_diffs,
            'prior_reports_checked': len(preflight['prior_report_hashes']),
            'prior_reports_diffs': prior_report_diffs,
            'frozen_source_diffs': frozen_diffs,
            'pyc_before_count': preflight['pyc_count'],
            'pyc_after_count': len(pyc_after),
            'pyc_exact_match': pyc_after == preflight['pyc_paths'],
        },
    }
    (OUT_DIR / 'preservation_after.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({
        'pytest_rc': pt.returncode,
        'pytest_summary': pt.stdout.strip().splitlines()[-1] if pt.stdout.strip() else '',
        'cli_pass_rc': cli_res['metrica_pass_exit'],
        'cli_fail_rc': cli_res['synthetic_fail_exit'],
        'cli_trav_rc': cli_res['traversal_refused_exit'],
        'cli_over_rc': cli_res['overwrite_refused_exit'],
        'xml_ev': xml_ev,
        'cold_warm': cold_warm,
        'v1_mismatches': len(v1_mismatches),
        'raw_pdf_diffs': len(raw_pdf_diffs),
        'prior_docs_diffs': len(docs_diffs),
        'prior_reports_diffs': len(prior_report_diffs),
        'frozen_diffs': len(frozen_diffs),
        'pyc_exact': pyc_after == preflight['pyc_paths'],
    }, indent=2))
    ok = (
        pt.returncode == 0
        and all(v == 0 for v in js_results.values())
        and cli_res['metrica_pass_exit'] == 0
        and cli_res['synthetic_fail_exit'] != 0
        and cli_res['traversal_refused_exit'] != 0
        and cli_res['overwrite_refused_exit'] != 0
        and len(v1_missing) == 0
        and len(v1_mismatches) == 0
        and len(raw_pdf_diffs) == 0
        and len(docs_diffs) == 0
        and len(prior_report_diffs) == 0
        and len(frozen_diffs) == 0
        and pyc_after == preflight['pyc_paths']
        and git_head == preflight['git_head']
    )
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
