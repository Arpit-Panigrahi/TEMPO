"""Content identities for resumable stages, including the module's declared inputs."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess

from ..config import REPO_ROOT
from ..guards.freeze import DEFAULT_DEPENDENCIES


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def file_hash(path):
    with Path(path).open('rb') as stream:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
        return checksum.hexdigest()


def run_identity(queue, module, frozen):
    queue_fields = asdict(queue)
    queue_fields.pop('source')
    revision = subprocess.check_output(['git', '-C', str(module.repo), 'rev-parse', 'HEAD'], text=True).strip()
    config = module.option_config.hash if module.option_config else None
    if queue.mode == 'dev':
        sources = [REPO_ROOT / d for d in DEFAULT_DEPENDENCIES] + [Path(module.code_dir)]
        files = {p for d in sources for p in ([d] if d.is_file() else d.rglob('*.py'))}
        files.update(module.freeze_paths)
        frozen = {str(p): file_hash(p) for p in files}
    return digest({'version': 2, 'queue': queue_fields, 'module': module.name, 'revision': revision,
                   'config': config, 'frozen': frozen,
                   'data': {mid: module.input_checksums(mid) for mid in queue.matches}})
