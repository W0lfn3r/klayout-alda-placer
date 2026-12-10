"""Netlist, PDK and Devices tabs. Every engine call goes through the contract (docs/engine_contract.md
of the engine): main.py with `stop_after: generate` for the parse report and devices,
pdk_convert.py for a PDK recipe, characterize_pdk.py (--dry-run, then the real run) for the rules.

The dialog owns the shared state (`ctx`): settings dict, engine folder, environment, and whether
an engine process is running (one at a time).
"""
from __future__ import annotations

import json
import os
import shutil

import pya

from alda_placer import engine, pdks, runner
from alda_placer.run_panel import RunPanel, duration, guarded, wrapping_label

_AUTO = "(auto from the netlist)"


_label = wrapping_label


def _row_widget(parent) -> tuple:
    """A widget holding an HBox, for QFormLayout.addRow: a bare layout passed there is not kept by
    pya, so its widgets lost their place and piled up in the tab's top-left corner."""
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


def result_of(events: list) -> dict:
    return next((e for e in reversed(events) if e["event"] == "result"), {})


def stage_done(events: list, name: str) -> dict:
    return next((e for e in events if e["event"] == "stage" and e["name"] == name
                 and e["status"] == "done"), {})


# --- Netlist -------------------------------------------------------------------------------------

class NetlistTab(pya.QWidget):
    """Netlist file, top subckt, parameter files; "Read netlist" = a stop_after: generate run.
    on_devices(path of the 013 JSON) when it succeeded."""

    def __init__(self, ctx, on_devices, parent=None):
        super().__init__(parent)
        self._ctx, self._on_devices = ctx, on_devices
        s = ctx.settings
        layout = pya.QVBoxLayout(self)
        form = pya.QFormLayout()
        self.netlist = pya.QLineEdit(s.get("netlist", ""), self)
        self.netlist.placeholderText = "empty: a random gpdk090 netlist (Run tab's num_blocks)"
        form.addRow("SPICE netlist:", _path_row(self, self.netlist, self._browse))
        self.top = pya.QComboBox(self)
        self.top.editable = True
        self.top.addItem("")
        self.top.setEditText(s.get("top", ""))
        self.top.toolTip = "empty: the last .subckt of the file; the list fills after Read netlist"
        form.addRow("Top subckt:", self.top)
        self.params = pya.QPlainTextEdit("\n".join(s.get("params", [])), self)
        self.params.setMaximumHeight(60)
        self.params.toolTip = "JSON files of design parameter values, one path per line (later files win)"
        params_box, params_row = _row_widget(self)
        params_row.addWidget(self.params, 1)
        add = pya.QPushButton("Add…", params_box)
        add.toolTip = "add a parameter JSON file (the netlist itself is chosen with Browse… above)"
        add.clicked += self._add_params
        params_row.addWidget(add, 0, pya.Qt.AlignTop)
        form.addRow("Parameter files:", params_box)
        layout.addLayout(form)
        row = pya.QHBoxLayout()
        self.read_button = pya.QPushButton("Read netlist", self)
        self.read_button.clicked += self._read
        row.addWidget(self.read_button)
        row.addStretch(1)
        layout.addLayout(row)
        self.report = _label("", self)
        layout.addWidget(self.report)
        self.panel = RunPanel(self, log_lines=8)
        layout.addWidget(self.panel, 1)

    def values(self) -> dict:
        return {"netlist": self.netlist.text.strip(), "top": self.top.currentText.strip(),
                "params": [p.strip() for p in self.params.toPlainText().splitlines() if p.strip()]}

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getOpenFileName(self, "SPICE netlist", os.path.dirname(self.netlist.text),
                                               "SPICE (*.sp *.spice *.cir *.net *.cdl);;All files (*)")
        if path:
            self.netlist.text = path

    @guarded
    def _add_params(self) -> None:
        path = pya.QFileDialog.getOpenFileName(self, "Parameter JSON", "", "JSON (*.json);;All files (*)")
        if path:
            self.params.appendPlainText(path)

    @guarded
    def _read(self) -> None:
        if not self._ctx.can_start():
            return
        v = self.values()
        if v["netlist"] and not os.path.isfile(v["netlist"]):
            self.report.text = "No such file: %s" % v["netlist"]
            return
        job = dict(self._ctx.job_inputs(), stop_after="generate")
        self.report.text = ""
        self.panel.clear()
        self._ctx.start(self.panel, runner.EngineRun(self._ctx.engine_dir(), job, self._ctx.env()),
                        self._done)

    @guarded
    def _done(self, code: int, events: list) -> None:
        gen = stage_done(events, "generate")
        if gen:
            current = self.top.currentText
            self.top.clear()
            self.top.addItems([""] + gen.get("subckts", []))
            self.top.setEditText(current)
        if code != 0:
            msg = " ".join(e["msg"] for e in events if e["event"] == "error")
            chosen = self._ctx.job_inputs().get("pdk")
            if chosen and ("models missing" in msg or "no folder" in msg):
                self.report.text = ("The netlist does not fit PDK %s (chosen on the PDK tab): choose "
                                    "another PDK or %s, or extract %s's rules there." % (chosen, _AUTO, chosen))
            elif "no single PDK knows" in msg:
                self.report.text = ("The netlist's models are in no extracted PDK: choose its PDK on the "
                                    "PDK tab, Check, then Extract, and read again.")
            self._ctx.changed()
            return
        path = result_of(events).get("path")
        dummies, dropped = 0, 0
        if path:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            dummies = sum(d.get("copies", 1) for d in data.get("netlist_dummies") or [])
            dropped = len(data.get("dropped_devices") or [])
        self.report.text = ("PDK %s; top %s (subckts: %s)\n%d devices → %d blocks, %d dropped, "
                            "%d netlist dummies (not placed)\nModels: %s" % (
                                gen.get("pdk"), gen.get("top") or "-", ", ".join(gen.get("subckts", [])) or "-",
                                gen.get("blocks", 0) + dropped, gen.get("blocks", 0), dropped, dummies,
                                ", ".join(gen.get("models", [])) or "-"))
        self._ctx.detected_pdk = gen.get("pdk")
        self._ctx.subckts = gen.get("subckts", [])
        if path:
            self._on_devices(path)
        self._ctx.changed()


# --- PDK -----------------------------------------------------------------------------------------

class PdkTab(pya.QWidget):
    """PDK name and $PDK_ROOT; status of recipe / characterize.json / pdk.json; Check (two dry runs:
    netlist-only and full), Convert recipe, Extract (netlist-only or full)."""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self._ctx = ctx
        s = ctx.settings
        layout = pya.QVBoxLayout(self)
        form = pya.QFormLayout()
        self.name = pya.QComboBox(self)
        self.name.addItems([_AUTO] + pdks.names(ctx.engine_dir()))
        index = self.name.findText(s.get("pdk", "")) if s.get("pdk") else 0
        self.name.currentIndex = max(index, 0)
        self.name.currentIndexChanged += self._name_changed
        form.addRow("PDK:", self.name)
        self.pdk_root = pya.QLineEdit(s.get("pdk_root", os.environ.get("PDK_ROOT", "")), self)
        self.pdk_root.placeholderText = "folder holding <pdk>/libs.tech/klayout ($PDK_ROOT)"
        self.pdk_root.editingFinished += self.refresh
        form.addRow("PDK root:", _path_row(self, self.pdk_root, self._browse))
        layout.addLayout(form)
        self.status = _label("", self)
        layout.addWidget(self.status)
        self.full = pya.QRadioButton("All models of the PDK", self)
        self.netlist_only = pya.QRadioButton("Only what the netlist needs (appended to pdk.json)", self)
        (self.full if s.get("extract") == "all" else self.netlist_only).checked = True
        layout.addWidget(self.netlist_only)
        layout.addWidget(self.full)
        row = pya.QHBoxLayout()
        self.convert_button = pya.QPushButton("Convert recipe", self)
        self.convert_button.toolTip = "pdk_convert: convert.json → characterize.json in your PDK folder"
        self.convert_button.clicked += self._convert
        self.check_button = pya.QPushButton("Check", self)
        self.check_button.toolTip = "what an extraction would measure and how long it takes (nothing measured)"
        self.check_button.clicked += self._check
        self.extract_button = pya.QPushButton("Extract rules", self)
        self.extract_button.clicked += self._extract
        for b in (self.convert_button, self.check_button, self.extract_button):
            row.addWidget(b)
        row.addStretch(1)
        layout.addLayout(row)
        self.check_text = _label("", self)
        layout.addWidget(self.check_text)
        self.panel = RunPanel(self, log_lines=8)
        layout.addWidget(self.panel, 1)
        self._pending = []          # dry runs still to start after this one
        self._checks = {}           # "netlist" / "all" -> dry-run result
        self.refresh()

    def values(self) -> dict:
        name = self.name.currentText
        return {"pdk": "" if name == _AUTO else name, "pdk_root": self.pdk_root.text.strip(),
                "extract": "all" if self.full.checked else "netlist"}

    @guarded
    def _name_changed(self, _index) -> None:
        self.refresh()

    def selected(self) -> str:
        """The PDK the tab works on: the chosen one, else the one the last read detected."""
        return self.values()["pdk"] or self._ctx.detected_pdk or ""

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getExistingDirectory(self, "PDK root ($PDK_ROOT)", self.pdk_root.text)
        if path:
            self.pdk_root.text = path
            self.refresh()

    def _file(self, filename: str):
        return pdks.find(self.selected(), self._ctx.engine_dir(), filename)

    @guarded
    def refresh(self) -> None:
        """Status lines and which buttons can run."""
        name, root = self.selected(), self.values()["pdk_root"]
        busy = not self._ctx.idle()
        if not name:
            self.status.text = "PDK: picked from the netlist's models (Read netlist), or choose one."
        elif name == pdks.GPDK090:
            self.status.text = "gpdk090: the engine's built-in demo PDK; no rules to extract, no GDS."
        else:
            recipe, spec, rules = (self._file(f) for f in ("convert.json", "characterize.json", "pdk.json"))
            lines = ["%s — your folder: %s" % (name, pdks.user_dir(name)),
                     "PDK root: %s" % (root or "not set (needed for Convert, Check, Extract and GDS)")
                     + ("" if not root or os.path.isdir(root) else " — no such folder"),
                     "Recipe (convert.json): %s" % (recipe or "none"),
                     "Spec (characterize.json): %s" % (spec or "none — Convert recipe"),
                     "Rules (pdk.json): %s" % (rules or "none — Extract rules")]
            self.status.text = "\n".join(lines)
        real = bool(name) and name != pdks.GPDK090
        root_ok = bool(root) and os.path.isdir(root)
        self.convert_button.enabled = not busy and real and root_ok and bool(self._file("convert.json"))
        has_spec = real and bool(self._file("characterize.json"))
        self.check_button.enabled = not busy and has_spec and root_ok
        self.extract_button.enabled = not busy and has_spec and root_ok
        self.netlist_only.enabled = bool(self._ctx.netlist())
        if not self._ctx.netlist():
            self.full.checked = True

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
        self._ctx.start(self.panel, runner.ScriptRun(self._ctx.engine_dir(), script, args, self._ctx.env()),
                        done)

    @guarded
    def _convert(self) -> None:
        if not self._ctx.can_start():
            return
        self.panel.clear()
        recipe = self._user_file("convert.json")
        self._start("WorkDir/pdk/pdk_convert.py", [recipe], self._after)

    @guarded
    def _check(self) -> None:
        if not self._ctx.can_start():
            return
        self.panel.clear()
        self._checks = {}
        self._pending = ["all"] + (["netlist"] if self._ctx.netlist() else [])
        self._next_check(0, [])

    @guarded
    def _next_check(self, code: int, events: list) -> None:
        if events:
            res = result_of(events)
            if code != 0 or not res:
                self._pending = []
                self.check_text.text = "Check failed (see the log)."
                self._after(code, events)
                return
            self._checks[self._last_scope] = res
        if not self._pending:
            self._show_checks()
            self._after(code, events)
            return
        self._last_scope = scope = self._pending.pop()
        spec = self._user_file("characterize.json")
        args = [spec, "--dry-run", "--models", scope]
        if scope == "netlist":
            args += ["--netlist", self._ctx.netlist()]
        self._start("WorkDir/pdk/characterize_pdk.py", args, self._next_check)

    def _show_checks(self) -> None:
        lines = []
        for scope, label in (("netlist", "Netlist only"), ("all", "All models")):
            r = self._checks.get(scope)
            if r is None:
                continue
            if r.get("key_matches") is False:
                lines.append("pdk.json was made from another spec, deck or PCell macro: extract all models again.")
            if r.get("unknown_models"):
                lines.append("%s: the PDK has no model %s — wrong PDK for this netlist?"
                             % (label, ", ".join(r["unknown_models"])))
            n = len(r.get("models", []))
            if not r.get("estimate_s"):
                lines.append("%s: nothing to measure, the rules are complete." % label)
            else:
                lines.append("%s: %d models, %d rings, %d structure pairs%s — about %s"
                             % (label, n, len(r.get("rings", [])), r.get("pairs", 0),
                                ", tracks" if r.get("tracks") else "", duration(r["estimate_s"])))
        self.check_text.text = "\n".join(lines)

    @guarded
    def _extract(self) -> None:
        if not self._ctx.can_start():
            return
        scope = self.values()["extract"]
        if scope == "netlist" and not self._ctx.netlist():
            return
        self.panel.clear()
        args = [self._user_file("characterize.json"), "--models", scope]
        if scope == "netlist":
            args += ["--netlist", self._ctx.netlist()]
        self._start("WorkDir/pdk/characterize_pdk.py", args, self._after)

    @guarded
    def _after(self, code: int, events: list) -> None:
        res = result_of(events)
        if code == 0 and res.get("path"):
            self.panel.say("wrote %s" % res["path"])
        self.refresh()
        self._ctx.changed()


# --- Devices -------------------------------------------------------------------------------------

_COLUMNS = ("Block", "Instance", "Model", "Class", "W µm", "L µm", "m", "Variants", "Path", "Problem")


class DevicesTab(pya.QWidget):
    """The blocks of the last Read netlist (013 JSON): one row per block, then groups, netlist
    dummies and dropped devices below."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = pya.QVBoxLayout(self)
        self.source = _label("Read a netlist on the Netlist tab.", self)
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
