"""Outcome-blind full-match exposure sampler & unlabeled pilot task generator (V2-002A).

Reads strictly past/anchor tracking arrays and known period bounds.
Never inspects Match.events, future positions > anchor_t, or outcome proxies.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import random
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from v2.contracts.features import FrameDescriptiveFeatures
from v2.contracts.labels import AnnotationTask, LABEL_SCHEMA_VERSION
from v2.contracts.tracking import Match
from v2.features.structure import compute_frame_descriptive_features, compute_match_fingerprint

SAMPLING_VERSION = 'v2-002a.sampling.1'
DEFAULT_ANCHOR_STRIDE_S = 5.0
DEFAULT_PRIOR_CONTEXT_S = 5.0
DEFAULT_FUTURE_CONTINUATION_S = 2.0
DEFAULT_ANCHOR_TOLERANCE_S = 0.04
DEFAULT_MIN_OBSERVED_PER_TEAM = 10
DEFAULT_MIN_PREFIX_COVERAGE = 0.90
DEFAULT_PILOT_SEED = 20261202
DEFAULT_PILOT_PER_PERIOD = 6


@dataclass(frozen=True)
class SamplingPolicy:
    """Predeclared outcome-blind pilot sampling configuration (not tuned on outcomes)."""

    sampling_version: str = SAMPLING_VERSION
    anchor_stride_s: float = DEFAULT_ANCHOR_STRIDE_S
    prior_context_s: float = DEFAULT_PRIOR_CONTEXT_S
    future_continuation_s: float = DEFAULT_FUTURE_CONTINUATION_S
    anchor_tolerance_s: float = DEFAULT_ANCHOR_TOLERANCE_S
    lookback_s: float = 1.0
    lookback_tolerance_s: float = 0.08
    max_frame_gap_s: float = 0.25
    min_observed_players_per_team: int = DEFAULT_MIN_OBSERVED_PER_TEAM
    require_ball_valid_at_anchor: bool = True
    min_prefix_frame_coverage: float = DEFAULT_MIN_PREFIX_COVERAGE
    pilot_seed: int = DEFAULT_PILOT_SEED
    pilot_per_period: int = DEFAULT_PILOT_PER_PERIOD

    def __post_init__(self) -> None:
        if self.anchor_stride_s <= 0.0 or self.prior_context_s <= 0.0 or self.future_continuation_s < 0.0:
            raise ValueError('stride and context durations must be valid positive/non-negative values')
        if self.anchor_tolerance_s <= 0.0 or self.max_frame_gap_s <= 0.0:
            raise ValueError('tolerances and max gap must be positive')
        if self.min_observed_players_per_team < 1 or not (0.0 < self.min_prefix_frame_coverage <= 1.0):
            raise ValueError('invalid team observation count or coverage threshold')
        if self.pilot_per_period < 0:
            raise ValueError('pilot_per_period must be >= 0')

    def to_dict(self) -> Dict[str, Any]:
        return {
            'sampling_version': self.sampling_version,
            'anchor_stride_s': self.anchor_stride_s,
            'prior_context_s': self.prior_context_s,
            'future_continuation_s': self.future_continuation_s,
            'anchor_tolerance_s': self.anchor_tolerance_s,
            'lookback_s': self.lookback_s,
            'lookback_tolerance_s': self.lookback_tolerance_s,
            'max_frame_gap_s': self.max_frame_gap_s,
            'min_observed_players_per_team': self.min_observed_players_per_team,
            'require_ball_valid_at_anchor': self.require_ball_valid_at_anchor,
            'min_prefix_frame_coverage': self.min_prefix_frame_coverage,
            'pilot_seed': self.pilot_seed,
            'pilot_per_period': self.pilot_per_period,
            'parameter_status': 'predeclared_pilot_design_parameters_not_outcome_tuned',
        }


def _team_player_slices(match: Match) -> Dict[str, List[int]]:
    grouped: Dict[str, List[int]] = {tid: [] for tid in match.team_ids}
    for j, player in enumerate(match.players):
        grouped[player.team_id].append(j)
    return grouped


def _period_bounds(match: Match) -> Dict[int, Tuple[int, int]]:
    bounds: Dict[int, List[int]] = {}
    for idx, (period, _fid) in enumerate(match.keys):
        if period not in bounds:
            bounds[period] = [idx, idx]
        else:
            bounds[period][1] = idx
    return {p: (pair[0], pair[1]) for p, pair in sorted(bounds.items())}


def _ball_in_play_status(match: Match, index: int) -> str:
    if match.ball_in_play is None:
        return 'unknown'
    code = int(match.ball_in_play[index])
    if code == 1:
        return 'active'
    if code == 0:
        return 'inactive'
    return 'unknown'


def _domain_role(provider: str) -> str:
    if provider == 'idsse':
        return 'primary_optical_corpus'
    if provider == 'metrica':
        return 'external_provider_shift_and_reproducibility'
    return 'external_provider'


def _make_task_id(match_id: str, period: int, source_frame_id: int, anchor_time_s: float) -> str:
    payload = f'{LABEL_SCHEMA_VERSION}|{match_id}|{period}|{source_frame_id}|{anchor_time_s:.6f}'.encode('utf-8')
    return 't_' + hashlib.sha256(payload).hexdigest()[:16]


def sample_match_exposures(
    match: Match,
    policy: Optional[SamplingPolicy] = None,
) -> Tuple[List[Dict[str, Any]], List[FrameDescriptiveFeatures], Dict[str, Any]]:
    """Run deterministic outcome-blind full-match sampling and descriptive feature computation.

    Returns (ledger_rows, feature_records, period_and_overall_summary).
    """
    cfg = policy or SamplingPolicy()
    match_fp = compute_match_fingerprint(match)
    bounds = _period_bounds(match)
    team_slices = _team_player_slices(match)
    team_ids = match.team_ids

    # Precompute frame-level boolean team counts using only tracking validity (purely per-frame)
    team_valid_counts: Dict[str, np.ndarray] = {
        tid: match.valid[:, idxs].sum(axis=1) for tid, idxs in team_slices.items()
    }
    frame_ok = np.ones(len(match.keys), dtype=bool)
    for tid in team_ids:
        frame_ok &= team_valid_counts[tid] >= cfg.min_observed_players_per_team
    if cfg.require_ball_valid_at_anchor:
        frame_ok &= match.valid[:, -1]

    ledger: List[Dict[str, Any]] = []
    features: List[FrameDescriptiveFeatures] = []

    by_period_counts: Dict[int, Dict[str, Any]] = {}
    exclusion_histogram: Dict[str, int] = {}

    for period, (p_first, p_last) in bounds.items():
        p_ts = match.timestamps[p_first : p_last + 1]
        p_start_t = float(p_ts[0])
        p_end_t = float(p_ts[-1])

        p_stats: Dict[str, Any] = {
            'period': int(period),
            'period_start_s': p_start_t,
            'period_end_s': p_end_t,
            'nominal_anchors_total': 0,
            'missing_anchor_within_tolerance': 0,
            'tracking_eligible_total': 0,
            'excluded_quality_total': 0,
            'eligible_tracking_only': 0,
            'eligible_tracking_only_context_unknown': 0,
            'excluded_inactive_ball': 0,
            'continuation_available_among_eligible': 0,
            'ball_in_play_active_among_tracking_eligible': 0,
            'ball_in_play_inactive_among_tracking_eligible': 0,
            'ball_in_play_unknown_among_tracking_eligible': 0,
        }

        step = 0
        while True:
            t_nom = p_start_t + step * cfg.anchor_stride_s
            if t_nom > p_end_t + 1e-9:
                break
            p_stats['nominal_anchors_total'] += 1

            rel_pos = int(np.searchsorted(p_ts, t_nom - 1e-9, side='left'))
            anchor_idx: Optional[int] = None
            anchor_delta_s: Optional[float] = None
            if rel_pos < len(p_ts):
                cand_idx = p_first + rel_pos
                cand_delta = float(match.timestamps[cand_idx]) - t_nom
                if cand_delta <= cfg.anchor_tolerance_s + 1e-9:
                    anchor_idx = cand_idx
                    anchor_delta_s = max(0.0, cand_delta)

            if anchor_idx is None:
                reasons = ['missing_anchor_within_tolerance']
                exclusion_histogram['missing_anchor_within_tolerance'] = exclusion_histogram.get('missing_anchor_within_tolerance', 0) + 1
                p_stats['missing_anchor_within_tolerance'] += 1
                p_stats['excluded_quality_total'] += 1
                ledger.append({
                    'sampling_version': cfg.sampling_version,
                    'match_id': match.match_id,
                    'provider': match.provider,
                    'match_fingerprint_sha256': match_fp,
                    'period': int(period),
                    'nominal_step': step,
                    'nominal_time_s': round(t_nom, 6),
                    'anchor_found': False,
                    'anchor_canonical_index': None,
                    'anchor_source_frame_id': None,
                    'anchor_time_s': None,
                    'anchor_snap_delta_s': None,
                    'past_window_start_s': None,
                    'past_window_end_s': None,
                    'continuation_end_s': None,
                    'continuation_available': False,
                    'tracking_eligible': False,
                    'candidate_status': 'excluded_quality',
                    'tactical_context_flag': 'unresolved_missing_anchor',
                    'ball_in_play_status': 'unknown',
                    'exclusion_reasons': reasons,
                    'prefix_frame_count': 0,
                    'prefix_valid_ratio': None,
                    'anchor_observed_counts': None,
                    'anchor_ball_observed': False,
                })
                step += 1
                continue

            t_anchor = float(match.timestamps[anchor_idx])
            past_start_target = t_anchor - cfg.prior_context_s
            reasons: List[str] = []

            if t_anchor - p_start_t < cfg.prior_context_s - cfg.max_frame_gap_s - 1e-9:
                reasons.append('truncated_prefix_period_start')

            # Strictly slice timestamps <= anchor_idx (zero future reads)
            prefix_slice_ts = match.timestamps[p_first : anchor_idx + 1]
            start_rel = int(np.searchsorted(prefix_slice_ts, past_start_target - 1e-9, side='left'))
            win_start_idx = p_first + start_rel
            win_ts = match.timestamps[win_start_idx : anchor_idx + 1]
            prefix_count = int(len(win_ts))
            if prefix_count < 2:
                reasons.append('insufficient_prefix_frames')
            else:
                dts = np.diff(win_ts)
                if float(np.max(dts)) > cfg.max_frame_gap_s + 1e-9:
                    reasons.append('prefix_tracking_gap')

            obs_counts = {tid: int(team_valid_counts[tid][anchor_idx]) for tid in team_ids}
            if any(c < cfg.min_observed_players_per_team for c in obs_counts.values()):
                reasons.append('low_observed_players_at_anchor')

            ball_valid_anchor = bool(match.valid[anchor_idx, -1])
            if cfg.require_ball_valid_at_anchor and not ball_valid_anchor:
                reasons.append('ball_invalid_at_anchor')

            prefix_valid_ratio = float(np.mean(frame_ok[win_start_idx : anchor_idx + 1])) if prefix_count > 0 else 0.0
            if prefix_valid_ratio < cfg.min_prefix_frame_coverage - 1e-12:
                reasons.append('low_prefix_coverage')

            tracking_eligible = len(reasons) == 0
            bip_status = _ball_in_play_status(match, anchor_idx)
            continuation_avail = bool(p_end_t >= t_anchor + cfg.future_continuation_s - 1e-9)

            if not tracking_eligible:
                for rsn in reasons:
                    exclusion_histogram[rsn] = exclusion_histogram.get(rsn, 0) + 1
                cand_status = 'excluded_quality'
                tac_flag = 'excluded_tracking_quality'
                p_stats['excluded_quality_total'] += 1
            else:
                p_stats['tracking_eligible_total'] += 1
                if bip_status == 'active':
                    p_stats['ball_in_play_active_among_tracking_eligible'] += 1
                    cand_status = 'eligible_tracking_only'
                    tac_flag = 'tracking_qualified_tactical_context_unresolved'
                    p_stats['eligible_tracking_only'] += 1
                elif bip_status == 'inactive':
                    p_stats['ball_in_play_inactive_among_tracking_eligible'] += 1
                    cand_status = 'excluded_inactive_ball'
                    tac_flag = 'inactive_ball'
                    p_stats['excluded_inactive_ball'] += 1
                else:
                    p_stats['ball_in_play_unknown_among_tracking_eligible'] += 1
                    cand_status = 'eligible_tracking_only_context_unknown'
                    tac_flag = 'context_unknown_ball_in_play_unavailable'
                    p_stats['eligible_tracking_only_context_unknown'] += 1

                if continuation_avail and cand_status in ('eligible_tracking_only', 'eligible_tracking_only_context_unknown'):
                    p_stats['continuation_available_among_eligible'] += 1

                feat = compute_frame_descriptive_features(
                    match,
                    anchor_idx,
                    match_fingerprint_sha256=match_fp,
                    lookback_s=cfg.lookback_s,
                    lookback_tolerance_s=cfg.lookback_tolerance_s,
                    max_gap_s=cfg.max_frame_gap_s,
                )
                features.append(feat)

            actual_past_start = float(match.timestamps[win_start_idx])
            cont_end = min(p_end_t, t_anchor + cfg.future_continuation_s) if continuation_avail else t_anchor
            _, source_fid = match.keys[anchor_idx]

            ledger.append({
                'sampling_version': cfg.sampling_version,
                'match_id': match.match_id,
                'provider': match.provider,
                'match_fingerprint_sha256': match_fp,
                'period': int(period),
                'nominal_step': step,
                'nominal_time_s': round(t_nom, 6),
                'anchor_found': True,
                'anchor_canonical_index': int(anchor_idx),
                'anchor_source_frame_id': int(source_fid),
                'anchor_time_s': t_anchor,
                'anchor_snap_delta_s': round(float(anchor_delta_s or 0.0), 8),
                'past_window_start_s': actual_past_start,
                'past_window_end_s': t_anchor,
                'continuation_end_s': cont_end,
                'continuation_available': continuation_avail,
                'tracking_eligible': tracking_eligible,
                'candidate_status': cand_status,
                'tactical_context_flag': tac_flag,
                'ball_in_play_status': bip_status,
                'exclusion_reasons': reasons,
                'prefix_frame_count': prefix_count,
                'prefix_valid_ratio': round(prefix_valid_ratio, 6),
                'anchor_observed_counts': obs_counts,
                'anchor_ball_observed': ball_valid_anchor,
            })
            step += 1

        by_period_counts[int(period)] = p_stats

    overall = {
        'match_id': match.match_id,
        'provider': match.provider,
        'match_fingerprint_sha256': match_fp,
        'sampling_policy': cfg.to_dict(),
        'nominal_anchors_total': sum(v['nominal_anchors_total'] for v in by_period_counts.values()),
        'tracking_eligible_total': sum(v['tracking_eligible_total'] for v in by_period_counts.values()),
        'excluded_quality_total': sum(v['excluded_quality_total'] for v in by_period_counts.values()),
        'eligible_tracking_only_total': sum(v['eligible_tracking_only'] for v in by_period_counts.values()),
        'eligible_tracking_only_context_unknown_total': sum(v['eligible_tracking_only_context_unknown'] for v in by_period_counts.values()),
        'excluded_inactive_ball_total': sum(v['excluded_inactive_ball'] for v in by_period_counts.values()),
        'continuation_available_among_eligible_total': sum(v['continuation_available_among_eligible'] for v in by_period_counts.values()),
        'exclusion_reason_counts': exclusion_histogram,
        'feature_records_computed': len(features),
        'by_period': [by_period_counts[p] for p in sorted(by_period_counts)],
    }
    return ledger, features, overall


def select_pilot_tasks(
    match: Match,
    ledger_rows: List[Dict[str, Any]],
    policy: Optional[SamplingPolicy] = None,
) -> List[AnnotationTask]:
    """Deterministically select anonymized unlabeled pilot tasks stratified by period, outcome-blind."""
    cfg = policy or SamplingPolicy()
    eligible_statuses = ('eligible_tracking_only', 'eligible_tracking_only_context_unknown')
    by_period: Dict[int, List[Dict[str, Any]]] = {}
    for row in ledger_rows:
        if (
            row.get('tracking_eligible') is True
            and row.get('continuation_available') is True
            and row.get('candidate_status') in eligible_statuses
        ):
            by_period.setdefault(int(row['period']), []).append(row)

    selected: List[Dict[str, Any]] = []
    for period in sorted(by_period):
        pool = sorted(by_period[period], key=lambda r: int(r['anchor_canonical_index']))
        k = min(cfg.pilot_per_period, len(pool))
        if k <= 0:
            continue
        rng = random.Random(cfg.pilot_seed + period * 1009 + sum(ord(ch) for ch in match.match_id))
        chosen = rng.sample(pool, k)
        chosen.sort(key=lambda r: int(r['anchor_canonical_index']))
        selected.extend(chosen)

    tasks: List[AnnotationTask] = []
    for row in selected:
        tasks.append(
            AnnotationTask(
                task_id=_make_task_id(
                    match.match_id,
                    int(row['period']),
                    int(row['anchor_source_frame_id']),
                    float(row['anchor_time_s']),
                ),
                schema_version=LABEL_SCHEMA_VERSION,
                match_id=match.match_id,
                match_group=match.match_id,
                provider=match.provider,
                domain_role=_domain_role(match.provider),
                period=int(row['period']),
                anchor_source_frame_id=int(row['anchor_source_frame_id']),
                anchor_canonical_index=int(row['anchor_canonical_index']),
                anchor_time_s=float(row['anchor_time_s']),
                past_window_start_s=float(row['past_window_start_s']),
                past_window_end_s=float(row['past_window_end_s']),
                continuation_end_s=float(row['continuation_end_s']),
                continuation_available=bool(row['continuation_available']),
                tactical_context_flag=str(row['tactical_context_flag']),
                ball_in_play_status=str(row['ball_in_play_status']),
                label_status='UNLABELLED',
            )
        )
    return tasks
