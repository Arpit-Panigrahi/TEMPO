"""Score turnover risk with the frozen P3b model R, never in-sample.

``risk_model_064.json`` holds one leave-one-match-out fold per evaluation match and one
model fitted on all nine for the development (calibration) match. ``model_for(match)``
returns the only model allowed to score that match and refuses any model whose training
set contains it.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np

MODEL_PATH = Path(__file__).resolve().parent / 'risk_model_064.json'


class InSampleModelError(RuntimeError):
    """A model trained on the match it would score."""


@dataclass(frozen=True)
class FoldModel:
    match_id: str
    kind: str                 # 'held_out' (LOMO fold) or 'development'
    trained_on: tuple
    features: tuple
    mean: np.ndarray
    scale: np.ndarray
    coef: np.ndarray
    intercept: float
    base_rate: float          # turnover rate of this model's training rows only

    def score(self, rows: Sequence[Mapping[str, float]]) -> np.ndarray:
        if not rows:
            return np.zeros(0)
        X = np.array([[float(r[f]) for f in self.features] for r in rows], dtype=float)
        logit = ((X - self.mean) / self.scale) @ self.coef + self.intercept
        return 1.0 / (1.0 + np.exp(-logit))

    def describe(self) -> Dict[str, object]:
        return {'kind': self.kind, 'trained_on': list(self.trained_on), 'excludes': self.match_id,
                'base_rate': round(self.base_rate, 4)}


class RiskModel:
    def __init__(self, spec: Mapping[str, object]):
        self.spec = spec
        self.features = tuple(spec['features'])
        self.development_match = str(spec['development_match'])

    @classmethod
    def load(cls, path: Optional[Path] = None) -> 'RiskModel':
        return cls(json.loads(Path(path or MODEL_PATH).read_text(encoding='utf-8')))

    def evaluation_matches(self) -> List[str]:
        return sorted(self.spec['folds'])

    def model_for(self, match_id: str) -> Optional[FoldModel]:
        """The held-out fold for an evaluation match, the 9-match model for the development
        match, None for any other match. Raises if the chosen model saw the match."""
        if match_id in self.spec['folds']:
            kind, s = 'held_out', self.spec['folds'][match_id]
        elif match_id == self.development_match:
            kind, s = 'development', self.spec['development']
        else:
            return None
        if match_id in s['trained_on']:
            raise InSampleModelError(f'model for {match_id} was trained on {match_id}')
        return FoldModel(match_id=match_id, kind=kind, trained_on=tuple(s['trained_on']), features=self.features,
                         mean=np.asarray(s['mean'], dtype=float), scale=np.asarray(s['scale'], dtype=float),
                         coef=np.asarray(s['coef'], dtype=float), intercept=float(s['intercept']),
                         base_rate=float(s['base_rate']))
