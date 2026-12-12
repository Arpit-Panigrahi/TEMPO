"""V2-002G Outcome-blind symmetric precursor ranking baselines (B0-B3).

Produces per-(anchor, team) baseline ranking scores on V2-002A's outcome-blind
exposure ledger WITHOUT inferred defending team, shot conditioning, or fake labels:
- B0: deterministic SHA-256 hash priority independent of events, features, or outcomes
- B1: observed-team hull area positive expansion / delta proxy (m^2, 1.0 s lookback)
- B2: observed-team max nearest-neighbor spacing change proxy (original B2 line-gap unresolved)
- B3: opposing arrival advantage change at fixed anchor ball query (002D bounds midpoint & interval)

OUTPUT CLASS: DESCRIPTIVE / ASSUMPTION_CONDITIONAL (`exploratory`, NO causal/predictive label claims).
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

PRECURSOR_BASELINES_VERSION = 'v2-002g.baselines.1'
DEFAULT_B0_SEED = 20261203
DEFAULT_HORIZON_KEY = '1s'
DEFAULT_REFRACTORY_S = 10.0
DEFAULT_ALERTS_PER_ELIGIBLE90 = 30.0
DEFAULT_CAUSAL_THRESHOLDS = {
    'B0': 0.90,
    'B1_hull_pos_expansion_m2': 150.0,
    'B2_nn_max_pos_change_m': 4.0,
    'B3_opp_arrival_adv_pos_change_s': 0.25,
}


@dataclass(frozen=True)
class PrecursorBaselineConfig:
    """Predeclared configuration for outcome-blind B0-B3 baseline candidate scoring."""

    b0_seed: int = DEFAULT_B0_SEED
    horizon_key: str = DEFAULT_HORIZON_KEY
    causal_refractory_s: float = DEFAULT_REFRACTORY_S
    retrospective_budget_per_eligible90: float = DEFAULT_ALERTS_PER_ELIGIBLE90
    causal_threshold_b0: float = DEFAULT_CAUSAL_THRESHOLDS['B0']
    causal_threshold_b1_m2: float = DEFAULT_CAUSAL_THRESHOLDS['B1_hull_pos_expansion_m2']
    causal_threshold_b2_m: float = DEFAULT_CAUSAL_THRESHOLDS['B2_nn_max_pos_change_m']
    causal_threshold_b3_s: float = DEFAULT_CAUSAL_THRESHOLDS['B3_opp_arrival_adv_pos_change_s']
    model_version: str = PRECURSOR_BASELINES_VERSION

    def to_dict(self) -> Dict[str, Any]:
        return {
            'model_version': self.model_version,
            'b0_seed': self.b0_seed,
            'horizon_key': self.horizon_key,
            'causal_refractory_s': float(self.causal_refractory_s),
            'retrospective_budget_per_eligible90': float(self.retrospective_budget_per_eligible90),
            'causal_thresholds': {
                'B0': float(self.causal_threshold_b0),
                'B1_hull_pos_expansion_m2': float(self.causal_threshold_b1_m2),
                'B2_nn_max_pos_change_m': float(self.causal_threshold_b2_m),
                'B3_opp_arrival_adv_pos_change_s': float(self.causal_threshold_b3_s),
            },
            'stride_limitation': 'inherited_v2_002a_5s_pilot_stride_insufficient_for_subsecond_onset_detection',
            'b2_construct_note': 'named_largest_nn_spacing_proxy_change_original_defensive_line_gap_unresolved',
        }


def deterministic_b0_score(seed: int, match_id: str, period: int, source_frame_id: int, team_id: str) -> float:
    """Deterministic pseudorandom U(0, 1) score strictly independent of tracking, events, and labels."""
    payload = f'{seed}|{match_id}|{period}|{source_frame_id}|{team_id}'.encode('utf-8')
    digest = hashlib.sha256(payload).digest()
    val_int = int.from_bytes(digest[:8], 'big')
    return round(val_int / float(1 << 64), 8)


def compute_symmetric_baseline_candidates(
    exposure_rows: Sequence[Dict[str, Any]],
    temporal_rows_by_key: Dict[Tuple[str, int, int, int], Dict[str, Any]],
    config: Optional[PrecursorBaselineConfig] = None,
) -> Dict[str, Any]:
    """Compute symmetric home/away B0-B3 ranking candidates across tracking-eligible A exposure anchors.

    Retains full exposure denominator counts while separating inactive anchors from tactical candidates.
    """
    cfg = config or PrecursorBaselineConfig()
    rows: List[Dict[str, Any]] = []
    denom_counts = {
        'nominal_anchors_total': len(exposure_rows),
        'tracking_eligible_total': 0,
        'tactical_candidate_anchors_active_or_unknown': 0,
        'excluded_inactive_ball_anchors': 0,
        'excluded_quality_anchors': 0,
    }

    for exp in exposure_rows:
        if not exp.get('tracking_eligible', False):
            denom_counts['excluded_quality_anchors'] += 1
            continue
        denom_counts['tracking_eligible_total'] += 1
        bip = exp.get('ball_in_play_status', 'unknown')
        if bip == 'inactive':
            denom_counts['excluded_inactive_ball_anchors'] += 1
            continue

        denom_counts['tactical_candidate_anchors_active_or_unknown'] += 1
        key = (
            str(exp['match_id']),
            int(exp['period']),
            int(exp['anchor_source_frame_id']),
            int(exp['anchor_canonical_index']),
        )
        t_rec = temporal_rows_by_key.get(key)
        if t_rec is None:
            raise KeyError(f'missing 002F temporal record for exact exposure key {key}')
        h_rec = t_rec['horizons'].get(cfg.horizon_key)
        if h_rec is None:
            raise KeyError(f'missing horizon {cfg.horizon_key} in temporal record {key}')

        fixed_reach = h_rec.get('reachability_fixed_anchor_query_delta', {})
        geom_map = h_rec.get('matched_team_geometry', {})

        for tid in ('home', 'away'):
            b0 = deterministic_b0_score(cfg.b0_seed, key[0], key[1], key[2], tid)
            tg = geom_map.get(tid, {})
            d_hull = tg.get('delta_convex_hull_area_m2') if tg.get('comparable') else None
            d_nn = tg.get('delta_nn_max_m') if tg.get('comparable') else None
            b1_pos = max(0.0, float(d_hull)) if d_hull is not None else None
            b2_pos = max(0.0, float(d_nn)) if d_nn is not None else None

            # B3: opposing team arrival advantage increase at fixed anchor spatial query q = ball(t).
            # In 002D, M = L/U_away - U/L_home > 0 means HOME arrives earlier.
            # So opposing arrival advantage for 'home' is -M; for 'away' is +M.
            if fixed_reach.get('comparable'):
                d_mid_m = float(fixed_reach['delta_midpoint_s'])
                d_lo_m, d_hi_m = fixed_reach['delta_interval_s']
                if tid == 'home':
                    b3_signed = round(-d_mid_m, 6)
                    b3_interval = [round(-float(d_hi_m), 6), round(-float(d_lo_m), 6)]
                else:
                    b3_signed = round(d_mid_m, 6)
                    b3_interval = [round(float(d_lo_m), 6), round(float(d_hi_m), 6)]
                b3_pos = max(0.0, b3_signed)
            else:
                b3_signed = None
                b3_interval = None
                b3_pos = None

            rows.append({
                'model_version': cfg.model_version,
                'match_id': key[0],
                'period': key[1],
                'source_frame_id': key[2],
                'canonical_index': key[3],
                'source_timestamp_s': float(exp['anchor_time_s']),
                'team_id': tid,
                'context_status': 'active' if bip == 'active' else 'context_unknown',
                'ball_in_play_status': bip,
                'inferred_defending_team': False,
                'b0_random_priority': b0,
                'b1_hull_delta_signed_m2': d_hull,
                'b1_hull_pos_expansion_m2': b1_pos,
                'b2_nn_max_delta_signed_m': d_nn,
                'b2_nn_max_pos_change_m': b2_pos,
                'b2_construct_status': 'largest_nn_spacing_proxy_original_b2_line_gap_unresolved',
                'b3_opp_arrival_adv_delta_s': b3_signed,
                'b3_opp_arrival_adv_interval_s': b3_interval,
                'b3_opp_arrival_adv_pos_change_s': b3_pos,
            })

    # Compute causal threshold + refractory triggers (strictly chronological past-only, zero future peeking)
    causal_counts = {'B0': 0, 'B1_hull_pos_expansion_m2': 0, 'B2_nn_max_pos_change_m': 0, 'B3_opp_arrival_adv_pos_change_s': 0}
    last_trigger: Dict[Tuple[str, str], Tuple[int, float]] = {}
    score_fields = {
        'B0': ('b0_random_priority', cfg.causal_threshold_b0),
        'B1_hull_pos_expansion_m2': ('b1_hull_pos_expansion_m2', cfg.causal_threshold_b1_m2),
        'B2_nn_max_pos_change_m': ('b2_nn_max_pos_change_m', cfg.causal_threshold_b2_m),
        'B3_opp_arrival_adv_pos_change_s': ('b3_opp_arrival_adv_pos_change_s', cfg.causal_threshold_b3_s),
    }

    sorted_rows = sorted(rows, key=lambda r: (r['team_id'], r['period'], r['source_timestamp_s']))
    for bname, (field, thresh) in score_fields.items():
        last_trigger.clear()
        for r in sorted_rows:
            val = r[field]
            trig = False
            if val is not None and float(val) >= thresh:
                pkey = (r['team_id'], f"{r['period']}")
                prev = last_trigger.get(pkey)
                if prev is None or (float(r['source_timestamp_s']) - prev[1]) >= cfg.causal_refractory_s - 1e-9:
                    trig = True
                    last_trigger[pkey] = (r['period'], float(r['source_timestamp_s']))
                    causal_counts[bname] += 1
            r[f'causal_alert_{bname}'] = trig

    # Offline retrospective equal-budget top-K tag (labelled explicitly NOT online)
    # Budget per team stream = floor(budget_per_eligible90 * (eligible_minutes / 90))
    n_anchors_tactical = denom_counts['tactical_candidate_anchors_active_or_unknown']
    eligible_minutes = (n_anchors_tactical * 5.0) / 60.0
    budget_per_team = max(1, int(math.floor(cfg.retrospective_budget_per_eligible90 * (eligible_minutes / 90.0)))) if n_anchors_tactical > 0 else 0

    for bname, (field, _) in score_fields.items():
        for r in rows:
            r[f'retrospective_top_budget_{bname}'] = False
        for tid in ('home', 'away'):
            t_candidates = [r for r in rows if r['team_id'] == tid and r[field] is not None]
            t_candidates.sort(key=lambda r: (-float(r[field]), r['period'], r['canonical_index']))
            for r in t_candidates[:budget_per_team]:
                r[f'retrospective_top_budget_{bname}'] = True

    return {
        'config': cfg.to_dict(),
        'exposure_denominators': denom_counts,
        'eligible_minutes_in_tactical_view': round(eligible_minutes, 4),
        'retrospective_budget_per_team': budget_per_team,
        'causal_online_alert_counts': causal_counts,
        'evaluation_status': 'EVALUATION_BLOCKED_NO_LABELS',
        'candidates': rows,
    }
