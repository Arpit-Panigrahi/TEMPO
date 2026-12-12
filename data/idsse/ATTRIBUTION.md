# IDSSE Dataset Attribution & Acquisition Status

- **Dataset:** Integrated Dataset of Spatiotemporal and Event Data in Elite Soccer (IDSSE)
- **Authors:** Manuel Bassek, Robert Rein, Hendrik Weber, Daniel Memmert (2025)
- **Publication:** *Scientific Data*, 12(1), 195 — DOI: `10.1038/s41597-025-04505-y` (Open-access XML verified via [PMC11787359](https://pmc.ncbi.nlm.nih.gov/articles/PMC11787359/))
- **Official Repository:** Figshare DOI `10.6084/m9.figshare.28196177` (`https://api.figshare.com/v2/articles/28196177`), companion code repo [`spoho-datascience/idsse-data`](https://github.com/spoho-datascience/idsse-data)
- **Data Owner & Authorization:** Deutsche Fußball Liga (DFL) / Sportec Solutions AG (TRACAB Gen5 optical tracking + official DFL match/event data)
- **License:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) — requires crediting the **Deutsche Fußball Liga (DFL)** and citing Bassek et al. (2025).

## Acquisition Status (`BLOCKED`)

Attempted on `2026-12-01`:
- `https://api.figshare.com/v2/articles/28196177` → `HTTP 403 Forbidden` (`Server: awselb/2.0`)
- `https://doi.org/10.6084/m9.figshare.28196177` → `HTTP 403 Forbidden` with Cloudflare `Cf-Mitigated: challenge`
- `https://www.nature.com/articles/s41597-025-04505-y` → Springer Nature bot challenge (`/_fs-ch-1T1wmsGaOgGaSxcX/`)

Per non-bypass and provenance rules, acquisition was halted without bypassing challenges or substituting unofficial mirrors. Selected deterministic target match: **`DFL-MAT-J03WMX`** (1. FC Köln vs FC Bayern München, 2023/05/27, 145,967 frames, 1,840 events). Local Metrica Sample Game 1 rights remain `unknown_local_evidence_absent`.
