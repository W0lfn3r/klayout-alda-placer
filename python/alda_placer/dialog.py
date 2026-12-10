"""Placer dialog: Netlist, PDK, Devices, Placement tabs and the Run tab (engine setup, run,
summary, GDS opened in a new view). One engine process at a time; inputs are kept in
settings.json."""
from __future__ import annotations

import json
import os
import sys

import pya

from alda_placer import __version__, engine, pdks, placement, runner
from alda_placer.run_panel import RunPanel, guarded, wrapping_label
from alda_placer.tabs import DevicesTab, NetlistTab, PdkTab, result_of, stage_done

_EXTRA_HELP = ("Extra job keys (JSON object, engine contract), applied over the tabs — e.g. "
               '{"num_blocks": 20} for the random netlist, {"route": true}:')


class PlacerDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer %s" % __version__
        self.resize(820, 680)
        self.settings = engine.load_settings()
        self.detected_pdk = None
        self.subckts = []               # of the last Read netlist (generate stage)
        self._panel = None              # the RunPanel of the running process
        layout = pya.QVBoxLayout(self)
        self._tabs = pya.QTabWidget(self)
        self._devices = DevicesTab(self)
        self._netlist = NetlistTab(self, self._show_devices, self)
        self._pdk = PdkTab(self, self)
        self._tabs.addTab(self._netlist, "Netlist")
        self._tabs.addTab(self._pdk, "PDK")
        self._tabs.addTab(self._devices, "Devices")
        self._placement = placement.PlacementTab(self.settings, self)
        self._tabs.addTab(self._placement, "Placement")
        self._tabs.addTab(self._run_tab(), "Run")
        self._tabs.setCurrentIndex(0 if engine.engine_current(engine.load_status()) else 4)
        layout.addWidget(self._tabs)
        close = pya.QPushButton("Close", self)
        close.clicked += lambda: self.accept()     # clicked(checked): accept() takes no argument
        layout.addWidget(close)
        self.finished += self._on_finished
        self.changed()                  # Run / Read enabled only once the engine is set up

    # --- state shared with the tabs -------------------------------------------------------------

    def engine_dir(self) -> str:
        return engine.load_status().get("engine_dir", "")

    def env(self) -> dict:
        return engine.engine_env(self._pdk.values()["pdk_root"], _klayout_binary())

    def netlist(self) -> str:
        return self._netlist.values()["netlist"]

    def job_inputs(self) -> dict:
        """The job keys of the Netlist and PDK tabs; pdk_root = the user's PDK folders."""
        n, p = self._netlist.values(), self._pdk.values()
        job = {"netlist": n["netlist"], "top": n["top"], "params": n["params"], "pdk": p["pdk"],
               "pdk_root": [engine.PDKS]}
        return {k: v for k, v in job.items() if v}

    def idle(self) -> bool:
        return self._panel is None

    def can_start(self) -> bool:
        if not self.idle():
            return False
        if not _engine_ready(engine.load_status()):
            pya.QMessageBox.information(self, "ALDA Placer", "Set up the engine first (Run tab).")
            return False
        return True

    def start(self, panel: RunPanel, run, on_done) -> None:
        self._panel = panel
        self._save_settings()

        def done(code, events):
            self._panel = None
            on_done(code, events)
            self.changed()
        panel.start(run, done)
        self.changed()

    def changed(self) -> None:
        """Enable / disable what depends on the engine, a running process or the inputs."""
        ready = self.idle() and _engine_ready(engine.load_status())
        self._netlist.read_button.enabled = ready
        self._pdk.refresh()
        self._run_button.enabled = ready

    @guarded
    def _show_devices(self, path: str) -> None:
        self._devices.load(path)
        self._placement.set_netlist_size(len(self.subckts), self._devices.table.rowCount,
                                         bool(engine.load_status().get("native")))

    def _save_settings(self) -> None:
        s = dict(self.settings)
        s.update(self._netlist.values())
        s.update(self._pdk.values())
        s["placement"] = self._placement.values()
        s["extra_job"] = self._job.toPlainText()
        s.pop("job", None)                  # C3's free job box
        self.settings = s
        engine.save_settings(s)

    # --- Run tab --------------------------------------------------------------------------------

    def _run_tab(self) -> pya.QWidget:
        page = pya.QWidget(self)
        layout = pya.QVBoxLayout(page)
        row = pya.QHBoxLayout()
        self._setup_text = wrapping_label("", page)
        setup = pya.QPushButton("Set up engine…", page)
        setup.clicked += self._open_setup
        row.addWidget(self._setup_text, 1)
        row.addWidget(setup)
        layout.addLayout(row)
        layout.addWidget(wrapping_label(_EXTRA_HELP, page))
        self._job = pya.QPlainTextEdit(self.settings.get("extra_job") or "{}", page)
        self._job.setMaximumHeight(60)
        layout.addWidget(self._job)
        self._run_panel = RunPanel(page)
        layout.addWidget(self._run_panel, 1)
        self._result = wrapping_label("", page)
        layout.addWidget(self._result)
        row = pya.QHBoxLayout()
        self._run_button = pya.QPushButton("Run", page)
        self._run_button.clicked += self._start
        row.addStretch(1)
        row.addWidget(self._run_button)
        layout.addLayout(row)
        self._show_setup()
        return page

    def _show_setup(self) -> None:
        status = engine.load_status()
        kl = "%s, its Python %d.%d" % ((pya.Application.instance().version(),)
                                       + tuple(sys.version_info[:2]))
        if _engine_ready(status):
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

    @guarded
    def _open_setup(self) -> None:
        from alda_placer.setup_dialog import SetupDialog
        SetupDialog(self).exec_()
        self._show_setup()
        self.changed()

    @guarded
    def _start(self) -> None:
        try:
            job = json.loads(self._job.toPlainText())
        except ValueError as e:
            self._run_panel.say("Job is not valid JSON: %s" % e)
            return
        if not isinstance(job, dict):
            self._run_panel.say("Job must be a JSON object.")
            return
        if not self.can_start():
            return
        job = {**self._placement.job(self._gds_possible()), **self.job_inputs(), **job}
        self._run_panel.clear()
        self._result.text = ""
        self.start(self._run_panel, runner.EngineRun(self.engine_dir(), job, self.env()), self._run_done)

    def _gds_possible(self) -> bool:
        """A GDS needs a PDK with PCells: not gpdk090 (the random netlist's), and a PDK root."""
        pdk = self._pdk.values()["pdk"] or self.detected_pdk or ""
        if not self.netlist() or pdk == pdks.GPDK090 or not self._pdk.values()["pdk_root"]:
            return False
        return True

    @guarded
    def _run_done(self, code: int, events: list) -> None:
        res = result_of(events)
        if code != 0 or not res:
            self._show_setup()
            return
        text = placement.summary(events, res.get("path"))
        self._result.text = "%s\n%.1f s — %s" % (text, res["elapsed_s"], res["path"])
        if res.get("gds"):
            technology = ""
            with open(res["path"], encoding="utf-8") as f:
                technology = json.load(f).get("technology", "")
            note = placement.open_gds(res["gds"], stage_done(events, "generate").get("pdk", ""),
                                      self.engine_dir(), self._pdk.values()["pdk_root"], technology)
            self._run_panel.say("GDS opened: %s%s" % (res["gds"], "; " + note if note else ""))
        self._show_setup()

    @guarded
    def _on_finished(self, _result) -> None:
        self._save_settings()
        for panel in (self._netlist.panel, self._pdk.panel, self._run_panel):
            panel.stop()


def _engine_ready(status: dict) -> bool:
    return engine.engine_current(status) and os.path.isfile(engine.venv_python())


def _klayout_binary() -> str:
    """This KLayout's executable, for the PDK's DRC decks ($KLAYOUT); "" if it is no klayout."""
    path = pya.QCoreApplication.applicationFilePath()
    return path if "klayout" in os.path.basename(path).lower() else ""
