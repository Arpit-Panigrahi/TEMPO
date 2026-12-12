"""Bounded Windows CPU experiment using the existing synthetic fixture and TestClient."""

import argparse
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[4]
BUDGETS_MS = {"manifest": 100, "episode": 150, "pitch_control": 250, "scenario": 2500}
SAMPLES_PER_BATCH = 10
WORKER_TIME_S = 25
LOAD_CODE = """
import ctypes, hashlib, pathlib, sys, time
from ctypes import wintypes

ready_file, duration = sys.argv[1:]
block = bytes(65536)
kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.GetCurrentProcess.restype = wintypes.HANDLE
kernel.GetProcessAffinityMask.argtypes = [
    wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)
]
process_mask, system_mask = ctypes.c_size_t(), ctypes.c_size_t()
if not kernel.GetProcessAffinityMask(kernel.GetCurrentProcess(), ctypes.byref(process_mask), ctypes.byref(system_mask)):
    raise ctypes.WinError(ctypes.get_last_error())
marker = pathlib.Path(ready_file)
pending = marker.with_suffix(".pending")
pending.write_text(str(process_mask.value), encoding="ascii")
pending.replace(marker)
deadline = time.monotonic() + float(duration)
while time.monotonic() < deadline:
    hashlib.sha256(block).digest()
"""


def affinity_api():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessAffinityMask.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)
    ]
    kernel.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    return kernel


@contextmanager
def four_cpu_affinity():
    kernel = affinity_api()
    handle = kernel.GetCurrentProcess()
    process_mask, system_mask = ctypes.c_size_t(), ctypes.c_size_t()
    if not kernel.GetProcessAffinityMask(handle, ctypes.byref(process_mask), ctypes.byref(system_mask)):
        raise ctypes.WinError(ctypes.get_last_error())
    cpus = [cpu for cpu in range(64) if process_mask.value & (1 << cpu)][:4]
    if len(cpus) < 4:
        raise RuntimeError("Four logical CPUs are required for this experiment")
    if not kernel.SetProcessAffinityMask(handle, sum(1 << cpu for cpu in cpus)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield cpus
    finally:
        if not kernel.SetProcessAffinityMask(handle, process_mask.value):
            raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def competing_workers(count, work_dir):
    with ExitStack() as cleanup:
        workers = []
        for index in range(count):
            ready = work_dir / f"ready-{index}"
            ready.unlink(missing_ok=True)
            worker = subprocess.Popen(
                [sys.executable, "-I", "-B", "-c", LOAD_CODE, str(ready), str(WORKER_TIME_S)]
            )
            cleanup.callback(stop_worker, worker)
            workers.append((worker, ready))
        deadline = time.monotonic() + 8
        while not all(ready.exists() for _, ready in workers):
            if time.monotonic() > deadline or any(proc.poll() is not None for proc, _ in workers):
                raise RuntimeError("CPU workers did not start")
            time.sleep(0.01)
        yield [int(ready.read_text(encoding="ascii")) for _, ready in workers]
        if any(proc.poll() is not None for proc, _ in workers):
            raise RuntimeError("CPU worker exited before measurement completed")


def stop_worker(worker):
    if worker.poll() is None:
        worker.terminate()
    worker.wait(timeout=5)


def measured_request(client, method, url, payload=None):
    start_wall, start_cpu = time.perf_counter(), time.process_time()
    response = client.request(method, url, json=payload)
    wall_ms = (time.perf_counter() - start_wall) * 1000
    cpu_ms = (time.process_time() - start_cpu) * 1000
    assert response.status_code == 200, (method, url, response.status_code, response.text[:240])
    return response, {"wall_ms": round(wall_ms, 3), "process_cpu_ms": round(cpu_ms, 3)}


def cold_warm_sweep(client):
    timings = {}

    def measure(name, method, url, payload=None):
        cold, cold_timing = measured_request(client, method, url, payload)
        warm, warm_timing = measured_request(client, method, url, payload)
        assert cold.json() == warm.json(), name
        timings[name] = {"cold": cold_timing, "warm": warm_timing, "response_bytes": len(warm.content)}
        return warm.json()

    episodes = measure("manifest", "GET", "/api/episodes")["episodes"]
    episode_id = episodes[1]["id"]
    episode_url = f"/api/episode/{episode_id}"
    ep = measure("episode", "GET", episode_url)
    measure("pitch_control", "GET", f"/api/pitch_control/{episode_id}/{ep['domino_frame_idx']}")
    measure("tactical_state", "GET", f"/api/tactical_state/{episode_id}")
    measure("prospective_domino", "GET", f"/api/prospective_domino/{episode_id}")
    measure("readiness", "GET", "/api/evaluation/readiness")
    measure("scenario", "POST", "/api/scenarios/evaluate", {
        "episode_id": episode_id,
        "match_id": ep["meta"]["match_id"],
        "period": ep["meta"]["period"],
        "intervention_frame_idx": ep["domino_frame_idx"],
        "intervention_source_frame_id": ep["domino_source_frame_id"],
        "feature_mode": "retrospective_centered",
        "intervention": {
            "player_id": ep["causal_defender_player_id"],
            "action_type": "reactive_target_position",
            "target_xy_m": [86.0, 34.0],
            "coordinate_frame": "normalized_attack_ltr",
            "reactive_policy": "reactive_balanced_cover",
        },
    })
    return episode_url, timings, {
        "frames": ep["total_frames"],
        "home_roster_size": len(ep["home_jerseys"]),
        "away_roster_size": len(ep["away_jerseys"]),
    }


def quantiles(values):
    ordered = sorted(values)
    return {
        "p50": round(statistics.median(ordered), 3),
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "max": ordered[-1],
    }


def episode_batches(client, url, expected, work_dir, unrestricted_load):
    import fastapi.routing as routing

    encoder = routing.jsonable_encoder
    expected_package_id = expected.json()["episode_id"]
    timings = {mode: [] for mode in ("standalone", "four_cpu_control", "four_cpu_contention", "four_cpu_encoder_bypass")}
    masks = {}

    def collect(mode):
        batch = []
        for _ in range(SAMPLES_PER_BATCH):
            actual, timing = measured_request(client, "GET", url)
            assert actual.content == expected.content
            assert actual.headers["content-type"] == expected.headers["content-type"]
            batch.append(timing)
        timings[mode].append(batch)

    def bypass_known_package(value, *args, **kwargs):
        if isinstance(value, dict) and value.get("episode_id") == expected_package_id:
            return value
        return encoder(value, *args, **kwargs)

    collect("standalone")
    if unrestricted_load:
        timings["unrestricted_four_workers"] = []
        with competing_workers(4, work_dir) as masks["unrestricted_four_workers"]:
            collect("unrestricted_four_workers")
    with four_cpu_affinity() as cpus:
        masks["four_cpu_contention"] = []
        for modes in [("four_cpu_contention", "four_cpu_encoder_bypass"),
                      ("four_cpu_encoder_bypass", "four_cpu_contention")]:
            collect("four_cpu_control")
            with competing_workers(len(cpus), work_dir) as worker_masks:
                assert worker_masks == [sum(1 << cpu for cpu in cpus)] * len(cpus), worker_masks
                masks["four_cpu_contention"].append(worker_masks)
                for mode in modes:
                    if mode == "four_cpu_encoder_bypass":
                        with patch.object(routing, "jsonable_encoder", bypass_known_package):
                            collect(mode)
                    else:
                        collect(mode)
    collect("standalone")
    return cpus, masks, timings


def serialization_split(client, url):
    import fastapi.routing as routing
    from starlette.responses import JSONResponse

    original_encode, original_render = routing.jsonable_encoder, JSONResponse.render
    timings = {"encoder": [], "render": []}

    def record_call(name, implementation, *args, **kwargs):
        start_wall, start_cpu = time.perf_counter(), time.thread_time()
        result = implementation(*args, **kwargs)
        timings[name].append({
            "wall_ms": round((time.perf_counter() - start_wall) * 1000, 3),
            "thread_cpu_ms": round((time.thread_time() - start_cpu) * 1000, 3),
        })
        return result

    def encode(*args, **kwargs):
        return record_call("encoder", original_encode, *args, **kwargs)

    def render(self, *args, **kwargs):
        return record_call("render", original_render, self, *args, **kwargs)

    with patch.object(routing, "jsonable_encoder", encode), patch.object(JSONResponse, "render", render):
        for _ in range(8):
            measured_request(client, "GET", url)
    assert all(len(values) == 8 for values in timings.values())
    return timings


def run(work_dir, unrestricted_load):
    # Keep imports off the default .env path and block provider credentials.
    os.environ["TEMPO_ENV_FILE"] = str(work_dir / "absent-settings")
    os.environ["TEMPO_ADMIN_KEY"] = "synthetic-test-only"
    os.environ.pop("GEMINI_API_KEY", None)
    os.environ.pop("GOOGLE_API_KEY", None)
    sys.path[:0] = [str(ROOT), str(ROOT / "src")]

    import fastapi
    import httpx
    from fastapi.testclient import TestClient
    from tests.synthetic_fixture import create_synthetic_metrica_dir
    import app.server as server
    from tempo.data.episode_catalog import EpisodeCatalog

    synthetic = create_synthetic_metrica_dir(work_dir / "synthetic")
    with patch.object(server, "catalog", EpisodeCatalog(str(synthetic))):
        client = TestClient(server.app)
        url, sweep, shape = cold_warm_sweep(client)
        expected, _ = measured_request(client, "GET", url)
        cpus, masks, timings = episode_batches(client, url, expected, work_dir, unrestricted_load)
        split = serialization_split(client, url)

    summaries = {}
    for mode, batches in timings.items():
        samples = [sample for batch in batches for sample in batch]
        summaries[mode] = {
            "n": len(samples),
            "wall_ms": quantiles([sample["wall_ms"] for sample in samples]),
            "process_cpu_ms": quantiles([sample["process_cpu_ms"] for sample in samples]),
            "at_or_above_episode_gate": sum(sample["wall_ms"] >= BUDGETS_MS["episode"] for sample in samples),
        }
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "fastapi": fastapi.__version__,
        "httpx": httpx.__version__,
        "host_logical_cpus": os.cpu_count(),
        "shared_logical_cpu_indices": cpus,
        "observed_worker_affinity_masks": masks,
        "workers": len(cpus),
        "worker_time_limit_s": WORKER_TIME_S,
        "synthetic_shape": shape,
        "sweep": sweep,
        "workstation_warm_budgets_ms": BUDGETS_MS,
        "sweep_budget_passes": all(sweep[name]["warm"]["wall_ms"] < budget for name, budget in BUDGETS_MS.items()),
        "episode_summaries": summaries,
        "episode_samples": timings,
        "serialization_split": split,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--unrestricted-load", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="tempo-synthetic-059-") as directory:
        result = run(Path(directory), args.unrestricted_load)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
