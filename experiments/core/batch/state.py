"""Persistent batch state: what is done, written atomically so a kill never leaves it half-written.

``state.json`` records each module's completed stages (per match where it applies) and the freeze
fingerprint the run started with; stage outputs are pickles under ``artifacts/<module>/``. Both are
written to a temporary file and moved into place (``os.replace``), so after a kill or a sleep the
runner resumes from the last completed unit and never trusts a torn file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import pickle
import time
from typing import Any, Dict, Optional


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.tmp{os.getpid()}')
    with open(tmp, 'wb') as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode('utf-8'))


class State:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'state.json'
        self.data: Dict[str, Any] = (json.loads(self.path.read_text(encoding='utf-8'))
                                     if self.path.exists() else {'modules': {}, 'created': time.strftime('%Y-%m-%d %H:%M:%S')})

    def save(self) -> None:
        self.data['saved'] = time.strftime('%Y-%m-%d %H:%M:%S')
        atomic_write_text(self.path, json.dumps(self.data, indent=1, default=str))

    def module(self, name: str) -> Dict[str, Any]:
        return self.data['modules'].setdefault(name, {'stages': {}})

    def done(self, module: str, stage: str, match: Optional[str] = None) -> bool:
        st = self.module(module)['stages'].get(stage)
        if match is None:
            return st is True or (isinstance(st, dict) and st.get('__all__') is True)
        return isinstance(st, dict) and st.get(match) is True

    def mark(self, module: str, stage: str, match: Optional[str] = None) -> None:
        stages = self.module(module)['stages']
        if match is None:
            stages[stage] = True
        else:
            stages.setdefault(stage, {})[match] = True
        self.save()

    def count(self, module: str, stage: str) -> int:
        st = self.module(module)['stages'].get(stage)
        return sum(1 for k, v in st.items() if v is True and k != '__all__') if isinstance(st, dict) else 0

    def reset_module(self, name: str) -> None:
        self.data['modules'][name] = {'stages': {}}
        self.save()

    # ------------------------------------------------------------------ artifacts ---
    def artifact_path(self, module: str, stage: str, match: Optional[str] = None) -> Path:
        return self.root / 'artifacts' / module / (f'{stage}_{match}.pkl' if match else f'{stage}.pkl')

    def put(self, module: str, stage: str, obj: Any, match: Optional[str] = None) -> None:
        atomic_write_bytes(self.artifact_path(module, stage, match), pickle.dumps((self.module(module)['manifest_hash'], obj), protocol=pickle.HIGHEST_PROTOCOL))

    def get(self, module: str, stage: str, match: Optional[str] = None) -> Any:
        with open(self.artifact_path(module, stage, match), 'rb') as fh:
            manifest, obj = pickle.load(fh)
        if manifest != self.module(module)['manifest_hash']:
            raise ValueError(f'stale artifact: {module} {stage} {match}')
        return obj
