"""Placement step (the placer keys of the job), the run summary and opening the GDS in KLayout.

Presets and defaults mirror the engine (WorkDir/scripts/101_placementOptimizer.py SOLVER_PRESETS,
WEIGHTS, WARMUP_*): the step sends only what differs from the engine's defaults, plus the preset.
"""
from __future__ import annotations

import glob
import json
import os
from typing import Optional, Tuple

import pya

from alda_placer.run_panel import duration, form_layout, guarded, wrapping_label

# label -> (run_mode, topology, optimizer)
ALGORITHMS = (
    ("ILP with warmups", "user", "ILPTopology", "ILPOptimizer"),
    ("B*-tree + simulated annealing", "user", "BStarTopology", "SimulatedAnnealingOptimizer"),
    ("Sequence pair + simulated annealing", "user", "SequencePairTopology", "SimulatedAnnealingOptimizer"),
    ("Particle swarm", "user", "PSOTopology", "PSOOptimizer"),
    ("Exhaustive (all four, best wins)", "exhaustive", "", ""),
)
# preset -> (ILP time limit s, gap, warmup runs, SPSA s per run Python, native): engine SOLVER_PRESETS
PRESETS = {"fast": (2.0, 0.05, 4, 5.0, 0.5), "balanced": (5.0, 0.03, 8, 10.0, 1.0),
           "precise": (30.0, 0.01, 8, 20.0, 2.0)}
WEIGHTS = (("area", "Area (W + H)", 1.0), ("wl", "Wire length", 1.0), ("ar", "Aspect ratio", 1.0),
           ("target_ar", "Target W / H", 1.0), ("ar_tol", "AR tolerance (≥ 1)", 1.0))
WARMUPS = ("", "spsa", "corp", "contour", "spring", "pso", "bstar")
_SA_ESTIMATE_S = 10.0           # SA / PSO per sub-model, rough (25 blocks: 1–6 s)
_SHAPES = 3                     # engine SUBCKT_TARGET_ARS: each subckt below the top placed 3 times
_OVERHEAD_S = 5.0               # engine start, generate, hierarchy, GDS (Mac, sky01–sky22)


_PRESETS = (("fast", "Fast"), ("balanced", "Balanced"), ("precise", "Precise"))
_EXTRA_HELP = ("Extra job keys (JSON object, engine contract), applied last — e.g. "
               '{"num_blocks": 20} for the random demo netlist, {"route": true}:')


def _index(choices, value) -> int:
    """Position of a saved value, 0 when settings.json holds one this version does not know."""
    return list(choices).index(value) if value in choices else 0


class PlacementStep(pya.QGroupBox):
    """Step 3 of the placer window: quality, GDS and the expected run time. Algorithm, seed,
    weights and the engine's finer keys live in the Advanced… dialog (kept, only hidden)."""

    def __init__(self, settings: dict, parent=None):
        super().__init__("3   Placement", parent)
        s = settings.get("placement", {})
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
        self.advanced_button.toolTip = "algorithm, seed, cost weights, solver, symmetry, extra job keys"
        self.advanced_button.clicked += self._open_advanced
        row.addWidget(self.advanced_button)
        layout.addLayout(row)
        self.gds = pya.QCheckBox("Write a GDS and open it in a new view", self)
        self.gds.checked = s.get("gds", True)
        layout.addWidget(self.gds)
        self.estimate = wrapping_label("", self)
        layout.addWidget(self.estimate)

        self._dialog = pya.QDialog(self)
        self._dialog.windowTitle = "ALDA Placer: advanced placement settings"
        box = pya.QVBoxLayout(self._dialog)
        form = form_layout()
        self.algorithm = pya.QComboBox(self._dialog)
        self.algorithm.addItems([a[0] for a in ALGORITHMS])
        self.algorithm.currentIndex = max(0, min(s.get("algorithm", 0), len(ALGORITHMS) - 1))
        form.addRow("Algorithm:", self.algorithm)
        self.seed = pya.QSpinBox(self._dialog)
        self.seed.setRange(0, 2 ** 31 - 1)
        self.seed.value = s.get("seed", 42)
        form.addRow("Seed:", self.seed)
        box.addLayout(form)

        group = pya.QGroupBox("Cost weights", self._dialog)
        grid = pya.QGridLayout(group)
        self.weights = {}
        saved_w = s.get("weights", {})
        for i, (key, label, default) in enumerate(WEIGHTS):
            spin = pya.QDoubleSpinBox(group)
            spin.setRange(1.0 if key == "ar_tol" else (0.01 if key == "target_ar" else 0.0), 100.0)
            spin.decimals = 2
            spin.singleStep = 0.1
            spin.value = saved_w.get(key, default)
            self.weights[key] = spin
            grid.addWidget(pya.QLabel(label, group), i // 3, 2 * (i % 3))
            grid.addWidget(spin, i // 3, 2 * (i % 3) + 1)
        box.addWidget(group)

        self.advanced = pya.QGroupBox("Engine options (used only while checked)", self._dialog)
        self.advanced.checkable = True
        self.advanced.checked = bool(s.get("advanced", False))
        adv = form_layout(self.advanced)
        self.warmup = pya.QComboBox(self.advanced)
        self.warmup.addItems(["(engine default: spsa)"] + list(WARMUPS[1:]))
        self.warmup.currentIndex = _index(WARMUPS, s.get("warmup_strategy", ""))
        adv.addRow("ILP warmup strategy:", self.warmup)
        self.warmup_runs = pya.QSpinBox(self.advanced)
        self.warmup_runs.setRange(-1, 64)
        self.warmup_runs.specialValueText = "(quality preset)"
        self.warmup_runs.value = s.get("warmup_n_runs", -1)
        self.warmup_runs.toolTip = "parallel warmup runs; 0 = ILP without a start"
        adv.addRow("Warmup runs:", self.warmup_runs)
        self.solver = pya.QComboBox(self.advanced)
        self.solver.addItems(["auto", "highs", "gurobi"])
        self.solver.currentIndex = _index(["auto", "highs", "gurobi"], s.get("solver", "auto"))
        self.solver.toolTip = "auto = Gurobi with a full licence, else HiGHS"
        adv.addRow("ILP solver:", self.solver)
        self.sym_mode = pya.QComboBox(self.advanced)
        self.sym_mode.addItems(["balanced", "matched", "mirrored"])
        self.sym_mode.currentIndex = _index(["balanced", "matched", "mirrored"], s.get("sym_mode", "balanced"))
        adv.addRow("Symmetry from the netlist:", self.sym_mode)
        self.native = pya.QCheckBox("Native (Rust) kernels when installed", self.advanced)
        self.native.checked = s.get("native", "auto") == "auto"
        adv.addRow(self.native)
        self.drop_unknown = pya.QCheckBox("Drop devices without a valid block (warning) instead of stopping",
                                          self.advanced)
        self.drop_unknown.checked = bool(s.get("drop_unknown", False))
        adv.addRow(self.drop_unknown)
        box.addWidget(self.advanced)

        help_text = pya.QLabel(_EXTRA_HELP, self._dialog)
        help_text.wordWrap = True
        box.addWidget(help_text)
        self.extra = pya.QPlainTextEdit(settings.get("extra_job") or "{}", self._dialog)
        self.extra.setMaximumHeight(60)
        box.addWidget(self.extra)
        self.ok_button = pya.QPushButton("OK", self._dialog)
        self.ok_button.default = True
        self.ok_button.clicked += lambda: self._dialog.accept()     # clicked(checked): accept() takes none
        row = pya.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.ok_button)
        box.addLayout(row)

        self._rounds, self._blocks, self._native = 1, 0, False
        for w in (self.algorithm, self.warmup):
            w.currentIndexChanged += self._changed
        self.warmup_runs.valueChanged += self._changed
        self.advanced.toggled += self._changed
        self.update_estimate()

    @guarded
    def _open_advanced(self) -> None:
        self._dialog.exec_()
        self.update_estimate()

    def extra_job(self) -> dict:
        """The Advanced dialog's extra keys; raises ValueError when they are no JSON object."""
        job = json.loads(self.extra.toPlainText() or "{}")
        if not isinstance(job, dict):
            raise ValueError("not a JSON object")
        return job

    def values(self) -> dict:
        """What settings.json keeps."""
        return {"algorithm": self.algorithm.currentIndex, "preset": self._preset(), "seed": self.seed.value,
                "weights": {k: round(w.value, 4) for k, w in self.weights.items()},
                "advanced": self.advanced.checked, "warmup_strategy": WARMUPS[self.warmup.currentIndex],
                "warmup_n_runs": self.warmup_runs.value, "solver": self.solver.currentText,
                "sym_mode": self.sym_mode.currentText, "native": "auto" if self.native.checked else "off",
                "drop_unknown": self.drop_unknown.checked, "gds": self.gds.checked}

    def job(self) -> dict:
        """The placer keys of the job; Advanced counts only while its box is checked."""
        v = self.values()
        _, run_mode, topology, optimizer = ALGORITHMS[v["algorithm"]]
        job = {"run_mode": run_mode, "seed": v["seed"], "solver_preset": v["preset"]}
        if topology:
            job.update(topology=topology, optimizer=optimizer)
        weights = {k: x for k, x in v["weights"].items() if x != dict((w[0], w[2]) for w in WEIGHTS)[k]}
        if weights:
            job["weights"] = weights
        if v["advanced"]:
            job.update({k: v[k] for k in ("solver", "sym_mode", "native", "drop_unknown")})
            if v["warmup_strategy"]:
                job["warmup_strategy"] = v["warmup_strategy"]
            if v["warmup_n_runs"] >= 0:
                job["warmup_n_runs"] = v["warmup_n_runs"]
        if v["gds"]:
            job["gds"] = ""
        return job

    def set_netlist_size(self, subckts: int, blocks: int, native: bool) -> None:
        """From the last Read netlist: its subckts (each one below the top is a hierarchy round,
        placed once per shape), blocks; native kernels."""
        self._rounds, self._blocks, self._native = max(1, subckts), blocks, native
        self.update_estimate()

    def _preset(self) -> str:
        return next((key for (key, _), r in zip(_PRESETS, self._quality) if r.checked), "balanced")

    @guarded
    def _changed(self, _value) -> None:
        self.update_estimate()

    def update_estimate(self) -> None:
        limit, gap, runs, spsa, spsa_native = PRESETS[self._preset()]
        if self.advanced.checked and self.warmup_runs.value >= 0:
            runs = self.warmup_runs.value
        run_mode = ALGORITHMS[self.algorithm.currentIndex][1]
        ilp = ALGORITHMS[self.algorithm.currentIndex][2] in ("ILPTopology", "")
        warm = (spsa_native if self._native else spsa) if runs else 0.0     # runs go in parallel
        per_round = (limit + warm if ilp else 0.0) + (_SA_ESTIMATE_S if not ilp or run_mode == "exhaustive" else 0.0)
        models = 1 + _SHAPES * (self._rounds - 1)       # sub-models: the top once, the rest per shape
        total = _OVERHEAD_S + per_round * models
        what = "%d sub-model%s" % (models, "" if models == 1 else "s")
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


def open_gds(path: str, pdk: str, user_lyp: str, engine_dir: str) -> str:
    """Load the GDS into a new view with the PDK's layer colours (layer_file); returns a note
    for the log: which colours it got."""
    mw = pya.MainWindow.instance()
    if mw is None:
        return "no KLayout main window: GDS not opened"
    mw.load_layout(path, 1)                   # 1 = new view
    lyp, source = layer_file(pdk, user_lyp, engine_dir)
    if not lyp:
        return "no .lyp found for %s: default layer colours" % pdk
    mw.current_view().load_layer_props(lyp)
    return "layer colours: %s, %s" % (source, lyp)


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
