#!/usr/bin/env python3
"""
TEMPO Tactical Studio Launcher.
Starts the FastAPI application and provides instant access to the interactive studio.
Usage:
    python3 run_studio.py
"""

import os
import socket
import sys
from pathlib import Path

# Add src and root to python path
ROOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR))

import uvicorn
from app.server import app


def is_port_in_use(host: str, port: int) -> bool:
    """Check if the specified host and port are already bound."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.settimeout(0.5)
            s.bind((host, port))
            return False
        except OSError:
            return True


def main():
    host = os.getenv("TEMPO_HOST", "127.0.0.1")
    port = int(os.getenv("TEMPO_PORT", "8000"))

    print("=" * 72)
    print("  TEMPO: Tactical Emergence & Multi-Agent Predictive Orchestrator")
    print("  Booting Tactical Studio Web Application...")
    print("=" * 72)
    print("  • Server:       Uvicorn ASGI Engine")
    print(f"  • Local URL:    http://{host}:{port}")
    print("  • Dataset:      Metrica Sports Game 1 (25 FPS Optical Tracking)")
    print("  • Physics:      Fastest-arrival logistic pitch control baseline (uncalibrated defaults)")
    print("=" * 72)

    if is_port_in_use(host, port):
        print(f"\n[!] Notice: Port {port} on {host} is currently occupied.")
        print(f"    Another instance of TEMPO Tactical Studio or another service may already be running.")
        print(f"    To run on an alternate port, pass TEMPO_PORT in the environment:")
        print(f"      $env:TEMPO_PORT=\"{port + 1}\"; python run_studio.py  (PowerShell)")
        print(f"      TEMPO_PORT={port + 1} python3 run_studio.py          (Bash)")
        print(f"    Or terminate the existing process using port {port} before launching.\n")
        sys.exit(1)

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="info"
    )


if __name__ == "__main__":
    main()
