# TEMPO Canonical World State Contract (Phase 02)

> Schema Version: `2.0.0` | Metrica Adapter Version: `2.0.0`
> Scope: Canonical data representation, synchronization, coordinate/direction transforms, observation masks, and causal vs. retrospective kinematics. Does **not** include Phase 03 spatial primitives or Phase 04 tactical role/possession inference.

---

## 1. Domain Entities & Immutability

Implemented in [world_state.py](../src/tempo/data/world_state.py):

- **`FrameKey(match_id, period, source_frame_id)`**: Immutable hashable frame address.
- **`MatchMetadata`**: Validated match configuration (`match_id`, `source_provider`, `is_synthetic`, optional positive `nominal_fps`, positive `pitch_length_m` and `pitch_width_m`, `CoordinateConvention`, per-period `attack_directions`, `home_roster`, `away_roster`). Enforces unique `player_id` and unique `source_player_label` per team.
- **`PlayerRegistration`**: Match-scoped identity (`"{match_id}:{side}:{source_player_label}"`), decoupled from raw array index and optional `shirt_number`. `identity_scope="match_scoped_jersey_label"` documents that Metrica provides shirt labels rather than cross-match biometric IDs.
- **`MatchWorldState`**: Stores bulk tracking trajectories in write-protected (`write=False`) NumPy arrays rather than eager per-frame objects. On-demand boundary frames (`WorldStateFrame`, `PlayerObservation`, `BallObservation`) are constructed cleanly via `.get_frame(idx)` / `.get_frame_by_key(period, fid)`. Possession and tactical roles remain `None` (`unknown`) unless declared by the source.
- **Strict JSON Serialization (`to_json_dict()`, `to_json_string()`)**: Emits `null` (`None`) for every non-valid/missing slot paired with explicit boolean validity masks; validated with `json.dumps(..., allow_nan=False)`.

---

## 2. Coordinate, Transform & Clock Conventions

- **Canonical Match-Fixed Frame (`CoordinateConvention`)**:
  - `origin`: `"lower_left"` `(0.0, 0.0)`
  - `x`: longitudinal pitch axis `[0.0, pitch_length_m]` (meters)
  - `y`: lateral pitch axis `[0.0, pitch_width_m]` (meters)
  - Metrica normalized `[0, 1]` Y-downward source transform: `x_m = x_raw * pitch_length_m`, `y_m = (1.0 - y_raw) * pitch_width_m`.
- **Attacking Direction Normalization (`NormalizedDirectionView` / `DirectionTransform`)**:
  - Non-mutating derived view aligning `attacking_team` left-to-right toward `x = pitch_length_m`.
  - When `AttackDirection.RIGHT_TO_LEFT`, applies 180-degree rotation around `(L/2, W/2)`: `x' = L - x`, `y' = W - y` for positions, and **linear rotation without translation** (`vx' = -vx`, `vy' = -vy`) for velocities/accelerations.
  - Exact involution inverse (`inverse_transform_xy`, `inverse_transform_vectors`) preserves round-trip accuracy `< 1e-6 m`.
  - Unspecified or `AttackDirection.UNKNOWN` raises `ValueError` rather than guessing from shot outcomes.
- **Clock Semantics**:
  - `source_timestamps_sec`: Original provider clock in seconds.
  - `period_elapsed_sec`: Elapsed seconds from the first observed frame of each period in the stream.
  - `frame_durations_sec` + `dt_valid`: Timestamp deltas between consecutive aligned frames within the same period (`dt_valid=False` at stream start and period boundaries).

---

## 3. Synchronization & Event Anchoring

Implemented in [metrica_adapter.py](../src/tempo/data/metrica_adapter.py):

- **Key-Based Alignment**: Sorts Home and Away tracking CSVs by `(period, source_frame_id)` (handling shuffled rows) and joins on `(period, source_frame_id)` via configurable `"outer"` (default, missing team slots marked `MISSING`) or `"inner"` policy.
- **Typed Integrity Diagnostics**:
  - `DuplicateFrameKeyError`: Duplicate `(period, source_frame_id)` within a team stream.
  - `ClockMismatchError`: Non-monotone per-period clock, non-finite key/time, or Home/Away timestamp divergence exceeding `time_tolerance_sec`.
  - `BallConflictError` / conflict logging: Reconciles Home vs. Away ball streams within `ball_tolerance_m`; conflicting frames are never silently averaged (`primary_flagged`, `mark_missing`, or `raise`).
- **Event Anchoring (`anchor_event_to_world_state`)**: Maps `EventReference(period, start_frame_id)` directly to `MatchWorldState.index_of_key` with explicit statuses (`"exact"`, `"nearest_within_tolerance"`, `"missing"`, `"out_of_window"`). No fixed frame offsets (e.g., `250`) are assumed.

---

## 4. Kinematics Boundary (Phase 02 -> Phase 03 Interface)

Implemented in [kinematics.py](../src/tempo/data/kinematics.py):

- **`FeatureMode.PAST_ONLY_CAUSAL`**: Computes velocity and acceleration at index `t` using **only** frames `<= t` within the same period, continuous timestamp differences (`min_dt_sec <= dt <= max_gap_sec`), and observed XY (`causal_window_frames=1` backward finite difference or `> 1` trailing OLS). First frames, missing XY, collapsed/duplicate timestamps, gaps, and period switches yield `vel_valid=False`.
- **`FeatureMode.RETROSPECTIVE_CENTERED`**: Non-causal symmetric Savitzky-Golay / gradient smoothing within contiguous same-period, gap-free runs (preserved as default descriptive mode for Phase 01 baseline comparability and explicitly labeled in provenance).
- **Explicit Analytic Fallback Boundary**: `fill_neutral_velocities(vels_mps, vel_valid, fallback=0.0)` exposes neutral arrays to downstream legacy analytics alongside fallback counts without altering `vel_valid`.

### Contract for Phase 03 Consumers
Downstream spatial engines should accept `MatchWorldState` / `NormalizedDirectionView` directly, consume `home_xy_valid`/`away_xy_valid`/`ball_xy_valid` and `home_vel_valid`/`away_vel_valid`, read dynamic `metadata.pitch_length_m`/`pitch_width_m`, and remove the neutral-velocity compatibility path in `GET /api/pitch_control/{id}/{frame}`.
