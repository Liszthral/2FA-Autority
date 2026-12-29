"""Dark and light palettes and QSS."""

from __future__ import annotations

from pathlib import Path
from string import Template

_ASSETS = (Path(__file__).resolve().parent / "assets").as_posix()

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#141519",
        "surface": "#1C1E24",
        "surface_hover": "#242730",
        "surface_active": "#2C303B",
        "border": "#2A2D38",
        "border_hover": "#3A3F4E",
        "text": "#EEF0F5",
        "text_muted": "#8A8F9E",
        "accent": "#4C8DFF",
        "accent_hover": "#619BFF",
        "accent_dim": "#3A6CD0",
        "accent_soft": "#22304A",
        "warn": "#F0A030",
        "danger": "#E5544B",
        "ok": "#3ECF8E",
        "on_accent": "#FFFFFF",
        "preview_bg": "#0E1014",
        "ring_track": "#2E3240",
    },
    "light": {
        "bg": "#F4F5F7",
        "surface": "#FFFFFF",
        "surface_hover": "#EEF1F5",
        "surface_active": "#E3E8F0",
        "border": "#DCE0E8",
        "border_hover": "#C3CAD8",
        "text": "#1B1E26",
        "text_muted": "#6B7280",
        "accent": "#2F6FED",
        "accent_hover": "#1F5FDD",
        "accent_dim": "#1B4FB8",
        "accent_soft": "#E4EDFF",
        "warn": "#C77A00",
        "danger": "#D14343",
        "ok": "#1E9E6A",
        "on_accent": "#FFFFFF",
        "preview_bg": "#ECEEF2",
        "ring_track": "#E1E5EC",
    },
}

AVATAR_COLORS = [
    "#4C8DFF", "#7C5CFF", "#E5544B", "#E0902B",
    "#2FA97A", "#12A5A5", "#D95C97", "#7E9433",
]

CODE_FONT = "Consolas, 'Cascadia Mono', 'DejaVu Sans Mono', monospace"

_QSS_TEMPLATE = Template("""
QWidget {
    background: $bg;
    color: $text;
    font-family: 'Microsoft YaHei UI', 'Segoe UI', sans-serif;
    font-size: 13px;
}

QLineEdit {
    background: $surface;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 8px 11px;
    color: $text;
    selection-background-color: $accent;
}
QLineEdit:focus { border-color: $accent; }
QLineEdit::placeholder { color: $text_muted; }

QPushButton {
    background: $surface;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 7px 14px;
    color: $text;
}
QPushButton:hover { background: $surface_hover; }
QPushButton:pressed { background: $surface_active; }

QPushButton#primary {
    background: $accent;
    border: none;
    color: $on_accent;
    font-weight: 600;
}
QPushButton#primary:hover { background: $accent_hover; }
QPushButton#primary:pressed { background: $accent_dim; }
QPushButton#primary:disabled { background: $surface_hover; color: $text_muted; }

QPushButton#add {
    background: $accent;
    border: none;
    border-radius: 17px;
    color: $on_accent;
    font-size: 20px;
    font-weight: 500;
    padding: 0 0 2px 0;
}
QPushButton#add:hover { background: $accent_hover; }
QPushButton#add:pressed { background: $accent_dim; }

QPushButton#icon {
    background: transparent;
    border: none;
    border-radius: 17px;
    color: $text_muted;
    font-size: 16px;
    padding: 0;
}
QPushButton#icon:hover { background: $surface_hover; color: $text; }

QPushButton#flat {
    background: transparent;
    border: none;
    color: $text_muted;
    padding: 5px 10px;
    font-size: 12px;
}
QPushButton#flat:hover { color: $text; background: $surface_hover; border-radius: 7px; }

QPushButton#copy {
    background: transparent;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 4px 9px;
    color: $text_muted;
    font-size: 11px;
    font-weight: 500;
}
QPushButton#copy:hover { border-color: $accent; color: $accent; background: transparent; }
QPushButton#copy:pressed { background: $accent_soft; }

QPushButton#keys {
    background: transparent;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 4px 9px;
    color: $text_muted;
    font-size: 11px;
    font-weight: 500;
}
QPushButton#keys:hover { border-color: $accent; color: $accent; background: transparent; }
QPushButton#keys[hasCodes="true"] { border-color: $accent; color: $accent; background: $accent_soft; }

QFrame#card {
    background: $surface;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#card:hover { border-color: $border_hover; }

QLabel#cardName { background: transparent; font-size: 14px; font-weight: 600; color: $text; }
QLabel#cardAccount { background: transparent; font-size: 12px; color: $text_muted; }
QLabel#cardCode { background: transparent; }

QSpinBox, QComboBox {
    background: $surface;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 5px 9px;
    min-height: 18px;
    color: $text;
    selection-background-color: $accent;
}
QSpinBox:focus, QComboBox:focus { border-color: $accent; }
QSpinBox::up-button, QSpinBox::down-button { width: 16px; background: transparent; border: none; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: $surface_hover; }
QSpinBox::up-arrow { image: url(${assets}/chevron-up.svg); width: 10px; height: 6px; }
QSpinBox::down-arrow { image: url(${assets}/chevron-down.svg); width: 10px; height: 6px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox::down-arrow { image: url(${assets}/chevron-down.svg); width: 10px; height: 6px; margin-right: 8px; }
QComboBox QAbstractItemView {
    background: $surface;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 4px;
    outline: none;
    color: $text;
    selection-background-color: $surface_hover;
    selection-color: $text;
}

QTabWidget::pane { border: none; }
QTabBar::tab {
    background: transparent;
    color: $text_muted;
    padding: 7px 16px;
    border-radius: 8px;
    margin-right: 4px;
}
QTabBar::tab:selected { background: $surface_hover; color: $text; font-weight: 600; }
QTabBar::tab:hover { color: $text; }

QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 0; }
QScrollBar::handle:vertical { background: $border_hover; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $text_muted; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QMenu {
    background: $surface;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item { padding: 7px 22px 7px 14px; border-radius: 6px; color: $text; }
QMenu::item:selected { background: $surface_hover; }
QMenu::separator { height: 1px; background: $border; margin: 4px 6px; }

QToolTip {
    background: $surface_active;
    color: $text;
    border: 1px solid $border;
    padding: 4px 8px;
}

QLabel#title { font-size: 20px; font-weight: 700; background: transparent; }
QLabel#hint { color: $text_muted; font-size: 12px; background: transparent; }
QLabel#fieldLabel { color: $text_muted; font-size: 12px; background: transparent; }
QLabel#toast {
    background: $surface_active;
    border: 1px solid $border;
    border-radius: 16px;
    padding: 8px 20px;
    color: $text;
    font-size: 13px;
}
QToolButton#keyEdit {
    background: $surface;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 7px 10px;
    color: $text;
}
QToolButton#keyEdit:focus { border-color: $accent; }
""")

_current = "dark"
QSS = ""
for _k in PALETTES["dark"]:
    globals()[_k.upper()] = PALETTES["dark"][_k]
ASSETS = _ASSETS


def _apply(mode: str) -> None:
    global QSS, _current
    _current = mode
    palette = PALETTES[mode]
    for key, value in palette.items():
        globals()[key.upper()] = value
    QSS = _QSS_TEMPLATE.substitute(assets=_ASSETS, **palette)


def set_mode(mode: str) -> str:
    mode = "light" if mode == "light" else "dark"
    if mode != _current or not QSS:
        _apply(mode)
    return mode


def current_mode() -> str:
    return _current


def avatar_color(key: str) -> str:
    total = sum(ord(ch) for ch in (key or "?"))
    return AVATAR_COLORS[total % len(AVATAR_COLORS)]


set_mode("dark")
