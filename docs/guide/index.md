# ALDA Placer user guide

The placer takes a SPICE netlist and places its devices: each device is drawn by the PDK's own
PCells, and the devices are packed into blocks and the blocks into the top cell, with the spacing
the PDK's rules need. The result opens as a layout in KLayout.

What it does not do:
- **No routing between blocks.** The nets are shown as airwires.
- **No sign-off.** The spacing comes from a simplified set of the PDK's rules. Run the PDK's full
  DRC and LVS on the result yourself ([The placed layout](layout.md)).

## Reading order

New here? The README's [Quick start](../../README.md#quick-start) places a netlist in three steps
(**Try demo netlist →** places a demo netlist without a file). Then read the pages in this order:

| Page | What it covers |
|---|---|
| [Setup](setup.md) | install, the engine window, OS notes, update and uninstall |
| [The placer window](steps.md) | **1 Netlist & PDK**, **2 Placement**, and **Place** |
| [Advanced…](advanced.md) | **Setup & Hierarchy** (Global, TOP, subcircuits), **Runs**, **Show JSON ▸**, Export / Import |
| [The placed layout](layout.md) | cells, instance properties, airwires, several runs, what to check |
| [Troubleshooting](troubleshooting.md) | common errors, the run folders, how to report a bug |
| [Adding a PDK](adding-pdk.md) | where a new PDK goes |

The **Help** buttons in the plugin open the guide page of their window.
