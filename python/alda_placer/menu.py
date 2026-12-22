"""Tools menu entry and toolbar button that open the modeless placer window."""
from __future__ import annotations

from pathlib import Path
import sys
import traceback

import pya

_ACTION = None      # keeps the action alive; KLayout holds only a weak reference
_DIALOG = None      # keeps the modeless window alive until closed


def install() -> None:
    """Add 'Tools → ALDA Placer…' once (no main window in batch mode → nothing to do)."""
    global _ACTION
    mw = pya.Application.instance().main_window()
    if mw is None or _ACTION is not None:
        return
    _ACTION = pya.Action()
    _ACTION.title = "ALDA Placer…"
    _ACTION.tool_tip = "Place a netlist's devices DRC-clean"
    _ACTION.icon = str(Path(__file__).with_name("icon.png"))
    _ACTION.on_triggered += _open_dialog
    menu = mw.menu()
    menu.insert_separator("tools_menu.end", "alda_placer_sep")
    menu.insert_item("tools_menu.end", "alda_placer", _ACTION)
    menu.insert_item("@toolbar.end", "alda_placer_tb", _ACTION)


def _clear_dialog(_result=None) -> None:
    global _DIALOG
    _DIALOG = None


def _open_dialog() -> None:
    global _DIALOG
    try:
        if _DIALOG is not None:
            _DIALOG.showNormal() if _DIALOG.isMinimized() else _DIALOG.show()
            _DIALOG.raise_()
            _DIALOG.activateWindow()
            return
        from alda_placer.dialog import PlacerDialog
        _DIALOG = PlacerDialog(pya.Application.instance().main_window())
        _DIALOG.finished += _clear_dialog
        _DIALOG.show()
        _DIALOG.raise_()
        _DIALOG.activateWindow()
    except Exception:
        text = traceback.format_exc()
        sys.stderr.write(text)
        pya.QMessageBox.warning(pya.Application.instance().main_window(),
                                "ALDA Placer: internal error", text)
