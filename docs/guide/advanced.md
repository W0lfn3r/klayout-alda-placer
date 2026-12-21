# Advanced…

**3 Placement → Advanced…** opens one window with three levels on the left: **Global**, **Runs**
and **Subckts (all runs)**. In the middle, the engine's options of the level, listed by the engine
itself with their help. On the right, what the level sets. **OK** keeps the changes.

A value set in more places: a run's own value wins over **Subckts (all runs)**, which wins over
**Global**, which wins over the engine's default.

## Global

The options of the whole job:

- algorithm: ILP with warmups (default); B*-tree or sequence pair with simulated annealing;
  particle swarm; or exhaustive (all four, the best wins);
- seed and cost weights;
- the engine's options: type in the filter (Ctrl+F), pick one with Up/Down, Enter adds it at its
  default; set the value, Esc goes back to the filter. **×** removes an option again (the engine's
  default applies). Examples: warmup strategy and runs, ILP solver, symmetry mode, native
  kernels, `drop_unknown`, `num_blocks` (devices of the demo netlist);
- **Other keys (JSON)**: job keys the list does not have, applied last.

## Runs

Places the same netlist several times in one go, each run with its own values.

- **The sweep bar**: pick a key (or press Enter on one in the list), type values (`0.5, 1, 2`) or a
  range (`0.5:0.5:2`, start:step:stop, end included), press Enter or **Add**. **All
  combinations** gives every run so far once per value; **One at a time** adds one run per
  value. Choose TOP or a subckt first to change only that subckt.
- **The table**: **Nominal (global)** is the run with no own values. An empty cell is inherited:
  its tooltip shows the value and where it comes from. Type into a cell to set it; **Delete**
  clears the selected cells, or removes the selected rows (as **Remove selected**). **Add run**
  adds an empty run. The checkbox in the first column turns a run off without deleting it.
- The count of runs, and of views they open, is under the table.

A subckt the netlist read last does not have is marked ⚠; **Place** stays off until its values
are cleared or the right netlist is read.

## Subckts (all runs)

Sets topology, optimizer, area, wirelength and aspect-ratio values per subckt, for every run. A
run's own value for that subckt wins. A `placer_map` key in **Other keys (JSON)** replaces these
values; the page says so.

## Job, Export, Import

Under all levels:

- **Job sent to the engine**: the whole job as **Place** sends it.
- **Export setup…** saves that job as a JSON file.
- **Import setup…** loads the settings, runs and subckt values of a job file; not its netlist,
  PDK, top or parameters. A file with a wrong value changes nothing; keys it skips are listed.
