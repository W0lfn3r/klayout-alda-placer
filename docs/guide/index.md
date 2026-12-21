# ALDA Placer user guide

The placer takes a SPICE netlist and places its devices: each device is drawn by the PDK's own
PCells, and the devices are packed into blocks and the blocks into the top cell, with the spacing
the PDK's rules need. The result opens as a layout in KLayout.

What it does not do:
- **No routing between blocks.** The nets are shown as airwires.
- **No sign-off.** The spacing comes from a simplified set of the PDK's rules. Run the PDK's full
  DRC and LVS on the result yourself ([The placed layout](layout.md)).

## Reading order

New here? The README's [Quick start](../../README.md#quick-start) places a netlist in four steps
(an empty **1 Netlist** places a demo netlist). Then read the pages in this order:

| Page | What it covers |
|---|---|
| [Setup](setup.md) | install, the engine window, OS notes, update and uninstall |
| [The three steps](steps.md) | **1 Netlist**, **2 PDK**, **3 Placement**, and **Place** |
| [Advanced…](advanced.md) | the **Advanced…** window: **Global**, **Runs**, **Subckts (all runs)**, Export / Import |
| [The placed layout](layout.md) | cells, instance properties, airwires, several runs, what to check |
| [Troubleshooting](troubleshooting.md) | common errors, the run folders, how to report a bug |
| [Adding a PDK](adding-pdk.md) | where a new PDK goes |

The **?** buttons in the plugin open the page of the step or window they sit in.
