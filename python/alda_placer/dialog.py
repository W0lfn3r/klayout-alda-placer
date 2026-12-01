"""Placer dialog: tab layout of the planned flow (placeholders until the engine is wired)."""
from __future__ import annotations

import sys

import pya

from alda_placer import __version__, engine

_TABS = (
    ("Netlist", "SPICE netlist, top subckt, optional parameter JSON."),
    ("PDK", "Technology, PDK root, spacing rules (cached / shipped / extract)."),
    ("Devices", "Generated blocks and their variants."),
    ("Placement", "Algorithm, seed, weights, time limit, solver."),
)


class PlacerDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer %s" % __version__
        self.resize(640, 420)
        layout = pya.QVBoxLayout(self)
        tabs = pya.QTabWidget(self)
        for title, text in _TABS:
            tabs.addTab(self._label(text + "\n\n(not implemented yet)"), title)
        tabs.addTab(self._label(self._run_text()), "Run")
        layout.addWidget(tabs)
        close = pya.QPushButton("Close", self)
        close.clicked += self.accept
        layout.addWidget(close)

    def _label(self, text: str) -> pya.QLabel:
        label = pya.QLabel(text, self)
        label.wordWrap = True
        label.alignment = pya.Qt.AlignTop
        return label

    @staticmethod
    def _run_text() -> str:
        found = engine.find_python()
        kl_py = "%d.%d" % sys.version_info[:2]
        if found is None:
            eng = "no Python >= %d.%d on PATH (needed for the engine)" % engine.MIN_VERSION
        else:
            eng = "%s (%d.%d)" % (found[0], *found[1])
        return "%s, its Python %s\nEngine Python: %s" % (
            pya.Application.instance().version(), kl_py, eng)
