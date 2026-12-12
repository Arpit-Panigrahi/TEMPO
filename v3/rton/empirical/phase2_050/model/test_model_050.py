from dataclasses import asdict, replace

import pytest

from v3.rton.empirical.phase2_050.model import model_050 as m


def sample(*, kind="synthetic_fixture", far=False):
    match = "fixture050" if kind == "synthetic_fixture" else "DFL-MAT-J03WMX"
    source = m.SourceBinding(kind, match, "a" * 64, "b" * 64, "c" * 64)
    roster = {f"{team}{i:02}": team for team in ("home", "away") for i in range(11)}
    positions = {
        f"{team}{i:02}": [f"{i * (10 if far else 1)}/1", "20/1" if team == "away" else "0/1"]
        for team in ("home", "away") for i in range(11)
    }
    frames = [
        {"period": 1, "source_frame_id": 900 + i, "t_s": m.fmt(m.F(i, 25)),
         "players": {key: xy.copy() for key, xy in positions.items()},
         "ball": {"xyz": ["0/1", "0/1", "0/1"], "active": True, "conflict": False}}
        for i in range(8)
    ]
    return {
        "schema_version": m.PREFIX_SCHEMA, "source": asdict(source), "context": dict(m.CONTEXT),
        "roster": roster, "frames": frames,
        "cutoff": {k: frames[-1][k] for k in ("period", "source_frame_id", "t_s")},
    }, source


@pytest.mark.parametrize("change", [
    lambda p: p.update(events=[]),
    lambda p: p["frames"][0].update(source_frame_id=1000),
    lambda p: p["frames"][0].update(t_s="99/1"),
    lambda p: p["frames"][0].update(period=2),
    lambda p: p["frames"][0]["players"].pop("away00"),
    lambda p: p["frames"][0]["players"].update(away00=[float("nan"), "0/1"]),
    lambda p: p["frames"][-1]["players"].update(away00=["1/4", "0/1"]),
    lambda p: p["frames"][-1]["ball"].update(active=False),
    lambda p: p["frames"][-1]["ball"].update(xyz=["0/1", "0/1", "31/100"]),
    lambda p: p["context"].update(pitch_length_m="100/1"),
    lambda p: p["context"].update(attack_direction="home_positive"),
    lambda p: p["source"].update(kind="idsse_tracking_measurement"),
    lambda p: p["source"].update(match_fingerprint_sha256="d" * 64),
])
def test_fail_closed_prefix(change):
    prefix, source = sample()
    change(prefix)
    with pytest.raises(ValueError):
        m.validate_prefix(prefix, source)


def test_matched_caps_and_tamper():
    prefix, source = sample()
    bundle = m.build_bundle(m.validate_prefix(prefix, source), "2/5")
    approval = m.approval_payload(bundle, issued_at=10, expires_at=20, max_pair_checks=1, max_block_checks=0)
    trust = m.digest(approval)
    result = m.evaluate(bundle, approval, trusted_approval_sha256=trust, now=11)
    assert result["joint"]["pairs_checked"] == 1
    assert result["joint"]["capped_pairs"] > 0
    for invalid_bundle, now, digest in [
        (bundle, 20, trust), (bundle, 11, "0" * 64),
        (replace(bundle, world_json=bundle.world_json + " "), 11, trust),
    ]:
        with pytest.raises(ValueError):
            m.evaluate(invalid_bundle, approval, trusted_approval_sha256=digest, now=now)


def test_zero_plan():
    prefix, source = sample(far=True)
    bundle = m.build_bundle(m.validate_prefix(prefix, source), "2/5")
    assert m.json.loads(bundle.candidate_json)["plans"] == []

def _frozen_prefix(prefix, holder):
    from v3.rton.empirical.scenarios.test_trajectories_039 import _make_synthetic_prefix

    old = _make_synthetic_prefix()
    old["holder_id"] = holder
    old["context"]["holder_evidence"]["candidate_player_id"] = holder
    old.update(match_id=prefix["source"]["match_id"], roster=prefix["roster"],
               source_frame_id=str(prefix["cutoff"]["source_frame_id"]), cutoff_s=prefix["cutoff"]["t_s"])
    old["context"]["holder_evidence"]["candidate_team_id"] = prefix["roster"][holder]
    old["frames"] = [
        {"source_frame_id": str(row["source_frame_id"]), "period": str(row["period"]),
         "t_s": row["t_s"], "players": {
             pid: {"x_m": xy[0], "y_m": xy[1], "xy_valid": True} for pid, xy in row["players"].items()
         }, "ball": dict(zip(("x_m", "y_m", "z_m"), row["ball"]["xyz"]),
                         xy_valid=True, z_valid=True, in_play=True, conflict=False)}
        for row in prefix["frames"]
    ]
    return old


@pytest.mark.parametrize("horizon", ["2/5", "1/1", "2/1"])
def test_frozen_world_and_candidate_parity(horizon):
    from v3.rton.empirical.scenarios.candidates_040 import build_candidates
    from v3.rton.empirical.scenarios.trajectories_039 import build_worlds

    prefix, source = sample()
    for row in prefix["frames"]:
        row["players"]["home03"][0] = m.fmt(m.F(603, 200) + m.q(row["t_s"]) - m.F(7, 25))
    validated = m.validate_prefix(prefix, source)
    old_world = build_worlds(_frozen_prefix(prefix, validated.holder_id), horizon)
    assert old_world["status"] == "PROPOSALS_READY", old_world["reason_codes"]
    old_candidates = build_candidates(old_world)
    assert old_candidates["status"] == "PROPOSALS_READY", old_candidates["reason_codes"]
    bundle = m.build_bundle(validated, horizon)
    new_world, new_candidates = map(m.json.loads, (bundle.world_json, bundle.candidate_json))
    assert old_world["worlds"] == new_world["worlds"]
    assert old_world["nominal_states"] == new_world["nominal_states"]
    assert new_world["nominal_states"]["home03"]["x_m"] == "151/50"
    assert old_candidates["plans"] == new_candidates["plans"]
    for key in old_candidates["ledger"].keys() - {"exclusion_log_contract"}:
        assert old_candidates["ledger"][key] == new_candidates["ledger"][key], key
    assert old_world["schema_version"] != new_world["schema_version"]


def test_frozen_joint_and_baseline_witness():
    from v3.rton.baselines.production_adapter import compare_production
    from v3.rton.integration.certified_v1_1 import evaluate_network

    prefix, source = sample(far=True)
    positions = {
        "home00": ["0/1", "0/1"], "home01": ["18/5", "0/1"], "home02": ["36/5", "0/1"],
        "away00": ["9/5", "37/100"], "away01": ["36/5", "-13/50"], "away02": ["13/5", "1/2"],
    }
    for row in prefix["frames"]:
        row["players"].update(positions)
        row["ball"]["xyz"][0] = "1/10"
    bundle = m.build_bundle(m.validate_prefix(prefix, source), "1/1")
    world, candidate = map(m.json.loads, (bundle.world_json, bundle.candidate_json))
    plans, worlds, config = candidate["plans"], world["worlds"], world["config"]
    approval = m.approval_payload(bundle, issued_at=10, expires_at=20)
    result = m.evaluate(bundle, approval, trusted_approval_sha256=m.digest(approval), now=11)
    assert result["joint"] == evaluate_network(plans, worlds, config)
    assert result["baseline"] == compare_production(plans, worlds, config)
    relaxed_rows = result["baseline"]["plans"]
    assert any(row["joint_E"] == "INVALID" and row["relaxed_E"] == "VALID"
               and ("id", "pos_py") in row["block_witnesses"][0]
               and ("id", "pos_ny") in row["block_witnesses"][1]
               for row in relaxed_rows.values())
    assert any(
        check.get("evidence", {}).get("opponents", {}).get("away02", {}).get("distance_squared") == "1/4"
        and check["evidence"]["opponents"]["away02"]["contact"] is True
        for row in result["joint"]["plans"] for check in row["pairs"][0].get("evidence", {}).get("checks", [])
    )


@pytest.mark.parametrize("mutation", [
    lambda world: world["worlds"][1]["player_paths"].pop("away00"),
    lambda world: world["worlds"][1]["player_paths"]["home00"][0].__setitem__(1, "1/4"),
    lambda world: world["provenance"].update(inferred_from_measurements=False),
])
def test_model_approval_rejects_invalid_world_even_if_link_is_rehashed(mutation):
    prefix, source = sample()
    bundle = m.build_bundle(m.validate_prefix(prefix, source), "2/5")
    world, candidates = map(m.json.loads, (bundle.world_json, bundle.candidate_json))
    mutation(world)
    world_json = m.canonical(world)
    candidates["provenance"]["world_bundle_digest_sha256"] = m.digest(world_json)
    altered = replace(bundle, world_json=world_json, candidate_json=m.canonical(candidates))
    with pytest.raises(ValueError):
        m.approval_payload(altered, issued_at=10, expires_at=20)


def test_mocked_metadata_cannot_relabel_or_enter_real_engine_without_worker():
    prefix, source = sample(kind=m.REAL_KIND)
    validated = m.validate_prefix(prefix, source)
    with pytest.raises(ValueError, match="REAL_CANDIDATE_WORKER_CONTRACT"):
        m.build_bundle(validated, "2/5")
    bundle = m.build_bundle(validated, "2/5", checkpoint=lambda: None)
    world, candidate = map(m.json.loads, (bundle.world_json, bundle.candidate_json))
    for artifact in (world, candidate):
        assert artifact["provenance"]["source_kind"] == m.REAL_KIND
        assert artifact["provenance"]["inferred_from_measurements"] is True
        assert artifact["provenance"]["real_data_certified"] is False
    synthetic, synthetic_source = sample()
    synthetic_bundle = m.build_bundle(m.validate_prefix(synthetic, synthetic_source), "2/5")
    syn_world, syn_candidate = map(m.json.loads, (synthetic_bundle.world_json, synthetic_bundle.candidate_json))
    assert world["worlds"] == syn_world["worlds"]
    assert {p["id"] for p in candidate["plans"]} == {p["id"] for p in syn_candidate["plans"]}
    assert candidate["ledger"]["exclusion_stream_digest_sha256"] == syn_candidate["ledger"]["exclusion_stream_digest_sha256"]
    approval = m.approval_payload(bundle, issued_at=10, expires_at=20)
    with pytest.raises(ValueError, match="REAL_EVALUATION_WORKER_CONTRACT"):
        m.evaluate(bundle, approval, trusted_approval_sha256=m.digest(approval), now=11)
