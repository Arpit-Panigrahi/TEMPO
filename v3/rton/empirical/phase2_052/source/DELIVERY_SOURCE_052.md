# TEMPO R16/052 source delivery

**Real index BLOCKED at tracking-role validation.** The one authorized index pass reported `TRACKING_PAYLOAD_ROLE` at Expat byte offset 332, while validating `PutDataRequest / Positions / MetaData`. The observed element begins at byte 279. The parser required the Type marker to denote raw or observed tracking using the retained source naming. Its value fell outside that admitted set. This establishes a grammar mismatch. The diagnostic recorded attribute names and the index receipt reports the reason code. Neither receipt includes the Type value.

The diagnostic and index each opened the exact tracking XML once and read 65,536 bytes in one call. Both partial digests match the 051 first-buffer digest. The diagnostic took 0.779 seconds and peaked at 770,592,768 bytes of committed Job memory. The index took 2.485 seconds and peaked at 770,871,296 bytes. Each Job ended with zero active processes. The attempts opened zero event and metadata files. The index attempt has exit 1, a 12,288-byte unreleased staging database and no manifest. The full historical local digest, publisher checksum and remaining actual measurement semantics are unverified. The local-fingerprint conditional admission remains unsatisfied. There was no retry, selection, tactic evaluation or posthoc read.

The fixture covers the observed `MetaData / PitchSize` hierarchy, exact namespace and attribute-name allowlists, 105 by 68 m pitch, unknown and event structures, forbidden XML constructs, tamper and latch behavior. The distinct fixture Type values are modeled from the retained tracking role names. No retained specimen established the actual file's Type value before the pass. The 050 validator accepted the fixture prefix, and future mutation changed the authorized posthoc output while preserving the causal model frames. The 052 reader retrieves eligible keys before fetching canonical payload by exact key. SQLite physical page isolation remains unverified. The adapter contract documents this limitation.

Direct and traced fixture runs each passed 32 tests with exit 0. Tracing covered 440 of 509 executable lines (86.44%) across diagnostic, launcher, grammar and index adapter. The fixture gate and early policy digests were checked before the index read. A launcher canary initially used a context manager unsupported by the retained Job class and stopped before starting a child. The corrected canary exercised the inherited Job handle and hard memory limits with an empty request and zero payload reads. The PowerShell host also rejected the initial file encoding option before creating either attempted file. The retained RED evidence named `red_diagnostic_v2` comes from the corrected test-file creation.

Source is attributed to Bassek, Rein, Weber and Memmert (2025), Scientific Data 12, 195, and DFL / Sportec Solutions AG, CC BY 4.0, under retained governance records. Article DOI 10.1038/s41597-025-04505-y. Dataset DOI 10.6084/m9.figshare.28196177.

| Axis | Score | Evidence |
| --- | ---: | --- |
| Accuracy | 5 | Two separately sealed receipts distinguish the structural element start and the failure offset. |
| Completeness | 3 | The sole authorized index pass could not verify the full file or release an index. |
| Clarity | 5 | Diagnostic, index and fixture results identify their separate bounds and outcomes. |
| Actionability | 4 | The exact unresolved role marker is isolated. A retained provider specification for that marker would be needed to justify a grammar change. |
| Conciseness | 5 | The source disposition, access counts and remaining evidence gaps are reported together. |

Overall 4.4/5. The missing retained Type definition is the highest-impact evidence gap. The diagnostic design could have recognized a vetted set of safe schema-marker values without exposing source identifiers.
