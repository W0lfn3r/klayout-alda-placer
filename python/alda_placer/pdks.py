"""Where a PDK's files are, and what state each PDK is in.

Files of a PDK <name> (the user's folder engine.PDKS/<name> first, then the engine's WorkDir/pdk):
convert.json = its dictionary (the recipe: how the PDK's PCells become netlist models; shipped with
the engine or written by the user), characterize.json = pdk_convert's output (every model the
dictionary covers), pdk.json = the measured rules (characterize_pdk; all models or only some
netlists' models). Extraction always works in the user's folder.

catalog() lists every PDK of the PDK root (a folder holding <pdk>/libs.tech/klayout) and every PDK
with a dictionary, one Entry each, with its state in words for the PDK list.
"""
from __future__ import annotations

import importlib.util
import json
import os
from typing import Dict, List, Optional, Tuple

from alda_placer import engine

GPDK090 = "gpdk090"          # the engine's built-in demo PDK: no rule files
_FILES = ("convert.json", "characterize.json", "pdk.json")

# Entry.state
READY, PARTIAL, NOT_PREPARED, NO_DICTIONARY, BUILTIN = (
    "ready", "partial", "not prepared", "no dictionary", "built-in")


def _roots(engine_dir: str) -> List[str]:
    return [engine.PDKS] + ([os.path.join(engine_dir, "WorkDir", "pdk")] if engine_dir else [])


def names(engine_dir: str) -> List[str]:
    """Every PDK with a dictionary, a spec or rules in one of the folders, and gpdk090."""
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


def root_names(pdk_root: str) -> List[str]:
    """The installed PDKs of a PDK root: its folders holding libs.tech/klayout."""
    if not pdk_root or not os.path.isdir(pdk_root):
        return []
    return sorted(n for n in os.listdir(pdk_root)
                  if os.path.isdir(os.path.join(pdk_root, n, "libs.tech", "klayout")))


# --- reading the files (cached by modification time) ---------------------------------------------

_CACHE: Dict[Tuple[str, str], Tuple[float, object]] = {}


def _cached(kind: str, path: str, read):
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    hit = _CACHE.get((kind, path))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        value = read(path)
    except Exception:               # a broken file: shown as missing, the engine says why
        value = None
    _CACHE[(kind, path)] = (mtime, value)
    return value


def _json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _pdk_tree(engine_dir: str):
    """The engine's pdk_tree module (standard library only): expands the compact rule files."""
    path = os.path.join(engine_dir, "WorkDir", "pdk", "pdk_tree.py") if engine_dir else ""
    if not os.path.isfile(path):
        return None

    def load(p):
        spec = importlib.util.spec_from_file_location("alda_engine_pdk_tree", p)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    return _cached("module", path, load)


def _device_count(path: Optional[str], engine_dir: str) -> int:
    """Number of models in a characterize.json / pdk.json (0 if none or unreadable)."""
    tree = _pdk_tree(engine_dir)
    if not path or tree is None:
        return 0

    def count(p):
        return len(tree.expand(_json(p)).get("devices") or {})
    return _cached("devices", path, count) or 0


def serves(name: str, engine_dir: str) -> str:
    """The PDK root folder a dictionary is for: its spec "pdk" (sky130 -> sky130A), else name."""
    for filename in ("convert.json", "characterize.json"):
        path = find(name, engine_dir, filename)
        data = _cached("json", path, _json) if path else None
        if isinstance(data, dict):
            pdk = (data.get("spec") or data).get("pdk")
            if isinstance(pdk, str) and pdk:
                return pdk
    return name


def has_dictionary(name: str, engine_dir: str) -> bool:
    return bool(find(name, engine_dir, "convert.json") or find(name, engine_dir, "characterize.json"))


def rule_counts(name: str, engine_dir: str) -> Tuple[int, int]:
    """(models with measured rules, models the dictionary covers; 0 = not known yet)."""
    measured = _device_count(find(name, engine_dir, "pdk.json"), engine_dir)
    total = _device_count(find(name, engine_dir, "characterize.json"), engine_dir)
    return measured, max(total, measured) if total else 0


class Entry:
    """One row of the PDK list. key = the name the engine knows it by (the dictionary's folder;
    the root folder when there is no dictionary)."""

    def __init__(self, key: str, root_name: str, state: str, installed: bool,
                 measured: int = 0, total: int = 0):
        self.key, self.root_name, self.state, self.installed = key, root_name, state, installed
        self.measured, self.total = measured, total

    def words(self) -> str:
        """The state in a few words (the PDK list)."""
        if self.state == BUILTIN:
            return "built-in demo, no GDS"
        if self.state == NO_DICTIONARY:
            return "not supported yet (no dictionary)"
        if self.state == READY:
            text = "ready (rules for all %d models)" % self.total
        elif self.state == PARTIAL:
            text = ("partly prepared (rules for %d of %d models)" % (self.measured, self.total)
                    if self.total else "partly prepared (rules for %d models)" % self.measured)
        else:
            text = "rules not prepared yet"
        return text if self.installed else text + ", not in this PDK root"

    def label(self) -> str:
        name = self.root_name if self.root_name == self.key else "%s (%s)" % (self.root_name, self.key)
        return "%s — %s" % (name, self.words())


def entry(name: str, engine_dir: str, pdk_root: str) -> Entry:
    """The state of one PDK (a dictionary's folder name or a root folder name)."""
    if name == GPDK090:
        return Entry(name, name, BUILTIN, True)
    installed = set(root_names(pdk_root))
    if not has_dictionary(name, engine_dir) and not find(name, engine_dir, "pdk.json"):
        return Entry(name, name, NO_DICTIONARY, name in installed)
    root_name = serves(name, engine_dir)
    measured, total = rule_counts(name, engine_dir)
    if measured and (not total or measured < total):
        state = PARTIAL
    elif measured:
        state = READY
    else:
        state = NOT_PREPARED
    return Entry(name, root_name, state, root_name in installed or name in installed, measured, total)


def catalog(engine_dir: str, pdk_root: str) -> List[Entry]:
    """Every PDK with a dictionary or rules, then every other PDK of the root, then gpdk090."""
    known = [entry(n, engine_dir, pdk_root) for n in names(engine_dir) if n != GPDK090]
    served = {e.root_name for e in known} | {e.key for e in known}
    rest = [Entry(n, n, NO_DICTIONARY, True) for n in root_names(pdk_root) if n not in served]
    return sorted(known + rest, key=lambda e: e.root_name.lower()) + [entry(GPDK090, engine_dir, pdk_root)]


def unsupported(engine_dir: str, pdk_root: str) -> List[str]:
    """Root PDKs without a dictionary."""
    return [e.root_name for e in catalog(engine_dir, pdk_root) if e.state == NO_DICTIONARY]
