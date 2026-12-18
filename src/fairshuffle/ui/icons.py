"""FairShuffle's own icon: a die showing five, drawn in code so it is sharp at every size (#43).

A die says "random" without words, and five pips sit in a pattern that still reads at 16 pixels.
It looks nothing like Spotify's logo (a green circle with three curved bars), as the Developer
Policy asks.

Two forms:

- app_icon(): white die face on a blue tile, for windows, the About box and FairShuffle.exe.
- tray_icon(light_taskbar): a one-colour die with the pips cut out, like the other icons in the
  Windows 11 notification area. White on a dark taskbar, near-black on a light one (#44).

scripts/make_icons.py writes the same drawings to assets/icons/ (PNGs and the .ico the build
uses), so the files and the running app can't drift apart.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap

TILE = QColor("#0067c0")  # the default Windows 11 accent blue
FACE = QColor("white")
PIP = QColor("#0067c0")
ON_DARK = QColor("white")  # tray glyph on a dark taskbar
ON_LIGHT = QColor("#1c1c1c")  # tray glyph on a light taskbar, as Windows' own icons
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

# Pip centres on a die face one unit wide, the five pattern: four corners and the middle.
_PIPS = ((0.27, 0.27), (0.73, 0.27), (0.5, 0.5), (0.27, 0.73), (0.73, 0.73))
_PIP_RADIUS = 0.105
_CORNER = 0.22  # corner radius of the die, as a share of its width


def _pips(rect: QRectF) -> Iterator[tuple[QPointF, float]]:
    radius = _PIP_RADIUS * rect.width()
    for x, y in _PIPS:
        yield QPointF(rect.left() + x * rect.width(), rect.top() + y * rect.height()), radius


def _die_path(rect: QRectF) -> QPainterPath:
    """The die face with its pips cut out, so whatever is behind shows through them."""
    path = QPainterPath()
    corner = _CORNER * rect.width()
    path.addRoundedRect(rect, corner, corner)
    for centre, radius in _pips(rect):
        hole = QPainterPath()
        hole.addEllipse(centre, radius, radius)
        path = path.subtracted(hole)
    return path


def _canvas(size: int) -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    return pixmap, painter


def draw_app(size: int) -> QPixmap:
    """The app icon at size x size pixels: a white die face on a blue rounded tile."""
    pixmap, painter = _canvas(size)
    margin = size / 32
    tile = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    painter.setBrush(TILE)
    painter.drawRoundedRect(tile, size * 0.22, size * 0.22)
    inset = size * (0.12 if size < 32 else 0.18)  # a bigger face where pixels are few
    face = tile.adjusted(inset, inset, -inset, -inset)
    painter.setBrush(FACE)
    corner = _CORNER * face.width()
    painter.drawRoundedRect(face, corner, corner)
    painter.setBrush(PIP)
    for centre, radius in _pips(face):
        painter.drawEllipse(centre, radius, radius)
    painter.end()
    return pixmap


def draw_tray(size: int, light_taskbar: bool) -> QPixmap:
    """The tray glyph at size x size pixels: a one-colour die with the pips cut out."""
    pixmap, painter = _canvas(size)
    margin = max(1.0, size / 16)
    face = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    painter.fillPath(_die_path(face), ON_LIGHT if light_taskbar else ON_DARK)
    painter.end()
    return pixmap


def app_icon() -> QIcon:
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(draw_app(size))
    return icon


def tray_icon(light_taskbar: bool) -> QIcon:
    icon = QIcon()
    for size in SIZES[:7]:  # the notification area never shows more than 64 pixels
        icon.addPixmap(draw_tray(size, light_taskbar))
    return icon


def taskbar_is_light() -> bool:
    """Whether Windows draws the taskbar light (Settings > Personalization > Colors).

    Windows keeps this apart from the app theme: "Choose your mode: Custom" can pair a dark
    taskbar with light apps. Anything unreadable counts as dark, the Windows 11 default.
    """
    if sys.platform != "win32":
        return False
    import winreg  # noqa: PLC0415  # Windows only

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, kind = winreg.QueryValueEx(key, "SystemUsesLightTheme")
    except OSError:
        return False
    return kind == winreg.REG_DWORD and value == 1
