"""
Causal Possession State Machine & Phase Interval Builder (Phase 04).

Evaluates ball-in-play status, observed-event vs tracking-inferred possession,
contested duels, absent-ball abstention, hysteresis against brief flicker, and
rule-based team phases strictly using causal information (frame <= t).
"""

from __future__ import annotations

from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple
import numpy as np

from tempo.data.world_state import EventReference, TeamSide
from tempo.tactical.state_contract import (
    BallInPlayState,
    PossessionInterval,
    PossessionStateSnapshot,
    PossessionStatus,
    TacticalStateConfig,
    TeamPhaseLabel,
)


_IN_PLAY_EVENT_TYPES = frozenset({"PASS", "CARRY", "SHOT", "RECOVERY", "SET PIECE", "CHALLENGE"})
_DEAD_BALL_EVENT_TYPES = frozenset({"BALL OUT"})


class CausalPossessionStateMachine:
    """Sequential causal state machine processing canonical match-fixed frames one by one."""

    def __init__(
        self,
        config: TacticalStateConfig,
        pitch_length_m: float,
        pitch_width_m: float,
        home_player_ids: Tuple[str, ...],
        away_player_ids: Tuple[str, ...],
    ):
        self.config = config
        self.pitch_length_m = float(pitch_length_m)
        self.pitch_width_m = float(pitch_width_m)
        self.home_player_ids = home_player_ids
        self.away_player_ids = away_player_ids
        self.reset()

    def reset(self) -> None:
        self._current_period: Optional[int] = None
        self._committed_team: Optional[TeamSide] = None
        self._committed_status: PossessionStatus = "unknown"
        self._committed_carrier_id: Optional[str] = None
        self._last_settled_team: Optional[TeamSide] = None
        self._last_turnover_time_sec: Optional[float] = None
        self._last_in_play_time_sec: Optional[float] = None

        # Causal dwell accumulator for hysteresis on possession changes
        self._pending_key: Optional[Tuple[Optional[TeamSide], PossessionStatus]] = None
        self._pending_start_time_sec: Optional[float] = None

        # Contiguous interval accumulator (purely incremental, never peeks ahead)
        self._interval_id: int = 0
        self._interval_start_idx: int = 0
        self._interval_start_fid: int = 0
        self._interval_start_time: float = 0.0
        self._interval_team: Optional[TeamSide] = None
        self._interval_status: PossessionStatus = "unknown"
        self._interval_ball_state: BallInPlayState = "unknown"
        self._interval_frames: int = 0
        self._home_phase_counts: Counter = Counter()
        self._away_phase_counts: Counter = Counter()
        self._closed_intervals: List[PossessionInterval] = []
        self._open_interval: Optional[PossessionInterval] = None

    def _reset_period(self, period: int) -> None:
        self._current_period = int(period)
        self._committed_team = None
        self._committed_status = "unknown"
        self._committed_carrier_id = None
        self._last_settled_team = None
        self._last_turnover_time_sec = None
        self._last_in_play_time_sec = None
        self._pending_key = None
        self._pending_start_time_sec = None

    @staticmethod
    def _nearest_valid_player(
        ball_xy: np.ndarray,
        positions: np.ndarray,
        velocities: Optional[np.ndarray],
        xy_valid: np.ndarray,
        vel_valid: Optional[np.ndarray],
        player_ids: Tuple[str, ...],
        reaction_time_sec: float,
        max_speed_mps: float,
    ) -> Tuple[Optional[str], Optional[float], Optional[float]]:
        if len(positions) == 0:
            return None, None, None
        valid_mask = np.isfinite(positions[:, 0]) & np.isfinite(positions[:, 1]) & xy_valid
        idxs = np.where(valid_mask)[0]
        if len(idxs) == 0:
            return None, None, None

        pts = positions[idxs, :2]
        dists = np.linalg.norm(pts - ball_xy[:2], axis=1)
        min_pos = int(np.argmin(dists))
        min_idx = int(idxs[min_pos])
        min_dist = float(dists[min_pos])

        if velocities is not None and len(velocities) == len(positions):
            v_sub = velocities[idxs, :2]
            v_ok = np.isfinite(v_sub[:, 0]) & np.isfinite(v_sub[:, 1])
            if vel_valid is not None:
                v_ok = v_ok & vel_valid[idxs]
            v_eff = np.where(v_ok[:, np.newaxis], v_sub, 0.0)
        else:
            v_eff = np.zeros_like(pts)
        react_pts = pts + v_eff * reaction_time_sec
        ttis = reaction_time_sec + np.linalg.norm(react_pts - ball_xy[:2], axis=1) / max_speed_mps
        min_tti = float(np.min(ttis))

        pid = player_ids[min_idx] if min_idx < len(player_ids) else None
        return pid, min_dist, min_tti

    @staticmethod
    def _team_phase(
        team: TeamSide,
        possession_team: Optional[TeamSide],
        ball_state: BallInPlayState,
        ball_x_team_m: Optional[float],
        pitch_length_m: float,
        is_turnover: bool,
    ) -> TeamPhaseLabel:
        if ball_state == "out_of_play":
            return "out_of_play"
        if possession_team is None:
            return "unknown"
        if possession_team == team:
            if is_turnover:
                return "transition_attack"
            if ball_x_team_m is None or not np.isfinite(ball_x_team_m):
                return "unknown"
            if ball_x_team_m < pitch_length_m / 3.0:
                return "build_up"
            if ball_x_team_m < 2.0 * pitch_length_m / 3.0:
                return "progression"
            return "final_third"
        return "transition_defense" if is_turnover else "defensive_block"

    def step(
        self,
        *,
        frame_idx: int,
        period: int,
        source_frame_id: int,
        time_sec: float,
        home_xy_m: np.ndarray,
        home_vel_mps: Optional[np.ndarray],
        home_xy_valid: np.ndarray,
        home_vel_valid: Optional[np.ndarray],
        away_xy_m: np.ndarray,
        away_vel_mps: Optional[np.ndarray],
        away_xy_valid: np.ndarray,
        away_vel_valid: Optional[np.ndarray],
        ball_xy_m: np.ndarray,
        ball_vel_mps: Optional[np.ndarray],
        ball_xy_valid: bool,
        ball_vel_valid: bool,
        home_attacks_ltr: bool,
        away_attacks_ltr: bool,
        causal_events: Sequence[EventReference] = (),
    ) -> PossessionStateSnapshot:
        """
        Advances possession & team phase causally for frame `frame_idx`.
        `causal_events` MUST only contain events whose `start_frame_id <= source_frame_id`.
        """
        if self._current_period is None or int(period) != self._current_period:
            self._reset_period(int(period))

        # 1. Determine causal active event anchored at or recently preceding source_frame_id
        latest_event: Optional[EventReference] = None
        for ev in causal_events:
            if ev.period != period or ev.start_frame_id is None or ev.start_frame_id > source_frame_id:
                continue
            if latest_event is None or ev.start_frame_id >= (latest_event.start_frame_id or -1):
                latest_event = ev

        ev_is_exact = (
            latest_event is not None
            and latest_event.start_frame_id == source_frame_id
        )
        ev_age_sec = (
            float(time_sec - float(latest_event.start_time_sec))
            if (latest_event is not None and latest_event.start_time_sec is not None)
            else (0.0 if ev_is_exact else np.inf)
        )
        ev_is_recent = (
            latest_event is not None
            and 0.0 <= ev_age_sec <= self.config.event_carryover_sec
        )

        # 2. Ball-in-play state check
        b_ok = bool(ball_xy_valid and np.isfinite(ball_xy_m[0]) and np.isfinite(ball_xy_m[1]))
        ball_speed = (
            float(np.hypot(ball_vel_mps[0], ball_vel_mps[1]))
            if (ball_vel_valid and ball_vel_mps is not None and np.isfinite(ball_vel_mps[0]) and np.isfinite(ball_vel_mps[1]))
            else None
        )

        if latest_event is not None and latest_event.event_type in _DEAD_BALL_EVENT_TYPES and ev_is_exact:
            ball_state: BallInPlayState = "out_of_play"
        elif not b_ok:
            ball_state = "unknown"
        else:
            tol = self.config.oob_tolerance_m
            in_bounds = (
                -tol <= ball_xy_m[0] <= self.pitch_length_m + tol
                and -tol <= ball_xy_m[1] <= self.pitch_width_m + tol
            )
            ball_state = "in_play" if in_bounds else "out_of_play"

        # 3. Nearest valid Home & Away candidates
        if b_ok and ball_state == "in_play":
            nh_id, nh_dist, nh_tti = self._nearest_valid_player(
                ball_xy_m, home_xy_m, home_vel_mps, home_xy_valid, home_vel_valid,
                self.home_player_ids, self.config.reaction_time_sec, self.config.max_speed_mps,
            )
            na_id, na_dist, na_tti = self._nearest_valid_player(
                ball_xy_m, away_xy_m, away_vel_mps, away_xy_valid, away_vel_valid,
                self.away_player_ids, self.config.reaction_time_sec, self.config.max_speed_mps,
            )
        else:
            nh_id, nh_dist, nh_tti = None, None, None
            na_id, na_dist, na_tti = None, None, None

        # 4. Raw candidate evidence at time t
        cand_team: Optional[TeamSide] = None
        cand_status: PossessionStatus = "unknown"
        cand_carrier: Optional[str] = None
        evidence_source: str = "insufficient_evidence"
        source_ev_idx: Optional[int] = None

        if ball_state == "out_of_play":
            cand_team = None
            cand_status = "unknown"
            cand_carrier = None
            evidence_source = "ball_out_of_play"
            if latest_event is not None and latest_event.event_type in _DEAD_BALL_EVENT_TYPES:
                source_ev_idx = latest_event.event_index
        elif not b_ok:
            cand_team = None
            cand_status = "unknown"
            cand_carrier = None
            evidence_source = "insufficient_evidence"
        else:
            self._last_in_play_time_sec = time_sec
            # Check direct tracking proximity & duel conditions
            h_in_ctrl = nh_dist is not None and nh_dist <= self.config.control_radius_m
            a_in_ctrl = na_dist is not None and na_dist <= self.config.control_radius_m
            h_near = nh_dist is not None and nh_dist <= self.config.contested_radius_m
            a_near = na_dist is not None and na_dist <= self.config.contested_radius_m

            tracking_contested = False
            tracking_team: Optional[TeamSide] = None
            tracking_carrier: Optional[str] = None

            if h_near and a_near and nh_dist is not None and na_dist is not None:
                dist_diff = abs(nh_dist - na_dist)
                tti_diff = (
                    abs(nh_tti - na_tti)
                    if (nh_tti is not None and na_tti is not None)
                    else np.inf
                )
                if dist_diff <= self.config.distance_tie_margin_m or tti_diff <= self.config.arrival_tie_margin_sec:
                    tracking_contested = True
                elif nh_dist < na_dist:
                    tracking_team, tracking_carrier = TeamSide.HOME, nh_id
                else:
                    tracking_team, tracking_carrier = TeamSide.AWAY, na_id
            elif h_in_ctrl and not a_near:
                tracking_team, tracking_carrier = TeamSide.HOME, nh_id
            elif a_in_ctrl and not h_near:
                tracking_team, tracking_carrier = TeamSide.AWAY, na_id
            elif h_near and not a_near:
                tracking_team, tracking_carrier = TeamSide.HOME, nh_id
            elif a_near and not h_near:
                tracking_team, tracking_carrier = TeamSide.AWAY, na_id

            # Exact in-play event overrides unless clearly contested in tracking duel
            if (
                latest_event is not None
                and ev_is_exact
                and latest_event.team is not None
                and latest_event.event_type in _IN_PLAY_EVENT_TYPES
                and not tracking_contested
            ):
                cand_team = latest_event.team
                cand_status = "observed_event"
                source_ev_idx = latest_event.event_index
                evidence_source = "source_event"
                cand_carrier = latest_event.actor_player_id or (
                    nh_id if cand_team == TeamSide.HOME and h_near else (
                        na_id if cand_team == TeamSide.AWAY and a_near else None
                    )
                )
            elif tracking_contested:
                cand_team = None
                cand_status = "contested"
                cand_carrier = None
                evidence_source = "tracking_distance_arrival"
            elif tracking_team is not None:
                cand_team = tracking_team
                cand_status = "inferred"
                cand_carrier = tracking_carrier
                evidence_source = "tracking_distance_arrival"
                # If tracking team matches recent causal event team, annotate event support cleanly
                if (
                    ev_is_recent
                    and latest_event is not None
                    and latest_event.team == tracking_team
                    and latest_event.event_type in _IN_PLAY_EVENT_TYPES
                ):
                    cand_status = "observed_event"
                    source_ev_idx = latest_event.event_index
                    evidence_source = "source_event"
            elif (
                ev_is_recent
                and latest_event is not None
                and latest_event.team is not None
                and latest_event.event_type in _IN_PLAY_EVENT_TYPES
            ):
                cand_team = latest_event.team
                cand_status = "observed_event"
                source_ev_idx = latest_event.event_index
                evidence_source = "source_event"
                cand_carrier = latest_event.actor_player_id
            elif (
                self._committed_team is not None
                and ball_speed is not None
                and ball_speed >= self.config.ball_high_speed_mps
                and self._last_settled_time_sec is not None
                and (time_sec - self._last_settled_time_sec) <= self.config.in_flight_carry_sec
            ):
                # Ball is fast in flight with nobody near -> carry settled possession through flight
                cand_team = self._committed_team
                cand_status = "inferred"
                cand_carrier = None
                evidence_source = "hysteresis_hold"
            else:
                cand_team = None
                cand_status = "unknown"
                cand_carrier = None
                evidence_source = "insufficient_evidence"

        # 5. Causal hysteresis commit vs hold
        if cand_status == "observed_event" or ball_state != "in_play":
            # Direct observed event or out-of-play/absent ball commits cleanly
            self._commit_state(cand_team, cand_status, cand_carrier, time_sec)
            self._pending_key = None
            self._pending_start_time_sec = None
        else:
            cand_key = (cand_team, cand_status)
            cur_key = (self._committed_team, self._committed_status)
            if cand_key == cur_key:
                self._pending_key = None
                self._pending_start_time_sec = None
                self._committed_carrier_id = cand_carrier
                if self._committed_team is not None and evidence_source == "tracking_distance_arrival":
                    self._last_settled_time_sec = time_sec
            elif self._committed_team is None or self.config.switch_hysteresis_sec <= 0.0:
                self._commit_state(cand_team, cand_status, cand_carrier, time_sec)
                self._pending_key = None
                self._pending_start_time_sec = None
            else:
                # Track continuous causal dwell before overturning committed possession
                if self._pending_key != cand_key:
                    self._pending_key = cand_key
                    self._pending_start_time_sec = time_sec
                dwell = float(time_sec - (self._pending_start_time_sec or time_sec))
                if dwell >= self.config.switch_hysteresis_sec:
                    self._commit_state(cand_team, cand_status, cand_carrier, time_sec)
                    self._pending_key = None
                    self._pending_start_time_sec = None
                else:
                    # Hold prior state cleanly (causal anti-flicker hysteresis)
                    evidence_source = "hysteresis_hold"
                    cand_team = self._committed_team
                    cand_status = self._committed_status
                    cand_carrier = self._committed_carrier_id

        # Check turnover transition flag causally
        is_turnover = (
            self._committed_team is not None
            and self._last_turnover_time_sec is not None
            and 0.0 <= (time_sec - self._last_turnover_time_sec) <= self.config.transition_window_sec
        )

        # 6. Compute rule-based team phases in each team's own L->R frame
        if b_ok and ball_state == "in_play":
            ball_x_home = float(ball_xy_m[0]) if home_attacks_ltr else float(self.pitch_length_m - ball_xy_m[0])
            ball_x_away = float(ball_xy_m[0]) if away_attacks_ltr else float(self.pitch_length_m - ball_xy_m[0])
        else:
            ball_x_home = None
            ball_x_away = None

        home_phase = self._team_phase(
            TeamSide.HOME, self._committed_team, ball_state, ball_x_home, self.pitch_length_m, is_turnover
        )
        away_phase = self._team_phase(
            TeamSide.AWAY, self._committed_team, ball_state, ball_x_away, self.pitch_length_m, is_turnover
        )

        # 7. Update causal possession interval accumulator
        interval_id = self._update_intervals(
            frame_idx=frame_idx,
            period=period,
            source_frame_id=source_frame_id,
            time_sec=time_sec,
            team=self._committed_team,
            status=self._committed_status,
            ball_state=ball_state,
            home_phase=home_phase,
            away_phase=away_phase,
        )

        return PossessionStateSnapshot(
            possession_team=self._committed_team,
            possession_status=self._committed_status,
            ball_in_play_state=ball_state,
            carrier_player_id=self._committed_carrier_id,
            home_phase=home_phase,
            away_phase=away_phase,
            evidence_source=evidence_source,  # type: ignore[arg-type]
            source_event_index=source_ev_idx,
            nearest_home_player_id=nh_id,
            nearest_home_dist_m=round(nh_dist, 4) if nh_dist is not None else None,
            nearest_away_player_id=na_id,
            nearest_away_dist_m=round(na_dist, 4) if na_dist is not None else None,
            interval_id=interval_id,
            is_turnover_transition=bool(is_turnover),
        )

    def _commit_state(
        self,
        new_team: Optional[TeamSide],
        new_status: PossessionStatus,
        new_carrier: Optional[str],
        time_sec: float,
    ) -> None:
        if new_team is not None:
            if self._last_settled_team is not None and self._last_settled_team != new_team:
                self._last_turnover_time_sec = time_sec
            self._last_settled_team = new_team
            self._last_settled_time_sec = time_sec
        self._committed_team = new_team
        self._committed_status = new_status
        self._committed_carrier_id = new_carrier

    _last_settled_time_sec: Optional[float] = None

    def _update_intervals(
        self,
        *,
        frame_idx: int,
        period: int,
        source_frame_id: int,
        time_sec: float,
        team: Optional[TeamSide],
        status: PossessionStatus,
        ball_state: BallInPlayState,
        home_phase: TeamPhaseLabel,
        away_phase: TeamPhaseLabel,
    ) -> int:
        same_interval = (
            self._open_interval is not None
            and self._open_interval.period == period
            and self._interval_team == team
            and self._interval_status == status
            and self._interval_ball_state == ball_state
        )
        if not same_interval:
            if self._open_interval is not None:
                self._closed_intervals.append(self._open_interval)
            self._interval_id += 1
            self._interval_start_idx = int(frame_idx)
            self._interval_start_fid = int(source_frame_id)
            self._interval_start_time = float(time_sec)
            self._interval_team = team
            self._interval_status = status
            self._interval_ball_state = ball_state
            self._interval_frames = 0
            self._home_phase_counts = Counter()
            self._away_phase_counts = Counter()

        self._interval_frames += 1
        self._home_phase_counts[home_phase] += 1
        self._away_phase_counts[away_phase] += 1

        dom_home = self._home_phase_counts.most_common(1)[0][0]
        dom_away = self._away_phase_counts.most_common(1)[0][0]
        self._open_interval = PossessionInterval(
            interval_id=self._interval_id,
            period=int(period),
            start_frame_idx=self._interval_start_idx,
            end_frame_idx=int(frame_idx),
            start_source_frame_id=self._interval_start_fid,
            end_source_frame_id=int(source_frame_id),
            start_time_sec=round(self._interval_start_time, 4),
            end_time_sec=round(float(time_sec), 4),
            duration_sec=round(max(0.0, float(time_sec) - self._interval_start_time), 4),
            possession_team=team,
            possession_status=status,
            ball_in_play_state=ball_state,
            dominant_phase_home=dom_home,
            dominant_phase_away=dom_away,
            frame_count=self._interval_frames,
        )
        return self._interval_id

    def get_intervals(self) -> Tuple[PossessionInterval, ...]:
        if self._open_interval is None:
            return tuple(self._closed_intervals)
        return tuple(self._closed_intervals) + (self._open_interval,)
