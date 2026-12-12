# SkillCorner replay preview evidence

Local preview: http://127.0.0.1:8766/replay?episode=ep_07_goal_player10&frame=143

The old Match Center still instantiates TempoPitchReplay. Ports 8000 and 8001 served the same SHA256 as local tempo_pitch_replay.js (0456d0df7563fd30640c0c86b6aa812a1e4a32297b021a06202b0bbe96c12fb0). This supports unchanged active renderer, not stale JavaScript. Isolated port 8766 confirms the source mapping. Original rejected Run 11 browser cache was not retrospectively inspected.

Upstream: SkillCorner/opendata revision 4340d274572876239c154c90bc507a9b3250a656, viz_tools/SkillCorner_Tracking_Viewer.html. Original MIT license and SHA256 hashes are in app/static/vendor/skillcorner/PROVENANCE.json. Complete extracted viewer reused: pitch cache, players/ball rendering, transport, legend, timeline and optional layers. No dependency installs or data downloads. Adapter consumes existing canonical API. Old routes retained; only /replay route and Match Center link added.

Commands: PYTHONIOENCODING=utf-8 python scratch/audit_skillcorner.py; python -m pytest tests/test_skillcorner_replay.py -q; node --check app/static/replay_adapter.js. PowerShell sets $env:PYTHONIOENCODING='utf-8'. Audit launches Chrome with a fresh temporary profile, disables cache, uses CDP at 9337, and captures 1440x900 screenshots. Server uses nonexistent TEMPO_ENV_FILE and cleared Gemini/Google keys. No existing profile or work deleted.

before.png and after.png show episode 7 candidate frame 143; the prior historical audit did not explicitly record episode identity, so this matches current old-page selection. Eight motion PNGs capture actual playback, with motion.gif a convenient sequence (screenshot capture overhead means GIF timing is illustrative). audit.json records measured clocks and network requests; command-output.txt records exact frame state. Expected two-second deltas are 25/50/100 source frames for 0.5x/1x/2x. No external runtime requests or browser exceptions observed.

Limitations: discrete observed frames at canonical regular 25Hz, no interpolation or arbitrary irregular-timestamp clock support. Optional analytical layers are upstream features, not validated TEMPO models. Preview awaits owner visual approval; old viewer has not been removed. No full-suite claim; shared data/backend logic was not changed.

Self-evaluation: accuracy 4 (targeted tests and browser evidence; historical cache not recoverable), completeness 4 (preview delivered; visual acceptance pending), clarity 4 (provenance and evidence paths explicit), actionability 4 (live isolated route available), conciseness 4 (audit detail confined here), overall 4.0/5. Improvement: obtain owner visual acceptance before any replacement; user agreement remains unconfirmed.
