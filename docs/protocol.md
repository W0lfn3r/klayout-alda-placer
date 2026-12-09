# Engine protocol

The plugin runs the ALDA engine as a separate process: a job file (JSON) in, one JSON line per
event out. The contract — job keys, event kinds and their fields, stage order, exit codes, and
the PDK characterisation run — is written down once, in the engine repo:

- `docs/engine_contract.md` of the engine tag this plugin pins (`engine.lock`):
  `https://github.com/WolfN3r/ALDA_placementOptimizer/blob/<tag>/docs/engine_contract.md`
- in an installed engine: `<engine folder>/docs/engine_contract.md`

This file holds no copy of it; what the plugin relies on beyond the contract goes here.

## Pinned engine

`engine.lock` (JSON) pins the engine: `repo`, `tag`, `sha256` of the codeload tarball
`https://codeload.github.com/<repo>/tar.gz/refs/tags/<tag>`, and the paths extracted from it
(`include`, `exclude`: `dir/` = everything below, else a glob whose `*` stays inside one folder).
Set up engine downloads it with the stdlib only (`python/alda_placer/engine_fetch.py`, run by the
venv's Python), refuses a wrong sha256, and extracts into `~/.klayout/alda_placer/engine/<tag>/`;
an existing folder of that tag is used without a download. The download holds no PDK data
(`WorkDir/pdk/<pdk>/`): PDK folders come from the user (`pdk_root`).

## What the plugin relies on

- **Start:** `<venv>/bin/python <engine>/WorkDir/scripts/main.py --job job.json --log run.jsonl`,
  in its own process group, cwd = a new run folder `~/.klayout/alda_placer/runs/<time>/`
  (holds `job.json` and `run.jsonl`). A job without `output_dir` gets the run folder, so no
  output lands in the engine folder.
- **Events:** read from stderr (stdout is merged into it); a line that is not a JSON object with
  `event` is shown as plain text in the log.
- **Progress:** a `stage` start shows the stage name with a busy bar (main.py has no
  done/total); a `progress` event shows done/total and an ETA =
  `elapsed_s × (total − done) / done` for its phase.
- **End:** exit 0 → the `result` event's paths; 1 → the `error` event's `msg` (traceback in the
  log); 2 → the job was rejected, the argparse message is in the log.
- **Cancel:** SIGKILL to the process group (warmup workers included); no event, partial files
  stay in the run folder.
