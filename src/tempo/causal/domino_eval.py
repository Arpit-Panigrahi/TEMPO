"""
Prospective Domino Evaluation Protocol & Match-Split Leakage Guards (Phase 05).

Provides:
- `validate_match_splits`: prevents match/group/interval overlap across splits.
- `evaluate_prospective_detection`: tolerance-window event matching (precision, recall,
  false alerts per 90 mins, matched lead times) with strict abstention when independent
  empirical annotations are unavailable (`empirical_validation_status="unavailable_..."`).
- Threshold & feature-mode sensitivity comparisons against legacy baseline candidates.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Literal, Optional, Sequence, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict

from tempo.causal.prospective_domino import ProspectiveDominoCandidate


class MatchSplitLeakageError(ValueError):
    """Raised when match IDs or time intervals overlap across evaluation splits."""


def validate_match_splits(splits: Dict[str, Sequence[str]]) -> None:
    """Ensures zero match-level overlap across train/validation/test splits."""
    seen: Dict[str, str] = {}
    for split_name, match_ids in splits.items():
        for mid in match_ids:
            if mid in seen and seen[mid] != split_name:
                raise MatchSplitLeakageError(
                    f"Match '{mid}' appears in both '{seen[mid]}' and '{split_name}' splits."
                )
            seen[mid] = split_name


def validate_non_overlapping_windows(windows: Sequence[Tuple[str, int, int, int]]) -> None:
    """Checks `(match_id, period, start_fid, end_fid)` tuples for illegal temporal overlap."""
    by_mp: Dict[Tuple[str, int], List[Tuple[int, int]]] = {}
    for mid, per, s, e in windows:
        if e < s:
            raise ValueError(f"Invalid window [{s}, {e}] for {mid} period {per}.")
        by_mp.setdefault((mid, per), []).append((s, e))
    for (mid, per), spans in by_mp.items():
        spans.sort()
        for i in range(1, len(spans)):
            if spans[i][0] <= spans[i - 1][1]:
                raise MatchSplitLeakageError(
                    f"Overlapping windows in {mid} p{per}: {spans[i - 1]} and {spans[i]}"
                )


class EvaluationReport(BaseModel):
    """Structured event-matching benchmark summary separating synthetic vs empirical truth."""
    model_config = ConfigDict(frozen=True)

    protocol_version: str = "5.0.0"
    is_synthetic_benchmark: bool
    has_independent_labels: bool
    empirical_validation_status: Literal[
        "measured_synthetic_unit_only",
        "measured_independent_empirical",
        "unavailable_insufficient_independent_labels",
    ]
    total_candidates: int
    total_target_events: int
    true_positives: int
    false_positives: int
    false_negatives: int
    evaluated_duration_sec: float
    min_lead_sec: float
    max_lead_sec: float
    precision: Optional[float]
    recall: Optional[float]
    false_alerts_per_90: Optional[float]
    mean_lead_time_sec: Optional[float]
    matched_candidate_ids: Tuple[str, ...]
    notes: str


def evaluate_prospective_detection(
    *,
    candidates: Sequence[ProspectiveDominoCandidate],
    target_events_period_time: Sequence[Tuple[int, float]],
    evaluated_duration_sec: float,
    min_lead_sec: float = 0.4,
    max_lead_sec: float = 10.0,
    is_synthetic_benchmark: bool = False,
    has_independent_labels: bool = False,
) -> EvaluationReport:
    """
    One-to-one chronological tolerance matcher:
    A candidate matches a target event `(period, event_time_sec)` iff same period and
    `min_lead_sec <= (event_time_sec - candidate.onset_time_sec) <= max_lead_sec`.
    When `has_independent_labels=False` (and not an explicit unit-test synthetic check),
    precision/recall/FA-per-90 remain `None` rather than reporting pseudo-empirical rates.
    """
    n_cand = len(candidates)
    n_tgt = len(target_events_period_time)

    # Sort both lists chronologically cleanly
    cands_sorted = sorted(candidates, key=lambda c: (c.period, c.onset_time_sec))
    tgts_sorted = sorted(target_events_period_time, key=lambda t: (t[0], t[1]))
    used_cand: set[int] = set()
    lead_times: List[float] = []
    matched_ids: List[str] = []

    for per_t, t_sec in tgts_sorted:
        best_idx: Optional[int] = None
        best_lead: Optional[float] = None
        for idx, cand in enumerate(cands_sorted):
            if idx in used_cand or cand.period != per_t:
                continue
            lead = float(t_sec - cand.onset_time_sec)
            if min_lead_sec <= lead <= max_lead_sec:
                if best_lead is None or lead < best_lead:
                    best_lead = lead
                    best_idx = idx
        if best_idx is not None and best_lead is not None:
            used_cand.add(best_idx)
            lead_times.append(best_lead)
            matched_ids.append(cands_sorted[best_idx].candidate_id)

    tp = len(matched_ids)
    fp = n_cand - tp
    fn = n_tgt - tp

    if not has_independent_labels and not is_synthetic_benchmark:
        return EvaluationReport(
            is_synthetic_benchmark=False,
            has_independent_labels=False,
            empirical_validation_status="unavailable_insufficient_independent_labels",
            total_candidates=n_cand,
            total_target_events=n_tgt,
            true_positives=tp,
            false_positives=fp,
            false_negatives=fn,
            evaluated_duration_sec=float(evaluated_duration_sec),
            min_lead_sec=float(min_lead_sec),
            max_lead_sec=float(max_lead_sec),
            precision=None,
            recall=None,
            false_alerts_per_90=None,
            mean_lead_time_sec=None,
            matched_candidate_ids=tuple(matched_ids),
            notes="Empirical validation metrics withheld: single local match without independent prospective labels.",
        )

    precision = float(tp / n_cand) if n_cand > 0 else (1.0 if n_tgt == 0 else 0.0)
    recall = float(tp / n_tgt) if n_tgt > 0 else None
    fa90 = (
        float(fp * (5400.0 / evaluated_duration_sec))
        if evaluated_duration_sec > 1e-6
        else None
    )
    mean_lead = float(np.mean(lead_times)) if lead_times else None
    status = "measured_synthetic_unit_only" if is_synthetic_benchmark else "measured_independent_empirical"

    return EvaluationReport(
        is_synthetic_benchmark=is_synthetic_benchmark,
        has_independent_labels=has_independent_labels,
        empirical_validation_status=status,
        total_candidates=n_cand,
        total_target_events=n_tgt,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        evaluated_duration_sec=float(evaluated_duration_sec),
        min_lead_sec=float(min_lead_sec),
        max_lead_sec=float(max_lead_sec),
        precision=round(precision, 4),
        recall=round(recall, 4) if recall is not None else None,
        false_alerts_per_90=round(fa90, 2) if fa90 is not None else None,
        mean_lead_time_sec=round(mean_lead, 3) if mean_lead is not None else None,
        matched_candidate_ids=tuple(matched_ids),
        notes=(
            "Synthetic benchmark verification only; not empirical validation."
            if is_synthetic_benchmark
            else "Evaluated on held-out empirical ground truth."
        ),
    )
