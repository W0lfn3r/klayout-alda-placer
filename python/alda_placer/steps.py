"""Steps 1 and 2 of the placer window (netlist, PDK) and the devices window. Every engine call goes
through the contract (docs/engine_contract.md of the engine): main.py with `stop_after: generate`
reads the netlist, pdk_convert.py makes a PDK spec from its recipe, characterize_pdk.py (--dry-run,
then the real run) measures the rules.

The window owns the shared state (`ctx`): settings dict, engine folder, environment, the shared run
panel, and whether an engine process is running (one at a time).
"""
from __future__ import annotations

import json
import os
import shutil

import pya

from alda_placer import pdks, runner
from alda_placer.run_panel import duration, form_layout, guarded, wrapping_label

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
        s = ctx.settings
        layout = pya.QVBoxLayout(self)
        self.netlist = pya.QLineEdit(s.get("netlist", ""), self)
        self.netlist.placeholderText = "SPICE file (empty: a random demo netlist on gpdk090)"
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
        self.params.toolTip = "JSON files of design parameter values, one path per line (later files win)"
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
            self.summary.text = "No netlist chosen: a random demo netlist is placed (gpdk090, no GDS)."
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
        path = pya.QFileDialog.getOpenFileName(self, "Parameter JSON", "", "JSON (*.json);;All files (*)")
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
        self._ctx.start(runner.EngineRun(self._ctx.engine_dir(), dict(self._ctx.job_inputs(),
                                                                       stop_after="generate"),
                                         self._ctx.env()), self._done)

    def _forget(self) -> None:
        self._ctx.rules_needed = False
        self._ctx.detected_pdk = None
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
            self._ctx.rules_needed = ("models missing" in msg or "no folder" in msg
                                      or "no single PDK knows" in msg)
            if "no single PDK knows" in msg and not self._ctx.job_inputs().get("pdk"):
                self.summary.text = ("⚠ No PDK with rules knows this netlist's models: choose its PDK "
                                     "in step 2 and click Prepare rules. The netlist is read again after.")
            elif self._ctx.rules_needed:
                self.summary.text = ("⚠ The PDK has no rules for this netlist yet: click Prepare rules "
                                     "in step 2. The netlist is read again after.")
            elif code < 0:
                self.summary.text = "Reading cancelled."
            else:
                self.summary.text = "⚠ Could not read the netlist (the status line below says why)."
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
        self.summary.text = text + ("  (%s)" % ", ".join(notes) if notes else "")
        self.summary.toolTip = "Models: %s\nSubckts: %s" % (", ".join(gen.get("models", [])) or "-",
                                                             ", ".join(gen.get("subckts", [])) or "-")
        self._ctx.rules_needed = False
        self._ctx.detected_pdk = gen.get("pdk")
        self._ctx.subckts = gen.get("subckts", [])
        self.devices_button.enabled = bool(path)
        self._ctx.netlist_read(path)


# --- 2 PDK ---------------------------------------------------------------------------------------

class PdkStep(pya.QGroupBox):
    """PDK name and $PDK_ROOT, one status line, and Prepare rules: makes the spec from the recipe
    when there is none, estimates the extraction (dry run), asks, extracts, then the netlist is
    read again."""

    def __init__(self, ctx, parent=None):
        super().__init__("2   PDK", parent)
        self._ctx = ctx
        s = ctx.settings
        layout = pya.QVBoxLayout(self)
        form = form_layout()
        self.name = pya.QComboBox(self)
        self.reload_names(s.get("pdk", ""))
        self.name.currentIndexChanged += self._name_changed
        form.addRow("PDK:", self.name)
        self.pdk_root = pya.QLineEdit(s.get("pdk_root", os.environ.get("PDK_ROOT", "")), self)
        self.pdk_root.placeholderText = "folder holding <pdk>/libs.tech/klayout ($PDK_ROOT)"
        self.pdk_root.editingFinished += self.refresh
        form.addRow("PDK root:", _path_row(self, self.pdk_root, self._browse))
        layout.addLayout(form)
        row = pya.QHBoxLayout()
        self.status = _label("", self)
        row.addWidget(self.status, 1)
        self.prepare_button = pya.QPushButton("Prepare rules", self)
        self.prepare_button.toolTip = ("measure the PDK's design rules for the netlist's devices "
                                       "(once per PDK and new device models; shows the time first)")
        self.prepare_button.clicked += self._prepare
        row.addWidget(self.prepare_button, 0, pya.Qt.AlignTop)
        layout.addLayout(row)
        self.all_models = pya.QCheckBox("Prepare rules for all models of the PDK, not only the "
                                        "netlist's (slower)", self)
        self.all_models.checked = s.get("extract") == "all"
        layout.addWidget(self.all_models)
        self._scope = "netlist"
        self.refresh()

    def reload_names(self, keep: str) -> None:
        """The PDK list (it depends on the engine folder, known once the engine is installed)."""
        self.name.clear()
        self.name.addItems([_AUTO] + pdks.names(self._ctx.engine_dir()))
        self.name.currentIndex = max(self.name.findText(keep) if keep else 0, 0)

    def values(self) -> dict:
        name = self.name.currentText
        return {"pdk": "" if name in (_AUTO, "") else name, "pdk_root": self.pdk_root.text.strip(),
                "extract": "all" if self.all_models.checked else "netlist"}

    def selected(self) -> str:
        """The PDK this step works on: the chosen one, else the one the last read detected."""
        return self.values()["pdk"] or self._ctx.detected_pdk or ""

    @guarded
    def _name_changed(self, _index) -> None:
        self.refresh()

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getExistingDirectory(self, "PDK root ($PDK_ROOT)", self.pdk_root.text)
        if path:
            self.pdk_root.text = path
            self.refresh()

    def _file(self, filename: str):
        return pdks.find(self.selected(), self._ctx.engine_dir(), filename)

    def _root_ok(self) -> bool:
        root = self.values()["pdk_root"]
        return bool(root) and os.path.isdir(root)

    @guarded
    def refresh(self) -> None:
        """Status line and whether Prepare rules can run."""
        name, root = self.selected(), self.values()["pdk_root"]
        can = False
        if not name:
            self.status.text = ("⚠ Choose the netlist's PDK above." if self._ctx.rules_needed else
                                "Detected when the netlist is read.")
        elif name == pdks.GPDK090:
            self.status.text = "gpdk090: built-in demo PDK, no rules needed, no GDS."
        elif not root:
            self.status.text = "⚠ Set the PDK root: the folder holding %s/ ($PDK_ROOT)." % name
        elif not os.path.isdir(root):
            self.status.text = "⚠ PDK root: no such folder."
        elif not (self._file("characterize.json") or self._file("convert.json")):
            self.status.text = "⚠ %s: no recipe in the engine, its rules cannot be prepared." % name
        else:
            can = True
            if self._ctx.rules_needed:
                self.status.text = "⚠ %s: rules missing for this netlist → Prepare rules." % name
            elif self._file("pdk.json"):
                self.status.text = "✓ %s: rules ready." % name
            else:
                self.status.text = "⚠ %s: no rules yet → Prepare rules (once per PDK)." % name
        self.status.toolTip = "your PDK folder: %s" % pdks.user_dir(name) if name else ""
        self.prepare_button.enabled = can and self._ctx.idle() and self._ctx.engine_ready()
        self.all_models.visible = bool(name) and name != pdks.GPDK090

    # Every PDK run works in the user's folder; the engine's own folder is never written.
    def _user_file(self, filename: str) -> str:
        """<user folder>/<filename>, copied from the engine's folder first if only it has the file."""
        name = self.selected()
        dst = os.path.join(pdks.user_dir(name), filename)
        src = self._file(filename)
        if not os.path.isfile(dst) and src:
            os.makedirs(pdks.user_dir(name), exist_ok=True)
            shutil.copyfile(src, dst)
        return dst

    def _start(self, script: str, args: list, done) -> None:
        self._ctx.start(runner.ScriptRun(self._ctx.engine_dir(), script, args, self._ctx.env()), done)

    @guarded
    def _prepare(self) -> None:
        if not self._ctx.can_start():
            return
        self._ctx.panel.clear()
        if self._file("characterize.json"):        # never overwrite a spec the user may have edited
            self._dry_run()
        else:
            self._start("WorkDir/pdk/pdk_convert.py", [self._user_file("convert.json")], self._converted)

    @guarded
    def _converted(self, code: int, events: list) -> None:
        if code == 0:
            self._dry_run()
        else:
            self.refresh()

    def _dry_run(self) -> None:
        netlist = self._ctx.netlist()
        self._scope = "all" if self.all_models.checked or not netlist else "netlist"
        args = [self._user_file("characterize.json"), "--dry-run", "--models", self._scope]
        if self._scope == "netlist":
            args += ["--netlist", netlist]
        self._start("WorkDir/pdk/characterize_pdk.py", args, self._estimated)

    @guarded
    def _estimated(self, code: int, events: list) -> None:
        r = result_of(events)
        if code != 0 or not r:
            self._ctx.panel.note("⚠ Checking the PDK failed: see Log…")
            self.refresh()
            return
        notes = []
        if r.get("key_matches") is False:
            notes.append("The existing rules were made from another spec, deck or PCell macro: "
                         "consider all models.")
        if r.get("unknown_models"):
            notes.append("The PDK has no model %s: is it the right PDK for this netlist?"
                         % ", ".join(r["unknown_models"]))
        if not r.get("estimate_s"):
            self._ctx.panel.note("✓ The rules are complete." + (" " + " ".join(notes) if notes else ""))
            self._ctx.reread()
            return
        what = "all models of %s" % self.selected() if self._scope == "all" else "this netlist's devices"
        text = ("Measure %s's rules for %s?\n\n%d models, %d structure pairs: about %s. "
                "You can cancel it any time.%s" % (
                    self.selected(), what, len(r.get("models", [])), r.get("pairs", 0),
                    duration(r["estimate_s"]), "\n\n" + "\n".join(notes) if notes else ""))
        answer = pya.QMessageBox.question(self, "ALDA Placer: prepare rules", text,
                                          pya.QMessageBox.Yes | pya.QMessageBox.No)
        if answer != pya.QMessageBox.Yes:
            self._ctx.panel.note("Preparing rules skipped.")
            self.refresh()
            return
        args = [self._user_file("characterize.json"), "--models", self._scope]
        if self._scope == "netlist":
            args += ["--netlist", self._ctx.netlist()]
        self._start("WorkDir/pdk/characterize_pdk.py", args, self._extracted)

    @guarded
    def _extracted(self, code: int, events: list) -> None:
        if code == 0:
            self._ctx.panel.note("✓ Rules ready: %s" % (result_of(events).get("path") or self.selected()))
            self._ctx.reread()
        self.refresh()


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
