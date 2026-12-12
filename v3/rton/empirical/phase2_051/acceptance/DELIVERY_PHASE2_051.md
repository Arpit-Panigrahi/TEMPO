# TEMPO R15/051 independent acceptance

**Phase 1 formal closure passed. The real Phase 2 pilot for DFL-MAT-J03WMX is blocked at source indexing.**

The governance seal binds the owner-approved six-pattern .gitignore overlay to the existing baseline and authorizes one bounded read of the standalone tracking file. I verified the allowlist, its 17 supporting hashes and the file stat without opening the XML. HEAD matches 0d60361e9eec379898cbb2bb67270901d7c1c41c. The before-and-after preservation checks found no tracked changes and all 91 scoped historical code and protocol hashes matched. I verified the earlier 043 technical seal and 050 source, model and runner seals. [Governance verification](governance_verification_051.json) · [Preservation](preservation_after_051.json) · [Historical seals](prior_seals_051.json)

The one source pass opened one tracking file and read 65,536 bytes before rejecting an unexpected XML structure at parser offset 332. Windows Job exit was 1 after 0.529339 seconds, with peak committed memory of 770,932,736 bytes and zero active processes at exit. The preceding startup failure occurred before a source open. The partial digest covers the first read buffer. There is no released index manifest or verified full local digest. The sealed scan records zero event reads. I verified the 42 source artifact hashes, including a hash-only check of the 12,288-byte unfinished database. I did not open the XML or query the database. [Source verification](source_verification_051.json) · [Source delivery](../source/DELIVERY_SOURCE_051.md)

| Stage | Disposition |
| --- | --- |
| Formal Phase 1 closure | PASS under the additive governance overlay |
| Offline source identity, grammar and row semantics | BLOCKED by UNEXPECTED_TRACKING_LAYOUT |
| Independent real source admission | BLOCKED. Full tracking digest, index and actual row semantics remain unverified. Publisher checksum or an authorized R09 BL-2 resolution is outstanding. |
| Outcome-blind ranking and causal eligibility | Unrun. Zero windows checked. Candidate and eligible denominators are unknown. |
| Joint and block-relaxed evaluation | Unrun. Zero of up to ten planned primaries attempted, with no frozen primary set or matched tactical matrix. |
| Paired stationary and CV forecasts | Unrun. No sealed online anchors or future windows. |

The preregistration precedes any tactical outcome. The independent D verifier checks the frozen rank and prefix, exact source binding, causal receipts, rederived CV state and model provenance, ordered retained plans, declared exclusion accounting, worlds, configuration, two method caps and expiry. Twelve targeted fixture tests passed in direct and traced runs with exit 0 and 92.5% executable-line coverage. No real access token or proposal approval was issued. Full source and proposal-exchange validation remain prerequisites to real execution. [Preregistration](PREREGISTRATION_051.md) · [Verifier](proposal_051.py) · [Coverage](coverage_final_051.json)

To clear the source gate, verify the actual tracking XML envelope and allowed non-frame structure against independently retained event-free schema evidence, then test that exact layout with a fixture. A further real tracking pass requires fresh explicit authorization. The checksum requirement needs publisher evidence or an explicit authorized resolution that identifies the historical and reverified SHA-256 values as local fingerprints. Neither step can be completed from the partial digest.

The result supports a Phase 1 preservation decision and a measured source-adapter failure. Real eligibility, feasibility, possession, unchosen-plan success, forecast error and any causal, calibrated, comparative or generalization claim remain unestablished. No real player identities appear here.

IDSSE attribution goes to Bassek, Rein, Weber and Memmert (2025), Scientific Data 12, 195, and DFL / Sportec Solutions AG under CC BY 4.0. [Article](https://doi.org/10.1038/s41597-025-04505-y) · [Dataset](https://doi.org/10.6084/m9.figshare.28196177)

The sealed runner passed nine tests with 85.55% line coverage. I verified 24 runner artifact hashes, eight fixture evidence hashes and both durable journals. The completed fixture used 603 pairs per method and 981 relaxed blocks, with 22 paired players at each forecast horizon. A separate approval timeout replay preserved zero computed cells. An earlier denser fixture reached the 60-second limit. These observations establish fixture readiness. [Runner verification](pilot_verification_051.json)

## Reproduce the independent checks

Run from the repository root with a fresh scratch directory.

```powershell
$d = 'v3/rton/empirical/phase2_051/acceptance'
$scratch = Join-Path $d ('_tmp_recheck_' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $scratch "$d/test_proposal_051.py"
python -B v3/rton/empirical/phase2_050/acceptance/seals_050.py
python -B v3/rton/empirical/phase2_050/acceptance/preservation_050.py
```

## Delivery self-evaluation

| Axis | Score | Evidence |
| --- | --- | --- |
| Accuracy | 5 | Source receipt, Job values and preservation were independently checked. |
| Completeness | 3 | Source rejection prevented real admission, selection, evaluation and forecast results. |
| Clarity | 5 | Each stage has an explicit disposition and scope. |
| Actionability | 4 | The parser offset narrows diagnosis. The actual element name was not retained. |
| Conciseness | 5 | The stage table carries the empirical disposition. |

Overall 4.4/5. The highest-impact improvement is a retained event-free schema specimen that distinguishes the actual XML envelope at the rejected byte from the fixture grammar.

