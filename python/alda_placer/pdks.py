"""Where a PDK's files are: the user's folder (engine.PDKS/<pdk>) first, then the engine's WorkDir/pdk.

<pdk>/convert.json = recipe (shipped with the engine), characterize.json = pdk_convert's output,
pdk.json = the measured rules (characterize_pdk). Extraction always works in the user's folder.
"""
from __future__ import annotations

import os
from typing import List, Optional

from alda_placer import engine

GPDK090 = "gpdk090"          # the engine's built-in demo PDK: no rule files
_FILES = ("convert.json", "characterize.json", "pdk.json")


def _roots(engine_dir: str) -> List[str]:
    return [engine.PDKS] + ([os.path.join(engine_dir, "WorkDir", "pdk")] if engine_dir else [])


def names(engine_dir: str) -> List[str]:
    """Every PDK with a recipe, a spec or rules in one of the folders, and gpdk090."""
    found = set()
    for root in _roots(engine_dir):
        if os.path.isdir(root):
            found |= {n for n in os.listdir(root)
                      if any(os.path.isfile(os.path.join(root, n, f)) for f in _FILES)}
    return sorted(found) + [GPDK090]


def user_dir(name: str) -> str:
    return os.path.join(engine.PDKS, name)


def find(name: str, engine_dir: str, filename: str) -> Optional[str]:
    """First <root>/<name>/<filename> of the search path, None if there is none."""
    for root in _roots(engine_dir):
        path = os.path.join(root, name, filename)
        if os.path.isfile(path):
            return path
    return None
