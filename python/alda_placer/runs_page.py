"""The Runs and Subckts (all runs) levels of the Advanced… window.

Runs: a sweep bar (scope, parameter, values, combine, Add) and the runs table (Nominal first, one
row per run, one column per value set; an empty cell is inherited, its tooltip says from where).
Keyboard: Enter in Values adds, Delete clears the selected cells (inherited again) or removes the
selected rows. The runs go into the job as `top_runs` (runs.to_job).
Subckts: one row per subckt of the netlist, one column per runs.SUBCKT_KEYS; the values go into
the job as an inline `placer_map` (runs.placer_map) and apply in every run."""
from __future__ import annotations

from typing import Callable, List, Optional

import pya

from alda_placer import runs
from alda_placer.run_panel import guarded, wrapping_label

_FIRST = 2                      # columns: on, run, then one per (scope, key)
_WARN_VIEWS = 10                # plan P13: amber above, a question at Place above CONFIRM_VIEWS
CONFIRM_VIEWS = 25
_MUTED = pya.QColor(128, 128, 128)
_GONE = "⚠ not in the netlist: "


class _Values(pya.QLineEdit):
    """The sweep bar's values: Enter adds (the window's Enter must not close it)."""

    def __init__(self, page, parent):
        super().__init__(parent)
        self._page = page

    def keyPressEvent(self, event):
        try:
            if event.key() in (pya.Qt.Key_Return, pya.Qt.Key_Enter):
                self._page.add_sweep()
            else:
                pya.QLineEdit.keyPressEvent(self, event)
        except Exception:                   # a virtual of pya: nothing may escape (aborts KLayout)
            import traceback
            traceback.print_exc()


class _Table(pya.QTableWidget):
    """Delete / Backspace: page.delete_selected() (Runs: whole rows → remove those runs; else
    clear the cells)."""

    def __init__(self, page, parent):
        super().__init__(parent)
        self._page = page

    def keyPressEvent(self, event):
        try:
            if event.key() in (pya.Qt.Key_Delete, pya.Qt.Key_Backspace):
                self._page.delete_selected()
            else:
                pya.QTableWidget.keyPressEvent(self, event)
        except Exception:                   # a virtual of pya: nothing may escape
            import traceback
            traceback.print_exc()


class RunsPage(pya.QWidget):

    def __init__(self, saved: dict, global_job: Callable[[], dict], subckt_values: Callable[[], dict],
                 on_change, parent=None):
        """saved: settings' {"nominal": bool, "list": [{"enabled", "run"}]}; global_job(): the job
        without runs; subckt_values(): the Subckts level's values; on_change(): runs changed."""
        super().__init__(parent)
        self._global_job, self._subckt_values, self._on_change = global_job, subckt_values, on_change
        self.nominal = bool(saved.get("nominal", True))
        self.rows: List[dict] = [{"enabled": bool(r.get("enabled", True)), "run": r["run"]}
                                 for r in saved.get("list") or []]
        self._options: dict = {}            # key -> run_options entry; {} while not read
        self._scopes: List[str] = [runs.TOP]
        self._read = False                  # a netlist was read: subckts not in _scopes are gone
        self._refreshing = False
        layout = pya.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        bar = pya.QHBoxLayout()
        self.scope = pya.QComboBox(self)
        self.scope.toolTip = "TOP, or a subckt: the run changes only that subckt's placement"
        bar.addWidget(self.scope)
        self.param = pya.QComboBox(self)
        self.param.toolTip = "the value to vary (pick one in the list on the left too)"
        self.param.currentIndexChanged += self._param_changed
        bar.addWidget(self.param, 1)
        self.sweep = _Values(self, self)
        self.sweep.placeholderText = "0.5, 1, 2  or  0.5:0.5:2"
        self.sweep.toolTip = "values, or a range start:step:stop (end included); Enter adds"
        bar.addWidget(self.sweep, 1)
        self.combine = pya.QComboBox(self)
        self.combine.addItems([runs.ALL_COMBINATIONS, runs.ONE_AT_A_TIME])
        self.combine.toolTip = ("All combinations: every run so far once per value; One at a time: "
                                "one new run per value")
        bar.addWidget(self.combine)
        self.add_button = pya.QPushButton("Add", self)
        self.add_button.autoDefault = False
        self.add_button.clicked += self._add_clicked
        bar.addWidget(self.add_button)
        layout.addLayout(bar)
        self.message = wrapping_label("", self)
        layout.addWidget(self.message)

        self.table = _Table(self, self)
        self.table.itemChanged += self._item_changed
        layout.addWidget(self.table, 1)
        row = pya.QHBoxLayout()
        self.new_button = pya.QPushButton("Add run", self)
        self.new_button.toolTip = "an empty run (everything inherited); set its values in the table"
        self.new_button.autoDefault = False
        self.new_button.clicked += self._new_run
        row.addWidget(self.new_button)
        self.remove_button = pya.QPushButton("Remove selected", self)
        self.remove_button.toolTip = "remove the selected runs (Delete on whole rows does the same)"
        self.remove_button.autoDefault = False
        self.remove_button.clicked += self._remove_clicked
        row.addWidget(self.remove_button)
        row.addStretch(1)
        self.footer = pya.QLabel("", self)
        row.addWidget(self.footer)
        layout.addLayout(row)

    # --- model ----------------------------------------------------------------------------------

    def values(self) -> dict:
        """What settings.json keeps."""
        return {"nominal": self.nominal, "list": [dict(r) for r in self.rows]}

    def enabled_runs(self) -> List[dict]:
        return ([{}] if self.nominal else []) + [r["run"] for r in self.rows if r["enabled"]]

    def job_runs(self) -> Optional[list]:
        """`top_runs` of the job; None for the plain single run (only Nominal)."""
        if not any(r["enabled"] for r in self.rows):
            return None
        return [runs.to_job(run) for run in self.enabled_runs()]

    def count(self) -> int:
        """Runs Place starts (1 without runs)."""
        return max(1, len(self.enabled_runs())) if self.job_runs() else 1

    def set_runs(self, new_runs: List[dict], nominal: bool) -> None:
        """Replace every run (Import setup)."""
        self.rows = [{"enabled": True, "run": r} for r in new_runs]
        self.nominal = nominal
        self._changed()

    def named_subckts(self) -> List[str]:
        return sorted({s for r in self.rows for s in r["run"] if s != runs.TOP})

    # --- the engine's run keys, the netlist's subckts -------------------------------------------

    def set_options(self, run_options: Optional[list]) -> None:
        self._options = {o["key"]: o for o in run_options or []}
        self.param.blockSignals(True)
        try:
            self.param.clear()
            for o in run_options or []:
                self.param.addItem("%s — %s" % (o["key"], o["label"]), o["key"])
        finally:
            self.param.blockSignals(False)
        for w in (self.param, self.sweep, self.combine, self.add_button, self.new_button):
            w.enabled = bool(self._options)
        self.message.text = "" if self._options else "The engine's run keys are not read yet (or failed)."
        _refresh_shown(self)

    def set_scopes(self, subckts: Optional[List[str]]) -> None:
        """The subckts below the top of the last read netlist; None: none read."""
        current = self.scope.currentText
        self._read = subckts is not None
        self._scopes = [runs.TOP] + list(subckts or [])
        self.scope.clear()
        self.scope.addItems(self._scopes)
        self.scope.currentIndex = max(0, self.scope.findText(current))
        self.scope.visible = len(self._scopes) > 1
        _refresh_shown(self)

    def pick(self, key: str) -> None:
        """The catalogue's Enter: this parameter in the sweep bar, the cursor in Values."""
        self.param.currentIndex = max(0, self.param.findData(key))
        self.sweep.setFocus()
        self.sweep.selectAll()

    # --- sweep bar ------------------------------------------------------------------------------

    @guarded
    def _param_changed(self, _index) -> None:
        key = self.param.itemData(self.param.currentIndex) if self.param.currentIndex >= 0 else None
        o = self._options.get(key)
        if o:
            hint = ", ".join(o["choices"]) if o["kind"] == "choice" else "0.5, 1, 2  or  0.5:0.5:2"
            self.sweep.placeholderText = hint
            self.sweep.toolTip = "%s%s\n%s" % (o["help"], " [%s]" % o["unit"] if o["unit"] else "", hint)

    @guarded
    def _add_clicked(self) -> None:
        self.add_sweep()

    def add_sweep(self) -> None:
        key = self.param.itemData(self.param.currentIndex) if self.param.currentIndex >= 0 else None
        if key not in self._options:
            return
        try:
            values = runs.parse_values(self.sweep.text, self._options[key])
        except ValueError as e:
            self.message.text = "⚠ %s: %s" % (key, e)
            return
        scope = self.scope.currentText or runs.TOP
        old = [r["run"] for r in self.rows]
        new = runs.add_sweep(old, scope, key, values, self.combine.currentText)
        if self.combine.currentText == runs.ALL_COMBINATIONS and old:
            self.rows = [{"enabled": True, "run": r} for r in new]
        else:
            self.rows += [{"enabled": True, "run": r} for r in new[len(old):]]
        self.message.text = ""
        self.sweep.clear()
        self._changed()

    @guarded
    def _new_run(self) -> None:
        self.rows.append({"enabled": True, "run": {}})
        self._changed()

    # --- table ----------------------------------------------------------------------------------

    def _columns(self) -> list:
        return runs.columns([r["run"] for r in self.rows])

    def refresh(self) -> None:
        cols = self._columns()
        try:
            job = self._global_job()
        except ValueError:                  # bad Other keys: the window's preview says so
            job = {}
        subckt_values = self._subckt_values()
        self._refreshing = True
        try:
            t = self.table
            t.clear()
            t.columnCount = _FIRST + len(cols)
            t.rowCount = 1 + len(self.rows)
            gone = [c[0] for c in cols if self._read and c[0] not in self._scopes]
            t.setHorizontalHeaderLabels(["On", "Run"] + ["%s%s.%s" % ("⚠ " if c[0] in gone else "", c[0], c[1])
                                                         for c in cols])
            if gone:
                self.message.text = "%s%s (remove those values; Place is off)" % (
                    _GONE, ", ".join(sorted(set(gone))))
            elif self.message.text.startswith(_GONE):
                self.message.text = ""
            for i, entry in enumerate([{"enabled": self.nominal, "run": {}}] + self.rows):
                on = pya.QTableWidgetItem()
                on.flags = pya.Qt.ItemIsUserCheckable | pya.Qt.ItemIsEnabled | pya.Qt.ItemIsSelectable
                on.checkState = pya.Qt.Checked if entry["enabled"] else pya.Qt.Unchecked
                t.setItem(i, 0, on)
                name = pya.QTableWidgetItem("Nominal (global)" if i == 0 else "r%02d" % i)
                name.flags = pya.Qt.ItemIsEnabled | pya.Qt.ItemIsSelectable
                name.toolTip = runs_label(entry["run"]) if i else "the global settings, no run values"
                t.setItem(i, 1, name)
                for j, (scope, key) in enumerate(cols):
                    t.setItem(i, _FIRST + j, self._cell(i, entry["run"], scope, key, job, subckt_values))
            t.resizeColumnsToContents()
        finally:
            self._refreshing = False
        self._footer()

    def _cell(self, row: int, run: dict, scope: str, key: str, job: dict, subckt_values: dict):
        option = self._options.get(key, {"default": None})
        own = key in run.get(scope, {})
        value, source = runs.effective(scope, key, run, subckt_values, job, option)
        item = pya.QTableWidgetItem(_text(value) if own else "")
        item.toolTip = ("set in this run" if own else
                        "inherited: %s (%s)" % ("engine default" if value is None else _text(value), source))
        flags = pya.Qt.ItemIsEnabled | pya.Qt.ItemIsSelectable
        if row and key in self._options:
            flags |= pya.Qt.ItemIsEditable
        item.flags = flags
        if not own:
            item.setForeground(pya.QBrush(_MUTED))
        return item

    @guarded
    def _item_changed(self, item) -> None:
        if self._refreshing:
            return
        row, col = item.row(), item.column()
        if col == 0:
            on = item.checkState == pya.Qt.Checked
            if row == 0:
                self.nominal = on
            else:
                self.rows[row - 1]["enabled"] = on
            self._changed()
            return
        if row == 0 or col < _FIRST:
            return
        scope, key = self._columns()[col - _FIRST]
        run = self.rows[row - 1]["run"]
        text = item.text.strip()
        if not text:
            self._clear(run, scope, key)
        else:
            try:
                values = runs.parse_values(text, self._options[key])
                if len(values) != 1:
                    raise ValueError("one value per cell")
                run.setdefault(scope, {})[key] = values[0]
                self.message.text = ""
            except ValueError as e:
                self.refresh()
                self.message.text = "⚠ %s: %s" % (key, e)
                return
        self._changed()

    @staticmethod
    def _clear(run: dict, scope: str, key: str) -> None:
        run.get(scope, {}).pop(key, None)
        if scope in run and not run[scope]:
            del run[scope]

    @guarded
    def _remove_clicked(self) -> None:
        self._remove_rows(sorted({i.row() for i in self.table.selectedItems()}))

    def delete_selected(self) -> None:
        whole = sorted({ix.row() for ix in self.table.selectionModel.selectedRows()})
        if whole:
            self._remove_rows(whole)
            return
        cols = self._columns()
        for item in self.table.selectedItems():
            if item.row() > 0 and item.column() >= _FIRST:
                scope, key = cols[item.column() - _FIRST]
                self._clear(self.rows[item.row() - 1]["run"], scope, key)
        self._changed()

    def _remove_rows(self, table_rows: list) -> None:
        gone = {r - 1 for r in table_rows if r > 0}            # Nominal stays (untick it instead)
        self.rows = [r for i, r in enumerate(self.rows) if i not in gone]
        self._changed()

    def _changed(self) -> None:
        self.refresh()
        self._on_change()

    def _footer(self) -> None:
        n = self.count()
        text = "%d run%s → %d view%s" % (n, "" if n == 1 else "s", n, "" if n == 1 else "s")
        if not self.job_runs():
            text = "1 run (no run values: the global settings)"
        self.footer.text = text
        self.footer.styleSheet = "color: #b36b00;" if n > _WARN_VIEWS else ""
        self.footer.toolTip = ("many views: KLayout opens one per run (a question at Place above %d)"
                               % CONFIRM_VIEWS if n > _WARN_VIEWS else "")


def _refresh_shown(page) -> None:
    """Refresh a page only while it is shown: its refresh reads the job, which needs the whole
    placer window (the window refreshes a page when it shows it)."""
    if page.isVisible():
        page.refresh()


def _text(value) -> str:
    return "%g" % value if isinstance(value, float) else str(value)


def runs_label(run: dict) -> str:
    """'TOP.wl=10, comp_core.ar=0.2' as the engine labels a run; {} = 'nominal'."""
    return ", ".join("%s.%s=%s" % (s, k, _text(v)) for s, kv in run.items() for k, v in kv.items()) or "nominal"


class SubcktsPage(pya.QWidget):

    def __init__(self, saved: dict, global_job: Callable[[], dict], line_map: Callable[[], object],
                 on_change, parent=None):
        """saved: settings' {subckt: {run key: value}}; global_job(): the whole job; line_map():
        the placer_map option line of Global (None: no line)."""
        super().__init__(parent)
        self._global_job, self._line_map, self._on_change = global_job, line_map, on_change
        self.values_: dict = {s: dict(v) for s, v in (saved or {}).items()}
        self._options: dict = {}
        self._subckts: List[str] = []
        self._read = False
        self._refreshing = False
        layout = pya.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(wrapping_label("Per subckt, in every run (a run's own value beats these). "
                                        "An empty cell is inherited: its tooltip says from where.", self))
        self.message = wrapping_label("", self)
        layout.addWidget(self.message)
        self.table = _Table(self, self)
        self.table.itemChanged += self._item_changed
        layout.addWidget(self.table, 1)

    def values(self) -> dict:
        """What settings.json keeps (also subckts of an older netlist)."""
        return {s: dict(v) for s, v in self.values_.items() if v}

    def set_values(self, values: dict) -> None:
        """Replace every value (Import setup)."""
        self.values_ = {s: dict(v) for s, v in values.items()}
        self._changed()

    def set_options(self, run_options: Optional[list]) -> None:
        self._options = {o["key"]: o for o in run_options or [] if o["key"] in runs.SUBCKT_KEYS}
        _refresh_shown(self)

    def set_subckts(self, subckts: Optional[List[str]]) -> None:
        """The subckts below the top of the last read netlist; None: none read."""
        self._read = subckts is not None
        self._subckts = list(subckts or [])
        _refresh_shown(self)

    def keys(self) -> List[str]:
        return [k for k in runs.SUBCKT_KEYS if k in self._options]

    def pick(self, key: str) -> None:
        """The catalogue's Enter: the cell of this key in the current row."""
        if key in self.keys() and self.table.rowCount:
            row = max(0, self.table.currentRow)
            self.table.setCurrentCell(row, self.keys().index(key))
            self.table.setFocus()
            self.table.editItem(self.table.item(row, self.keys().index(key)))

    def _rows(self) -> List[str]:
        """The netlist's subckts, then the ones with values the netlist does not have."""
        return self._subckts + sorted(s for s in self.values() if s not in self._subckts)

    def refresh(self) -> None:
        try:
            job = self._global_job()
        except ValueError:
            job = {}
        keys, rows = self.keys(), self._rows()
        self._refreshing = True
        try:
            t = self.table
            t.clear()
            t.columnCount, t.rowCount = len(keys), len(rows)
            t.setHorizontalHeaderLabels(keys)
            t.setVerticalHeaderLabels(rows)
            for i, subckt in enumerate(rows):
                for j, key in enumerate(keys):
                    own = key in self.values_.get(subckt, {})
                    value, source = runs.effective(runs.TOP, key, {}, {}, job, self._options[key])
                    item = pya.QTableWidgetItem(_text(self.values_[subckt][key]) if own else "")
                    item.toolTip = ("set for %s in every run" % subckt if own else "inherited: %s (%s)"
                                    % ("engine default" if value is None else _text(value), source))
                    if not own:
                        item.setForeground(pya.QBrush(_MUTED))
                    t.setItem(i, j, item)
            t.resizeColumnsToContents()
        finally:
            self._refreshing = False
        notes = []
        if not self._subckts:
            notes.append("Read a netlist with subckts first (Netlist → Read)." if not self._read
                         else "The netlist has no subckts below the top.")
        gone = [s for s in self.values() if s not in self._subckts]
        if gone and self._read:
            notes.append("⚠ not in the netlist: %s (clear those rows; Place is off)" % ", ".join(gone))
        if self.values() and job.get("placer_map") != runs.placer_map(self.values()):
            notes.append("⚠ placer_map in Other keys (JSON) replaces these values.")
        elif self.values() and self._line_map():
            notes.append("These values replace the placer_map line of Global.")
        self.message.text = "\n".join(notes)

    @guarded
    def _item_changed(self, item) -> None:
        if self._refreshing:
            return
        subckt, key = self._rows()[item.row()], self.keys()[item.column()]
        text = item.text.strip()
        if not text:
            self.values_.get(subckt, {}).pop(key, None)
        else:
            try:
                values = runs.parse_values(text, self._options[key])
                if len(values) != 1:
                    raise ValueError("one value per cell")
                self.values_.setdefault(subckt, {})[key] = values[0]
            except ValueError as e:
                self.refresh()
                self.message.text = "⚠ %s.%s: %s" % (subckt, key, e)
                return
        self._changed()

    def delete_selected(self) -> None:
        rows, keys = self._rows(), self.keys()
        for item in self.table.selectedItems():
            self.values_.get(rows[item.row()], {}).pop(keys[item.column()], None)
        self._changed()

    def _changed(self) -> None:
        self.refresh()
        self._on_change()
