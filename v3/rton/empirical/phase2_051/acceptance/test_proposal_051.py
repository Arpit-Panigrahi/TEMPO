from dataclasses import asdict

import pytest

from v3.rton.empirical.phase2_050.model import model_050 as m
from v3.rton.empirical.phase2_050.model.test_model_050 import sample
from v3.rton.empirical.phase2_051.acceptance.proposal_051 import approve, verify_marker


@pytest.fixture(scope="module")
def proposal():
    prefix, source = sample(kind=m.REAL_KIND)
    validated = m.validate_prefix(prefix, source)
    bundle = m.build_bundle(validated, "2/5", checkpoint=lambda: None)
    return prefix, source, bundle.world_json, bundle.candidate_json, m.digest(validated.prefix_json)


def issue(proposal, **kwargs):
    prefix, source, world, candidate, frozen = proposal
    return approve(prefix, source, world, candidate, frozen, "2/5",
                   **{"now": 50, "expires_at": 60, **kwargs})


def test_approval_is_exact_model_binding(proposal):
    approval = m.json.loads(issue(proposal))
    assert approval["source"] == asdict(proposal[1])
    assert approval["world_sha256"] == m.digest(proposal[2])
    assert approval["candidate_sha256"] == m.digest(proposal[3])
    assert approval["max_pair_checks"] == 576
    assert approval["max_block_checks"] == 1152


@pytest.mark.parametrize("index,replacement", [
    (0, lambda prefix: {**prefix, "frames": prefix["frames"][:-1]}),
    (1, lambda src: m.SourceBinding(m.REAL_KIND, m.REAL_MATCH, "d"*64, "b"*64, "c"*64)),
    (2, lambda world: world + " "),
    (3, lambda candidate: candidate.replace('"retained_count":', '"retained_count":9')),
    (4, lambda _: "a"*64),
])
def test_tampering_denied(proposal, index, replacement):
    values = [replacement(value) if i == index else value for i, value in enumerate(proposal)]
    with pytest.raises(ValueError):
        issue(values)


def test_bad_expiry_denied(proposal):
    with pytest.raises(ValueError):
        issue(proposal, expires_at=111)


def test_marker_rejects_unsealed_and_escape(tmp_path):
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import encode, digest

    folder = tmp_path / "pilot"
    folder.mkdir()
    marker = folder / "READY_051.json"
    item = folder / "pilot.py"
    item.write_bytes(b"test")
    record = {"status": "READY", "files_sha256": {item.name: digest(b"test")}}
    marker.write_bytes(encode(record))
    assert verify_marker(marker)[0] == record
    extra = folder / "extra.py"
    extra.touch()
    with pytest.raises(ValueError):
        verify_marker(marker)
    record["files_sha256"]["../escape"] = digest(b"")
    marker.write_bytes(encode(record))
    with pytest.raises(ValueError):
        verify_marker(marker)

def test_cvc_receipt_and_source_key(proposal):
    from v3.rton.empirical.phase2_051.acceptance.proposal_051 import verify_receipt

    prefix = proposal[0]
    frames = prefix["frames"]
    rows = [[1, frame["source_frame_id"], i * 40_000, "a" * 64, 900]
            for i, frame in enumerate(frames)]
    receipt = {"rows": rows, "logical_bytes": 7200, "session_logical_bytes": 8100}
    assert verify_receipt(prefix, receipt, [1, 280_000, 907]) == 7200
    for altered in [
        {**receipt, "logical_bytes": 7201},
        {**receipt, "rows": [*rows[:-1], [1, 908, 320_000, "a" * 64, 900]]},
    ]:
        with pytest.raises(ValueError):
            verify_receipt(prefix, altered, [1, 280_000, 907])


def test_selection_denominator():
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import Anchor, freeze_selection
    from v3.rton.empirical.phase2_051.acceptance.proposal_051 import verify_selection

    anchors = [Anchor(1, i * 5_000_000, 100 + i) for i in range(22)]
    selection = freeze_selection(m.REAL_MATCH, anchors, lambda _: ("eligible", 50, "b" * 64))
    selection.update(nominal_grid_count=23, missing_snaps=[[1, 110_000_000]])
    assert len(verify_selection(selection, expected_candidates=anchors)) == 10
    for change in [{"checked": 21}, {"logical_bytes": 1099}, {"reserve": []}, {"complete": False}]:
        with pytest.raises(ValueError):
            verify_selection({**selection, **change}, expected_candidates=anchors)


def test_reject_valid_hash_over_wrong_ball_path(proposal):
    from v3.rton.empirical.phase2_051.acceptance.proposal_051 import verify_plans

    world, candidate = map(m.json.loads, proposal[2:4])
    assert candidate["plans"]
    verify_plans(world, candidate)
    candidate["plans"][0]["ball_path"][-1][1] = "50/1"
    candidate["plans"][0]["id"] = m.compute_plan_id(candidate["plans"][0])
    with pytest.raises(ValueError, match="PLAN_PATH"):
        verify_plans(world, candidate)



def test_exchange_denies_wrong_admission_or_receipt(proposal):
    from v3.rton.empirical.phase2_050.pilot.protocol_050 import digest, encode
    from v3.rton.empirical.phase2_051.acceptance.proposal_051 import approve_request

    prefix, source, world, candidate, prefix_sha = proposal
    anchor = [1, 280_000, 907]
    receipt = {"rows": [[1, 900 + i, i * 40_000, "a" * 64, 100] for i in range(8)],
               "logical_bytes": 800, "session_logical_bytes": 800}
    request = {
        "schema": "rton.empirical.pilot_proposal.v051", "run_id": "1" * 32, "anchor": anchor,
        "rank_sha256": "d" * 64, "admission_sha256": "e" * 64, "selection_sha256": "f" * 64,
        "prefix_sha256": prefix_sha, "prefix": prefix, "prefix_receipt": receipt,
        "prefix_receipt_sha256": digest(encode(receipt)), "horizon_s": "2/5", "world_json": world,
        "candidate_json": candidate, "max_pair_checks": 576, "max_block_checks": 1152,
        "deadline_monotonic": 109.0,
    }
    record = {"rank_sha256": "d" * 64, "anchor": anchor, "prefix_sha256": prefix_sha}
    def response(value):
        return approve_request(encode(value), source, record, receipt,
                               admission_sha256="e" * 64, selection_sha256="f" * 64,
                               now=200, monotonic_now=100)
    approval = response(request)
    assert approval["request_sha256"] == digest(encode(request))
    assert m.json.loads(approval["approval_json"])["expires_at"] == 209
    for altered in [
        {"admission_sha256": "0" * 64}, {"max_pair_checks": 575}, {"deadline_monotonic": 99},
        {"prefix_receipt_sha256": "0" * 64}, {"anchor": [1, 280_000, 908]},
    ]:
        with pytest.raises(ValueError):
            response({**request, **altered})
