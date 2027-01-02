"""Vygeneruje ikony obou aplikací: onedrive-klient.(png|ico) a pcloud-klient.(png|ico). Spuštění: python make_icons.py"""
import os, sys
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
app = QGuiApplication(sys.argv)
here = Path(__file__).parent
sys.path.insert(0, str(here.parent / "src"))
import odwidgets as W  # noqa: E402


def draw(name, provider):
    """Ikona je nakreslená jednou v src/odwidgets.py (app_svg); odsud se ukládá pro balíčky."""
    from PyQt6.QtCore import QByteArray
    from PyQt6.QtSvg import QSvgRenderer
    svg = W.app_svg(provider)
    (here / f"{name}.svg").write_text(svg + "\n", encoding="utf-8")
    img = QImage(512, 512, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    img.save(str(here / f"{name}.png"))


def write_ico(png_path, ico_path, sizes=(16, 24, 32, 48, 64, 128, 256)):
    """ICO se záznamy ve formátu BMP (32 bit BGRA) – funguje ve Windows i v instalátoru NSIS (PNG uvnitř ICO neumí)."""
    import struct
    from PIL import Image
    src = Image.open(png_path).convert("RGBA")
    entries = []
    for s in sizes:
        im = src.resize((s, s), Image.LANCZOS)
        px = im.load()
        rows = bytearray()
        for y in range(s - 1, -1, -1):                       # BMP je uložen odspodu
            for x in range(s):
                r, g, b, a = px[x, y]
                rows += bytes((b, g, r, a))
        mask = bytes(((s + 31) // 32 * 4) * s)               # AND maska (nuly – průhlednost určuje alfa kanál)
        hdr = struct.pack("<IiiHHIIiiII", 40, s, s * 2, 1, 32, 0, len(rows) + len(mask), 0, 0, 0, 0)
        entries.append((s, hdr + bytes(rows) + mask))
    out = bytearray(struct.pack("<HHH", 0, 1, len(entries)))
    off = 6 + 16 * len(entries)
    for s, data in entries:
        out += struct.pack("<BBBBHHII", 0 if s >= 256 else s, 0 if s >= 256 else s, 0, 0, 1, 32, len(data), off)
        off += len(data)
    for _, data in entries:
        out += data
    Path(ico_path).write_bytes(bytes(out))


for name, provider in (("onedrive-klient", "onedrive"), ("pcloud-klient", "pcloud")):
    draw(name, provider)
    try:
        write_ico(here / f"{name}.png", here / f"{name}.ico")
    except ImportError:
        print("PNG vygenerováno; pro .ico nainstaluj Pillow (pip install pillow)")
print("ikony vygenerovány")


# --- malé ikony pro overlay v Průzkumníku Windows (odznak vlevo dole na průhledném pozadí)
from PyQt6.QtGui import QImage, QPainter, QPen, QPainterPath, QColor  # noqa: E402
from PyQt6.QtCore import Qt, QPointF, QRectF  # noqa: E402


def overlay(name, color, glyph):
    S = 256
    img = QImage(S, S, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = QRectF(8, 112, 136, 136)
    p.setBrush(QColor("white"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(r.adjusted(-6, -6, 6, 6))
    p.setBrush(QColor(color))
    p.drawEllipse(r)
    pen = QPen(QColor("white"), 17, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    c = r.center()
    path = QPainterPath()
    if glyph == "check":
        path.moveTo(c.x() - 34, c.y() + 2)
        path.lineTo(c.x() - 9, c.y() + 28)
        path.lineTo(c.x() + 36, c.y() - 26)
        p.drawPath(path)
    elif glyph == "sync":
        p.drawArc(QRectF(c.x() - 36, c.y() - 36, 72, 72), 40 * 16, 250 * 16)
        p.setBrush(QColor("white"))
        p.setPen(Qt.PenStyle.NoPen)
        tri = QPainterPath()
        tri.moveTo(c.x() + 44, c.y() - 22)
        tri.lineTo(c.x() + 44, c.y() + 10)
        tri.lineTo(c.x() + 14, c.y() - 4)
        p.drawPath(tri)
    else:
        p.drawLine(QPointF(c.x() - 24, c.y() - 24), QPointF(c.x() + 24, c.y() + 24))
        p.drawLine(QPointF(c.x() + 24, c.y() - 24), QPointF(c.x() - 24, c.y() + 24))
    p.end()
    img.save(str(here / f"{name}.png"))
    from PIL import Image
    Image.open(here / f"{name}.png").save(here / f"{name}.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])
    (here / f"{name}.png").unlink()


overlay("overlay-synced", "#2ea44f", "check")
overlay("overlay-syncing", "#2b88d8", "sync")
overlay("overlay-error", "#e5484d", "x")
