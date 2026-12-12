"""Owned focused test runner; records dependencies around one subprocess."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

root=Path('v3/rton/baselines/evidence_034')
if (root/'versioned-run.json').exists() or (root/'versioned.txt').exists():
    raise SystemExit('Evidence already exists; use a new versioned runner/output path.')
pre=json.loads((root/'pre.json').read_text())
paths=[r['path'] for r in pre['dependencies']]
def hashes():
    return {p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in paths}
command=[sys.executable,'-B','-m','pytest','-p','no:cacheprovider','-c',
         'v3/rton/baselines/pytest.ini','--noconftest',
         '--basetemp=v3/rton/baselines/evidence_034/tmp-versioned',
         'v3/rton/baselines/test_comparator.py',
         'v3/rton/baselines/test_production_adapter.py',
         'v3/rton/baselines/test_regressions_034.py']
before=hashes()
run=subprocess.run(command,capture_output=True,text=True,
                   env={**os.environ,'PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1'})
after=hashes()
(root/'versioned.txt').write_text(run.stdout+run.stderr)
(root/'versioned-run.json').write_text(json.dumps(dict(command=command,exit_code=run.returncode,
    before=before,after=after,changed=[p for p in paths if before[p]!=after[p]]),indent=2))
print(run.stdout[-300:]); print('exit',run.returncode,'changed',[p for p in paths if before[p]!=after[p]])
sys.exit(run.returncode)
