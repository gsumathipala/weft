"""Look and feel: follows the KDE colour scheme, fonts and icon theme when available."""
from __future__ import annotations

import configparser
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

KIND_COLORS = {
    "source": "#2f9e6e",
    "process": "#3d7fd9",
    "operator": "#8b5fd3",
    "subworkflow": "#d4892c",
    "take": "#5f7894",
    "emit": "#5f7894",
    "publish": "#c84a7c",
    "code": "#68737f",
}

SHAPE_COLORS = {
    "path": "#e7a23b",
    "val": "#5fb3e6",
    "tuple": "#8fd16a",
    "env": "#c792ea",
    "stdout": "#c792ea",
    "eval": "#c792ea",
    "each": "#5fb3e6",
    "any": "#a8b0ba",
}

STATUS_COLORS = {
    "pending": "#8a94a3",
    "submitted": "#c9a227",
    "running": "#e6b422",
    "completed": "#3fb36b",
    "cached": "#3aa6a6",
    "failed": "#e5484d",
}

SEVERITY_COLORS = {"error": "#e5484d", "warning": "#e6a23c", "info": "#5fb3e6"}


def shape_color(shape: str) -> QColor:
    base = (shape or "any").split("(")[0]
    return QColor(SHAPE_COLORS.get(base, SHAPE_COLORS["any"]))


class Theme:
    dark = True
    accent = QColor("#3d8bfd")
    window = QColor("#1c1c21")
    base = QColor("#232329")
    text = QColor("#d3dae3")
    mid = QColor("#3a3a44")
    canvas_bg = QColor("#18181c")
    canvas_grid = QColor("#26262d")
    canvas_grid_major = QColor("#30303a")
    node_bg = QColor("#2a2b33")
    node_border = QColor("#40414d")
    mono = QFont("monospace")
    ui = QFont()

    # syntax colours
    syn = {}


def _kde_globals():
    path = os.path.expanduser("~/.config/kdeglobals")
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read(path)
    except (configparser.Error, OSError):
        return None
    return cp


def _rgb(val, default):
    try:
        parts = [int(x) for x in val.split(",")[:3]]
        return QColor(*parts)
    except (AttributeError, ValueError, TypeError):
        return QColor(default)


def _font(spec: str | None, fallback: QFont) -> QFont:
    if not spec:
        return fallback
    f = QFont()
    if f.fromString(spec):
        return f
    return fallback


def apply_theme(app: QApplication, mode: str = "system"):
    """mode: system | dark | light"""
    app.setStyle(QStyleFactory.create("Fusion"))
    kde = _kde_globals()
    win = QColor("#1c1c21")
    fg = QColor("#d3dae3")
    accent = QColor("#3d8bfd")
    view_bg = None
    if kde is not None and kde.has_section("Colors:Window"):
        win = _rgb(kde.get("Colors:Window", "BackgroundNormal", fallback=None), "#1c1c21")
        fg = _rgb(kde.get("Colors:Window", "ForegroundNormal", fallback=None), "#d3dae3")
        if kde.has_section("Colors:View"):
            view_bg = _rgb(kde.get("Colors:View", "BackgroundNormal", fallback=None), win.name())
        acc = None
        if kde.has_option("General", "AccentColor"):
            acc = kde.get("General", "AccentColor")
        elif kde.has_section("Colors:Selection"):
            acc = kde.get("Colors:Selection", "BackgroundNormal", fallback=None)
        if acc:
            accent = _rgb(acc, "#3d8bfd")
    system_dark = win.lightness() < 128
    sh = app.styleHints()
    try:
        if sh.colorScheme() == Qt.ColorScheme.Dark:
            system_dark = True
        elif sh.colorScheme() == Qt.ColorScheme.Light and kde is None:
            system_dark = False
    except AttributeError:
        pass
    dark = system_dark if mode == "system" else (mode == "dark")
    if mode != "system" or kde is None:
        win = QColor("#1c1c21") if dark else QColor("#eff0f1")
        fg = QColor("#d3dae3") if dark else QColor("#232629")
        view_bg = None
    if dark and win.lightness() > 128:
        win, fg = QColor("#1c1c21"), QColor("#d3dae3")
    if not dark and win.lightness() < 128:
        win, fg = QColor("#eff0f1"), QColor("#232629")
    base = view_bg or (win.lighter(118) if dark else QColor("#fcfcfc"))
    if dark and base.lightness() > 128:
        base = win.lighter(118)
    pal = QPalette()
    pal.setColor(QPalette.Window, win)
    pal.setColor(QPalette.WindowText, fg)
    pal.setColor(QPalette.Base, base)
    pal.setColor(QPalette.AlternateBase, base.lighter(108) if dark else base.darker(104))
    pal.setColor(QPalette.ToolTipBase, base)
    pal.setColor(QPalette.ToolTipText, fg)
    pal.setColor(QPalette.Text, fg)
    pal.setColor(QPalette.Button, win.lighter(112) if dark else win)
    pal.setColor(QPalette.ButtonText, fg)
    pal.setColor(QPalette.BrightText, QColor("#ff5555"))
    pal.setColor(QPalette.Highlight, accent)
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Link, accent.lighter(130) if dark else accent)
    pal.setColor(QPalette.PlaceholderText, QColor(fg.red(), fg.green(), fg.blue(), 120))
    mid = win.lighter(150) if dark else win.darker(130)
    pal.setColor(QPalette.Mid, mid)
    pal.setColor(QPalette.Dark, win.darker(150))
    pal.setColor(QPalette.Light, win.lighter(160))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(fg.red(), fg.green(), fg.blue(), 110))
    app.setPalette(pal)

    T = Theme
    T.dark = dark
    T.accent = accent
    T.window = win
    T.base = base
    T.text = fg
    T.mid = mid
    T.canvas_bg = win.darker(118) if dark else QColor("#f4f5f7")
    T.canvas_grid = T.canvas_bg.lighter(125) if dark else T.canvas_bg.darker(106)
    T.canvas_grid_major = T.canvas_bg.lighter(150) if dark else T.canvas_bg.darker(114)
    T.node_bg = base.lighter(112) if dark else QColor("#ffffff")
    T.node_border = mid
    # fonts
    ui = app.font()
    mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    if kde is not None:
        ui = _font(kde.get("General", "font", fallback=None), ui)
        mono = _font(kde.get("General", "fixed", fallback=None), mono)
        app.setFont(ui)
    mono.setStyleHint(QFont.Monospace)
    T.ui = ui
    T.mono = mono
    # icons
    paths = QIcon.themeSearchPaths() + [os.path.expanduser("~/.local/share/icons"), "/usr/share/icons"]
    QIcon.setThemeSearchPaths(list(dict.fromkeys(paths)))
    icon_theme = None
    if kde is not None and kde.has_option("Icons", "Theme"):
        icon_theme = kde.get("Icons", "Theme")
    if not icon_theme:
        icon_theme = "breeze-dark" if dark else "breeze"
    if any(os.path.isdir(os.path.join(p, icon_theme)) for p in QIcon.themeSearchPaths()):
        QIcon.setThemeName(icon_theme)
    elif any(os.path.isdir(os.path.join(p, "breeze")) for p in QIcon.themeSearchPaths()):
        QIcon.setThemeName("breeze-dark" if dark else "breeze")
    T.syn = syntax_colors(dark)
    app.setStyleSheet(stylesheet())


def syntax_colors(dark: bool) -> dict:
    if dark:
        return {"keyword": "#c792ea", "nfkw": "#82aaff", "string": "#c3e88d", "comment": "#6b7686",
                "number": "#f78c6c", "interp": "#ffcb6b", "bashvar": "#89ddff", "builtin": "#ff9cac",
                "qualifier": "#ffcb6b", "label": "#f07178", "op": "#89ddff", "key": "#82aaff",
                "current_line": "#2a2c34", "gutter_bg": "#1f2026", "gutter_fg": "#5c6370"}
    return {"keyword": "#8e24aa", "nfkw": "#1565c0", "string": "#2e7d32", "comment": "#8a8f98",
            "number": "#d84315", "interp": "#b26a00", "bashvar": "#00838f", "builtin": "#c2185b",
            "qualifier": "#b26a00", "label": "#c62828", "op": "#00838f", "key": "#1565c0",
            "current_line": "#f1f4f8", "gutter_bg": "#f3f4f6", "gutter_fg": "#9aa0a6"}


def stylesheet() -> str:
    T = Theme
    acc = T.accent.name()
    border = T.mid.name()
    return f"""
    QToolBar {{ border: none; spacing: 2px; padding: 2px; }}
    QDockWidget::title {{ padding: 4px 6px; }}
    QTabBar::tab {{ padding: 5px 12px; }}
    QTabBar::tab:selected {{ border-bottom: 2px solid {acc}; }}
    QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {{ border: 1px solid {border}; border-radius: 4px; padding: 2px 4px; }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {acc}; }}
    QGroupBox {{ border: 1px solid {border}; border-radius: 6px; margin-top: 10px; padding-top: 6px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; font-weight: bold; }}
    QPushButton {{ padding: 4px 12px; border: 1px solid {border}; border-radius: 4px; }}
    QPushButton:hover {{ border: 1px solid {acc}; }}
    QPushButton#primary {{ background: {acc}; color: white; border: 1px solid {acc}; font-weight: bold; }}
    QPushButton#danger {{ color: #e5484d; }}
    QHeaderView::section {{ padding: 3px 6px; border: none; border-right: 1px solid {border}; border-bottom: 1px solid {border}; }}
    QTreeWidget, QTableWidget, QListWidget {{ border: none; }}
    QLabel#hint {{ color: palette(placeholder-text); }}
    QLabel#title {{ font-size: 14pt; font-weight: bold; }}
    QStatusBar QLabel {{ padding: 0 6px; }}
    """


def icon(name: str, *fallbacks) -> QIcon:
    for n in (name,) + fallbacks:
        ic = QIcon.fromTheme(n)
        if not ic.isNull():
            return ic
    return QIcon()
