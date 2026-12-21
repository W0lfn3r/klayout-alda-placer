# Setup

## Requirements

- **KLayout ≥ 0.28.13** with Qt bindings (the default builds). Its own Python ≥ 3.9 runs the dialog.
- **Python 3.12–3.13** for the placement engine (KLayout's own Python may be older). Found on
  `PATH` and in the usual folders (Homebrew, python.org, pyenv, `~/.local/bin`), or chosen in the
  engine window. Debian/Ubuntu: also `python3.1x-venv`.
- **Internet** once, at engine setup: ~2 MB engine, then ~600 MB of packages; about a minute on a
  fast line.

No PDK to install: the engine brings its PDKs (README, [Supported PDKs](../../README.md#supported-pdks)).

## Install the plugin

**Salt package manager**: Tools → Manage Packages → Install New Packages → *alda_placer* →
Apply.

**From GitHub**: clone into KLayout's package folder and restart KLayout.

```bash
git clone https://github.com/W0lfn3r/klayout-alda-placer ~/.klayout/salt/alda_placer
```

On Windows the folder is `%USERPROFILE%\KLayout\salt\alda_placer`. Nothing else to configure: the
package adds its own Python folder at start-up.

## The engine

The engine window opens by itself when the engine is missing or outdated; **Engine…** in the
placer window reopens it. **Install**:

- creates a Python environment in `~/.klayout/alda_placer/venv` (kept on updates while the Python
  stays the same);
- downloads the engine release this plugin is pinned to, and checks its checksum;
- installs the engine's packages;
- installs the native kernel (faster placement): prebuilt for Linux x86_64/aarch64, Windows x64
  and macOS, no compiler needed. Elsewhere it is built with Rust; if that fails, the engine runs
  its Python kernels.

**Options**: **Use another Python…**; **Use a local engine folder** (a development checkout of the
engine); a temporary Rust in `~/.klayout/alda_placer/rust/` (removed afterwards) when no
prebuilt kernel fits.

The log of the engine setup is `~/.klayout/alda_placer/setup.log` (**Log…** in the engine window).

## OS notes

- **Windows**: the package folder is `%USERPROFILE%\KLayout\salt\alda_placer`. A Rust build needs
  Rust on `PATH` and the MSVC build tools. Windows on ARM is not supported (no `klayout` wheel).
- **Linux (Debian/Ubuntu)**: the Python environment needs `python3.1x-venv`
  (`sudo apt install python3.12-venv`).

## Update

Update the plugin the way you installed it: Salt (Tools → Manage Packages → Update Packages) or
`git pull` in the package folder. Each plugin version is pinned to one engine release. When an
update needs a newer engine, the engine window opens at the next start: **Install** downloads it.

Older engines stay in `~/.klayout/alda_placer/engine/<tag>/` and can be deleted. From 0.5.0:
`~/.klayout/alda_placer/pdk/` is no longer used and can be deleted too.

## Uninstall

1. Remove the plugin: Tools → Manage Packages → *alda_placer* → Uninstall, or delete the package
   folder of a git clone.
2. Delete `~/.klayout/alda_placer/` (Windows: `%USERPROFILE%\.klayout\alda_placer\`). It holds:

| Folder / file | What |
|---|---|
| `venv/` | the engine's Python environment and packages |
| `engine/` | the downloaded engine releases and native wheels |
| `runs/` | one folder per engine call (inputs, events, GDS) |
| `params/` | parameter files converted to JSON |
| `settings.json` | the placer window's inputs |
| `engine.json`, `options.json` | the engine state and its option list |
| `setup.log` | the log of the engine setup |
