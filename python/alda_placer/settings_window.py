"""The settings window (Placement → Advanced…): the levels of the job on the left (Global only
for now), the engine's options of the level in the middle (options.offered, filter, help), what
is set on the right (algorithm, seed, cost weights, one line per option) and the whole job as
the plugin sends it. Keyboard: Ctrl+F filter, Up/Down pick, Enter adds and focuses the value,
Esc back to the filter (Esc in the filter closes)."""
from __future__ import annotations

import json
from typing import Callable, Optional

import pya

from alda_placer import options
from alda_placer.run_panel import fold_button, form_layout, guarded, path_row, row_widget, wrapping_label

# label -> (run_mode, topology, optimizer)
ALGORITHMS = (
    ("ILP with warmups", "user", "ILPTopology", "ILPOptimizer"),
    ("B*-tree + simulated annealing", "user", "BStarTopology", "SimulatedAnnealingOptimizer"),
    ("Sequence pair + simulated annealing", "user", "SequencePairTopology", "SimulatedAnnealingOptimizer"),
    ("Particle swarm", "user", "PSOTopology", "PSOOptimizer"),
    ("Exhaustive (all four, best wins)", "exhaustive", "", ""),
)
WEIGHTS = (("area", "Area (W + H)", 1.0), ("wl", "Wire length", 1.0), ("ar", "Aspect ratio", 1.0),
           ("target_ar", "Target W / H", 1.0), ("ar_tol", "AR tolerance (≥ 1)", 1.0))
_ENGINE_DEFAULT = "(engine default)"
_READING = "Reading the engine's options…"
_FILTER_TIP = "type to filter the engine's options (name and help); Enter adds one"
_FLOAT_RANGE = (-1e9, 1e9)
_LABEL_WIDTH = 150


class _Filter(pya.QLineEdit):
    """The catalogue's filter: Up/Down move in the list, Enter adds the picked option."""

    def __init__(self, window, parent):
        super().__init__(parent)
        self._window = window

    def keyPressEvent(self, event):
        try:
            key = event.key()
            if key in (pya.Qt.Key_Up, pya.Qt.Key_Down):
                self._window.step_pick(-1 if key == pya.Qt.Key_Up else 1)
            elif key in (pya.Qt.Key_Return, pya.Qt.Key_Enter):
                self._window.add_picked()
            else:
                pya.QLineEdit.keyPressEvent(self, event)
        except Exception:                   # a virtual of pya: nothing may escape (aborts KLayout)
            import traceback
            traceback.print_exc()


class SettingsWindow(pya.QDialog):

    def __init__(self, saved: dict, extra_text: str, job_fn: Callable[[], dict], on_change, parent=None):
        """saved: settings.json's placement part; job_fn: the whole job (ValueError: bad other
        keys); on_change(): something the run-time estimate depends on changed."""
        super().__init__(parent)
        self.windowTitle = "ALDA Placer: advanced placement settings"
        self.resize(1000, 620)
        self._job_fn, self._on_change = job_fn, on_change
        self._list: Optional[dict] = None               # the engine's option list, once read
        self._pending = dict(saved.get("options") or {})  # saved option values without a line yet
        self._lines = {}                                # key -> (line, value widget, ×, value getter)
        self._opened = False                            # the job needs the whole placer window
        top = pya.QHBoxLayout(self)

        self.levels = pya.QListWidget(self)
        self.levels.addItem("Global")
        self.levels.currentRow = 0
        self.levels.toolTip = "the level of the job the options apply to"
        self.levels.setMaximumWidth(120)
        top.addWidget(self.levels)

        middle = pya.QVBoxLayout()
        self.filter = _Filter(self, self)
        self.filter.placeholderText = _READING
        self.filter.toolTip = _FILTER_TIP
        self.filter.textChanged += self._filtered
        middle.addWidget(self.filter)
        self.catalogue = pya.QListWidget(self)
        self.catalogue.currentRowChanged += self._picked
        self.catalogue.itemActivated += self._activated
        middle.addWidget(self.catalogue, 1)
        self.help = wrapping_label("", self)
        self.help.setMinimumHeight(60)
        self.help.alignment = pya.Qt.AlignLeft | pya.Qt.AlignTop
        middle.addWidget(self.help)
        top.addLayout(middle, 2)

        right = pya.QVBoxLayout()
        s = saved
        form = form_layout()
        self.algorithm = pya.QComboBox(self)
        self.algorithm.addItems([a[0] for a in ALGORITHMS])
        self.algorithm.currentIndex = max(0, min(s.get("algorithm", 0), len(ALGORITHMS) - 1))
        form.addRow("Algorithm:", self.algorithm)
        self.seed = pya.QSpinBox(self)
        self.seed.setRange(0, 2 ** 31 - 1)
        self.seed.value = s.get("seed", 42)
        form.addRow("Seed:", self.seed)
        right.addLayout(form)
        group = pya.QGroupBox("Cost weights", self)
        grid = pya.QGridLayout(group)
        self.weights = {}
        saved_w = s.get("weights", {})
        for i, (key, label, default) in enumerate(WEIGHTS):
            spin = pya.QDoubleSpinBox(group)
            spin.setRange(1.0 if key == "ar_tol" else (0.01 if key == "target_ar" else 0.0), 100.0)
            spin.decimals = 2
            spin.singleStep = 0.1
            spin.value = saved_w.get(key, default)
            spin.valueChanged += self._changed
            self.weights[key] = spin
            grid.addWidget(pya.QLabel(label, group), i // 3, 2 * (i % 3))
            grid.addWidget(spin, i // 3, 2 * (i % 3) + 1)
        right.addWidget(group)

        self.options_box = pya.QGroupBox("Engine options", self)
        self._options_layout = pya.QVBoxLayout(self.options_box)
        self.none_set = pya.QLabel("None set: pick one on the left (Enter or double-click).", self.options_box)
        self._options_layout.addWidget(self.none_set)
        right.addWidget(self.options_box)

        self.extra = pya.QPlainTextEdit(extra_text or "{}", self)
        self.extra.setMaximumHeight(60)
        self.extra.toolTip = "job keys the option list does not have, as a JSON object; applied last"
        self.extra.textChanged += self._extra_changed
        self.extra_button = fold_button(self, "Other keys (JSON)", self.extra)
        right.addWidget(self.extra_button, 0, pya.Qt.AlignLeft)
        right.addWidget(self.extra)

        right.addWidget(pya.QLabel("Job sent to the engine:", self))
        self.preview = pya.QPlainTextEdit(self)
        self.preview.readOnly = True
        self.preview.setFont(pya.QFontDatabase.systemFont(pya.QFontDatabase.FixedFont))
        right.addWidget(self.preview, 1)
        row = pya.QHBoxLayout()
        row.addStretch(1)
        self.ok_button = pya.QPushButton("OK", self)
        self.ok_button.autoDefault = False      # Enter in a value field must not close the window
        self.ok_button.clicked += lambda: self.accept()     # clicked(checked): accept() takes none
        row.addWidget(self.ok_button)
        right.addLayout(row)
        top.addLayout(right, 3)

        self.algorithm.currentIndexChanged += self._changed
        self.seed.valueChanged += self._changed
        self._shortcut = pya.QShortcut(pya.QKeySequence("Ctrl+F"), self)
        self._shortcut.activated += self._focus_filter
        self.filter.enabled = False         # until set_list

    # --- the option list ------------------------------------------------------------------------

    def run(self) -> None:
        """Show the window (modal) with the job as it is now, the filter focused."""
        self._opened = True
        self.refresh_preview()
        self._focus_filter()
        self.exec_()

    def set_list(self, data: Optional[dict], error: Optional[str]) -> None:
        """The engine's option list arrived (data), failed (error), or is being read (both None /
        ""): lines are made for every saved option the list knows, at the default when the
        saved value does not fit; the rest stays pending and goes into the job unchanged."""
        values = self.option_values()
        for key in list(self._lines):
            self._drop_line(key)
        self._list = data
        self._pending = values
        self.catalogue.clear()
        if data is None:
            self.filter.enabled = False
            self.filter.placeholderText = _READING if not error else "Engine options not available"
            self.filter.toolTip = error or _FILTER_TIP
            self.help.text = "Unknown keys can still go into Other keys (JSON)." if error else ""
            self._update()
            return
        self.filter.enabled = True
        self.filter.toolTip = _FILTER_TIP
        self.filter.placeholderText = "Filter options (Ctrl+F)"
        self._take_extra_keys()
        by_key = {o["key"]: o for o in options.offered(data)}
        for key in [k for k in self._pending if k in by_key]:
            value = self._pending.pop(key)
            self._add_line(by_key[key], value if options.valid(by_key[key], value) else by_key[key]["default"])
        for o in by_key.values():
            self.catalogue.addItem(o["key"])    # QListWidgetItem(text, list): pya deletes it with the variable
            self.catalogue.item(self.catalogue.count - 1).toolTip = o["help"]
        self._filtered("")

    def _take_extra_keys(self) -> None:
        """Keys of Other keys (JSON) that the list offers become lines (an old extra_job)."""
        try:
            extra = json.loads(self.extra.toPlainText() or "{}")
        except ValueError:
            return
        if not isinstance(extra, dict):
            return
        known = {o["key"] for o in options.offered(self._list)}
        moved = {k: v for k, v in extra.items() if k in known}
        if moved:
            self._pending.update(moved)
            self.extra.setPlainText(json.dumps({k: v for k, v in extra.items() if k not in moved}))

    def option_values(self) -> dict:
        """{key: value} of the option lines, plus saved ones without a line (list not read)."""
        values = dict(self._pending)
        for key, line in self._lines.items():
            values[key] = line[3]()
        return values

    # --- catalogue ------------------------------------------------------------------------------

    def _visible_rows(self) -> list:
        return [i for i in range(self.catalogue.count) if not self.catalogue.item(i).hidden]

    @guarded
    def _filtered(self, text) -> None:
        text = text.strip().lower()
        for i in range(self.catalogue.count):
            item = self.catalogue.item(i)
            key = item.text
            item.hidden = key in self._lines or (text and text not in key.lower()
                                                  and text not in item.toolTip.lower())
        rows = self._visible_rows()
        if self.catalogue.currentRow not in rows:
            self.catalogue.currentRow = rows[0] if rows else -1
        self._picked(self.catalogue.currentRow)

    def step_pick(self, step: int) -> None:
        rows = self._visible_rows()
        if rows:
            at = rows.index(self.catalogue.currentRow) if self.catalogue.currentRow in rows else -1
            self.catalogue.currentRow = rows[max(0, min(len(rows) - 1, at + step))]

    @guarded
    def _picked(self, row) -> None:
        item = self.catalogue.item(row) if row is not None and row >= 0 else None
        visible = item is not None and not item.hidden
        self.help.text = "%s: %s" % (item.text, item.toolTip) if visible else ""

    @guarded
    def _activated(self, _item) -> None:
        self.add_picked()

    def add_picked(self) -> None:
        """Add the picked option as a line at the engine's default and focus its value."""
        row = self.catalogue.currentRow
        if row < 0 or self.catalogue.item(row).hidden:
            return
        key = self.catalogue.item(row).text
        option = next(o for o in self._list["options"] if o["key"] == key)
        self._add_line(option, option["default"]).setFocus()
        self.filter.clear()
        self._filtered("")
        self._update()

    @guarded
    def _focus_filter(self) -> None:
        self.filter.setFocus()
        self.filter.selectAll()

    def keyPressEvent(self, event):
        """Esc: back to the filter; Esc in the filter (or with no list) closes the window. Not in
        reject(): the window's own close button calls that too."""
        try:
            if event.key() == pya.Qt.Key_Escape and self.filter.enabled and not self.filter.hasFocus():
                self._focus_filter()
                return
        except Exception:                   # a virtual of pya: nothing may escape
            import traceback
            traceback.print_exc()
        pya.QDialog.keyPressEvent(self, event)

    # --- option lines ---------------------------------------------------------------------------

    def _add_line(self, option: dict, value) -> pya.QWidget:
        """A line: the option's name (help as tooltip), its value widget, ×; returns the widget
        that takes the focus."""
        box, row = row_widget(self.options_box)
        label = pya.QLabel(option["key"], box)
        label.toolTip = option["help"]
        label.setMinimumWidth(_LABEL_WIDTH)
        row.addWidget(label)
        field, get = _value_widget(option, value, box, self._changed)
        row.addWidget(field, 1)
        remove = pya.QPushButton("×", box)
        remove.toolTip = "remove this option (the engine's default applies)"
        remove.clicked += self._remover(option["key"])
        row.addWidget(remove)
        self._options_layout.addWidget(box)
        self._lines[option["key"]] = (box, field, remove, get)
        self.none_set.visible = False
        return field

    def _remover(self, key: str):
        return lambda: self._remove(key)

    @guarded
    def _remove(self, key) -> None:
        self._drop_line(key)
        self._filtered(self.filter.text)
        self._update()

    def _drop_line(self, key: str) -> None:
        box = self._lines.pop(key)[0]
        box.hide()
        box.deleteLater()                   # not now: the × of this line may be in its own slot
        self.none_set.visible = not self._lines

    # --- changes --------------------------------------------------------------------------------

    @guarded
    def _changed(self, _value) -> None:
        self._update()

    @guarded
    def _extra_changed(self) -> None:
        self._update()

    def _update(self) -> None:
        self._on_change()
        self.refresh_preview()

    def refresh_preview(self) -> None:
        if not self._opened:
            return
        try:
            self.preview.setPlainText(json.dumps(self._job_fn(), indent=1))
        except ValueError as e:
            self.preview.setPlainText("⚠ Other keys (JSON) is not a JSON object: %s" % e)


def _value_widget(option: dict, value, parent, on_change) -> tuple:
    """(widget, getter) for an option's value by its kind; on_change(_) on every edit."""
    kind, choices = option["kind"], option.get("choices")
    if choices:
        w = pya.QComboBox(parent)
        w.addItems([str(c) if c != "" else _ENGINE_DEFAULT for c in choices])
        w.currentIndex = choices.index(value) if value in choices else 0
        w.currentIndexChanged += on_change
        return w, lambda: choices[w.currentIndex]
    if kind == "bool":
        w = pya.QCheckBox("on", parent)
        w.checked = bool(value)
        w.toggled += on_change
        return w, lambda: w.checked
    if kind == "int":
        w = pya.QSpinBox(parent)
        w.setRange(-2 ** 31, 2 ** 31 - 1)
        w.value = value if isinstance(value, int) else 0        # a null default
        w.valueChanged += on_change
        return w, lambda: w.value
    if kind == "float":
        w = pya.QDoubleSpinBox(parent)
        w.setRange(*_FLOAT_RANGE)
        w.decimals = 4
        w.value = value if isinstance(value, (int, float)) else 0.0
        w.valueChanged += on_change
        return w, lambda: w.value
    edit = pya.QLineEdit(json.dumps(value) if kind == "json" else str(value or ""), parent)
    edit.textChanged += on_change
    if kind == "json":
        return edit, lambda: _json_or_text(edit.text)
    if kind == "path":
        def browse():
            try:
                path = pya.QFileDialog.getOpenFileName(parent, option["key"], edit.text, "All files (*)")
                if path:
                    edit.text = path
            except Exception:               # a pya slot: nothing may escape (aborts KLayout)
                import traceback
                traceback.print_exc()
        box = path_row(parent, edit, browse)
        box.setFocusProxy(edit)
        return box, lambda: edit.text
    return edit, lambda: edit.text


def _json_or_text(text: str):
    """A JSON value as such; anything else as typed (the engine says what is wrong with it)."""
    try:
        return json.loads(text)
    except ValueError:
        return text
