"""Registry of the real matches TEMPO can load, and where their raw files live (P2).

Single source of truth shared by ``scripts/get_data.py`` (download + checksum) and
``v2.data.matches`` (load + pass tables). Raw data never lives in git; it lives under
``TEMPO_DATA_DIR`` (see :func:`data_dir`).
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from typing import Dict, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = Path(r'C:\Users\arpit\Desktop\fcie\data')
CHECKSUMS_PATH = REPO_ROOT / 'data' / 'checksums.json'

IDSSE_MIRROR = 'https://huggingface.co/datasets/pysport/idsse-data/resolve/main/'
IDSSE_MIRROR_TREE_API = 'https://huggingface.co/api/datasets/pysport/idsse-data/tree/main?recursive=true'
IDSSE_FIGSHARE_DOI = 'https://doi.org/10.6084/m9.figshare.28196177'
IDSSE_LICENSE = 'CC BY 4.0'
IDSSE_CITATION = ('Bassek, M., Rein, R., Weber, H., & Memmert, D. (2025). An integrated dataset of '
                  'spatiotemporal and event data in elite soccer. Scientific Data, 12, 195.')
METRICA_RAW = 'https://raw.githubusercontent.com/metrica-sports/sample-data/master/data/'
METRICA_REPO = 'https://github.com/metrica-sports/sample-data'
METRICA_LICENSE = 'unknown (no license file in the publisher repository)'


@dataclass(frozen=True)
class RawFile:
    relpath: str  # relative to TEMPO_DATA_DIR, forward slashes
    url: str


@dataclass(frozen=True)
class MatchSource:
    match_id: str
    provider: str  # 'idsse' | 'metrica_csv' | 'metrica_epts'
    subdir: str  # directory under TEMPO_DATA_DIR that holds the files
    files: Tuple[RawFile, ...]
    label: str
    license: str
    origin: str
    game: Optional[int] = None  # Metrica sample game number

    def directory(self, base: Optional[Path] = None) -> Path:
        return (base or data_dir()) / self.subdir

    def present(self, base: Optional[Path] = None) -> bool:
        root = base or data_dir()
        return all((root / f.relpath).is_file() for f in self.files)


_IDSSE = (
    ('DFL-MAT-J03WMX', '000001', '1. FC Köln vs FC Bayern München (2023-05-27)'),
    ('DFL-MAT-J03WN1', '000001', 'VfL Bochum 1848 vs Bayer 04 Leverkusen (2023-05-27)'),
    ('DFL-MAT-J03WOH', '000002', 'Fortuna Düsseldorf vs SSV Jahn Regensburg (2022-08-26)'),
    ('DFL-MAT-J03WOY', '000002', 'Fortuna Düsseldorf vs F.C. Hansa Rostock (2022-09-10)'),
    ('DFL-MAT-J03WPY', '000002', 'Fortuna Düsseldorf vs 1. FC Nürnberg (2022-10-15)'),
    ('DFL-MAT-J03WQQ', '000002', 'Fortuna Düsseldorf vs FC St. Pauli (2022-11-05)'),
    ('DFL-MAT-J03WR9', '000002', 'Fortuna Düsseldorf vs 1. FC Kaiserslautern (2022-11-11)'),
)


def _idsse(match_id: str, com: str, label: str) -> MatchSource:
    names = (f'DFL_02_01_matchinformation_DFL-COM-{com}_{match_id}.xml',
             f'DFL_03_02_events_raw_DFL-COM-{com}_{match_id}.xml',
             f'DFL_04_03_positions_raw_observed_DFL-COM-{com}_{match_id}.xml')
    return MatchSource(match_id, 'idsse', 'idsse',
                       tuple(RawFile(f'idsse/{n}', IDSSE_MIRROR + n) for n in names),
                       label, IDSSE_LICENSE, IDSSE_FIGSHARE_DOI)


def _metrica_csv(game: int) -> MatchSource:
    names = (f'Sample_Game_{game}_RawTrackingData_Home_Team.csv',
             f'Sample_Game_{game}_RawTrackingData_Away_Team.csv',
             f'Sample_Game_{game}_RawEventsData.csv')
    return MatchSource(f'metrica_game_{game}', 'metrica_csv', 'metrica',
                       tuple(RawFile(f'metrica/{n}', f'{METRICA_RAW}Sample_Game_{game}/{n}') for n in names),
                       f'Metrica Sample Game {game} (CSV)', METRICA_LICENSE, METRICA_REPO, game)


def _metrica_epts(game: int) -> MatchSource:
    names = (f'Sample_Game_{game}_metadata.xml',
             f'Sample_Game_{game}_tracking.txt',
             f'Sample_Game_{game}_events.json')
    return MatchSource(f'metrica_game_{game}', 'metrica_epts', 'metrica',
                       tuple(RawFile(f'metrica/{n}', f'{METRICA_RAW}Sample_Game_{game}/{n}') for n in names),
                       f'Metrica Sample Game {game} (EPTS/JSON)', METRICA_LICENSE, METRICA_REPO, game)


MATCHES: Tuple[MatchSource, ...] = (
    tuple(_idsse(*row) for row in _IDSSE)
    + (_metrica_csv(1), _metrica_csv(2), _metrica_epts(3))
)


class DataBoundaryError(ValueError):
    """A data path would land somewhere raw data must not go (for example, tracked repo files)."""


class UnverifiedInputError(ValueError):
    """A raw input file has no recorded checksum or does not match it."""


def _real(path: Path) -> Path:
    # os.path.realpath follows symlinks and, on Windows, junctions.
    return Path(os.path.realpath(path))


def _within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def check_data_dir(base: Path) -> Path:
    """Refuse a data directory inside the repository unless it is the gitignored ``data/``."""
    real, repo = _real(base), _real(REPO_ROOT)
    if _within(real, repo) and real != _real(REPO_ROOT / 'data'):
        raise DataBoundaryError(f'TEMPO_DATA_DIR {base} is inside the repository; use {REPO_ROOT / "data"} '
                                'or a directory outside the repository')
    return base


def data_dir() -> Path:
    """``TEMPO_DATA_DIR`` if set, else the workstation default, else ``<repo>/data``."""
    env = os.environ.get('TEMPO_DATA_DIR', '').strip()
    if env:
        return check_data_dir(Path(env))
    if DEFAULT_DATA_DIR.is_dir():
        return check_data_dir(DEFAULT_DATA_DIR)
    return check_data_dir(REPO_ROOT / 'data')


def safe_target(base: Path, relpath: str) -> Path:
    """The write destination for ``relpath``; refused if its real location leaves ``base``."""
    rel = Path(relpath)
    if rel.is_absolute() or '..' in rel.parts:
        raise DataBoundaryError(f'invalid relative data path {relpath!r}')
    target = base / rel
    # Resolve the deepest existing ancestor (or the file itself) so junctions/symlinks count.
    probe = target
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    real_probe = _real(probe)
    real_target = real_probe / target.relative_to(probe) if probe != target else real_probe
    if not _within(real_target, _real(base)):
        raise DataBoundaryError(f'{target} resolves to {real_target}, outside TEMPO_DATA_DIR {base}')
    return target


def load_checksums(path: Optional[Path] = None) -> Dict[str, dict]:
    p = path or CHECKSUMS_PATH
    if not p.is_file():
        return {}
    return dict(json.loads(p.read_text(encoding='utf-8')).get('files', {}))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def verify_inputs(source: 'MatchSource', base: Optional[Path] = None,
                  checksums: Optional[Dict[str, dict]] = None) -> None:
    """Hash every raw file of ``source`` and compare it with data/checksums.json before parsing."""
    root = base or data_dir()
    sums = load_checksums() if checksums is None else checksums
    for f in source.files:
        expected = (sums.get(f.relpath) or {}).get('sha256')
        if not expected:
            raise UnverifiedInputError(f'{f.relpath}: no checksum recorded in {CHECKSUMS_PATH.name}; '
                                       'run python scripts/get_data.py')
        got = sha256_file(root / f.relpath)
        if got != expected:
            raise UnverifiedInputError(f'{f.relpath}: sha256 {got} does not match recorded {expected}')


def get_source(match_id: str) -> MatchSource:
    for m in MATCHES:
        if m.match_id == match_id:
            return m
    raise KeyError(f'unknown match {match_id!r}')
