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

from alda_placer import engine, params, pdks, runner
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
        self._param_jsons = []          # the engine's JSON of every parameter file (found + chosen)
        self._param_text = ""           # those files, for the summary line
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
                                                                       stop_after="generate"),
                                         self._ctx.env()), self._done)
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
        self._ctx.rules_needed = False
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
            self._ctx.rules_needed = ("models missing" in msg or "no folder" in msg
                                      or "no single PDK knows" in msg)
            if "no single PDK knows" in msg and not self._ctx.job_inputs().get("pdk"):
                self.summary.text = ("⚠ No PDK with rules knows this netlist's models: choose its PDK "
                                     "in step 2 and click Prepare rules. The netlist is read again after.")
                unsupported = pdks.unsupported(self._ctx.engine_dir(), self._ctx.pdk_root())
                if unsupported:
                    self._ctx.panel.tell(
                        "⚠ No PDK with rules knows this netlist's models. Not supported yet in this "
                        "PDK root (no dictionary): %s. Step 2 → How to add… says how to write one."
                        % ", ".join(unsupported))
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
        if self._param_text:
            notes.append("parameters: " + self._param_text)
        self.summary.text = text + ("  (%s)" % ", ".join(notes) if notes else "")
        self.summary.toolTip = "Models: %s\nSubckts: %s" % (", ".join(gen.get("models", [])) or "-",
                                                             ", ".join(gen.get("subckts", [])) or "-")
        self._ctx.rules_needed = False
        self._ctx.detected_pdk = gen.get("pdk")
        self._ctx.subckts = gen.get("subckts", [])
        self.devices_button.enabled = bool(path)
        self._ctx.netlist_read(path)


# --- 2 PDK ---------------------------------------------------------------------------------------

README_ADD = "https://github.com/W0lfn3r/klayout-alda-placer#adding-a-pdk"


def how_to_add(name: str, engine_dir: str) -> str:
    """What a user does to make PDK `name` placeable (the "How to add…" message and the log)."""
    supported = [e.root_name for e in pdks.catalog(engine_dir, "") if e.state != pdks.BUILTIN]
    return ("%s has no dictionary yet. The dictionary (convert.json) tells the rule extractor how "
            "the PDK's KLayout PCells become the models of a netlist: PCell macro, layer file, DRC "
            "decks, SPICE models, and per device family which PCell and parameters draw which "
            "model.\n\n"
            "To add it: put %s in\n%s\n(start from a shipped dictionary: %s). Then choose %s here "
            "and click Prepare rules; the netlist is read again after.\n\n"
            "Supported now: %s.\n\nDetails: %s" % (
                name, "convert.json", pdks.user_dir(name),
                ", ".join(os.path.join(engine_dir, "WorkDir", "pdk", n, "convert.json")
                          for n in pdks.names(engine_dir) if pdks.find(n, engine_dir, "convert.json")
                          and pdks.find(n, engine_dir, "convert.json").startswith(engine_dir)) or "none",
                name, ", ".join(supported) or "none", README_ADD))

class PdkStep(pya.QGroupBox):
    """PDK and $PDK_ROOT, one status line, and Prepare rules: makes the spec from the dictionary
    when there is none, estimates the extraction (dry run), asks, extracts, then the netlist is
    read again. The PDK list holds every PDK of the root and every PDK with a dictionary, each with
    its state in words (pdks.catalog); a row's data is the name the engine knows it by."""

    def __init__(self, ctx, parent=None):
        super().__init__("2   PDK", parent)
        self._ctx = ctx
        s = ctx.settings
        layout = pya.QVBoxLayout(self)
        form = form_layout()
        self.name = pya.QComboBox(self)
        self.name.toolTip = ("the PDKs of the PDK root and those with a dictionary, with their state; "
                             "(detect…) picks the one whose rules know every model of the netlist")
        form.addRow("PDK:", self.name)
        self.pdk_root = pya.QLineEdit(s.get("pdk_root", os.environ.get("PDK_ROOT", "")), self)
        self.pdk_root.placeholderText = "folder holding <pdk>/libs.tech/klayout ($PDK_ROOT)"
        self.pdk_root.editingFinished += self._root_changed
        form.addRow("PDK root:", _path_row(self, self.pdk_root, self._browse))
        layout.addLayout(form)
        self._entries = {}
        self.reload_names(s.get("pdk", ""))
        self.name.currentIndexChanged += self._name_changed
        row = pya.QHBoxLayout()
        self.status = _label("", self)
        row.addWidget(self.status, 1)
        self.help_button = pya.QPushButton("How to add…", self)
        self.help_button.toolTip = "how to write the dictionary that makes this PDK placeable"
        self.help_button.clicked += self._how_to_add
        row.addWidget(self.help_button, 0, pya.Qt.AlignTop)
        self.folder_button = pya.QPushButton("Open folder", self)
        self.folder_button.toolTip = "this PDK's folder of dictionary and rules"
        self.folder_button.clicked += self._open_folder
        row.addWidget(self.folder_button, 0, pya.Qt.AlignTop)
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

    def reload_names(self, keep: str = None) -> None:
        """Fill the PDK list again (engine folder, PDK root or rules changed); keeps the choice,
        also one the new root does not hold."""
        if keep is None:
            keep = self.values()["pdk"]
        root = self.pdk_root.text.strip()
        entries = pdks.catalog(self._ctx.engine_dir(), root)
        if keep and keep not in [e.key for e in entries]:
            entries.insert(0, pdks.entry(keep, self._ctx.engine_dir(), root))
        self._entries = {e.key: e for e in entries}
        self.name.blockSignals(True)
        try:
            self.name.clear()
            self.name.addItem(_AUTO, "")
            for e in entries:
                self.name.addItem(e.label(), e.key)
            index = self.name.findData(keep) if keep else 0
            self.name.currentIndex = max(index, 0)
        finally:
            self.name.blockSignals(False)

    def values(self) -> dict:
        index = self.name.currentIndex
        key = self.name.itemData(index) if index >= 0 else ""
        return {"pdk": key or "", "pdk_root": self.pdk_root.text.strip(),
                "extract": "all" if self.all_models.checked else "netlist"}

    def selected(self) -> str:
        """The PDK this step works on: the chosen one, else the one the last read detected."""
        return self.values()["pdk"] or self._ctx.detected_pdk or ""

    def entry(self, name: str = None):
        name = self.selected() if name is None else name
        if not name:
            return None
        return self._entries.get(name) or pdks.entry(name, self._ctx.engine_dir(), self.values()["pdk_root"])

    def root_name(self) -> str:
        """The PDK root folder of the selected PDK ($PDK of engine processes), "" if none."""
        e = self.entry()
        return e.root_name if e and e.state != pdks.BUILTIN else ""

    @guarded
    def _name_changed(self, _index) -> None:
        e = self.entry(self.values()["pdk"])
        if e and e.state == pdks.NO_DICTIONARY:
            self._ctx.panel.tell("%s has no dictionary yet, so it cannot be placed: “How to add…” in "
                                 "step 2 says how to write one (README: Adding a PDK)." % e.root_name)
        self._ctx.changed()

    @guarded
    def _root_changed(self) -> None:
        self.reload_names()
        self._ctx.changed()

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getExistingDirectory(self, "PDK root ($PDK_ROOT)", self.pdk_root.text)
        if path:
            self.pdk_root.text = path
            self._root_changed()

    def _file(self, filename: str):
        return pdks.find(self.selected(), self._ctx.engine_dir(), filename)

    @guarded
    def _how_to_add(self) -> None:
        name = (self.entry() and self.entry().root_name) or "<pdk>"
        pya.QMessageBox.information(self, "ALDA Placer: add a PDK", how_to_add(name, self._ctx.engine_dir()))

    @guarded
    def _open_folder(self) -> None:
        name = self.selected()
        if name:
            folder = pdks.user_dir(name)
            os.makedirs(folder, exist_ok=True)
            pya.QDesktopServices.openUrl(pya.QUrl.fromLocalFile(folder))

    @guarded
    def refresh(self) -> None:
        """Status line and which buttons apply."""
        name, root = self.selected(), self.values()["pdk_root"]
        e = self.entry()
        can, help_ = False, False
        if not name:
            unsupported = [x.root_name for x in self._entries.values() if x.state == pdks.NO_DICTIONARY]
            if self._ctx.rules_needed:
                self.status.text = "⚠ No PDK with rules knows this netlist's models: choose its PDK above."
                if unsupported:
                    self.status.text += " Not supported yet in this root: %s." % ", ".join(unsupported)
            else:
                self.status.text = "Detected when the netlist is read."
        elif e.state == pdks.BUILTIN:
            self.status.text = "gpdk090: built-in demo PDK, no rules needed, no GDS."
        elif e.state == pdks.NO_DICTIONARY:
            help_ = True
            self.status.text = ("⚠ %s: not supported yet. A dictionary (convert.json) tells the "
                                "extractor how its PCells become netlist models: “How to add…”." % e.root_name)
        elif not root:
            self.status.text = "⚠ Set the PDK root: the folder holding %s/ ($PDK_ROOT)." % e.root_name
        elif not os.path.isdir(root):
            self.status.text = "⚠ PDK root: no such folder."
        elif not e.installed:
            self.status.text = "⚠ %s is not in this PDK root: choose the root that holds it." % e.root_name
        else:
            can = True
            if self._ctx.rules_needed:
                self.status.text = ("⚠ %s: rules missing for this netlist's models → Prepare rules."
                                    % e.root_name)
            elif e.state == pdks.READY:
                self.status.text = "✓ %s: rules for all %d models." % (e.root_name, e.total)
            elif e.state == pdks.PARTIAL:
                self.status.text = ("✓ %s: %s. Other netlists' models are measured when they "
                                    "need them." % (e.root_name, e.words()))
            else:
                self.status.text = "⚠ %s: no rules yet → Prepare rules (a few minutes)." % e.root_name
        self.status.toolTip = "PDK folder: %s" % pdks.user_dir(name) if name else ""
        self.prepare_button.enabled = can and self._ctx.idle() and self._ctx.engine_ready()
        self.prepare_button.visible = not help_
        self.help_button.visible = help_
        self.folder_button.visible = bool(name) and e.state != pdks.BUILTIN
        self.all_models.visible = can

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
