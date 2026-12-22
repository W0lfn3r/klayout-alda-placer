"""Advanced placement settings window (ADE Explorer model):
- Two tabs: 'Setup & Hierarchy' (Global / TOP / subcircuits scope tree + inline List/Range sweeps)
  and 'Runs' (RunsPage matrix with All combinations, Paired 1-to-1, One at a time + custom runs).
- Toggleable right-side 'Job JSON ▸' QSplitter drawer (hidden by default, expands clamped to screen).
- True Cancel rollback (snapshots state on open) and Apply commit.
"""
from __future__ import annotations

import copy
import json
import os
from typing import Callable, Dict, List, Optional, Tuple

import pya

from alda_placer import icons, options, runs as runs_model
from alda_placer.run_panel import (HelpButton, fold_button, form_layout, guarded, path_row, row_widget,
                                   wrapping_label)
from alda_placer.runs_page import RunsPage

# label -> (run_mode, topology, optimizer)
ALGORITHMS = (
    ("ILP with warmups", "user", "ILPTopology", "ILPOptimizer"),
    ("B*-tree + simulated annealing", "user", "BStarTopology", "SimulatedAnnealingOptimizer"),
    ("Sequence pair + simulated annealing", "user", "SequencePairTopology", "SimulatedAnnealingOptimizer"),
    ("Particle swarm", "user", "PSOTopology", "PSOOptimizer"),
    ("Exhaustive (all four, best wins)", "exhaustive", "", ""),
)
_SUBCKT_ALGORITHMS = (("(inherit)", "", ""),) + tuple((a[0], a[2], a[3]) for a in ALGORITHMS if a[2])
WEIGHTS = (("area", "Area (W + H)", 1.0), ("wl", "Wire length", 1.0), ("ar", "Aspect ratio", 1.0),
           ("target_ar", "Target W / H", 1.0), ("ar_tol", "AR tolerance (≥ 1)", 1.0))
_ENGINE_DEFAULT = "(engine default)"
_FLOAT_RANGE = (-1e9, 1e9)
_INPUT_KEYS = ("netlist", "top", "params", "pdk", "output_dir", "stop_after")
_SETUP_FILTER = "Job files (*.json);;All files (*)"
_BASE_WIDTH = 920
_BASE_HEIGHT = 580
_JSON_WIDTH = 300
_TREE_WIDTH = 185
_SCOPE_GLOBAL = "__global__"


class _EnterLineEdit(pya.QLineEdit):
    """QLineEdit whose Return/Enter runs on_enter instead of triggering the dialog's default button."""

    def __init__(self, text: str, on_enter, parent=None):
        super().__init__(text, parent)
        self._on_enter = on_enter

    def keyPressEvent(self, event):
        try:
            if event.key() in (pya.Qt.Key_Return, pya.Qt.Key_Enter):
                event.accept()
                if self._on_enter is not None:
                    self._on_enter()
            else:
                pya.QLineEdit.keyPressEvent(self, event)
        except Exception:                   # pya virtual: never let an exception escape
            import traceback
            traceback.print_exc()


class SettingsWindow(pya.QDialog):

    def __init__(self, saved: dict, extra_text: str, job_fn: Callable[[], dict], on_change,
                 set_main: Callable[[str, bool], None], parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer: advanced placement settings"
        self.resize(_BASE_WIDTH, _BASE_HEIGHT)
        self._job_fn, self._on_change, self._set_main = job_fn, on_change, set_main
        self._list: Optional[dict] = None
        self._run_options: Dict[str, dict] = {}
        self._pending: dict = dict(saved.get("options") or {})
        self._opt_rows: Dict[str, tuple] = {}       # key -> (widget, getter, default, search_text, reset_btn)
        self._subckts: List[str] = []
        self._subckt_values: Dict[str, dict] = {s: dict(v) for s, v in (saved.get("subckt_values") or {}).items()}
        self._scope: str = _SCOPE_GLOBAL
        self._sweep_target: Optional[Tuple[str, str]] = None
        self._opened = False
        self._snapshot: Optional[dict] = None

        outer = pya.QVBoxLayout(self)

        # Horizontal QSplitter: [ Main Tabs | Optional Right-Side Job JSON Drawer ]
        self.splitter = pya.QSplitter(pya.Qt.Horizontal, self)
        outer.addWidget(self.splitter, 1)

        left_host = pya.QWidget(self.splitter)
        left_lay = pya.QVBoxLayout(left_host)
        left_lay.setContentsMargins(0, 0, 0, 0)

        self.tabs = pya.QTabWidget(left_host)
        left_lay.addWidget(self.tabs, 1)

        # --- Tab 0: Setup & Hierarchy -----------------------------------------------------------
        setup_tab = pya.QWidget(self.tabs)
        setup_lay = pya.QHBoxLayout(setup_tab)
        setup_lay.setContentsMargins(6, 6, 6, 6)

        self.tree = pya.QTreeWidget(setup_tab)
        self.tree.header.visible = False
        self.tree.setMaximumWidth(_TREE_WIDTH)
        self.tree.setMinimumWidth(150)
        self.tree.currentItemChanged += self._scope_changed
        setup_lay.addWidget(self.tree)

        right_col = pya.QVBoxLayout()
        self._scope_header = wrapping_label("", setup_tab)
        right_col.addWidget(self._scope_header)

        # Each scope page has its own QScrollArea so TOP/Subckt never inherit Global's tall height
        self._scope_stack = pya.QStackedWidget(setup_tab)
        right_col.addWidget(self._scope_stack, 1)

        # Reusable inline value / sweep editor (List vs. Start/Step/Stop Range or choice checkboxes)
        self._sweep_box = self._build_sweep_editor(setup_tab)
        self._sweep_box.visible = False
        right_col.addWidget(self._sweep_box)
        setup_lay.addLayout(right_col, 1)

        # Scope stack page 0: Global (own scroll area)
        self._global_page = self._build_global_page(saved, extra_text)
        self._scope_stack.addWidget(_wrap_scroll(self._global_page, self._scope_stack))
        # Scope stack page 1: TOP / Subcircuit dynamic parameter form (own scroll area)
        self._block_page = pya.QWidget(self._scope_stack)
        self._block_layout = pya.QVBoxLayout(self._block_page)
        self._block_layout.setContentsMargins(2, 2, 6, 2)
        self._scope_stack.addWidget(_wrap_scroll(self._block_page, self._scope_stack))

        self.tabs.addTab(setup_tab, "Setup && Hierarchy")

        # --- Tab 1: Runs Matrix -----------------------------------------------------------------
        self.runs = RunsPage(saved.get("runs") or {}, job_fn, self.subckt_values, self._update, self.tabs)
        self.tabs.addTab(self.runs, "Runs (1)")
        self.tabs.currentChanged += self._tab_changed

        # --- Right-side Job JSON Drawer ---------------------------------------------------------
        self._json_pane = pya.QWidget(self.splitter)
        j_lay = pya.QVBoxLayout(self._json_pane)
        j_lay.setContentsMargins(6, 0, 0, 0)
        j_head = pya.QHBoxLayout()
        j_head.addWidget(pya.QLabel("Job sent to the engine:", self._json_pane))
        j_head.addStretch(1)
        self._copy_json = pya.QPushButton("Copy", self._json_pane)
        self._copy_json.autoDefault = False
        self._copy_json.clicked += self._copy_preview
        j_head.addWidget(self._copy_json)
        j_lay.addLayout(j_head)
        self.preview = pya.QPlainTextEdit(self._json_pane)
        self.preview.readOnly = True
        self.preview.setFont(pya.QFontDatabase.systemFont(pya.QFontDatabase.FixedFont))
        j_lay.addWidget(self.preview, 1)
        self._json_pane.visible = False

        # --- Footer: Import, Export, Help | Cancel, Apply ---------------------------------------
        foot = pya.QHBoxLayout()
        self.export_button = pya.QPushButton("Export…", self)
        self.export_button.autoDefault = False
        self.export_button.toolTip = "Save the job as a JSON file (main.py --job runs it too)"
        self.export_button.clicked += self._export_clicked
        foot.addWidget(self.export_button)
        self.import_button = pya.QPushButton("Import…", self)
        self.import_button.autoDefault = False
        self.import_button.toolTip = ("Load placement settings, runs and per-subckt values from a job "
                                      "file (keeps your current netlist and PDK)")
        self.import_button.clicked += self._import_clicked
        foot.addWidget(self.import_button)
        self.help_button = HelpButton("advanced", self)
        foot.addWidget(self.help_button)
        self.json_button = pya.QPushButton("Show JSON ▸", self)
        self.json_button.autoDefault = False
        self.json_button.toolTip = "Show or hide the live job.json preview on the right"
        self.json_button.clicked += self._toggle_json
        foot.addWidget(self.json_button)
        foot.addStretch(1)
        self.cancel_button = pya.QPushButton("Cancel", self)
        self.cancel_button.autoDefault = False
        self.cancel_button.clicked += lambda: self.reject()
        foot.addWidget(self.cancel_button)
        self.ok_button = pya.QPushButton("Apply", self)
        self.ok_button.default = True
        self.ok_button.minimumWidth = 90
        self.ok_button.clicked += self._apply_clicked
        foot.addWidget(self.ok_button)
        outer.addLayout(foot)

        self._shortcut = pya.QShortcut(pya.QKeySequence("Ctrl+F"), self)
        self._shortcut.activated += self._focus_filter
        self.rejected += self._restore_snapshot
        self._rebuild_tree()
        self._refresh_tab_title()

    # --- Global page & inline sweep editor builders ---------------------------------------------

    def _build_global_page(self, saved: dict, extra_text: str) -> pya.QWidget:
        page = pya.QWidget(self._scope_stack)
        lay = pya.QVBoxLayout(page)
        lay.setContentsMargins(2, 2, 6, 2)

        form = form_layout()
        self.algorithm = pya.QComboBox(page)
        self.algorithm.addItems([a[0] for a in ALGORITHMS])
        self.algorithm.currentIndex = max(0, min(saved.get("algorithm", 0), len(ALGORITHMS) - 1))
        self.algorithm.currentIndexChanged += self._changed
        form.addRow("Algorithm:", self.algorithm)
        self.seed = pya.QSpinBox(page)
        self.seed.setRange(0, 2 ** 31 - 1)
        self.seed.value = saved.get("seed", 42)
        self.seed.valueChanged += self._changed
        form.addRow("Seed:", self.seed)
        lay.addLayout(form)

        group = pya.QGroupBox("Cost weights", page)
        grid = pya.QGridLayout(group)
        self.weights = {}
        saved_w = saved.get("weights", {})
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
        lay.addWidget(group)

        self.options_box = pya.QGroupBox("Engine options", page)
        opt_lay = pya.QVBoxLayout(self.options_box)
        self.filter = _EnterLineEdit("", None, self.options_box)
        self.filter.placeholderText = "Filter engine options (Ctrl+F)…"
        self.filter.textChanged += self._filter_options
        opt_lay.addWidget(self.filter)
        self._opt_status = wrapping_label("Reading engine options…", self.options_box)
        opt_lay.addWidget(self._opt_status)
        self._opt_container = pya.QWidget(self.options_box)
        self._opt_list_lay = pya.QVBoxLayout(self._opt_container)
        self._opt_list_lay.setContentsMargins(0, 0, 0, 0)
        opt_lay.addWidget(self._opt_container)
        lay.addWidget(self.options_box)

        self.extra = pya.QPlainTextEdit(extra_text or "{}", page)
        self.extra.setMaximumHeight(64)
        self.extra.toolTip = "Raw JSON keys applied last (for keys not listed above)"
        self.extra.textChanged += self._extra_changed
        self.extra_button = fold_button(page, "Other keys (JSON)", self.extra)
        lay.addWidget(self.extra_button, 0, pya.Qt.AlignLeft)
        lay.addWidget(self.extra)
        lay.addStretch(1)
        return page

    def _build_sweep_editor(self, parent) -> pya.QGroupBox:
        box = pya.QGroupBox("Sweep parameter", parent)
        lay = pya.QVBoxLayout(box)

        mode_row = pya.QHBoxLayout()
        self._sw_list_radio = pya.QRadioButton("List (raw values)", box)
        self._sw_range_radio = pya.QRadioButton("Range (Start / Step / Stop)", box)
        self._sw_list_radio.checked = True
        self._sw_list_radio.toggled += self._sweep_mode_changed
        mode_row.addWidget(self._sw_list_radio)
        mode_row.addWidget(self._sw_range_radio)
        mode_row.addStretch(1)
        lay.addLayout(mode_row)

        # List input (also supports start:step:stop directly)
        self._sw_list_edit = _EnterLineEdit("", self._apply_sweep, box)
        self._sw_list_edit.placeholderText = "e.g. 2, 4, 8  or  0.5:0.5:2"
        lay.addWidget(self._sw_list_edit)

        # Range inputs: Start / Step / Stop + live preview
        self._sw_range_widget = pya.QWidget(box)
        rg_lay = pya.QHBoxLayout(self._sw_range_widget)
        rg_lay.setContentsMargins(0, 0, 0, 0)
        rg_lay.addWidget(pya.QLabel("Start:", self._sw_range_widget))
        self._sw_start = _EnterLineEdit("0.5", self._apply_sweep, self._sw_range_widget)
        self._sw_start.textChanged += self._update_range_preview
        rg_lay.addWidget(self._sw_start)
        rg_lay.addWidget(pya.QLabel("Step:", self._sw_range_widget))
        self._sw_step = _EnterLineEdit("0.5", self._apply_sweep, self._sw_range_widget)
        self._sw_step.textChanged += self._update_range_preview
        rg_lay.addWidget(self._sw_step)
        rg_lay.addWidget(pya.QLabel("Stop:", self._sw_range_widget))
        self._sw_stop = _EnterLineEdit("2.0", self._apply_sweep, self._sw_range_widget)
        self._sw_stop.textChanged += self._update_range_preview
        rg_lay.addWidget(self._sw_stop)
        self._sw_range_widget.visible = False
        lay.addWidget(self._sw_range_widget)

        # Choice checkboxes container (for enum run_options)
        self._sw_choices_widget = pya.QWidget(box)
        self._sw_choices_lay = pya.QHBoxLayout(self._sw_choices_widget)
        self._sw_choices_lay.setContentsMargins(0, 0, 0, 0)
        self._sw_choice_boxes: List[pya.QCheckBox] = []
        self._sw_choices_widget.visible = False
        lay.addWidget(self._sw_choices_widget)

        self._sw_preview = wrapping_label("", box)
        lay.addWidget(self._sw_preview)

        btns = pya.QHBoxLayout()
        self._sw_apply = pya.QPushButton("Apply", box)
        self._sw_apply.autoDefault = False
        self._sw_apply.clicked += self._apply_sweep
        btns.addWidget(self._sw_apply)
        self._sw_clear = pya.QPushButton("Clear", box)
        self._sw_clear.autoDefault = False
        self._sw_clear.clicked += self._clear_sweep
        btns.addWidget(self._sw_clear)
        btns.addStretch(1)
        sw_close = pya.QPushButton("Close", box)
        sw_close.autoDefault = False
        sw_close.clicked += lambda: self._close_sweep_editor()
        btns.addWidget(sw_close)
        lay.addLayout(btns)
        return box

    # --- lifecycle & Cancel rollback ------------------------------------------------------------

    def run(self) -> None:
        self._opened = True
        self._snapshot = self._take_snapshot()
        self._close_sweep_editor()
        self._rebuild_tree()
        self._render_scope()
        self.runs.refresh()
        self.refresh_preview()
        self.exec_()

    def _take_snapshot(self) -> dict:
        return {
            "algorithm": self.algorithm.currentIndex,
            "seed": self.seed.value,
            "weights": {k: w.value for k, w in self.weights.items()},
            "options": copy.deepcopy(self.option_values()),
            "extra": self.extra.toPlainText(),
            "subckt_values": copy.deepcopy(self._subckt_values),
            "runs": copy.deepcopy(self.runs.values()),
        }

    @guarded
    def _apply_clicked(self) -> None:
        self._snapshot = None               # committed; do not restore on close
        self.accept()

    @guarded
    def _restore_snapshot(self) -> None:
        if self._snapshot is None:
            return
        snap, self._snapshot = self._snapshot, None
        self.algorithm.currentIndex = snap["algorithm"]
        self.seed.value = snap["seed"]
        for k, val in snap["weights"].items():
            self.weights[k].value = val
        self.extra.setPlainText(snap["extra"])
        self._subckt_values = copy.deepcopy(snap["subckt_values"])
        self._pending = copy.deepcopy(snap["options"])
        if self._list is not None:
            self._rebuild_engine_options()
        self.runs.load_values(snap["runs"])
        self._close_sweep_editor()
        self._rebuild_tree()
        self._on_change()

    # --- engine option list & hierarchy ---------------------------------------------------------

    def set_list(self, data: Optional[dict], error: Optional[str]) -> None:
        saved_vals = self.option_values()
        self._list = data
        self._pending = saved_vals
        run_opts = (data or {}).get("run_options") or []
        self._run_options = {o["key"]: o for o in run_opts}
        self.runs.set_options(run_opts)
        if data is None:
            self.filter.enabled = False
            self._opt_status.visible = True
            self._opt_status.text = ("Engine options unavailable (%s). Use Other keys (JSON)." % error
                                     if error else "Reading engine options…")
            self._clear_opt_widgets()
            self._update()
            return
        self.filter.enabled = True
        self._opt_status.visible = False
        self._take_extra_keys()
        self._rebuild_engine_options()
        if self._scope != _SCOPE_GLOBAL:
            self._render_scope()
        self._update()

    def _clear_opt_widgets(self) -> None:
        for row_info in self._opt_rows.values():
            w = row_info[0]
            w.hide()
            w.deleteLater()
        self._opt_rows.clear()

    def _rebuild_engine_options(self) -> None:
        self._clear_opt_widgets()
        offered = options.offered(self._list) if self._list else []
        for opt in offered:
            key = opt["key"]
            default = opt.get("default")
            val = self._pending.pop(key, default)
            if not options.valid(opt, val):
                val = default
            box, row = row_widget(self._opt_container)
            label = pya.QLabel(key, box)
            label.setMinimumWidth(145)
            label.toolTip = opt.get("help", "")
            row.addWidget(label)
            field, getter, setter = _value_widget(opt, val, box, self._opt_edited)
            field.toolTip = opt.get("help", "")
            row.addWidget(field, 1)
            reset = pya.QPushButton("↺", box)
            reset.autoDefault = False
            reset.setFixedWidth(30)
            reset.toolTip = "Reset to engine default (%r)" % (default,)
            reset.visible = val != default
            reset.clicked += self._make_resetter(key, default, setter)
            row.addWidget(reset)
            self._opt_list_lay.addWidget(box)
            search = ("%s %s" % (key, opt.get("help", ""))).lower()
            self._opt_rows[key] = (box, field, getter, default, search, reset)
        self._filter_options(self.filter.text)

    def _make_resetter(self, key: str, default, setter):
        @guarded
        def do_reset(self_unused):
            setter(default)
            self._refresh_reset_buttons()
            self._update()
        return lambda: do_reset(self)

    @guarded
    def _opt_edited(self, _value) -> None:
        self._refresh_reset_buttons()
        self._update()

    def _refresh_reset_buttons(self) -> None:
        for _box, _f, getter, default, _search, reset in self._opt_rows.values():
            reset.visible = getter() != default

    @guarded
    def _filter_options(self, text) -> None:
        term = text.strip().lower()
        for box, _f, _g, _d, search, _r in self._opt_rows.values():
            box.visible = (not term) or (term in search)

    def option_values(self) -> dict:
        """Only options that differ from engine defaults, plus any pending unknown keys."""
        out = dict(self._pending)
        for key, (_box, _f, getter, default, _search, _reset) in self._opt_rows.items():
            val = getter()
            if val != default:
                out[key] = val
        return out

    def subckt_values(self) -> dict:
        return {s: dict(v) for s, v in self._subckt_values.items() if v}

    def set_subckts(self, subckts: Optional[list]) -> None:
        self._subckts = list(subckts or [])
        self.runs.set_scopes(subckts)
        self._rebuild_tree()
        if self._scope not in (_SCOPE_GLOBAL, runs_model.TOP) and self._scope not in self._subckts:
            self._scope = _SCOPE_GLOBAL
        if self._opened:
            self._render_scope()

    def stale(self, below_top: Optional[list]) -> list:
        return runs_model.stale(self.runs.all_runs_for_stale(), self.subckt_values(), below_top)

    def _take_extra_keys(self) -> None:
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

    # --- Scope Tree & Block Editor --------------------------------------------------------------

    def _rebuild_tree(self) -> None:
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            g_item = pya.QTreeWidgetItem(["Global"])
            g_item.setIcon(0, icons.make("global", self))
            g_item.setData(0, int(pya.Qt.UserRole), _SCOPE_GLOBAL)
            self.tree.addTopLevelItem(g_item)

            top_sw = sum(1 for s in self.runs.sweeps if s["scope"] == runs_model.TOP)
            t_label = "TOP (%d sw)" % top_sw if top_sw else "TOP"
            t_item = pya.QTreeWidgetItem([t_label])
            t_item.setIcon(0, icons.make("top", self))
            t_item.setData(0, int(pya.Qt.UserRole), runs_model.TOP)
            self.tree.addTopLevelItem(t_item)

            all_subs = list(self._subckts) + sorted(s for s in self.subckt_values() if s not in self._subckts)
            selected_item = g_item if self._scope == _SCOPE_GLOBAL else t_item
            for name in all_subs:
                n_fix = len(self._subckt_values.get(name) or {})
                n_sw = sum(1 for s in self.runs.sweeps if s["scope"] == name)
                tags = []
                if n_fix:
                    tags.append(str(n_fix))
                if n_sw:
                    tags.append("%d sw" % n_sw)
                lbl = "%s (%s)" % (name, ", ".join(tags)) if tags else name
                child = pya.QTreeWidgetItem([lbl])
                child.setIcon(0, icons.make("subckt", self))
                child.setData(0, int(pya.Qt.UserRole), name)
                t_item.addChild(child)
                if name == self._scope:
                    selected_item = child
            t_item.setExpanded(True)
            self.tree.setCurrentItem(selected_item)
        finally:
            self.tree.blockSignals(False)

    @guarded
    def _scope_changed(self, current, _previous) -> None:
        if current is None:
            return
        self._scope = current.data(0, int(pya.Qt.UserRole)) or _SCOPE_GLOBAL
        self._close_sweep_editor()
        self._render_scope()

    def _scope_title(self, scope: str) -> str:
        if scope == _SCOPE_GLOBAL:
            return "<b>Global defaults</b> — base settings inherited by TOP and subcircuits."
        if scope == runs_model.TOP:
            return "<b>TOP</b> — click the sweep icon on any parameter to vary it across runs."
        return ("<b>Subcircuit: %s</b> — single values apply to every run (placer_map); "
                "sweep varies across runs." % scope)

    def _render_scope(self) -> None:
        if self._scope == _SCOPE_GLOBAL:
            self._scope_header.text = self._scope_title(_SCOPE_GLOBAL)
            self._scope_stack.currentIndex = 0
            return
        self._scope_stack.currentIndex = 1
        while self._block_layout.count() > 0:
            item = self._block_layout.takeAt(0)
            w = item.widget() if callable(item.widget) else item.widget
            if w is not None:
                w.hide()
                w.deleteLater()

        scope = self._scope
        is_top = scope == runs_model.TOP
        self._scope_header.text = self._scope_title(scope)
        try:
            job = self._job_fn()
        except ValueError:
            job = {}

        if not is_top:
            self._add_subckt_algorithm_row(scope)

        keys = (list(self._run_options.keys()) if is_top
                else [k for k in runs_model.SUBCKT_KEYS if k not in ("topology", "optimizer") and k in self._run_options])
        if not keys:
            self._block_layout.addWidget(wrapping_label("Engine run options not loaded yet.", self._block_page))
        for key in keys:
            self._add_scope_param_row(scope, self._run_options[key], job, allow_single=not is_top)
        self._block_layout.addStretch(1)

    def _add_subckt_algorithm_row(self, scope: str) -> None:
        box, row = row_widget(self._block_page)
        lbl = pya.QLabel("Algorithm", box)
        lbl.setMinimumWidth(145)
        lbl.toolTip = "Paired topology + optimizer for %s in every run" % scope
        row.addWidget(lbl)
        combo = pya.QComboBox(box)
        combo.addItems([a[0] for a in _SUBCKT_ALGORITHMS])
        cur = self._subckt_values.get(scope) or {}
        top, opt = cur.get("topology", ""), cur.get("optimizer", "")
        idx = next((i for i, a in enumerate(_SUBCKT_ALGORITHMS) if a[1] == top and a[2] == opt), 0)
        combo.currentIndex = idx

        @guarded
        def changed(self_unused, i):
            _, t_name, o_name = _SUBCKT_ALGORITHMS[i]
            d = self._subckt_values.setdefault(scope, {})
            if t_name:
                d["topology"], d["optimizer"] = t_name, o_name
            else:
                d.pop("topology", None)
                d.pop("optimizer", None)
            if not d:
                self._subckt_values.pop(scope, None)
            self._rebuild_tree()
            self._update()
        combo.currentIndexChanged += lambda i: changed(self, i)
        row.addWidget(combo, 1)
        self._block_layout.addWidget(box)

    def _add_scope_param_row(self, scope: str, opt: dict, job: dict, allow_single: bool) -> None:
        key = opt["key"]
        sw = self.runs.get_sweep(scope, key)
        box, row = row_widget(self._block_page)
        lbl = pya.QLabel("%s (%s)" % (opt.get("label") or key, key), box)
        lbl.setMinimumWidth(165)
        lbl.toolTip = opt.get("help", "")
        row.addWidget(lbl)

        if sw:
            chip = pya.QLabel("%s  (%d)" % (sw.get("spec") or ", ".join(str(v) for v in sw["values"]),
                                            len(sw["values"])), box)
            chip.styleSheet = "color: %s; font-weight: bold;" % icons.AMBER
            row.addWidget(chip, 1)
            clear_btn = pya.QPushButton("×", box)
            clear_btn.autoDefault = False
            clear_btn.setFixedWidth(32)
            clear_btn.toolTip = "Clear values"
            clear_btn.clicked += self._make_sweep_clearer(scope, key)
            row.addWidget(clear_btn)
        elif allow_single:
            own_val = (self._subckt_values.get(scope) or {}).get(key)
            eff_val, eff_src = runs_model.effective(runs_model.TOP, key, {}, {}, job, opt)
            edit = _EnterLineEdit("" if own_val is None else str(own_val), None, box)
            commit = self._make_subckt_editor(scope, key, opt, edit)
            edit._on_enter = commit
            edit.placeholderText = "%s (%s)" % ("default" if eff_val is None else str(eff_val), eff_src)
            edit.toolTip = opt.get("help", "")
            edit.editingFinished += commit
            row.addWidget(edit, 1)
        else:
            eff_val, eff_src = runs_model.effective(runs_model.TOP, key, {}, {}, job, opt)
            info = pya.QLabel("Inherited: %s (%s)" % ("default" if eff_val is None else str(eff_val), eff_src), box)
            info.styleSheet = "color: #888888; font-style: italic;"
            row.addWidget(info, 1)

        sw_btn = pya.QPushButton("", box)
        sw_btn.autoDefault = False
        sw_btn.setFixedWidth(32)
        sw_btn.icon = icons.make("sweep", self, color=icons.AMBER if sw else None)
        sw_btn.iconSize = pya.QSize(15, 15)
        sw_btn.toolTip = "Set or sweep %s.%s" % (scope, key)
        sw_btn.clicked += self._make_sweep_opener(scope, key)
        row.addWidget(sw_btn)
        self._block_layout.addWidget(box)

    def _make_subckt_editor(self, scope: str, key: str, opt: dict, edit: pya.QLineEdit):
        @guarded
        def edited(self_unused):
            text = edit.text.strip()
            if not text:
                (self._subckt_values.get(scope) or {}).pop(key, None)
                if scope in self._subckt_values and not self._subckt_values[scope]:
                    del self._subckt_values[scope]
            else:
                try:
                    vals = runs_model.parse_values(text, opt)
                    if len(vals) != 1:
                        raise ValueError("one value")
                    self._subckt_values.setdefault(scope, {})[key] = vals[0]
                except ValueError as e:
                    self._scope_header.text = "⚠ %s.%s: %s" % (scope, key, e)
                    return
            self._scope_header.text = self._scope_title(scope)
            self._rebuild_tree()
            self._update()
        return lambda: edited(self)

    def _make_sweep_opener(self, scope: str, key: str):
        @guarded
        def open_it(self_unused):
            self._open_sweep_editor(scope, key)
        return lambda: open_it(self)

    def _make_sweep_clearer(self, scope: str, key: str):
        @guarded
        def clear_it(self_unused):
            self.runs.set_sweep(scope, key, [])
            self._rebuild_tree()
            self._render_scope()
        return lambda: clear_it(self)

    # --- Inline Sweep Editor (List / Range / Choices) -------------------------------------------

    def _open_sweep_editor(self, scope: str, key: str) -> None:
        opt = self._run_options.get(key)
        if not opt:
            return
        self._sweep_target = (scope, key)
        sw = self.runs.get_sweep(scope, key)
        self._sweep_box.title = "%s.%s" % (scope, key)
        is_choice = opt["kind"] == "choice"
        self._sw_list_radio.visible = not is_choice
        self._sw_range_radio.visible = not is_choice
        self._sw_choices_widget.visible = is_choice
        if is_choice:
            self._sw_list_edit.visible = False
            self._sw_range_widget.visible = False
            while self._sw_choices_lay.count() > 0:
                item = self._sw_choices_lay.takeAt(0)
                w = item.widget() if callable(item.widget) else item.widget
                if w is not None:
                    w.hide()
                    w.deleteLater()
            self._sw_choice_boxes = []
            picked = set(sw["values"]) if sw else set()
            for ch in opt.get("choices") or []:
                cb = pya.QCheckBox(str(ch), self._sw_choices_widget)
                cb.checked = ch in picked
                self._sw_choices_lay.addWidget(cb)
                self._sw_choice_boxes.append(cb)
            self._sw_preview.text = "Select one or more choices to sweep."
        else:
            spec = sw.get("spec", "") if sw else ""
            if ":" in spec and "," not in spec and len(spec.split(":")) == 3:
                s, st, e = spec.split(":")
                self._sw_start.text, self._sw_step.text, self._sw_stop.text = s, st, e
                self._sw_range_radio.checked = True
            else:
                self._sw_list_edit.text = spec or (", ".join(str(v) for v in sw["values"]) if sw else "")
                self._sw_list_radio.checked = True
            self._sweep_mode_changed(None)
        self._sw_clear.visible = sw is not None
        self._sweep_box.visible = True

    @guarded
    def _sweep_mode_changed(self, _on) -> None:
        use_range = self._sw_range_radio.checked
        self._sw_list_edit.visible = not use_range
        self._sw_range_widget.visible = use_range
        if use_range:
            self._update_range_preview("")
        else:
            self._sw_preview.text = "Comma-separated values (e.g. 2, 4, 8) or start:step:stop."

    @guarded
    def _update_range_preview(self, _text) -> None:
        if not self._sweep_target:
            return
        opt = self._run_options.get(self._sweep_target[1])
        if not opt:
            return
        spec = "%s:%s:%s" % (self._sw_start.text.strip(), self._sw_step.text.strip(), self._sw_stop.text.strip())
        try:
            vals = runs_model.parse_values(spec, opt)
            self._sw_preview.text = "→ %d values: %s" % (len(vals), ", ".join(str(v) for v in vals[:12])
                                                         + ("…" if len(vals) > 12 else ""))
        except ValueError as e:
            self._sw_preview.text = "⚠ %s" % e

    @guarded
    def _apply_sweep(self) -> None:
        if not self._sweep_target:
            return
        scope, key = self._sweep_target
        opt = self._run_options[key]
        if opt["kind"] == "choice":
            vals = [cb.text for cb in self._sw_choice_boxes if cb.checked]
            spec = ", ".join(vals)
        elif self._sw_range_radio.checked:
            spec = "%s:%s:%s" % (self._sw_start.text.strip(), self._sw_step.text.strip(), self._sw_stop.text.strip())
            try:
                vals = runs_model.parse_values(spec, opt)
            except ValueError as e:
                self._sw_preview.text = "⚠ %s" % e
                return
        else:
            spec = self._sw_list_edit.text.strip()
            if not spec:
                vals = []
            else:
                try:
                    vals = runs_model.parse_values(spec, opt)
                except ValueError as e:
                    self._sw_preview.text = "⚠ %s" % e
                    return
        self.runs.set_sweep(scope, key, vals, spec)
        self._close_sweep_editor()
        self._rebuild_tree()
        self._render_scope()

    @guarded
    def _clear_sweep(self) -> None:
        if self._sweep_target:
            self.runs.set_sweep(self._sweep_target[0], self._sweep_target[1], [])
            self._close_sweep_editor()
            self._rebuild_tree()
            self._render_scope()

    def _close_sweep_editor(self) -> None:
        self._sweep_target = None
        self._sweep_box.visible = False

    # --- Right-side Job JSON Drawer & Tab Refresh -----------------------------------------------

    @guarded
    def _toggle_json(self) -> None:
        on = not self._json_pane.visible
        self._json_pane.visible = on
        self.json_button.text = "Hide JSON ◂" if on else "Show JSON ▸"
        if on:
            self.splitter.setSizes([max(420, self.width - _JSON_WIDTH), _JSON_WIDTH])
            self.refresh_preview()

    @guarded
    def _copy_preview(self) -> None:
        pya.QApplication.clipboard().setText(self.preview.toPlainText())

    @guarded
    def _tab_changed(self, index) -> None:
        if index == 1:
            self.runs.refresh()
        elif index == 0:
            self._rebuild_tree()
            self._render_scope()

    @guarded
    def _focus_filter(self) -> None:
        self.tabs.currentIndex = 0
        self._scope = _SCOPE_GLOBAL
        self._rebuild_tree()
        self._render_scope()
        self.filter.setFocus()
        self.filter.selectAll()

    @guarded
    def _changed(self, _value) -> None:
        self._update()

    @guarded
    def _extra_changed(self) -> None:
        self._update()

    def _refresh_tab_title(self) -> None:
        self.tabs.setTabText(1, "Runs (%d)" % self.runs.count())

    def _update(self) -> None:
        self._refresh_tab_title()
        self._on_change()
        self.refresh_preview()

    def refresh_preview(self) -> None:
        if not self._opened:
            return
        try:
            self.preview.setPlainText(json.dumps(self._job_fn(), indent=1))
        except ValueError as e:
            self.preview.setPlainText("⚠ Other keys (JSON) is not a JSON object: %s" % e)

    # --- Export / Import ------------------------------------------------------------------------

    @guarded
    def _export_clicked(self) -> None:
        try:
            job = self._job_fn()
        except ValueError as e:
            pya.QMessageBox.warning(self, "Export setup", "Other keys (JSON) is not a JSON object: %s" % e)
            return
        path = pya.QFileDialog.getSaveFileName(self, "Export setup", "alda_job.json", _SETUP_FILTER)
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(job, f, indent=1)

    @guarded
    def _import_clicked(self) -> None:
        path = pya.QFileDialog.getOpenFileName(self, "Import setup", "", _SETUP_FILTER)
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                job = json.load(f)
            if not isinstance(job, dict):
                raise ValueError("not a JSON object")
            notes = self.import_job(job)
        except (OSError, ValueError) as e:
            pya.QMessageBox.warning(self, "Import setup", "%s: %s" % (os.path.basename(path), e))
            return
        if notes:
            pya.QMessageBox.information(self, "Import setup", "Imported, except:\n- " + "\n- ".join(notes))

    def import_job(self, job: dict) -> List[str]:
        job = dict(job)
        _check_types(job)
        notes = ["%s (set in the placer window)" % k for k in _INPUT_KEYS if job.pop(k, None) not in (None, "")]
        new_runs = runs_model.from_job(job.pop("top_runs")) if "top_runs" in job else [{}]
        nominal = {} in new_runs
        new_runs = [r for r in new_runs if r]
        subckt_values = {}
        if isinstance(job.get("placer_map"), dict):
            subckt_values, left = runs_model.from_placer_map(job.pop("placer_map"))
            notes += ["%s (not in the window; the engine's constants apply)" % k for k in left]
        mode, topology, optimizer = job.pop("run_mode", "user"), job.pop("topology", ""), job.pop("optimizer", "")
        match = [i for i, a in enumerate(ALGORITHMS)
                 if a[1] == mode and (mode == "exhaustive" or a[2:] == (topology, optimizer))]
        if match:
            self.algorithm.currentIndex = match[0]
        else:
            notes.append("algorithm %s %s %s (none of the list; kept %s)"
                         % (mode, topology, optimizer, self.algorithm.currentText))
        if "seed" in job:
            self.seed.value = int(job.pop("seed"))
        weights = job.pop("weights", None) or {}
        for key, _, default in WEIGHTS:
            self.weights[key].value = weights.get(key, default)
        self._set_main(job.pop("solver_preset", "") or "balanced", "gds" in job and job.pop("gds") is not None)
        known = {o["key"] for o in options.offered(self._list)} if self._list else set()
        self._pending = {k: job.pop(k) for k in list(job) if k in known}
        self.extra.setPlainText(json.dumps(job) if job else "{}")
        if self._list is not None:
            self._rebuild_engine_options()
        self._subckt_values = {s: dict(v) for s, v in subckt_values.items()}
        self.runs.set_runs(new_runs, nominal)
        self._rebuild_tree()
        if self._opened:
            self._render_scope()
        self._update()
        return notes


def _check_types(job: dict) -> None:
    def number(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    if "seed" in job and not (isinstance(job["seed"], int) and not isinstance(job["seed"], bool)):
        raise ValueError("seed is not an integer")
    weights = job.get("weights") or {}
    if not isinstance(weights, dict) or not all(number(v) for v in weights.values()):
        raise ValueError("weights is not an object of numbers")
    groups = job.get("top_runs", [])
    groups = [groups] if isinstance(groups, dict) else groups
    if not isinstance(groups, str) and not (isinstance(groups, list) and all(isinstance(g, dict) for g in groups)):
        raise ValueError("top_runs is not a run or a list of runs")
    pm = job.get("placer_map")
    if isinstance(pm, dict) and not all(isinstance(e, dict) and isinstance(e.get("weights") or {}, dict)
                                        for e in pm.values()):
        raise ValueError("placer_map is not an object of objects")


def _value_widget(option: dict, value, parent, on_change) -> tuple:
    """(widget, getter, setter) for an engine option by kind."""
    kind, choices = option["kind"], option.get("choices")
    if choices:
        w = pya.QComboBox(parent)
        w.addItems([str(c) if c != "" else _ENGINE_DEFAULT for c in choices])
        w.currentIndex = choices.index(value) if value in choices else 0
        w.currentIndexChanged += on_change

        def set_c(v):
            w.currentIndex = choices.index(v) if v in choices else 0
        return w, (lambda: choices[w.currentIndex]), set_c
    if kind == "bool":
        w = pya.QCheckBox("enabled", parent)
        w.checked = bool(value)
        w.toggled += on_change

        def set_b(v):
            w.checked = bool(v)
        return w, (lambda: w.checked), set_b
    if kind == "int":
        w = pya.QSpinBox(parent)
        w.setRange(-2 ** 31, 2 ** 31 - 1)
        w.value = value if isinstance(value, int) else 0
        w.valueChanged += on_change

        def set_i(v):
            w.value = v if isinstance(v, int) else 0
        return w, (lambda: w.value), set_i
    if kind == "float":
        w = pya.QDoubleSpinBox(parent)
        w.setRange(*_FLOAT_RANGE)
        w.decimals = 4
        w.value = value if isinstance(value, (int, float)) else 0.0
        w.valueChanged += on_change

        def set_f(v):
            w.value = v if isinstance(v, (int, float)) else 0.0
        return w, (lambda: w.value), set_f
    edit = pya.QLineEdit(json.dumps(value) if kind == "json" else str(value or ""), parent)
    edit.textChanged += on_change

    def set_s(v):
        edit.text = json.dumps(v) if kind == "json" else str(v or "")
    if kind == "json":
        return edit, (lambda: _json_or_text(edit.text)), set_s
    if kind == "path":
        def browse():
            try:
                path = pya.QFileDialog.getOpenFileName(parent, option["key"], edit.text, "All files (*)")
                if path:
                    edit.text = path
            except Exception:
                import traceback
                traceback.print_exc()
        box = path_row(parent, edit, browse)
        box.setFocusProxy(edit)
        return box, (lambda: edit.text), set_s
    return edit, (lambda: edit.text), set_s


def _wrap_scroll(widget: pya.QWidget, parent) -> pya.QScrollArea:
    scroll = pya.QScrollArea(parent)
    scroll.widgetResizable = True
    scroll.frameShape = pya.QFrame.NoFrame
    scroll.setWidget(widget)
    return scroll


def _json_or_text(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text
