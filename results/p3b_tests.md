# P3b test results

Windows, Python 3.14.0, run on 2026-12-13 after the full P3b run on an otherwise idle CPU. Commands:

```bash
python -B -X utf8 -m pytest tests -q -p no:cacheprovider
python -B -X utf8 -m pytest v2/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest experiments/p3_pass_robustness/tests -q -p no:cacheprovider
python -B -X utf8 -m pytest experiments/p3b_moments/tests -q -p no:cacheprovider
```

| suite | result |
| --- | --- |
| `tests` | 107 passed (baseline: 107) |
| `v2/tests` | 157 passed, 2 failed, 6 skipped (unchanged; the same 2 known temp-path validator failures: `test_idsse_oracle_detects_corruptions_and_cli_exits`, `test_cli_integrity_failure_nonzero`) |
| `experiments/p3_pass_robustness/tests` | 29 passed |
| `experiments/p3b_moments/tests` | 28 passed: 11 leakage tests plus 17 on `turnover_3s`, possession-event rules and the outcome join |

**Mutation check of the leakage tests.** Each leak was injected by hand, its tests were run, and the code was then restored.

| injected leak | result |
| --- | --- |
| the t* snapshot reads a row 2 frames after t* | the future-mutation tests fail (3/3) |
| passes with outcome `unknown` are dropped before detection | the event-mutation and outcomes-absent tests fail (4) |
| the detection anchor is shifted for incomplete passes (outcome-dependent offset) | the event-mutation tests fail (3/3) |

**Note.** Running `tests` without `-X utf8` fails `test_node_ui_primitives_and_all_inline_scripts_syntax` with a cp1252 `UnicodeEncodeError` (an environment issue). Running it while 16 RTON workers are busy fails `test_cpu_endpoint_latency_budget`. Neither failure occurs under the baseline command on an idle CPU.

`v3/rton`, `src/tempo` and the existing tests were not modified.
