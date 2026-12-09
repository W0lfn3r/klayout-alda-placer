"""Placer dialog: tabs of the planned flow (placeholders) and the Run tab (engine setup + run)."""
from __future__ import annotations

import json
import os
import sys

import pya

from alda_placer import __version__, engine, runner

_TABS = (
    ("Netlist", "SPICE netlist, top subckt, optional parameter JSON."),
    ("PDK", "Technology, PDK root, spacing rules (cached / shipped / extract)."),
    ("Devices", "Generated blocks and their variants."),
    ("Placement", "Algorithm, seed, weights, time limit, solver."),
)

# Until the Netlist / Placement tabs build the job: a random gpdk090 netlist, no PDK needed.
_DEMO_JOB = {"num_blocks": 10, "seed": 42, "run_mode": "user", "topology": "BStarTopology",
             "optimizer": "SimulatedAnnealingOptimizer"}
_POLL_MS = 100


class PlacerDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer %s" % __version__
        self.resize(760, 640)
        self._run = None
        self._timer = pya.QTimer(self)
        self._timer.interval = _POLL_MS
        self._timer.timeout += self._poll
        layout = pya.QVBoxLayout(self)
        tabs = pya.QTabWidget(self)
        for title, text in _TABS:
            tabs.addTab(self._label(text + "\n\n(not implemented yet)"), title)
        tabs.addTab(self._run_tab(), "Run")
        tabs.setCurrentIndex(len(_TABS))
        layout.addWidget(tabs)
        close = pya.QPushButton("Close", self)
        close.clicked += self.accept
        layout.addWidget(close)
        self.finished += self._on_finished

    def _label(self, text: str, parent=None) -> pya.QLabel:
        label = pya.QLabel(text, parent or self)
        label.wordWrap = True
        label.alignment = pya.Qt.AlignTop
        return label

    # --- Run tab --------------------------------------------------------------------------

    def _run_tab(self) -> pya.QWidget:
        page = pya.QWidget(self)
        layout = pya.QVBoxLayout(page)
        row = pya.QHBoxLayout()
        self._setup_text = self._label("", page)
        setup = pya.QPushButton("Set up engine…", page)
        setup.clicked += self._open_setup
        row.addWidget(self._setup_text, 1)
        row.addWidget(setup)
        layout.addLayout(row)
        layout.addWidget(pya.QLabel("Job (engine contract keys):", page))
        self._job = pya.QPlainTextEdit(json.dumps(_DEMO_JOB, indent=1), page)
        self._job.setMaximumHeight(110)
        layout.addWidget(self._job)
        self._phase = pya.QLabel("", page)
        layout.addWidget(self._phase)
        self._bar = pya.QProgressBar(page)
        self._bar.setRange(0, 1)
        layout.addWidget(self._bar)
        self._log = pya.QPlainTextEdit(page)
        self._log.readOnly = True
        layout.addWidget(self._log, 1)
        self._result = self._label("", page)
        self._result.textInteractionFlags = pya.Qt.TextSelectableByMouse
        layout.addWidget(self._result)
        row = pya.QHBoxLayout()
        self._run_button = pya.QPushButton("Run", page)
        self._run_button.clicked += self._start
        self._cancel_button = pya.QPushButton("Cancel", page)
        self._cancel_button.clicked += self._cancel
        self._cancel_button.enabled = False
        row.addStretch(1)
        row.addWidget(self._run_button)
        row.addWidget(self._cancel_button)
        layout.addLayout(row)
        self._show_setup()
        return page

    def _show_setup(self) -> None:
        status = engine.load_status()
        kl = "%s, its Python %d.%d" % ((pya.Application.instance().version(),)
                                       + tuple(sys.version_info[:2]))
        if self._engine_ready(status):
            eng = "Engine %s: %s (Python %s, %s kernels)" % (
                status.get("engine_tag") or "(local)", status["engine_dir"],
                status["python_version"], "native" if status.get("native") else "Python")
        elif status.get("engine_installed"):
            eng = ("Engine %s installed, this plugin needs %s: run Set up engine."
                   % (status.get("engine_tag"), engine.load_lock()["tag"]))
        else:
            found = engine.find_python()
            if found is None:
                eng = ("Engine not set up; no Python %d.%d–%d.%d on PATH."
                       % (engine.MIN_VERSION + engine.MAX_VERSION))
            else:
                eng = "Engine not set up (Python %d.%d found: %s)." % (found[1] + (found[0],))
        self._setup_text.text = kl + "\n" + eng
        self._run_button.enabled = self._engine_ready(status) and self._run is None

    @staticmethod
    def _engine_ready(status: dict) -> bool:
        return engine.engine_current(status) and os.path.isfile(engine.venv_python())

    def _open_setup(self) -> None:
        from alda_placer.setup_dialog import SetupDialog
        SetupDialog(self).exec_()
        self._show_setup()

    def _start(self) -> None:
        try:
            job = json.loads(self._job.toPlainText())
        except ValueError as e:
            self._log.appendPlainText("Job is not valid JSON: %s" % e)
            return
        self._log.clear()
        self._result.text = ""
        self._run = runner.EngineRun(engine.load_status()["engine_dir"], job)
        self._log.appendPlainText("Run folder: %s" % self._run.dir)
        self._phase.text = "starting…"
        self._bar.setRange(0, 0)
        self._run_button.enabled = False
        self._cancel_button.enabled = True
        self._timer.start()

    def _cancel(self) -> None:
        if self._run is not None:
            self._run.cancel()
            self._log.appendPlainText("Cancelled.")

    def _on_finished(self, _result) -> None:
        self._timer.stop()
        if self._run is not None:
            self._run.cancel()

    def _poll(self) -> None:
        for line in self._run.lines():
            event = runner.parse(line)
            if event is None:
                self._log.appendPlainText(line)
            else:
                self._event(event)
        code = self._run.returncode()
        if code is None:
            return
        self._timer.stop()
        self._bar.setRange(0, 1)
        self._bar.value = 1 if code == 0 else 0
        if code == 0:
            self._phase.text = "done"
        elif code == 2:
            self._phase.text = "job rejected by the engine (exit 2, see the log)"
        elif code < 0:
            self._phase.text = "cancelled"
        else:
            self._phase.text = "failed (exit %d)" % code
        self._run = None
        self._cancel_button.enabled = False
        self._show_setup()

    def _event(self, ev: dict) -> None:
        kind = ev["event"]
        log = self._log.appendPlainText
        if kind == "run_start":
            log("Run: netlist %s, PDK %s" % (ev.get("netlist") or "(random)", ev.get("pdk")))
        elif kind == "stage":
            name = ev["name"]
            if ev["status"] == "start":
                self._phase.text = name + "…"
                self._bar.setRange(0, 0)
            elif ev["status"] == "done":
                log("%s done in %.1f s" % (name, ev["elapsed_s"]))
            else:
                log("%s failed: %s" % (name, ev.get("msg", "")))
        elif kind == "progress":
            self._bar.setRange(0, ev["total"])
            self._bar.value = ev["done"]
            eta = runner.eta_s(ev)
            self._phase.text = "%s %d / %d%s" % (
                ev["phase"], ev["done"], ev["total"],
                "" if eta is None else ", about %.0f s left" % eta)
        elif kind == "log":
            log("[%s] %s" % (ev["level"], ev["msg"]))
        elif kind == "saved":
            log("saved %s" % ev["path"])
        elif kind == "run_result":
            log("run %s: %s, cost %s" % (ev["run_id"], ev["status"], ev.get("cost")))
        elif kind == "result":
            self._result.text = "Result: %s\nGDS: %s\nCost %s, %.1f s" % (
                ev["path"], ev.get("gds") or "-", ev.get("cost"), ev["elapsed_s"])
        elif kind == "error":
            log(ev.get("traceback", ""))
            self._result.text = "Error: %s" % ev["msg"]
