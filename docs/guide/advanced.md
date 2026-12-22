# Advanced…

**2 Placement → Advanced…** opens one window with two tabs — **Setup & Hierarchy** and
**Runs (N)** — and a toggleable **Show JSON ▸** side pane. **Apply** keeps changes; **Cancel**
(or closing the window) restores the previous settings.

A value set in more than one place follows this order: a run's own value beats the subcircuit's
fixed override (`placer_map`), which beats **Global**, which beats the engine's default.

## Setup & Hierarchy

The tree on the left lists **Global**, **TOP**, and every subcircuit below the top of the read
netlist:

![Setup & Hierarchy with inline range editor and Show JSON pane](img/advanced_setup.png)

- **Global**: algorithm (pairs topology and optimizer), seed, cost weights, searchable in-place
  **Engine options** (with a **↺** reset button on modified options), and **Other keys (JSON)**
  folded at the bottom.
- **TOP**: click the sweep icon on any parameter to vary it across runs. The inline editor takes a
  **List (raw values)** (e.g. `2, 4, 8`), a **Range (Start / Step / Stop)** with live value
  preview, or checkboxes for choice parameters. **Apply** sets the values; **Clear** removes them.
- **Subcircuits** (e.g. `comp_core`): lists only the parameters valid for subcircuits. A single
  value sets a fixed override (`placer_map`, applied to every run); the sweep icon varies that
  subcircuit across runs (`top_runs`).

## Runs

Shows the runs expanded from your Setup sweeps plus any custom runs:

![Runs tab with Paired (1-to-1) runs and live job.json](img/advanced_runs.png)

- **Combine sweeps**:
  - **All combinations**: Cartesian product across all swept parameters.
  - **Paired (1-to-1)**: zips sweeps by index (e.g. `area = 2, 4, 8` paired with `wl = 4, 2, 1`
    gives 3 runs: `(2, 4)`, `(4, 2)`, `(8, 1)`).
  - **One at a time**: varies one swept parameter per run.
- **Include Nominal**: toggles the baseline global run.
- **+ Add run** and **+ Add column**: build custom hand-picked runs directly in the table (labeled
  `(custom)`). Empty cells show their inherited value in muted italics (tooltip shows where from).
- Uncheck **On** to skip a run without deleting it; **Remove selected** or **Delete** clears cells
  or removes rows; **Clear all** removes all sweeps and custom runs.
- Duplicate runs (same effective values after resolving Global and subcircuit defaults) are merged
  by the engine and placed once.

A subcircuit missing from the last read netlist is marked ⚠; **Place** stays off with a top banner
until those values are cleared or the right netlist is read.

## Show JSON, Import, Export

- **Show JSON ▸**: opens the live `job.json` preview in a side pane (with **Copy**).
- **Export…**: saves the job as a JSON file (`main.py --job` runs it directly).
- **Import…**: loads placement settings, engine options, runs and per-subcircuit values from a job
  file; keeps your current netlist, PDK, top subckt and parameters.
