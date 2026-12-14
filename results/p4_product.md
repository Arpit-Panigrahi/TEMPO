# P4: one screen for TEMPO's validated idea

The Match Center now replays any of the 10 matches and stops 0.2 s before each analysed pass (a P3b moment, t*). At that instant every teammate of the ball carrier is marked:

| status | meaning shown to the viewer | RTON label | colour | shape |
| --- | --- | --- | --- | --- |
| **Safe** | the pass works in every way the defenders were modelled to react | robust | green | circle |
| **Risky** | the pass works only if the defenders react in some ways | fragile | amber | triangle |
| **Closed** | no modelled defender reaction leaves the pass on | closed | red | square |
| Not assessed | too close to the carrier to rate as a pass | none | grey | dashed ring |

Next to the pitch are the counts ("4 safe · 2 risky · 4 closed") and a badge, **"Chance of losing the ball around this pass"** (up to ~3 s after this moment, approximate timing), from P3b model R. The badge has a plain-English explanation on hover or tap. A collapsed, visually separate **"After the pass"** panel shows who the ball went to, whether the pass was completed and whether the ball was lost. Its arrow and ring are drawn only while it is open. A small honesty line links to the research status and the independent review. It also says the gain is not yet shown to hold across data providers.

Code: [`v3/rton/empirical/product_readiness_064/`](../v3/rton/empirical/product_readiness_064). This is an additive successor: the 063 and 060 factories are unchanged and still run.

## Launch

```bash
python -B -m uvicorn v3.rton.empirical.product_readiness_064.workstation:create_app --factory --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/matches>.

**Prerequisites.** The P2 and P3/P3b caches must exist under `TEMPO_DATA_DIR/cache/p3/`. Junction `data/metrica` as in P2/P3. Build the per-match moment files once (about 35 s; it reads caches only and computes no RTON):

```bash
python -B -X utf8 -m v3.rton.empirical.product_readiness_064.build_moments
```

This writes `TEMPO_DATA_DIR/cache/p4/<match>_moments.json`, which is never committed to git. If a match has not been built, its API answers 503 with this command, and the match picker greys the match out.

**Keyboard.**
- <kbd>→</kbd> / <kbd>N</kbd> goes to the next moment and <kbd>←</kbd> / <kbd>P</kbd> to the previous one.
- <kbd>Space</kbd> / <kbd>K</kbd> plays or pauses. On a focused button or on the "After the pass" disclosure, Space (and Enter) activates that control instead.
- The timeline is a focusable slider (`role="slider"`): arrows move ±5 s, Page Up/Down ±1 min, Home/End go to the start and end of the match.
- A visually hidden `aria-live` line announces each moment, for example "Moment 12 of 640: 4 safe, 2 risky, 4 closed; estimated risk 9%; options: #7 safe, #10 risky, …".

A tap or click on the timeline **seeks to that time**. A "Nearest moment: N · mm:ss (x s later/earlier)" button then jumps to the closest moment. With a mouse, a click picks a tick directly only when that tick is isolated (no neighbouring tick within 12 px) and within 6 px of the click; touch always seeks. The URL `?match=<id>&moment=<n>` opens a specific moment.

## What was built

| piece | file | notes |
| --- | --- | --- |
| Risk model freeze | `fit_risk_model.py` → `risk_model_064.json` (13 KB) | Model R refitted from `cache/p3/p3b_rows.json` with the P3b estimator. Holds 9 leave-one-match-out folds plus one 9-match model for Game 1. It stores only scaler means/scales, coefficients, intercepts and each model's **training-only** turnover rate (`base_rate`). `--check` refits and compares byte-for-byte. |
| Held-out scoring | `risk.py` | `model_for(M)` returns fold M for an evaluation match and the 9-match model for `metrica_game_1`. It raises `InSampleModelError` if the chosen model's `trained_on` contains M. |
| Moment caches | `build_moments.py` | 7,816 evaluation moments (the P3b cached option labels at the frozen setting `73dece0878`) plus Game 1's 60 calibration moments. For Game 1, the target-free t* features and the outcome come from the P3b code. An assertion confirms that the cached labels reproduce P3b's option counts for every evaluation moment. |
| Data access | `store.py` | Lazy per-match loading, LRU of 4 tracking arrays (int16 decimetres), with encoded responses cached as bytes. |
| Factory | `workstation.py` | `/matches` and `/studio` serve the new Match Center. The 063 page is kept at `/matches/classic`. `/` redirects to `/matches` and the landing page stays at `/landing`. `/rton-case` keeps its content, with its nav reduced in memory to Match Center · Replay · Research case. `/research/{status,p3b-review,p3b-experiment,p4-product}` render the repository Markdown read-only. |
| UI | `ui/match_center.{html,css,js}`, `ui/option_overlay.js` | Graphite look built on `tempo_core.css` and the 062 `skillcorner_replay_core.js` pitch renderer. The pitch is drawn vertically below 600 px wide. |

**API (`/api/p4`, GET only).**

| endpoint | returns |
| --- | --- |
| `/matches` | The catalog (10 matches, role, moment count, availability). |
| `/matches/{id}/moments` | Everything TEMPO saw at each t*: the exact t* positions, per-teammate labels, counts and held-out risk, plus the match header (teams, roster, shirts, periods, attacking direction per period). It contains **no outcome field**, and a test enforces this. |
| `/matches/{id}/moments/{n}/after` | The pass target, the label that target had at t*, the outcome, the end location and `turnover_3s`. It is fetched only when the "After the pass" panel is opened. |
| `/matches/{id}/frames?period=&chunk=` | 20 s replay chunks at 12.5 Hz, as base64 little-endian int16 decimetres. The client interpolates between frames. |

Unknown matches, moments, periods and chunks return 404; invalid query values return 422.

**Navigation.** The main nav has three entries: Match Center, Replay and Research case. War Room, Coach, Analytics, Admin, Structure, the landing page and the 063 Match Center are unchanged and reachable by URL. They are only removed from the main navigation.

**Attacking direction.** Coordinates are shown as recorded, so teams switch ends at half-time. The line above the pitch states each team's direction for the current half, with a team-colour dot. Each moment states "<team> on the ball, attacking →". Directions come from the P2 per-period attack direction. On the vertical mobile pitch the arrows become ↑ / ↓.

## How the risk numbers relate to the research result

- **Every risk on the screen comes from a model that never saw that match**, but not every displayed number was scored in P3b. For an evaluation match M, the badge uses the fold trained on the other 8 matches. For the 7,795 moments P3b analysed, scoring with the JSON reproduces `experiments.p3b_moments.evaluate.lomo_predict` (max |Δ| = 1.1e-16) and the registered pooled log-loss of 0.3771. The screen also shows 81 predictions that P3b did not score:
  - 21 evaluation moments whose `turnover_3s` is undetermined (period end or unknown outcome), so P3b excluded them;
  - Game 1's 60 calibration moments, scored with the 9-match model.

  These use the same frozen models, but no P3b result covers them.
- **The badge colour and "typical rate" use training data only.** The badge is coloured high (≥ 1.5×) or low (≤ 0.6×) relative to the turnover rate of the scoring model's training matches. That is the 8 other matches for an evaluation match, and the 9 evaluation matches for Game 1. The explanation's "typical rate" is the same number. Before the review fix, both used the pooled 9-match rate, which includes the scored match's own outcomes. The fix changes the badge class of 122 of the 7,876 moments.
- **What the badge measures.** The registered label `turnover_3s` counts a loss up to 3 s after t*. Loss times come from provider events mapped onto the tracking clock, so they are approximate. 28 positives are stamped before t* (for example Köln v Bayern moment 19, −0.92 s). The label is unchanged. The screen calls the badge "Chance of losing the ball around this pass (up to ~3 s after this moment · approximate timing)". For those 28 moments the after panel says "Ball lost around the pass (clock shows 0.9 s before this moment; event timing is approximate)" instead of describing a turnover that followed.
- **Metrica Game 1 is the calibration match.** No risk model was trained on it; it uses the 9-match model. It was, however, used to choose the RTON settings, so its badge carries a "development match" tag and its explanation says so. It has only the 60 calibration moments.
- **What the badge is and is not.** It is model R: carrier position and speed, nearby opponents, pitch-control summaries and the four option counts. The largest coefficients are the carrier's distance to goal and field position (P3b, per standard deviation: +1.12 and +1.25). The option counts are smaller: n_robust −0.16 and n_robust_fwd −0.22. Most of the variation in the badge therefore comes from where the carrier is, not from the safe/risky/closed counts. The research claim is only that the counts add a small increment: R − B1 = −0.0033 log-loss [−0.0054, −0.0009], under 1% of baseline. Against the stronger post-hoc baseline B1+ the increment is −0.0024 [−0.0044, −0.00001], and it is not distinguishable from zero on IDSSE alone ([review](p3b_review.md)). The footer says the gain is not yet shown to hold across data providers. The badge explanation lists the inputs, including the carrier's speed.
- **Calibration of the displayed risks** (pooled over the 9 evaluation matches, 7,795 moments, quintiles of the displayed risk):

  | quintile | displayed risk range | mean displayed | observed turnover_3s |
  | --- | --- | ---: | ---: |
  | 1 | 1.6–6.5% | 4.5% | 3.0% |
  | 2 | 6.5–10.2% | 8.3% | 9.2% |
  | 3 | 10.2–14.2% | 12.2% | 14.3% |
  | 4 | 14.2–19.7% | 16.7% | 17.5% |
  | 5 | 19.7–82.3% | 28.0% | 26.3% |

- **Per match** (descriptive; mean displayed risk against the observed rate on moments with a known label):

  | match | role | moments | mean displayed risk | observed turnover_3s | safe options per moment |
  | --- | --- | ---: | ---: | ---: | ---: |
  | metrica_game_1 | development | 60 | 0.116 | 0.183 | 2.55 |
  | metrica_game_2 | evaluation | 1,073 | 0.125 | 0.174 | 2.56 |
  | metrica_game_3 | evaluation | 1,138 | 0.132 | 0.151 | 2.55 |
  | DFL-MAT-J03WMX | evaluation | 914 | 0.144 | 0.136 | 2.21 |
  | DFL-MAT-J03WN1 | evaluation | 696 | 0.159 | 0.166 | 2.03 |
  | DFL-MAT-J03WOH | evaluation | 692 | 0.144 | 0.136 | 2.30 |
  | DFL-MAT-J03WOY | evaluation | 822 | 0.142 | 0.156 | 2.28 |
  | DFL-MAT-J03WPY | evaluation | 802 | 0.144 | 0.124 | 2.38 |
  | DFL-MAT-J03WQQ | evaluation | 861 | 0.141 | 0.117 | 2.52 |
  | DFL-MAT-J03WR9 | evaluation | 818 | 0.133 | 0.096 | 2.81 |

  Held-out risk under-predicts on the Metrica matches and over-predicts on some IDSSE matches. This is the provider shift the review flagged.

## Screenshots

In [`p4_screens/`](p4_screens), captured from headless Chrome 158 against the real cached data. Every PNG is under 120 KB.

| file | what it shows |
| --- | --- |
| `desktop_DFL-MAT-J03WMX_moment.png` | 1440 px, IDSSE (Köln v Bayern), a paused moment |
| `desktop_DFL-MAT-J03WMX_after_open.png` | the same, with the risk explanation and the "After the pass" panel open (arrow and ring to the receiver) |
| `desktop_DFL-MAT-J03WMX_after_closed.png` | the same after closing the panel: the arrow and ring are gone |
| `desktop_DFL-MAT-J03WOY_moment.png` | 1440 px, IDSSE (Düsseldorf v Rostock) |
| `desktop_metrica_game_2_moment.png` | 1440 px, Metrica Game 2 |
| `desktop_metrica_game_2_playing.png` | 1440 px, replay playing (team colours, no overlay) |
| `desktop_metrica_game_1_moment.png` | 1440 px, Game 1 with the "development match" tag |
| `mobile_DFL-MAT-J03WMX_moment.png`, `mobile_DFL-MAT-J03WMX_after_open.png`, `mobile_DFL-MAT-J03WMX_after_closed.png` | 390 px, vertical pitch with the legend above it, IDSSE |
| `mobile_DFL-MAT-J03WMX_tap_seek.png` | 390 px after a tap on the timeline: replay paused at the tapped time, with the nearest-moment button |
| `mobile_DFL-MAT-J03WOY_moment.png` | 390 px, IDSSE |
| `mobile_metrica_game_2_moment.png` | 390 px, Metrica |

## Latency

Endpoints were timed with the Phase 059 harness (the same method as the 063 receipt): an in-process ASGI client on Windows 11 with Python 3.14, 20 requests per endpoint after one cold request. The receipt is [`receipts/latency_064.json`](../v3/rton/empirical/product_readiness_064/receipts/latency_064.json), reproduced with `python -B -X utf8 v3/rton/empirical/product_readiness_064/measure_latency.py`.

| endpoint | warm p50 ms | warm p95 ms | contended p95 ms (3 runs) | contended ≥150 ms |
| --- | ---: | ---: | --- | ---: |
| catalog | 3.0 | 5.0 | 113 / 76 / 68 | 0 / 60 |
| Match Center page | 3.5 | 5.2 | 58 / 129 / 94 | 1 / 60 |
| moments, J03WMX (568 KB) | 4.2 | 5.3 | 77 / 119 / 89 | 0 / 60 |
| moments, J03WOY | 3.0 | 4.8 | 91 / 67 / 95 | 1 / 60 |
| moments, metrica_game_2 | 2.9 | 4.2 | 95 / 80 / 104 | 0 / 60 |
| after, J03WMX / J03WOY / metrica_game_2 | 3.2 / 2.4 / 2.4 | 22.4 / 4.0 / 4.3 | ≤ 155 | 0 / 0 / 3 of 60 |
| frames (cached chunk), J03WMX / J03WOY / metrica_game_2 | 2.9 / 3.1 / 2.6 | 5.5 / 6.8 / 3.4 | ≤ 115 | 0 / 0 / 3 of 60 |
| frames (first request for a chunk), 3 matches | 3.1–3.3 | 4.5–5.6 | ≤ 169 | 0 / 3 / 2 of 60 |

Rerun after the review fixes (receipt overwritten).

- **Every endpoint's warm p95 is under 150 ms** (the largest is 22 ms).
- **Cold.** The first moments request for a match loads its tracking and encodes the payload: 0.42–0.57 s. The page warms the tracking in the background on match selection.
- **Contended** (process pinned to 4 logical CPUs shared with 4 busy-loop workers; 3 independent runs). 13 of 840 requests (1.5%) reached 150 ms. They are spread across endpoints that only return pre-encoded bytes, so they reflect scheduler and framework overhead, not endpoint work. In the 20 requests right after the workers start (recorded as `contended_settle_catalog`, excluded from the table), 4, 4 and 4 requests exceeded 150 ms. That start-up transient probably explains much of the 063 note (5 of 20). The 063 note concerned the episode endpoint, which 064 does not change.
- **The encoding fix.** The first frame encoding sent JSON integers, and a first request for a new chunk reached about 200 ms under contention. Frames are now base64 int16, about 2× smaller and cheap to encode.
- **In the browser.** A moment jump, timed in the page from the key event to two animation frames later (overlay painted), took a median of 12.1 ms, p95 16.2 ms and max 24.6 ms over 28 jumps on 4 matches at 2 widths. The synchronous jump plus overlay render inside the page is 0.3–1 ms. The overlay is drawn from the t* positions already in the moments payload, so a jump needs no request. Receipt: [`receipts/browser_p4.json`](../v3/rton/empirical/product_readiness_064/receipts/browser_p4.json).

## Tests

The baselines are unchanged. The counts below are after this work.

| suite | result |
| --- | --- |
| `tests` | 107 passed |
| `v2/tests` | 157 passed, 2 failed (the known temp-path validator failures), 6 skipped |
| `experiments/p3_pass_robustness/tests` | 29 passed |
| `experiments/p3b_moments/tests` | 32 passed |
| `v3/rton/empirical/product_readiness_064/tests` (new) | 37 passed |
| `node --test .../064/ui/overlay_regression.cjs` (new) | 25 passed |
| `v3/rton/empirical/product_readiness_063/test_workstation.py` | 6 passed |
| 063/062 node regressions (`case_regression.cjs`, `integrated_replay_regression.cjs`) | pass |
| Chrome check `browser_p4.py` (new) | 4 matches × 2 widths, 0 console errors, 0 failed requests, 0 external requests. On 7 match/width pairs: after-panel pixel round trip, real Space/Enter on the disclosure, slider keys, live summary, tap-to-seek with the nearest-moment button (touch emulation at 390 px). At 390 px it also checks a held old-match request that fails after a match switch |

**New backend tests** (`tests/test_api_p4.py`, `tests/test_model_and_pages_p4.py`) use synthetic tracking and moments under real match ids, with the committed model. They cover:
- the catalog;
- a pre-pass payload with no outcome key at any depth;
- the t* snapshot equal to the tracking row;
- the risk for match M equal to fold M's prediction and different from every other fold's, with M absent from `trained_on`;
- the development model for Game 1;
- a fold that saw its match being refused;
- unknown match/moment/period/chunk/file returning 404 and an unbuilt match returning 503;
- a match with no moments;
- both attacking directions in both halves;
- frame chunk decoding, including untracked players;
- the three-link nav on `/matches` and `/rton-case`;
- hidden pages still served;
- read-only research pages, with Markdown HTML escaped;
- the 063 and 060 factories still building;
- the model JSON under 50 KB with no data keys;
- reproduction of the P3b out-of-fold predictions (runs when the P3b cache is present).

A mutation that scores every match with the 9-match model fails 2 of these tests.

**New JS tests** cover:
- a distinct colour *and* shape per status;
- the counts line and risk text and levels;
- the held-out and development explanations;
- the overlay draw list (status per teammate, neutral opponents, layer order, decimetres to metres, possession switching sides);
- arrows on horizontal and vertical pitches;
- the clock across halves;
- the after-the-fact sentences;
- keyboard mapping (and keys ignored in form fields or with modifiers);
- stepping from a moment or from a replay position;
- the timeline snap tolerance;
- canvas shape drawing;
- base64 frame decoding;
- ASCII-only UI scripts with no absolute URLs.

Commands:

```bash
python -B -X utf8 -m pytest v3/rton/empirical/product_readiness_064/tests -q -p no:cacheprovider
node --test v3/rton/empirical/product_readiness_064/ui/overlay_regression.cjs
python -B -X utf8 -m v3.rton.empirical.product_readiness_064.fit_risk_model --check
python -B -X utf8 v3/rton/empirical/product_readiness_064/browser_p4.py "C:/Program Files/Google/Chrome/Application/chrome.exe"
```

## Review fixes (Codex, at `e39ae68`)

| # | finding | fix | regression test |
| --- | --- | --- | --- |
| 1 | Closing "After the pass" left the arrow and ring on the pitch | Every toggle repaints. Post-t* layers are gated by `showAfterLayers(open, after)`. | JS: the gate, and the default draw list carries no outcome field. Chrome: the canvas SHA-256 after closing equals the pre-pass hash at every match and width. |
| 2 | Badge class and "typical rate" used the pooled rate including the scored match | Per-fold training-only `base_rate` in the JSON (Game 1: its 9-match model's rate). No hard-coded fallback. | Python: the rate for M equals the training-rows mean and differs from the pooled rate; the API serves the fold's rate. JS: the class follows the fold's rate. |
| 3 | Label shown as strictly future; 28 positives have the loss stamped before t* | Badge wording changed (label untouched). Negative loss times say "Ball lost around the pass (clock shows 0.9 s before this moment; event timing is approximate)". | JS: the −0.92 s case; the badge text no longer says "next/within 3 s". |
| 4 | Honesty copy | Footer: gain not yet shown across providers. 81 unscored predictions disclosed above. Tooltip lists speed. Default pane: "Pass detected ~0.2 s later (found from ball movement after the fact)". | JS and Chrome: tooltip and pane text. |
| 5 | Keyboard / accessibility | Space/Enter on the disclosure stop propagation. Timeline `role="slider"` with arrows, Page Up/Down, Home/End. Hidden `aria-live` moment summary. | JS: key mapping, slider maths across halves, summary text. Chrome: real CDP key presses. |
| 6 | 390 px layout | Title ellipsis with a `title` tooltip, Prev/Next captions, compact legend above the pitch, 48 px timeline. Tap-to-seek replaced the touch snap after the re-check (below). | Chrome: ellipsis, tooltip and legend visible at 390 px; screenshots. |
| 7 | Stale request race | Chunk cache keyed by match with a generation token; a failure removes only its own entry. | JS: a late failure of match A keeps B's entry, and a late success of A is not stored. |

The Chrome check also found a bug that was already there: the first replay frame could step back before kick-off (the rAF timestamp precedes `performance.now()`), which requested chunk −1. `dt` is now clamped at 0, `seek` clamps its position, and negative chunks are never requested.

### Re-check at `5c2f799` (two LOW items)

| # | finding | fix | regression test |
| --- | --- | --- | --- |
| 1 | Seek callback set the status line without checking the active match | Every match load, seek, jump and play takes a ticket from a view guard (match + generation). Async status, overlay and panel updates run through `whenCurrent(guard, ticket, …)`, so late replies for an older ticket are dropped. | JS: hold match A's frame request, switch to B, reject A: no error on B; a superseded seek in the same match is dropped. Chrome at 390 px: the same with a real held `fetch`; status empty, B at moment 1. |
| 2 | Taps on the dense tick strip picked a moment seconds away | A tap or click seeks to the tapped time. A tick is picked only on a fine pointer, within 6 px, with neighbouring ticks at least 12 px away. A "Nearest moment" button shows the closest moment and its offset and jumps on tap. The paused panel says "Paused between moments …". | JS: `timelinePick` (dense, touch, isolated, 11.6 vs 12 px) and the chip text. Chrome: at 390 px with touch emulation, a real tap halfway between two moments seeks to within ¾ px of the tapped time and selects no moment; the button jumps to the nearest moment. On desktop, an isolated tick (Game 1) is still picked directly. |

The Chrome harness now uses its own launcher. Teardown sends `Browser.close` without waiting for a reply, then terminates and kills Chrome with 5 s timeouts, so it cannot hang. The app's global limit of 120 requests/min per IP is reset before each page load in this scripted run, because the scripted run is faster than any person.

## Limitations

- **Moments are retrospective.** t* is located from later ball motion, and passes the detector misses lean towards incompletes (review findings a and b). The screen says "Moments are located after the fact. Not validated for live use."
- **All 7,816 labelled evaluation moments are on the timeline.** P3b's analysed set is 7,795. The other 21 have `turnover_3s` undetermined (period end or unknown outcome). Their badge shows a risk that no P3b result covers, and their after panel says the turnover could not be determined.
- **Loss timing is approximate.** 28 positives have the loss stamped up to about 1 s before t*, which is provider event-clock noise. The registered label counts them; the screen describes them as "around the pass".
- **The pass target is a best effort.** IDSSE fills `intended_receiver_id` of an incomplete pass with the opponent who won the ball, so only a same-team receiver counts as the target. Otherwise the panel says the target is not recorded and the arrow points to the recorded end location. For completed passes the arrow points to the receiver's position at t*, not to the end location, because IDSSE event times carry about ±1 s of clock noise.
- **Game 1 has only 60 moments** (the calibration sample). Its risk comes from a model that never saw it, but the option settings were tuned on it.
- **Toy physics, as in P3/P3b.** Labels come from straight, constant-speed 2-D ball flights and nine world shifts of the opponents. "Safe" means safe under that model only.
- **The replay is 12.5 Hz with interpolation.** The paused t* frame is the exact 25 Hz row.
- **Moment payloads are 0.05–0.9 MB per match**, sent uncompressed: the app has no gzip middleware and `src/tempo` was not modified. This is fine on loopback.
- **The app's global rate limiter (120 requests/min/IP) still applies.** Moment jumps need no request and replay chunks cover 20 s each, so normal use stays well under it. Seeking around very fast can still hit it.
- **CRLF checkout issue in this worktree (not committed).** `core.autocrlf=true` checked out `app/static/vendor/skillcorner/*` with CRLF, which broke the pinned-hash test. The two files were rewritten from the git blobs, as in the P3 worktree.
- **Owner visual acceptance is pending.** The screenshots establish layout and behaviour, not approval.
