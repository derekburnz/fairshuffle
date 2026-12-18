"""Write FairShuffle's icons to assets/icons/ from the drawings in fairshuffle.ui.icons (#43).

    uv run python scripts/make_icons.py

Writes fairshuffle.ico (every size from 16 to 256 pixels, used by FairShuffle.exe), the app
icon as a 256-pixel PNG and the tray glyph for dark and light taskbars as 64-pixel PNGs. Run it
again after changing the drawings; a test checks the files still match.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "icons"
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication, QPixmap  # noqa: E402

from fairshuffle.ui.icons import SIZES, draw_app, draw_tray  # noqa: E402


def png_bytes(pixmap: QPixmap) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")
    buffer.close()
    return bytes(data.data())


def ico_bytes(images: list[tuple[int, bytes]]) -> bytes:
    """An .ico holding PNG images (allowed since Windows Vista): header, directory, then data."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    directory = b""
    for size, png in images:
        side = 0 if size >= 256 else size  # 0 means 256 in an icon directory
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    return header + directory + b"".join(png for _, png in images)


def icon_files() -> dict[str, bytes]:
    """Every file this script writes, by name."""
    return {
        "fairshuffle.ico": ico_bytes([(size, png_bytes(draw_app(size))) for size in SIZES]),
        "fairshuffle-256.png": png_bytes(draw_app(256)),
        "tray-dark-taskbar.png": png_bytes(draw_tray(64, light_taskbar=False)),
        "tray-light-taskbar.png": png_bytes(draw_tray(64, light_taskbar=True)),
    }


def main() -> int:
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in icon_files().items():
        (OUT / name).write_bytes(data)
        print(f"wrote assets/icons/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
