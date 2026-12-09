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
Then **Run** starts the job shown (default: a random gpdk090 netlist), **Cancel** stops it;
each run gets a folder in `~/.klayout/alda_placer/runs/`.

## Repository layout

| Path | What |
|---|---|
| `grain.xml` | Salt package description (name, version, download URL) |
| `pymacros/alda_placer_autorun.lym` | runs at KLayout start: adds `python/` to the import path, installs the menu entry |
| `engine.lock` | engine release the plugin runs: ALDA repo, tag, sha256 of its tarball, paths extracted |
| `python/alda_placer/` | KLayout-side code (menu, dialog, engine setup, runner); kept compatible with Python 3.9 |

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
