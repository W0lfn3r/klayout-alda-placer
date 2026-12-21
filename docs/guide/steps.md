# The placer window

Tools → ALDA Placer… (or the toolbar button) opens one modeless window: two numbered steps
(**1 Netlist & PDK** and **2 Placement**), an inline warning banner when the engine is missing or
subcircuits are stale, a status area, and **Place**. You can pan and zoom the placed layout in
KLayout without closing the placer window.

- **Cancel** appears in the status area while something runs.
- **Log…** opens the log of the last run (monospace). Its **Open log file**, **Open folder** and
  **Copy path** buttons lead to the run's folder.
- **Engine…** opens the engine window ([Setup](setup.md#the-engine)).
- **Help** opens this guide page in the browser.

## 1 Netlist

The SPICE netlist; when empty, a **Try demo netlist →** link offers a one-click random sky130A demo.

- Choosing a file reads it at once (the engine runs up to device generation). The summary line
  shows devices → blocks, the top subckt, dropped devices and netlist dummies; its tooltip lists
  the PDK, models and subckts.
- **N devices ▸** opens the filterable Devices table (sorted ascending by Block), with groups,
  netlist dummies and dropped devices below.
- **Options ▸**: the top subckt (empty = the last `.subckt`; the list fills after a read), extra
  parameter files, and **Layer colours…**.
- Click the reload icon next to **Browse…** after editing the file.

**Parameter files are found by themselves.** Device sizes written as parameters (`W={pw}`) need
their values:

- Every read follows the netlist's `.include` / `.inc` / `.lib <file>` lines, also inside included
  files.
- A path that does not exist here (e.g. `~/Thesis/parameters/x.cir` from another machine) is
  looked up by its file name in the netlist's folder and two levels below.
- When parameters are still undefined, the SPICE files there that define them with `.param` are
  taken too.
- SPICE parameter files (`.param` / `.params`, `+` continuations, `;` comments, `0.8u`,
  expressions) are converted to the engine's JSON in `~/.klayout/alda_placer/params/`.
- Files under **Options** (JSON or SPICE) come last and win.

The log lists every file used and every parameter defined nowhere; the summary line names the
files.

A device the PDK's PCells cannot draw (e.g. sky130 20 V MOS, VPP caps, BJTs) stops the netlist
read with the reason; the option `drop_unknown` in **Advanced…** places the rest without it.

## 2 PDK

*(detect from the netlist)* or one of the engine's PDKs (sky130A, gf180mcuD). Detect picks the PDK
that knows every device model of the netlist; when none does, the netlist's summary line shows the
engine's message with each unknown model. Choosing a PDK reads the netlist again with it.

**Layer colours…** sets your own `.lyp` for the PDK. The GDS opens with the first of these that
exists:

1. your `.lyp` for this PDK (**Layer colours…** → *Reset* goes back to the next ones);
2. the KLayout technology of the PDK (Tools → Manage Technologies), matched by name: `sky130A`,
   or a technology whose name the PDK starts with (`gf180mcu` for gf180mcuD);
3. the engine's copy of the PDK's own `.lyp`;
4. else KLayout's default colours.

The status line says which one applies.

## 3 Placement

| Quality | ILP time limit per sub-model | Optimality gap | Warmup runs |
|---|---|---|---|
| Fast | 2 s | 5 % | 4 |
| Balanced | 5 s | 3 % | 8 |
| Precise | 30 s | 1 % | 8 |

A sub-model is one placement problem: the top subckt, and every subckt below it in three shapes
(tall, square, wide). The step shows the expected run time as an upper bound (sub-models × (time
limit + warmup time) + ~5 s, times the number of runs); most sub-models finish well before their
limit.

- **Write a GDS and open it**: on by default.
- **Advanced…**: algorithm, seed, cost weights, the engine's options, several runs, values per
  subckt ([Advanced…](advanced.md)).

## Place

**Place** runs the job. Afterwards, above the status line: the area, the wirelength (HPWL:
half-perimeter wirelength of all nets), the width / height ratio and the cost. Exhaustive runs
show every run's cost; hierarchical runs show per round the best shape and the time; every ILP
solve shows its start and final objective. The GDS opens in a new view with the layer colours of
step 2. Several runs: [The placed layout](layout.md#several-runs).

Each engine call gets a folder in `~/.klayout/alda_placer/runs/`; the inputs are kept in
`~/.klayout/alda_placer/settings.json`.
