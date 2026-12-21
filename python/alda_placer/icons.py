"""Crisp 16x16 HiDPI monochrome vector icons drawn with QPainter.

Adapts automatically to dark and light themes via QPalette.WindowText; needs no external files and
looks identical across macOS, Linux and Windows. GUI-only (imports pya).
"""
from __future__ import annotations

import pya

_SIZE = 16
_DPR = 2
_PEN_WIDTH = 1.6
AMBER = "#e59819"


def make(kind: str, widget=None, color=None) -> pya.QIcon:
    """Return a theme-adaptive QIcon for kind: global, top, subckt, sweep, reload, json."""
    if color is None:
        color = widget.palette.color(pya.QPalette.WindowText) if widget is not None else pya.QColor(220, 220, 220)
    elif isinstance(color, str):
        color = pya.QColor(color)
    pm = pya.QPixmap(_SIZE * _DPR, _SIZE * _DPR)
    pm.fill(pya.QColor(0, 0, 0, 0))         # pya rejects Qt.GlobalColor (Qt.transparent) here
    p = pya.QPainter(pm)
    p.setRenderHint(pya.QPainter.Antialiasing, True)
    pen = pya.QPen(color)
    pen.setWidthF(_PEN_WIDTH * _DPR)
    pen.setCapStyle(pya.Qt.RoundCap)
    pen.setJoinStyle(pya.Qt.RoundJoin)
    p.setPen(pen)
    s = float(_DPR)
    if kind == "global":
        p.drawEllipse(pya.QRectF(2 * s, 2 * s, 12 * s, 12 * s))
        p.drawEllipse(pya.QRectF(5 * s, 2 * s, 6 * s, 12 * s))
        p.drawLine(pya.QPointF(2 * s, 8 * s), pya.QPointF(14 * s, 8 * s))
    elif kind == "top":
        p.drawRoundedRect(pya.QRectF(2.5 * s, 2.5 * s, 11 * s, 11 * s), 2 * s, 2 * s)
        p.drawRect(pya.QRectF(5.5 * s, 5.5 * s, 5 * s, 5 * s))
    elif kind == "subckt":
        p.drawRoundedRect(pya.QRectF(4 * s, 3 * s, 8 * s, 10 * s), 1.5 * s, 1.5 * s)
        p.drawLine(pya.QPointF(1.5 * s, 6 * s), pya.QPointF(4 * s, 6 * s))
        p.drawLine(pya.QPointF(1.5 * s, 10 * s), pya.QPointF(4 * s, 10 * s))
        p.drawLine(pya.QPointF(12 * s, 8 * s), pya.QPointF(14.5 * s, 8 * s))
    elif kind == "sweep":
        p.drawLine(pya.QPointF(2.5 * s, 12.5 * s), pya.QPointF(2.5 * s, 9.5 * s))
        p.drawLine(pya.QPointF(8 * s, 12.5 * s), pya.QPointF(8 * s, 6 * s))
        p.drawLine(pya.QPointF(13.5 * s, 12.5 * s), pya.QPointF(13.5 * s, 2.5 * s))
        p.drawLine(pya.QPointF(2.5 * s, 9.5 * s), pya.QPointF(13.5 * s, 2.5 * s))
    elif kind == "reload":
        p.drawArc(pya.QRectF(3 * s, 3 * s, 10 * s, 10 * s), 40 * 16, 285 * 16)
        p.drawLine(pya.QPointF(11.5 * s, 3.5 * s), pya.QPointF(13.5 * s, 6.2 * s))
        p.drawLine(pya.QPointF(13.5 * s, 6.2 * s), pya.QPointF(10.2 * s, 6.5 * s))
    elif kind == "json":
        font = pya.QFontDatabase.systemFont(pya.QFontDatabase.FixedFont)
        font.setPixelSize(int(12 * s))
        font.setBold(True)
        p.setFont(font)
        p.drawText(pya.QRectF(0, 0, _SIZE * _DPR, _SIZE * _DPR), int(pya.Qt.AlignCenter), "{}")
    p.end()
    pm.setDevicePixelRatio(_DPR)
    return pya.QIcon(pm)
