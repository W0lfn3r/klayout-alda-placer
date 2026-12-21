"""Placer window: three numbered steps top to bottom (Netlist, PDK, Placement), one status area
and the Place button. The engine setup opens by itself when the engine is missing or this
plugin pins a newer engine release. One engine process at a time; inputs are kept in
settings.json."""
from __future__ import annotations

import os

import pya

from alda_placer import __version__, engine, options, placement, runner
from alda_placer.run_panel import RunPanel, guarded, wrapping_label
from alda_placer.runs_page import CONFIRM_VIEWS
from alda_placer.steps import DevicesWindow, NetlistStep, PdkStep, result_of, stage_done

_POLL_MS = 100


class PlacerDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer %s" % __version__
        self.resize(720, 560)
        self.settings = engine.load_settings()
        self.detected_pdk = None
        self.subckts = []               # of the last read netlist
        self.read_top = ""              # its top, as the engine chose it
        self._busy = False
        self._devices_path = None
        self._options_run = None        # the engine listing its options (options.command)
        self._options_lines, self._options_dir = [], ""
        self._options_timer = pya.QTimer(self)
        self._options_timer.interval = _POLL_MS
        self._options_timer.timeout += self._poll_options
        layout = pya.QVBoxLayout(self)
        self._netlist = NetlistStep(self, self)
        self._pdk = PdkStep(self, self)
        self._placement = placement.PlacementStep(self.settings, self.job, self.changed, self)
        for step in (self._netlist, self._pdk, self._placement):
            layout.addWidget(step)
        self._result = wrapping_label("", self)
        layout.addWidget(self._result)
        self._open_all = pya.QPushButton("", self)
        self._open_all.toolTip = "open the GDS of every placed run of the exhaustive mode, each in a new view"
        self._open_all.visible = False
        self._open_all.clicked += self._open_all_placed
        layout.addWidget(self._open_all, 0, pya.Qt.AlignLeft)
        self._placed_extra = []         # (title, gds) the button opens
        self._gds_pdk = ""
        self._sent_runs = 1             # runs of the last Place (the engine merges the same ones)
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

    def netlist(self) -> str:
        return self._netlist.values()["netlist"]

    def job_inputs(self) -> dict:
        """The job keys of the netlist and PDK steps."""
        n, p = self._netlist.values(), self._pdk.values()
        job = {"netlist": n["netlist"], "top": n["top"], "params": self._netlist.job_params(), "pdk": p["pdk"]}
        return {k: v for k, v in job.items() if v}

    def job(self) -> dict:
        """The whole job Place sends: the placement keys, the netlist and PDK keys, then Other
        keys (JSON); ValueError when those are no JSON object."""
        return {**self._placement.job(), **self.job_inputs(), **self._placement.extra_job()}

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
        stale = self._placement.stale()
        self._hint.text = ("Install the engine first (Engine…)" if not ready else
                           "Placement → Advanced… names subckts the netlist does not have: %s"
                           % ", ".join(stale) if stale else "")
        self._engine_button.enabled = idle
        self._place.enabled = idle and ready and not stale

    def netlist_read(self, path) -> None:
        """A read ended: path of its JSON (devices, sizes), None if it failed or there is none."""
        self._devices_path = path
        self._pdk.reload_names()
        if path:
            self._devices.load(path)
        self._placement.set_subckts([s for s in self.subckts if s != self.read_top] if path else None)
        self._placement.set_netlist_size(len(self.subckts) if path else 1,
                                         self._devices.table.rowCount if path else 0,
                                         bool(engine.load_status().get("native")))
        self.changed()

    def reread(self) -> None:
        """After the PDK choice changed: read the netlist again with it."""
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
        s.pop("pdk_root", None)             # 0.5.0's PDK root and rule extraction
        s.pop("extract", None)
        self.settings = s
        engine.save_settings(s)

    # --- engine ---------------------------------------------------------------------------------

    @guarded
    def _first_look(self) -> None:
        """At opening: the setup when the engine is missing or outdated, else read the netlist."""
        if not self.engine_ready():
            self._open_setup()
            return
        self._load_options()
        if self.netlist():
            self._netlist.read()

    @guarded
    def _open_setup(self) -> None:
        if not self.idle():
            return
        from alda_placer.setup_dialog import SetupDialog
        self._stop_options()                # the engine may change under it
        SetupDialog(self).exec_()
        self._pdk.reload_names()
        self._load_options()
        self.changed()
        if self.engine_ready() and self.netlist():
            self._netlist.read()

    def _load_options(self) -> None:
        """The engine's option list for the Advanced… window: cached, else asked in the background."""
        self._stop_options()
        if not self.engine_ready():
            self._placement.set_options(None, "the engine is not installed")
            return
        data = options.cached(self.engine_dir())
        if data is not None:
            self._placement.set_options(data, None)
            return
        self._placement.set_options(None, None)
        self._options_lines = []
        self._options_dir = self.engine_dir()
        self._options_run = runner.Process(options.command(self._options_dir))
        self._options_timer.start()

    @guarded
    def _poll_options(self) -> None:
        self._options_lines += self._options_run.lines()
        code = self._options_run.returncode()
        if code is None:
            return
        self._stop_options()
        try:
            data = options.parse(self._options_lines)
            options.save(self._options_dir, data)
        except (ValueError, OSError) as e:
            self._placement.set_options(None, "main.py --describe-options (exit %d): %s" % (code, e))
            return
        self._placement.set_options(data, None)

    def _stop_options(self) -> None:
        self._options_timer.stop()
        if self._options_run is not None:
            self._options_run.cancel()
            self._options_run = None

    # --- Place ----------------------------------------------------------------------------------

    @guarded
    def _start(self) -> None:
        try:
            job = self.job()
        except ValueError as e:
            pya.QMessageBox.warning(self, "ALDA Placer", "Other keys (JSON) in Placement → Advanced… "
                                    "are not a JSON object: %s" % e)
            return
        if not self.can_start():
            return
        job = self.job()                    # the setup window may have changed the engine
        views = len(job.get("top_runs") or [None])
        self._sent_runs = views
        if "gds" in job and views > CONFIRM_VIEWS and pya.QMessageBox.question(
                self, "ALDA Placer", "%d runs: KLayout opens %d views. Place?" % (views, views),
                pya.QMessageBox.Yes | pya.QMessageBox.No) != pya.QMessageBox.Yes:
            return
        self.panel.clear()
        self._result.text = ""
        self._open_all.visible = False
        self.start(runner.EngineRun(self.engine_dir(), job), self._run_done)

    @guarded
    def _run_done(self, code: int, events: list) -> None:
        res = result_of(events)
        if code != 0 or not res:
            return                          # the status line says why; the log has the rest
        self._gds_pdk = stage_done(events, "generate").get("pdk", "")
        entries = res.get("runs") or []
        extra = [(p["run_id"], p["gds"]) for e in entries for p in e.get("placed", []) if not p["is_best"]]
        if len(entries) > 1:
            lines = ["<b>Placed</b> %d runs in %.1f s" % (len(entries), res["elapsed_s"])]
            for e in entries:
                lines.append("%s: cost %s" % (_html(e["label"]), "%.2f" % e["cost"] if e.get("cost") is not None
                                                else "-"))
                if e.get("gds"):
                    self._open(e["gds"], e["label"])
            if any(e.get("gds") for e in entries):
                lines.append("GDS of each run opened in its own view, named by the run.")
        else:
            text = placement.summary(events, res.get("path"))
            lines = ["<b>Placed</b> in %.1f s" % res["elapsed_s"]] + _html_lines(text)
            if res.get("gds"):
                note = self._open(res["gds"], "")
                lines.append("GDS opened in a new view: %s%s" % (_html(res["gds"]), " (%s)" % _html(note) if note else ""))
        if entries and self._sent_runs > len(entries):
            gone = self._sent_runs - len(entries)
            lines.insert(1, "%d run%s the same as another: placed once (Log… lists them)."
                         % (gone, " was" if gone == 1 else "s were"))
        if not res.get("gds") and self._placement.gds.checked:
            lines.append("No GDS written (Log… says why).")
        self._placed_extra = extra
        self._open_all.text = "Open all placed runs (%d)" % len(extra)
        self._open_all.visible = bool(extra)
        self._result.text = "<br>".join(lines)
        self._result.toolTip = res["path"]

    def _open(self, gds: str, title: str) -> str:
        pdk = self._gds_pdk
        return placement.open_gds(gds, pdk, self._pdk.user_lyp(pdk), self.engine_dir(), title)

    @guarded
    def _open_all_placed(self) -> None:
        for title, gds in self._placed_extra:
            self._open(gds, title)
        self._open_all.visible = False

    @guarded
    def _on_finished(self, _result) -> None:
        self._save_settings()
        self._stop_options()
        self.panel.stop()
        self._devices.close()


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _html_lines(text: str) -> list:
    return [_html(line) for line in text.splitlines() if line]


def _engine_ready(status: dict) -> bool:
    return engine.engine_current(status) and os.path.isfile(engine.venv_python())
