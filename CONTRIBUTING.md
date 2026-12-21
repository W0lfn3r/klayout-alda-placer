# Contributing to ALDA Placer for KLayout

For users: [README.md](README.md). This file is for working on the plugin itself.

## Repository layout

| Path | What |
|---|---|
| `grain.xml` | Salt package description (name, version, download URL, icon) |
| `pymacros/alda_placer_autorun.lym` | runs at KLayout start: adds `python/` to the import path, installs the menu entry |
| `engine.lock` | engine release the plugin runs: the [engine repo](https://github.com/W0lfn3r/ALDA_placementOptimizer), tag, sha256 of its tarball, paths extracted, sha256 of the prebuilt `alda_native` wheels |
| `tools/pin_engine.py` | writes a new engine tag and its hashes into `engine.lock` |
| `tools/make_icon.py` | draws the icon (netlist page → placed devices) into `python/alda_placer/icon.png` and `grain.xml`'s `<icon>`; `python3 tools/make_icon.py [style]`, needs Pillow |
| `tools/ui_check.py` | click-through test of the placer and engine windows inside KLayout, with a scripted fake engine (`cp tools/ui_check.lyc "${TMPDIR:-/tmp}/ui_check.lyc" && klayout -c "${TMPDIR:-/tmp}/ui_check.lyc" -rx -r tools/ui_check.py`; exit 0 = all passed; touches none of your settings) |
| `tools/ui_check.lyc` | KLayout config for `ui_check.py`: hides the start-up tip that would wait for a click; copied first, since KLayout rewrites it on exit |
| `docs/ui_flow.gv` | Graphviz map of every button and pop-up: what it runs and which window it opens |
| `python/alda_placer/` | KLayout-side code (menu, placer window and its steps, engine setup, runner, the engine's PDK list); kept compatible with Python 3.9 |

## Development

Link the working copy into KLayout's package folder instead of cloning it:

```bash
ln -s "$PWD" ~/.klayout/salt/alda_placer
```

To run a local engine checkout instead of the pinned release: **Engine… → Options → Use a local
engine folder**.

## Release

1. Bump `<version>` and the tag in `<url>` and `<doc-url>` of `grain.xml` and `__version__` in
   `python/alda_placer/__init__.py`. A new engine tag: wait until its CI has attached the
   `alda_native` wheels and `SHA256SUMS` to the GitHub release, then `python3 tools/pin_engine.py
   <tag>` (tag, tarball sha256, wheel sha256s into `engine.lock`) and check the lock's `include`
   list against the tag's tree.
2. Merge `dev/wmi` into `main`, `git tag -a v<version>`, push `main` and the tag. Then open
   `<doc-url>` and every page of `HELP` in `run_panel.py` on the tag: each must load.
3. Salt Mine: register the package at [klayout.de](https://www.klayout.de) (the `grain.xml` URL
   points at the tag).

## Branches

- `main` — latest stable release (tagged `v<version>`; the Salt URL points at the tag).
- `dev/wmi` — development.
