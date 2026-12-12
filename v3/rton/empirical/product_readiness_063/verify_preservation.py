"""Verify code, reports and archives using the retained preservation manifests."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
EMP = HERE.parent
OLD = EMP / "product_readiness_062"


def load(path):
    return json.loads(path.read_bytes())


def check(base, manifest):
    for name, digest in manifest.items():
        path = (base / name).resolve()
        assert path.is_relative_to(ROOT) and sha256(path.read_bytes()).hexdigest() == digest, name
    return len(manifest)


def main():
    inventory = load(ROOT / "v3/rton/acceptance/final_036_v2/inventory.json")["expected"]
    pins = {k: v for group in ("protected", "historical", "oracle")
            for k, v in inventory[group].items() if k.endswith((".py", ".md"))
            and k.split("/")[0] in {"v2", "v3", "src", "app"}
            and not set(k.split("/")[:-1]) & {"data", "cache", ".git", "__pycache__"}}
    assert len(pins) == 91
    old = load(OLD / "codex_checks/preservation_final.json")
    files = load(OLD / "successor_mapping_r2.json")["files"]
    ready = load(OLD / "READY_062.json")["files_sha256"]
    checks = {
        "scientific_pins": check(ROOT, pins),
        "reports": check(ROOT, old["retained_report_hashes"]),
        "seals": check(ROOT, old["seals"]),
        "062_ready": check(OLD, ready),
        "062_live": check(ROOT, {k: v["live_sha256"] for k, v in files.items()}),
        "062_archive": check(OLD, {v["final_archive"]["path"]: v["final_archive"]["sha256"] for v in files.values()}),
        "060_archive": check(EMP / "product_readiness_060", old["060_original_archive_files"]),
        "057_code": check(EMP / "phase2_057/source", old["057_source_code_files"]),
        "063_before": check(HERE, {"before/matches.html": files["app/static/matches.html"]["live_sha256"]}),
    }
    print(json.dumps(checks, indent=2))


if __name__ == "__main__":
    main()
