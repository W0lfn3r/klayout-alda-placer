# ALDA Placer for KLayout

Analog device placement inside KLayout: SPICE netlist + PDK in, a DRC-clean placement out,
opened as a layout you can adjust and ship. Every instance carries its name, model, sizes and
terminal nets.

> **Status: 0.3.1** (0.3.0 dialog layout and Close fixed). Prebuilt native kernels: setup needs no Rust or compiler on Linux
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

1. Tools → ALDA Placer… → **Run** tab → **Set up engine…** → Next through the four pages
   (a few minutes: environment, engine download, packages; skip the native step if unsure).
2. **Netlist** tab: choose the SPICE file → **Read netlist**.
3. **PDK** tab: PDK root (the folder holding `sky130A/`) → **Convert recipe** → **Check** →
   **Extract rules** (netlist only: a few minutes; once per PDK and new models).
4. **Placement** tab: keep ILP / Balanced → **Run** tab → **Run**. The placed layout opens in a
   new view.

## Use

Tools → ALDA Placer… (or the toolbar button).

**Run** tab → **Set up engine…** once: creates `~/.klayout/alda_placer/venv` from the Python
found on `PATH`, downloads the engine release pinned in `engine.lock` into
`~/.klayout/alda_placer/engine/<tag>/` (sha256 checked; or uses a local `ALDA_placementOptimizer`
checkout, for development), installs its packages, and optionally the native kernel: the
prebuilt wheel of the pinned release (sha256 checked), else a build with Rust from `PATH` or a
temporary one in `~/.klayout/alda_placer/rust/`.

**Netlist** tab: SPICE netlist, top subckt (the list fills after a read; empty = the last
`.subckt`), parameter JSON files. **Read netlist** runs the engine up to device generation and
reports the PDK, top, devices → blocks, netlist dummies and models; **Devices** then lists the
blocks (sortable), their groups, the netlist dummies and dropped devices.

**PDK** tab: the PDK (or auto from the netlist's models) and the PDK root (`$PDK_ROOT`, the
installed PDK: PCells, DRC decks, SPICE libraries). Its files live in
`~/.klayout/alda_placer/pdk/<pdk>/`: **Convert recipe** turns the recipe shipped with the engine
(`convert.json`) into `characterize.json`; **Check** says what an extraction would measure and
about how long (netlist only vs all models); **Extract rules** measures them into `pdk.json`
(netlist only: appended, a few minutes; all models: ~20 min). gpdk090 is built in and needs none.

**Placement** tab: algorithm (default ILP with warmups; B*-tree or sequence pair with
simulated annealing, particle swarm, or exhaustive = all four, best wins), preset Fast /
Balanced / Precise (ILP time limit per sub-model 2 / 5 / 30 s, gap 5 / 3 / 1 %, 4 / 8 / 8
warmup runs), seed, cost weights; Advanced: warmup strategy and runs, ILP solver, symmetry mode,
native kernels, drop unknown devices. It shows the expected run time as an upper bound:
sub-models × (time limit + warmup time) + ~5 s, where every subckt below the top is placed in
three shapes (tall, square, wide); most sub-models finish well before their limit. **Write a GDS and open it** needs a PDK with PCells (not
gpdk090) and the PDK root.

**Run** tab: **Run** starts the job from the tabs (a random gpdk090 netlist when no netlist is
set); a box for extra job keys overrides them (e.g. `{"num_blocks": 20}`). **Cancel** stops it.
Afterwards: area, HPWL, W/H and cost of the placement (exhaustive: the best run and every run's
cost; hierarchical: per round the best of its shapes and the time), per ILP solve its start
(best warmup) and final objective, status and time; the GDS opens
in a new view with the PDK's layer colours. Each engine call gets a folder in `~/.klayout/alda_placer/runs/`; the inputs are kept in
`~/.klayout/alda_placer/settings.json`.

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

## Limits

- PDKs: **sky130** has a recipe in the engine; another PDK needs its own `convert.json`
  (see the engine's `WorkDir/pdk/<pdk>/`). gpdk090 is a demo without PCells or GDS.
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
| Netlist read: "no single PDK knows all models" | the PDK's rules are not extracted yet: PDK tab → Convert recipe → Extract rules |
| Convert: "no SPICE model .subckt found" | the PDK root lacks the SPICE libraries (`libs.ref/…/spice`, `libs.tech/ngspice`): install the full PDK |
| "PCell library … not loaded" or no GDS | wrong PDK root: it must hold `<pdk>/libs.tech/klayout` |
| Run ends with "rejected by the engine (exit 2)" | an extra job key the engine does not know: see the log line and `docs/engine_contract.md` of the engine |
| Anything else | each engine call has a folder in `~/.klayout/alda_placer/runs/` with `job.json` and `run.jsonl` (all events); an internal error of the dialog shows its traceback in a message box |

## Repository layout

| Path | What |
|---|---|
| `grain.xml` | Salt package description (name, version, download URL) |
| `pymacros/alda_placer_autorun.lym` | runs at KLayout start: adds `python/` to the import path, installs the menu entry |
| `engine.lock` | engine release the plugin runs: ALDA repo, tag, sha256 of its tarball, paths extracted, sha256 of the prebuilt `alda_native` wheels |
| `tools/pin_engine.py` | writes a new engine tag and its hashes into `engine.lock` |
| `python/alda_placer/` | KLayout-side code (menu, dialog and tabs, engine setup, runner, PDK folders); kept compatible with Python 3.9 |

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
