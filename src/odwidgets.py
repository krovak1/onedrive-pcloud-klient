"""odwidgets – motiv (tmavý/světlý), ikony kreslené kódem a vlastní widgety. Bez externích souborů."""
import math

from PyQt6.QtCore import QEasingCurve, QObject, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

THEMES = {
    "dark": dict(bg="#0d1015", side="#11151b", card="#161b22", card2="#1c222b", border="#252b36",
                 text="#e9edf4", muted="#8b94a5", accent="#4c8dff", accent2="#3a76e6", ok="#3ecf6b",
                 warn="#ffb43a", err="#ff6363", input="#0f1318", hover="#202733", sel="#1f2a3d"),
    "light": dict(bg="#f2f4f8", side="#ffffff", card="#ffffff", card2="#f5f7fb", border="#e1e5ed",
                  text="#19202c", muted="#667185", accent="#2f6fe4", accent2="#2459c2", ok="#1f9d4d",
                  warn="#c77a00", err="#d93a3a", input="#ffffff", hover="#edf0f6", sel="#e4edff"),
}
# barva služby: pCloud je oranžový, aby se okna a ikony jednotlivých účtů nepletly
PROVIDER_ACCENT = {"pcloud": {"dark": dict(accent="#ff8a2b", accent2="#e97712", sel="#3a2a1a"),
                              "light": dict(accent="#e8731a", accent2="#c75f0e", sel="#ffeedd")}}
from odbrand import BRAND  # noqa: E402
PROVIDER = {"name": BRAND["provider"]}
C = dict(THEMES["dark"])          # aktuální barvy (jeden sdílený slovník)


def set_provider(name):
    PROVIDER["name"] = name


class _Bus(QObject):
    changed = pyqtSignal()


BUS = _Bus()


def make_palette():
    pal = QPalette()
    R = QPalette.ColorRole
    for role, key in ((R.Window, "bg"), (R.Base, "input"), (R.AlternateBase, "card2"), (R.Text, "text"),
                      (R.WindowText, "text"), (R.Button, "card2"), (R.ButtonText, "text"), (R.ToolTipBase, "card2"),
                      (R.ToolTipText, "text"), (R.Highlight, "accent"), (R.PlaceholderText, "muted"),
                      (R.Link, "accent")):
        pal.setColor(role, QColor(C[key]))
    pal.setColor(R.HighlightedText, QColor("#ffffff"))
    return pal


def set_theme(name):
    C.clear()
    C.update(THEMES.get(name, THEMES["dark"]))
    C.update(PROVIDER_ACCENT.get(PROVIDER["name"], {}).get("light" if name == "light" else "dark", {}))
    _icon_cache.clear()
    app = QApplication.instance()
    if app is not None:
        app.setPalette(make_palette())
    BUS.changed.emit()


def rgba(hexcolor, a):
    c = QColor(hexcolor)
    return f"rgba({c.red()},{c.green()},{c.blue()},{a})"


def mix(c1, c2, t):
    a, b = QColor(c1), QColor(c2)
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


MONO = "'JetBrains Mono','Cascadia Mono','DejaVu Sans Mono','Liberation Mono',monospace"


def stylesheet():
    c = C
    return f"""
* {{ font-family:'Inter','Noto Sans','Segoe UI','Cantarell','DejaVu Sans',sans-serif; }}
QWidget {{ color:{c['text']}; font-size:13px; }}
QWidget#root, QWidget#page {{ background:{c['bg']}; }}
QScrollArea {{ background:transparent; border:none; }}
QScrollArea > QWidget > QWidget {{ background:transparent; }}
QWidget#sidebar {{ background:{c['side']}; border-right:1px solid {c['border']}; }}
QFrame#card {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:14px; }}
QFrame#tile {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:12px; }}
QFrame#banner {{ background:{rgba(c['err'], 28)}; border:1px solid {rgba(c['err'], 90)}; border-radius:12px; }}
QFrame#bannerw {{ background:{rgba(c['warn'], 28)}; border:1px solid {rgba(c['warn'], 90)}; border-radius:12px; }}
QFrame#sep {{ background:{c['border']}; max-height:1px; min-height:1px; border:none; }}
QLabel {{ background:transparent; }}
QLabel#h1 {{ font-size:22px; font-weight:700; }}
QLabel#h2 {{ font-size:15px; font-weight:600; }}
QLabel#big {{ font-size:24px; font-weight:700; }}
QLabel#muted {{ color:{c['muted']}; }}
QLabel#small {{ color:{c['muted']}; font-size:12px; }}
QPushButton {{ background:{c['card2']}; border:1px solid {c['border']}; border-radius:9px; padding:8px 16px; }}
QPushButton:hover {{ background:{c['hover']}; }}
QPushButton:disabled {{ color:{c['muted']}; }}
QPushButton#primary {{ background:{c['accent']}; border:1px solid {c['accent']}; color:#ffffff; font-weight:600; }}
QPushButton#primary:hover {{ background:{c['accent2']}; }}
QPushButton#ghost {{ background:transparent; border:1px solid transparent; color:{c['muted']}; }}
QPushButton#ghost:hover {{ background:{c['hover']}; color:{c['text']}; }}
QPushButton#danger {{ color:{c['err']}; }}
QPushButton#nav {{ background:transparent; border:none; border-radius:10px; padding:10px 14px; text-align:left;
  color:{c['muted']}; font-size:13.5px; }}
QPushButton#nav:hover {{ background:{c['hover']}; color:{c['text']}; }}
QPushButton#nav:checked {{ background:{rgba(c['accent'], 38)}; color:{c['text']}; font-weight:600; }}
QPushButton#chip {{ background:transparent; border:1px solid {c['border']}; border-radius:15px; padding:5px 14px;
  color:{c['muted']}; }}
QPushButton#chip:hover {{ background:{c['hover']}; }}
QPushButton#chip:checked {{ background:{rgba(c['accent'], 45)}; border-color:{c['accent']}; color:{c['text']}; }}
QLineEdit, QSpinBox, QComboBox {{ background:{c['input']}; border:1px solid {c['border']}; border-radius:9px;
  padding:7px 10px; selection-background-color:{c['accent']}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color:{c['accent']}; }}
QComboBox::drop-down {{ border:none; width:22px; }}
QComboBox QAbstractItemView {{ background:{c['card']}; border:1px solid {c['border']}; selection-background-color:{c['accent']};
  outline:none; padding:4px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width:0; }}
QProgressBar {{ background:{c['input']}; border:none; border-radius:4px; min-height:8px; max-height:8px; text-align:center; }}
QProgressBar::chunk {{ background:{c['accent']}; border-radius:4px; }}
QTableView, QListWidget, QTreeWidget {{ background:transparent; border:none; outline:none; alternate-background-color:{rgba(c['card2'], 120)};
  selection-background-color:{c['sel']}; selection-color:{c['text']}; }}
QTableView::item, QTreeWidget::item {{ padding:4px 6px; border:none; }}
QTableView::item:selected, QTreeWidget::item:selected {{ background:{c['sel']}; }}
QHeaderView::section {{ background:transparent; color:{c['muted']}; border:none; border-bottom:1px solid {c['border']};
  padding:8px 6px; font-weight:600; text-align:left; }}
QPlainTextEdit#logview {{ background:{c['input']}; border:1px solid {c['border']}; border-radius:10px; padding:8px;
  font-family:{MONO}; font-size:12px; selection-background-color:{c['accent']}; }}
QScrollBar:vertical {{ background:transparent; width:10px; margin:2px; }}
QScrollBar::handle:vertical {{ background:{c['border']}; border-radius:4px; min-height:30px; }}
QScrollBar::handle:vertical:hover {{ background:{c['muted']}; }}
QScrollBar:horizontal {{ background:transparent; height:10px; margin:2px; }}
QScrollBar::handle:horizontal {{ background:{c['border']}; border-radius:4px; min-width:30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QMenu {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:10px; padding:6px; }}
QMenu::item {{ padding:7px 22px; border-radius:6px; }}
QMenu::item:selected {{ background:{c['accent']}; color:#fff; }}
QMenu::separator {{ height:1px; background:{c['border']}; margin:5px 8px; }}
QToolTip {{ background:{c['card2']}; color:{c['text']}; border:1px solid {c['border']}; padding:5px 8px; }}
QCheckBox {{ spacing:8px; }}
QCheckBox::indicator {{ width:17px; height:17px; border-radius:5px; border:1px solid {c['border']}; background:{c['input']}; }}
QCheckBox::indicator:checked {{ background:{c['accent']}; border-color:{c['accent']}; }}
QRadioButton {{ spacing:8px; }}
QRadioButton::indicator {{ width:14px; height:14px; border-radius:9px; border:2px solid {c['muted']}; background:{c['input']}; }}
QRadioButton::indicator:checked {{ border:2px solid {c['accent']};
  background:qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {c['accent']}, stop:0.5 {c['accent']}, stop:0.56 {c['input']}, stop:1 {c['input']}); }}
QDialog {{ background:{c['bg']}; }}
"""


# ---------------------------------------------------------------- ikony
def paint_icon(p, name, r, color, width=1.9):
    """Čárové ikony v souřadnicích 24×24."""
    p.save()
    p.translate(r.topLeft())
    p.scale(r.width() / 24.0, r.height() / 24.0)
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    P = QPointF

    def poly(*pts):
        path = QPainterPath(P(*pts[0]))
        for q in pts[1:]:
            path.lineTo(P(*q))
        p.drawPath(path)

    def line(x1, y1, x2, y2):
        p.drawLine(P(x1, y1), P(x2, y2))

    if name == "home":
        for x, y in ((3, 3), (13, 3), (3, 13), (13, 13)):
            p.drawRoundedRect(QRectF(x, y, 8, 8), 2.2, 2.2)
    elif name == "activity":
        line(8, 19, 8, 5); poly((4, 9), (8, 5), (12, 9))
        line(16, 5, 16, 19); poly((12, 15), (16, 19), (20, 15))
    elif name == "history":
        p.drawEllipse(QRectF(3, 3, 18, 18)); poly((12, 7.5), (12, 12), (15.5, 14))
    elif name == "log":
        p.drawRoundedRect(QRectF(4, 3, 16, 18), 2.5, 2.5)
        line(8, 8, 16, 8); line(8, 12, 16, 12); line(8, 16, 13, 16)
    elif name == "settings":
        p.drawEllipse(QRectF(8.8, 8.8, 6.4, 6.4)); p.drawEllipse(QRectF(4.5, 4.5, 15, 15))
        for k in range(8):
            a = math.radians(k * 45)
            line(12 + 7.5 * math.cos(a), 12 + 7.5 * math.sin(a), 12 + 10 * math.cos(a), 12 + 10 * math.sin(a))
    elif name == "folder":
        poly((3, 6.5), (9, 6.5), (11.5, 9), (21, 9), (21, 19), (3, 19), (3, 6.5))
    elif name == "down":
        line(12, 4, 12, 16); poly((7, 11), (12, 16), (17, 11)); line(5, 20, 19, 20)
    elif name == "up":
        line(12, 20, 12, 8); poly((7, 13), (12, 8), (17, 13)); line(5, 4, 19, 4)
    elif name == "trash":
        p.drawRoundedRect(QRectF(6, 8, 12, 13), 2, 2); line(4, 6, 20, 6)
        poly((9, 6), (9, 3.5), (15, 3.5), (15, 6)); line(10, 11, 10, 18); line(14, 11, 14, 18)
    elif name == "swap":
        line(4, 8, 20, 8); poly((16, 4), (20, 8), (16, 12)); line(20, 16, 4, 16); poly((8, 12), (4, 16), (8, 20))
    elif name == "warn":
        poly((12, 3), (22, 20), (2, 20), (12, 3)); line(12, 9.5, 12, 14); p.drawPoint(P(12, 17.2))
    elif name == "error":
        p.drawEllipse(QRectF(3, 3, 18, 18)); line(9, 9, 15, 15); line(15, 9, 9, 15)
    elif name == "check":
        poly((5, 13), (10, 18), (19, 7))
    elif name == "pause":
        line(9, 5, 9, 19); line(15, 5, 15, 19)
    elif name == "play":
        poly((8, 5), (19, 12), (8, 19), (8, 5))
    elif name == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 50 * 16, 270 * 16); poly((18, 2.5), (18.3, 7.8), (13, 8.2))
    elif name == "search":
        p.drawEllipse(QRectF(4, 4, 13, 13)); line(15.5, 15.5, 21, 21)
    elif name == "copy":
        p.drawRoundedRect(QRectF(8, 8, 12, 12), 2.5, 2.5); poly((16, 8), (16, 5), (5, 5), (5, 16), (8, 16))
    elif name == "info":
        p.drawEllipse(QRectF(3, 3, 18, 18)); line(12, 11, 12, 17); p.drawPoint(P(12, 7.6))
    elif name == "external":
        poly((10, 5), (4, 5), (4, 20), (19, 20), (19, 14)); poly((14, 4), (20, 4), (20, 10)); line(20, 4, 11, 13)
    elif name == "cloud":
        path = QPainterPath(P(18, 10))
        path.lineTo(16.74, 10)
        path.arcTo(QRectF(1, 4, 16, 16), 14.5, 255.5)
        path.lineTo(18, 20)
        path.arcTo(QRectF(13, 10, 10, 10), 270, 180)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "user":
        p.drawEllipse(QRectF(8, 3.5, 8, 8)); p.drawArc(QRectF(4, 14, 16, 14), 20 * 16, 140 * 16)
    elif name == "clear":
        line(5, 5, 19, 19); line(19, 5, 5, 19)
    p.restore()


_icon_cache = {}


def icon(name, color=None, size=22):
    key = (name, C.get(color, color) if color else C["muted"], size)
    if key not in _icon_cache:
        pm = QPixmap(size * 2, size * 2)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_icon(p, name, QRectF(2, 2, size * 2 - 4, size * 2 - 4), key[1], 1.9)
        p.end()
        pm.setDevicePixelRatio(2)
        _icon_cache[key] = QIcon(pm)
    return _icon_cache[key]


def kind_style(kind):
    """(ikona, barva, český název) pro druh události."""
    return {"down": ("down", C["accent"], "Staženo"), "up": ("up", C["ok"], "Nahráno"),
            "del": ("trash", C["muted"], "Smazáno"), "move": ("swap", "#a371f7", "Přesunuto"),
            "conflict": ("warn", C["warn"], "Konflikt"), "error": ("error", C["err"], "Chyba")
            }.get(kind, ("info", C["muted"], kind))


# ---------------------------------------------------------------- widgety
class Card(QFrame):
    def __init__(self, parent=None, name="card"):
        super().__init__(parent)
        self.setObjectName(name)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 16, 18, 16)
        self.lay.setSpacing(10)


def label(text="", name=None, wrap=False):
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    lb.setWordWrap(wrap)
    return lb


def hline():
    f = QFrame()
    f.setObjectName("sep")
    return f


class IconLabel(QLabel):
    def __init__(self, name, color=None, size=18, parent=None):
        super().__init__(parent)
        self.name, self.color, self.px = name, color, size
        self.setFixedSize(size, size)
        self.refresh()
        BUS.changed.connect(self.refresh)

    def refresh(self):
        self.setPixmap(icon(self.name, self.color, self.px).pixmap(self.px, self.px))


class Toggle(QAbstractButton):
    """Přepínač ve stylu iOS/Fluent s animací."""

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 1.0 if checked else 0.0
        self.anim = QPropertyAnimation(self, b"knob", self)
        self.anim.setDuration(150)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.toggled.connect(self._animate)

    def _get(self):
        return self._pos

    def _set(self, v):
        self._pos = v
        self.update()

    knob = pyqtProperty(float, _get, _set)

    def _animate(self, on):
        self.anim.stop()
        self.anim.setStartValue(self._pos)
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(mix(C["border"], C["accent"], self._pos))
        p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(3 + 18 * self._pos, 3, 18, 18))


STATE_COLOR = {"idle": "ok", "syncing": "accent", "paused": "muted", "offline": "muted",
               "error": "err", "noauth": "warn"}


class StatusRing(QWidget):
    """Velký stavový kroužek: animovaný při synchronizaci, jinak ikona stavu."""

    def __init__(self, size=84, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.state, self.angle = "idle", 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)

    def set_state(self, s):
        self.state = s
        if s == "syncing":
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def _tick(self):
        if self.isVisible():
            self.angle = (self.angle - 7) % 360
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        col = QColor(C[STATE_COLOR.get(self.state, "muted")])
        r = QRectF(self.rect()).adjusted(6, 6, -6, -6)
        bg = QColor(col)
        bg.setAlpha(34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawEllipse(r)
        pen = QPen(col, 5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if self.state == "syncing":
            faint = QColor(col)
            faint.setAlpha(60)
            p.setPen(QPen(faint, 5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r)
            p.setPen(pen)
            p.drawArc(r, int(self.angle * 16), 110 * 16)
            glyph = "cloud"
        else:
            p.setPen(QPen(col, 3.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(r)
            glyph = {"idle": "check", "paused": "pause", "offline": "cloud", "error": "warn", "noauth": "user"
                     }.get(self.state, "cloud")
        s = self.width() * 0.40
        paint_icon(p, glyph, QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s), col.name(), 2.0)


class Donut(QWidget):
    def __init__(self, size=120, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.frac, self.center, self.sub = 0.0, "–", ""

    def set_values(self, frac, center, sub=""):
        self.frac, self.center, self.sub = max(0.0, min(1.0, frac)), center, sub
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(9, 9, -9, -9)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(C["border"]), 10))
        p.drawEllipse(r)
        col = C["err"] if self.frac > 0.95 else C["warn"] if self.frac > 0.85 else C["accent"]
        pen = QPen(QColor(col), 10)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        if self.frac > 0:
            p.drawArc(r, 90 * 16, int(-self.frac * 360 * 16))
        p.setPen(QColor(C["text"]))
        f = QFont(self.font())
        f.setPixelSize(20)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(self.rect()).adjusted(0, -8, 0, -8), Qt.AlignmentFlag.AlignCenter, self.center)
        f.setPixelSize(11)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(C["muted"]))
        p.drawText(QRectF(self.rect()).adjusted(0, 24, 0, 24), Qt.AlignmentFlag.AlignCenter, self.sub)


class BarChart(QWidget):
    """Sloupcový graf za posledních 7 dní: staženo (modře) a nahráno (zeleně)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(150)
        self.data = []          # [(popisek, staženo, nahráno)]

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        base, top = h - 24, 8
        p.setPen(QPen(QColor(C["border"]), 1))
        p.drawLine(0, base, w, base)
        if not self.data:
            return
        mx = max([d + u for _, d, u in self.data] + [1])
        n = len(self.data)
        slot = w / n
        bw = min(34, slot * 0.46)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        for k, (lab, d, u) in enumerate(self.data):
            x = k * slot + (slot - bw) / 2
            y = base
            for val, color in ((d, C["accent"]), (u, C["ok"])):
                if val <= 0:
                    continue
                hh = max(4.0, (base - top) * val / mx)
                y -= hh
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(color))
                p.drawRoundedRect(QRectF(x, y, bw, hh), 4, 4)
                y -= 2
            p.setPen(QColor(C["muted"]))
            p.drawText(QRectF(k * slot, base + 4, slot, 18), Qt.AlignmentFlag.AlignCenter, lab)
        p.end()


class Dot(QWidget):
    def __init__(self, color="muted", parent=None):
        super().__init__(parent)
        self.setFixedSize(10, 10)
        self.key = color

    def set_key(self, k):
        self.key = k
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.get(self.key, C["muted"])))
        p.drawEllipse(self.rect().adjusted(1, 1, -1, -1))


class RoundIcon(QWidget):
    """Ikona v barevném kroužku (dlaždice se statistikou, řádky aktivity)."""

    def __init__(self, name, color, size=36, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.name, self.color = name, color
        BUS.changed.connect(self.update)

    def set_icon(self, name, color):
        self.name, self.color = name, color
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(C.get(self.color, self.color))
        bg = QColor(c)
        bg.setAlpha(36)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawEllipse(self.rect())
        s = self.width() * 0.5
        paint_icon(p, self.name, QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s), c.name(), 2.0)


def hbox(*widgets, spacing=10, margins=(0, 0, 0, 0), stretch_last=False):
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        else:
            lay.addWidget(w)
    return lay
