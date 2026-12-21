# Adding a PDK

The engine finds a PDK by its folder `WorkDir/pdk/<pdk>/`; the PDK list and *(detect from the
netlist)* then pick it up by themselves. What the folder holds, the format of each file and
examples are in the engine's
[Adding a PDK](https://github.com/W0lfn3r/ALDA_placementOptimizer/blob/master/docs/adding_a_pdk.md).

A downloaded engine is replaced on every update, so put your PDK into a local engine checkout:
**Engine… → Options → Use a local engine folder**, then add the folder to its `WorkDir/pdk/`.
