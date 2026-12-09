"""Progress, phase / ETA, log and Cancel of one engine process at a time (Run, Netlist, PDK tabs)."""
from __future__ import annotations

import functools
import inspect
import sys
import traceback

import pya

from alda_placer import runner

_POLL_MS = 100
_PHASE_CHARS = 160          # the phase line shows the start of an error; the log has all of it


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


class RunPanel(pya.QWidget):
    """start(run, on_done): shows the run's events; on_done(code, events) when it has ended
    (code < 0: cancelled). The caller reads what it needs (result, stage fields) from events."""

    def __init__(self, parent=None, log_lines: int = 0):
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
        self._cancel.clicked += self.cancel
        self._cancel.enabled = False
        row.addWidget(self._phase, 1)
        row.addWidget(self._cancel)
        layout.addLayout(row)
        self._bar = pya.QProgressBar(self)
        self._bar.setRange(0, 1)
        layout.addWidget(self._bar)
        self._log = pya.QPlainTextEdit(self)
        self._log.readOnly = True
        if log_lines:
            self._log.setMaximumHeight(log_lines * self._log.fontMetrics().height() + 12)
        layout.addWidget(self._log, 1)

    def busy(self) -> bool:
        return self._run is not None

    def start(self, run, on_done) -> None:
        self._run, self._events, self._on_done = run, [], on_done
        self._log.appendPlainText("Run folder: %s" % run.dir)
        self._phase.text = "starting…"
        self._bar.setRange(0, 0)
        self._cancel.enabled = True
        self._timer.start()

    def clear(self) -> None:
        self._log.clear()
        self._phase.text = ""

    def say(self, text: str) -> None:
        self._log.appendPlainText(text)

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

    def _poll(self) -> None:
        # An exception escaping a Qt timer slot aborts KLayout (signal 6): never let one out.
        try:
            self._poll_once()
        except Exception:
            self._timer.stop()
            self._run, self._on_done = None, None
            self._cancel.enabled = False
            self._phase.text = "internal error (see the log)"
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
        self._bar.setRange(0, 1)
        self._bar.value = 1 if code == 0 else 0
        if code == 0:
            self._phase.text = "done"
        elif code == 2:
            self._phase.text = "rejected by the engine (exit 2, see the log)"
        elif code < 0:
            self._phase.text = "cancelled"
        else:
            errors = [e["msg"] for e in self._events if e["event"] == "error"]
            first = errors[-1].splitlines()[0] if errors else ""
            self._phase.text = ("failed: %s" % (first[:_PHASE_CHARS] + ("…" if len(first) > _PHASE_CHARS else ""))
                                if errors else "failed (exit %d)" % code)
        self._run = None
        self._cancel.enabled = False
        on_done, self._on_done = self._on_done, None
        on_done(code, self._events)

    def _event(self, ev: dict) -> None:
        kind = ev["event"]
        if kind == "stage":
            if ev["status"] == "start":
                self._phase.text = ev["name"] + "…"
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
