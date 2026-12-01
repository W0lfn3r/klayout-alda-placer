# ALDA Placer for KLayout

Analog device placement inside KLayout: SPICE netlist + PDK in, a DRC-clean placement out,
opened as a layout you can adjust and ship. Every instance carries its name, model, sizes and
terminal nets.

> **Status: skeleton (0.1.0).** The package installs and adds **Tools → ALDA Placer…**; the
> dialog shows the planned tabs and checks the engine Python. Placement is not wired yet.

## Install

Requirements: KLayout ≥ 0.28 (with Qt bindings, the default builds) and, for the placement
engine, a `python3` ≥ 3.10 on `PATH` (KLayout's own Python may be older; the package finds
the newer one by itself).

**Salt package manager** (once the package is registered):
Tools → Manage Packages → Install New Packages → *alda_placer* → Apply.

**From GitHub** (works now): clone into KLayout's package folder and restart KLayout.

```bash
git clone https://github.com/W0lfn3r/klayout-alda-placer ~/.klayout/salt/alda_placer
```

Nothing else to configure: the package adds its own Python folder at start-up.

## Use

Tools → ALDA Placer… (or the toolbar button).

## Repository layout

| Path | What |
|---|---|
| `grain.xml` | Salt package description (name, version, download URL) |
| `pymacros/alda_placer_autorun.lym` | runs at KLayout start: adds `python/` to the import path, installs the menu entry |
| `python/alda_placer/` | KLayout-side code (menu, dialog, engine discovery); kept compatible with Python 3.8 |

## Development

Link the working copy into KLayout's package folder instead of cloning it:

```bash
ln -s "$PWD" ~/.klayout/salt/alda_placer
```

## Release

1. Bump `<version>` and the tag in `<url>` of `grain.xml`.
2. `git tag v<version> && git push --tags`.

## Branches

- `main` — latest stable release (tagged `v<version>`; the Salt URL points at the tag).
- `dev/wmi` — development.

## Licence

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
