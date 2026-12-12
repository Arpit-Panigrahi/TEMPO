"""Loopback-only runner for TEMPO V2 factual replay API: python -B -m v2.api."""
from __future__ import annotations

import argparse
import uvicorn

from v2.api.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description='Run TEMPO V2 factual replay API (loopback only).')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8020)
    args = parser.parse_args()
    if args.host not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('Loopback host required (127.0.0.1, localhost, or ::1)')
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level='warning')


if __name__ == '__main__':
    main()
