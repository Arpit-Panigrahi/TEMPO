"""Import isolation: no feature / moment / option code can reach outcome code (statically or at runtime)."""
from pathlib import Path

from experiments.core.config import REPO_ROOT
from experiments.core.guards import isolation as Iso

CORE = REPO_ROOT / 'experiments' / 'core'
OUTCOME_FREE = [CORE / f for f in ('config.py', 'tracking.py', 'possession.py', 'moments.py', 'lock.py')] + \
    sorted((CORE / 'features').glob('*.py')) + sorted((CORE / 'options').glob('*.py'))
MODULE_FEATURES = list((REPO_ROOT / 'experiments' / 'modules').glob('*/features.py'))
RUNTIME = ['experiments.core.moments', 'experiments.core.possession', 'experiments.core.tracking',
           'experiments.core.features', 'experiments.core.features.baseline', 'experiments.core.features.structure',
           'experiments.core.features.pressure', 'experiments.core.features.rton', 'experiments.core.features.openness',
           'experiments.core.options.cache', 'experiments.core.options.demand', 'experiments.core.options.compute',
           'experiments.core.options.migrate', 'experiments.modules.p6_breakdowns.features',
           'experiments.modules._template.features']


def test_feature_code_never_imports_outcome_code_statically():
    files = OUTCOME_FREE + MODULE_FEATURES
    assert len(files) > 15 and all(Path(f).exists() for f in files)
    assert Iso.static_violations(files) == {}


def test_feature_code_never_loads_outcome_code_at_runtime():
    assert Iso.runtime_violations(RUNTIME) == []


def test_the_checks_catch_a_violation(tmp_path):
    bad = tmp_path / 'features.py'
    bad.write_text('from experiments.core.outcomes import labels\nx = E.load_events\n', encoding='utf-8')
    v = Iso.static_violations([bad])
    assert set(v[str(bad)]) >= {'experiments.core.outcomes', 'load_events'}
    assert 'import experiments.core.outcomes' in Iso.runtime_violations(['experiments.core.outcomes.labels'])

def test_lazy_transitive_and_legacy_loader(tmp_path):
    feature = tmp_path / 'features.py'
    feature.write_text('from helper import fetch\n')
    helper = tmp_path / 'helper.py'
    for source in ("def fetch():\n import importlib\n return importlib.import_module('experiments.p5_pressing.outcomes')",
                   "from experiments.p3_pass_robustness.extract import load_passes as fetch"):
        helper.write_text(source)
        assert Iso.static_violations([feature], tmp_path)
