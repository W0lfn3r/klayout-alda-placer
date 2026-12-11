"""Parameter files of a netlist: found by themselves, and SPICE ones turned into the engine's JSON.

The engine takes design parameters (W = {pw} …) only as flat JSON files of numbers ("params" of
the job); it does not follow .include. A netlist from xschem often keeps them elsewhere:

    .include ~/Thesis/parameters/vbgen_ota.cir      (a path of another machine)

find() follows the netlist's .include / .inc / .lib <file> lines (also inside included files), and
takes a path that does not exist here by its file name from the netlist's folder and the folders
below it. When the netlist still uses parameters nothing defines, the SPICE files of those folders
that define them with .param are taken too. to_json() writes the values of SPICE files as the
engine's JSON: .param / .params lines, "+" continuations, "*" and ";" comments, "a = b" with spaces,
numbers with SPICE suffixes (0.8u, 2meg), expressions over earlier values. Kept compatible with
Python 3.9 (KLayout's own Python).
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
from typing import Dict, List, Optional, Tuple

_SPICE_EXT = (".cir", ".sp", ".spice", ".param", ".params", ".inc", ".lib", ".net", ".cdl", ".txt")
_MAX_FILE = 2 * 1024 * 1024          # bigger files are model libraries, not parameter files
_MAX_DEPTH = 2                       # folders below the netlist's searched for a missing file
_SKIP_DIRS = {".git", "__pycache__", "runs", "simulations", "venv", ".venv"}

_INCLUDE = re.compile(r"^\s*\.(include|inc|lib)\s+(\S+)(\s+\S+)?", re.IGNORECASE)
_BRACED = re.compile(r"\{([^{}]*)\}|'([^']*)'")
_NAME = re.compile(r"(?<![\w.])[A-Za-z_][A-Za-z0-9_]*")       # not the suffix of 0.18u
_NUMBER = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(meg|mil|[tgkmunpfa])?[a-z]*$",
                     re.IGNORECASE)
_SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "m": 1e-3, "mil": 25.4e-6, "u": 1e-6,
           "n": 1e-9, "p": 1e-12, "f": 1e-15, "a": 1e-18}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "min": min, "max": max, "int": int, "exp": math.exp,
          "log": math.log, "ln": math.log, "log10": math.log10, "pow": pow, "floor": math.floor,
          "ceil": math.ceil, "nint": round}
_KNOWN_NAMES = {"w", "l", "nf", "m", "mult", "temper", "pi"}    # device / built-in names, not parameters


# --- SPICE text -----------------------------------------------------------------------------------

def _logical_lines(path: str) -> List[str]:
    """Lines with "+" continuations joined; "*" comment lines, ";" and "$ " comments cut."""
    lines: List[str] = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            s = raw.split(";", 1)[0]
            s = re.split(r"\s\$\s", s, 1)[0].strip()
            if not s or s.startswith("*"):
                continue
            if s.startswith("+") and lines:
                lines[-1] += " " + s[1:].strip()
            else:
                lines.append(s)
    return lines


def number(text: str) -> Optional[float]:
    """A SPICE number (0.8u, 2meg, 1e-6, 3.3V), None if text is none."""
    m = _NUMBER.match(text.strip())
    if not m:
        return None
    return float(m.group(1)) * _SUFFIX.get((m.group(2) or "").lower(), 1.0)


def evaluate(text: str, env: Dict[str, float]) -> float:
    """Value of a SPICE number or expression ({…} / '…' stripped) over env (lowercase names)."""
    s = text.strip()
    if len(s) >= 2 and (s[0], s[-1]) in (("{", "}"), ("'", "'"), ('"', '"')):
        s = s[1:-1]
    value = number(s)
    if value is not None:
        return value
    # numbers with suffixes inside an expression: 2*0.5u -> 2*(5e-07)
    py = re.sub(r"(?<![A-Za-z_0-9.])((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(meg|mil|[tgkmunpfa])(?![A-Za-z_0-9])",
                lambda m: "(%r)" % number(m.group(0)), s, flags=re.IGNORECASE)
    py = py.replace("^", "**")
    return _walk(ast.parse(py, mode="eval").body, env)


def _walk(node, env):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        key = node.id.lower()
        if key == "pi":
            return math.pi
        if key not in env:
            raise KeyError(node.id)
        return env[key]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _walk(node.operand, env)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _walk(node.left, env), _walk(node.right, env)
        ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b,
               ast.Div: lambda: a / b, ast.Pow: lambda: a ** b, ast.Mod: lambda: a % b}
        for kind, fn in ops.items():
            if isinstance(node.op, kind):
                return float(fn())
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id.lower() in _FUNCS:
        return float(_FUNCS[node.func.id.lower()](*[_walk(a, env) for a in node.args]))
    raise ValueError("not a SPICE expression")


def _assignments(line: str) -> List[Tuple[str, str]]:
    """name=value pairs of a .param line ("a = b" spaces allowed, values may be {…} or '…')."""
    body = re.sub(r"\s*=\s*", "=", line.split(None, 1)[1] if " " in line else "")
    out, cur, depth, quote = [], "", 0, False
    for ch in body + " ":
        if ch == "'":
            quote = not quote
        elif ch == "{" and not quote:
            depth += 1
        elif ch == "}" and not quote:
            depth -= 1
        if ch.isspace() and depth == 0 and not quote:
            if "=" in cur:
                k, v = cur.split("=", 1)
                out.append((k.strip().lower(), v.strip()))
            cur = ""
        else:
            cur += ch
    return out


def spice_params(path: str) -> Tuple[Dict[str, float], List[str]]:
    """({name: value} of the file's .param / .params lines, names whose value is no number)."""
    values: Dict[str, float] = {}
    failed: List[str] = []
    for line in _logical_lines(path):
        if line.split(None, 1)[0].lower() not in (".param", ".params"):
            continue
        for name, text in _assignments(line):
            try:
                values[name] = evaluate(text, values)
            except Exception:
                failed.append(name)
    return values, failed


def defines_params(path: str) -> bool:
    try:
        return os.path.getsize(path) <= _MAX_FILE and any(
            line.split(None, 1)[0].lower() in (".param", ".params") for line in _logical_lines(path))
    except OSError:
        return False


def used_names(path: str) -> List[str]:
    """Names the netlist's device lines use inside {…} / '…' that it does not define itself."""
    defined, used = set(), set()
    for line in _logical_lines(path):
        head = line.split(None, 1)[0].lower()
        if head in (".param", ".params"):
            defined |= {k for k, _ in _assignments(line)}
        elif head == ".subckt":
            defined |= {t.split("=", 1)[0].lower() for t in line.split() if "=" in t}
        elif head[0] in "xmrcqd":
            for a, b in _BRACED.findall(line):
                used |= {n.lower() for n in _NAME.findall(a or b)}
    return sorted(used - defined - _KNOWN_NAMES - set(_FUNCS))


# --- finding the files ----------------------------------------------------------------------------

def _candidates(folder: str, filename: str = "") -> List[str]:
    """Files under folder (depth _MAX_DEPTH) named filename, or every SPICE-like file."""
    out = []
    base_depth = folder.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, files in os.walk(folder):
        if dirpath.count(os.sep) - base_depth >= _MAX_DEPTH:
            dirnames[:] = []
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
        for f in sorted(files):
            if (f == filename) if filename else f.lower().endswith(_SPICE_EXT):
                out.append(os.path.join(dirpath, f))
    return out


def _resolve(raw: str, here: str) -> Tuple[Optional[str], str]:
    """(an existing file for an include path, how it was found)."""
    path = os.path.expandvars(os.path.expanduser(raw.strip("'\"")))
    if not os.path.isabs(path):
        path = os.path.join(here, path)
    if os.path.isfile(path):
        return os.path.normpath(path), ""
    hits = _candidates(here, os.path.basename(path))
    if hits:
        return hits[0], "%s not found, used %s" % (raw, hits[0])
    return None, "%s not found (also not by its name under %s)" % (raw, here)


def find(netlist: str) -> Tuple[List[str], List[str]]:
    """(parameter files of the netlist, notes for the log). Order: included files as they come,
    then files found for parameters still undefined."""
    here = os.path.dirname(os.path.abspath(netlist))
    files: List[str] = []
    notes: List[str] = []
    seen = set()

    def follow(path: str, depth: int) -> None:
        if path in seen or depth > 4:
            return
        seen.add(path)
        try:
            lines = _logical_lines(path)
        except OSError:
            return
        for line in lines:
            m = _INCLUDE.match(line)
            if not m or (m.group(1).lower() == "lib" and m.group(3)):    # .lib <file> <corner>: models
                continue
            found, how = _resolve(m.group(2), os.path.dirname(path))
            if how:
                notes.append(how + ("" if found else "; skipped"))
            if found and defines_params(found) and found not in files:
                files.append(found)
            if found and os.path.getsize(found) <= _MAX_FILE:
                follow(found, depth + 1)
    follow(os.path.abspath(netlist), 0)

    missing = set(used_names(netlist))
    for f in files:
        missing -= set(spice_params(f)[0]) if not f.lower().endswith(".json") else set()
    if missing:
        for f in _candidates(here):
            if f in files or os.path.abspath(f) == os.path.abspath(netlist) or not defines_params(f):
                continue
            got = set(spice_params(f)[0]) & missing
            if got:
                files.append(f)
                notes.append("%d undefined parameters (%s) found in %s" % (
                    len(got), ", ".join(sorted(got)[:6]) + ("…" if len(got) > 6 else ""), f))
                missing -= got
            if not missing:
                break
    if missing:
        notes.append("⚠ parameters defined nowhere: %s" % ", ".join(sorted(missing)))
    return files, notes


def to_json(path: str, out_dir: str) -> Tuple[str, int, List[str]]:
    """(the engine's JSON for a parameter file, number of values, names left out). A .json file
    is used as it is."""
    if path.lower().endswith(".json"):
        return path, -1, []
    values, failed = spice_params(path)
    os.makedirs(out_dir, exist_ok=True)
    digest = hashlib.sha1(os.path.abspath(path).encode("utf-8")).hexdigest()[:8]
    out = os.path.join(out_dir, "%s-%s.json" % (os.path.splitext(os.path.basename(path))[0], digest))
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(values, f, indent=1, sort_keys=True)
    os.replace(tmp, out)
    return out, len(values), failed
