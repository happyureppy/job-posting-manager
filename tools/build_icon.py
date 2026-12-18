"""Render the vector artwork to a multi-resolution Windows icon using Qt."""
from pathlib import Path
from struct import pack

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ART = Path(__file__).resolve().parents[1] / "src" / "qtui" / "job_manager.svg"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def build():
    svg = QSvgRenderer(str(ART))
    if not svg.isValid():
        raise ValueError("Invalid icon artwork")
    canvas = QImage(1024, 1024, QImage.Format.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as painter:
        svg.render(painter)
    header = bytearray(pack("<HHH", 0, 1, len(SIZES)))
    payload = bytearray()
    for size in SIZES:
        icon = canvas.scaledToWidth(size, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not icon.save(buf, "PNG"):
            raise RuntimeError("PNG encoding failed")
        # ICO stores 256 as zero. Each directory entry occupies 16 bytes.
        offset = 6 + 16 * len(SIZES) + len(payload)
        header.extend(pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, buf.size(), offset))
        payload.extend(bytes(buf.data()))
    ART.with_suffix(".ico").write_bytes(header + payload)


if __name__ == "__main__":
    build()
