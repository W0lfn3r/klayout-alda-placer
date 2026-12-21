# ALDA Placer for KLayout

Analog device placement inside KLayout: a SPICE netlist in, the placed devices out, opened as a
layout you can adjust. Every instance carries its name, model, sizes and terminal nets. The
spacing follows the PDK's rules; run your own DRC and LVS on the result
([The placed layout](#the-placed-layout)).

> **Status: 0.6.0 in development.** Places sky130A and gf180mcuD netlists; this version is tested
> on macOS so far ([Limits](#limits)).

## Install

Requirements:
- **KLayout ≥ 0.28.13** with Qt bindings (the default builds). Its own Python ≥ 3.9 runs the dialog.
- **Python 3.12–3.13** for the placement engine (KLayout's own Python may be older). Found on
  `PATH` and in the usual folders (Homebrew, python.org, pyenv, `~/.local/bin`), or chosen in the
  setup wizard. Debian/Ubuntu: also `python3.1x-venv`.
- **Internet** once, at engine setup: ~2 MB engine, then ~600 MB of packages; about a minute on a
  fast line.

No PDK to install: the engine brings its PDKs ([Supported PDKs](#supported-pdks)).

**From GitHub** (the way for now): clone into KLayout's package folder and restart KLayout.

```bash
git clone https://github.com/W0lfn3r/klayout-alda-placer ~/.klayout/salt/alda_placer
```

On Windows the folder is `%USERPROFILE%\KLayout\salt\alda_placer`. Nothing else to configure: the
package adds its own Python folder at start-up.

**Salt package manager**: not registered yet. Once it is: Tools → Manage Packages → Install New
Packages → *alda_placer* → Apply.

## Quick start

1. **Tools → ALDA Placer…**. The first time, the engine window opens by itself: **Install** (a few
   minutes). It opens again only when a plugin update needs a newer engine.
2. **1 Netlist**: choose the SPICE file. It is read at once and summarised in one line.
3. **2 PDK**: keep *(detect from the netlist)*. The status line names the PDK found.
4. **3 Placement**: keep *Balanced* → **Place**. The placed layout opens in a new view.

## Use

Tools → ALDA Placer… (or the toolbar button) opens one window: three numbered steps, a status line
at the bottom, and **Place**.

- **Cancel** appears in the status line while something runs.
- When Place is disabled, the hint next to it says what is missing.
- **Log…** opens the log of the last run. Its **Open log file**, **Open folder** and **Copy path**
  buttons lead to the run's folder. The engine setup's log is `~/.klayout/alda_placer/setup.log`.

### Engine

The engine window opens by itself when the engine is missing or outdated; **Engine…** reopens it.
**Install**:

- creates a Python environment in `~/.klayout/alda_placer/venv` (kept on updates while the Python
  stays the same);
- downloads the engine release this plugin is pinned to, and checks its checksum;
- installs the engine's packages;
- installs the native kernel (faster placement): prebuilt for Linux x86_64/aarch64, Windows x64
  and macOS, no compiler needed. Elsewhere it is built with Rust; if that fails, the engine runs
  its Python kernels.

**Options**: another Python; a local engine folder (a development checkout of the engine); a
temporary Rust in `~/.klayout/alda_placer/rust/` (removed afterwards) when no prebuilt kernel fits.
On Windows, a Rust build needs Rust on `PATH` and the MSVC build tools.

### 1 Netlist

The SPICE netlist; empty = a random sky130A demo netlist.

- Choosing a file reads it at once (the engine runs up to device generation). The summary line
  shows the PDK, devices → blocks, the top subckt, dropped devices and netlist dummies; its tooltip
  lists the models and subckts.
- **Devices…** lists the blocks (sortable), their groups, the netlist dummies and dropped devices.
- **Options**: the top subckt (empty = the last `.subckt`; the list fills after a read) and more
  parameter files.
- **Read again** after editing the file.

**Parameter files are found by themselves.** Device sizes written as parameters (`W={pw}`) need
their values:

- Every read follows the netlist's `.include` / `.inc` / `.lib <file>` lines, also inside included
  files.
- A path that does not exist here (e.g. `~/Thesis/parameters/x.cir` from another machine) is
  looked up by its file name in the netlist's folder and two levels below.
- When parameters are still undefined, the SPICE files there that define them with `.param` are
  taken too.
- SPICE parameter files (`.param` / `.params`, `+` continuations, `;` comments, `0.8u`,
  expressions) are converted to the engine's JSON in `~/.klayout/alda_placer/params/`.
- Files under **Options** (JSON or SPICE) come last and win.

The log lists every file used and every parameter defined nowhere; the summary line names the
files.

### 2 PDK

*(detect from the netlist)* or one of the engine's PDKs (sky130A, gf180mcuD). Detect picks the PDK
that knows every device model of the netlist; when none does, the netlist's summary line shows the
engine's message with each unknown model. Choosing a PDK reads the netlist again with it.

**Layer colours…** sets your own `.lyp` for the PDK. The GDS opens with the first of these that
exists:

1. your `.lyp` for this PDK (**Layer colours…** → *Reset* goes back to the next ones);
2. the KLayout technology of the PDK (Tools → Manage Technologies), matched by name: `sky130A`,
   or a technology whose name the PDK starts with (`gf180mcu` for gf180mcuD);
3. the engine's copy of the PDK's own `.lyp`;
4. else KLayout's default colours.

The status line says which one applies.

### 3 Placement

| Quality | ILP time limit per sub-model | Optimality gap | Warmup runs |
|---|---|---|---|
| Fast | 2 s | 5 % | 4 |
| Balanced | 5 s | 3 % | 8 |
| Precise | 30 s | 1 % | 8 |

A sub-model is one placement problem: the top subckt, and every subckt below it in three shapes
(tall, square, wide). The step shows the expected run time as an upper bound (sub-models × (time
limit + warmup time) + ~5 s); most sub-models finish well before their limit.

- **Write a GDS and open it**: on by default.
- **Advanced…**: three levels on the left. **Global** holds:
  - algorithm: ILP with warmups (default); B*-tree or sequence pair with simulated annealing;
    particle swarm; or exhaustive (all four, the best wins);
  - seed and cost weights;
  - the engine's options, listed by the engine itself with their help: type in the filter
    (Ctrl+F), pick one with Up/Down, Enter adds it at its default; set the value, Esc goes back
    to the filter. **×** removes an option again (the engine's default applies). Examples:
    warmup strategy and runs, ILP solver, symmetry mode, native kernels, `drop_unknown`,
    `num_blocks` (devices of the demo netlist);
  - **Other keys (JSON)**: job keys the list does not have, applied last.

  **Runs** places the same netlist several times in one go, each run with its own values:
  - the sweep bar: pick a key (or press Enter on one in the list), type values (`0.5, 1, 2`) or a
    range (`0.5:0.5:2`, start:step:stop, end included), press Enter or **Add**. **All
    combinations** gives every run so far once per value; **One at a time** adds one run per
    value. Choose TOP or a subckt first to change only that subckt;
  - the table: **Nominal (global)** is the run with no own values. An empty cell is inherited:
    its tooltip shows the value and where it comes from. Type into a cell to set it; **Delete**
    clears the selected cells, or removes the selected rows (as **Remove selected**). **Add run** adds
    an empty run;
  - the count of runs, and of views they open, is under the table.

  **Subckts (all runs)** sets topology, optimizer and cost weights per subckt, for every run. A
  run's own value for that subckt wins.

  Under all levels: **Job sent to the engine** (the whole job as **Place** sends it),
  **Export setup…** (saves that job as a JSON file) and **Import setup…** (loads the settings,
  runs and subckt values of a job file; not its netlist, PDK, top or parameters).

**Place** runs the job. Afterwards, above the status line: the area, the wirelength (HPWL:
half-perimeter wirelength of all nets), the width / height ratio and the cost. Exhaustive runs
show every run's cost; hierarchical runs show per round the best shape and the time; every ILP
solve shows its start and final objective. The GDS opens in a new view with the layer colours of
step 2.

With several runs: the cost of each run, and one view per run named by its values (for example
`TOP.wl=10, comp_core.ar=0.2`). Runs that end up the same are placed once; the result says so.
More than 25 views: **Place** asks first. Exhaustive runs open the best placement;
**Open all placed runs (N)** opens the others.

Each engine call gets a folder in `~/.klayout/alda_placer/runs/`; the inputs are kept in
`~/.klayout/alda_placer/settings.json`.

## The placed layout

Top cell `TOP`; one cell per block, the device PCells stay instances inside it. Instance
properties carry what the placer knew; GDS keeps the integer keys, OASIS also the names:

| Key | Name | Device instance (in a block cell) | Block instance (in `TOP`) |
|---|---|---|---|
| 1 | `name` | instance name from the netlist (`dummy` for dummies) | block name |
| 2 | `model` | model | — |
| 3 | `sizes` | sizes, JSON (W, L, nf, m) | — |
| 4 | `nets` | terminal → net, JSON | — |
| 5 | `symmetry` | symmetry group / partner | group symmetry |
| 6 | `variant` | — | variant (rows × cols, dummies) |

Pin labels carry the net names. Airwires (one path per net between pin centres, power nets left
out) are on the annotation layer. The layout's meta info holds the full placement JSON and the
netlist's path and hash.

**DRC and LVS are yours to run.** The placer keeps the spacing between devices, guard rings and
blocks from a simplified set of the PDK's rules, and routes nothing between blocks. That is enough
to place, not to sign off: run the PDK's full DRC and LVS (your decks, your tool) on the result.

## Supported PDKs

Both ship with the engine, with the PDK's own KLayout PCells: nothing to install or prepare.

| PDK | Devices |
|---|---|
| sky130A (SkyWater 130 nm) | 43: MOS (1.8 V incl. LVT / HVT, 3.3 V and 5 V native, 5 V / 10 V), poly / diffusion / well / metal resistors, MIM caps, varactors, diodes |
| gf180mcuD (GlobalFoundries 180 nm) | 53: MOS (3.3 V, 5 V, 6 V incl. native), MOS caps, MIM cap (metal 4–5), poly / diffusion / well / metal resistors, diodes, NPN / PNP, eFuse |

A device the PDK's PCells cannot draw (e.g. sky130 20 V MOS, VPP caps, BJTs) stops the netlist
read with the reason; the option `drop_unknown` in **Advanced…** places the rest without it.

## Adding a PDK

The engine finds a PDK by its folder `WorkDir/pdk/<pdk>/`; the PDK list and *(detect from the
netlist)* then pick it up by themselves. A PDK folder holds:

| File | What it holds |
|---|---|
| `devices_<pdk>.json` | every device the PCells draw: PCell, parameters (range, default, grid), terminals |
| `netlist_<pdk>.toml` | how netlists write the devices: units, multiplier names, renamed and refused models |
| `pcell_<pdk>.toml`, `<pdk>.layermap` | which layers connect, and layer names ↔ GDS numbers |
| `pce_tech_<pdk>.json` | the design rules by rule ID, layers and vias |
| `alda_<pdk>.json` | the placer's additions: guard rings, deep n-well frames, device classes, routing tracks |
| `gaps_<pdk>.json` | the spacing between devices, rings and blocks, computed by the engine from the files above |
| `libs.tech/klayout/` | the PDK's own KLayout files: PCells and layer colours (`tech/*.lyp`) |

The format of each file, with examples, is in the engine's
[Adding a PDK](https://github.com/W0lfn3r/ALDA_placementOptimizer/blob/master/docs/adding_a_pdk.md).
A downloaded engine is replaced on every update, so put your PDK into a local engine checkout:
**Engine… → Options → Use a local engine folder**, then add the folder to its `WorkDir/pdk/`.

## Limits

- PDKs: sky130A and gf180mcuD; another PDK needs its folder ([Adding a PDK](#adding-a-pdk)).
- Tested platforms: 0.6.0 on macOS (Apple silicon) so far; 0.5.0 also on Linux (IIC-OSIC-TOOLS
  container). Windows x64: engine setup, a placement and Cancel pass in CI; the dialog itself is
  not yet tried there. Windows on ARM is not supported (no `klayout` wheel).
- No routing between blocks; the result is a placement with airwires.
- One engine run at a time per dialog; a run cannot be resumed after Cancel.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Setup: "No Python 3.12–3.13 found" | install one (Homebrew `python@3.13`, python.org, Windows `py` installer, `apt install python3.12 python3.12-venv`) and restart KLayout, or **Choose another Python…** |
| Setup fails at the environment step on Debian/Ubuntu | `ensurepip` missing: `sudo apt install python3.1x-venv` |
| Setup fails at the download | no internet or a proxy: the wizard's log shows the URL; a local engine folder also works |
| Netlist read: "no single PDK knows all models" | the netlist uses models of no shipped PDK (or of two): the message lists each model and the PDKs that know it. Fix the netlist, or add the PDK ([Adding a PDK](#adding-a-pdk)) |
| Netlist read: "models missing from <pdk>" | the PDK chosen in step 2 is not the netlist's: choose *(detect from the netlist)* |
| Device sizes missing or "undefined parameter" | the netlist's parameter file was not found: the log's *Parameters:* lines say where it was looked for; add it under Options → Parameter files |
| GDS opens with default colours | no `.lyp` found for the PDK: **Layer colours…** in step 2 |
| Run ends with "rejected by the engine (exit 2)" | a job key the engine does not know (one in **Other keys (JSON)**, or a 0.5.0 one with a newer engine): see the log line and the engine's [job contract](https://github.com/W0lfn3r/ALDA_placementOptimizer/blob/master/docs/engine_contract.md) |
| **Place** off: "Placement → Advanced… names subckts the netlist does not have" | a run or **Subckts (all runs)** names a subckt the netlist read last does not have (marked ⚠): clear those values, or read the right netlist |
| Updated from 0.5.0 | `~/.klayout/alda_placer/pdk/` (dictionaries and rules of 0.5.0) is no longer used and can be deleted |
| Anything else | each engine call has a folder in `~/.klayout/alda_placer/runs/` with `job.json` and `run.jsonl` (all events); an internal error of the dialog shows its traceback in a message box |

## Contributing

Repository layout, development setup, releases and branches: [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
