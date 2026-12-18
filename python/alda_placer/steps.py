"""Steps 1 and 2 of the placer window (netlist, PDK) and the devices window. Every engine call goes
through the contract (docs/engine_contract.md of the engine): main.py with `stop_after: generate`
reads the netlist.

The window owns the shared state (`ctx`): settings dict, engine folder, environment, the shared run
panel, and whether an engine process is running (one at a time).
"""
from __future__ import annotations

import json
import os

import pya

from alda_placer import engine, params, pdks, placement, runner
from alda_placer.run_panel import form_layout, guarded, wrapping_label

_AUTO = "(detect from the netlist)"
_label = wrapping_label


def _row_widget(parent) -> tuple:
    """A widget holding an HBox, for QFormLayout.addRow: a bare layout passed there is not kept by
    pya, so its widgets lost their place and piled up in the top-left corner."""
    box = pya.QWidget(parent)
    row = pya.QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    return box, row


def _path_row(parent, edit: pya.QLineEdit, on_browse) -> pya.QWidget:
    box, row = _row_widget(parent)
    row.addWidget(edit, 1)
    browse = pya.QPushButton("Browse…", box)
    browse.clicked += on_browse
    row.addWidget(browse)
    return box


def _fold_button(parent, text: str, widget: pya.QWidget) -> pya.QPushButton:
    """A toggle button that shows / hides widget (folded at start)."""
    button = pya.QPushButton(text + " ▸", parent)
    button.checkable = True
    widget.visible = False

    def toggled(on):
        widget.visible = on
        button.text = text + (" ▾" if on else " ▸")
    button.toggled += toggled
    return button


def result_of(events: list) -> dict:
    return next((e for e in reversed(events) if e["event"] == "result"), {})


def stage_done(events: list, name: str) -> dict:
    return next((e for e in events if e["event"] == "stage" and e["name"] == name
                 and e["status"] == "done"), {})


def _errors(events: list) -> str:
    return " ".join(e["msg"] for e in events if e["event"] == "error")


# --- 1 Netlist -----------------------------------------------------------------------------------

class NetlistStep(pya.QGroupBox):
    """Netlist file (top subckt and parameter files under Options). Choosing a file reads it at
    once (a stop_after: generate run): the summary line, the devices window and the run-time
    estimate come from that read."""

    def __init__(self, ctx, parent=None):
        super().__init__("1   Netlist", parent)
        self._ctx = ctx
        self._last = None               # values() of the last read
        self._param_jsons = []          # the engine's JSON of every parameter file (found + chosen)
        self._param_text = ""           # those files, for the summary line
        s = ctx.settings
        layout = pya.QVBoxLayout(self)
        self.netlist = pya.QLineEdit(s.get("netlist", ""), self)
        self.netlist.placeholderText = "SPICE file (empty: a random demo netlist on sky130A)"
        self.netlist.editingFinished += self._edited
        layout.addWidget(_path_row(self, self.netlist, self._browse))
        self.summary = _label("", self)
        layout.addWidget(self.summary)

        self._options = pya.QWidget(self)
        form = form_layout(self._options)
        form.setContentsMargins(0, 0, 0, 0)
        self.top = pya.QComboBox(self._options)
        self.top.editable = True
        self.top.addItem("")
        self.top.setEditText(s.get("top", ""))
        self.top.toolTip = "empty: the last .subckt of the file; the list fills once the netlist is read"
        self.top.activated += self._top_chosen
        form.addRow("Top subckt:", self.top)
        self.params = pya.QPlainTextEdit("\n".join(s.get("params", [])), self._options)
        self.params.setMaximumHeight(50)
        self.params.toolTip = ("more parameter files, one path per line: JSON {name: number} or SPICE "
                               "(.param lines); later files win. Files the netlist includes, and files "
                               "next to it that define its missing parameters, are found by themselves")
        params_box, params_row = _row_widget(self._options)
        params_row.addWidget(self.params, 1)
        add = pya.QPushButton("Add…", params_box)
        add.clicked += self._add_params
        params_row.addWidget(add, 0, pya.Qt.AlignTop)
        form.addRow("Parameter files:", params_box)

        row = pya.QHBoxLayout()
        self.options_button = _fold_button(self, "Options", self._options)
        row.addWidget(self.options_button)
        row.addStretch(1)
        self.read_button = pya.QPushButton("Read again", self)
        self.read_button.toolTip = "read the netlist again (after editing it or the options)"
        self.read_button.clicked += self.read
        self.devices_button = pya.QPushButton("Devices…", self)
        self.devices_button.toolTip = "the devices / blocks found in the netlist"
        self.devices_button.clicked += ctx.show_devices
        self.devices_button.enabled = False
        row.addWidget(self.read_button)
        row.addWidget(self.devices_button)
        layout.addLayout(row)
        layout.addWidget(self._options)
        self._idle_text()

    def values(self) -> dict:
        return {"netlist": self.netlist.text.strip(), "top": self.top.currentText.strip(),
                "params": [p.strip() for p in self.params.toPlainText().splitlines() if p.strip()]}

    def refresh(self) -> None:
        self.read_button.enabled = self._ctx.idle() and self._ctx.engine_ready()

    def _idle_text(self) -> None:
        if not self.values()["netlist"]:
            self.summary.text = "No netlist chosen: a random demo netlist is placed (sky130A)."
        elif self._last != self.values():
            self.summary.text = "Not read yet."

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getOpenFileName(self, "SPICE netlist", os.path.dirname(self.netlist.text),
                                               "SPICE (*.sp *.spice *.cir *.net *.cdl);;All files (*)")
        if path:
            self.netlist.text = path
            self.read()

    @guarded
    def _edited(self) -> None:
        if self._last is None or self._last != self.values():
            self.read()

    @guarded
    def _top_chosen(self, _index) -> None:
        self.read()

    @guarded
    def _add_params(self) -> None:
        path = pya.QFileDialog.getOpenFileName(self, "Parameter file", os.path.dirname(self.netlist.text),
                                               "Parameters (*.json *.cir *.sp *.spice *.param *.inc);;All files (*)")
        if path:
            self.params.appendPlainText(path)
            self.read()

    @guarded
    def read(self) -> None:
        v = self.values()
        if not v["netlist"] or not os.path.isfile(v["netlist"]):
            self._forget()                  # nothing of an earlier netlist holds for this one
            self._last = v if not v["netlist"] else None
            self._idle_text()
            if v["netlist"]:
                self.summary.text = "⚠ No such file: %s" % v["netlist"]
            return
        if not self._ctx.engine_ready():
            self.summary.text = "Read once the engine is installed (Engine… below)."
            return
        if not self._ctx.idle():
            self.summary.text = "Busy: read it with “Read again” when the current run has ended."
            return
        self._last = v
        self.summary.text = "Reading…"
        self._ctx.detected_pdk = None           # a PDK of an earlier netlist must not stay
        notes = self._gather_params(v)
        self._ctx.start(runner.EngineRun(self._ctx.engine_dir(), dict(self._ctx.job_inputs(),
                                                                       stop_after="generate")), self._done)
        for note in notes:
            self._ctx.panel.say("Parameters: " + note)

    def job_params(self) -> list:
        """The job's "params": JSON of the found files, then of the user's (later ones win)."""
        return list(self._param_jsons)

    def _gather_params(self, v: dict) -> list:
        """Find the netlist's parameter files, convert SPICE ones to JSON; notes for the log."""
        found, notes = params.find(v["netlist"])
        chosen = [p for p in v["params"] if p not in found]
        out_dir = os.path.join(engine.HOME, "params")
        jsons, names = [], []
        for path in found + chosen:
            if not os.path.isfile(path):
                notes.append("⚠ %s: no such file" % path)
                continue
            try:
                out, count, failed = params.to_json(path, out_dir)
            except (OSError, ValueError) as e:
                notes.append("⚠ %s: %s" % (path, e))
                continue
            jsons.append(out)
            names.append(os.path.basename(path) + ("" if count < 0 else " (%d values)" % count))
            if count >= 0:
                notes.append("%s → %s, %d values%s" % (path, out, count,
                             "; no number for: " + ", ".join(failed) if failed else ""))
        self._param_jsons, self._param_text = jsons, ", ".join(names)
        return notes

    def _forget(self) -> None:
        self._ctx.detected_pdk = None
        self._param_jsons, self._param_text = [], ""
        self._ctx.subckts = []
        self.devices_button.enabled = False
        self._ctx.netlist_read(None)

    @guarded
    def _done(self, code: int, events: list) -> None:
        gen = stage_done(events, "generate")
        if gen:
            current = self.top.currentText
            self.top.clear()
            self.top.addItems([""] + gen.get("subckts", []))
            self.top.setEditText(current)
        if code != 0:
            msg = _errors(events)
            self._ctx.detected_pdk = None
            if code < 0:
                self.summary.text = "Reading cancelled."
            elif msg:
                self.summary.text = "⚠ " + msg
            else:
                self.summary.text = "⚠ Could not read the netlist (Log… says why)."
            self.devices_button.enabled = False
            self._ctx.netlist_read(None)
            return
        path = result_of(events).get("path")
        dummies, dropped = 0, 0
        if path:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            dummies = sum(d.get("copies", 1) for d in data.get("netlist_dummies") or [])
            dropped = len(data.get("dropped_devices") or [])
        blocks = gen.get("blocks", 0)
        text = "✓ %d devices → %d blocks · PDK %s · top %s" % (
            blocks + dropped, blocks, gen.get("pdk") or "?", gen.get("top") or "-")
        notes = []
        if dropped:
            notes.append("%d dropped" % dropped)
        if dummies:
            notes.append("%d netlist dummies not placed" % dummies)
        if self._param_text:
            notes.append("parameters: " + self._param_text)
        self.summary.text = text + ("  (%s)" % ", ".join(notes) if notes else "")
        self.summary.toolTip = "Models: %s\nSubckts: %s" % (", ".join(gen.get("models", [])) or "-",
                                                             ", ".join(gen.get("subckts", [])) or "-")
        self._ctx.detected_pdk = gen.get("pdk")
        self._ctx.subckts = gen.get("subckts", [])
        self.devices_button.enabled = bool(path)
        self._ctx.netlist_read(path)


# --- 2 PDK ---------------------------------------------------------------------------------------

class PdkStep(pya.QGroupBox):
    """The PDK: detected from the netlist's models, or one of the engine's PDKs (pdks.names); and
    the user's layer colours (.lyp) per PDK, which win over the PDK's (placement.layer_file)."""

    def __init__(self, ctx, parent=None):
        super().__init__("2   PDK", parent)
        self._ctx = ctx
        self._lyp = dict(ctx.settings.get("lyp") or {})     # PDK -> the user's .lyp
        layout = pya.QVBoxLayout(self)
        form = form_layout()
        self.name = pya.QComboBox(self)
        self.name.toolTip = ("the PDKs the engine ships; (detect…) picks the one that knows every "
                             "model of the netlist")
        form.addRow("PDK:", self.name)
        layout.addLayout(form)
        self.reload_names(ctx.settings.get("pdk", ""))
        self.name.currentIndexChanged += self._name_changed
        row = pya.QHBoxLayout()
        self.status = _label("", self)
        row.addWidget(self.status, 1)
        self.lyp_button = pya.QPushButton("Layer colours…", self)
        self.lyp_button.toolTip = ("your .lyp for this PDK; without one: the PDK's KLayout technology, "
                                   "then the engine's copy of the PDK's")
        self.lyp_button.clicked += self._choose_lyp
        row.addWidget(self.lyp_button, 0, pya.Qt.AlignTop)
        layout.addLayout(row)
        self.refresh()

    def reload_names(self, keep: str = None) -> None:
        """Fill the PDK list again (the engine folder changed); keeps the choice if the engine
        still has it, else back to detect."""
        if keep is None:
            keep = self.values()["pdk"]
        self.name.blockSignals(True)
        try:
            self.name.clear()
            self.name.addItem(_AUTO, "")
            for name in pdks.names(self._ctx.engine_dir()):
                self.name.addItem(name, name)
            self.name.currentIndex = max(self.name.findData(keep), 0) if keep else 0
        finally:
            self.name.blockSignals(False)

    def values(self) -> dict:
        index = self.name.currentIndex
        return {"pdk": (self.name.itemData(index) if index >= 0 else "") or "", "lyp": dict(self._lyp)}

    def selected(self) -> str:
        """The chosen PDK, else the one the last read detected."""
        return self.values()["pdk"] or self._ctx.detected_pdk or ""

    def user_lyp(self, pdk: str) -> str:
        return self._lyp.get(pdk, "")

    @guarded
    def _name_changed(self, _index) -> None:
        self._ctx.changed()
        self._ctx.reread()

    @guarded
    def _choose_lyp(self) -> None:
        pdk = self.selected()               # the button is enabled only with one
        if self.user_lyp(pdk):
            answer = pya.QMessageBox.question(
                self, "ALDA Placer: layer colours",
                "%s uses your layer colours:\n%s\n\nOpen another file, or Reset to the PDK's (its "
                "KLayout technology, then the engine's copy)?" % (pdk, self.user_lyp(pdk)),
                pya.QMessageBox.Open | pya.QMessageBox.Reset | pya.QMessageBox.Cancel)
            if answer == pya.QMessageBox.Reset:
                del self._lyp[pdk]
            if answer != pya.QMessageBox.Open:
                self.refresh()
                return
        path = pya.QFileDialog.getOpenFileName(self, "Layer colours of %s" % pdk, os.path.dirname(self.user_lyp(pdk)),
                                               "KLayout layer properties (*.lyp);;All files (*)")
        if path:
            self._lyp[pdk] = path
        self.refresh()

    @guarded
    def refresh(self) -> None:
        chosen, detected = self.values()["pdk"], self._ctx.detected_pdk
        if chosen:
            text = "%s, shipped with the engine." % chosen
        elif detected:
            text = "Detected from the netlist: %s." % detected
        else:
            text = "Detected when the netlist is read."
        pdk, lyp = self.selected(), ""
        if pdk:
            lyp, source = placement.layer_file(pdk, self.user_lyp(pdk), self._ctx.engine_dir())
            text += " Layer colours: %s." % (source or "KLayout's defaults")
        self.status.text = text
        self.status.toolTip = lyp
        self.lyp_button.enabled = bool(pdk)


# --- Devices window ------------------------------------------------------------------------------

_COLUMNS = ("Block", "Instance", "Model", "Class", "W µm", "L µm", "m", "Variants", "Path", "Problem")


class DevicesWindow(pya.QDialog):
    """The blocks of the last read netlist (013 JSON): one row per block, then groups, netlist
    dummies and dropped devices below."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer: devices"
        self.resize(820, 420)
        layout = pya.QVBoxLayout(self)
        self.source = _label("", self)
        layout.addWidget(self.source)
        self.table = pya.QTableWidget(0, len(_COLUMNS), self)
        self.table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.table.horizontalHeader.setStretchLastSection(True)
        self.table.editTriggers = pya.QAbstractItemView.NoEditTriggers
        layout.addWidget(self.table, 1)
        self.extra = _label("", self)
        layout.addWidget(self.extra)

    def load(self, path: str) -> None:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        blocks = data.get("blocks", [])
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(blocks))
        for row, b in enumerate(blocks):
            p = b.get("parameters", {})
            cells = (b.get("block_id"), b.get("inst", ""), b.get("device_type", ""), b.get("device_class", ""),
                     p.get("width"), p.get("length"), p.get("multiplier"), len(b.get("variants") or []),
                     b.get("hierarchy_path", ""), b.get("error", ""))
            for col, value in enumerate(cells):
                item = pya.QTableWidgetItem()
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    item.setData(int(pya.Qt.DisplayRole), value)     # numeric sort
                else:
                    item.setText("" if value is None else str(value))
                self.table.setItem(row, col, item)
        self.table.setSortingEnabled(True)
        self.table.resizeColumnsToContents()
        self.source.text = "%s — %d blocks, technology %s" % (path, len(blocks), data.get("technology", "?"))
        lines = []
        groups = data.get("groups") or []
        if groups:
            kinds = {}
            for g in groups:
                kinds[g.get("topology_type", "?")] = kinds.get(g.get("topology_type", "?"), 0) + 1
            lines.append("Groups: " + ", ".join("%d %s" % (n, k) for k, n in sorted(kinds.items())))
        dummies = data.get("netlist_dummies") or []
        if dummies:
            lines.append("Netlist dummies (not placed): " + ", ".join(
                "%s %s ×%d" % (d["inst"], d["model"], d.get("copies", 1)) for d in dummies))
        dropped = data.get("dropped_devices") or []
        if dropped:
            lines.append("Dropped: " + ", ".join(
                str(d.get("inst", d)) if isinstance(d, dict) else str(d) for d in dropped))
        self.extra.text = "\n".join(lines)
