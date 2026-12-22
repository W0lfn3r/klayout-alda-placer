"""Runs Matrix tab of the Advanced placement settings window.

Shows the runs expanded from Setup sweeps (All combinations, Paired 1-to-1, or One at a time) plus
any hand-picked custom runs (+ Add run, + Add column). Real QCheckBox cell widgets ensure every
row's On toggle renders reliably across macOS dark/light themes, and empty cells display their
inherited value in muted italics.
"""
from __future__ import annotations

from typing import Callable, List, Optional, Tuple

import pya

from alda_placer import runs
from alda_placer.run_panel import guarded, wrapping_label

_FIRST = 2                      # columns: On, Run, then one per (scope, key)
_WARN_VIEWS = 10
CONFIRM_VIEWS = 25
_MUTED = pya.QColor(135, 135, 135)
_AMBER = "#d9822b"
_GONE = "⚠ not in the netlist: "


class _Table(pya.QTableWidget):
    """Delete / Backspace removes selected custom rows or clears selected custom cells."""

    def __init__(self, page, parent):
        super().__init__(parent)
        self._page = page

    def keyPressEvent(self, event):
        try:
            if event.key() in (pya.Qt.Key_Delete, pya.Qt.Key_Backspace):
                self._page.delete_selected()
            else:
                pya.QTableWidget.keyPressEvent(self, event)
        except Exception:                   # pya virtual: never let an exception escape
            import traceback
            traceback.print_exc()


class RunsPage(pya.QWidget):

    def __init__(self, saved: dict, global_job: Callable[[], dict],
                 subckt_values: Callable[[], dict], on_change, parent=None):
        super().__init__(parent)
        self._global_job, self._subckt_values, self._on_change = global_job, subckt_values, on_change
        self.nominal = bool(saved.get("nominal", True))
        self.sweeps: List[dict] = [dict(s) for s in saved.get("sweeps") or []]
        self._swept_enabled: List[bool] = [bool(x) for x in saved.get("swept_enabled") or []]
        self.rows: List[dict] = [{"enabled": bool(r.get("enabled", True)), "run": _copy_run(r["run"])}
                                 for r in saved.get("list") or []]
        self.extra_cols: List[Tuple[str, str]] = [tuple(c) for c in saved.get("extra_cols") or []]
        self._options: dict = {}
        self._scopes: List[str] = [runs.TOP]
        self._read = False
        self._refreshing = False
        self._note = ""

        layout = pya.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Header controls: combine mode + Include Nominal
        top = pya.QHBoxLayout()
        top.addWidget(pya.QLabel("Combine sweeps:", self))
        self.combine = pya.QComboBox(self)
        self.combine.addItems(list(runs.COMBINE_MODES))
        saved_mode = saved.get("combine", runs.ALL_COMBINATIONS)
        self.combine.currentIndex = max(0, self.combine.findText(saved_mode))
        self.combine.toolTip = ("All combinations: Cartesian product; Paired (1-to-1): zip sweeps "
                                "by index; One at a time: vary one parameter per run")
        self.combine.currentIndexChanged += self._combine_changed
        top.addWidget(self.combine)
        self.nominal_box = pya.QCheckBox("Include Nominal", self)
        self.nominal_box.checked = self.nominal
        self.nominal_box.toggled += self._nominal_toggled
        top.addWidget(self.nominal_box)
        top.addStretch(1)
        self.footer = pya.QLabel("", self)
        top.addWidget(self.footer)
        layout.addLayout(top)

        self.message = wrapping_label("", self)
        layout.addWidget(self.message)

        self.table = _Table(self, self)
        self.table.verticalHeader.visible = False
        self.table.itemChanged += self._item_changed
        layout.addWidget(self.table, 1)

        # Bottom toolbar: + Add run, Remove selected, + Add column (scope.key)
        bar = pya.QHBoxLayout()
        self.new_button = pya.QPushButton("+ Add run", self)
        self.new_button.autoDefault = False
        self.new_button.toolTip = "Add a custom run row (everything starts inherited; edit cells directly)"
        self.new_button.clicked += self._new_run
        bar.addWidget(self.new_button)
        self.remove_button = pya.QPushButton("Remove selected", self)
        self.remove_button.autoDefault = False
        self.remove_button.toolTip = "Remove selected run rows"
        self.remove_button.clicked += self._remove_clicked
        bar.addWidget(self.remove_button)
        self.clear_button = pya.QPushButton("Clear all", self)
        self.clear_button.autoDefault = False
        self.clear_button.toolTip = "Remove all sweeps and custom runs"
        self.clear_button.clicked += self._clear_all
        bar.addWidget(self.clear_button)
        bar.addStretch(1)
        self.col_scope = pya.QComboBox(self)
        self.col_scope.toolTip = "Scope for the parameter column to add"
        bar.addWidget(self.col_scope)
        self.col_param = pya.QComboBox(self)
        self.col_param.toolTip = "Parameter column to add to the runs table"
        bar.addWidget(self.col_param)
        self.add_col_button = pya.QPushButton("+ Add column", self)
        self.add_col_button.autoDefault = False
        self.add_col_button.clicked += self._add_column
        bar.addWidget(self.add_col_button)
        layout.addLayout(bar)

    # --- model & settings -----------------------------------------------------------------------

    def values(self) -> dict:
        return {"nominal": self.nominal, "combine": self.combine.currentText,
                "sweeps": [dict(s, values=list(s["values"])) for s in self.sweeps],
                "swept_enabled": list(self._swept_enabled),
                "extra_cols": [list(c) for c in self.extra_cols],
                "list": [{"enabled": r["enabled"], "run": _copy_run(r["run"])} for r in self.rows]}

    def load_values(self, saved: dict) -> None:
        self.nominal = bool(saved.get("nominal", True))
        self.sweeps = [dict(s, values=list(s["values"])) for s in saved.get("sweeps") or []]
        self._swept_enabled = [bool(x) for x in saved.get("swept_enabled") or []]
        self.rows = [{"enabled": bool(r.get("enabled", True)), "run": _copy_run(r["run"])}
                     for r in saved.get("list") or []]
        self.extra_cols = [tuple(c) for c in saved.get("extra_cols") or []]
        self._note = ""
        self.combine.blockSignals(True)
        self.nominal_box.blockSignals(True)
        try:
            self.combine.currentIndex = max(0, self.combine.findText(
                saved.get("combine", runs.ALL_COMBINATIONS)))
            self.nominal_box.checked = self.nominal
        finally:
            self.combine.blockSignals(False)
            self.nominal_box.blockSignals(False)
        self._changed()

    def set_runs(self, new_runs: List[dict], nominal: bool) -> None:
        """Replace sweeps and rows with explicit runs (Import setup)."""
        self.sweeps = []
        self._swept_enabled = []
        self.extra_cols = []
        self.rows = [{"enabled": True, "run": _copy_run(r)} for r in new_runs]
        self.nominal = nominal
        self._note = ""
        self.nominal_box.blockSignals(True)
        try:
            self.nominal_box.checked = nominal
        finally:
            self.nominal_box.blockSignals(False)
        self._changed()

    def set_sweep(self, scope: str, key: str, values: list, spec: str = "") -> None:
        """Set or clear a Setup sweep for (scope, key)."""
        self.sweeps = [s for s in self.sweeps if not (s["scope"] == scope and s["key"] == key)]
        if values:
            self.sweeps.append({"scope": scope, "key": key, "values": list(values), "spec": spec})
        self._swept_enabled = []
        self._note = ""
        self._changed()

    def get_sweep(self, scope: str, key: str) -> Optional[dict]:
        return next((s for s in self.sweeps if s["scope"] == scope and s["key"] == key), None)

    def _swept_entries(self) -> Tuple[List[dict], str]:
        expanded, warn = runs.expand_sweeps(self.sweeps, self.combine.currentText)
        if len(self._swept_enabled) != len(expanded):
            self._swept_enabled = [True] * len(expanded)
        return [{"enabled": en, "run": r, "swept": True}
                for en, r in zip(self._swept_enabled, expanded)], warn

    def _all_non_nominal(self) -> Tuple[List[dict], str]:
        swept, warn = self._swept_entries()
        custom = [{"enabled": r["enabled"], "run": r["run"], "swept": False} for r in self.rows]
        return swept + custom, warn

    def enabled_runs(self) -> List[dict]:
        entries, _ = self._all_non_nominal()
        return ([{}] if self.nominal else []) + [e["run"] for e in entries if e["enabled"]]

    def job_runs(self) -> Optional[list]:
        """`top_runs` of the job; None for a plain single run (only Nominal)."""
        entries, _ = self._all_non_nominal()
        if not any(e["enabled"] for e in entries):
            return None
        return [runs.to_job(run) for run in self.enabled_runs()]

    def count(self) -> int:
        return max(1, len(self.enabled_runs())) if self.job_runs() else 1

    def all_runs_for_stale(self) -> List[dict]:
        entries, _ = self._all_non_nominal()
        return [e["run"] for e in entries] + [{s["scope"]: {s["key"]: 1}} for s in self.sweeps]

    # --- options & scopes -----------------------------------------------------------------------

    def set_options(self, run_options: Optional[list]) -> None:
        self._options = {o["key"]: o for o in run_options or []}
        self.col_param.blockSignals(True)
        try:
            self.col_param.clear()
            for o in run_options or []:
                self.col_param.addItem(o["key"], o["key"])
        finally:
            self.col_param.blockSignals(False)
        for w in (self.new_button, self.col_param, self.add_col_button):
            w.enabled = bool(self._options)
        if self.isVisible():
            self.refresh()

    def set_scopes(self, subckts: Optional[List[str]]) -> None:
        current = self.col_scope.currentText
        self._read = subckts is not None
        self._scopes = [runs.TOP] + list(subckts or [])
        self.col_scope.clear()
        self.col_scope.addItems(self._scopes)
        self.col_scope.currentIndex = max(0, self.col_scope.findText(current))
        self.col_scope.visible = len(self._scopes) > 1
        if self.isVisible():
            self.refresh()

    # --- table rendering ------------------------------------------------------------------------

    def _columns(self) -> List[Tuple[str, str]]:
        entries, _ = self._all_non_nominal()
        cols = list(runs.columns([e["run"] for e in entries]))
        for c in self.extra_cols:
            if c not in cols:
                cols.append(c)
        return cols

    def refresh(self) -> None:
        cols = self._columns()
        entries, warn = self._all_non_nominal()
        try:
            job = self._global_job()
        except ValueError:
            job = {}
        subckt_values = self._subckt_values()
        table_entries = ([{"enabled": self.nominal, "run": {}, "nominal": True}] if self.nominal else []) + entries
        self._table_entries = table_entries
        self._refreshing = True
        try:
            t = self.table
            t.clear()
            t.columnCount = _FIRST + len(cols)
            t.rowCount = len(table_entries)
            gone = [c[0] for c in cols if self._read and c[0] not in self._scopes]
            t.setHorizontalHeaderLabels(
                ["On", "Run"] + ["%s%s.%s" % ("⚠ " if c[0] in gone else "", c[0], c[1]) for c in cols])
            run_num = 0
            for i, entry in enumerate(table_entries):
                t.setCellWidget(i, 0, self._checkbox(i, entry["enabled"]))
                if entry.get("nominal"):
                    label, tip = "Nominal (global)", "Global settings with no per-run overrides"
                else:
                    run_num += 1
                    is_custom = not entry.get("swept")
                    label = "r%02d (custom)" % run_num if is_custom else "r%02d" % run_num
                    tip = (runs_label(entry["run"]) + (" — custom row (not from Setup sweeps)" if is_custom else ""))
                name = pya.QTableWidgetItem(label)
                name.flags = pya.Qt.ItemIsEnabled | pya.Qt.ItemIsSelectable
                name.toolTip = tip
                t.setItem(i, 1, name)
                for j, (scope, key) in enumerate(cols):
                    t.setItem(i, _FIRST + j, self._cell(entry, scope, key, job, subckt_values))
            t.resizeColumnsToContents()
            t.setColumnWidth(0, 36)
        finally:
            self._refreshing = False
        notes = []
        if gone:
            notes.append("%s%s (remove those values; Place is off)" % (_GONE, ", ".join(sorted(set(gone)))))
        if warn:
            notes.append("⚠ " + warn)
        if self._note:
            notes.append(self._note)
        elif self.sweeps and self.rows:
            notes.append("%d swept + %d custom run%s (custom rows are saved separately from Setup sweeps)."
                         % (len(self._swept_enabled), len(self.rows), "" if len(self.rows) == 1 else "s"))
        self.message.text = "\n".join(notes)
        self.message.styleSheet = ("color: %s;" % _AMBER) if (gone or warn) else ""
        self._update_footer()

    def _checkbox(self, row: int, checked: bool) -> pya.QWidget:
        box = pya.QWidget(self.table)
        lay = pya.QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setAlignment(pya.Qt.AlignCenter)
        cb = pya.QCheckBox(box)
        cb.checked = checked
        cb.toggled += self._toggler(row)
        lay.addWidget(cb)
        return box

    def _toggler(self, row: int):
        @guarded
        def toggle(self_unused, on):
            self._set_enabled(row, on)
        return lambda on: toggle(self, on)

    def _set_enabled(self, row: int, on: bool) -> None:
        if self._refreshing or row >= len(self._table_entries):
            return
        entry = self._table_entries[row]
        if entry.get("nominal"):
            self.nominal = on
            self.nominal_box.blockSignals(True)
            try:
                self.nominal_box.checked = on
            finally:
                self.nominal_box.blockSignals(False)
            self._changed()
            return
        offset = 1 if self.nominal else 0
        idx = row - offset
        n_swept = len(self._swept_enabled)
        if idx < n_swept:
            self._swept_enabled[idx] = on
        else:
            self.rows[idx - n_swept]["enabled"] = on
        self._update_footer()
        self._on_change()

    def _cell(self, entry: dict, scope: str, key: str, job: dict, subckt_values: dict):
        option = self._options.get(key, {"default": None})
        run = entry["run"]
        own = key in run.get(scope, {})
        value, source = runs.effective(scope, key, run, subckt_values, job, option)
        shown = _text(value) if own else ("%s" % ("default" if value is None else _text(value)))
        item = pya.QTableWidgetItem(shown)
        item.toolTip = ("Set in this run" if own else
                        "Inherited: %s (%s)" % ("engine default" if value is None else _text(value), source))
        flags = pya.Qt.ItemIsEnabled | pya.Qt.ItemIsSelectable
        if not entry.get("nominal") and key in self._options:
            flags |= pya.Qt.ItemIsEditable
        item.flags = flags
        if not own:
            item.setForeground(pya.QBrush(_MUTED))
            font = item.font
            font.setItalic(True)
            item.setFont(font)
        return item

    # --- edits & actions ------------------------------------------------------------------------

    @guarded
    def _combine_changed(self, _index) -> None:
        self._swept_enabled = []
        self._changed()

    @guarded
    def _nominal_toggled(self, on) -> None:
        self.nominal = bool(on)
        self._changed()

    @guarded
    def _new_run(self) -> None:
        self.rows.append({"enabled": True, "run": {}})
        self._changed()

    @guarded
    def _add_column(self) -> None:
        scope = self.col_scope.currentText or runs.TOP
        key = self.col_param.itemData(self.col_param.currentIndex) if self.col_param.currentIndex >= 0 else None
        if not key:
            return
        if scope != runs.TOP and key not in runs.SUBCKT_KEYS:
            self._note = "⚠ %s applies only to TOP (not subcircuits)." % key
            self.refresh()
            return
        if (scope, key) not in self.extra_cols:
            self.extra_cols.append((scope, key))
        self._note = ""
        self._changed()

    def _detach_sweeps_if_needed(self) -> None:
        """Convert active sweeps to explicit rows before editing a swept cell."""
        if not self.sweeps:
            return
        swept, _ = self._swept_entries()
        self.rows = [{"enabled": e["enabled"], "run": _copy_run(e["run"])} for e in swept] + self.rows
        self.sweeps = []
        self._swept_enabled = []
        self._note = "Edited manually: sweeps were converted to editable runs."

    @guarded
    def _item_changed(self, item) -> None:
        if self._refreshing:
            return
        row, col = item.row(), item.column()
        if col < _FIRST or row >= len(self._table_entries):
            return
        entry = self._table_entries[row]
        if entry.get("nominal"):
            return
        scope, key = self._columns()[col - _FIRST]
        text = item.text.strip()
        if entry.get("swept"):
            self._detach_sweeps_if_needed()
            idx = row - (1 if self.nominal else 0)
            run = self.rows[idx]["run"]
        else:
            idx = row - (1 if self.nominal else 0) - len(self._swept_enabled)
            run = self.rows[idx]["run"]
        choices = self._options[key].get("choices") or ()
        if not text or (text == "default" and "default" not in choices):
            _clear_key(run, scope, key)
        else:
            try:
                values = runs.parse_values(text, self._options[key])
                if len(values) != 1:
                    raise ValueError("one value per cell")
                run.setdefault(scope, {})[key] = values[0]
            except ValueError as e:
                self.refresh()
                self.message.text = "⚠ %s: %s" % (key, e)
                self.message.styleSheet = "color: %s;" % _AMBER
                return
        self._changed()

    @guarded
    def _remove_clicked(self) -> None:
        self._remove_table_rows(sorted({i.row() for i in self.table.selectedItems()}))

    @guarded
    def _clear_all(self) -> None:
        self.sweeps = []
        self._swept_enabled = []
        self.rows = []
        self.extra_cols = []
        self._note = ""
        self._changed()

    def delete_selected(self) -> None:
        whole = sorted({ix.row() for ix in self.table.selectionModel.selectedRows()})
        if whole:
            self._remove_table_rows(whole)
            return
        cols = self._columns()
        touched = False
        for item in self.table.selectedItems():
            row, col = item.row(), item.column()
            if col < _FIRST or row >= len(self._table_entries):
                continue
            entry = self._table_entries[row]
            if entry.get("nominal"):
                continue
            if entry.get("swept"):
                self._detach_sweeps_if_needed()
                idx = row - (1 if self.nominal else 0)
                run = self.rows[idx]["run"]
            else:
                idx = row - (1 if self.nominal else 0) - len(self._swept_enabled)
                run = self.rows[idx]["run"]
            scope, key = cols[col - _FIRST]
            _clear_key(run, scope, key)
            touched = True
        if touched:
            self._changed()

    def _remove_table_rows(self, table_rows: list) -> None:
        if any(r < len(self._table_entries) and self._table_entries[r].get("swept") for r in table_rows):
            self._detach_sweeps_if_needed()
        offset = (1 if self.nominal else 0) + len(self._swept_enabled)
        gone = {r - offset for r in table_rows if r >= offset}
        self.rows = [r for i, r in enumerate(self.rows) if i not in gone]
        self._changed()

    def _changed(self) -> None:
        self.refresh()
        self._on_change()

    def _update_footer(self) -> None:
        n = self.count()
        text = ("%d run%s → %d view%s" % (n, "" if n == 1 else "s", n, "" if n == 1 else "s")
                if self.job_runs() else "1 run (global settings)")
        self.footer.text = text
        self.footer.styleSheet = ("color: %s;" % _AMBER) if n > _WARN_VIEWS else ""
        self.footer.toolTip = ("KLayout opens one view per run (confirmation above %d)" % CONFIRM_VIEWS
                               if n > _WARN_VIEWS else "")


def _copy_run(run: dict) -> dict:
    return {s: dict(kv) for s, kv in run.items()}


def _clear_key(run: dict, scope: str, key: str) -> None:
    run.get(scope, {}).pop(key, None)
    if scope in run and not run[scope]:
        del run[scope]


def _text(value) -> str:
    return "%g" % value if isinstance(value, float) else str(value)


def runs_label(run: dict) -> str:
    """'TOP.wl=10, comp_core.ar=0.2' as the engine labels a run; {} = 'nominal'."""
    return ", ".join("%s.%s=%s" % (s, k, _text(v)) for s, kv in run.items() for k, v in kv.items()) or "nominal"
