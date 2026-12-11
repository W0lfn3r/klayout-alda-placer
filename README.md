# ALDA Placer for KLayout

Analog device placement inside KLayout: SPICE netlist + PDK in, a DRC-clean placement out,
opened as a layout you can adjust and ship. Every instance carries its name, model, sizes and
terminal nets.

> **Status: 0.5.0** (PDK list from the PDK root with each PDK's state, parameter files found by themselves, `$PDK` set per run). Prebuilt native kernels: setup needs no Rust or compiler on Linux
> x86_64/aarch64, Windows x64 and macOS. Tested with sky130 on Linux (IIC-OSIC-TOOLS container)
> and macOS (Apple silicon). Windows x64: engine setup, a placement and Cancel pass in CI; the
> dialog itself is not yet tried there. See *Limits* below.

## Install

Requirements:
- **KLayout ≥ 0.28.13** with Qt bindings (the default builds; 0.28.13 is the first that installs Salt packages from GitHub); its own Python ≥ 3.9 runs the dialog.
- **Python 3.12–3.13** for the placement engine (KLayout's own Python may be older). Found on
  `PATH` and in the usual folders (Homebrew, python.org, pyenv, `~/.local/bin`), or chosen in the
  setup wizard. Debian/Ubuntu: also `python3.1x-venv`.
- **Internet** once, at engine setup (engine download from GitHub, packages from PyPI; ~2 MB, then
  ~600 MB of packages in `~/.klayout/alda_placer/venv`; about a minute on a fast line).
- **An installed PDK with KLayout PCells** for real layouts (`$PDK_ROOT`, e.g. sky130A from
  volare / ciel: `libs.tech/klayout` and the SPICE models). Without one, only the built-in
  gpdk090 demo runs (no GDS).
- Native kernels (optional, faster): prebuilt for Linux x86_64/aarch64, Windows x64 and macOS
  (Intel and Apple silicon), downloaded at setup; no compiler needed. Elsewhere, or with a local
  engine checkout: a C linker and Rust (the wizard can fetch a temporary Rust on Linux and macOS;
  on Windows, Rust on `PATH` and the MSVC build tools).

**Salt package manager** (once the package is registered):
Tools → Manage Packages → Install New Packages → *alda_placer* → Apply.

**From GitHub** (works now): clone into KLayout's package folder and restart KLayout.

```bash
git clone https://github.com/W0lfn3r/klayout-alda-placer ~/.klayout/salt/alda_placer
```

Nothing else to configure: the package adds its own Python folder at start-up.

## Quick start

1. Tools → ALDA Placer…. The first time (and again only when a plugin update pins a new engine
   release) the engine window opens by itself: **Install** (a few minutes: environment, engine
   download, packages, prebuilt native kernel).
2. **1 Netlist**: choose the SPICE file; it is read at once and summarised in one line.
3. **2 PDK**: PDK root (the folder holding `sky130A/`); the PDK list shows every PDK there and its
   state. If the status line says rules are missing: **Prepare rules** (it shows the expected time
   first; a few minutes for a netlist's devices; once per PDK and new models). The netlist is then
   read again.
4. **3 Placement**: keep Balanced → **Place**. The placed layout opens in a new view.

## Use

Tools → ALDA Placer… (or the toolbar button). One window, three numbered steps, one status line
at the bottom (**Cancel** appears while something runs) and **Place**. **Log…** opens the
log in its own window; every run also writes it to `log.txt` in its run folder, and the window's
**Open log file**, **Open folder** and **Copy path** buttons lead there. The engine setup's log is
`~/.klayout/alda_placer/setup.log`. When Place is disabled, the hint next to it says what is missing.

**Engine** (opens by itself when the engine is missing or outdated; **Engine…** reopens it):
creates `~/.klayout/alda_placer/venv` from the Python found on `PATH` (kept on updates while it is
the same Python), downloads the engine release pinned in `engine.lock` into
`~/.klayout/alda_placer/engine/<tag>/` (sha256 checked), installs its packages, and the native
kernel: the prebuilt wheel of the pinned release (sha256 checked), else a build with Rust from
`PATH`. A failed native kernel only means Python kernels. **Options**: another Python, a local
`ALDA_placementOptimizer` checkout (development), a temporary Rust in
`~/.klayout/alda_placer/rust/` (removed afterwards) when no prebuilt kernel fits.

**1 Netlist**: SPICE netlist (empty: a random gpdk090 demo netlist). Choosing it runs the engine
up to device generation: PDK, devices → blocks, top, dropped devices and netlist dummies (models
and subckts in the tooltip). **Devices…** lists the blocks (sortable), their groups, the netlist
dummies and dropped devices. **Options**: top subckt (empty = the last `.subckt`; the list fills
after a read) and more parameter files. **Read again** after editing the file.

*Parameter files are found by themselves.* Device sizes written as parameters (`W={pw}`) need
their values. Every read follows the netlist's `.include` / `.inc` / `.lib <file>` lines (also
inside included files); a path that does not exist here, such as `~/Thesis/parameters/x.cir` from
another machine, is looked up by its file name in the netlist's folder and two levels below. When
parameters are still undefined, the SPICE files there that define them with `.param` are taken
too. SPICE parameter files (`.param` / `.params`, `+` continuations, `;` comments, `0.8u`,
expressions) are turned into the engine's JSON in `~/.klayout/alda_placer/params/`. The log lists
every file used and every parameter defined nowhere; the summary line names the files. Files
under **Options** (JSON or SPICE) come last and win.

**2 PDK**: the PDK root (`$PDK_ROOT`: the folder of installed PDKs, each with its PCells, DRC
decks and SPICE libraries) and the PDK. The list holds every PDK of the root (a folder with
`libs.tech/klayout`) and every PDK with a dictionary, each with its state:

| State in the list | Meaning | What to do |
|---|---|---|
| ready (rules for all N models) | every model of its dictionary is measured | nothing |
| partly prepared (rules for k of N models) | the models of earlier netlists are measured | Prepare rules when a netlist needs others (the status line says so) |
| rules not prepared yet | dictionary, no rules | Prepare rules |
| not supported yet (no dictionary) | installed, but nothing tells the extractor how its PCells become models | **How to add…** ([Adding a PDK](#adding-a-pdk)) |
| … , not in this PDK root | dictionary, but the root does not hold the PDK | choose the root that does |
| built-in demo, no GDS | gpdk090 | nothing |

*(detect from the netlist)* picks the PDK whose rules know every model of the netlist; when none
does, the status line and the log name the root's PDKs that are not supported yet. A PDK's files
live in `~/.klayout/alda_placer/pdk/<pdk>/` (**Open folder**). **Prepare rules** turns the
dictionary (`convert.json`) into `characterize.json` when there is none (an existing one is never
overwritten), estimates the extraction and asks, then measures the rules into `pdk.json` (the
netlist's devices: appended, a few minutes; with *all models* checked: ~20 min). Every engine
process gets `$PDK` = the chosen PDK's folder (the IIC-OSIC-TOOLS container exports
`PDK=sky130A` for all of them). gpdk090 is built in and needs none.

**3 Placement**: quality Fast / Balanced / Precise (ILP time limit per sub-model 2 / 5 / 30 s,
gap 5 / 3 / 1 %, 4 / 8 / 8 warmup runs), **Write a GDS and open it** (needs a PDK with PCells, not
gpdk090, and the PDK root) and the expected run time as an upper bound: sub-models × (time limit
+ warmup time) + ~5 s, where every subckt below the top is placed in three shapes (tall, square,
wide); most sub-models finish well before their limit. **Advanced…**: algorithm (default ILP with
warmups; B*-tree or sequence pair with simulated annealing, particle swarm, or exhaustive = all
four, best wins), seed, cost weights, engine options (warmup strategy and runs, ILP solver,
symmetry mode, native kernels, drop unknown devices) and extra job keys that override everything
(e.g. `{"num_blocks": 20}` for the demo netlist).

**Place** runs the job. Afterwards, above the status line: area, HPWL, W/H and cost of the
placement (exhaustive: the best run and every run's cost; hierarchical: per round the best of
its shapes and the time; per ILP solve its start and final objective), and the GDS opens in a
new view with the PDK's layer colours. Each engine call gets a folder in
`~/.klayout/alda_placer/runs/`; the inputs are kept in `~/.klayout/alda_placer/settings.json`.

## The placed layout

Top cell `TOP`; one cell per block, the device PCells stay instances inside it. Instance
properties (integer keys; GDS keeps only those, OASIS also the same names as string keys):

| Key | Device instance (in a block cell) | Block instance (in `TOP`) |
|---|---|---|
| 1 | instance name from the netlist (`dummy` for dummies) | block name |
| 2 | model | — |
| 3 | sizes, JSON (W, L, nf, m) | — |
| 4 | terminal → net, JSON | — |
| 5 | symmetry group / partner | group symmetry |
| 6 | — | variant (rows × cols, dummies) |

Pin labels carry the net names; airwires (one path per net between pin centres, power nets
left out) are on the annotation layer; the layout's meta info holds the full placement JSON and
the netlist path and hash. Spacing follows the extracted rules; run your own DRC and LVS on the
result.

## Supported PDKs

| PDK | Dictionary | Notes |
|---|---|---|
| sky130A (SkyWater 130 nm) | shipped with the engine (`sky130`) | MOS (1.8 V, 5 V, 10 V), poly / diffusion / metal / p-well resistors, MIM caps, varactors, diodes, BJTs, photodiode, VPP caps |
| gpdk090 | built in | demo only: no PCells, no GDS |
| gf180mcuD, ihp-sg13g2, ihp-sg13cmos5l | not yet | installed in IIC-OSIC-TOOLS; listed as *not supported yet*. Their PCells load in the engine, but its rule extractor still needs to learn their PCell styles (no `type` choice, guard rings drawn by the device, sizes with units): planned for the next engine release |

## Adding a PDK

A PDK becomes placeable through its **dictionary**, `convert.json`: what the rule extractor
cannot discover by itself. The extractor finds on its own every PCell's parameters and minimum
sizes, the layers each one draws, the layer numbers (from the `.lyp`) and the pins of every SPICE
model. The dictionary adds:

- `sources`: the PDK's layer file (`.lyp`) and SPICE model files (`$PDK_ROOT/$PDK/…`);
- `spec.container`: the PCell macro (`.lym`) and the KLayout DRC decks;
- `spec.library` / `technology`: the PCell library name (and its technology, if it has one);
- `families`: per device family (MOS, resistors, caps, …) which PCells draw which netlist model
  and how netlist W / L / nf become PCell parameters;
- `spec.guard_rings`, `pins`, `routing`: the ring PCell, the layers of the device pins, metal
  widths and spaces.

Steps:

1. Choose the PDK in step 2 (it shows *not supported yet*) and click **Open folder**: this is
   `~/.klayout/alda_placer/pdk/<pdk>/`, named after the PDK's folder in the root (`gf180mcuD`).
2. Put its `convert.json` there. Start from the shipped one,
   `~/.klayout/alda_placer/engine/<tag>/WorkDir/pdk/sky130/convert.json`; its `_comment` keys say
   what each part is. Paths use `$PDK_ROOT` and `$PDK` (the PDK's folder).
3. Back in the placer window the PDK shows *rules not prepared yet*: **Prepare rules**. The first
   step (convert) reports every PCell, layer or model the dictionary names but the PDK lacks; the
   log has the details (**Log…**). Fix the dictionary, delete `characterize.json` and prepare again.

A dictionary in your folder wins over the engine's own of the same name.

## Limits

- PDKs: see *Supported PDKs*; another PDK needs its dictionary (*Adding a PDK*). gpdk090 is a
  demo without PCells or GDS.
- Linux is the main platform, macOS second. Windows x64 is checked in CI without the KLayout
  dialog; Windows on ARM is not supported (no `klayout` wheel).
- No routing; the result is a placement with airwires.
- One engine run at a time per dialog; a run cannot be resumed after Cancel.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Setup: "No Python 3.12–3.13 found" | install one (Homebrew `python@3.13`, python.org, Windows `py` installer, `apt install python3.12 python3.12-venv`) and restart KLayout, or **Choose another Python…** |
| Setup fails at the environment step on Debian/Ubuntu | `ensurepip` missing: `sudo apt install python3.1x-venv` |
| Setup fails at the download | no internet or a proxy: the wizard's log shows the URL; a local engine folder (an `ALDA_placementOptimizer` checkout) also works |
| Netlist read: "no single PDK knows all models" | the netlist's PDK has no rules yet: choose it in step 2 → Prepare rules. If it shows *not supported yet*, it needs a dictionary first (*Adding a PDK*) |
| Device sizes missing or "undefined parameter" | the netlist's parameter file was not found: the log's *Parameters:* lines say where it was looked for; add it under Options → Parameter files |
| Another PDK's files are used (paths into sky130A) | `$PDK` of the shell; the plugin sets it per engine run from the chosen PDK (0.5.0 and later) |
| Convert: "no SPICE model .subckt found" | the PDK root lacks the SPICE libraries (`libs.ref/…/spice`, `libs.tech/ngspice`): install the full PDK |
| "PCell library … not loaded" or no GDS | wrong PDK root: it must hold `<pdk>/libs.tech/klayout` |
| Run ends with "rejected by the engine (exit 2)" | an extra job key the engine does not know: see the log line and `docs/engine_contract.md` of the engine |
| Anything else | each engine call has a folder in `~/.klayout/alda_placer/runs/` with `job.json` and `run.jsonl` (all events); an internal error of the dialog shows its traceback in a message box |

## Repository layout

| Path | What |
|---|---|
| `grain.xml` | Salt package description (name, version, download URL, icon) |
| `pymacros/alda_placer_autorun.lym` | runs at KLayout start: adds `python/` to the import path, installs the menu entry |
| `engine.lock` | engine release the plugin runs: ALDA repo, tag, sha256 of its tarball, paths extracted, sha256 of the prebuilt `alda_native` wheels |
| `tools/pin_engine.py` | writes a new engine tag and its hashes into `engine.lock` |
| `tools/make_icon.py` | draws the icon (netlist page → placed devices) into `python/alda_placer/icon.png` and `grain.xml`'s `<icon>`; `python3 tools/make_icon.py [style]`, needs Pillow |
| `tools/ui_check.py` | click-through test of the placer and engine windows inside KLayout, with a scripted fake engine (`klayout -nc -rx -r tools/ui_check.py`; exit 0 = all passed; touches none of your settings) |
| `docs/ui_flow.gv` | Graphviz map of every button and pop-up: what it runs and which window it opens |
| `python/alda_placer/` | KLayout-side code (menu, placer window and its steps, engine setup, runner, PDK folders); kept compatible with Python 3.9 |

## Development

Link the working copy into KLayout's package folder instead of cloning it:

```bash
ln -s "$PWD" ~/.klayout/salt/alda_placer
```

## Release

1. Bump `<version>` and the tag in `<url>` of `grain.xml` and `__version__` in
   `python/alda_placer/__init__.py`. A new engine tag: wait until its CI has attached the
   `alda_native` wheels and `SHA256SUMS` to the GitHub release, then `python3 tools/pin_engine.py
   <tag>` (tag, tarball sha256, wheel sha256s into `engine.lock`) and check the lock's `include`
   list against the tag's tree.
2. Merge `dev/wmi` into `main`, `git tag -a v<version>`, push `main` and the tag.
3. Salt Mine: register the package at klayout.de (the `grain.xml` URL points at the tag).

## Branches

- `main` — latest stable release (tagged `v<version>`; the Salt URL points at the tag).
- `dev/wmi` — development.

## Licence

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
