"""Progress, phase / ETA, log and Cancel of one engine process at a time: the status area at the
bottom of the placer window. Progress bar and Cancel show only while a process runs; the log is a
separate window (the Log… button) that also writes each run's log.txt into its run folder."""
from __future__ import annotations

import functools
import inspect
import os
import sys
import traceback

import pya

from alda_placer import __version__, runner

_POLL_MS = 100
_PHASE_CHARS = 160          # the phase line shows the start of an error; the log has all of it
GUIDE_URL = "https://github.com/W0lfn3r/klayout-alda-placer/blob/v%s/docs/guide/%s"
HELP = {"steps": "steps.md", "netlist": "steps.md#1-netlist", "pdk": "steps.md#2-pdk",
        "placement": "steps.md#3-placement", "advanced": "advanced.md", "setup": "setup.md#the-engine"}


def guarded(method):
    """A Qt slot that never lets an exception out: one escaping a pya slot aborts KLayout
    (signal 6). The traceback goes to a warning box and stderr. Keeps the method's own
    argument count, since pya passes a signal's arguments only to slots that take them."""
    n = len(inspect.signature(method).parameters) - 1        # without self

    def call(self, *args):
        try:
            return method(self, *args)
        except Exception:
            text = traceback.format_exc()
            sys.stderr.write(text)
            pya.QMessageBox.warning(self, "ALDA Placer: internal error", text)

    # pya counts a slot's declared parameters (a *args slot gets none): declare exactly n.
    if n == 0:
        def slot(self):
            return call(self)
    elif n == 1:
        def slot(self, a):
            return call(self, a)
    elif n == 2:
        def slot(self, a, b):
            return call(self, a, b)
    else:
        raise TypeError("guarded: %s takes %d arguments, at most 2" % (method.__name__, n))
    return functools.update_wrapper(slot, method)


def wrapping_label(text: str, parent) -> pya.QLabel:
    """A label that wraps and never widens the window (long paths, errors)."""
    label = pya.QLabel(text, parent)
    label.wordWrap = True
    label.alignment = pya.Qt.AlignTop | pya.Qt.AlignLeft
    label.textInteractionFlags = pya.Qt.TextSelectableByMouse
    label.setSizePolicy(pya.QSizePolicy.Ignored, pya.QSizePolicy.Preferred)
    return label


def form_layout(parent=None) -> pya.QFormLayout:
    """A form with labels on the left and fields that take the width (macOS centres both)."""
    form = pya.QFormLayout(parent) if parent is not None else pya.QFormLayout()
    form.fieldGrowthPolicy = pya.QFormLayout.AllNonFixedFieldsGrow
    form.labelAlignment = pya.Qt.AlignLeft | pya.Qt.AlignVCenter
    form.formAlignment = pya.Qt.AlignLeft | pya.Qt.AlignTop
    return form


def row_widget(parent) -> tuple:
    """A widget holding an HBox, for QFormLayout.addRow: a bare layout passed there is not kept by
    pya, so its widgets lost their place and piled up in the top-left corner."""
    box = pya.QWidget(parent)
    row = pya.QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    return box, row


def path_row(parent, edit: pya.QLineEdit, on_browse) -> pya.QWidget:
    box, row = row_widget(parent)
    row.addWidget(edit, 1)
    browse = pya.QPushButton("Browse…", box)
    browse.autoDefault = False
    browse.clicked += on_browse
    row.addWidget(browse)
    return box


def fold_button(parent, text: str, widget: pya.QWidget, on_toggle=None) -> pya.QPushButton:
    """A native push button that shows / hides widget (folded at start); non-checkable so macOS
    keeps the normal neutral rounded button style instead of painting it primary blue."""
    button = pya.QPushButton(text + " ▸", parent)
    button.autoDefault = False
    widget.visible = False

    def toggle():
        on = not widget.visible
        widget.visible = on
        button.text = text + (" ▾" if on else " ▸")
        if on_toggle is not None:
            on_toggle(on)
    button.clicked += toggle
    return button


class LogWindow(pya.QDialog):
    """The log in its own window (not modal). Every line also goes to a text file (set_file), which
    Open log file / Open folder show in the system's own programs, so anyone can find it later."""

    def __init__(self, parent=None, title: str = "ALDA Placer: log"):
        super().__init__(parent)
        self.windowTitle = title
        self.resize(760, 460)
        self._path = ""
        self._file = None
        layout = pya.QVBoxLayout(self)
        self._where = wrapping_label("No log file yet: it is written once something runs.", self)
        layout.addWidget(self._where)
        self._text = pya.QPlainTextEdit(self)
        self._text.readOnly = True
        self._text.setFont(pya.QFontDatabase.systemFont(pya.QFontDatabase.FixedFont))
        layout.addWidget(self._text, 1)
        row = pya.QHBoxLayout()
        self._open_file = pya.QPushButton("Open log file", self)
        self._open_file.autoDefault = False
        self._open_file.toolTip = "open log.txt in the system's text editor"
        self._open_file.clicked += self._show_file
        self._open_dir = pya.QPushButton("Open folder", self)
        self._open_dir.autoDefault = False
        self._open_dir.toolTip = "the folder of this run: job, log, results"
        self._open_dir.clicked += self._show_dir
        self._copy = pya.QPushButton("Copy path", self)
        self._copy.autoDefault = False
        self._copy.clicked += self._copy_path
        self._buttons = (self._open_file, self._open_dir, self._copy)
        self._close = pya.QPushButton("Close", self)
        self._close.autoDefault = False
        self._close.clicked += lambda: self.hide()     # clicked(checked): hide() takes none
        for b in self._buttons:
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self._close)
        layout.addLayout(row)
        self._enable()

    def set_file(self, path: str, mode: str = "a") -> None:
        """Lines from now on also go to path (its folder is created); mode "a" shows what the file
        already holds, "w" starts it empty."""
        self.close_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if mode == "a" and os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                self._text.setPlainText(f.read().rstrip("\n"))
        self._file = open(path, mode, encoding="utf-8", buffering=1)
        self._path = path
        self._where.text = "Log file: %s" % path
        self._enable()

    def close_file(self) -> None:
        if self._file is not None:
            self._file.close()
            self._file = None

    def append(self, text: str) -> None:
        self._text.appendPlainText(text)
        if self._file is not None:
            self._file.write(text + "\n")

    def clear(self) -> None:
        self._text.clear()

    def popup(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _enable(self) -> None:
        for b in self._buttons:
            b.enabled = bool(self._path)

    @guarded
    def _show_file(self) -> None:
        _open_path(self._path)

    @guarded
    def _show_dir(self) -> None:
        _open_path(os.path.dirname(self._path))

    @guarded
    def _copy_path(self) -> None:
        pya.QApplication.clipboard().setText(self._path)


def _open_path(path: str) -> None:
    """A file or folder in the system's own program (text editor, Finder / Explorer / file manager)."""
    if path and os.path.exists(path):
        pya.QDesktopServices.openUrl(pya.QUrl.fromLocalFile(path))


def help_url(page: str) -> str:
    """The guide page of a ? button, on the tag of this plugin version."""
    return GUIDE_URL % (__version__, HELP[page])


def _open_url(url: str) -> None:
    pya.QDesktopServices.openUrl(pya.QUrl(url))


class HelpButton(pya.QPushButton):
    """Help: opens the guide page of its window (HELP) in the browser."""

    def __init__(self, page: str, parent, label: str = "Help"):
        super().__init__(label, parent)
        self.page = page
        self.autoDefault = False
        self.toolTip = "Open the user guide in the browser"
        self.clicked += self._open

    @guarded
    def _open(self) -> None:
        _open_url(help_url(self.page))


class RunPanel(pya.QWidget):
    """start(run, on_done): shows the run's events; on_done(code, events) when it has ended
    (code < 0: cancelled). The caller reads what it needs (result, stage fields) from events."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._run = None
        self._events = []
        self._on_done = None
        self._timer = pya.QTimer(self)
        self._timer.interval = _POLL_MS
        self._timer.timeout += self._poll
        layout = pya.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = pya.QHBoxLayout()
        self._phase = wrapping_label("", self)
        self._cancel = pya.QPushButton("Cancel", self)
        self._cancel.autoDefault = False
        self._cancel.clicked += self.cancel
        self._cancel.visible = False
        row.addWidget(self._phase, 1)
        row.addWidget(self._cancel)
        layout.addLayout(row)
        self._bar = pya.QProgressBar(self)
        self._bar.setRange(0, 1)
        self._bar.visible = False
        layout.addWidget(self._bar)
        self.log = LogWindow(self.window())

    @guarded
    def show_log(self) -> None:
        self.log.popup()

    def busy(self) -> bool:
        return self._run is not None

    def start(self, run, on_done) -> None:
        self._run, self._events, self._on_done = run, [], on_done
        self.log.set_file(os.path.join(run.dir, "log.txt"))
        self.say("Run folder: %s" % run.dir)
        self._phase.text = "Starting…"
        self._bar.setRange(0, 0)
        self._bar.visible = True
        self._cancel.visible = True
        self._timer.start()

    def clear(self) -> None:
        self.log.clear()
        self._phase.text = ""

    def note(self, text: str) -> None:
        """The one-line status (idle hints, last outcome)."""
        self._phase.text = text

    def say(self, text: str) -> None:
        self.log.append(text)

    def tell(self, text: str) -> None:
        """A hint for both the status line and the log."""
        self.note(text)
        self.say(text)

    @guarded
    def cancel(self) -> None:
        if self._run is not None:
            self._run.cancel()
            self.say("Cancelled.")

    def stop(self) -> None:
        """Dialog closes: kill the process, no on_done."""
        self._timer.stop()
        if self._run is not None:
            self._run.cancel()
            self._run = None
        self.log.close_file()
        self.log.hide()

    def _poll(self) -> None:
        # An exception escaping a Qt timer slot aborts KLayout (signal 6): never let one out.
        try:
            self._poll_once()
        except Exception:
            self._timer.stop()
            self._run, self._on_done = None, None
            self._cancel.visible = False
            self._bar.visible = False
            self._phase.text = "⚠ Internal error: see Log…"
            self.say(traceback.format_exc())

    def _poll_once(self) -> None:
        for line in self._run.lines():
            event = runner.parse(line)
            if event is None:
                self.say(line)
            else:
                self._events.append(event)
                self._event(event)
        code = self._run.returncode()
        if code is None:
            return
        self._timer.stop()
        self._bar.visible = False
        if code == 0:
            self._phase.text = "✓ Done"
        elif code == 2:
            self._phase.text = "⚠ Rejected by the engine: see Log…"
        elif code < 0:
            self._phase.text = "Cancelled"
        else:
            errors = [e["msg"] for e in self._events if e["event"] == "error"]
            first = errors[-1].splitlines()[0] if errors else ""
            self._phase.text = ("⚠ Failed: %s" % (first[:_PHASE_CHARS] + ("…" if len(first) > _PHASE_CHARS else ""))
                                if errors else "⚠ Failed (exit %d): see Log…" % code)
        self.say("— %s" % self._phase.text)
        self._run = None
        self._cancel.visible = False
        on_done, self._on_done = self._on_done, None
        on_done(code, self._events)

    def _event(self, ev: dict) -> None:
        kind = ev["event"]
        if kind == "stage":
            if ev["status"] == "start":
                self._phase.text = "Running: %s…" % ev["name"]
                self._bar.setRange(0, 0)
            elif ev["status"] == "done":
                self.say("%s done in %.1f s" % (ev["name"], ev["elapsed_s"]))
            else:
                self.say("%s failed: %s" % (ev["name"], ev.get("msg", "")))
        elif kind == "progress":
            self._bar.setRange(0, ev["total"])
            self._bar.value = ev["done"]
            eta = runner.eta_s(ev)
            self._phase.text = "%s %d / %d%s" % (
                ev["phase"], ev["done"], ev["total"],
                "" if eta is None else ", about %s left" % duration(eta))
        elif kind == "log":
            self.say("[%s] %s" % (ev["level"], ev["msg"]))
        elif kind == "saved":
            self.say("saved %s" % ev["path"])
        elif kind == "run_result":
            self.say("run %s: %s, cost %s" % (ev["run_id"], ev["status"], ev.get("cost")))
        elif kind == "error":
            self.say(ev.get("traceback", ""))
            self.say("Error: %s" % ev["msg"])


def duration(seconds: float) -> str:
    if seconds < 90:
        return "%.0f s" % seconds
    if seconds < 5400:
        return "%.0f min" % (seconds / 60)
    return "%.1f h" % (seconds / 3600)
