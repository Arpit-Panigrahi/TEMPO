# Annotation Handbook v0.1 — Defensive Structural Breakdown (`V2-002A`)

**Status:** **DRAFT v0.1 · ANNOTATION GATE `BLOCKED`** (`0` human labels recorded; no fabricated reviewer activity; no detector training allowed).

---

## 1. Construct Definition (Outcome-Blind)

Following Section 2 of the TEMPO V2 Research Blueprint (p. 7, p. 12):

> **Defensive Structural Breakdown:** An interval during active play in which a defending team undergoes a measurable loss of organization or defensive access that independent analysts judge materially increases the attacking team's immediate options, **whether or not a shot, box entry, or goal occurs later**.

- **`no_breakdown` (Negative Class):** A valid, comparable in-play defensive interval in which no meaningful structural deterioration occurs. **Never equate "no shot occurred" with negative.**
- **`ambiguous`:** Tracking is valid, but tactical intent/context (e.g., unclear possession or unclear attacking direction / intentional press vs error) prevents confident `breakdown` vs `no_breakdown` judgment. **Do not collapse `ambiguous` or unknown-context intervals into `no_breakdown`.**
- **`tracking_invalid`:** Source frames contain gaps, dropped/corrupt player locations, missing ball across critical frames, or inactive play making tactical judgment unreliable.

---

## 2. Schema Fields (`v2/contracts/labels.py`, `v2-002a.annotation.1`)

Every [`AnnotationRecord`](../../v2/contracts/labels.py#L72-L134) binds to an [`AnnotationTask`](../../v2/contracts/labels.py#L31-L69) generated without event/shot conditioning:
- **Window Presented to Reviewer:** `5.0 s` observed past tracking ending at `anchor_time_s`, plus `2.0 s` limited continuation (`continuation_end_s`) strictly for judging immediate structural consequence. Future outcomes (> `continuation_end_s`) and any algorithmic scores must remain hidden.
- **Required Fields:**
  - `task_id`, `reviewer_id`, `schema_version`, `recorded_at_utc`, `outcome_blinded: true`
  - `label`: `breakdown | no_breakdown | ambiguous | tracking_invalid`
  - `onset_start_s`, `onset_end_s`: required finite interval for `breakdown`; `null` when not applicable
  - `mechanism_tags`: controlled vocabulary — `press_bypassed_or_broken`, `cover_missing_or_delayed`, `inter_player_or_inter_line_spacing`, `defensive_line_deformation`, `channel_or_space_access_opened`, `transition_disorganization`, `insufficient_context`, `other_justified`
  - `affected_team_id`: explicit team ID if determinable from play, or `"unknown"` when unresolved (recall neither `metrica_game_1` nor `DFL-MAT-J03WMX` supplies attacking direction metadata; annotators must adjudicate direction/context from continuous play rather than trusting left-to-right screen orientation)
  - `affected_unit`: `first_line_press | midfield_screen | back_line | wide_flank | whole_team_compactness | unknown`
  - `confidence`: `low | medium | high`
  - `justification`: non-empty concise explanation grounded in visible spacing/motion
  - `alternative_interpretation`: required non-empty note stating why an opponent reviewer might judge differently

---

## 3. Blinded Two-Reviewer & Adjudication Protocol

1. **First Pass (Independent):** Two qualified football analysts independently inspect identical tasks (`pilot_tasks_v0_1.jsonl`, `label_status: "UNLABELLED"`) with zero communication and zero model candidate scores.
2. **Predeclared Agreement Metrics (`v2/research/annotation.py`):**
   - `raw_agreement` over paired tasks
   - Multi-category Cohen's kappa (`cohens_kappa`, predeclared target proposal `>= 0.60`; **not yet measured**)
   - Median absolute breakdown onset midpoint difference (`median_onset_diff_s`, predeclared target proposal `<= 1.0 s`; **not yet measured**)
3. **Adjudication & Stop Criterion:** Disagreements (`breakdown` vs `no_breakdown` or onset mismatch) go to a blinded third adjudicator. Per Blueprint p. 14/20, **if independent agreement fails stability thresholds on the pilot, STOP detector modeling and revise the construct** (`Annotation v0.2`).
