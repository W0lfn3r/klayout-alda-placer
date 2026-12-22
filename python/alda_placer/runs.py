"""Several TOP runs (job key `top_runs`) and per-subckt settings (job key `placer_map`) for the
Advanced… window's Runs and Subckts levels: sweep values, expansion into explicit runs, the
effective value of a cell, job <-> settings. A run is {scope: {key: value}}, scope "TOP" or a
subckt; the engine's own form puts TOP keys at the top level. No pya here."""
from __future__ import annotations

import itertools
from typing import Dict, List, Optional, Tuple

TOP = "TOP"
ALL_COMBINATIONS, PAIRED, ONE_AT_A_TIME = "All combinations", "Paired (1-to-1)", "One at a time"
COMBINE_MODES = (ALL_COMBINATIONS, PAIRED, ONE_AT_A_TIME)
# placer_map can hold these run keys of a subckt (the rest needs engine constants: not offered)
SUBCKT_KEYS = ("topology", "optimizer", "area", "wl", "ar", "target_ar", "ar_tol")
WEIGHT_KEYS = ("area", "wl", "ar", "target_ar", "ar_tol")
_RANGE_EPS = 1e-9       # as the engine (lib/top_runs.py): (stop - start) / step this close to an integer
_RANGE_DIGITS = 12      # start + i * step rounded, so 0.1:0.1:0.3 ends at 0.3


def parse_values(text: str, option: dict) -> list:
    """'0.5, 1, 2', '0.5:0.5:2' (start:step:stop, end included) or names for a choice; checked
    against the option of run_options; ValueError with the reason."""
    values = []
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        if option["kind"] == "choice":
            if part not in option["choices"]:
                raise ValueError("%s: choose from %s" % (part, ", ".join(option["choices"])))
            values.append(part)
        elif ":" in part:
            values += _range(part, option)
        else:
            values.append(_number(part, option))
    if not values:
        raise ValueError("no value")
    return list(dict.fromkeys(values))


def _number(text: str, option: dict):
    try:
        v = int(text) if option["kind"] == "int" else float(text)
    except ValueError:
        raise ValueError("%s is not %s" % (text, "an integer" if option["kind"] == "int" else "a number"))
    low = option.get("low")
    if low is not None and (v <= low if option.get("low_open") else v < low):
        raise ValueError("%s must be %s %g" % (text, ">" if option.get("low_open") else "≥", low))
    return v


def _range(text: str, option: dict) -> list:
    parts = text.split(":")
    if len(parts) != 3:
        raise ValueError("%s: a range is start:step:stop" % text)
    start, step, stop = (_number(p.strip(), dict(option, low=None)) for p in parts)
    if step <= 0 or stop < start:
        raise ValueError("%s: step must be > 0 and stop ≥ start" % text)
    n = int((stop - start) / step + _RANGE_EPS)
    values = [round(start + i * step, _RANGE_DIGITS) for i in range(n + 1)]
    return [_number(repr(v) if option["kind"] == "float" else str(int(v)), option) for v in values]


def add_sweep(runs: List[dict], scope: str, key: str, values: list, mode: str) -> List[dict]:
    """The runs after the sweep bar's Add: One at a time = one new run per value; All
    combinations = every run so far once per value (the first sweep: one run per value)."""
    if mode == ONE_AT_A_TIME or not runs:
        return runs + [{scope: {key: v}} for v in values]
    out = []
    for run, v in itertools.product(runs, values):
        new = {s: dict(kv) for s, kv in run.items()}
        new.setdefault(scope, {})[key] = v
        out.append(new)
    return out


def expand_sweeps(sweeps: List[dict], mode: str) -> Tuple[List[dict], str]:
    """Expand [{scope, key, values}] into explicit runs and an optional warning string.
    All combinations: Cartesian product; Paired (1-to-1): zip by index; One at a time: union."""
    active = [s for s in sweeps if s.get("values")]
    if not active:
        return [], ""
    if mode == ONE_AT_A_TIME:
        return [{s["scope"]: {s["key"]: v}} for s in active for v in s["values"]], ""
    if mode == PAIRED:
        counts = [len(s["values"]) for s in active]
        n = min(counts)
        warn = ""
        if n != max(counts):
            parts = ", ".join("%s.%s has %d" % (s["scope"], s["key"], len(s["values"])) for s in active)
            warn = "Paired (1-to-1) needs equal counts: %s (paired first %d)." % (parts, n)
        out = []
        for i in range(n):
            run: Dict[str, dict] = {}
            for s in active:
                run.setdefault(s["scope"], {})[s["key"]] = s["values"][i]
            out.append(run)
        return out, warn
    out = [{}]
    for s in active:
        nxt = []
        for run in out:
            for v in s["values"]:
                new = {sc: dict(kv) for sc, kv in run.items()}
                new.setdefault(s["scope"], {})[s["key"]] = v
                nxt.append(new)
        out = nxt
    return out, ""


def columns(runs: List[dict]) -> List[Tuple[str, str]]:
    """(scope, key) of every value the runs set, in order of first appearance, TOP first."""
    seen = {}
    for run in runs:
        for scope, kv in run.items():
            for key in kv:
                seen[(scope, key)] = None
    return sorted(seen, key=lambda c: c[0] != TOP)


def to_job(run: dict) -> dict:
    """{scope: {key: v}} -> the engine's form: TOP keys at the top, a subckt as a nested object."""
    out = dict(run.get(TOP, {}))
    out.update({s: dict(kv) for s, kv in run.items() if s != TOP and kv})
    return out


def from_job(top_runs) -> List[dict]:
    """The job's structured top_runs (a group or a list of groups, list values = product) ->
    explicit runs; ValueError for the text form."""
    if isinstance(top_runs, str):
        raise ValueError("top_runs as text: only the structured JSON form can be imported")
    groups = [top_runs] if isinstance(top_runs, dict) else list(top_runs)
    runs = []
    for group in groups:
        axes = []
        for name, value in group.items():
            if isinstance(value, dict):
                axes += [(name, k, v if isinstance(v, list) else [v]) for k, v in value.items()]
            else:
                axes.append((TOP, name, value if isinstance(value, list) else [value]))
        for combo in itertools.product(*(a[2] for a in axes)):
            run: Dict[str, dict] = {}
            for (scope, key, _), v in zip(axes, combo):
                run.setdefault(scope, {})[key] = v
            runs.append(run)
    return runs


def effective(scope: str, key: str, run: dict, subckt_values: dict, global_job: dict,
              option: dict) -> Tuple[object, str]:
    """(value, where from) of one cell: the run, the subckt's (all runs) values, the global job,
    the engine's default (D1 of the engine: default < global < run, a subckt value beats the
    all-blocks value)."""
    if key in run.get(scope, {}):
        return run[scope][key], "this run"
    if scope != TOP and key in subckt_values.get(scope, {}):
        return subckt_values[scope][key], "%s (all runs)" % scope
    if key in WEIGHT_KEYS and key in (global_job.get("weights") or {}):
        return global_job["weights"][key], "Global"
    if key in global_job and key not in WEIGHT_KEYS:
        return global_job[key], "Global"
    return option.get("default"), "engine default"


def placer_map(subckt_values: dict) -> dict:
    """{subckt: {run key: value}} of the Subckts level -> the engine's placer_map entries."""
    out = {}
    for subckt, values in subckt_values.items():
        entry = {k: values[k] for k in ("topology", "optimizer") if k in values}
        weights = {k: values[k] for k in WEIGHT_KEYS if k in values}
        if weights:
            entry["weights"] = weights
        if entry:
            out[subckt] = entry
    return out


def from_placer_map(entries: dict) -> Tuple[dict, List[str]]:
    """The job's inline placer_map -> {subckt: {run key: value}}, and what was left out."""
    values, left = {}, []
    for subckt, entry in entries.items():
        v = {k: entry[k] for k in ("topology", "optimizer") if k in entry}
        v.update((entry.get("weights") or {}))
        values[subckt] = v
        left += ["placer_map.%s.%s" % (subckt, k) for k in entry if k not in ("topology", "optimizer", "weights")]
    return values, left


def stale(runs: List[dict], subckt_values: dict, subckts: Optional[List[str]]) -> List[str]:
    """Subckts the runs or the Subckts level name that the last read netlist does not have;
    [] while no netlist was read (subckts None)."""
    if subckts is None:
        return []
    named = {s for run in runs for s in run if s != TOP} | {s for s, v in subckt_values.items() if v}
    return sorted(named - set(subckts))
