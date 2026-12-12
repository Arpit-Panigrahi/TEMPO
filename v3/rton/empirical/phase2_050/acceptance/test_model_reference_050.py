"""Review a separately constructed exact model proposal against frozen evaluators."""
import hashlib
import json
from dataclasses import asdict, replace
from fractions import Fraction

import pytest

from seals_050 import PHASE, verify
from v3.rton.baselines.production_adapter import compare_production
from v3.rton.integration.certified_v1_1 import evaluate_network


def rational(value):
    value = Fraction(value)
    return f"{value.numerator}/{value.denominator}"


@pytest.fixture
def model():
    report = verify(PHASE / "model" / "READY_050.json")
    assert report["status"] == "PASS", report
    from v3.rton.empirical.phase2_050.model import model_050
    return model_050


def prefix_fixture(model):
    source = model.SourceBinding("synthetic_fixture", "synthetic_independent",
                                 "a" * 64, "b" * 64, "c" * 64)
    roster = {f"{team}{i:02}": team for team in ("home", "away") for i in range(11)}
    frames = []
    for i in range(8):
        holder_x = Fraction(i - 7, 25) + Fraction(1, 200)
        positions = {
            f"{team}{j:02}": [rational(j * 2), "20/1" if team == "away" else "0/1"]
            for team in ("home", "away") for j in range(11)
        } | {"home00": [rational(holder_x), "0/1"]}
        frames.append({
            "period": 2, "source_frame_id": 1210 + i * 2, "t_s": rational(Fraction(i, 25)),
            "players": positions, "ball": {"xyz": [rational(holder_x), "0/1", "3/10"],
                                            "active": True, "conflict": False},
        })
    return {
        "schema_version": "rton.empirical.model_prefix.v050", "source": asdict(source),
        "context": dict(model.CONTEXT), "roster": roster, "frames": frames,
        "cutoff": {key: frames[-1][key] for key in ("period", "source_frame_id", "t_s")},
    }, source


def test_exact_model_and_frozen_reference(model):
    prefix, source = prefix_fixture(model)
    validated = model.validate_prefix(prefix, source)
    assert validated.holder_id == "home00"
    proposals = model.build_bundle(validated, "2/5")
    world = json.loads(proposals.world_json)
    assert world["nominal_states"]["home00"] == {
        "x_m": "0/1", "y_m": "0/1", "vx_mps": "1/1", "vy_mps": "0/1",
    }
    provenance = world["provenance"]
    assert provenance["estimator_sample_times"] == {"t0_s": "2/25", "t1_s": "7/25", "dt_s": "1/5"}
    assert provenance["quantization"]["coordinate_bound_m"] == "7/1000"
    assert len(world["worlds"]) == 9
    for scenario in world["worlds"]:
        assert scenario["player_paths"]["home00"] == [["0/1", "0/1", "0/1"], ["2/5", "2/5", "0/1"]]
        assert len(scenario["player_paths"]) == 22
        paths = scenario["player_paths"]
        for endpoint in (0, 1):
            a = paths["away00"][endpoint]
            b = paths["away03"][endpoint]
            assert Fraction(b[1]) - Fraction(a[1]) == 6
            assert b[2] == a[2]

    approval = model.approval_payload(proposals, issued_at=1, expires_at=100)
    trusted = hashlib.sha256(approval.encode() if isinstance(approval, str) else approval).hexdigest()
    matched = model.evaluate(proposals, approval, trusted_approval_sha256=trusted, now=2)
    plans = json.loads(proposals.candidate_json)["plans"]
    assert 0 < len(plans) <= 40
    assert matched["joint"] == evaluate_network(plans, world["worlds"], world["config"])
    assert matched["baseline"] == compare_production(
        plans, world["worlds"], world["config"], max_pair_checks=576, max_block_checks=1152,
    )
    with pytest.raises(ValueError):
        model.evaluate(replace(proposals, candidate_json=proposals.candidate_json + " "),
                       approval, trusted_approval_sha256=trusted, now=2)


def test_real_match_relabel_is_rejected(model):
    prefix, source = prefix_fixture(model)
    relabel = replace(source, match_id="DFL-MAT-J03WMX")
    with pytest.raises(ValueError, match="SOURCE_KIND_MATCH"):
        model.validate_prefix({**prefix, "source": asdict(relabel)}, relabel)
