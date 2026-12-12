"""Run only localized tests; logs and return codes are exclusive and never overwritten."""
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parent
    out = root / sys.argv[1]
    out.mkdir(exist_ok=False)
    command = [sys.executable, "-B", "-m", "pytest", str(root / "test_events_042.py"), str(root / "test_runtime_042.py"), str(root / "test_reconstruction_042.py"), "-q", "-p", "no:cacheprovider", "--basetemp=" + str(out / "tmp")]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    (out / "pytest.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
    (out / "exit.json").write_text(json.dumps({"command":command, "exit":result.returncode}, indent=2))
    print(result.stdout + result.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
