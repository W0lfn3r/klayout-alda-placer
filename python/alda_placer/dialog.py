"""Modeless placer window: unified Netlist & PDK step, Placement step, inline warning banner,
result summary, status area and Place button. The engine setup opens by itself when the engine is
missing or this plugin pins a newer engine release. One engine process at a time; inputs are kept
in settings.json."""
from __future__ import annotations

import os

import pya

from alda_placer import __version__, engine, options, placement, runner
from alda_placer.run_panel import HelpButton, RunPanel, guarded, wrapping_label
from alda_placer.runs_page import CONFIRM_VIEWS
from alda_placer.steps import DevicesWindow, NetlistStep, result_of, stage_done

_POLL_MS = 100


class PlacerDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer %s" % __version__
        self.resize(660, 440)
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

        # Inline top warning banner (engine missing/outdated or stale subcircuits)
        self._banner = pya.QFrame(self)
        self._banner.frameShape = pya.QFrame.StyledPanel
        self._banner.visible = False
        b_row = pya.QHBoxLayout(self._banner)
        b_row.setContentsMargins(10, 6, 10, 6)
        self._banner_text = wrapping_label("", self._banner)
        self._banner_text.styleSheet = "color: #d9822b;"
        b_row.addWidget(self._banner_text, 1)
        self._banner_action = pya.QPushButton("", self._banner)
        self._banner_action.autoDefault = False
        self._banner_action.clicked += self._on_banner_action
        b_row.addWidget(self._banner_action)
        self._banner_kind = ""
        layout.addWidget(self._banner)

        self._netlist = NetlistStep(self, self)
        self._pdk = self._netlist       # unified Netlist & PDK step
        self._placement = placement.PlacementStep(self.settings, self.job, self.changed, self)
        layout.addWidget(self._netlist)
        layout.addWidget(self._placement)

        self._result = wrapping_label("", self)
        self._result.visible = False
        layout.addWidget(self._result)
        self._open_all = pya.QPushButton("", self)
        self._open_all.autoDefault = False
        self._open_all.toolTip = "open the GDS of every placed run of the exhaustive mode, each in a new view"
        self._open_all.visible = False
        self._open_all.clicked += self._open_all_placed
        layout.addWidget(self._open_all, 0, pya.Qt.AlignLeft)
        self._placed_extra = []         # (title, gds) the button opens
        self._gds_pdk = ""
        self._sent_runs = 1             # runs of the last Place (the engine merges the same ones)

        self.panel = RunPanel(self)
        layout.addWidget(self.panel)
        layout.addStretch(1)

        row = pya.QHBoxLayout()
        self._engine_button = pya.QPushButton("Engine…", self)
        self._engine_button.autoDefault = False
        self._engine_button.toolTip = "Placement engine version, status and reinstall"
        self._engine_button.clicked += self._open_setup
        row.addWidget(self._engine_button)
        self._log_button = pya.QPushButton("Log…", self)
        self._log_button.autoDefault = False
        self._log_button.toolTip = "Log of the last run in its own window, with its file and folder"
        self._log_button.clicked += self.panel.show_log
        row.addWidget(self._log_button)
        self.help_button = HelpButton("steps", self)
        row.addWidget(self.help_button)
        row.addStretch(1)
        self._hint = pya.QLabel("", self)
        self._hint.visible = False
        row.addWidget(self._hint)
        self._close_button = pya.QPushButton("Close", self)
        self._close_button.autoDefault = False
        self._close_button.clicked += lambda: self.accept()     # clicked(checked): accept() takes none
        row.addWidget(self._close_button)
        self._place = pya.QPushButton("Place", self)
        self._place.default = True
        self._place.minimumWidth = 100
        self._place.clicked += self._start
        row.addWidget(self._place)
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
        """The job keys of the netlist and PDK step."""
        n, p = self._netlist.values(), self._netlist.pdk_values()
        job = {"netlist": n["netlist"], "top": n["top"], "params": self._netlist.job_params(), "pdk": p["pdk"]}
        return {k: v for k, v in job.items() if v}

    def job(self) -> dict:
        """The whole job Place sends: the placement keys, the netlist and PDK keys, then Other
        keys (JSON); ValueError when those are no JSON object."""
        return {**self._placement.job(), **self.job_inputs(), **self._placement.extra_job()}

    def idle(self) -> bool:
        return not self._busy

    def fit_height(self) -> None:
        """Shrink back neatly after collapsing Options so no empty void remains."""
        w = self.width
        self.adjustSize()
        if self.width < w:
            self.resize(w, self.height)

    def can_start(self) -> bool:
        if not self.idle():
            return False
        if not self.engine_ready():
            self._open_setup()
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
        stale = self._placement.stale()
        if not ready:
            self._banner_kind = "engine"
            self._banner_text.text = "⚠ Install the placement engine to run netlist reads and placements."
            self._banner_action.text = "Install Engine…"
            self._banner_action.enabled = idle
            self._banner.visible = True
            self._hint.text = "Install the engine first (Engine…)"
        elif stale:
            self._banner_kind = "stale"
            self._banner_text.text = ("⚠ Advanced settings name subcircuits missing from this netlist: %s"
                                      % ", ".join(stale))
            self._banner_action.text = "Open Advanced…"
            self._banner_action.enabled = idle
            self._banner.visible = True
            self._hint.text = self._banner_text.text
        else:
            self._banner_kind = ""
            self._banner.visible = False
            self._hint.text = ""
        self._engine_button.enabled = idle
        self._place.enabled = idle and ready and not stale

    @guarded
    def _on_banner_action(self) -> None:
        if self._banner_kind == "engine":
            self._open_setup()
        elif self._banner_kind == "stale":
            self._placement._open_advanced()

    def netlist_read(self, path) -> None:
        """A read ended: path of its JSON (devices, sizes), None if it failed or there is none."""
        self._devices_path = path
        self._netlist.reload_names()
        if path:
            self._devices.load(path, self.netlist())
        self._placement.set_subckts([s for s in self.subckts if s != self.read_top] if path else None)
        self._placement.set_netlist_size(len(self.subckts) if path else 1,
                                         self._devices.table.rowCount if path else 0,
                                         bool(engine.load_status().get("native")))
        self.changed()

    def reread(self) -> None:
        """After the PDK choice changed: read the netlist again with it."""
        self._netlist.read()

    @guarded
    def run_demo(self) -> None:
        """Triggered by the empty-state 'Try demo netlist' link."""
        self._start()

    @guarded
    def show_devices(self) -> None:
        if self._devices_path:
            self._devices.show()
            self._devices.raise_()
            self._devices.activateWindow()

    def _save_settings(self) -> None:
        s = dict(self.settings)
        s.update(self._netlist.values())
        s.update(self._netlist.pdk_values())
        s["placement"] = self._placement.values()
        s["extra_job"] = self._placement.extra.toPlainText()
        s.pop("job", None)
        s.pop("pdk_root", None)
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
        self._stop_options()
        SetupDialog(self).exec_()
        self._netlist.reload_names()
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
        job = self.job()
        views = len(job.get("top_runs") or [None])
        self._sent_runs = views
        if "gds" in job and views > CONFIRM_VIEWS and pya.QMessageBox.question(
                self, "ALDA Placer", "%d runs: KLayout opens %d views. Place?" % (views, views),
                pya.QMessageBox.Yes | pya.QMessageBox.No) != pya.QMessageBox.Yes:
            return
        self.panel.clear()
        self._result.text = ""
        self._result.visible = False
        self._open_all.visible = False
        self.start(runner.EngineRun(self.engine_dir(), job), self._run_done)

    @guarded
    def _run_done(self, code: int, events: list) -> None:
        res = result_of(events)
        if code != 0 or not res:
            return
        self._gds_pdk = stage_done(events, "generate").get("pdk", "")
        entries = res.get("runs") or []
        extra = [(p["run_id"], p["gds"]) for e in entries for p in e.get("placed", []) if not p["is_best"]]
        if len(entries) > 1:
            lines = ["<b>✓ Placed</b> %d runs in %.1f s" % (len(entries), res["elapsed_s"])]
            for e in entries:
                lines.append("%s: cost %s" % (_html(e["label"]), "%.2f" % e["cost"] if e.get("cost") is not None
                                                else "-"))
                if e.get("gds"):
                    self._open(e["gds"], e["label"])
            if any(e.get("gds") for e in entries):
                lines.append("GDS of each run opened in its own view, named by the run.")
        else:
            text = placement.summary(events, res.get("path"))
            lines = ["<b>✓ Placed</b> in %.1f s" % res["elapsed_s"]] + _html_lines(text)
            if res.get("gds"):
                note = self._open(res["gds"], "")
                lines.append("Opened %s%s" % (_html(os.path.basename(res["gds"])),
                                              " (%s)" % _html(note) if note else ""))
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
        self._result.toolTip = res.get("gds") or res["path"]
        self._result.visible = True
        self.panel.note("")                 # result block already shows ✓ Placed; avoid duplicate ✓ Done

    def _open(self, gds: str, title: str) -> str:
        pdk = self._gds_pdk
        return placement.open_gds(gds, pdk, self._netlist.user_lyp(pdk), self.engine_dir(), title)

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
