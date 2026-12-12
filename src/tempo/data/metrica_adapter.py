"""
Canonical Metrica Sports Adapter & Key-Based Synchronization Engine (Phase 02).

Replaces positional row-by-row alignment with explicit (period, source_frame_id)
synchronization, clock consistency verification, ball discrepancy handling,
match-scoped player identity registration, file digest provenance (without local
filesystem paths), and exact source event frame anchoring.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from tempo.data.world_state import (
    AttackDirection,
    CoordinateConvention,
    EventAnchor,
    EventReference,
    FeatureMode,
    MatchMetadata,
    MatchWorldState,
    PlayerRegistration,
    STATUS_TO_CODE,
    ObservationStatus,
    TeamSide,
    WORLD_STATE_SCHEMA_VERSION,
    WorldStateProvenance,
)
from tempo.data.kinematics import KinematicsConfig, compute_kinematics


METRICA_ADAPTER_VERSION = "2.0.0"

_FILE_DIGEST_CACHE: Dict[Tuple[str, int, int], str] = {}


class TrackingSyncError(ValueError):
    """Typed diagnostic base exception for tracking/event synchronization failures."""


class DuplicateFrameKeyError(TrackingSyncError):
    """Raised when duplicate (period, source_frame_id) rows appear within a team stream."""


class ClockMismatchError(TrackingSyncError):
    """Raised when Home/Away clocks disagree beyond tolerance or clocks move backward."""


class BallConflictError(TrackingSyncError):
    """Raised under strict policy when Home and Away ball streams disagree beyond tolerance."""


def metrica_sample_game1_directions() -> Dict[int, Dict[TeamSide, AttackDirection]]:
    """
    Verified Sample Game 1 direction conventions:
    - Period 1: Home defends x=0 -> attacks L->R (toward x=105); Away attacks R->L.
    - Period 2: Teams swap ends (Home attacks R->L; Away attacks L->R).
    """
    return {
        1: {TeamSide.HOME: AttackDirection.LEFT_TO_RIGHT, TeamSide.AWAY: AttackDirection.RIGHT_TO_LEFT},
        2: {TeamSide.HOME: AttackDirection.RIGHT_TO_LEFT, TeamSide.AWAY: AttackDirection.LEFT_TO_RIGHT},
    }


def _file_sha256(filepath: Path) -> str:
    stat = filepath.stat()
    cache_key = (str(filepath.resolve()), int(stat.st_mtime_ns), int(stat.st_size))
    if cache_key in _FILE_DIGEST_CACHE:
        return _FILE_DIGEST_CACHE[cache_key]
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    digest = h.hexdigest()
    _FILE_DIGEST_CACHE[cache_key] = digest
    return digest


class MetricaMatchConfig(BaseModel):
    """Configuration contract allowing arbitrary local Metrica-format matches."""
    model_config = ConfigDict(frozen=True)

    match_id: str = Field(default="metrica_game_1", min_length=1)
    source_provider: str = Field(default="metrica_open", min_length=1)
    is_synthetic: bool = False
    home_team_name: str = "Home"
    away_team_name: str = "Away"
    nominal_fps: Optional[float] = Field(default=None, gt=0.0)
    pitch_length_m: float = Field(default=105.0, gt=0.0)
    pitch_width_m: float = Field(default=68.0, gt=0.0)
    home_file: str = "Sample_Game_1_RawTrackingData_Home_Team.csv"
    away_file: str = "Sample_Game_1_RawTrackingData_Away_Team.csv"
    events_file: str = "Sample_Game_1_RawEventsData.csv"
    attack_directions: Optional[Dict[int, Dict[TeamSide, AttackDirection]]] = None
    time_tolerance_sec: float = Field(default=1e-3, ge=0.0)
    join_policy: Literal["outer", "inner"] = "outer"
    ball_tolerance_m: float = Field(default=0.05, ge=0.0)
    ball_conflict_policy: Literal["primary_flagged", "mark_missing", "raise"] = "primary_flagged"


def _parse_float(raw: str) -> float:
    s = raw.strip() if raw is not None else ""
    if not s or s.lower() == "nan":
        return float("nan")
    try:
        return float(s)
    except ValueError:
        return float("nan")


class MetricaCanonicalAdapter:
    """Authoritative canonical ingestion and synchronization adapter for Metrica data."""

    def __init__(self, data_dir: str | Path = "data/metrica", config: Optional[MetricaMatchConfig] = None):
        self.data_dir = Path(data_dir)
        self.config = config or MetricaMatchConfig(
            attack_directions=metrica_sample_game1_directions()
        )

    def _resolve_team_directions(self) -> Dict[int, Dict[TeamSide, AttackDirection]]:
        if self.config.attack_directions is not None:
            return self.config.attack_directions
        # Arbitrary matches without explicit convention remain explicitly unknown (no outcome guessing).
        return {}

    def _parse_team_csv(
        self,
        filepath: Path,
        side: TeamSide,
        frame_start: Optional[int],
        frame_end: Optional[int],
        period_filter: Optional[int],
    ) -> Dict[str, Any]:
        if not filepath.exists():
            raise FileNotFoundError(f"{side.value} tracking file not found.")

        length_m = self.config.pitch_length_m
        width_m = self.config.pitch_width_m
        rows_by_key: Dict[Tuple[int, int], Tuple[float, np.ndarray, np.ndarray, Tuple[float, float], bool]] = {}

        with open(filepath, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            _team_header = next(reader, None)
            jersey_header = next(reader, None)
            col_header = next(reader, None)
            if not jersey_header or not col_header or len(col_header) < 5:
                raise TrackingSyncError(f"Malformed Metrica CSV headers in {filepath.name}.")

            ball_x_col = None
            for idx, col_name in enumerate(col_header):
                if col_name.strip().lower() == "ball":
                    ball_x_col = idx
                    break
            if ball_x_col is None:
                ball_x_col = len(col_header) - 2
            ball_y_col = ball_x_col + 1

            roster: List[PlayerRegistration] = []
            col_pairs: List[Tuple[int, int]] = []
            for c_idx in range(3, ball_x_col, 2):
                jersey = jersey_header[c_idx].strip() if c_idx < len(jersey_header) else ""
                if not jersey:
                    continue
                label = col_header[c_idx].strip() if c_idx < len(col_header) else f"Player{jersey}"
                if not label:
                    label = f"Player{jersey}"
                reg_idx = len(roster)
                roster.append(
                    PlayerRegistration(
                        player_id=f"{self.config.match_id}:{side.value}:{label}",
                        team=side,
                        roster_index=reg_idx,
                        source_player_label=label,
                        shirt_number=jersey,
                        identity_scope="match_scoped_jersey_label",
                    )
                )
                col_pairs.append((c_idx, c_idx + 1))

            n_players = len(col_pairs)

            for raw_line in f:
                if not raw_line or not raw_line.strip():
                    continue
                if '"' not in raw_line and (frame_start is not None or frame_end is not None or period_filter is not None):
                    head_parts = raw_line.split(",", 3)
                    if len(head_parts) >= 3:
                        try:
                            p_fast = int(head_parts[0].strip())
                            f_fast = int(head_parts[1].strip())
                            if period_filter is not None and p_fast != period_filter:
                                continue
                            if frame_start is not None and f_fast < frame_start:
                                continue
                            if frame_end is not None and f_fast > frame_end:
                                continue
                        except ValueError:
                            pass

                raw_row = next(csv.reader([raw_line]))
                if not raw_row or len(raw_row) < 3:
                    continue
                try:
                    period = int(raw_row[0].strip())
                    fid = int(raw_row[1].strip())
                    ts = float(raw_row[2].strip())
                except (ValueError, IndexError):
                    continue

                if not np.isfinite(ts) or period < 1 or fid < 0:
                    raise ClockMismatchError(
                        f"Non-finite or invalid key/time in {side.value} tracking row: period={period}, frame={fid}"
                    )

                if period_filter is not None and period != period_filter:
                    continue
                if frame_start is not None and fid < frame_start:
                    continue
                if frame_end is not None and fid > frame_end:
                    continue

                key = (period, fid)
                if key in rows_by_key:
                    raise DuplicateFrameKeyError(
                        f"Duplicate frame key {key} in {side.value} stream ({filepath.name})."
                    )

                xy = np.full((n_players, 2), np.nan, dtype=float)
                xy_valid = np.zeros(n_players, dtype=bool)
                for p_i, (xc, yc) in enumerate(col_pairs):
                    if yc >= len(raw_row):
                        continue
                    rx = _parse_float(raw_row[xc])
                    ry = _parse_float(raw_row[yc])
                    if np.isfinite(rx) and np.isfinite(ry):
                        xy[p_i, 0] = rx * length_m
                        xy[p_i, 1] = (1.0 - ry) * width_m
                        xy_valid[p_i] = True

                bx = _parse_float(raw_row[ball_x_col]) if ball_x_col < len(raw_row) else float("nan")
                by = _parse_float(raw_row[ball_y_col]) if ball_y_col < len(raw_row) else float("nan")
                if np.isfinite(bx) and np.isfinite(by):
                    b_xy = (bx * length_m, (1.0 - by) * width_m)
                    b_ok = True
                else:
                    b_xy = (float("nan"), float("nan"))
                    b_ok = False

                rows_by_key[key] = (ts, xy, xy_valid, b_xy, b_ok)

        # Deterministic sort by (period, source_frame_id) handles shuffled CSV rows cleanly
        sorted_keys = sorted(rows_by_key.keys())
        for idx in range(1, len(sorted_keys)):
            prev_k = sorted_keys[idx - 1]
            curr_k = sorted_keys[idx]
            if prev_k[0] == curr_k[0]:
                prev_t = rows_by_key[prev_k][0]
                curr_t = rows_by_key[curr_k][0]
                if curr_t <= prev_t:
                    raise ClockMismatchError(
                        f"Non-increasing timestamp in {side.value} stream at key {curr_k}: {prev_t} -> {curr_t}"
                    )

        return {
            "roster": tuple(roster),
            "rows": rows_by_key,
            "keys": sorted_keys,
            "sha256": _file_sha256(filepath),
            "filename": filepath.name,
        }

    def load_events(self, roster_lookup: Optional[Dict[str, str]] = None) -> List[EventReference]:
        """Loads events mapped to canonical EventReference records."""
        filepath = self.data_dir / self.config.events_file
        if not filepath.exists():
            raise FileNotFoundError(f"Events file not found in {self.data_dir}")

        L = self.config.pitch_length_m
        W = self.config.pitch_width_m
        events: List[EventReference] = []

        with open(filepath, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader):
                raw_team = (row.get("Team") or "").strip()
                team_enum: Optional[TeamSide] = None
                if raw_team.lower() == "home":
                    team_enum = TeamSide.HOME
                elif raw_team.lower() == "away":
                    team_enum = TeamSide.AWAY

                period = int(row["Period"]) if (row.get("Period") or "").strip() else 1
                sf = int(row["Start Frame"]) if (row.get("Start Frame") or "").strip() else None
                ef = int(row["End Frame"]) if (row.get("End Frame") or "").strip() else None
                st = float(row["Start Time [s]"]) if (row.get("Start Time [s]") or "").strip() else None
                et = float(row["End Time [s]"]) if (row.get("End Time [s]") or "").strip() else None

                sx_raw = _parse_float(row.get("Start X", ""))
                sy_raw = _parse_float(row.get("Start Y", ""))
                ex_raw = _parse_float(row.get("End X", ""))
                ey_raw = _parse_float(row.get("End Y", ""))

                start_xy = (sx_raw * L, (1.0 - sy_raw) * W) if (np.isfinite(sx_raw) and np.isfinite(sy_raw)) else None
                end_xy = (ex_raw * L, (1.0 - ey_raw) * W) if (np.isfinite(ex_raw) and np.isfinite(ey_raw)) else None

                actor_lbl = (row.get("From") or "").strip()
                target_lbl = (row.get("To") or "").strip()
                actor_id = None
                if actor_lbl and team_enum is not None:
                    candidate = f"{self.config.match_id}:{team_enum.value}:{actor_lbl}"
                    actor_id = candidate if (roster_lookup is None or candidate in roster_lookup) else None
                target_id = None
                if target_lbl and team_enum is not None:
                    candidate_t = f"{self.config.match_id}:{team_enum.value}:{target_lbl}"
                    target_id = candidate_t if (roster_lookup is None or candidate_t in roster_lookup) else None

                events.append(
                    EventReference(
                        match_id=self.config.match_id,
                        event_index=idx,
                        team=team_enum,
                        source_team_label=raw_team,
                        event_type=(row.get("Type") or "").strip(),
                        subtype=(row.get("Subtype") or "").strip(),
                        period=period,
                        start_frame_id=sf,
                        end_frame_id=ef,
                        start_time_sec=st,
                        end_time_sec=et,
                        actor_player_id=actor_id,
                        actor_label=actor_lbl,
                        target_player_id=target_id,
                        target_label=target_lbl,
                        start_xy_m=start_xy,
                        end_xy_m=end_xy,
                    )
                )
        return events

    def load_world_state(
        self,
        frame_start: Optional[int] = None,
        frame_end: Optional[int] = None,
        period: Optional[int] = None,
        kinematics: Optional[KinematicsConfig] = None,
    ) -> MatchWorldState:
        """
        Loads, key-synchronizes, validates, and returns an immutable MatchWorldState.
        """
        home_path = self.data_dir / self.config.home_file
        away_path = self.data_dir / self.config.away_file
        home_raw = self._parse_team_csv(home_path, TeamSide.HOME, frame_start, frame_end, period)
        away_raw = self._parse_team_csv(away_path, TeamSide.AWAY, frame_start, frame_end, period)

        h_rows = home_raw["rows"]
        a_rows = away_raw["rows"]
        h_keys_set = set(home_raw["keys"])
        a_keys_set = set(away_raw["keys"])

        if self.config.join_policy == "inner":
            joined_keys = sorted(h_keys_set & a_keys_set)
        else:
            joined_keys = sorted(h_keys_set | a_keys_set)

        T = len(joined_keys)
        n_h = len(home_raw["roster"])
        n_a = len(away_raw["roster"])

        periods_arr = np.zeros(T, dtype=np.int64)
        fids_arr = np.zeros(T, dtype=np.int64)
        ts_arr = np.zeros(T, dtype=np.float64)

        home_xy = np.full((T, n_h, 2), np.nan, dtype=np.float64)
        home_valid = np.zeros((T, n_h), dtype=bool)
        home_status = np.full((T, n_h), STATUS_TO_CODE[ObservationStatus.MISSING], dtype=np.uint8)

        away_xy = np.full((T, n_a, 2), np.nan, dtype=np.float64)
        away_valid = np.zeros((T, n_a), dtype=bool)
        away_status = np.full((T, n_a), STATUS_TO_CODE[ObservationStatus.MISSING], dtype=np.uint8)

        ball_xy = np.full((T, 2), np.nan, dtype=np.float64)
        ball_valid = np.zeros(T, dtype=bool)
        ball_status = np.full(T, STATUS_TO_CODE[ObservationStatus.MISSING], dtype=np.uint8)

        dropped_home_keys: List[Tuple[int, int]] = []
        dropped_away_keys: List[Tuple[int, int]] = []
        ball_fallbacks = 0
        ball_conflict_keys: List[Tuple[int, int]] = []

        obs_code = STATUS_TO_CODE[ObservationStatus.OBSERVED]
        miss_code = STATUS_TO_CODE[ObservationStatus.MISSING]

        for t_idx, key in enumerate(joined_keys):
            p, fid = key
            periods_arr[t_idx] = p
            fids_arr[t_idx] = fid

            in_h = key in h_rows
            in_a = key in a_rows

            if in_h and in_a:
                h_ts, h_xy_r, h_v_r, hb_xy, hb_ok = h_rows[key]
                a_ts, a_xy_r, a_v_r, ab_xy, ab_ok = a_rows[key]
                if abs(h_ts - a_ts) > self.config.time_tolerance_sec:
                    raise ClockMismatchError(
                        f"Home/Away clock disagreement at key {key}: home={h_ts}s vs away={a_ts}s "
                        f"(tolerance={self.config.time_tolerance_sec}s)"
                    )
                ts_arr[t_idx] = h_ts
                home_xy[t_idx] = h_xy_r
                home_valid[t_idx] = h_v_r
                home_status[t_idx] = np.where(h_v_r, obs_code, miss_code)
                away_xy[t_idx] = a_xy_r
                away_valid[t_idx] = a_v_r
                away_status[t_idx] = np.where(a_v_r, obs_code, miss_code)
            elif in_h:
                h_ts, h_xy_r, h_v_r, hb_xy, hb_ok = h_rows[key]
                ab_xy, ab_ok = (float("nan"), float("nan")), False
                ts_arr[t_idx] = h_ts
                home_xy[t_idx] = h_xy_r
                home_valid[t_idx] = h_v_r
                home_status[t_idx] = np.where(h_v_r, obs_code, miss_code)
                dropped_away_keys.append(key)
            else:
                a_ts, a_xy_r, a_v_r, ab_xy, ab_ok = a_rows[key]
                hb_xy, hb_ok = (float("nan"), float("nan")), False
                ts_arr[t_idx] = a_ts
                away_xy[t_idx] = a_xy_r
                away_valid[t_idx] = a_v_r
                away_status[t_idx] = np.where(a_v_r, obs_code, miss_code)
                dropped_home_keys.append(key)

            # Ball stream reconciliation (never silently average conflicting coordinates)
            if hb_ok and ab_ok:
                dist = float(np.hypot(hb_xy[0] - ab_xy[0], hb_xy[1] - ab_xy[1]))
                if dist <= self.config.ball_tolerance_m:
                    ball_xy[t_idx] = hb_xy
                    ball_valid[t_idx] = True
                    ball_status[t_idx] = obs_code
                else:
                    ball_conflict_keys.append(key)
                    if self.config.ball_conflict_policy == "raise":
                        raise BallConflictError(
                            f"Home vs Away ball stream conflict of {dist:.3f}m at key {key}"
                        )
                    elif self.config.ball_conflict_policy == "primary_flagged":
                        ball_xy[t_idx] = hb_xy
                        ball_valid[t_idx] = True
                        ball_status[t_idx] = obs_code
                    else:
                        # "mark_missing"
                        ball_valid[t_idx] = False
                        ball_status[t_idx] = miss_code
            elif hb_ok:
                ball_xy[t_idx] = hb_xy
                ball_valid[t_idx] = True
                ball_status[t_idx] = obs_code
                if in_a:
                    ball_fallbacks += 1
            elif ab_ok:
                ball_xy[t_idx] = ab_xy
                ball_valid[t_idx] = True
                ball_status[t_idx] = obs_code
                if in_h:
                    ball_fallbacks += 1

        # Compute per-period elapsed time and timestamp-derived frame durations
        period_elapsed = np.zeros(T, dtype=np.float64)
        frame_durations = np.zeros(T, dtype=np.float64)
        dt_valid = np.zeros(T, dtype=bool)
        period_starts: Dict[int, float] = {}

        for t_idx in range(T):
            p = int(periods_arr[t_idx])
            t_s = float(ts_arr[t_idx])
            if p not in period_starts:
                period_starts[p] = t_s
            period_elapsed[t_idx] = t_s - period_starts[p]
            if t_idx > 0 and periods_arr[t_idx] == periods_arr[t_idx - 1]:
                dt = t_s - float(ts_arr[t_idx - 1])
                if dt <= 0:
                    raise ClockMismatchError(
                        f"Non-increasing aligned timestamp at key {(p, int(fids_arr[t_idx]))}: dt={dt}"
                    )
                frame_durations[t_idx] = dt
                dt_valid[t_idx] = True

        inferred_fps = self.config.nominal_fps
        if inferred_fps is None and np.any(dt_valid):
            med_dt = float(np.median(frame_durations[dt_valid]))
            if med_dt > 0:
                inferred_fps = round(1.0 / med_dt, 4)

        k_cfg = kinematics or KinematicsConfig(mode=FeatureMode.NONE)
        h_vel, h_vval, h_acc, h_aval = compute_kinematics(home_xy, home_valid, periods_arr, ts_arr, k_cfg)
        a_vel, a_vval, a_acc, a_aval = compute_kinematics(away_xy, away_valid, periods_arr, ts_arr, k_cfg)

        # Ball velocity uses same FeatureMode/gap settings without aggressive human max speed cap
        ball_k_cfg = KinematicsConfig(
            mode=k_cfg.mode,
            max_speed_mps=None,
            max_gap_sec=k_cfg.max_gap_sec,
            min_dt_sec=k_cfg.min_dt_sec,
            causal_window_frames=k_cfg.causal_window_frames,
            retrospective_window_length=k_cfg.retrospective_window_length,
        )
        b_vel, b_vval, _, _ = compute_kinematics(ball_xy, ball_valid, periods_arr, ts_arr, ball_k_cfg)

        metadata = MatchMetadata(
            schema_version=WORLD_STATE_SCHEMA_VERSION,
            match_id=self.config.match_id,
            source_provider=self.config.source_provider,
            is_synthetic=self.config.is_synthetic,
            home_team_name=self.config.home_team_name,
            away_team_name=self.config.away_team_name,
            nominal_fps=inferred_fps,
            pitch_length_m=self.config.pitch_length_m,
            pitch_width_m=self.config.pitch_width_m,
            coordinate_convention=CoordinateConvention(),
            attack_directions=self._resolve_team_directions(),
            home_roster=home_raw["roster"],
            away_roster=away_raw["roster"],
        )

        provenance = WorldStateProvenance(
            schema_version=WORLD_STATE_SCHEMA_VERSION,
            adapter_version=METRICA_ADAPTER_VERSION,
            source_provider=self.config.source_provider,
            match_id=self.config.match_id,
            is_synthetic=self.config.is_synthetic,
            input_files={
                "home_tracking": {"filename": home_raw["filename"], "sha256": home_raw["sha256"]},
                "away_tracking": {"filename": away_raw["filename"], "sha256": away_raw["sha256"]},
            },
            feature_mode=k_cfg.mode,
            kinematics_params={
                "max_speed_mps": k_cfg.max_speed_mps,
                "max_gap_sec": k_cfg.max_gap_sec,
                "min_dt_sec": k_cfg.min_dt_sec,
                "causal_window_frames": k_cfg.causal_window_frames,
                "retrospective_window_length": k_cfg.retrospective_window_length,
            },
            sync_diagnostics={
                "join_policy": self.config.join_policy,
                "joined_frame_count": T,
                "dropped_home_count": len(dropped_home_keys),
                "dropped_away_count": len(dropped_away_keys),
                "dropped_home_keys_sample": [list(k) for k in dropped_home_keys[:10]],
                "dropped_away_keys_sample": [list(k) for k in dropped_away_keys[:10]],
                "ball_fallback_count": ball_fallbacks,
                "ball_conflict_count": len(ball_conflict_keys),
                "ball_conflict_keys_sample": [list(k) for k in ball_conflict_keys[:10]],
                "ball_conflict_policy": self.config.ball_conflict_policy,
                "possession_supported": False,
                "tactical_roles_supported": False,
            },
        )

        return MatchWorldState(
            metadata=metadata,
            provenance=provenance,
            periods=periods_arr,
            source_frame_ids=fids_arr,
            source_timestamps_sec=ts_arr,
            period_elapsed_sec=period_elapsed,
            frame_durations_sec=frame_durations,
            dt_valid=dt_valid,
            home_xy_m=home_xy,
            home_xy_valid=home_valid,
            home_status=home_status,
            away_xy_m=away_xy,
            away_xy_valid=away_valid,
            away_status=away_status,
            ball_xy_m=ball_xy,
            ball_xy_valid=ball_valid,
            ball_status=ball_status,
            home_vel_mps=h_vel,
            home_vel_valid=h_vval,
            away_vel_mps=a_vel,
            away_vel_valid=a_vval,
            ball_vel_mps=b_vel,
            ball_vel_valid=b_vval,
            home_accel_mps2=h_acc,
            home_accel_valid=h_aval,
            away_accel_mps2=a_acc,
            away_accel_valid=a_aval,
        )


def anchor_event_to_world_state(
    world_state: MatchWorldState,
    event: EventReference,
    frame_tolerance: int = 0,
) -> EventAnchor:
    """
    Maps `event.start_frame_id` in `event.period` into `world_state` aligned frame index.
    Never fabricates hardcoded offsets (such as fixed index 250).
    """
    if event.start_frame_id is None:
        return EventAnchor(
            match_id=world_state.match_id,
            event_index=event.event_index,
            period=event.period,
            requested_source_frame_id=None,
            anchor_status="missing",
            reason="Event has no start_frame_id.",
        )

    exact_idx = world_state.index_of_key(event.period, event.start_frame_id)
    if exact_idx is not None:
        return EventAnchor(
            match_id=world_state.match_id,
            event_index=event.event_index,
            period=event.period,
            requested_source_frame_id=event.start_frame_id,
            anchor_status="exact",
            aligned_frame_index=exact_idx,
            matched_source_frame_id=event.start_frame_id,
            frame_delta=0,
        )

    period_mask = world_state.periods == event.period
    if not np.any(period_mask):
        return EventAnchor(
            match_id=world_state.match_id,
            event_index=event.event_index,
            period=event.period,
            requested_source_frame_id=event.start_frame_id,
            anchor_status="out_of_window",
            reason=f"Period {event.period} is not present in aligned window.",
        )

    period_indices = np.where(period_mask)[0]
    period_fids = world_state.source_frame_ids[period_indices]
    diffs = np.abs(period_fids - int(event.start_frame_id))
    best_rel = int(np.argmin(diffs))
    best_delta = int(diffs[best_rel])

    if frame_tolerance > 0 and best_delta <= frame_tolerance:
        aligned_idx = int(period_indices[best_rel])
        matched_fid = int(period_fids[best_rel])
        return EventAnchor(
            match_id=world_state.match_id,
            event_index=event.event_index,
            period=event.period,
            requested_source_frame_id=event.start_frame_id,
            anchor_status="nearest_within_tolerance",
            aligned_frame_index=aligned_idx,
            matched_source_frame_id=matched_fid,
            frame_delta=matched_fid - int(event.start_frame_id),
            reason=f"Exact frame {event.start_frame_id} missing; matched nearest frame {matched_fid} within tolerance {frame_tolerance}.",
        )

    min_fid, max_fid = int(period_fids[0]), int(period_fids[-1])
    if event.start_frame_id < min_fid or event.start_frame_id > max_fid:
        return EventAnchor(
            match_id=world_state.match_id,
            event_index=event.event_index,
            period=event.period,
            requested_source_frame_id=event.start_frame_id,
            anchor_status="out_of_window",
            reason=f"Frame {event.start_frame_id} outside period {event.period} window [{min_fid}, {max_fid}].",
        )

    return EventAnchor(
        match_id=world_state.match_id,
        event_index=event.event_index,
        period=event.period,
        requested_source_frame_id=event.start_frame_id,
        anchor_status="missing",
        reason=f"Frame {event.start_frame_id} dropped/absent inside period {event.period} tracking stream.",
    )
