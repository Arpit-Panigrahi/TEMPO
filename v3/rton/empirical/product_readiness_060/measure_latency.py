"""Compare the pinned and successor ASGI apps using the Phase 059 CPU harness."""

import argparse
import json
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from v3.rton.empirical.product_readiness_059 import workstation_latency as harness


def measure(workdir):
    os.environ.update(TEMPO_ENV_FILE=str(workdir / "unused-settings"), TEMPO_ADMIN_KEY="synthetic-test-only")
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "TEMPO_VIDEO_DIR"):
        os.environ.pop(key, None)

    from app import server
    from fastapi.testclient import TestClient
    from tempo.data.episode_catalog import EpisodeCatalog
    from tests.synthetic_fixture import create_synthetic_metrica_dir
    from v3.rton.empirical.product_readiness_060.workstation_app import create_app

    catalog = EpisodeCatalog(str(create_synthetic_metrica_dir(workdir / "synthetic")))
    clients = {name: TestClient(app) for name, app in (("original", server.app), ("successor", create_app()))}
    samples = {}

    with patch.object(server, "catalog", catalog):
        url, sweep, shape = harness.cold_warm_sweep(clients["successor"])
        baseline, _ = harness.measured_request(clients["original"], "GET", url)

        def collect(condition, name):
            batch = []
            for _ in range(10):
                response, timing = harness.measured_request(clients[name], "GET", url)
                assert response.content == baseline.content
                assert response.headers["content-type"] == baseline.headers["content-type"]
                batch.append(timing)
            samples.setdefault(f"{condition}_{name}", []).append(batch)

        for order in (("original", "successor"), ("successor", "original")):
            for name in order:
                collect("standalone", name)
        with harness.four_cpu_affinity() as cpus:
            masks = []
            for order in (("original", "successor"), ("successor", "original")):
                with harness.competing_workers(len(cpus), workdir) as observed:
                    assert observed == [sum(1 << cpu for cpu in cpus)] * len(cpus)
                    masks.append(observed)
                    for name in order:
                        collect("contended", name)

    summaries = {}
    for mode, batches in samples.items():
        wall = [sample["wall_ms"] for batch in batches for sample in batch]
        summaries[mode] = {
            "n": len(wall),
            "wall_ms": harness.quantiles(wall),
            "at_or_above_episode_gate": sum(t >= harness.BUDGETS_MS["episode"] for t in wall),
        }
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "host_logical_cpus": os.cpu_count(),
        "shared_logical_cpu_indices": cpus,
        "worker_affinity_masks": masks,
        "worker_time_limit_s": harness.WORKER_TIME_S,
        "synthetic_shape": shape,
        "sweep": sweep,
        "sweep_budget_passes": all(
            sweep[name]["warm"]["wall_ms"] < budget for name, budget in harness.BUDGETS_MS.items()
        ),
        "budgets_ms": harness.BUDGETS_MS,
        "warm_episode": summaries,
        "samples": samples,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="tempo-060-latency-") as directory:
        results = measure(Path(directory))
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(results, file, indent=2)
        file.write("\n")
