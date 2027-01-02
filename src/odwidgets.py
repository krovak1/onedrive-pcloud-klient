"""odwidgets – motiv (tmavý/světlý), ikony kreslené kódem a vlastní widgety. Bez externích souborů."""
import os
import tempfile
import zlib
from functools import lru_cache

from PyQt6.QtCore import QByteArray, QEasingCurve, QObject, QPropertyAnimation, QRectF, Qt, QTimer, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

# stejné motivy jako AudioForge a NewsForge
THEMES = {
    "dark": dict(bg="#0d1014", side="#11151a", card="#161b21", card2="#1c222a", border="#262d36", text="#e8ebf0",
                 muted="#8a94a3", accent="#38bdf8", accent2="#2563eb", ok="#22c55e", warn="#f59e0b", err="#ef4444", hover="#232a33"),
    "light": dict(bg="#f3f5f8", side="#ffffff", card="#ffffff", card2="#f0f3f6", border="#dde3ea", text="#141a22",
                  muted="#5f6b7a", accent="#0284c7", accent2="#2563eb", ok="#16a34a", warn="#d97706", err="#dc2626", hover="#e8edf2"),
    "mussel": dict(bg="#f4f2f8", side="#ece9f4", card="#ffffff", card2="#f4f1f9", border="#ddd7e8", text="#1c1e35",
                   muted="#6a6782", accent="#3d4a8f", accent2="#7b5aa6", ok="#17876a", warn="#c07812", err="#c0334f", hover="#e8e3f2"),
    "retro": dict(bg="#1d1d2b", side="#232334", card="#29293d", card2="#323249", border="#45455f", text="#e6e6ef",
                  muted="#9c9cb6", accent="#2ee62e", accent2="#c9a63a", ok="#2ee62e", warn="#e6b422", err="#ef4444", hover="#3b3b56"),
    "amber": dict(bg="#12100c", side="#17140f", card="#1f1b14", card2="#28231a", border="#3a3224", text="#f3ead9",
                  muted="#a89a80", accent="#f59e0b", accent2="#ea580c", ok="#84cc16", warn="#f59e0b", err="#ef4444", hover="#332c20"),
    "neon": dict(bg="#0e0a18", side="#130d21", card="#1a122c", card2="#221839", border="#33254f", text="#f1ebff",
                 muted="#9d8fc0", accent="#ec4899", accent2="#8b5cf6", ok="#22d3ee", warn="#fbbf24", err="#f43f5e", hover="#2d2049"),
}
THEME_NAMES = {"dark": "Tmavý", "light": "Světlý", "mussel": "Mušle", "retro": "Retro", "amber": "Jantar", "neon": "Neon"}
# barva služby v tmavém a světlém motivu: OneDrive modrý, pCloud oranžový, aby se okna nepletla
PROVIDER_ACCENT = {"pcloud": {"dark": dict(accent="#ff9a3c", accent2="#ea580c"),
                              "light": dict(accent="#e8620c", accent2="#f5851f")}}
from odbrand import BRAND  # noqa: E402
PROVIDER = {"name": BRAND["provider"]}
C = dict(THEMES["dark"])          # aktuální barvy (jeden sdílený slovník)
C.update(input=C["card2"], sel=C["hover"])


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
    C.update(PROVIDER_ACCENT.get(PROVIDER["name"], {}).get(name, {}))
    C.update(input=C["card2"], sel=C["hover"])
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


def lighten(color, amt=0.14):
    return mix(color, "#ffffff", amt).name()


def contrast(a, b):
    def lum(c):
        c = QColor(c)
        v = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in (c.redF(), c.greenF(), c.blueF())]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    x, y = sorted((lum(a), lum(b)))
    return (y + .05) / (x + .05)


def on_accent():
    """Barva textu na zvýrazněném tlačítku, čitelná i na světle zelené."""
    return "#ffffff" if contrast("#ffffff", mix(C["accent"], C["accent2"], .5)) >= 2.1 else "#0b0f14"


MONO = "'JetBrains Mono','Cascadia Mono','DejaVu Sans Mono','Liberation Mono',monospace"
CHECK = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" fill="none" stroke="COLOR" '
         'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
ARROW = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 6l4.5 4.5L12.5 6" fill="none" stroke="COLOR" '
         'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>')
ARROW_R = ARROW.replace("M3.5 6l4.5 4.5L12.5 6", "M6 3.5l4.5 4.5L6 12.5")


def _asset(name, svg, color):
    """Uloží SVG do dočasné složky (pro url() ve stylu) a vrátí hodnotu url(...)."""
    svg = svg.replace("COLOR", color)
    d = os.path.join(tempfile.gettempdir(), f"{BRAND['cmd']}-assets-{os.getuid() if hasattr(os, 'getuid') else 'win'}")
    p = os.path.join(d, f"{name}-{zlib.crc32(svg.encode()):08x}.svg")
    try:
        os.makedirs(d, exist_ok=True)
        if not os.path.exists(p):
            with open(p, "w", encoding="utf-8") as f:
                f.write(svg)
    except OSError:
        return "none"
    return 'url("' + p.replace("\\", "/") + '")'


def stylesheet():
    c = C
    fonts = "'Segoe UI Variable Text','Segoe UI'," if os.name == "nt" else ""
    grad = f"qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {c['accent']}, stop:1 {c['accent2']})"
    gradh = f"qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {lighten(c['accent'])}, stop:1 {lighten(c['accent2'])})"
    return f"""
* {{ font-family:{fonts}'Inter','Noto Sans','Cantarell','DejaVu Sans',sans-serif; }}
QWidget {{ color:{c['text']}; font-size:13px; }}
QMainWindow, QWidget#root, QWidget#page {{ background:{c['bg']}; }}
QScrollArea {{ background:transparent; border:none; }}
QScrollArea > QWidget > QWidget {{ background:transparent; }}
QWidget#sidebar {{ background:{c['side']}; border-right:1px solid {c['border']}; }}
QFrame#card {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:14px; }}
QFrame#tile {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:14px; }}
QFrame#hero {{ border-radius:18px; border:1px solid {c['border']};
  background:qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {c['card']}, stop:1 {c['card2']}); }}
QFrame#banner {{ background:{rgba(c['err'], 28)}; border:1px solid {rgba(c['err'], 90)}; border-radius:12px; }}
QFrame#bannerw {{ background:{rgba(c['warn'], 28)}; border:1px solid {rgba(c['warn'], 90)}; border-radius:12px; }}
QFrame#sep {{ background:{c['border']}; max-height:1px; min-height:1px; border:none; }}
QLabel {{ background:transparent; }}
QLabel#brand {{ font-size:17px; font-weight:700; }}
QLabel#h1 {{ font-size:26px; font-weight:700; }}
QLabel#h2 {{ font-size:15px; font-weight:600; }}
QLabel#state {{ font-size:22px; font-weight:700; }}
QLabel#big {{ font-size:24px; font-weight:700; }}
QLabel#muted {{ color:{c['muted']}; }}
QLabel#small {{ color:{c['muted']}; font-size:12px; }}
QLabel#pill {{ background:{rgba(c['accent'], 40)}; color:{c['accent']}; border-radius:10px; padding:3px 10px;
  font-size:11px; font-weight:700; }}
QPushButton {{ background:{c['card2']}; border:1px solid {c['border']}; border-radius:9px; padding:8px 16px;
  font-weight:600; outline:0; }}
QPushButton:hover {{ background:{c['hover']}; }}
QPushButton:pressed {{ background:{c['border']}; }}
QPushButton:focus {{ border-color:{c['accent']}; }}
QPushButton:disabled {{ color:{c['muted']}; }}
QPushButton#primary {{ background:{grad}; border:1px solid transparent; color:{on_accent()}; }}
QPushButton#primary:hover {{ background:{gradh}; }}
QPushButton#primary:disabled {{ background:{c['border']}; color:{c['muted']}; }}
QPushButton#ghost {{ background:transparent; border:1px solid transparent; color:{c['accent']}; padding:6px 10px; }}
QPushButton#ghost:hover {{ background:{c['hover']}; }}
QPushButton#danger {{ color:{c['err']}; }}
QPushButton#nav {{ background:transparent; border:none; border-left:3px solid transparent; border-radius:10px;
  padding:6px 12px; text-align:left; color:{c['muted']}; }}
QPushButton#nav:hover {{ background:{c['hover']}; color:{c['text']}; }}
QPushButton#nav:focus {{ color:{c['text']}; }}
QPushButton#nav:checked {{ background:{c['hover']}; color:{c['accent']}; border-left:3px solid {c['accent']}; }}
QPushButton#chip {{ border-radius:14px; padding:5px 13px; color:{c['muted']}; }}
QPushButton#chip:checked {{ background:{c['accent']}; border-color:{c['accent']}; color:{on_accent()}; }}
QLineEdit, QSpinBox, QComboBox {{ background:{c['input']}; border:1px solid {c['border']}; border-radius:8px;
  padding:7px 10px; selection-background-color:{c['accent2']}; selection-color:#ffffff; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color:{c['accent']}; }}
QComboBox::drop-down {{ border:none; width:24px; }}
QComboBox::down-arrow {{ image:{_asset('arrow', ARROW, c['muted'])}; width:12px; height:12px; }}
QComboBox QAbstractItemView {{ background:{c['card']}; border:1px solid {c['border']}; selection-background-color:{c['hover']};
  selection-color:{c['text']}; outline:none; padding:4px; }}
QSpinBox::up-button, QSpinBox::down-button {{ width:0; }}
QProgressBar {{ background:{c['border']}; border:none; border-radius:4px; min-height:8px; max-height:8px; text-align:center; }}
QProgressBar::chunk {{ border-radius:4px; background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {c['accent']}, stop:1 {c['accent2']}); }}
QTableView, QListWidget, QTreeWidget {{ background:transparent; border:none; outline:none; alternate-background-color:{c['card2']};
  selection-background-color:{c['sel']}; selection-color:{c['text']}; gridline-color:transparent; }}
QTableView::item, QTreeWidget::item {{ padding:4px 6px; border:none; }}
QTreeWidget::item:hover, QListWidget::item:hover {{ background:{c['hover']}; }}
QTableView::item:selected, QTreeWidget::item:selected, QListWidget::item:selected {{ background:{c['sel']}; color:{c['text']}; }}
QListWidget::item {{ border-radius:9px; padding:4px; }}
QTreeView::branch {{ background:transparent; border-image:none; image:none; }}
QTreeView::branch:has-children:closed {{ image:{_asset('right', ARROW_R, c['muted'])}; }}
QTreeView::branch:has-children:open {{ image:{_asset('arrow', ARROW, c['muted'])}; }}
QHeaderView {{ background:transparent; }}
QHeaderView::section {{ background:transparent; color:{c['muted']}; border:none; border-bottom:1px solid {c['border']};
  padding:8px 6px; font-weight:600; font-size:12px; text-align:left; }}
QPlainTextEdit#logview {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:12px; padding:8px;
  font-family:{MONO}; font-size:12px; selection-background-color:{c['accent2']}; }}
QScrollBar:vertical {{ background:transparent; width:10px; margin:2px; }}
QScrollBar::handle:vertical {{ background:{c['border']}; border-radius:3px; min-height:30px; }}
QScrollBar::handle:vertical:hover {{ background:{c['muted']}; }}
QScrollBar:horizontal {{ background:transparent; height:10px; margin:2px; }}
QScrollBar::handle:horizontal {{ background:{c['border']}; border-radius:3px; min-width:30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QMenu {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:10px; padding:6px; }}
QMenu::item {{ padding:7px 22px 7px 12px; border-radius:6px; }}
QMenu::item:selected {{ background:{c['hover']}; }}
QMenu::item:disabled {{ color:{c['muted']}; }}
QMenu::separator {{ height:1px; background:{c['border']}; margin:5px 8px; }}
QToolTip {{ background:{c['card2']}; color:{c['text']}; border:1px solid {c['border']}; padding:6px; }}
QCheckBox {{ spacing:9px; }}
QCheckBox::indicator, QTreeView::indicator {{ width:16px; height:16px; border-radius:5px; border:2px solid {c['muted']}; background:{c['input']}; }}
QCheckBox::indicator:hover, QTreeView::indicator:hover {{ border-color:{c['accent']}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{ background:{c['accent']}; border-color:{c['accent']};
  image:{_asset('check', CHECK, on_accent())}; }}
QTreeView::indicator:disabled {{ border-color:{c['border']}; background:{c['bg']}; }}
QRadioButton {{ spacing:8px; }}
QRadioButton::indicator {{ width:14px; height:14px; border-radius:9px; border:2px solid {c['muted']}; background:{c['input']}; }}
QRadioButton::indicator:checked {{ border:2px solid {c['accent']};
  background:qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 {c['accent']}, stop:0.5 {c['accent']}, stop:0.56 {c['input']}, stop:1 {c['input']}); }}
QDialog, QMessageBox {{ background:{c['bg']}; }}
"""


# ---------------------------------------------------------------- ikony
ICONS = {
    'home': '<path d="M3.5 11 12 4l8.5 7"/><path d="M5.5 9.5V20h13V9.5"/><path d="M10 20v-5.5h4V20"/>',
    'history': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'log': '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.75" cy="6.5" r=".9"/><circle cx="4.75" cy="12" r=".9"/><circle cx="4.75" cy="17.5" r=".9"/>',
    'settings': '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
    'folder': '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/>',
    'up': '<path d="M12 19V5M6 11l6-6 6 6"/>',
    'trash': '<path d="M4 6.5h16M9.5 6.5V4h5v2.5M6 6.5l1 14h10l1-14"/>',
    'warn': '<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2h.01"/>',
    'check': '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    'pause': '<path d="M8 5v14M16 5v14"/>',
    'play': '<path d="M7 4.5v15l12-7.5z"/>',
    'refresh': '<path d="M20 12a8 8 0 1 1-2.4-5.7L20 8.5"/><path d="M20 3.5v5h-5"/>',
    'search': '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    'info': '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.7h.01"/>',
    'external': '<path d="M14 4h6v6M20 4l-9 9"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
    'cloud': '<path d="M7 18.5a4.3 4.3 0 0 1-.6-8.5 6 6 0 0 1 11.6 1.2 3.7 3.7 0 0 1-.6 7.3z"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4.500 20c.8-4 3.800-6 7.500-6s6.700 2 7.500 6"/>',
    'clear': '<path d="M6 6l12 12M18 6 6 18"/>',
    'palette': '<path d="M12 3a9 9 0 1 0 0 18c1.6 0 2-1 1.5-2.1-.6-1.3.1-2.6 1.6-2.6H17a4 4 0 0 0 4-4C21 7 17 3 12 3z"/><circle cx="7.5" cy="11" r="1"/><circle cx="11" cy="7.3" r="1"/><circle cx="15.8" cy="8.6" r="1"/>',
    'file': '<path d="M6 2.5h8.5L19 7v14.5H6z"/><path d="M14 2.5V7h5"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>',
    'power': '<path d="M12 3v8"/><path d="M6.5 6.5a7.5 7.5 0 1 0 11 0"/>',
    'activity': '<path d="M8 19V5M4 9l4-4 4 4"/><path d="M16 5v14M12 15l4 4 4-4"/>',
    'down': '<path d="M12 5v14M6 13l6 6 6-6"/>',
    'swap': '<path d="M4 8h16M16 4l4 4-4 4M20 16H4M8 12l-4 4 4 4"/>',
    'error': '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6M15 9l-6 6"/>',
    'copy': '<rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V5.500A1.500 1.500 0 0 0 14.500 4h-9A1.500 1.500 0 0 0 4 5.500v9A1.500 1.500 0 0 0 5.500 16H8"/>',
}


@lru_cache(maxsize=512)
def _renderer(name, color, width):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="{width}" '
           f'stroke-linecap="round" stroke-linejoin="round">{ICONS.get(name, ICONS["info"])}</svg>')
    return QSvgRenderer(QByteArray(svg.encode()))


def paint_icon(p, name, r, color, width=1.9):
    """Čárová ikona (stejná sada jako v AudioForge) do obdélníku r."""
    _renderer(name, QColor(color).name(), width).render(p, r)


def service_colors():
    """Barvy ikony aplikace: OneDrive modrá, pCloud oranžová. Nezávisí na motivu."""
    return ("#ffb02e", "#ea580c") if PROVIDER["name"] == "pcloud" else ("#38bdf8", "#2563eb")


def app_svg(name=None):
    """Ikona aplikace v řadě Forge: mrak s šipkami synchronizace na kovadlině."""
    a, b = ("#ffb02e", "#ea580c") if (name or PROVIDER["name"]) == "pcloud" else ("#38bdf8", "#2563eb")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><defs>'
        f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/>'
        '</linearGradient><linearGradient id="gl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff" stop-opacity=".30"/>'
        '<stop offset="1" stop-color="#ffffff" stop-opacity="0"/></linearGradient></defs>'
        '<rect width="128" height="128" rx="30" fill="url(#bg)"/>'
        '<path d="M0 30A30 30 0 0 1 30 0H98A30 30 0 0 1 128 30V66H0Z" fill="url(#gl)"/>'
        '<g transform="translate(14 -5) scale(4.15)"><path fill="#ffffff" d="M7 18.5a4.3 4.3 0 0 1-.6-8.5 6 6 0 0 1 11.6 1.2 3.7 3.7 0 0 1-.6 7.3z"/>'
        f'<path d="M10.100 16.300v-5.600M7.900 12.800l2.200-2.200 2.200 2.200M14.300 10.900v5.600M12.100 14.400l2.200 2.200 2.200-2.200" fill="none" stroke="{b}" '
        'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></g>'
        '<path fill="#ffffff" d="M12 78H108A4 4 0 0 1 112 82V88C98 88 86 91 82 100V103H90Q98 103 98 110V113H42V110Q42 103 50 103H56V100'
        'C50 95 40 95 32 92C22 89 15 84 12 78Z"/></svg>')


def svg_pixmap(svg, size):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def app_icon():
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128):
        ic.addPixmap(svg_pixmap(app_svg(), s))
    return ic


TILES = {"activity": ("#22c55e", "#14b8a6"), "warn": ("#fbbf24", "#f97316"), "history": ("#a855f7", "#6366f1"),
         "log": ("#14b8a6", "#0ea5e9"), "settings": ("#64748b", "#475569")}


def tile_colors(key):
    """Dvojice barev přechodu pro barevnou dlaždici."""
    named = {"ok": ("#22c55e", "#0f9f6e"), "warn": ("#fbbf24", "#f97316"), "err": ("#f43f5e", "#dc2626"),
             "muted": ("#64748b", "#475569"), "move": ("#a855f7", "#6366f1")}
    if key == "accent":
        return C["accent"], C["accent2"]
    return TILES.get(key) or named.get(key) or (key, key)


def paint_tile(p, name, r, colors):
    """Barevná dlaždice s bílým znakem (postranní panel, statistiky, řádky)."""
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor(colors[0]))
    g.setColorAt(1, QColor(colors[1]))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    rad = r.width() * 0.275
    p.drawRoundedRect(r, rad, rad)
    m = r.width() * 0.17
    paint_icon(p, name, r.adjusted(m, m, -m, -m), "#ffffff", 2.0)


def tile_icon(name, colors, size=25):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint_tile(p, name, QRectF(0, 0, size * 2, size * 2), colors)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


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
            "del": ("trash", C["muted"], "Smazáno"), "move": ("swap", "#a855f7", "Přesunuto"),
            "conflict": ("warn", C["warn"], "Konflikt"), "error": ("error", C["err"], "Chyba")
            }.get(kind, ("info", C["muted"], kind))


KIND_TILE = {"down": "accent", "up": "ok", "del": "muted", "move": "move", "conflict": "warn", "error": "err"}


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
    """Barevná dlaždice se znakem (statistiky, řádky aktivity)."""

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
        paint_tile(p, self.name, QRectF(self.rect()), tile_colors(self.color))


class PlayButton(QAbstractButton):
    """Velké kulaté tlačítko pozastavit / pokračovat (jako přehrávání v AudioForge)."""

    def __init__(self, size=60, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.glyph = "pause"
        BUS.changed.connect(self.update)

    def set_glyph(self, g, tip):
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        if g != self.glyph:
            self.glyph = g
            self.update()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        a, b = C["accent"], C["accent2"]
        if not self.isEnabled():
            a = b = C["border"]
        elif self.underMouse():
            a, b = lighten(a), lighten(b)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        p.setPen(QPen(QColor(C["text"]), 2) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(r)
        m = self.width() * 0.27
        fg = on_accent() if self.isEnabled() else C["muted"]
        paint_icon(p, self.glyph, QRectF(self.rect()).adjusted(m, m, -m, -m), fg, 2.4)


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
