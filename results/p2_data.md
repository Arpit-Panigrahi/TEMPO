# P2: Ten real matches with linked pass tables

TEMPO now loads 10 real matches into the canonical V2 world state: 7 IDSSE Bundesliga / 2. Bundesliga matches and Metrica sample games 1–3. Every labelled pass is linked to a release frame, an end frame and an outcome.

> [!IMPORTANT]
> **Known issue: IDSSE release frames are offset by event-annotation timing.** In IDSSE, the start location an event reports sits a median **5.6 m** from the tracked ball at the release frame mapped from its timestamp. In Metrica the same distance is 0.1–0.4 m. Package 3 will snap releases to ball kinematics; until then, do not treat IDSSE `release_frame` as the frame the ball left the foot.

## Matches and pass counts

Run: `python -m v2.data.matches summary` on commit `12317b8` plus this doc, all 30 raw files verified (`get_data.py --check`: `ok=30`). Sync tolerance 0.02 s, exact threshold 0.001 s.

| match_id | provider | frames | passes | complete | incomplete | unknown | exact | nearest | failed | sync fail rate | end_fail | ball_d_med_m |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DFL-MAT-J03WMX | IDSSE | 145,967 | 984 | 798 | 184 | 2 | 105 | 878 | 1 | 0.10% | 0 | 5.6 |
| DFL-MAT-J03WN1 | IDSSE | 141,561 | 728 | 520 | 204 | 4 | 73 | 655 | 0 | 0.00% | 1 | 11.9 |
| DFL-MAT-J03WOH | IDSSE | 137,214 | 764 | 582 | 175 | 7 | 68 | 695 | 1 | 0.13% | 0 | 7.7 |
| DFL-MAT-J03WOY | IDSSE | 142,536 | 867 | 642 | 224 | 1 | 81 | 783 | 3 | 0.35% | 0 | 7.8 |
| DFL-MAT-J03WPY | IDSSE | 146,211 | 891 | 723 | 166 | 2 | 79 | 810 | 2 | 0.22% | 0 | 6.1 |
| DFL-MAT-J03WQQ | IDSSE | 142,345 | 925 | 741 | 181 | 3 | 76 | 847 | 2 | 0.22% | 0 | 5.4 |
| DFL-MAT-J03WR9 | IDSSE | 146,810 | 903 | 725 | 174 | 4 | 112 | 789 | 2 | 0.22% | 0 | 5.6 |
| metrica_game_1 | Metrica CSV | 145,006 | 959 | 799 | 160 | 0 | 959 | 0 | 0 | 0.00% | 0 | 0.3 |
| metrica_game_2 | Metrica CSV | 141,156 | 1,107 | 964 | 143 | 0 | 1,107 | 0 | 0 | 0.00% | 0 | 0.4 |
| metrica_game_3 | Metrica EPTS | 143,761 | 1,256 | 1,121 | 135 | 0 | 1,256 | 0 | 0 | 0.00% | 0 | 0.1 |
| **total** | | **1,432,567** | **9,384** | **7,615** | **1,746** | **23** | | | **11** | **0.12%** | **1** | |

All matches have two periods, and no pass has an unknown attacking direction. On Game 3, period-start centroid inference agrees with the provider's declared first-half directions. The 11 failed syncs are IDSSE events whose timestamps fall outside the tracked frames of their period.

Columns:
- **frames**: tracking frames.
- **passes**: labelled pass attempts.
- **exact / nearest / failed**: release-frame sync quality.
- **end_fail**: passes with no usable end frame.
- **ball_d_med_m**: median distance between the event's start location and the tracked ball at the release frame.

## IDSSE timing offset

**Measurement:** DFL-MAT-J03WMX, 983 passes with a tracked ball at the release frame. The release frame is the tracking frame nearest the event's `EventTime`, within 20 ms in the same period. The distance is from the event's `X-Position`/`Y-Position` to the tracked ball at that frame. To separate timing from location error, the same distance was also minimised over a ±3 s window (±75 frames, same period) around the release frame.

| statistic | p10 | p25 | median | p75 | p90 |
| --- | --- | --- | --- | --- | --- |
| ball distance at mapped release frame (m) | 1.30 | 2.43 | 5.59 | 12.42 | 20.31 |
| closest ball distance within ±3 s (m) | 0.26 | 0.57 | 1.18 | 2.13 | 3.68 |
| time shift to the closest ball (s) | −2.63 | −1.52 | −0.48 | 0.12 | 0.68 |

Across the seven IDSSE matches, the median at the mapped frame ranges from 5.4 m to 7.8 m, except DFL-MAT-J03WN1 at **11.9 m**. That match needs a per-match check before Package 3 relies on it.

Within 2 m of the ball: 19.2% of passes at the mapped frame, against 72.7% at the best shift within ±3 s. The offset is therefore mostly timing, not location. Its sign and spread match the publisher's report of manual annotation offsets of −0.37 ± 1.82 s (max 27.34 s) between event and tracking clocks (Bassek et al., 2025).

A minimum over a window is biased low, so 1.18 m is a lower bound, not a corrected error.

`X-Position`/`Y-Position` match the ball better than `X-Source-Position`/`Y-Source-Position` (median 5.6 m vs 7.3 m), so the pass table uses them.

## Definitions

**Code:**
- [v2/data/passes.py](../v2/data/passes.py): pass tables.
- [v2/data/matches.py](../v2/data/matches.py): load, verify, summarise and export.
- [v2/data/providers/metrica_epts.py](../v2/data/providers/metrica_epts.py): Game 3 adapter.
- [v2/data/sources.py](../v2/data/sources.py): the match registry.

The pass table sits next to the V2 data modules, not in a new `tempo_data` package, because it consumes the V2 `Match`/`Event` contracts and provider raw fields directly. A separate package would duplicate path handling for no gain.

**Outcome:**
- **IDSSE:** `Evaluation="successfullyCompleted"` is `complete`; `"unsuccessful"` is `incomplete`. Anything else (`"successful"`, or missing) is `unknown`.
- **Metrica:** `PASS` is `complete`. `BALL LOST`/`BALL OUT` is `incomplete` only when its subtype names a pass: interception, cross, deep ball, through ball, goal kick or offside.
- **Excluded from Metrica:** unlabelled turnovers, a bare `HEAD`, clearances, thefts and forced losses. They are not passes and are never inferred from ball travel.
- **Unknown:** an unknown outcome is never coerced to `incomplete`.

**Receiver:** `receiver_id` is set only for complete passes. `intended_receiver_id` keeps the provider's recipient or `To` for any outcome; IDSSE names the intended target on unsuccessful passes.

**Sync:** sync never crosses a period boundary, and both thresholds are inclusive (+1e-9 s).
- `exact`: the event identifies a frame within 1 ms, by frame id (Metrica) or clock (IDSSE).
- `nearest_within_tolerance`: the nearest frame of the same period is within 20 ms, half a frame at 25 Hz.
- `failed`: no frame is assigned.

**End frame:**
- **Metrica:** the provider's `End Frame`/`End Time`.
- **IDSSE:** the next event in the same period that is not a `<Delete/>` record and syncs within tolerance. Its location is the tracked ball there (`end_source = next_event+tracked_ball`). DFL raw events carry no pass end.

**Coordinates:** metres with a lower-left origin, in the same frame as `Match.xy`. `*_att` columns are rotated so the passer's team attacks left to right. The direction comes from:
- the provider's declaration where one exists (Metrica Game 3, first half);
- otherwise, for an undeclared team, the opposite of a declared opponent;
- otherwise the period-start team centroids.

**Verification:** `python -m v2.data.matches` hashes every raw file against [data/checksums.json](../data/checksums.json) before parsing. It refuses unrecorded or mismatched files.

## Changes since the first P2 review

| # | finding | change |
| --- | --- | --- |
| 1 | Unlabelled Metrica turnovers counted as incomplete passes | Only provider-labelled passes count. Game 1 went from 1,058 (799 / 259 / 0) to **959 (799 / 160 / 0)** complete / incomplete / unknown; the 99 excluded rows are unlabelled `BALL LOST`/`BALL OUT` and bare `HEAD` losses. |
| 2 | Inputs not verified; downloads published before verification | `checksums.json` is shipped. The CLI verifies hashes before parsing. Downloads stage to `.part`/`.verify`/`.seed`, are digest-checked, then renamed into place; a mismatch is kept as `.bad`. |
| 3 | Unsafe resume | Resume sends `If-Range` with the stored strong ETag or Last-Modified and requires the `Content-Range` start and total to match. Otherwise, or with no stored validator, the file restarts. Tested against a local HTTP server. |
| 4 | Write boundary | Destinations are resolved through junctions and symlinks and must stay inside `TEMPO_DATA_DIR`. A `TEMPO_DATA_DIR` inside the repo is refused unless it is `data/`. `--check` performs no writes, seeds or records. |
| 5 | IDSSE end event could be a `<Delete/>` record | The end event skips `<Delete/>` records and events that do not sync within tolerance. |
| 6 | Tolerance not inclusive | A 1e-9 s epsilon applies to both thresholds, with tests at each boundary. |
| 7 | Partial direction declarations overwritten | The declared team is kept and the opponent is derived; the centroid is used only when nothing is declared. |
| 8 | `load_match(dir, game=2)` kept Game 1 ids | Ids now default to `metrica_game_<game>`. |
| 9 | Bad `--match` raised `KeyError` | `--match` is an argparse choice list in both CLIs (exit code 2). |

## Data

**Location:** raw files live under `TEMPO_DATA_DIR`, default `C:\Users\arpit\Desktop\fcie\data`. They are never committed.

**IDSSE:** Bassek et al. (2025), *Scientific Data* 12:195, DOI 10.6084/m9.figshare.28196177, CC BY 4.0. Figshare returns HTTP 403 to scripted clients, so the files come from the `pysport/idsse-data` mirror on Hugging Face. The positions files are also checked against the mirror's Git LFS SHA-256. The J03WMX positions file at the old checkout root matched that hash and was hard-linked, not downloaded.

**Metrica:** `metrica-sports/sample-data` on GitHub. The publisher repository has no licence file, so the licence is recorded as unknown.

## Commands

```bash
python scripts/get_data.py                 # download missing files, verify all (resumable)
python scripts/get_data.py --check         # verify only; no network, no writes
python -m v2.data.matches summary          # per-match table below
python -m v2.data.matches export           # CSV pass tables under TEMPO_DATA_DIR/derived/passes
TEMPO_P2_ALL_MATCHES=1 python -B -X utf8 -m pytest v2/tests/test_p2_integration.py -q -p no:cacheprovider
```

## Tests

Baseline, before P2 changes (this worktree, with `data/metrica` linked to the workstation data and the two SkillCorner vendor files checked out with their original LF bytes):

- `python -B -X utf8 -m pytest tests -q -p no:cacheprovider`: **107 passed**.
- `python -B -X utf8 -m pytest v2/tests -q -p no:cacheprovider`: **89 passed, 2 failed**. The failures are the known temp-path validator ones: `test_idsse_oracle_detects_corruptions_and_cli_exits` and `test_cli_integrity_failure_nonzero`.

After:

- `tests`: **107 passed**, unchanged.
- `v2/tests`: **147 passed, 2 failed, 6 skipped**. That is 58 new P2 tests passing, the same 2 known failures, and 6 opt-in skips for the IDSSE integration cases beyond J03WMX (run them with `TEMPO_P2_ALL_MATCHES=1`).

Without data, the integration cases skip, so CI stays data-free.

## Other limitations

- **Network:** the shared network failed repeatedly during acquisition (DNS failures, connection resets). `get_data.py` resumes safely, but a full first download of about 2.6 GB took several runs.
- **IDSSE `successful` evaluation:** 2 passes in J03WMX carry this undocumented value and stay `unknown`.
- **IDSSE end location:** the tracked ball at the next synced event approximates where the ball arrived. It inherits the timing offset above and is not a measured arrival point.
- **Metrica:** the Game 1 and 2 CSVs have no attacking-direction metadata, so their direction comes from period-start centroids. Game 3's centroid inference was checked against the provider's declared first-half directions (`direction_check` in the JSON summary).
- **Metrica licence:** unknown, as above.
