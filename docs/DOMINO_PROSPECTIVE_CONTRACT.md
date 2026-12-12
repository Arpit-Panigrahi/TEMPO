# TEMPO Prospective Domino Detection & Mechanism Hypotheses Contract (Phase 05)

> **Schema Version:** `5.0.0` (`PROSPECTIVE_DOMINO_VERSION`) | **Detection Mode:** `prospective_event_agnostic_causal` | **Status:** Implemented & Tested (`D1–D6` PASS)

This document separates causal, event-agnostic prospective breakdown candidate detection ([`src/tempo/causal/prospective_domino.py`](../src/tempo/causal/prospective_domino.py)) and its evaluation protocol ([`src/tempo/causal/domino_eval.py`](../src/tempo/causal/domino_eval.py)) from the legacy Phase 01 shot-conditioned baseline ([`src/tempo/causal/scm_domino.py`](../src/tempo/causal/scm_domino.py)).

---

## 1. Strict Separation: Prospective Causal vs. Retrospective Shot-Conditioned Baseline

| Dimension | Legacy `SCMDominoDetector` (Phase 01–03) | `ProspectiveDominoDetector` (Phase 05) |
| :--- | :--- | :--- |
| **Mode Stamp** | `retrospective_shot_conditioned_candidate` | `prospective_event_agnostic_causal` |
| **Inputs** | Lookback window `[t_threat - 10s, t_threat - 1s]` tied to known terminal shot | `MatchTacticalStateTimeline` (`PAST_ONLY_CAUSAL` enforced by default) |
| **Normalization** | Window-local gradient peaks | Trailing causal window `[t - W .. t - 1]` strictly `< t` within period |
| **Candidate Count** | Always `1` forced peak per episode | `0` (`no_candidate_abstained`), `1`, or multiple disjoint candidates |
| **Attribution** | Single ranked defender longitudinal departure heuristic | Ranked 4-mechanism hypotheses (`mechanism_hypothesis_evidenced_not_causal_proof`) |

- `ProspectiveDominoDetector.detect(...)` rejects `FeatureMode.RETROSPECTIVE_CENTERED` unless `allow_non_causal=True` is explicitly passed for sensitivity diagnostics.
- Legacy `/api/episode/{id}` payloads remain 100% backwards-compatible and add `"prospective_domino_contract"` metadata pointing to `GET /api/prospective_domino/{episode_id}`.

---

## 2. Scoring Equation, Hysteresis & Ranked Mechanism Hypotheses

At frame `t` within active in-play possession (abstaining when ball is invalid, out-of-play, possession is `None`/`contested`, or `< min_warmup_frames = 8` trailing valid frames exist in period):
1. **Four Normalized Physical Mechanism Components (`0..1`):**
   - `backline_separation`: `0.35 * clip(width/48, 0, 1) + 0.35 * clip(depth/38, 0, 1) + 0.30 * (1 - compactness)`
   - `pressure_loss`: `0.50 * (1 - pressure_index) + 0.50 * clip(nearest_def_dist/12, 0, 1)`
   - `local_overload`: `0.65 * clip(max(0, ball_zone_superiority)/3, 0, 1) + 0.35 * clip(attackers_ahead_of_def_line/3, 0, 1)`
   - `transition_exposure`: `clip(transition_exposure_index + (0.25 if is_turnover_transition else 0.0), 0, 1)`
2. **Composite Risk & Causal Trailing Baseline Drift:**
   $$R(t) = 0.30\,\text{sep}(t) + 0.25\,\text{press\_loss}(t) + 0.25\,\text{overload}(t) + 0.20\,\text{transition}(t)$$
   $$Z(t) = \frac{R(t) - \mu_{\text{trail}}(t)}{\max(\sigma_{\text{trail}}(t), 0.05)}, \qquad D_{\text{prosp}}(t) = \text{clip}\!\left(0.60\,R(t) + 0.40\,\sigma(Z(t)),\, 0,\, 1\right)$$
3. **Causal Hysteresis State Machine:** Enters candidate after `min_onset_hold_frames = 3` consecutive frames `>= onset_threshold (0.56)`, sets `onset_frame_idx` cleanly at streak start, tracks running `argmax` peak over the full interval (`peak_score >= onset_score` invariant enforced), and closes when score `< release_threshold (0.40)` or ball leaves play.
4. **Ranked Mechanism Hypotheses:** Ranks all 4 mechanism families descending by `evidence_score` at peak frame, carrying match-scoped `involved_player_ids` (`player_id`) and transparent scalar `metrics` without claiming causal proof.

---

## 3. Evaluation Protocol, Split Leakage Guards & Empirical Status

Implemented in [`src/tempo/causal/domino_eval.py`](../src/tempo/causal/domino_eval.py):
- `validate_match_splits` and `validate_non_overlapping_windows` raise `MatchSplitLeakageError` if `match_id` or frame windows overlap across splits.
- `evaluate_prospective_detection` matches candidates chronologically to target events within `[min_lead_sec, max_lead_sec]` and computes precision, recall, false alerts per 90 min, and mean lead time ONLY when `has_independent_labels=True` (or explicit `is_synthetic_benchmark=True`).
- On the single local match (`Sample_Game_1`, lacking independent prospective breakdown labels), `empirical_validation_status` is explicitly `"unavailable_insufficient_independent_labels"` with `precision=None`, `recall=None`, `false_alerts_per_90=None`.

---

## 4. Phase 06 Intervention Candidate Input Contract

Downstream **Phase 06 (Unified Scenario & Intervention API)** MUST:
1. Reference canonical `(match_id, period, source_frame_id)` + episode-relative `frame_idx` + stable scoped `player_id` and explicit `feature_mode` alongside `ProspectiveDominoCandidate` or legacy retrospective anchors.
2. Hash normalized request parameters + model/config versions into deterministic scenario IDs, maintain immutable factual arrays, and distinguish `"observed"` vs `"fixed_context_illustrative"` vs future `"simulated"` states honestly.
