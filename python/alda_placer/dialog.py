"""Placer window: three numbered steps top to bottom (Netlist, PDK, Placement), one status area
and the Place button. The engine setup opens by itself when the engine is missing or this
plugin pins a newer engine release. One engine process at a time; inputs are kept in
settings.json."""
from __future__ import annotations

import json
import os

import pya

from alda_placer import __version__, engine, pdks, placement, runner
from alda_placer.run_panel import RunPanel, guarded, wrapping_label
from alda_placer.steps import DevicesWindow, NetlistStep, PdkStep, result_of, stage_done


class PlacerDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer %s" % __version__
        self.resize(720, 560)
        self.settings = engine.load_settings()
        self.detected_pdk = None
        self.subckts = []               # of the last read netlist
        self.rules_needed = False       # the last read failed for want of PDK rules
        self._busy = False
        self._devices_path = None
        layout = pya.QVBoxLayout(self)
        self._netlist = NetlistStep(self, self)
        self._pdk = PdkStep(self, self)
        self._placement = placement.PlacementStep(self.settings, self)
        for step in (self._netlist, self._pdk, self._placement):
            layout.addWidget(step)
        self._result = wrapping_label("", self)
        layout.addWidget(self._result)
        layout.addStretch(1)
        self.panel = RunPanel(self)
        layout.addWidget(self.panel)

        row = pya.QHBoxLayout()
        self._engine_button = pya.QPushButton("Engine…", self)
        self._engine_button.toolTip = "the placement engine: version, reinstall (not while something runs)"
        self._engine_button.clicked += self._open_setup
        row.addWidget(self._engine_button)
        self._log_button = pya.QPushButton("Log…", self)
        self._log_button.toolTip = "the log of the last run in its own window, with its file and folder"
        self._log_button.clicked += self.panel.show_log
        row.addWidget(self._log_button)
        row.addStretch(1)
        self._hint = pya.QLabel("", self)
        row.addWidget(self._hint)
        self._place = pya.QPushButton("Place", self)
        self._place.default = True
        self._place.minimumWidth = 110
        self._place.clicked += self._start
        row.addWidget(self._place)
        self._close_button = pya.QPushButton("Close", self)
        self._close_button.clicked += lambda: self.accept()     # clicked(checked): accept() takes none
        row.addWidget(self._close_button)
        layout.addLayout(row)

        self._devices = DevicesWindow(self)
        self.finished += self._on_finished
        self._startup = pya.QTimer(self)            # after the window is shown
        self._startup.singleShot = True
        self._startup.interval = 0
        self._startup.timeout += self._first_look
        self._startup.start()
        self.changed()

    # --- state shared with the steps ------------------------------------------------------------

    def engine_dir(self) -> str:
        return engine.load_status().get("engine_dir", "")

    def engine_ready(self) -> bool:
        return _engine_ready(engine.load_status())

    def env(self) -> dict:
        return engine.engine_env(self._pdk.values()["pdk_root"], _klayout_binary(), self._pdk.root_name())

    def pdk_root(self) -> str:
        return self._pdk.values()["pdk_root"]

    def netlist(self) -> str:
        return self._netlist.values()["netlist"]

    def job_inputs(self) -> dict:
        """The job keys of the netlist and PDK steps; pdk_root = the user's PDK folders."""
        n, p = self._netlist.values(), self._pdk.values()
        job = {"netlist": n["netlist"], "top": n["top"], "params": self._netlist.job_params(), "pdk": p["pdk"],
               "pdk_root": [engine.PDKS]}
        return {k: v for k, v in job.items() if v}

    def idle(self) -> bool:
        return not self._busy

    def can_start(self) -> bool:
        if not self.idle():
            return False
        if not self.engine_ready():
            self._open_setup()              # may start a read of the netlist: idle again?
            return self.engine_ready() and self.idle()
        return True

    def start(self, run, on_done) -> None:
        """Run one engine process in the status area; on_done(code, events) when it has ended."""
        self._busy = True
        self._save_settings()

        def done(code, events):
            self._busy = False
            on_done(code, events)
            self.changed()
        self.panel.start(run, done)
        self.changed()

    def changed(self) -> None:
        """Enable / disable what depends on the engine, a running process or the inputs."""
        ready, idle = self.engine_ready(), self.idle()
        self._netlist.refresh()
        self._pdk.refresh()
        if not ready:
            hint = "Install the engine first (Engine…)"
        elif self.rules_needed:
            hint = "Prepare the PDK rules first (step 2)"
        else:
            hint = ""
        self._hint.text = hint
        self._engine_button.enabled = idle
        self._place.enabled = idle and ready and not self.rules_needed

    def netlist_read(self, path) -> None:
        """A read ended: path of its JSON (devices, sizes), None if it failed or there is none."""
        self._devices_path = path
        self._pdk.reload_names()
        if path:
            self._devices.load(path)
        self._placement.set_netlist_size(len(self.subckts) if path else 1,
                                         self._devices.table.rowCount if path else 0,
                                         bool(engine.load_status().get("native")))
        self.changed()

    def reread(self) -> None:
        """After the PDK rules changed: read the netlist again (it may have failed for want of them)."""
        self._pdk.reload_names()
        self._netlist.read()

    @guarded
    def show_devices(self) -> None:
        if self._devices_path:
            self._devices.show()
            self._devices.raise_()

    def _save_settings(self) -> None:
        s = dict(self.settings)
        s.update(self._netlist.values())
        s.update(self._pdk.values())
        s["placement"] = self._placement.values()
        s["extra_job"] = self._placement.extra.toPlainText()
        s.pop("job", None)                  # C3's free job box
        self.settings = s
        engine.save_settings(s)

    # --- engine ---------------------------------------------------------------------------------

    @guarded
    def _first_look(self) -> None:
        """At opening: the setup when the engine is missing or outdated, else read the netlist."""
        if not self.engine_ready():
            self._open_setup()
        elif self.netlist():
            self._netlist.read()

    @guarded
    def _open_setup(self) -> None:
        if not self.idle():
            return
        from alda_placer.setup_dialog import SetupDialog
        SetupDialog(self).exec_()
        self._pdk.reload_names()
        self.changed()
        if self.engine_ready() and self.netlist():
            self._netlist.read()

    # --- Place ----------------------------------------------------------------------------------

    @guarded
    def _start(self) -> None:
        try:
            extra = self._placement.extra_job()
        except ValueError as e:
            pya.QMessageBox.warning(self, "ALDA Placer", "The extra job keys (Placement → Advanced…) "
                                    "are not a JSON object: %s" % e)
            return
        if not self.can_start():
            return
        job = {**self._placement.job(self._gds_possible()), **self.job_inputs(), **extra}
        self.panel.clear()
        self._result.text = ""
        self.start(runner.EngineRun(self.engine_dir(), job, self.env()), self._run_done)

    def _gds_possible(self) -> bool:
        """A GDS needs a PDK with PCells: not gpdk090 (the random netlist's), and a PDK root."""
        pdk = self._pdk.values()["pdk"] or self.detected_pdk or ""
        return bool(self.netlist() and pdk != pdks.GPDK090 and self._pdk.values()["pdk_root"])

    @guarded
    def _run_done(self, code: int, events: list) -> None:
        res = result_of(events)
        if code != 0 or not res:
            return                          # the status line says why; the log has the rest
        text = placement.summary(events, res.get("path"))
        lines = ["<b>Placed</b> in %.1f s" % res["elapsed_s"]] + _html_lines(text)
        if res.get("gds"):
            technology = ""
            with open(res["path"], encoding="utf-8") as f:
                technology = json.load(f).get("technology", "")
            note = placement.open_gds(res["gds"], stage_done(events, "generate").get("pdk", ""),
                                      self.engine_dir(), self._pdk.values()["pdk_root"], technology)
            lines.append("GDS opened in a new view: %s%s" % (_html(res["gds"]), " (%s)" % _html(note) if note else ""))
        elif self._placement.gds.checked:
            lines.append("No GDS: it needs a netlist, a PDK root and a PDK with PCells (not gpdk090).")
        self._result.text = "<br>".join(lines)
        self._result.toolTip = res["path"]

    @guarded
    def _on_finished(self, _result) -> None:
        self._save_settings()
        self.panel.stop()
        self._devices.close()


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _html_lines(text: str) -> list:
    return [_html(line) for line in text.splitlines() if line]


def _engine_ready(status: dict) -> bool:
    return engine.engine_current(status) and os.path.isfile(engine.venv_python())


def _klayout_binary() -> str:
    """This KLayout's executable, for the PDK's DRC decks ($KLAYOUT); "" if it is no klayout."""
    path = pya.QCoreApplication.applicationFilePath()
    return path if "klayout" in os.path.basename(path).lower() else ""
