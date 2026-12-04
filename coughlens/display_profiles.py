"""Display palettes for the native CoughLens dashboard."""

from dataclasses import dataclass
from string import Template
from typing import Mapping

from .monitor_widgets import InstrumentColors


_STYLE = Template("""
QWidget { color: $text; font-family: 'Segoe UI'; font-size: 13px; }
#shell, QMessageBox { background: $window; }
QMenuBar { background: $panel; border-bottom: 1px solid $border; padding: 2px 14px; }
QMenuBar::item { background: transparent; padding: 5px 10px; }
QMenuBar::item:selected, QMenuBar::item:pressed { background: $hover; }
QMenu { background: $panel; border: 1px solid $control_border; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 12px; }
QMenu::item:selected { background: $hover; }
QMenu::item:disabled { color: $disabled_text; }
QMenu::separator { background: $border; height: 1px; margin: 3px 7px; }
QToolTip { background: $panel; color: $text; border: 1px solid $control_border; padding: 4px; }

QFrame#instrument { background: $instrument; border: 1px solid $border; border-radius: 14px; }
QFrame#scope, QFrame#sensor, QFrame#transport, QFrame#readout {
    background: $panel; border: 1px solid $border; border-radius: 9px;
}
QLabel[role='title'] { font-size: 31px; font-weight: 750; }
QLabel[role='muted'] { color: $muted; }
QLabel[role='controlLabel'] { font-weight: 650; }
QLabel[role='plotTitle'] { font-size: 17px; font-weight: 700; }
QLabel[role='eyebrow'] { color: $muted; font-size: 11px; font-weight: 700; }
QLabel[role='metricTitle'] { font-weight: 700; }
QLabel[role='small'], QLabel[role='liveValue'] { color: $muted; font-size: 11px; }
QLabel[role='liveValue'] { font-weight: 750; }
QLabel[role='liveValue'][detected='true'] { color: $danger; }
QLabel[role='badge'] {
    background: $panel; border: 1px solid $border; border-radius: 9px;
    color: $muted; font-size: 12px; font-weight: 700; padding: 5px 11px;
}
QLabel[role='badge'][state='listening'], QLabel[role='badge'][state='replaying'],
QLabel[role='badge'][state='complete'] {
    background: $active_surface; color: $active_text; border-color: $active_border;
}
QLabel[role='badge'][state='error'] { background: $danger_surface; color: $danger; border-color: $danger_border; }
QLabel#sessionStatus { color: $muted; font-size: 12px; }
QLabel#sessionStatus[state='error'] { color: $danger; }

QPushButton, QComboBox {
    background: $panel; border: 1px solid $control_border; border-radius: 6px;
    color: $text; padding: 5px 9px; min-height: 21px;
}
QPushButton { font-weight: 650; }
QPushButton:hover, QComboBox:hover { background: $hover; border-color: $focus; }
QPushButton:focus, QComboBox:focus, QCheckBox:focus { border: 1px solid $focus; }
QPushButton:disabled, QComboBox:disabled { background: $instrument; color: $disabled_text; border-color: $border; }
QPushButton#startButton:enabled, QPushButton#showReportsButton {
    background: $primary; color: $primary_text; border-color: $primary;
}
QPushButton#startButton:hover, QPushButton#showReportsButton:hover { background: $primary_hover; }
QPushButton#startButton:focus, QPushButton#showReportsButton:focus { border-color: $text; }
QPushButton#stopButton:enabled { color: $danger; border-color: $danger_border; background: $danger_surface; }
QPushButton#stopButton:hover { border-color: $danger; }
QPushButton#stopButton:focus { border-color: $danger; }
QComboBox { padding-right: 22px; }
QComboBox QLineEdit { background: transparent; border: none; color: $text; }
QComboBox QLineEdit:disabled { color: $disabled_text; }
QComboBox QAbstractItemView {
    background: $panel; color: $text; selection-background-color: $primary; selection-color: $primary_text;
}
QCheckBox { color: $text; spacing: 5px; border: 1px solid transparent; border-radius: 5px; padding: 3px; }
""")


## @brief Named dashboard appearance with paired Qt controls and instrument palette.
@dataclass(frozen=True)
class DisplayProfile:
    key: str
    title: str
    controls: Mapping[str, str]
    instruments: InstrumentColors
    source_trace: str
    processed_trace: str

    def style_sheet(self) -> str:
        return _STYLE.substitute(self.controls)


CLINICAL_LIGHT = DisplayProfile(
    "clinical-light", "Clinical Light",
    {
        "window": "#eaf0f5", "instrument": "#dfe9f0", "panel": "#ffffff",
        "border": "#b8c9d7", "control_border": "#819aac",
        "text": "#152c42", "muted": "#3d586d", "disabled_text": "#526a7c",
        "hover": "#e7f2f6", "focus": "#00757e",
        "primary": "#075a6d", "primary_hover": "#0a697b", "primary_text": "#ffffff",
        "active_surface": "#e4f5ef", "active_text": "#185444", "active_border": "#7cb4a6",
        "danger_surface": "#fff1f0", "danger": "#902931", "danger_border": "#ca8787",
    },
    InstrumentColors(
        top="#f4f9fc", bottom="#eaf4f8", border="#96b3c6", grid="#b9cedb", minor_grid="#d5e5ee",
        zero="#7a9db2", text="#395b72", lit_digit="#095965", unlit="#d7e6ed",
        normal="#147359", caution="#995d0d", danger="#ae3733",
    ),
    "#006875", "#2259a3",
)

CLINICAL_DARK = DisplayProfile(
    "clinical-dark", "Clinical Dark",
    {
        "window": "#101b2b", "instrument": "#17263a", "panel": "#1c2e44",
        "border": "#3c5369", "control_border": "#607a94",
        "text": "#e8f3fb", "muted": "#b6cbda", "disabled_text": "#a2b4c4",
        "hover": "#304962", "focus": "#7fd3e4",
        "primary": "#8bdded", "primary_hover": "#b2f1fa", "primary_text": "#102637",
        "active_surface": "#173f43", "active_text": "#91e6d2", "active_border": "#509d91",
        "danger_surface": "#472a39", "danger": "#ffc1bf", "danger_border": "#c97f8b",
    },
    InstrumentColors(
        top="#122438", bottom="#0b1b2d", border="#405b75", grid="#2d4963", minor_grid="#20364d",
        zero="#567895", text="#b2c9da", lit_digit="#95e3ed", unlit="#283f55",
        normal="#69d8a9", caution="#ffc375", danger="#ff8c80",
    ),
    "#64dce6", "#9ebdff",
)

DISPLAY_PROFILES = {profile.key: profile for profile in (CLINICAL_LIGHT, CLINICAL_DARK)}
