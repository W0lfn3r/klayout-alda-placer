"""Placement step (the placer keys of the job), the run summary and opening the GDS in KLayout.

Presets and weight defaults mirror the engine (WorkDir/scripts/101_placementOptimizer.py SOLVER_PRESETS,
WEIGHTS; the option list has no preset values): the step sends only what differs from the engine's
defaults, plus the preset.
"""
from __future__ import annotations

import glob
import json
import os
from typing import Optional, Tuple

import pya

from alda_placer import runs
from alda_placer.run_panel import duration, guarded, wrapping_label
from alda_placer.settings_window import ALGORITHMS, WEIGHTS, SettingsWindow

# preset -> (ILP time limit s, gap, warmup runs, SPSA s per run Python, native): engine SOLVER_PRESETS
PRESETS = {"fast": (2.0, 0.05, 4, 5.0, 0.5), "balanced": (5.0, 0.03, 8, 10.0, 1.0),
           "precise": (30.0, 0.01, 8, 20.0, 2.0)}
_SA_ESTIMATE_S = 10.0           # SA / PSO per sub-model, rough (25 blocks: 1–6 s)
_SHAPES = 3                     # engine SUBCKT_TARGET_ARS: each subckt below the top placed 3 times
_OVERHEAD_S = 5.0               # engine start, generate, hierarchy, GDS (Mac, sky01–sky22)
# 0.5.0's "Engine options" box (kept in settings.json while checked) -> option lines
_OLD_OPTIONS = ("solver", "sym_mode", "native", "drop_unknown", "warmup_strategy", "warmup_n_runs")


_PRESETS = (("fast", "Fast"), ("balanced", "Balanced"), ("precise", "Precise"))


def _saved_options(s: dict) -> dict:
    """The option lines of settings.json; from 0.5.0's Engine options box when it was checked."""
    if "options" in s:
        return s["options"]
    if not s.get("advanced"):
        return {}
    old = {k: s[k] for k in _OLD_OPTIONS if k in s}
    if not old.get("warmup_strategy"):
        old.pop("warmup_strategy", None)
    if old.get("warmup_n_runs", -1) < 0:
        old.pop("warmup_n_runs", None)
    return old


class PlacementStep(pya.QGroupBox):
    """Step 3 of the placer window: quality, GDS and the expected run time. Algorithm, seed,
    weights and the engine's options live in the Advanced… window (settings_window)."""

    def __init__(self, settings: dict, job_fn, on_close, parent=None):
        """job_fn(): the whole job as Place sends it (the window's preview); on_close(): after
        Advanced… closed (runs may name subckts the netlist lacks: Place off)."""
        super().__init__("2   Placement", parent)
        s = dict(settings.get("placement", {}))
        s["options"] = _saved_options(s)
        layout = pya.QVBoxLayout(self)
        row = pya.QHBoxLayout()
        row.addWidget(pya.QLabel("Quality:", self))
        self._quality = []
        chosen = s.get("preset") if s.get("preset") in dict(_PRESETS) else "balanced"
        for key, label in _PRESETS:
            radio = pya.QRadioButton(label, self)
            radio.checked = key == chosen
            radio.toggled += self._changed
            row.addWidget(radio)
            self._quality.append(radio)
        self._quality[0].toolTip = "ILP up to 2 s per sub-model, 5 % gap, 4 warmups"
        self._quality[1].toolTip = "ILP up to 5 s per sub-model, 3 % gap, 8 warmups"
        self._quality[2].toolTip = "ILP up to 30 s per sub-model, 1 % gap, 8 warmups"
        row.addStretch(1)
        self.advanced_button = pya.QPushButton("Advanced…", self)
        self.advanced_button.autoDefault = False
        self.advanced_button.toolTip = "Algorithm, weights, engine options, multi-run sweeps and per-subckt settings"
        self.advanced_button.clicked += self._open_advanced
        row.addWidget(self.advanced_button)
        layout.addLayout(row)
        self.gds = pya.QCheckBox("Write a GDS and open it in a new view", self)
        self.gds.checked = s.get("gds", True)
        self.gds.toggled += self._changed
        layout.addWidget(self.gds)
        self.estimate = wrapping_label("", self)
        layout.addWidget(self.estimate)

        self._rounds, self._blocks, self._native = 1, 0, False
        self._below_top: Optional[list] = None          # subckts below the top; None: not read
        self._on_close = on_close
        self._dialog = SettingsWindow(s, settings.get("extra_job"), job_fn, self.update_estimate,
                                      self._set_main, self)
        self.algorithm, self.seed, self.weights = self._dialog.algorithm, self._dialog.seed, self._dialog.weights
        self.extra, self.ok_button = self._dialog.extra, self._dialog.ok_button
        self.update_estimate()

    @guarded
    def _open_advanced(self) -> None:
        self._dialog.run()
        self.update_estimate()
        self._on_close()

    def set_options(self, data: Optional[dict], error: Optional[str]) -> None:
        """The engine's option list (options.parse) arrived, or error says why there is none."""
        self._dialog.set_list(data, error)

    def extra_job(self) -> dict:
        """The Other keys (JSON) box; raises ValueError when it is no JSON object."""
        job = json.loads(self.extra.toPlainText() or "{}")
        if not isinstance(job, dict):
            raise ValueError("not a JSON object")
        return job

    def values(self) -> dict:
        """What settings.json keeps."""
        return {"algorithm": self.algorithm.currentIndex, "preset": self._preset(), "seed": self.seed.value,
                "weights": {k: round(w.value, 4) for k, w in self.weights.items()},
                "options": self._dialog.option_values(), "gds": self.gds.checked,
                "runs": self._dialog.runs.values(), "subckt_values": self._dialog.subckts.values()}

    def job(self) -> dict:
        """The placer keys of the job: preset, algorithm, seed, changed weights, the option lines,
        the Subckts level's placer_map, the Runs level's top_runs."""
        v = self.values()
        _, run_mode, topology, optimizer = ALGORITHMS[v["algorithm"]]
        job = {"run_mode": run_mode, "seed": v["seed"], "solver_preset": v["preset"]}
        if topology:
            job.update(topology=topology, optimizer=optimizer)
        weights = {k: x for k, x in v["weights"].items() if x != dict((w[0], w[2]) for w in WEIGHTS)[k]}
        if weights:
            job["weights"] = weights
        job.update(v["options"])
        if runs.placer_map(v["subckt_values"]):
            job["placer_map"] = runs.placer_map(v["subckt_values"])
        top_runs = self._dialog.runs.job_runs()
        if top_runs:
            job["top_runs"] = top_runs
        if v["gds"]:
            job["gds"] = ""
        return job

    def set_subckts(self, below_top: Optional[list]) -> None:
        """The subckts below the top of the last read netlist; None when none was read."""
        self._below_top = below_top
        self._dialog.set_subckts(below_top)

    def stale(self) -> list:
        """Subckts the runs or the Subckts level name that the read netlist does not have."""
        return runs.stale([r["run"] for r in self._dialog.runs.rows], self._dialog.subckts.values(),
                          self._below_top)

    def set_netlist_size(self, subckts: int, blocks: int, native: bool) -> None:
        """From the last Read netlist: its subckts (each one below the top is a hierarchy round,
        placed once per shape), blocks; native kernels."""
        self._rounds, self._blocks, self._native = max(1, subckts), blocks, native
        self.update_estimate()

    def _set_main(self, preset: str, gds: bool) -> None:
        for (key, _), radio in zip(_PRESETS, self._quality):
            radio.checked = key == preset
        self.gds.checked = gds

    def _preset(self) -> str:
        return next((key for (key, _), r in zip(_PRESETS, self._quality) if r.checked), "balanced")

    @guarded
    def _changed(self, _value) -> None:
        self.update_estimate()
        self._dialog.refresh_preview()

    def update_estimate(self) -> None:
        limit, gap, runs, spsa, spsa_native = PRESETS[self._preset()]
        set_runs = self._dialog.option_values().get("warmup_n_runs", -1)
        if isinstance(set_runs, int) and set_runs >= 0:
            runs = set_runs
        run_mode = ALGORITHMS[self.algorithm.currentIndex][1]
        ilp = ALGORITHMS[self.algorithm.currentIndex][2] in ("ILPTopology", "")
        warm = (spsa_native if self._native else spsa) if runs else 0.0     # runs go in parallel
        per_round = (limit + warm if ilp else 0.0) + (_SA_ESTIMATE_S if not ilp or run_mode == "exhaustive" else 0.0)
        models = 1 + _SHAPES * (self._rounds - 1)       # sub-models: the top once, the rest per shape
        n_runs = self._dialog.runs.count()
        total = _OVERHEAD_S + per_round * models * n_runs
        what = "%d sub-model%s" % (models, "" if models == 1 else "s")
        if n_runs > 1:
            what = "%d runs × %s" % (n_runs, what)
        if self._rounds > 1:
            what += " (%d subckts, %d shapes each below the top)" % (self._rounds, _SHAPES)
        if self._blocks:
            what += ", %d blocks" % self._blocks
        detail = ("ILP ≤ %.0f s, gap %.0f %%, %s per sub-model" % (
            limit, gap * 100, "%d warmups × %.1f s" % (runs, warm) if runs else "no warmups") if ilp else
            "simulated annealing / swarm per sub-model")
        self.estimate.text = "Expected run time: up to about %s%s" % (
            duration(total), "" if self._blocks else " (exact once the netlist is read)")
        self.estimate.toolTip = "%s; %s" % (what, detail)
        self._update_advanced_badge(n_runs)

    def _update_advanced_badge(self, n_runs: int) -> None:
        if n_runs > 1:
            self.advanced_button.text = "Advanced… (%d runs)" % n_runs
            return
        overrides = len(self._dialog.option_values()) + len(self._dialog.subckts.values())
        if self.algorithm.currentIndex != 0:
            overrides += 1
        self.advanced_button.text = "Advanced… (%d)" % overrides if overrides else "Advanced…"


# --- after a run ---------------------------------------------------------------------------------

def summary(events: list, result_path: Optional[str]) -> str:
    """Text for the result line: the placement's figures, then per hierarchy round / ILP solve."""
    lines = []
    place: dict = {}
    if result_path and os.path.isfile(result_path):
        with open(result_path, encoding="utf-8") as f:
            place = json.load(f).get("placement", {})
    exhaustive = place.get("mode") == "exhaustive"
    if exhaustive:                                   # every run listed, the best one marked
        place = next((r for r in place.get("runs", []) if r.get("is_best")), {})
    if place:
        lines.append("%s: area %.1f µm², HPWL %.1f µm, W/H %.2f, cost %.2f" % (
            place.get("run_id", "?"), place.get("area_um2", 0), place.get("hpwl_um", 0),
            place.get("aspect_ratio", 0), place.get("final_cost", 0)))
    runs = [e for e in events if e["event"] == "run_result"]
    if exhaustive:
        lines.append("Runs: " + ", ".join("%s %s" % (r["run_id"].split("+")[0].replace("Topology", ""),
                                                     "%.2f" % r["cost"] if r.get("cost") is not None
                                                     else r["status"]) for r in runs))
    rounds = [e for e in events if e["event"] == "stage" and e["name"] == "round" and e["status"] == "done"]
    if exhaustive or rounds:      # exhaustive: one ILP per warmup strategy; hierarchy: per round instead
        for e in rounds:
            costs = e.get("costs") or []
            lines.append("Round %s/%s %s: best %s of %d shape%s, %.1f s" % (
                e.get("index"), e.get("total"), e.get("subckt"), "%.2f" % min(costs) if costs else "-",
                len(costs), "" if len(costs) == 1 else "s", e.get("elapsed_s", 0)))
        failed = sum(e.get("runs_failed", 0) for e in events if e["event"] == "stage"
                     and e["name"] == "warmup" and e["status"] == "done")
        if failed:
            lines.append("Warmups: %d runs failed" % failed)
        return "\n".join(lines)
    start = None
    for e in events:
        if e["event"] != "stage" or e["status"] != "done":
            continue
        if e["name"] == "warmup":
            start = e.get("cost")
            if e.get("runs_failed"):
                lines.append("Warmup %s: %d of %d runs failed" % (e.get("strategy"), e["runs_failed"],
                                                                 e.get("n_runs", 0)))
        elif e["name"] == "ilp":
            lines.append("ILP %d blocks: start %s → %s (%s, %.1f s of %.0f s)" % (
                e.get("n_blocks", 0), "%.2f" % start if start is not None else "-",
                "%.2f" % e["objective"] if e.get("objective") is not None else "-",
                e.get("solver_status", "?"), e.get("elapsed_s", 0), e.get("time_limit_s") or 0))
            start = None
    return "\n".join(lines)


def open_gds(path: str, pdk: str, user_lyp: str, engine_dir: str, title: str = "") -> str:
    """Load the GDS into a new view (named title, if given) with the PDK's layer colours
    (layer_file); returns a note for the log: which colours it got."""
    mw = pya.MainWindow.instance()
    if mw is None:
        return "no KLayout main window: GDS not opened"
    mw.load_layout(path, 1)                   # 1 = new view
    if title:
        mw.current_view().title = title
    lyp, source = layer_file(pdk, user_lyp, engine_dir)
    if not lyp:
        return "default layer colours"
    mw.current_view().load_layer_props(lyp)
    return "layer colours: %s" % source


def layer_file(pdk: str, user_lyp: str, engine_dir: str) -> Tuple[str, str]:
    """(.lyp, where it came from) of a PDK's layer colours: the first that exists of the user's
    file, the KLayout technology of the PDK, the engine's copy of the PDK's; ("", "") if none."""
    if user_lyp and os.path.isfile(user_lyp):
        return user_lyp, "your file"
    tech = _technology(pdk)
    if tech is not None and os.path.isfile(tech.eff_layer_properties_file()):
        return tech.eff_layer_properties_file(), "KLayout technology %s" % tech.name
    pattern = os.path.join(engine_dir, "WorkDir", "pdk", pdk, "libs.tech", "klayout", "tech", "*.lyp")
    found = sorted(glob.glob(pattern)) if engine_dir and pdk else []
    return (found[0], "the engine's") if found else ("", "")


def _technology(pdk: str):
    """The KLayout technology of a PDK: the longest technology name the PDK name starts with (its
    own name first, else e.g. gf180mcu for gf180mcuD); None if there is none."""
    names = [n for n in pya.Technology.technology_names() if n and pdk.startswith(n)]
    return pya.Technology.technology_by_name(max(names, key=len)) if names else None
