"""V2-002A Annotation validation, blinded two-reviewer agreement, and task export helpers."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from v2.contracts.labels import (
    AnnotationRecord,
    AnnotationTask,
    LABEL_VALUES,
)

PROPOSED_MIN_KAPPA = 0.60
PROPOSED_MAX_MEDIAN_ONSET_DIFF_S = 1.0


def parse_annotation_records(records: Iterable[Dict[str, Any]]) -> Tuple[AnnotationRecord, ...]:
    """Validate serialized reviewer dicts into immutable AnnotationRecord instances."""
    parsed: List[AnnotationRecord] = []
    for raw in records:
        parsed.append(
            AnnotationRecord(
                task_id=str(raw['task_id']),
                reviewer_id=str(raw['reviewer_id']),
                schema_version=str(raw['schema_version']),
                recorded_at_utc=str(raw['recorded_at_utc']),
                label=str(raw['label']),
                onset_start_s=raw.get('onset_start_s'),
                onset_end_s=raw.get('onset_end_s'),
                mechanism_tags=tuple(raw.get('mechanism_tags') or ()),
                affected_team_id=str(raw['affected_team_id']),
                affected_unit=str(raw['affected_unit']),
                confidence=str(raw['confidence']),
                justification=str(raw['justification']),
                alternative_interpretation=str(raw['alternative_interpretation']),
                outcome_blinded=bool(raw['outcome_blinded']),
            )
        )
    return tuple(parsed)


def compute_two_reviewer_agreement(
    reviewer_a: Sequence[AnnotationRecord],
    reviewer_b: Sequence[AnnotationRecord],
) -> Dict[str, Any]:
    """Compute raw agreement, Cohen's kappa, and breakdown onset difference over paired blinded labels.

    If either stream has zero paired items, explicitly reports status='BLOCKED'.
    """
    map_a = {rec.task_id: rec for rec in reviewer_a}
    map_b = {rec.task_id: rec for rec in reviewer_b}
    if len(map_a) != len(reviewer_a) or len(map_b) != len(reviewer_b):
        raise ValueError('duplicate task_id for same reviewer')
    paired_ids = sorted(set(map_a) & set(map_b))
    n = len(paired_ids)
    if n == 0:
        return {
            'status': 'BLOCKED',
            'paired_count': 0,
            'raw_agreement': None,
            'cohens_kappa': None,
            'median_onset_diff_s': None,
            'reason': 'no_blinded_human_annotations_available',
        }

    agreements = 0
    counts_a = {lbl: 0 for lbl in LABEL_VALUES}
    counts_b = {lbl: 0 for lbl in LABEL_VALUES}
    onset_diffs: List[float] = []

    for tid in paired_ids:
        ra = map_a[tid]
        rb = map_b[tid]
        if ra.reviewer_id == rb.reviewer_id:
            raise ValueError(f'same reviewer_id {ra.reviewer_id!r} cannot review both passes for {tid}')
        counts_a[ra.label] += 1
        counts_b[rb.label] += 1
        if ra.label == rb.label:
            agreements += 1
        if ra.label == 'breakdown' and rb.label == 'breakdown':
            ma = ra.onset_midpoint_s
            mb = rb.onset_midpoint_s
            if ma is not None and mb is not None:
                onset_diffs.append(abs(ma - mb))

    raw_acc = agreements / float(n)
    pe = sum((counts_a[lbl] / float(n)) * (counts_b[lbl] / float(n)) for lbl in LABEL_VALUES)
    if abs(1.0 - pe) <= 1e-12:
        kappa: Optional[float] = 1.0 if abs(raw_acc - 1.0) <= 1e-12 else 0.0
    else:
        kappa = (raw_acc - pe) / (1.0 - pe)

    median_onset_diff: Optional[float] = None
    if onset_diffs:
        ordered = sorted(onset_diffs)
        mid = len(ordered) // 2
        median_onset_diff = ordered[mid] if len(ordered) % 2 == 1 else 0.5 * (ordered[mid - 1] + ordered[mid])

    return {
        'status': 'COMPUTED',
        'paired_count': n,
        'raw_agreement': round(raw_acc, 6),
        'cohens_kappa': round(float(kappa), 6) if kappa is not None and math.isfinite(kappa) else None,
        'breakdown_paired_count': len(onset_diffs),
        'median_onset_diff_s': round(median_onset_diff, 6) if median_onset_diff is not None else None,
        'proposed_thresholds': {
            'min_cohens_kappa': PROPOSED_MIN_KAPPA,
            'max_median_onset_diff_s': PROPOSED_MAX_MEDIAN_ONSET_DIFF_S,
        },
    }


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open('w', encoding='utf-8', newline='\n') as f:
        for row in rows:
            f.write(json.dumps(row, allow_nan=False) + '\n')
            count += 1
    return count


def export_pilot_tasks(path: Path, tasks: Sequence[AnnotationTask]) -> int:
    return write_jsonl(path, [t.to_dict() for t in tasks])
