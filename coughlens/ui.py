"""Native monitor widgets with no dependency on capture or model code."""

from collections import deque
from pathlib import Path

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)


MUTED = "#97adbb"
TEAL = "#60e5bf"
BLUE = "#8cb8fe"
GRID = "#1c3440"
HORIZON = 8.0

STYLE = """
QWidget { color: #ebf5f7; font-family: 'Segoe UI'; font-size: 13px; }
#shell { background: #0a121a; }
QMenuBar {
    background: #111e29; border-bottom: 1px solid #253847; padding: 2px 8px;
}
QMenuBar::item { background: transparent; padding: 5px 11px; }
QMenuBar::item:selected, QMenuBar::item:pressed { background: #223b4a; }
QMenu { background: #111e29; border: 1px solid #365162; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 12px; }
QMenu::item:selected { background: #223b4a; }
QMenu::item:disabled { color: #8497a5; }
QMenu::separator { background: #253847; height: 1px; margin: 3px 7px; }
QMessageBox { background: #111e29; }
QScrollArea#controlsScroll, #controlsSidebar { background: #0a121a; }
QScrollArea#controlsScroll QScrollBar:vertical { background: #0a121a; width: 9px; }
QScrollArea#controlsScroll QScrollBar::handle:vertical {
    background: #365162; border-radius: 4px; min-height: 30px;
}
QScrollArea#controlsScroll QScrollBar::handle:vertical:hover { background: #5e8391; }
QScrollArea#controlsScroll QScrollBar::add-page:vertical,
QScrollArea#controlsScroll QScrollBar::sub-page:vertical { background: #0a121a; }
QScrollArea#controlsScroll QScrollBar::add-line:vertical,
QScrollArea#controlsScroll QScrollBar::sub-line:vertical { height: 0; }
QFrame#panel { background: #111e29; border: 1px solid #253847; border-radius: 13px; }
QLabel[role='muted'] { color: #97adbb; }
QLabel[role='eyebrow'] { color: #a4b8c5; font-size: 11px; font-weight: 700; }
QLabel[role='title'] { font-size: 28px; font-weight: 700; }
QLabel[role='section'] { font-size: 16px; font-weight: 700; }
QLabel[role='plotTitle'] { font-size: 17px; font-weight: 700; }
QLabel[role='score'] { color: #60e5bf; font-size: 45px; font-weight: 700; }
QLabel[role='count'] { font-size: 18px; font-weight: 700; }
QLabel[role='scoreState'] { color: #b8cbd2; }
QLabel[role='scoreState'][detected='true'] { color: #ffcc7c; font-weight: 700; }
QLabel[role='hint'] { color: #97adbb; font-size: 12px; }
QLabel[role='plotHint'] { color: #97adbb; font-family: 'Consolas'; font-size: 11px; }
QLabel[role='badge'] {
    background: #192b38; border: 1px solid #345262; border-radius: 8px;
    color: #b9ced6; font-size: 11px; font-weight: 700; padding: 5px 11px;
}
QLabel[role='badge'][state='listening'] { color: #60e5bf; border-color: #356b60; }
QLabel[role='badge'][state='replaying'] { color: #8cb8fe; border-color: #405980; }
QLabel[role='badge'][state='error'] { color: #ffb2ab; border-color: #815050; }
QLabel[role='badge'][state='complete'] { color: #8cb8fe; border-color: #405980; }
QLabel#sessionStatus { color: #c2d2da; font-size: 12px; }
QLabel#sessionStatus[state='error'] { color: #ffb2ab; }
QPushButton, QComboBox {
    background: #192c3a; border: 1px solid #365162; border-radius: 7px;
    padding: 6px 9px; min-height: 20px;
}
QPushButton { font-weight: 600; }
QPushButton:hover, QComboBox:hover { background: #223b4a; border-color: #5e8391; }
QPushButton:focus, QComboBox:focus { border-color: #8cb8fe; }
QPushButton:disabled, QComboBox:disabled { background: #15232e; color: #8497a5; border-color: #293c48; }
QPushButton#startButton:enabled { background: #60e5bf; color: #09261e; border-color: #60e5bf; }
QPushButton#startButton:hover { background: #94f8da; }
QPushButton#startButton:focus { border: 1px solid #e0fff5; }
QPushButton#refreshButton { font-size: 12px; min-height: 16px; padding: 2px 7px; }
QComboBox { padding-right: 21px; }
QComboBox QAbstractItemView { background: #1a2d3b; selection-background-color: #2b5661; }
QCheckBox { color: #c9d9e0; spacing: 7px; }
QProgressBar { background: #1e3543; border: 0; border-radius: 3px; }
QProgressBar::chunk { background: #60e5bf; border-radius: 3px; }
"""


def _label(text, role):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("role", role)
    return label


def _property(widget, key, value):
    if widget.property(key) == value:
        return
    widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _panel(parent):
    frame = QFrame(parent)
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(15, 13, 15, 13)
    layout.setSpacing(8)
    return frame, layout


def _menu_action(menu, label, callback, *, shortcut=None, name=""):
    action = menu.addAction(label)
    action.triggered.connect(callback)
    if shortcut is not None:
        action.setShortcut(QKeySequence(shortcut))
    if name:
        action.setObjectName(name)
    return action


class _PulseMark(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(47, 47)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor("#17332f"))
        painter.setPen(QPen(QColor("#2e574e"), 1))
        painter.drawRoundedRect(QRectF(0.5, 0.5, 46, 46), 11, 11)
        path = QPainterPath(QPointF(7, 25))
        for x, y in ((15, 25), (19, 18), (24, 33), (28, 15), (32, 25), (39, 25)):
            path.lineTo(x, y)
        pen = QPen(QColor(TEAL), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPath(path)


class _MonitorPlot(QWidget):
    """A bounded rolling series with an absolute session-time cursor."""

    def __init__(self, score=False):
        super().__init__()
        self._score = score
        self._points = deque(maxlen=3600)
        self._time = 0.0
        self._threshold = 0.5
        self.setMinimumHeight(123 if score else 166)
        self.setAccessibleName("Cough score over time" if score else "Audio waveform over time")

    def clear(self):
        self._points.clear()
        self._time = 0.0
        self.update()

    def set_threshold(self, threshold):
        self._threshold = threshold
        self.update()

    def add(self, points, time):
        self._points.extend(points)
        self._time = max(self._time, time)
        oldest = self._time - HORIZON - 0.5
        while self._points and self._points[0][0] < oldest:
            self._points.popleft()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0b1821"))
        painter.drawRoundedRect(QRectF(self.rect()), 9, 9)

        area = QRectF(40, 12, self.width() - 53, self.height() - 37)
        painter.setFont(QFont("Consolas", 9))
        self._draw_grid(painter, area)
        if self._points:
            self._draw_trace(painter, area)
        else:
            prompt = "Waiting for the first model score" if self._score else "Waiting for audio"
            prompt_width = painter.fontMetrics().horizontalAdvance(prompt) + 20
            box = QRectF(area.center().x() - prompt_width / 2, area.center().y() - 11, prompt_width, 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#0e202b"))
            painter.drawRoundedRect(box, 5, 5)
            painter.setPen(QColor(MUTED))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, prompt)

    def _draw_grid(self, painter, area):
        for i in range(33):
            x = area.left() + area.width() * i / 32
            color = GRID if i % 4 == 0 else "#122630"
            painter.setPen(QPen(QColor(color), 1))
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
        for i in range(9):
            y = area.top() + area.height() * i / 8
            color = "#345360" if i == 4 else GRID if i % 2 == 0 else "#122630"
            painter.setPen(QPen(QColor(color), 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))

        painter.setPen(QColor(MUTED))
        ticks = ("100", "50", "0") if self._score else ("+1", "0", "−1")
        for i, tick in enumerate(ticks):
            y = area.top() + area.height() * i / 2
            painter.drawText(QRectF(0, y - 8, 33, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tick)
        for i, tick in enumerate(("−8 s", "−6 s", "−4 s", "−2 s", "latest")):
            x = area.left() + area.width() * i / 4
            left = x if i == 0 else x - 44 if i == 4 else x - 22
            alignment = Qt.AlignmentFlag.AlignLeft if i == 0 else Qt.AlignmentFlag.AlignRight if i == 4 else Qt.AlignmentFlag.AlignHCenter
            painter.drawText(QRectF(left, area.bottom() + 3, 44, 18), alignment | Qt.AlignmentFlag.AlignVCenter, tick)

        if self._score:
            y = area.bottom() - self._threshold * area.height()
            painter.setPen(QPen(QColor("#ac8050"), 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))

    def _draw_trace(self, painter, area):
        left_time = self._time - HORIZON
        x_scale = area.width() / HORIZON
        baseline = area.bottom() if self._score else area.center().y()
        y_scale = area.height() if self._score else area.height() / 2
        color = BLUE if self._score else TEAL
        path = QPainterPath()
        spread = QPainterPath()
        painter.save()
        painter.setClipRect(area)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for time, low, high in self._points:
            x = area.left() + (time - left_time) * x_scale
            y = baseline - (low + high) * y_scale / 2
            if path.elementCount() == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
            if not self._score:
                spread.moveTo(x, baseline - low * y_scale)
                spread.lineTo(x, baseline - high * y_scale)

        painter.setPen(QPen(QColor("#308371"), 0.85))
        painter.drawPath(spread)
        painter.setPen(QPen(QColor(color), 1.55 if self._score else 1.25))
        painter.drawPath(path)
        if self._score:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(path.currentPosition(), 3.1, 3.1)
        painter.restore()


## @brief Native dashboard that receives data through public methods on the GUI thread.
class Dashboard(QMainWindow):
    ## @brief Start request with the selected audio device index.
    start_requested = Signal(object)
    stop_requested = Signal()
    refresh_requested = Signal()
    file_requested = Signal(str)
    sample_requested = Signal()
    ## @brief Request a local PDF of the current session snapshot.
    export_report_requested = Signal()
    ## @brief Request a text summary for the clipboard.
    copy_summary_requested = Signal()
    closing = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False
        self._sample_available = False
        self._audio_time = 0.0
        self._peak = 0.0
        self.setWindowTitle("CoughLens | Infant cough audio monitor")
        self.setMinimumSize(840, 620)
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        self.resize(min(1260, available.width() - 32) if available else 1260,
                    min(780, available.height() - 64) if available else 780)

        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(22, 17, 22, 15)
        outer.setSpacing(13)
        self._add_header(outer)

        columns = QHBoxLayout()
        columns.setSpacing(13)
        outer.addLayout(columns, 1)
        self._add_plots(columns)
        self._add_sidebar(columns)

        self._status = _label("", "muted")
        self._status.setObjectName("sessionStatus")
        self._status.setWordWrap(True)
        outer.addWidget(self._status)
        self._add_menus()
        self.setStyleSheet(STYLE)
        self.set_devices([])
        self.set_model("the model", 0.5)
        self.set_status("Choose a microphone or open an audio file.")

    def _add_menus(self):
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")
        self._open_action = _menu_action(file_menu, "&Open Audio…", self._file.click,
                                         shortcut=QKeySequence.StandardKey.Open, name="openAudioAction")
        self._sample_action = _menu_action(file_menu, "&Try Sample", self._sample.click, name="trySampleAction")
        file_menu.addSeparator()
        export = file_menu.addMenu("&Export")
        self._export_action = _menu_action(export, "Session Report as &PDF…", self.export_report_requested.emit,
                                           shortcut="Ctrl+Shift+E", name="exportSessionReportAction")
        file_menu.addSeparator()
        _menu_action(file_menu, "E&xit", self.close, shortcut=QKeySequence.StandardKey.Quit)

        edit = menu_bar.addMenu("&Edit")
        self._copy_action = _menu_action(edit, "&Copy Session Summary", self.copy_summary_requested.emit,
                                         name="copySessionSummaryAction")

        view = menu_bar.addMenu("&View")
        self._refresh_action = _menu_action(view, "&Refresh Audio Inputs", self._refresh.click,
                                            name="refreshInputsAction")
        self._full_screen = _menu_action(view, "&Full Screen", self._toggle_full_screen, shortcut="F11")
        self._full_screen.setCheckable(True)

        help_menu = menu_bar.addMenu("&Help")
        _menu_action(help_menu, "&Analysis Procedure", self._show_analysis_help)
        _menu_action(help_menu, "A&bout CoughLens", self._show_about)
        support = menu_bar.addMenu("&Support")
        _menu_action(support, "&Microphone Help", self._show_microphone_help)
        self.set_report_available(False)

    def _toggle_full_screen(self):
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_full_screen"):
            self._full_screen.setChecked(self.isFullScreen())

    def _show_analysis_help(self):
        self._message(
            "Analysis Procedure",
            f"{self._model_line.text()}\n\n"
            "The percentage is the model’s acoustic cough score for each audio window. "
            "The event line marks the threshold for grouping detections. "
            "Crying and other sounds can also trigger detections.",
        )

    def _show_about(self):
        self._message(
            "About CoughLens",
            "CoughLens displays cough-like sound activity from a microphone or audio file. "
            "Analysis runs locally. The score has no clinical interpretation.",
        )

    def _show_microphone_help(self):
        self._message(
            "Microphone Help",
            "On Windows, open Settings → Privacy & security → Microphone and allow desktop apps to access it. "
            "In Settings → System → Sound, check that your device appears under Input.\n\n"
            "In CoughLens, select View → Refresh Audio Inputs, choose your microphone, and select Start mic.",
        )

    def _message(self, title: str, message: str, icon=QMessageBox.Icon.Information):
        box = QMessageBox(icon, title, message, QMessageBox.StandardButton.Ok, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.exec()

    def _add_header(self, outer):
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(_PulseMark())
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(_label("CoughLens", "title"))
        brand.addWidget(_label("Infant cough audio monitor", "muted"))
        header.addLayout(brand)
        header.addStretch()
        self._badge = _label("READY", "badge")
        header.addWidget(self._badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(header)

    def _add_plots(self, columns):
        plots = QVBoxLayout()
        plots.setSpacing(12)
        columns.addLayout(plots, 1)

        waveform_panel, waveform = _panel(self)
        wave_header = QHBoxLayout()
        wave_header.addWidget(_label("Audio waveform", "plotTitle"))
        wave_header.addStretch()
        wave_header.addWidget(_label("NORMALIZED LEVEL", "plotHint"))
        waveform.addLayout(wave_header)
        self._waveform = _MonitorPlot()
        waveform.addWidget(self._waveform, 1)
        plots.addWidget(waveform_panel, 3)

        score_panel, score = _panel(self)
        score_header = QHBoxLayout()
        score_header.addWidget(_label("Cough score trend", "plotTitle"))
        score_header.addStretch()
        self._threshold_label = _label("", "plotHint")
        score_header.addWidget(self._threshold_label)
        score.addLayout(score_header)
        self._trend = _MonitorPlot(score=True)
        score.addWidget(self._trend, 1)
        plots.addWidget(score_panel, 2)

    def _add_sidebar(self, columns):
        sidebar = QWidget()
        sidebar.setObjectName("controlsSidebar")
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(10)
        self._add_summary(side)
        self._add_controls(side)
        self._add_method(side)
        side.addStretch()
        scroll = QScrollArea()
        scroll.setObjectName("controlsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(292)
        scroll.setWidget(sidebar)
        columns.addWidget(scroll)

    def _add_summary(self, side):
        panel, summary = _panel(self)
        summary.setSpacing(4)
        summary.addWidget(_label("CURRENT COUGH SCORE", "eyebrow"))
        self._score = _label("—", "score")
        self._score.setObjectName("scoreValue")
        summary.addWidget(self._score)
        self._score_state = _label("Awaiting audio", "scoreState")
        summary.addWidget(self._score_state)
        self._meter = QProgressBar()
        self._meter.setRange(0, 1000)
        self._meter.setValue(0)
        self._meter.setTextVisible(False)
        self._meter.setFixedHeight(6)
        self._meter.setAccessibleName("Current cough score")
        summary.addSpacing(4)
        summary.addWidget(self._meter)
        summary.addSpacing(6)

        self._event_count = _label("0", "count")
        self._event_count.setObjectName("eventValue")
        self._peak_score = _label("—", "count")
        self._peak_score.setObjectName("peakValue")
        metrics = QHBoxLayout()
        for title, value in (("SESSION EVENTS", self._event_count), ("PEAK SCORE", self._peak_score)):
            metric = QVBoxLayout()
            metric.setSpacing(0)
            metric.addWidget(_label(title, "eyebrow"))
            metric.addWidget(value)
            metrics.addLayout(metric, 1)
        summary.addLayout(metrics)
        side.addWidget(panel)

    def _add_controls(self, side):
        panel, controls = _panel(self)
        header = QHBoxLayout()
        header.addWidget(_label("Audio input", "section"))
        header.addStretch()
        self._refresh = QPushButton("Refresh")
        self._refresh.setObjectName("refreshButton")
        self._refresh.setToolTip("Refresh the list of microphone inputs")
        self._refresh.clicked.connect(self.refresh_requested.emit)
        header.addWidget(self._refresh)
        controls.addLayout(header)

        self._devices = QComboBox()
        self._devices.setObjectName("deviceSelector")
        self._devices.setAccessibleName("Microphone input device")
        self._devices.setMinimumContentsLength(14)
        self._devices.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._devices.currentIndexChanged.connect(self._sync_controls)
        controls.addWidget(self._devices)

        live_row = QHBoxLayout()
        self._start = QPushButton("Start mic")
        self._start.setObjectName("startButton")
        self._start.clicked.connect(lambda: self.start_requested.emit(self._devices.currentData()))
        self._stop = QPushButton("Stop")
        self._stop.setObjectName("stopButton")
        self._stop.clicked.connect(self.stop_requested.emit)
        live_row.addWidget(self._start, 1)
        live_row.addWidget(self._stop, 1)
        controls.addLayout(live_row)

        file_row = QHBoxLayout()
        self._file = QPushButton("Open audio…")
        self._file.setObjectName("openAudioButton")
        self._file.clicked.connect(self._choose_file)
        self._sample = QPushButton("Try sample")
        self._sample.clicked.connect(self.sample_requested.emit)
        file_row.addWidget(self._file, 1)
        file_row.addWidget(self._sample, 1)
        controls.addLayout(file_row)

        self._beep = QCheckBox("Beep on cough detection")
        self._beep.setChecked(True)
        controls.addWidget(self._beep)
        side.addWidget(panel)

    def _add_method(self, side):
        panel, method = _panel(self)
        method.setSpacing(5)
        method.addWidget(_label("Analysis procedure", "section"))
        self._model_line = _label("", "hint")
        self._model_line.setWordWrap(True)
        method.addWidget(self._model_line)
        scope = _label("Sound detection only. No severity or diagnosis.", "hint")
        scope.setWordWrap(True)
        method.addWidget(scope)
        side.addWidget(panel)

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open an audio file", "",
            "Audio files (*.wav *.flac *.ogg *.mp3 *.aiff *.aif);;All files (*)",
        )
        if path:
            self.file_requested.emit(path)

    def _sync_controls(self):
        idle = not self._active
        has_device = self._devices.currentData() is not None
        self._devices.setToolTip(self._devices.currentText())
        self._devices.setEnabled(idle and has_device)
        self._start.setEnabled(idle and has_device)
        self._stop.setEnabled(self._active and self._badge.property("state") != "stopping")
        self._refresh.setEnabled(idle)
        self._file.setEnabled(idle)
        self._sample.setEnabled(idle and self._sample_available)
        self._refresh_action.setEnabled(self._refresh.isEnabled())
        self._open_action.setEnabled(self._file.isEnabled())
        self._sample_action.setEnabled(self._sample.isEnabled())

    ## @brief Replace the available microphone choices and preserve a selected device when possible.
    # @param devices An iterable of objects exposing index and label, or (index, label) pairs.
    # @param default_index Preferred native index when the existing selection is unavailable.
    def set_devices(self, devices, default_index=None):
        previous = self._devices.currentData()
        self._devices.blockSignals(True)
        self._devices.clear()
        for device in devices:
            index, label = device if isinstance(device, (tuple, list)) else (device.index, device.label)
            self._devices.addItem(label, index)
            self._devices.setItemData(self._devices.count() - 1, label, Qt.ItemDataRole.ToolTipRole)
        if self._devices.count() == 0:
            self._devices.addItem("No microphones found", None)
        else:
            if (selected := self._devices.findData(previous)) < 0:
                selected = self._devices.findData(default_index)
            self._devices.setCurrentIndex(max(0, selected))
        self._devices.blockSignals(False)
        self._sync_controls()

    ## @brief Enable the sample replay control when its audio file is available.
    def set_sample_available(self, available: bool):
        self._sample_available = available
        self._sample.setToolTip("Run the published example" if available else "The example file is unavailable")
        self._sync_controls()

    ## @brief Set availability for the PDF export and clipboard summary commands.
    def set_report_available(self, available: bool):
        self._export_action.setEnabled(available)
        self._copy_action.setEnabled(available)

    ## @brief Prompt for a confirmed local PDF filename, or return None on cancellation.
    # @param suggested Suggested filename or absolute path for the report.
    def choose_report_path(self, suggested: str) -> str | None:
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        dialog = QFileDialog(self, "Save Session Report as PDF", documents, "PDF files (*.pdf)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix("pdf")
        dialog.selectFile(suggested)
        try:
            while dialog.exec() == QDialog.DialogCode.Accepted:
                path = Path(dialog.selectedFiles()[0])
                if path.suffix.lower() == ".pdf":
                    return str(path)
                # Let the dialog confirm the corrected target, including any overwrite.
                dialog.setWindowTitle("Confirm PDF File Name")
                dialog.selectFile(str(path.with_suffix(".pdf")))
            return None
        finally:
            dialog.deleteLater()

    ## @brief Confirm the saved PDF location without changing the monitor's session status.
    def show_report_saved(self, path: str | Path):
        self._message("Session Report Saved", f"Saved the PDF report at\n{path}")

    ## @brief Display an export failure without changing the monitor's session status.
    def show_report_error(self, message: str):
        self._message("Could Not Save Session Report", message, QMessageBox.Icon.Warning)

    ## @brief Display the model name, fractional event threshold, and inference sample rate.
    def set_model(self, name: str, threshold: float, sample_rate: int = 16000):
        self._threshold_label.setText(f"EVENT LINE  {threshold:.1%}".replace(".0%", "%"))
        self._trend.set_threshold(threshold)
        rate = f"{sample_rate / 1000:g} kHz"
        self._model_line.setText(f"Capture audio → resample to mono {rate} → score with {name} → count events.")

    ## @brief Reset plots and event counters before opening a new source.
    def begin_session(self, source: str):
        self.set_report_available(False)
        self._audio_time = 0.0
        self._peak = 0.0
        self._trend.clear()
        self._waveform.clear()
        self._score.setText("—")
        self._score_state.setText("Awaiting audio")
        _property(self._score_state, "detected", False)
        self._meter.setValue(0)
        self._event_count.setText("0")
        self._peak_score.setText("—")
        self.set_status(f"Opening {source}…", "starting")

    ## @brief Update the session message, status badge, and availability of audio controls.
    # @param state Ready, starting, listening, replaying, stopping, error, or complete.
    def set_status(self, message: str, state: str = "ready"):
        self._active = state in {"starting", "listening", "replaying", "stopping"}
        self._badge.setText(state.upper())
        _property(self._badge, "state", state)
        self._status.setText(message)
        _property(self._status, "state", state)
        self._sync_controls()

    ## @brief Plot a mono, normalized waveform block at its original sampling rate.
    # @param samples A contiguous block of mono float audio.
    # @param sample_rate Original sampling rate in Hz.
    def append_waveform(self, samples: np.ndarray, sample_rate: int):
        if len(samples) == 0:
            return
        step = max(1, round(sample_rate / 320))
        offsets = np.arange(0, len(samples), step)
        low = np.clip(np.minimum.reduceat(samples, offsets), -1.0, 1.0)
        high = np.clip(np.maximum.reduceat(samples, offsets), -1.0, 1.0)
        times = self._audio_time + offsets / sample_rate
        self._audio_time += len(samples) / sample_rate
        self._waveform.add(zip(times, low, high), self._audio_time)
        self._trend.add((), self._audio_time)

    ## @brief Plot an analysis score and update the session's acoustic event count.
    # @param timestamp Audio time in seconds since the beginning of this session.
    # @param score Model score as a fraction from zero through one.
    # @param event_count Number of detected acoustic events in this session.
    # @param detected True when a cough-like event is active.
    def update_result(self, timestamp: float, score: float, event_count: int, detected: bool):
        score = min(max(score, 0.0), 1.0)
        self._trend.add(((timestamp, score, score),), timestamp)
        self._score.setText(f"{score:.1%}")
        self._meter.setValue(round(score * 1000))
        self._event_count.setText(str(event_count))
        self._peak = max(self._peak, score)
        self._peak_score.setText(f"{self._peak:.1%}")
        self._score_state.setText("Cough-like event active" if detected else "Below event threshold")
        _property(self._score_state, "detected", detected)

    ## @brief Release the source controls and retain the most recent plot and score.
    def finish_session(self, message: str, state: str = "ready"):
        self.set_status(message, state)

    ## @brief Return True if acoustic event beeps are enabled.
    def beep_enabled(self) -> bool:
        return self._beep.isChecked()

    ## @brief Set the beep toggle to the requested initial or application preference.
    def set_beep_enabled(self, enabled: bool):
        self._beep.setChecked(enabled)

    def closeEvent(self, event):
        self.closing.emit()
        super().closeEvent(event)
