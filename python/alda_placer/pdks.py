"""The PDKs the engine can place: every folder WorkDir/pdk/<name>/ of the engine that holds a
devices_<name>.json (the engine's own rule, lib/backend_pce.pdk_names). The engine ships them with
their pCells, so nothing is installed or prepared per PDK."""
from __future__ import annotations

import os
from typing import List


def names(engine_dir: str) -> List[str]:
    root = os.path.join(engine_dir, "WorkDir", "pdk") if engine_dir else ""
    if not os.path.isdir(root):
        return []
    return sorted(n for n in os.listdir(root) if os.path.isfile(os.path.join(root, n, "devices_%s.json" % n)))
