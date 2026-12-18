"""FairShuffle's icon (#43): the drawings, the files in assets/icons/ and the taskbar check."""

from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from fairshuffle.ui import icons

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "make_icons.py"


def make_icons() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_icons", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def biggest_difference(first: QImage, second: QImage) -> int:
    """The largest gap in any colour channel of any pixel. Anti-aliased edges can come out a
    shade apart on another CPU, so the files are checked to match closely, not byte for byte."""
    assert first.size() == second.size()
    one = bytes(first.convertToFormat(QImage.Format.Format_ARGB32).constBits())
    two = bytes(second.convertToFormat(QImage.Format.Format_ARGB32).constBits())
    return max(abs(a - b) for a, b in zip(one, two, strict=True))


def colour_at(image: QImage, x: float, y: float) -> QColor:
    return image.pixelColor(round(x * (image.width() - 1)), round(y * (image.height() - 1)))


@pytest.mark.parametrize("size", icons.SIZES)
def test_the_app_icon_is_drawn_at_every_size(qapp: QApplication, size: int) -> None:
    image = icons.draw_app(size).toImage()

    assert (image.width(), image.height()) == (size, size)
    if size >= 24:  # below that the pips are a pixel or two of blended colour
        assert colour_at(image, 0.5, 0.5) == icons.PIP  # the middle pip
    assert colour_at(image, 0.0, 0.0).alpha() == 0  # rounded corners stay clear


@pytest.mark.parametrize("light", [False, True])
def test_the_tray_glyph_is_one_colour_with_the_pips_cut_out(
    qapp: QApplication, light: bool
) -> None:
    image = icons.draw_tray(64, light_taskbar=light).toImage()
    ink = icons.ON_LIGHT if light else icons.ON_DARK

    assert colour_at(image, 0.5, 0.5).alpha() == 0  # the middle pip is a hole
    assert colour_at(image, 0.5, 0.15) == ink  # the face between the top pips
    assert not icons.tray_icon(light).isNull()


def test_the_icon_files_match_the_drawings(qapp: QApplication) -> None:
    for name, data in make_icons().icon_files().items():
        saved = (ROOT / "assets" / "icons" / name).read_bytes()
        if name.endswith(".png"):
            assert biggest_difference(QImage.fromData(saved), QImage.fromData(data)) <= 16, name
        else:
            assert saved[:6] == data[:6], name  # same number of sizes


def test_the_ico_holds_every_size(qapp: QApplication) -> None:
    data = (ROOT / "assets" / "icons" / "fairshuffle.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    sides = [data[6 + 16 * index] or 256 for index in range(count)]

    assert (reserved, kind) == (0, 1)
    assert sides == list(icons.SIZES)


@pytest.mark.skipif(sys.platform != "win32", reason="reads the Windows registry")
def test_the_taskbar_check_reads_a_yes_or_no() -> None:
    assert icons.taskbar_is_light() in (True, False)


def test_an_unreadable_theme_counts_as_dark(monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform == "win32":
        import winreg

        def refuse(*_args: object) -> None:
            raise OSError("no such key")

        monkeypatch.setattr(winreg, "OpenKey", refuse)

    assert icons.taskbar_is_light() is False
