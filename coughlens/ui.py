"""Native CoughLens dashboard receiving audio and results on the GUI thread."""

from math import floor, isfinite
from pathlib import Path
import re

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSettings, QSignalBlocker, QStandardPaths, Qt, Signal
from PySide6.QtGui import QActionGroup, QColor, QKeySequence, QPainter, QPainterPath, QPalette, QPen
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
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .display_profiles import CLINICAL_LIGHT, DISPLAY_PROFILES, DisplayProfile
from .monitor_widgets import AmplitudeMeter, ProcessingLamp, SevenSegmentDisplay, WaveformDisplay


_PROFILE_SETTING = "monitor/displayProfile"
_DURATION_SETTING = "monitor/captureDurationSeconds"
_DEFAULT_DURATION = 30
_MAX_DURATION = 5999
_CONTINUE_TEXT = "Continue…"


def _label(text, role):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("role", role)
    return label


def _property(widget, key, value):
    if widget.property(key) != value:
        widget.setProperty(key, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


def _panel(name, margins, spacing):
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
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
        self.setFixedSize(46, 46)
        self.set_colors(CLINICAL_LIGHT.controls["primary"], CLINICAL_LIGHT.controls["primary_text"])

    def set_colors(self, face: str, trace: str):
        self._face = QColor(face)
        self._trace = QColor(trace)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(self._face)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(self.rect()), 11, 11)
        path = QPainterPath(QPointF(8, 24))
        for x, y in ((14, 24), (18, 18), (22, 31), (27, 14), (31, 24), (38, 24)):
            path.lineTo(x, y)
        painter.setPen(QPen(self._trace, 1.8, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)


## @brief Editable list of capture limits, with zero representing capture until stopped.
class _CaptureDurationSelector(QComboBox):
    seconds_changed = Signal(int)

    def __init__(self, seconds: int):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setCompleter(None)
        self.setFixedWidth(106)
        self.setObjectName("durationSeconds")
        self.setAccessibleName("Capture duration")
        self.lineEdit().setAccessibleName("Capture duration in seconds, or continue until stopped")
        tooltip = "Choose a preset or type 1–5999 seconds. Continue runs until Stop. The demo repeats as needed."
        self.setToolTip(tooltip)
        self.lineEdit().setToolTip(tooltip)
        for preset in (10, 20, 30, 60):
            self.addItem(f"{preset} s", preset)
        self.addItem(_CONTINUE_TEXT, 0)
        self._seconds = seconds
        self._set_seconds(seconds)
        self.currentIndexChanged.connect(self._select_preset)
        self.lineEdit().editingFinished.connect(self.seconds)

    def _select_preset(self, index: int):
        if index >= 0:
            self._set_seconds(self.itemData(index))

    def _set_seconds(self, seconds: int):
        previous = self._seconds
        self._seconds = seconds
        index = self.findData(seconds)
        text = self.itemText(index) if index >= 0 else f"{seconds} s"
        with QSignalBlocker(self):
            self.setCurrentIndex(index)
            self.setEditText(text)
        if previous != seconds:
            self.seconds_changed.emit(seconds)

    ## @brief Commit a valid edit, or restore the last valid selection.
    def seconds(self) -> int:
        text = self.currentText().strip()
        if text == _CONTINUE_TEXT:
            seconds = 0
        elif match := re.fullmatch(r"([0-9]{1,4})\s*s?", text, flags=re.IGNORECASE):
            parsed = int(match[1])
            seconds = parsed if 1 <= parsed <= _MAX_DURATION else self._seconds
        else:
            seconds = self._seconds
        self._set_seconds(seconds)
        return seconds


## @brief Native dashboard consuming audio samples and analysis events from a controller.
class Dashboard(QMainWindow):
    ## @brief Start a microphone capture with its selected device index.
    start_requested = Signal(object)
    stop_requested = Signal()
    refresh_requested = Signal()
    file_requested = Signal(str)
    sample_requested = Signal()
    ## @brief Request a local PDF of the current session snapshot.
    export_report_requested = Signal()
    ## @brief Request export of the latest captured source audio as a WAV file.
    save_audio_requested = Signal()
    ## @brief Request a copy of the current session summary.
    copy_summary_requested = Signal()
    ## @brief Open reports from the local session history.
    report_history_requested = Signal()
    ## @brief Open the editor for report details used by future scans.
    settings_requested = Signal()
    closing = Signal()

    ## @param preferences Optional Qt settings store for monitor appearance and duration.
    def __init__(self, parent=None, *, preferences: QSettings | None = None):
        super().__init__(parent)
        self._preferences = preferences
        self._active = False
        self._sample_available = False
        self._audio_save_available = False
        self._audio_time = 0.0
        self._peak = 0.0
        self.setWindowTitle("CoughLens | Audio event monitor")
        self.setMinimumSize(840, 590)
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        self.resize(min(1260, available.width() - 32) if available else 1260,
                    min(760, available.height() - 64) if available else 760)

        shell = QWidget()
        shell.setObjectName("shell")
        self.setCentralWidget(shell)
        outer = QVBoxLayout(shell)
        outer.setContentsMargins(18, 14, 18, 12)
        outer.setSpacing(11)
        self._add_header(outer)

        instrument, panel = _panel("instrument", (14, 13, 14, 14), 11)
        instrument.setAccessibleName("Audio monitor instruments")
        outer.addWidget(instrument, 1)
        self._add_source_controls(panel)
        self._add_streams(panel)
        self._add_readouts(panel)
        self._add_footer(outer)
        self._add_menus()
        self._set_tab_order()
        profile_key = self._preference(_PROFILE_SETTING, CLINICAL_LIGHT.key)
        self._apply_display_profile(DISPLAY_PROFILES.get(str(profile_key), CLINICAL_LIGHT))
        self.set_devices([])
        self.set_model("Audio classifier", 0.5)
        self.set_status("Choose an input source or open an audio file.")

    def _preference(self, key: str, default):
        return self._preferences.value(key, default) if self._preferences is not None else default

    def _save_preference(self, key: str, value):
        if self._preferences is not None:
            self._preferences.setValue(key, value)
            self._preferences.sync()

    def _load_duration(self) -> int:
        try:
            seconds = int(str(self._preference(_DURATION_SETTING, _DEFAULT_DURATION)))
        except ValueError:
            return _DEFAULT_DURATION
        return seconds if 0 <= seconds <= _MAX_DURATION else _DEFAULT_DURATION

    def _add_header(self, outer):
        header = QHBoxLayout()
        header.setSpacing(11)
        self._mark = _PulseMark()
        header.addWidget(self._mark, alignment=Qt.AlignmentFlag.AlignVCenter)
        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(_label("CoughLens", "title"))
        brand.addWidget(_label("Audio event monitor", "muted"))
        header.addLayout(brand)
        header.addStretch()
        self._badge = _label("Ready", "badge")
        self._badge.setAccessibleName("Session state")
        header.addWidget(self._badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        self._settings = QPushButton("Settings")
        self._settings.setObjectName("settingsButton")
        self._settings.setToolTip("Edit names and the signature image for new reports")
        self._settings.clicked.connect(self.settings_requested.emit)
        header.addWidget(self._settings, alignment=Qt.AlignmentFlag.AlignVCenter)

        header.addSpacing(5)
        duration_label = _label("&Duration", "controlLabel")
        self._duration = _CaptureDurationSelector(self._load_duration())
        duration_label.setBuddy(self._duration.lineEdit())
        self._duration.seconds_changed.connect(lambda seconds: self._save_preference(_DURATION_SETTING, seconds))
        header.addWidget(duration_label, alignment=Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self._duration, alignment=Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(header)

    def _add_source_controls(self, panel):
        source = QHBoxLayout()
        source.setSpacing(7)
        source_label = _label("&Input source", "controlLabel")
        source.addWidget(source_label)
        self._devices = QComboBox()
        self._devices.setObjectName("deviceSelector")
        self._devices.setAccessibleName("Input source")
        self._devices.setMinimumContentsLength(10)
        self._devices.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._devices.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._devices.currentIndexChanged.connect(self._sync_controls)
        source_label.setBuddy(self._devices)
        source.addWidget(self._devices, 1)
        self._refresh = QPushButton("Refresh")
        self._refresh.setObjectName("refreshButton")
        self._refresh.setToolTip("Refresh available audio input devices")
        self._refresh.clicked.connect(self.refresh_requested.emit)
        source.addWidget(self._refresh)

        source.addSpacing(6)
        self._file = QPushButton("Open audio…")
        self._file.setObjectName("openAudioButton")
        self._file.clicked.connect(self._choose_file)
        self._sample = QPushButton("Try sample")
        self._sample.clicked.connect(self.sample_requested.emit)
        source.addWidget(self._file)
        source.addWidget(self._sample)

        self._beep = QCheckBox("Sound alerts")
        self._beep.setAccessibleName("Beep on cough detection")
        self._beep.setToolTip("Play a beep at the start of each detected event")
        self._beep.setChecked(True)
        source.addWidget(self._beep)
        panel.addLayout(source)

    def _add_streams(self, panel):
        columns = QHBoxLayout()
        columns.setSpacing(10)
        self._waveform, source = self._scope(
            "Source Stream", "RAW INPUT", "sourceWaveform", "Waiting for audio", CLINICAL_LIGHT.source_trace,
        )
        self._processed, processed = self._scope(
            "Processed Stream", "FILTERED AUDIO", "processedWaveform", "Waiting for processed audio",
            CLINICAL_LIGHT.processed_trace,
        )
        self._waveform.view_changed.connect(self._processed.set_time_view)
        self._processed.view_changed.connect(self._waveform.set_time_view)
        self._waveform.amplitude_view_changed.connect(self._processed.set_amplitude_limit)
        self._processed.amplitude_view_changed.connect(self._waveform.set_amplitude_limit)
        columns.addWidget(source, 1)
        columns.addWidget(processed, 1)

        sensor, details = _panel("sensor", (10, 10, 10, 9), 6)
        sensor.setFixedWidth(117)
        details.addWidget(_label("Processing", "metricTitle"))
        state_row = QHBoxLayout()
        state_row.setSpacing(3)
        self._lamp = ProcessingLamp()
        self._lamp.setObjectName("processingLed")
        self._lamp_state = _label("Standby", "small")
        state_row.addWidget(self._lamp)
        state_row.addWidget(self._lamp_state, 1)
        details.addLayout(state_row)
        details.addSpacing(2)
        details.addWidget(_label("Amplitude", "metricTitle"))
        self._meter = AmplitudeMeter()
        self._meter.setObjectName("amplitudeMeter")
        details.addWidget(self._meter, 1)
        details.addWidget(_label("SOURCE dBFS", "eyebrow"), alignment=Qt.AlignmentFlag.AlignHCenter)
        columns.addWidget(sensor)
        panel.addLayout(columns, 1)

    def _scope(self, title, detail, name, message, color):
        frame, layout = _panel("scope", (9, 7, 9, 9), 6)
        heading = QHBoxLayout()
        heading.setContentsMargins(3, 0, 3, 0)
        heading.addWidget(_label(title, "plotTitle"))
        heading.addStretch()
        heading.addWidget(_label(detail, "eyebrow"))
        layout.addLayout(heading)
        plot = WaveformDisplay(name=f"{title} waveform", empty_text=message, color=color)
        plot.setObjectName(name)
        layout.addWidget(plot, 1)
        return plot, frame

    def _add_readouts(self, panel):
        readouts = QHBoxLayout()
        readouts.setSpacing(10)
        controls, transport = _panel("transport", (10, 8, 10, 8), 6)
        controls.setMinimumWidth(142)
        transport.addWidget(_label("Input capture", "metricTitle"))
        transport.addStretch()
        self._start = QPushButton("&Start")
        self._start.setObjectName("startButton")
        self._start.setAccessibleName("Start input capture")
        self._start.setToolTip("Start recording from the selected audio input")
        self._start.clicked.connect(lambda: self.start_requested.emit(self._devices.currentData()))
        self._stop = QPushButton("S&top")
        self._stop.setObjectName("stopButton")
        self._stop.setAccessibleName("Stop audio session")
        self._stop.clicked.connect(self.stop_requested.emit)
        actions = QHBoxLayout()
        actions.setSpacing(5)
        actions.addWidget(self._start, 1)
        actions.addWidget(self._stop, 1)
        transport.addLayout(actions)
        transport.addStretch()
        readouts.addWidget(controls, 1)

        self._elapsed, elapsed, elapsed_layout = self._readout(
            "Elapsed recording", "elapsedValue", "00:00", "Elapsed recording time in minutes and seconds",
        )
        self._elapsed.setText("00:00")
        elapsed_layout.addWidget(_label("Minutes : seconds", "small"))
        readouts.addWidget(elapsed, 1)

        self._peak_score, peak, peak_layout = self._readout(
            "Detection %", "peakValue", "000.0%", "Peak acoustic cough score for this session",
        )
        self._score = _label("—", "liveValue")
        self._score.setObjectName("scoreValue")
        self._score.setAccessibleName("Current cough score")
        peak_layout.addLayout(self._metric_detail("Peak score  ·  Current", self._score))
        readouts.addWidget(peak, 1)

        self._coverage, coverage, coverage_layout = self._readout(
            "Cough in Recording %", "coverageValue", "000.0%",
            "Share of recorded time flagged by the cough model",
        )
        self._event_count = _label("0", "liveValue")
        self._event_count.setObjectName("eventValue")
        self._event_count.setAccessibleName("Detected event count")
        coverage_layout.addLayout(self._metric_detail("Detected events", self._event_count))
        readouts.addWidget(coverage, 1)

        self._reports = QPushButton("Show &reports")
        self._reports.setObjectName("showReportsButton")
        self._reports.setAccessibleName("Show session reports")
        self._reports.setToolTip("Open the saved session history")
        self._reports.setFixedWidth(117)
        self._reports.clicked.connect(self.report_history_requested.emit)
        readouts.addWidget(self._reports, alignment=Qt.AlignmentFlag.AlignBottom)
        panel.addLayout(readouts)

    def _readout(self, title, name, format_hint, accessibility_text):
        frame, layout = _panel("readout", (9, 7, 9, 7), 5)
        layout.addWidget(_label(title, "metricTitle"))
        value = SevenSegmentDisplay(accessibility_text, placeholder=format_hint)
        value.setObjectName(name)
        value.setToolTip(accessibility_text)
        layout.addWidget(value)
        return value, frame, layout

    def _metric_detail(self, title, value):
        detail = QHBoxLayout()
        detail.setSpacing(5)
        detail.addWidget(_label(title, "small"))
        detail.addWidget(value)
        detail.addStretch()
        return detail

    def _add_footer(self, outer):
        footer = QHBoxLayout()
        self._status = _label("", "muted")
        self._status.setObjectName("sessionStatus")
        self._status.setMinimumWidth(60)
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self._status, 1)
        self._model_line = _label("", "small")
        footer.addWidget(self._model_line)
        outer.addLayout(footer)

    def _set_tab_order(self):
        controls = (self._settings, self._duration, self._devices, self._refresh, self._file, self._sample,
                    self._beep, self._waveform, self._processed, self._start, self._stop, self._reports)
        for first, second in zip(controls, controls[1:]):
            self.setTabOrder(first, second)

    def _add_menus(self):
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")
        self._open_action = _menu_action(file_menu, "&Open Audio…", self._file.click,
                                         shortcut=QKeySequence.StandardKey.Open, name="openAudioAction")
        self._sample_action = _menu_action(file_menu, "&Try Sample", self._sample.click, name="trySampleAction")
        _menu_action(file_menu, "Show &Reports", self.report_history_requested.emit, name="showReportsAction")
        file_menu.addSeparator()
        self._save_audio_action = _menu_action(file_menu, "&Save Raw Audio…", self.save_audio_requested.emit,
                                               shortcut=QKeySequence.StandardKey.Save, name="saveRawAudioAction")
        export = file_menu.addMenu("&Export")
        self._export_action = _menu_action(export, "Session Report as &PDF…", self.export_report_requested.emit,
                                           shortcut="Ctrl+Shift+E", name="exportSessionReportAction")
        file_menu.addSeparator()
        _menu_action(file_menu, "E&xit", self.close, shortcut=QKeySequence.StandardKey.Quit)

        edit = menu_bar.addMenu("&Edit")
        self._copy_action = _menu_action(edit, "&Copy Session Summary", self.copy_summary_requested.emit,
                                         name="copySessionSummaryAction")
        _menu_action(edit, "Report &Settings…", self.settings_requested.emit, name="reportSettingsAction")

        view = menu_bar.addMenu("&View")
        profile_menu = view.addMenu("Display &Profile")
        profiles = QActionGroup(profile_menu)
        profiles.setExclusive(True)
        self._profile_actions = {}
        for profile in DISPLAY_PROFILES.values():
            action = profile_menu.addAction(profile.title)
            action.setCheckable(True)
            action.setData(profile.key)
            action.setObjectName(profile.key)
            profiles.addAction(action)
            self._profile_actions[profile.key] = action
        profiles.triggered.connect(lambda action: self._select_display_profile(action.data()))
        view.addSeparator()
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

    def _select_display_profile(self, key: str):
        self._apply_display_profile(DISPLAY_PROFILES[key])
        self._save_preference(_PROFILE_SETTING, key)

    def _apply_display_profile(self, profile: DisplayProfile):
        colors = profile.controls
        palette = self.palette()
        for role, name in (
            (QPalette.ColorRole.Window, "window"), (QPalette.ColorRole.WindowText, "text"),
            (QPalette.ColorRole.Base, "panel"), (QPalette.ColorRole.Text, "text"),
            (QPalette.ColorRole.Button, "panel"), (QPalette.ColorRole.ButtonText, "text"),
            (QPalette.ColorRole.Highlight, "primary"), (QPalette.ColorRole.HighlightedText, "primary_text"),
        ):
            palette.setColor(role, QColor(colors[name]))
        self.setPalette(palette)
        self.setStyleSheet(profile.style_sheet())
        self._mark.set_colors(colors["primary"], colors["primary_text"])
        self._waveform.set_display_colors(profile.instruments, profile.source_trace)
        self._processed.set_display_colors(profile.instruments, profile.processed_trace)
        for widget in (self._meter, self._elapsed, self._peak_score, self._coverage):
            widget.set_display_colors(profile.instruments)
        self._profile_actions[profile.key].setChecked(True)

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
            "The Source Stream shows recorded audio. The Processed Stream shows filtered audio before "
            "it is resampled for the model. "
            "Detection % is the highest cough score in the session. Cough in Recording % is the share of "
            "recorded time the model flagged at the event threshold. Crying and other sounds can trigger detections."
            "\n\nDuration applies to the selected input device and the demo. Choose Continue to record until Stop. "
            "The demo repeats as needed.",
        )

    def _show_about(self):
        self._message(
            "About CoughLens",
            "CoughLens displays cough-like sound activity from a microphone or audio file. Analysis runs locally. "
            "The model scores acoustic events.",
        )

    def _show_microphone_help(self):
        self._message(
            "Microphone Help",
            "On Windows, open Settings → Privacy & security → Microphone and allow desktop apps to access it. "
            "In Settings → System → Sound, check that your device appears under Input.\n\n"
            "In CoughLens, select View → Refresh Audio Inputs, choose your microphone, and select Start.",
        )

    def _message(self, title: str, message: str, icon=QMessageBox.Icon.Information):
        box = QMessageBox(icon, title, message, QMessageBox.StandardButton.Ok, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.exec()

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
        self._duration.setEnabled(idle)
        self._start.setEnabled(idle and has_device)
        self._stop.setEnabled(self._active and self._badge.property("state") != "stopping")
        self._refresh.setEnabled(idle)
        self._file.setEnabled(idle)
        self._sample.setEnabled(idle and self._sample_available)
        self._refresh_action.setEnabled(self._refresh.isEnabled())
        self._open_action.setEnabled(self._file.isEnabled())
        self._sample_action.setEnabled(self._sample.isEnabled())
        self._save_audio_action.setEnabled(idle and self._audio_save_available)

    ## @brief Replace microphone choices while preserving the selected device when possible.
    # @param devices Objects exposing index and label, or (index, label) pairs.
    # @param default_index Preferred index when the current device is unavailable.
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

    ## @brief Return the duration in seconds, or None for capture until stopped.
    def capture_duration_seconds(self) -> int | None:
        return self._duration.seconds() or None

    ## @brief Enable the sample replay control when its audio file is available.
    def set_sample_available(self, available: bool):
        self._sample_available = available
        self._sample.setToolTip("Analyze the example recording" if available else "The example file is unavailable")
        self._sync_controls()

    ## @brief Set availability for the PDF export and clipboard summary commands.
    def set_report_available(self, available: bool):
        self._export_action.setEnabled(available)
        self._copy_action.setEnabled(available)

    ## @brief Enable raw audio export when a captured source is available and capture is idle.
    def set_audio_save_available(self, available: bool):
        self._audio_save_available = available
        self._save_audio_action.setEnabled(available and not self._active)

    ## @brief Prompt for a confirmed local PDF filename, or return None on cancellation.
    # @param suggested Suggested filename or absolute path for the report.
    def choose_report_path(self, suggested: str) -> str | None:
        return self._choose_save_path(suggested, "Save Session Report as PDF", "PDF files (*.pdf)", "pdf")

    ## @brief Prompt for a confirmed local WAV filename, or return None on cancellation.
    # @param suggested Suggested filename or absolute path for exporting captured source audio.
    def choose_audio_save_path(self, suggested: str) -> str | None:
        return self._choose_save_path(suggested, "Save Raw Audio", "WAV files (*.wav)", "wav")

    def _choose_save_path(self, suggested: str, title: str, name_filter: str, extension: str) -> str | None:
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        dialog = QFileDialog(self, title, documents, name_filter)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix(extension)
        dialog.selectFile(suggested)
        try:
            while dialog.exec() == QDialog.DialogCode.Accepted:
                path = Path(dialog.selectedFiles()[0])
                if path.suffix.lower() == f".{extension}":
                    return str(path)
                dialog.setWindowTitle(f"Confirm {extension.upper()} File Name")
                dialog.selectFile(str(path.with_suffix(f".{extension}")))
            return None
        finally:
            dialog.deleteLater()

    ## @brief Confirm a saved PDF without changing the session state.
    def show_report_saved(self, path: str | Path):
        self._message("Session Report Saved", f"Saved the PDF report at\n{path}")

    ## @brief Present a PDF export failure without changing the session state.
    def show_report_error(self, message: str):
        self._message("Could Not Save Session Report", message, QMessageBox.Icon.Warning)

    ## @brief Confirm a saved WAV without changing the session state.
    def show_audio_saved(self, path: str | Path):
        self._message("Raw Audio Saved", f"Saved the WAV file at\n{path}")

    ## @brief Show why writing the raw source audio failed.
    def show_audio_save_error(self, message: str):
        self._message("Could Not Save Raw Audio", message, QMessageBox.Icon.Warning)

    ## @brief Present model metadata and the model input rate in the monitor.
    def set_model(self, name: str, threshold: float, sample_rate: int = 16000):
        threshold_text = f"{threshold:.1%}".replace(".0%", "%")
        rate = f"{sample_rate / 1000:g} kHz"
        self._model_line.setText(f"{name}  ·  Model input {rate}  ·  Event threshold {threshold_text}")

    ## @brief Reset instruments and metrics before opening a new source.
    def begin_session(self, source: str):
        self.set_report_available(False)
        self._audio_time = 0.0
        self._peak = 0.0
        self._waveform.clear()
        self._processed.clear()
        self._elapsed.setText("00:00")
        self._meter.set_rms(0.0)
        self._score.setText("—")
        _property(self._score, "detected", False)
        self._event_count.setText("0")
        self._peak_score.setText("—")
        self.set_cough_coverage(None)
        self.set_status(f"Opening {source}…", "starting")

    ## @brief Set the session message, processing lamp, and source availability.
    # @param state Ready, starting, listening, replaying, stopping, stopped, error, or complete.
    def set_status(self, message: str, state: str = "ready"):
        self._active = state in {"starting", "listening", "replaying", "stopping"}
        self._badge.setText(state.capitalize())
        _property(self._badge, "state", state)
        self._status.setText(message)
        self._status.setToolTip(message)
        _property(self._status, "state", state)
        self._lamp.set_state(state)
        self._lamp_state.setText({"ready": "Standby", "listening": "Listening", "replaying": "Analyzing"}
                                 .get(state, state.capitalize()))
        self._sync_controls()

    ## @brief Update the raw plot, elapsed time, and RMS amplitude using source frames.
    # @param samples Block of normalized mono audio.
    # @param sample_rate Original sampling rate in Hz.
    def append_waveform(self, samples: np.ndarray, sample_rate: int):
        if not samples.size or sample_rate <= 0:
            return
        self._audio_time = self._waveform.append(samples, sample_rate)
        self._waveform.set_cursor(self._audio_time)
        self._processed.set_cursor(self._audio_time)
        minutes, seconds = divmod(floor(self._audio_time), 60)
        elapsed = f"{minutes:02}:{seconds:02}"
        if self._elapsed.text() != elapsed:
            self._elapsed.setText(elapsed)
        self._meter.set_rms(float(np.sqrt(np.mean(np.square(samples, dtype=np.float64)))))

    ## @brief Update the model-input plot at its own sample rate on the source timeline.
    # @param samples Block of filtered mono audio before model window resampling.
    # @param sample_rate Filtered stream sampling rate in Hz.
    def append_processed_waveform(self, samples: np.ndarray, sample_rate: int):
        self._processed.append(samples, sample_rate)
        self._processed.set_cursor(self._audio_time)

    ## @brief Update the session peak, current score, and model event count.
    def update_result(self, timestamp: float, score: float, event_count: int, detected: bool):
        score = min(max(score, 0.0), 1.0) if isfinite(score) else 0.0
        self._score.setText(f"{score:.1%}")
        self._event_count.setText(str(event_count))
        self._peak = max(self._peak, score)
        self._peak_score.setText(f"{self._peak:.1%}")
        _property(self._score, "detected", detected)

    ## @brief Set the share of recorded time flagged by the model, or None before a measurement.
    def set_cough_coverage(self, fraction: float | None):
        if fraction is None or not isfinite(fraction):
            self._coverage.setText("—")
        else:
            self._coverage.setText(f"{min(max(fraction, 0.0), 1.0):.1%}")

    ## @brief Settle the amplitude meter, retain session data, and unlock the source controls.
    def finish_session(self, message: str, state: str = "ready"):
        self._meter.set_rms(0.0)
        self.set_status(message, "stopped" if state == "ready" else state)

    ## @brief Return True if acoustic event beeps are enabled.
    def beep_enabled(self) -> bool:
        return self._beep.isChecked()

    ## @brief Set the beep toggle to the requested preference.
    def set_beep_enabled(self, enabled: bool):
        self._beep.setChecked(enabled)

    def closeEvent(self, event):
        self._lamp.set_state("ready")
        self.closing.emit()
        super().closeEvent(event)
