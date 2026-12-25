"""EXPLORE surface. The program's own icon: the program file, the window, and the taskbar.

    python -m srcexplorer.theme.appicon DRAWING [--small DRAWING]

DRAWING is an SVG, or a PNG of 256 pixels or more on its longer side. One that is
not square stands in the middle. ``--small`` is a simpler drawing for 16 to 40
pixels, the sizes of lists, of window corners, and of the taskbar. Both are kept
in *app-icon* beside this file, with the icon file made from them. Without that
file the program runs with the plain icon Windows and PyInstaller give it.
"""
from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "app-icon"
ICO = FOLDER / "SRC-Explorer.ico"

#: What Windows asks for between 100 % and 250 % scaling, and the large views.
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
SMALL = 40


class Refused(ValueError):
    """A drawing that cannot become an icon, in one sentence."""


def _middle(width: float, height: float, size: int) -> tuple[int, int, int, int]:
    """Where a drawing of these proportions stands in a square, in whole pixels."""
    scale = size / max(width, height)
    wide, high = max(1, round(width * scale)), max(1, round(height * scale))
    return (size - wide) // 2, (size - high) // 2, wide, high


def _picture(drawing: Path):
    """The drawing as something that paints itself into a square of any size."""
    from PySide6.QtCore import QRectF, Qt                      # noqa: PLC0415
    from PySide6.QtGui import QImage                           # noqa: PLC0415
    if drawing.suffix.lower() == ".svg":
        from PySide6.QtSvg import QSvgRenderer                 # noqa: PLC0415
        svg = QSvgRenderer(str(drawing))
        if not svg.isValid():
            raise Refused("%s is not an SVG that Qt can draw" % drawing.name)
        box = svg.viewBoxF()
        return lambda painter, size: svg.render(painter, QRectF(*_middle(box.width(), box.height(), size)))
    image = QImage(str(drawing))
    if image.isNull():
        raise Refused("%s is neither an SVG nor a picture Qt can read" % drawing.name)
    longer = max(image.width(), image.height())
    if longer < SIZES[-1]:
        raise Refused("%s has %d pixels on its longer side; the icon needs %d"
                      % (drawing.name, longer, SIZES[-1]))
    image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

    def paint(painter, size):
        left, top, width, height = _middle(image.width(), image.height(), size)
        painter.drawImage(left, top, image.scaled(
            width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
    return paint


def _png(picture, size: int) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # noqa: PLC0415
    from PySide6.QtGui import QImage, QPainter                 # noqa: PLC0415
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    picture(painter, size)
    painter.end()
    held = QByteArray()
    out = QBuffer(held)
    out.open(QIODevice.OpenModeFlag.WriteOnly)
    image.convertToFormat(QImage.Format.Format_ARGB32).save(out, "PNG")
    return bytes(held.data())


def make(drawing: Path, small: Path | None = None) -> bytes:
    """The icon file: one PNG a size, as Windows Vista and later read it."""
    large = _picture(Path(drawing))
    little = _picture(Path(small)) if small else large
    pictures = [_png(little if size <= SMALL else large, size) for size in SIZES]
    at = 6 + 16 * len(SIZES)
    head = struct.pack("<HHH", 0, 1, len(SIZES))
    for size, png in zip(SIZES, pictures):
        head += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                            len(png), at)
        at += len(png)
    return head + b"".join(pictures)


def pictures(data: bytes) -> list[bytes]:
    """The PNG files in an icon file :func:`make` wrote."""
    count = struct.unpack_from("<HHH", data)[2]
    rows = [struct.unpack_from("<II", data, 6 + 16 * i + 8) for i in range(count)]
    return [data[at:at + size] for size, at in rows]


def window_icon(path: Path | None = None):
    """The icon as a ``QIcon``, or ``None`` where there is no icon file."""
    from PySide6.QtGui import QIcon, QPixmap                   # noqa: PLC0415
    try:
        data = Path(path or ICO).read_bytes()
    except OSError:
        return None
    icon = QIcon()
    # Not by Qt's reader of .ico files: that is a plugin the package leaves out.
    for png in pictures(data):
        pixmap = QPixmap()
        if pixmap.loadFromData(png, "PNG"):
            icon.addPixmap(pixmap)
    return None if icon.isNull() else icon


def main(argv: list[str] | None = None, folder: Path = FOLDER) -> int:
    parser = argparse.ArgumentParser(prog="srcexplorer.theme.appicon",
                                     description=__doc__.split("\n", 1)[0])
    parser.add_argument("drawing", type=Path)
    parser.add_argument("--small", type=Path)
    args = parser.parse_args(argv)
    from PySide6.QtGui import QGuiApplication                  # noqa: PLC0415
    app = QGuiApplication.instance() or QGuiApplication(["appicon"])
    try:
        data = make(args.drawing, args.small)
        kept = {"drawing" + args.drawing.suffix.lower(): args.drawing.read_bytes()}
        if args.small:
            kept["drawing-small" + args.small.suffix.lower()] = args.small.read_bytes()
    except (OSError, Refused) as error:
        print("no icon was made: %s" % error, file=sys.stderr)
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("drawing*.*"):
        old.unlink()
    for name, held in {**kept, ICO.name: data}.items():
        (folder / name).write_bytes(held)
    print("wrote %s: %d sizes, %d bytes" % (ICO.name, len(SIZES), len(data)))
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
