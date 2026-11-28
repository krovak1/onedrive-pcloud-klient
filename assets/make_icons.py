"""Vygeneruje ikony obou aplikací: onedrive-klient.(png|ico) a pcloud-klient.(png|ico). Spuštění: python make_icons.py"""
import os, sys
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen
app = QGuiApplication(sys.argv)
here = Path(__file__).parent
def draw(name, c1, c2, c3):
    S = 512
    img = QImage(S, S, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, S, S)
    g.setColorAt(0, QColor(c1)); g.setColorAt(1, QColor(c2))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(g)
    p.drawRoundedRect(QRectF(16, 16, S - 32, S - 32), 110, 110)
    c = QPainterPath()
    c.setFillRule(Qt.FillRule.WindingFill)
    k = S / 24.0
    c.addEllipse(QRectF(2.2 * k, 11 * k, 9 * k, 9 * k)); c.addEllipse(QRectF(6.5 * k, 4.5 * k, 11.5 * k, 11.5 * k))
    c.addEllipse(QRectF(12.5 * k, 9 * k, 9.5 * k, 11 * k)); c.addRoundedRect(QRectF(6 * k, 12 * k, 12 * k, 8 * k), 4 * k, 4 * k)
    p.setBrush(QColor("white")); p.drawPath(c)
    pen = QPen(QColor(c3), 20); pen.setCapStyle(Qt.PenCapStyle.RoundCap); pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(int(12 * k), int(17.8 * k), int(12 * k), int(11.8 * k))
    p.drawPolyline([__import__("PyQt6.QtCore", fromlist=["QPointF"]).QPointF(a, b) for a, b in
                    ((9.2 * k, 14.4 * k), (12 * k, 11.6 * k), (14.8 * k, 14.4 * k))])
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


BRANDS = (("onedrive-klient", "#4c8dff", "#2459c2", "#2f6fe4"), ("pcloud-klient", "#ff8a2b", "#d9680f", "#e8731a"))
for name, c1, c2, c3 in BRANDS:
    draw(name, c1, c2, c3)
    try:
        write_ico(here / f"{name}.png", here / f"{name}.ico")
    except ImportError:
        print("PNG vygenerováno; pro .ico nainstaluj Pillow (pip install pillow)")
print("ikony vygenerovány")
