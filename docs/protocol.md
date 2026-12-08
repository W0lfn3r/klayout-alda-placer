# Engine protocol

The plugin runs the ALDA engine as a separate process: a job file (JSON) in, one JSON line per
event out. The contract — job keys, event kinds and their fields, stage order, exit codes, and
the PDK characterisation run — is written down once, in the engine repo:

- `docs/engine_contract.md` of the engine tag this plugin pins:
  `https://github.com/WolfN3r/ALDA_placementOptimizer/blob/<tag>/docs/engine_contract.md`
- in an installed engine: `<engine folder>/docs/engine_contract.md`

This file holds no copy of it; what the plugin relies on beyond the contract goes here.
