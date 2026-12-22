# ALDA Placer for KLayout

Analog device placement inside KLayout: a SPICE netlist in, the placed devices out, opened as a
layout you can adjust. Every instance carries its name, model, sizes and terminal nets. The
spacing follows the PDK's rules; run your own DRC and LVS on the result
([The placed layout](docs/guide/layout.md)).

> **Status: 0.6.0.** Places sky130A and gf180mcuD netlists; tested on macOS and verified in CI on
> Linux, Windows and macOS ([Limits](#limits)).

## Install

Needs **KLayout ≥ 0.28.13**, **Python 3.12–3.13** for the engine (found by itself, or chosen) and
internet once for the engine setup (~600 MB). Details and OS notes:
[Setup](docs/guide/setup.md).

**Salt package manager**: Tools → Manage Packages → Install New Packages → *alda_placer* →
Apply.

**From GitHub**: clone into KLayout's package folder and restart KLayout.

```bash
git clone https://github.com/W0lfn3r/klayout-alda-placer ~/.klayout/salt/alda_placer
```

On Windows the folder is `%USERPROFILE%\KLayout\salt\alda_placer`.

## Quick start

1. **Tools → ALDA Placer…**. The first time, the engine window opens by itself: **Install** (a few
   minutes). It opens again only when a plugin update needs a newer engine.
2. **1 Netlist & PDK**: choose the SPICE file (or click **Try demo netlist →** when empty). The
   netlist is read at once and its PDK is detected automatically.
3. **2 Placement**: keep *Balanced* → **Place**. The placed layout opens in a new view; the placer
   window stays open (modeless) so you can inspect the layout without closing it.

## User guide

[docs/guide](docs/guide/index.md): [Setup](docs/guide/setup.md),
[The placer window](docs/guide/steps.md), [Advanced…](docs/guide/advanced.md) (several runs,
values per subckt), [The placed layout](docs/guide/layout.md),
[Troubleshooting](docs/guide/troubleshooting.md), [Adding a PDK](docs/guide/adding-pdk.md). The
**Help** buttons in the plugin open the guide page of their window.

## Supported PDKs

Both ship with the engine, with the PDK's own KLayout PCells: nothing to install or prepare.

| PDK | Devices |
|---|---|
| sky130A (SkyWater 130 nm) | 43: MOS (1.8 V incl. LVT / HVT, 3.3 V and 5 V native, 5 V / 10 V), poly / diffusion / well / metal resistors, MIM caps, varactors, diodes |
| gf180mcuD (GlobalFoundries 180 nm) | 53: MOS (3.3 V, 5 V, 6 V incl. native), MOS caps, MIM cap (metal 4–5), poly / diffusion / well / metal resistors, diodes, NPN / PNP, eFuse |

A device the PDK's PCells cannot draw (e.g. sky130 20 V MOS, VPP caps, BJTs) stops the netlist
read; [1 Netlist & PDK](docs/guide/steps.md#1-netlist--pdk) says how to place the rest.

## Limits

- PDKs: sky130A and gf180mcuD; another PDK needs its folder ([Adding a PDK](docs/guide/adding-pdk.md)).
- Tested platforms: 0.6.0 on macOS (Apple silicon) so far; 0.5.0 also on Linux (IIC-OSIC-TOOLS
  container). Windows x64: engine setup, a placement and Cancel pass in CI; the dialog itself is
  not yet tried there. Windows on ARM is not supported (no `klayout` wheel).
- No routing between blocks; the result is a placement with airwires.
- One engine run at a time per dialog; a run cannot be resumed after Cancel.

## Contributing

Repository layout, development setup, releases and branches: [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
