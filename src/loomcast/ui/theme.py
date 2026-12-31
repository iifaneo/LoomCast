"""Dark frosted-glass theme, shared QSS, and persistent UI settings."""
import math
from pathlib import Path
from ..core.validation import read_json, write_json
from ..workspace import Workspace

_VALID_BG_MODES = frozenset(("transparent", "white", "gray", "checker"))
_VALID_DRAG_FORMATS = frozenset(("svg_layered", "svg_split", "psd", "png"))

UI_SETTINGS_FILE = ".ui_settings.json"

DEFAULT_UI_SETTINGS = {
    "geometry": [160, 120, 620, 760],
    "always_on_top": True,
    "window_opacity": 0.96,
    "background_mode": "gray",
    "drag_format": "svg_layered",
    "hud_visible": False,
    "language": None,
}

DARK_GLASS_QSS = """
QWidget {
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 12px;
    color: #E8ECF4;
}

QFrame#FloatingPanel, QFrame#ExportBar, QFrame#MicroToolbar {
    background-color: rgba(20, 22, 29, 228);
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 10px;
}

QFrame#SectionCard {
    background-color: rgba(255, 255, 255, 10);
    border: 1px solid rgba(255, 255, 255, 16);
    border-radius: 8px;
}

QFrame#PresetCard {
    background-color: rgba(255, 255, 255, 12);
    border: 1px solid rgba(255, 255, 255, 20);
    border-radius: 7px;
}
QFrame#PresetCard:hover {
    background-color: rgba(78, 141, 255, 36);
    border: 1px solid rgba(78, 141, 255, 120);
}

QLabel#SectionTitle {
    color: #9EB2D2;
    font-weight: 600;
    font-size: 11px;
    letter-spacing: 0.4px;
}
QLabel#MutedText {
    color: rgba(210, 218, 232, 165);
    font-size: 11px;
}
QLabel#ToastPill {
    background-color: rgba(18, 20, 27, 232);
    border: 1px solid rgba(78, 141, 255, 120);
    border-radius: 12px;
    color: #F0F4FF;
    padding: 5px 14px;
    font-size: 12px;
}
QLabel#OverlayBanner {
    background-color: rgba(217, 119, 6, 215);
    border: 1px solid rgba(255, 255, 255, 65);
    border-radius: 8px;
    color: #FFFFFF;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton, QToolButton {
    background-color: rgba(255, 255, 255, 18);
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 6px;
    padding: 4px 8px;
    color: #E8ECF4;
}
QFrame#MicroToolbar QPushButton {
    padding: 3px 6px;
    font-size: 11px;
}
QFrame#MicroToolbar QPushButton#LanguageBtn {
    color: #9ECCFF;
    border-color: rgba(127, 183, 255, 100);
    font-weight: 600;
}
QFrame#SectionCard QPushButton {
    padding: 3px 5px;
    font-size: 11px;
}
QFrame#PresetCard QPushButton {
    padding: 2px 4px;
    font-size: 11px;
}
QPushButton:hover, QToolButton:hover {
    background-color: rgba(255, 255, 255, 34);
    border: 1px solid rgba(255, 255, 255, 52);
}
QPushButton:checked, QToolButton:checked {
    background-color: rgba(78, 141, 255, 175);
    border: 1px solid rgba(145, 186, 255, 220);
    color: #FFFFFF;
}
QPushButton:pressed, QToolButton:pressed {
    background-color: rgba(78, 141, 255, 220);
}
QPushButton#PrimaryBtn {
    background-color: rgba(78, 141, 255, 205);
    border: 1px solid rgba(140, 184, 255, 220);
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: rgba(96, 154, 255, 235);
}
QPushButton#DangerBtn:hover {
    background-color: rgba(220, 68, 68, 185);
    border-color: rgba(255, 120, 120, 220);
}
QPushButton#DragHandle {
    background-color: rgba(58, 130, 246, 175);
    border: 1px solid rgba(160, 200, 255, 180);
    border-radius: 6px;
    padding: 3px 9px;
    color: #FFFFFF;
    font-weight: 600;
    font-size: 11px;
}
QPushButton#DragHandle:hover {
    background-color: rgba(78, 148, 255, 225);
}

QComboBox, QLineEdit, QDoubleSpinBox {
    background-color: rgba(12, 14, 19, 210);
    border: 1px solid rgba(255, 255, 255, 32);
    border-radius: 6px;
    padding: 3px 7px;
    color: #F0F4FC;
    selection-background-color: #4E8DFF;
}
QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus {
    border: 1px solid rgba(78, 141, 255, 210);
}
QComboBox::drop-down {
    border: none;
    width: 18px;
}
QComboBox QAbstractItemView {
    background-color: #1A1D24;
    border: 1px solid rgba(255, 255, 255, 36);
    selection-background-color: #4E8DFF;
    color: #E8ECF4;
}

QTabWidget::pane {
    border: none;
    background: transparent;
}
QTabBar::tab {
    background: rgba(255, 255, 255, 12);
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 5px;
    padding: 4px 7px;
    margin-right: 3px;
    font-size: 11px;
    color: #B8C4D8;
}
QTabBar::tab:selected {
    background: rgba(78, 141, 255, 170);
    border-color: rgba(140, 184, 255, 210);
    color: #FFFFFF;
}

QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background: rgba(255, 255, 255, 38);
}
QSlider::sub-page:horizontal {
    height: 4px;
    border-radius: 2px;
    background: #4E8DFF;
}
QSlider::handle:horizontal {
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
    background: #F4F7FF;
    border: 1px solid #4E8DFF;
}
QSlider::handle:horizontal:disabled {
    background: #6B7280;
    border-color: #4B5563;
}

QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    width: 6px;
    background: transparent;
}
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 50);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}

QCheckBox {
    spacing: 5px;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border-radius: 3px;
    border: 1px solid rgba(255, 255, 255, 55);
    background: rgba(12, 14, 19, 180);
}
QCheckBox::indicator:checked {
    background: #4E8DFF;
    border-color: #82B1FF;
}
"""


def _is_finite_number(val) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def load_ui_settings(workspace: Workspace) -> dict:
    path = workspace.root / UI_SETTINGS_FILE
    settings = dict(DEFAULT_UI_SETTINGS)
    settings["geometry"] = list(DEFAULT_UI_SETTINGS["geometry"])
    if path.is_file():
        try:
            saved = read_json(path)
        except Exception:
            return settings
        if not isinstance(saved, dict):
            return settings

        geo = saved.get("geometry")
        if (
            isinstance(geo, (list, tuple))
            and len(geo) == 4
            and all(_is_finite_number(v) for v in geo)
        ):
            gx, gy, gw, gh = (int(round(float(v))) for v in geo)
            settings["geometry"] = [gx, gy, max(300, gw), max(340, gh)]

        op = saved.get("window_opacity")
        if _is_finite_number(op):
            settings["window_opacity"] = float(max(0.2, min(1.0, float(op))))

        for bkey in ("always_on_top", "hud_visible"):
            if type(saved.get(bkey)) is bool:
                settings[bkey] = saved[bkey]

        if saved.get("language") in ("en", "zh"):
            settings["language"] = saved["language"]

        bg = saved.get("background_mode")
        if isinstance(bg, str) and bg in _VALID_BG_MODES:
            settings["background_mode"] = bg

        fmt = saved.get("drag_format")
        if isinstance(fmt, str) and fmt in _VALID_DRAG_FORMATS:
            settings["drag_format"] = fmt
    return settings


def save_ui_settings(workspace: Workspace, settings: dict) -> Path:
    merged = {k: settings.get(k, DEFAULT_UI_SETTINGS[k]) for k in DEFAULT_UI_SETTINGS}
    return write_json(workspace.root / UI_SETTINGS_FILE, merged)
