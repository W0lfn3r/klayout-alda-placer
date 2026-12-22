"""The engine's option list (`main.py --describe-options`, schema 1) for the Settings window:
cached in options.json while the engine's main.py is the same file (path and mtime), which
options the window offers, and checking a saved value against its option. No pya here."""
from __future__ import annotations

import json
import os
from typing import List, Optional

from alda_placer import engine

CACHE = os.path.join(engine.HOME, "options.json")
SCHEMA = 1
# Job keys the plugin sets itself or that have their own widget: not offered as option lines.
HIDDEN = frozenset(("netlist", "top", "params", "pdk", "gds", "output_dir", "stop_after", "seed", "run_mode",
                    "topology", "optimizer", "weights", "solver_preset", "top_runs"))
_INT_RANGE = (-2 ** 31, 2 ** 31 - 1)


def command(engine_dir: str) -> List[str]:
    return [engine.venv_python(), engine.main_script(engine_dir), "--describe-options"]


def _stamp(engine_dir: str) -> dict:
    main = engine.main_script(engine_dir)
    return {"main_py": main, "mtime": os.path.getmtime(main) if os.path.isfile(main) else None}


def cached(engine_dir: str) -> Optional[dict]:
    """The cached list if it was made by this engine's main.py as it is now, else None."""
    try:
        with open(CACHE, encoding="utf-8") as f:
            data = json.load(f)
        if {k: data.get(k) for k in ("main_py", "mtime")} == _stamp(engine_dir):
            return _checked(data["list"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def parse(lines: List[str]) -> dict:
    """The list from the output of command() (its stderr lines are mixed in); ValueError if
    there is none or it is not schema 1."""
    found = [line for line in lines if line.startswith('{"schema"')]
    if not found:
        raise ValueError("no option list in the engine's output")
    return _checked(json.loads(found[-1]))


def _checked(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("options"), list):
        raise ValueError("not an option list of schema %d" % SCHEMA)
    return data


def save(engine_dir: str, data: dict) -> None:
    engine.save_json(CACHE, dict(_stamp(engine_dir), list=data))


def offered(data: dict) -> List[dict]:
    """The options the Settings window offers, in the engine's order."""
    return [o for o in data["options"] if o["key"] not in HIDDEN]


def valid(option: dict, value) -> bool:
    """Whether a saved value fits its option (kind, choices); a bad one starts at the default."""
    kind = option["kind"]
    if option.get("choices"):
        return value in option["choices"]
    if kind == "bool":
        return isinstance(value, bool)
    if kind == "int":
        return isinstance(value, int) and not isinstance(value, bool) and _INT_RANGE[0] <= value <= _INT_RANGE[1]
    if kind == "float":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if kind == "json":
        return isinstance(value, dict)
    return isinstance(value, str)
