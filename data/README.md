# Local match data

Keep raw datasets and binary caches on your workstation. Never commit them.

## Get the data

Raw files live under `TEMPO_DATA_DIR`. If it is not set, the default is `C:\Users\arpit\Desktop\fcie\data`, or this `data/` folder when that path does not exist. Download and verify every match with:

```bash
python scripts/get_data.py            # fetch what is missing, verify everything
python scripts/get_data.py --check    # verify only, no network
```

The script checks each file against [checksums.json](checksums.json), which records the SHA-256 and source URL of each publisher file. Files already present with the right hash are skipped. An interrupted download resumes on the next run. If a download is blocked, the script prints manual instructions and exits non-zero. A local copy whose hash matches, such as the IDSSE XMLs at the old checkout root, is hard-linked instead of downloaded; pass `--seed-dir` to point at others.

Then load every match and print pass-table counts:

```bash
python -m v2.data.matches summary
```

Matches are registered in [v2/data/sources.py](../v2/data/sources.py).

## Layout under `TEMPO_DATA_DIR`

```text
metrica/Sample_Game_1_RawEventsData.csv              Metrica game 1 (CSV)
metrica/Sample_Game_1_RawTrackingData_{Home,Away}_Team.csv
metrica/Sample_Game_2_RawEventsData.csv              Metrica game 2 (CSV)
metrica/Sample_Game_2_RawTrackingData_{Home,Away}_Team.csv
metrica/Sample_Game_3_{metadata.xml,tracking.txt,events.json}   Metrica game 3 (EPTS + JSON)
idsse/DFL_02_01_matchinformation_DFL-COM-*_<match>.xml           IDSSE, 7 matches
idsse/DFL_03_02_events_raw_DFL-COM-*_<match>.xml
idsse/DFL_04_03_positions_raw_observed_DFL-COM-*_<match>.xml
derived/passes/<match>_passes.csv                    python -m v2.data.matches export
```

## Sources and licences

**Metrica Sports sample data:** [github.com/metrica-sports/sample-data](https://github.com/metrica-sports/sample-data), games 1–3. The publisher repository has no licence file, so the licence is recorded as unknown.

**IDSSE:** 7 Bundesliga and 2. Bundesliga matches. The [IDSSE dataset](https://doi.org/10.6084/m9.figshare.28196177) is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit Deutsche Fußball Liga (DFL) and Sportec Solutions AG and cite Manuel Bassek, Robert Rein, Hendrik Weber, and Daniel Memmert (2025), “An integrated dataset of spatiotemporal and event data in elite soccer,” *Scientific Data*, 12, 195. [Paper](https://doi.org/10.1038/s41597-025-04505-y)

Figshare's API and DOI pages return HTTP 403 to scripted clients, so the script downloads from the [pysport/idsse-data](https://huggingface.co/datasets/pysport/idsse-data) mirror. For the positions files, the script also checks the SHA-256 that the mirror publishes through Git LFS. The local J03WMX positions file, obtained separately, has the same hash.
