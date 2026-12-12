"""V2-002G Human label validation, agreement checking, match-grouped split guard & precursor evaluation.

Enforces strict scientific safeguards before any breakdown detection claim:
- Rejects shot-derived proxies, outcome-derived negatives, and unlabelled windows as negatives.
- Rejects same-match train/test contamination.
- Explicitly blocks AP/F1/lead-lag evaluation when human adjudicated labels == 0 (`EVALUATION_BLOCKED_NO_LABELS`).
- Refuses Brier score on raw uncalibrated heuristic ranking scores.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from v2.contracts.labels import AnnotationRecord
from v2.research.annotation import parse_annotation_records

EVALUATION_VERSION = 'v2-002g.evaluation.1'
REQUIRED_LABEL_SOURCE_TYPE = 'independent_human_blinded'


@dataclass(frozen=True)
class EvaluationConfig:
    """Predeclared matching tolerances and guardrails for precursor alert evaluation."""

    onset_tolerance_s: float = 2.0
    refractory_s: float = 10.0
    model_version: str = EVALUATION_VERSION

    def __post_init__(self) -> None:
        if not math.isfinite(self.onset_tolerance_s) or self.onset_tolerance_s < 0.0:
            raise ValueError('onset_tolerance_s must be finite >= 0')
        if not math.isfinite(self.refractory_s) or self.refractory_s < 0.0:
            raise ValueError('refractory_s must be finite >= 0')


def validate_and_import_annotations(
    raw_records: Iterable[Dict[str, Any]],
    *,
    task_map: Dict[str, Dict[str, Any]],
    source_type: str = REQUIRED_LABEL_SOURCE_TYPE,
) -> Dict[str, Any]:
    """Validate blinded human annotations strictly against exported tasks and provenance rules.

    Refuses shot-derived or automated substitutes; separates breakdown/no_breakdown from ambiguous/invalid.
    """
    if source_type != REQUIRED_LABEL_SOURCE_TYPE:
        raise ValueError(
            f'refusing non-human/outcome-derived label source {source_type!r}; requires {REQUIRED_LABEL_SOURCE_TYPE!r}'
        )

    parsed: Tuple[AnnotationRecord, ...] = parse_annotation_records(raw_records)
    valid_eval_records: List[AnnotationRecord] = []
    ambiguous_excluded: List[AnnotationRecord] = []
    invalid_excluded: List[AnnotationRecord] = []
    seen_pairs: Set[Tuple[str, str]] = set()

    for rec in parsed:
        if rec.task_id not in task_map:
            raise ValueError(f'annotation references unknown task_id {rec.task_id!r}')
        pair = (rec.task_id, rec.reviewer_id)
        if pair in seen_pairs:
            raise ValueError(f'duplicate annotation for task/reviewer {pair}')
        seen_pairs.add(pair)

        if rec.label == 'ambiguous':
            ambiguous_excluded.append(rec)
        elif rec.label == 'tracking_invalid':
            invalid_excluded.append(rec)
        else:
            valid_eval_records.append(rec)

    return {
        'source_type': source_type,
        'total_imported': len(parsed),
        'valid_binary_records': valid_eval_records,
        'ambiguous_excluded_count': len(ambiguous_excluded),
        'tracking_invalid_excluded_count': len(invalid_excluded),
        'breakdown_count': sum(1 for r in valid_eval_records if r.label == 'breakdown'),
        'no_breakdown_count': sum(1 for r in valid_eval_records if r.label == 'no_breakdown'),
    }


def validate_match_grouped_splits(
    train_match_ids: Iterable[str],
    eval_match_ids: Iterable[str],
) -> None:
    """Reject any split sharing match_ids across train and evaluation sets."""
    tr = set(train_match_ids)
    ev = set(eval_match_ids)
    overlap = tr & ev
    if overlap:
        raise ValueError(f'same-match split contamination detected: {sorted(overlap)}')


def compute_window_ranking_ap(y_true: Sequence[int], scores: Sequence[float]) -> Dict[str, Any]:
    """Compute exact step-wise precision-recall Average Precision over binary window labels."""
    if len(y_true) != len(scores):
        raise ValueError('y_true and scores lengths must match')
    if not y_true:
        return {'status': 'IMPOSSIBLE_EMPTY', 'average_precision': None, 'positives': 0, 'negatives': 0}

    n_pos = sum(1 for y in y_true if y == 1)
    n_neg = sum(1 for y in y_true if y == 0)
    if n_pos == 0:
        return {'status': 'IMPOSSIBLE_NO_POSITIVES', 'average_precision': None, 'positives': 0, 'negatives': n_neg}
    if n_neg == 0:
        return {'status': 'IMPOSSIBLE_ALL_POSITIVES', 'average_precision': 1.0, 'positives': n_pos, 'negatives': 0}

    # Deterministic descending sort by score (break exact ties conservatively: negatives before positives)
    order = sorted(range(len(y_true)), key=lambda i: (-float(scores[i]), int(y_true[i])))
    tp = 0
    ap = 0.0
    for rank_idx, orig_idx in enumerate(order, start=1):
        if y_true[orig_idx] == 1:
            tp += 1
            ap += tp / float(rank_idx)
    return {
        'status': 'COMPUTED',
        'average_precision': round(ap / float(n_pos), 6),
        'positives': n_pos,
        'negatives': n_neg,
    }


def compute_brier_score(
    y_true: Sequence[int],
    probs: Sequence[float],
    *,
    is_calibrated_probability: bool = False,
) -> Dict[str, Any]:
    """Compute Brier score strictly for genuine calibrated probabilities in [0, 1]; refuse raw scores."""
    if not is_calibrated_probability:
        raise ValueError('refusing Brier score on uncalibrated/raw ranking scores; set is_calibrated_probability=True only for true probability outputs')
    if len(y_true) != len(probs) or not y_true:
        raise ValueError('y_true and probs must be non-empty equal lengths')
    sq_sum = 0.0
    for y, p in zip(y_true, probs):
        if not (0.0 <= float(p) <= 1.0) or not math.isfinite(float(p)):
            raise ValueError(f'probability {p!r} outside [0, 1]')
        sq_sum += (float(p) - float(y)) ** 2
    return {'status': 'COMPUTED', 'brier_score': round(sq_sum / float(len(y_true)), 6)}


def match_events_to_alerts_one_to_one(
    events: Sequence[Dict[str, Any]],
    alerts: Sequence[Dict[str, Any]],
    *,
    tolerance_s: float = 2.0,
) -> Dict[str, Any]:
    """Deterministic 1-to-1 matching between labelled breakdown onset intervals and alerts within same (match_id, period, team_id).

    Merges duplicate/exact-overlapping positive interval alerts greedily by earliest distance |t_alert - t_mid|.
    Unknown-context alerts are excluded from false-alert negative rate rather than treated as false positives.
    """
    # Filter duplicates cleanly by (match_id, period, team_id, onset_start_s, onset_end_s)
    dedup_events: List[Dict[str, Any]] = []
    seen_ev_keys: Set[Tuple[str, int, str, float, float]] = set()
    for ev in events:
        ek = (str(ev['match_id']), int(ev['period']), str(ev['team_id']), float(ev['onset_start_s']), float(ev['onset_end_s']))
        if ek not in seen_ev_keys:
            seen_ev_keys.add(ek)
            dedup_events.append(ev)

    # Candidate alert-event links satisfying period/team/match and within [onset_start - tol, onset_end + tol]
    links: List[Tuple[float, int, int, float]] = []
    for e_i, ev in enumerate(dedup_events):
        estart = float(ev['onset_start_s'])
        eend = float(ev['onset_end_s'])
        emid = 0.5 * (estart + eend)
        for a_j, al in enumerate(alerts):
            if (str(al['match_id']), int(al['period']), str(al['team_id'])) != (str(ev['match_id']), int(ev['period']), str(ev['team_id'])):
                continue
            at = float(al['alert_time_s'])
            if estart - tolerance_s <= at <= eend + tolerance_s:
                lead_lag = at - emid  # negative => alert precedes onset midpoint
                links.append((abs(lead_lag), e_i, a_j, lead_lag))

    links.sort(key=lambda item: (item[0], item[1], item[2]))
    used_events: Set[int] = set()
    used_alerts: Set[int] = set()
    matched_lead_lags: List[float] = []
    for _, e_i, a_j, ll in links:
        if e_i in used_events or a_j in used_alerts:
            continue
        used_events.add(e_i)
        used_alerts.add(a_j)
        matched_lead_lags.append(ll)

    tp = len(used_events)
    fn = len(dedup_events) - tp
    # Only unmatched alerts whose context is KNOWN in-play defensive/active count as false alerts
    unmatched_known_fp = sum(
        1 for j, al in enumerate(alerts) if j not in used_alerts and al.get('context_status') == 'active'
    )
    unmatched_unknown_excluded = sum(
        1 for j, al in enumerate(alerts) if j not in used_alerts and al.get('context_status') != 'active'
    )

    prec = (tp / float(tp + unmatched_known_fp)) if (tp + unmatched_known_fp) > 0 else None
    rec = (tp / float(tp + fn)) if (tp + fn) > 0 else None
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec is not None and rec is not None and (prec + rec) > 0.0) else None
    med_ll = None
    if matched_lead_lags:
        s_ll = sorted(matched_lead_lags)
        m = len(s_ll) // 2
        med_ll = round(s_ll[m] if len(s_ll) % 2 == 1 else 0.5 * (s_ll[m - 1] + s_ll[m]), 6)

    return {
        'tp': tp,
        'fp_known_active': unmatched_known_fp,
        'fp_excluded_unknown_context': unmatched_unknown_excluded,
        'fn': fn,
        'precision': round(prec, 6) if prec is not None else None,
        'recall': round(rec, 6) if rec is not None else None,
        'f1': round(f1, 6) if f1 is not None else None,
        'median_lead_lag_s': med_ll,
        'lead_lags_s': [round(x, 6) for x in matched_lead_lags],
    }


def evaluate_precursor_predictions(
    labelled_windows: Sequence[Dict[str, Any]],
    candidate_alerts: Sequence[Dict[str, Any]],
    eligible_active_minutes: float,
    *,
    config: Optional[EvaluationConfig] = None,
    distinct_match_count: int = 1,
) -> Dict[str, Any]:
    """Full precursor evaluation pipeline with strict BLOCKED gate when genuine labels are absent."""
    cfg = config or EvaluationConfig()
    if not labelled_windows:
        return {
            'evaluation_version': cfg.model_version,
            'status': 'EVALUATION_BLOCKED_NO_LABELS',
            'reason': 'zero_adjudicated_human_labels_present',
            'window_ranking_ap': None,
            'event_level_matching': None,
            'false_alerts_per_eligible90': None,
            'match_level_uncertainty_status': 'BLOCKED_INSUFFICIENT_MATCHES',
        }

    # Filter ambiguous/tracking_invalid windows cleanly with explicit abstention accounting
    valid_win = [w for w in labelled_windows if w.get('label') in ('breakdown', 'no_breakdown')]
    abstained = len(labelled_windows) - len(valid_win)
    if not valid_win:
        return {
            'evaluation_version': cfg.model_version,
            'status': 'EVALUATION_BLOCKED_NO_BINARY_LABELS',
            'abstained_or_excluded_count': abstained,
        }

    y_true = [1 if w['label'] == 'breakdown' else 0 for w in valid_win]
    y_score = [float(w['score']) for w in valid_win]
    ap_res = compute_window_ranking_ap(y_true, y_score)

    pos_events = [w for w in valid_win if w['label'] == 'breakdown']
    ev_match = match_events_to_alerts_one_to_one(pos_events, candidate_alerts, tolerance_s=cfg.onset_tolerance_s)
    fa_90 = (
        round(ev_match['fp_known_active'] * (90.0 / float(eligible_active_minutes)), 6)
        if eligible_active_minutes > 0.0
        else None
    )
    unc_status = 'COMPUTABLE' if distinct_match_count >= 5 else 'BLOCKED_INSUFFICIENT_INDEPENDENT_MATCHES'
    return {
        'evaluation_version': cfg.model_version,
        'status': 'EVALUATED_SYNTHETIC_OR_ADJUDICATED',
        'valid_window_count': len(valid_win),
        'abstained_or_excluded_count': abstained,
        'window_ranking_ap': ap_res,
        'event_level_matching': ev_match,
        'false_alerts_per_eligible90': fa_90,
        'match_level_uncertainty_status': unc_status,
    }
