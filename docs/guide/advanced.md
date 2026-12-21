# Advanced…

**2 Placement → Advanced…** opens the advanced settings window with two tabs: **Setup & Hierarchy**
and **Runs (N)**, plus a toggleable **Job JSON ▸** side drawer on the right. **Apply** commits
changes; **Cancel** (or closing the window) restores the previous settings.

A value set in multiple places follows this precedence: a run's own value beats the subcircuit's
fixed override (`placer_map`), which beats **Global**, which beats the engine's default.

## Setup & Hierarchy

The left tree lists **Global**, **TOP**, and every subcircuit below the top of the read netlist:

- **Global**: algorithm (pairs topology and optimizer safely), seed, cost weights, searchable
  in-place **Engine options** (with a **↺** reset button on any modified option), and **Other keys
  (JSON)** folded at the bottom.
- **TOP**: click the sweep icon on any parameter to vary it across multiple runs. The inline sweep
  editor supports **List (raw values)** (e.g. `2, 4, 8`), **Range (Start / Step / Stop)** with live
  value preview, or checkboxes for choice parameters.
- **Subcircuits** (e.g. `comp_core`): shows only the parameters valid for subcircuits. Entering a
  single value sets a fixed override (`placer_map`, applied to every run); clicking the sweep icon
  varies that subcircuit across runs (`top_runs`).

## Runs

Displays the expanded run matrix from your Setup sweeps plus any hand-picked custom runs:

- **Combine sweeps**:
  - **All combinations**: Cartesian product across all swept parameters.
  - **Paired (1-to-1)**: zips sweeps by index (e.g. `area = 2, 4, 8` paired with `wl = 4, 2, 1`
    produces 3 runs: `(2,4)`, `(4,2)`, `(8,1)`).
  - **One at a time**: varies one swept parameter per run.
- **Include Nominal**: toggles the baseline global run.
- **+ Add run** and **+ Add column**: build custom hand-picked runs directly in the table. Empty
  cells show their inherited value in muted italics (hover for source). Uncheck **On** to skip a
  run without deleting it; **Delete** clears cells or removes selected rows.

A subcircuit missing from the last read netlist is marked ⚠; **Place** stays disabled with an
inline banner until cleared or the matching netlist is read.

## Job JSON, Import, Export

- **Job JSON ▸** (top right): opens the live `job.json` preview in a side splitter pane with **Copy**.
- **Export…** saves the job as a JSON file (`main.py --job` runs it directly).
- **Import…** loads placement settings, engine options, runs and per-subcircuit values from a job
  file without overwriting your netlist, PDK, top subckt or parameters.
