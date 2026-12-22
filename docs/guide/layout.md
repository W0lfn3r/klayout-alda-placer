# The placed layout

Top cell `TOP`; one cell per block, the device PCells stay instances inside it. Instance
properties carry what the placer knew; GDS keeps the integer keys, OASIS also the names:

| Key | Name | Device instance (in a block cell) | Block instance (in `TOP`) |
|---|---|---|---|
| 1 | `name` | instance name from the netlist (`dummy` for dummies) | block name |
| 2 | `model` | model | — |
| 3 | `sizes` | sizes, JSON (W, L, nf, m) | — |
| 4 | `nets` | terminal → net, JSON | — |
| 5 | `symmetry` | symmetry group / partner | group symmetry |
| 6 | `variant` | — | variant (rows × cols, dummies) |

Pin labels carry the net names. Airwires (one path per net between pin centres, power nets left
out) are on the annotation layer. The layout's meta info holds the full placement JSON and the
netlist's path and hash.

## Several runs

With several runs ([Advanced… → Runs](advanced.md#runs)): the cost of each run, and one view per
run named by its values (for example `TOP.wl=10, comp_core.ar=0.2`). Runs that end up the same
are placed once; the result says so. More than 25 views: **Place** asks first. Exhaustive runs
open the best placement; **Open all placed runs (N)** opens the others.

## What to check

**DRC and LVS are yours to run.** The placer keeps the spacing between devices, guard rings and
blocks from a simplified set of the PDK's rules, and routes nothing between blocks. That is enough
to place, not to sign off: run the PDK's full DRC and LVS (your decks, your tool) on the result.
