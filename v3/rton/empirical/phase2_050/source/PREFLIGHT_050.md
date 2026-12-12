# Source preflight 050

**Real admission, indexing and pilot source reads are BLOCKED.** The owner scope identifies one local match and makes execution conditional on actual gates. Frozen R10 `empirical/eligibility/DELIVERY_NPZ_BRIDGE_040.md` §4 requires an explicit owner-approved event-free index/provenance policy, source-rights/roster/holder sign-off and a real access gate. The R09 reconciliation independently requires owner-approved measurement provenance before evaluation. The scoped task authorizes integration work but provides no separately approved source schema and policy that satisfy those gates. Phase 1 engineering passed technical review. Formal Phase 1 preservation approval remains pending for the six .gitignore additions. No explicit rule making formal Phase 1 acceptance a prerequisite for source indexing was identified in the inspected Phase 1 delivery, gate, R07 eligibility spec or R10 bridge delivery. The source admission blocker applies independently.

## Local source inventory and disposition

All paths are relative to `C:/Users/arpit/Desktop/fcie`. The frozen executable real allowlist is empty. These exact paths were identified for review only.

| Candidate path | Metadata-only disposition |
| --- | --- |
| `DFL_04_03_positions_raw_observed_DFL-COM-000001_DFL-MAT-J03WMX.xml` | Tracking role established by V2 provider. 418,524,833 bytes by stat. Prior local SHA-256 `d3dd92e509421a6466acb0a083c009035f1751bc5fd9ef42ffa8f20d01cf7d49` from LOCAL_PROVENANCE.json. No fresh content identity check. |
| `DFL_02_01_matchinformation_DFL-COM-000001_DFL-MAT-J03WMX.xml` | 11,930 bytes by stat. Provider extracts pitch and roster. Static-only schema and event isolation have not been established for this exact artifact. |
| `v2/runtime/cache/DFL-MAT-J03WMX_523ebca75648eeb7916e67b7/arrays.npz` | 215,742,512 bytes by stat. Member inventory and physical row layout unverified. The V2 catalog writes companion metadata with serialized events. |
| `v2/runtime/cache/DFL-MAT-J03WMX_c3b61a161516a95ab0dbd221/arrays.npz` | Same size and admission blockers as the other cache. |

The source event XML and cache metadata are outside the allowlist. Real payload opens, header/member reads, logical bytes, index scans, workers, prefix windows and posthoc windows were all **zero**. No real index or checksum was produced. No real Job measurement exists. The synthetic adapter uses fixed binary records, rejects ZIP/NPZ inputs and never reads companion metadata.

## Semantics from existing records

The frozen eligibility spec cites prior V2 records for 145,967 frames at 25 Hz, 70,708 in period 1 and 75,259 in period 2, and a documented 105 × 68 m pitch. These are historical report values. The provider maps `FrameSet/@GameSection` to period and uses `Frame/@N` as source ID and `Frame/@T` as ISO tracking time, checking cross-FrameSet clock consistency. It derives elapsed seconds from the first tracking timestamp, translates X/Y by half pitch dimensions from centred coordinates, and uses observed finite X/Y for visibility. Ball Z is metres and BallStatus assigns active/inactive only for valid 0/1. R07 distinguishes observed 11v11 from an authoritative on-pitch roster and reports unknown attack direction. No strict context, possession, conditional eligibility or roster stability was inferred here.

IDSSE is published under CC BY 4.0 with DFL authorization. The local provenance ledger records an owner-supplied upload. Publisher checksum remains unverified. Scope is local preparation for this match only. Attribution goes to Bassek, Rein, Weber and Memmert (2025), Scientific Data 12, 195, and DFL / Sportec Solutions AG. [Article](https://doi.org/10.1038/s41597-025-04505-y) · [Dataset](https://doi.org/10.6084/m9.figshare.28196177)
