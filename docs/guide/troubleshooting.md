# Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Setup: "No Python 3.12–3.13 found" | install one (Homebrew `python@3.13`, python.org, Windows `py` installer, `apt install python3.12 python3.12-venv`) and restart KLayout, or **Engine… → Options → Use another Python…** |
| Setup fails at the environment step on Debian/Ubuntu | `ensurepip` missing: `sudo apt install python3.1x-venv` |
| Setup fails at the download | no internet or a proxy: the engine window's log shows the URL; a local engine folder also works |
| Netlist read: "no single PDK knows all models" | the netlist uses models of no shipped PDK (or of two): the message lists each model and the PDKs that know it. Fix the netlist, or add the PDK ([Adding a PDK](adding-pdk.md)) |
| Netlist read: "models missing from <pdk>" | the PDK chosen in **1 Netlist & PDK** is not the netlist's: choose *(detect from the netlist)* |
| Device sizes missing or "undefined parameter" | the netlist's parameter file was not found: the log's *Parameters:* lines say where it was looked for; add it under **Options ▸** → **Parameter files** in **1 Netlist & PDK** |
| GDS opens with default colours | no `.lyp` found for the PDK: **Options ▸** → **Layer colours…** in **1 Netlist & PDK** |
| Run ends with "rejected by the engine (exit 2)" | a job key the engine does not know (one in **Other keys (JSON)**, or a 0.5.0 one with a newer engine): see the log line and the engine's [job contract](https://github.com/W0lfn3r/ALDA_placementOptimizer/blob/master/docs/engine_contract.md) |
| **Place** off: top banner names missing subcircuits | **Advanced…** (**Setup & Hierarchy** or **Runs**) names a subckt the netlist read last does not have (marked ⚠): clear those values, or read the right netlist |
| Updated from 0.5.0 | `~/.klayout/alda_placer/pdk/` (dictionaries and rules of 0.5.0) is no longer used and can be deleted |
| An internal error of the dialog | a message box shows its traceback |

## Where to look

- **Log…** in the placer window: the log of the last run.
- `~/.klayout/alda_placer/runs/`: one folder per engine call, with `job.json` (what was sent) and
  `run.jsonl` (every event the engine sent back).
- `~/.klayout/alda_placer/setup.log`: the log of the engine setup.

## Reporting a bug

Open an issue at [github.com/W0lfn3r/klayout-alda-placer/issues](https://github.com/W0lfn3r/klayout-alda-placer/issues)
with:

- the plugin version (the placer window's title) and the engine version (**Engine…**);
- your OS and KLayout version;
- what you did and what happened: the message, or the traceback of an internal error;
- the run's `job.json` and `run.jsonl`, or `setup.log` for a setup error. They hold your paths
  and the netlist's names: remove what you do not want to share.
