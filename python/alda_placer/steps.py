"""Step 1 of the placer window (unified Netlist & PDK) and the devices window. Every engine call
goes through the contract (docs/engine_contract.md of the engine): main.py with
`stop_after: generate` reads the netlist.

The window owns the shared state (`ctx`): settings dict, engine folder, environment, the shared run
panel, and whether an engine process is running (one at a time).
"""
from __future__ import annotations

import json
import os

import pya

from alda_placer import engine, icons, params, pdks, placement, runner
from alda_placer.run_panel import fold_button, form_layout, guarded, path_row, row_widget, wrapping_label

_AUTO = "(detect from the netlist)"
_label = wrapping_label


def result_of(events: list) -> dict:
    return next((e for e in reversed(events) if e["event"] == "result"), {})


def stage_done(events: list, name: str) -> dict:
    return next((e for e in events if e["event"] == "stage" and e["name"] == name
                 and e["status"] == "done"), {})


def _errors(events: list) -> str:
    return " ".join(e["msg"] for e in events if e["event"] == "error")


# --- 1 Netlist & PDK -----------------------------------------------------------------------------

class NetlistStep(pya.QGroupBox):
    """Unified Netlist & PDK step: netlist path, inline PDK selector, empty-state demo link,
    clickable Devices summary, and secondary options (top subckt, parameter files, layer colours)
    folded away under Options."""

    def __init__(self, ctx, parent=None):
        super().__init__("1   Netlist & PDK", parent)
        self._ctx = ctx
        self._last = None               # values() of the last read
        self._param_jsons = []          # the engine's JSON of every parameter file (found + chosen)
        self._param_text = ""           # those files, for the summary line
        self._lyp = dict(ctx.settings.get("lyp") or {})     # PDK -> user's .lyp
        s = ctx.settings
        layout = pya.QVBoxLayout(self)

        # Row 1: Netlist path + Browse… + compact Reload icon
        self.netlist = pya.QLineEdit(s.get("netlist", ""), self)
        self.netlist.placeholderText = "Choose a SPICE netlist (.sp, .spice, .cir)…"
        self.netlist.editingFinished += self._edited
        row = pya.QHBoxLayout()
        row.addWidget(path_row(self, self.netlist, self._browse), 1)
        self.read_button = pya.QToolButton(self)
        self.read_button.icon = icons.make("reload", self)
        self.read_button.iconSize = pya.QSize(16, 16)
        self.read_button.autoRaise = True
        self.read_button.toolTip = "Read the netlist again (after editing the file or options)"
        self.read_button.clicked += self.read
        row.addWidget(self.read_button)
        layout.addLayout(row)

        # Row 2a: Empty-state callout with Try demo netlist (visible ONLY when netlist is empty)
        self._demo_bar = pya.QWidget(self)
        demo_row = pya.QHBoxLayout(self._demo_bar)
        demo_row.setContentsMargins(0, 0, 0, 0)
        demo_note = pya.QLabel("No netlist selected.", self._demo_bar)
        demo_row.addWidget(demo_note)
        demo_row.addStretch(1)
        self.demo_button = pya.QToolButton(self._demo_bar)
        self.demo_button.text = "Try demo netlist →"
        self.demo_button.autoRaise = True
        self.demo_button.toolTip = "Place a random sky130A demo netlist to try ALDA Placer"
        self.demo_button.clicked += ctx.run_demo
        demo_row.addWidget(self.demo_button)
        layout.addWidget(self._demo_bar)

        # Row 2b: Summary + clickable Devices link + inline PDK dropdown
        status_row = pya.QHBoxLayout()
        self.summary = _label("", self)
        status_row.addWidget(self.summary, 1)
        self.devices_button = pya.QToolButton(self)
        self.devices_button.text = "Devices ▸"
        self.devices_button.autoRaise = True
        self.devices_button.toolTip = "Inspect parsed devices, groups, dummies and dropped blocks"
        self.devices_button.clicked += ctx.show_devices
        self.devices_button.visible = False
        status_row.addWidget(self.devices_button, 0, pya.Qt.AlignTop)
        status_row.addWidget(pya.QLabel("PDK:", self), 0, pya.Qt.AlignTop)
        self.name = pya.QComboBox(self)
        self.name.toolTip = ("PDKs shipped with the engine; (detect…) picks the one that knows "
                             "every model in the netlist")
        self.reload_names(s.get("pdk", ""))
        self.name.currentIndexChanged += self._pdk_changed
        status_row.addWidget(self.name, 0, pya.Qt.AlignTop)
        layout.addLayout(status_row)

        # Folded secondary options: Top subckt, Parameter files, Layer colours
        self._options = pya.QWidget(self)
        form = form_layout(self._options)
        form.setContentsMargins(0, 4, 0, 0)
        self.top = pya.QComboBox(self._options)
        self.top.editable = True
        self.top.addItem("")
        self.top.setEditText(s.get("top", ""))
        self.top.toolTip = "empty: the last .subckt of the file; the list fills once the netlist is read"
        self.top.activated += self._top_chosen
        form.addRow("Top subckt:", self.top)
        self.params = pya.QPlainTextEdit("\n".join(s.get("params", [])), self._options)
        self.params.setMaximumHeight(50)
        self.params.toolTip = ("extra parameter files, one path per line: JSON {name: number} or SPICE "
                               "(.param lines); later files win. Files the netlist includes, and files "
                               "next to it that define missing parameters, are found automatically")
        params_box, params_row = row_widget(self._options)
        params_row.addWidget(self.params, 1)
        add = pya.QPushButton("Add…", params_box)
        add.autoDefault = False
        add.clicked += self._add_params
        params_row.addWidget(add, 0, pya.Qt.AlignTop)
        form.addRow("Parameter files:", params_box)
        lyp_box, lyp_row = row_widget(self._options)
        self.status = _label("", lyp_box)
        lyp_row.addWidget(self.status, 1)
        self.lyp_button = pya.QPushButton("Layer colours…", lyp_box)
        self.lyp_button.autoDefault = False
        self.lyp_button.toolTip = ("your .lyp for this PDK; without one: the PDK's KLayout technology, "
                                   "then the engine's copy of the PDK's")
        self.lyp_button.clicked += self._choose_lyp
        lyp_row.addWidget(self.lyp_button, 0, pya.Qt.AlignTop)
        form.addRow("Layer colours:", lyp_box)

        opt_row = pya.QHBoxLayout()
        self.options_button = fold_button(self, "Options", self._options)
        self.options_button.toggled += self._options_toggled
        opt_row.addWidget(self.options_button)
        opt_row.addStretch(1)
        layout.addLayout(opt_row)
        layout.addWidget(self._options)
        self._idle_text()
        self.refresh_pdk()

    # --- netlist & PDK state --------------------------------------------------------------------

    def values(self) -> dict:
        return {"netlist": self.netlist.text.strip(), "top": self.top.currentText.strip(),
                "params": [p.strip() for p in self.params.toPlainText().splitlines() if p.strip()]}

    def pdk_values(self) -> dict:
        index = self.name.currentIndex
        return {"pdk": (self.name.itemData(index) if index >= 0 else "") or "", "lyp": dict(self._lyp)}

    def selected_pdk(self) -> str:
        """The chosen PDK, else the one the last read detected."""
        return self.pdk_values()["pdk"] or self._ctx.detected_pdk or ""

    def user_lyp(self, pdk: str) -> str:
        return self._lyp.get(pdk, "")

    def reload_names(self, keep: str = None) -> None:
        """Fill the PDK list again (the engine folder changed); keeps choice if available."""
        if keep is None:
            keep = self.pdk_values()["pdk"]
        self.name.blockSignals(True)
        try:
            self.name.clear()
            self.name.addItem(_AUTO, "")
            for name in pdks.names(self._ctx.engine_dir()):
                self.name.addItem(name, name)
            self.name.currentIndex = max(self.name.findData(keep), 0) if keep else 0
        finally:
            self.name.blockSignals(False)

    def refresh(self) -> None:
        has_netlist = bool(self.values()["netlist"])
        ready_idle = self._ctx.idle() and self._ctx.engine_ready()
        self.read_button.enabled = ready_idle and has_netlist
        self._demo_bar.visible = not has_netlist
        self.demo_button.enabled = ready_idle
        self.refresh_pdk()

    def refresh_pdk(self) -> None:
        chosen, detected = self.pdk_values()["pdk"], self._ctx.detected_pdk
        if chosen:
            text = "%s (shipped with the engine)." % chosen
        elif detected:
            text = "Detected: %s." % detected
        else:
            text = "Detected when the netlist is read."
        pdk, lyp = self.selected_pdk(), ""
        if pdk:
            lyp, source = placement.layer_file(pdk, self.user_lyp(pdk), self._ctx.engine_dir())
            text += " Layer colours: %s." % (source or "KLayout's defaults")
        self.status.text = text
        self.status.toolTip = lyp
        self.lyp_button.enabled = bool(pdk)
        # Update the auto item text so the user sees the detected PDK right in the dropdown
        self.name.setItemText(0, "Auto (%s)" % detected if detected else _AUTO)

    def _idle_text(self) -> None:
        if not self.values()["netlist"]:
            self.summary.text = "Empty netlist places a random demo on sky130A."
            self.summary.visible = False
        else:
            self.summary.visible = True
            if self._last != self.values():
                self.summary.text = "Not read yet."

    @guarded
    def _options_toggled(self, _on) -> None:
        self._ctx.fit_height()

    @guarded
    def _pdk_changed(self, _index) -> None:
        self._ctx.changed()
        self._ctx.reread()

    @guarded
    def _choose_lyp(self) -> None:
        pdk = self.selected_pdk()
        if self.user_lyp(pdk):
            answer = pya.QMessageBox.question(
                self, "ALDA Placer: layer colours",
                "%s uses your layer colours:\n%s\n\nOpen another file, or Reset to the PDK's (its "
                "KLayout technology, then the engine's copy)?" % (pdk, self.user_lyp(pdk)),
                pya.QMessageBox.Open | pya.QMessageBox.Reset | pya.QMessageBox.Cancel)
            if answer == pya.QMessageBox.Reset:
                del self._lyp[pdk]
            if answer != pya.QMessageBox.Open:
                self.refresh_pdk()
                return
        path = pya.QFileDialog.getOpenFileName(
            self, "Layer colours of %s" % pdk, os.path.dirname(self.user_lyp(pdk)),
            "KLayout layer properties (*.lyp);;All files (*)")
        if path:
            self._lyp[pdk] = path
        self.refresh_pdk()

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getOpenFileName(
            self, "SPICE netlist", os.path.dirname(self.netlist.text),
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
        path = pya.QFileDialog.getOpenFileName(
            self, "Parameter file", os.path.dirname(self.netlist.text),
            "Parameters (*.json *.cir *.sp *.spice *.param *.inc);;All files (*)")
        if path:
            self.params.appendPlainText(path)
            self.read()

    @guarded
    def read(self) -> None:
        v = self.values()
        if not v["netlist"] or not os.path.isfile(v["netlist"]):
            self._forget()
            self._last = v if not v["netlist"] else None
            self._idle_text()
            if v["netlist"]:
                self.summary.visible = True
                self.summary.text = "⚠ No such file: %s" % v["netlist"]
            return
        self.summary.visible = True
        if not self._ctx.engine_ready():
            self.summary.text = "Read once the engine is installed."
            return
        if not self._ctx.idle():
            self.summary.text = "Busy: click reload when the current run finishes."
            return
        self._last = v
        self.summary.text = "Reading netlist…"
        self._ctx.detected_pdk = None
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
        self._ctx.subckts, self._ctx.read_top = [], ""
        self.devices_button.visible = False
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
            self.summary.visible = True
            if code < 0:
                self.summary.text = "Reading cancelled."
            elif msg:
                self.summary.text = "⚠ " + msg
            else:
                self.summary.text = "⚠ Could not read the netlist (Log… says why)."
            self.devices_button.visible = False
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
        text = "✓ %d devices → %d blocks · top %s" % (blocks + dropped, blocks, gen.get("top") or "-")
        notes = []
        if dropped:
            notes.append("%d dropped" % dropped)
        if dummies:
            notes.append("%d dummies" % dummies)
        if self._param_text:
            notes.append("params: " + self._param_text)
        self.summary.visible = True
        self.summary.text = text + ("  (%s)" % ", ".join(notes) if notes else "")
        self.summary.toolTip = "PDK: %s\nModels: %s\nSubckts: %s" % (
            gen.get("pdk") or "?", ", ".join(gen.get("models", [])) or "-",
            ", ".join(gen.get("subckts", [])) or "-")
        self._ctx.detected_pdk = gen.get("pdk")
        self._ctx.subckts, self._ctx.read_top = gen.get("subckts", []), gen.get("top", "")
        self.devices_button.text = "%d devices ▸" % blocks
        self.devices_button.visible = bool(path)
        self._ctx.netlist_read(path)


# --- Devices window ------------------------------------------------------------------------------

_COLUMNS = ("Block", "Instance", "Model", "Class", "W µm", "L µm", "m", "Variants", "Path", "Problem")


class DevicesWindow(pya.QDialog):
    """The blocks of the last read netlist (013 JSON): filterable table sorted ascending by Block,
    with groups, netlist dummies and dropped devices below."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer: devices"
        self.resize(860, 440)
        layout = pya.QVBoxLayout(self)
        top_row = pya.QHBoxLayout()
        self.source = _label("", self)
        top_row.addWidget(self.source, 1)
        self.filter = pya.QLineEdit(self)
        self.filter.placeholderText = "Filter devices…"
        self.filter.setMaximumWidth(240)
        self.filter.textChanged += self._apply_filter
        top_row.addWidget(self.filter)
        layout.addLayout(top_row)

        self.table = pya.QTableWidget(0, len(_COLUMNS), self)
        self.table.setHorizontalHeaderLabels(list(_COLUMNS))
        self.table.verticalHeader.visible = False
        self.table.horizontalHeader.setStretchLastSection(True)
        self.table.editTriggers = pya.QAbstractItemView.NoEditTriggers
        layout.addWidget(self.table, 1)

        bottom = pya.QHBoxLayout()
        self.extra = _label("", self)
        bottom.addWidget(self.extra, 1)
        self._close = pya.QPushButton("Close", self)
        self._close.autoDefault = False
        self._close.clicked += lambda: self.hide()
        bottom.addWidget(self._close, 0, pya.Qt.AlignBottom)
        layout.addLayout(bottom)

    def load(self, path: str, netlist_name: str = "") -> None:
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
        self.table.sortByColumn(0, pya.Qt.AscendingOrder)
        self.table.resizeColumnsToContents()
        label = os.path.basename(netlist_name) if netlist_name else os.path.basename(path)
        self.source.text = "%s — %d blocks · %s" % (label, len(blocks), data.get("technology", "?"))
        self.source.toolTip = path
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
        self._apply_filter(self.filter.text)

    @guarded
    def _apply_filter(self, text) -> None:
        term = text.strip().lower()
        for row in range(self.table.rowCount):
            if not term:
                self.table.setRowHidden(row, False)
                continue
            hit = any(term in (self.table.item(row, col).text.lower() if self.table.item(row, col) else "")
                      for col in range(self.table.columnCount))
            self.table.setRowHidden(row, not hit)
