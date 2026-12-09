# ALDA Placer for KLayout

Analog device placement inside KLayout: SPICE netlist + PDK in, a DRC-clean placement out,
opened as a layout you can adjust and ship. Every instance carries its name, model, sizes and
terminal nets.

> **Status: skeleton (0.1.0).** The package installs and adds **Tools → ALDA Placer…**; the
> dialog shows the planned tabs and checks the engine Python. Placement is not wired yet.

## Install

Requirements: KLayout ≥ 0.28 (with Qt bindings, the default builds; its Python ≥ 3.9) and,
for the placement engine, a Python 3.11–3.13 on `PATH` (KLayout's own Python may be older; the
package finds the newer one by itself).

**Salt package manager** (once the package is registered):
Tools → Manage Packages → Install New Packages → *alda_placer* → Apply.

**From GitHub** (works now): clone into KLayout's package folder and restart KLayout.

```bash
git clone https://github.com/W0lfn3r/klayout-alda-placer ~/.klayout/salt/alda_placer
```

Nothing else to configure: the package adds its own Python folder at start-up.

## Use

Tools → ALDA Placer… (or the toolbar button).

**Run** tab → **Set up engine…** once: creates `~/.klayout/alda_placer/venv` from the Python
found on `PATH`, downloads the engine release pinned in `engine.lock` into
`~/.klayout/alda_placer/engine/<tag>/` (sha256 checked; or uses a local `ALDA_placementOptimizer`
checkout, for development), installs its packages, and optionally builds
the native kernel (Rust from `PATH`, or a temporary one in `~/.klayout/alda_placer/rust/`).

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

## Repository layout

| Path | What |
|---|---|
| `grain.xml` | Salt package description (name, version, download URL) |
| `pymacros/alda_placer_autorun.lym` | runs at KLayout start: adds `python/` to the import path, installs the menu entry |
| `engine.lock` | engine release the plugin runs: ALDA repo, tag, sha256 of its tarball, paths extracted |
| `python/alda_placer/` | KLayout-side code (menu, dialog and tabs, engine setup, runner, PDK folders); kept compatible with Python 3.9 |

## Development

Link the working copy into KLayout's package folder instead of cloning it:

```bash
ln -s "$PWD" ~/.klayout/salt/alda_placer
```

## Release

1. Bump `<version>` and the tag in `<url>` of `grain.xml`. A new engine tag: set `tag` and
   `sha256` in `engine.lock` (`curl -sL <codeload URL> | shasum -a 256`) and check its
   `include` list against the tag's tree.
2. `git tag v<version> && git push --tags`.

## Branches

- `main` — latest stable release (tagged `v<version>`; the Salt URL points at the tag).
- `dev/wmi` — development.

## Licence

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
