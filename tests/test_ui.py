"""CoughLens dashboard contract checks, runnable without a display."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, QTimer, Qt
from PySide6.QtGui import QAction, QKeySequence, QMouseEvent, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QWidget

from coughlens.ui import Dashboard


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Dashboard()
        self.addCleanup(self.window.close)

    def test_start_signal_uses_device_index_and_active_session_locks_source(self):
        self.window.set_devices([(23, "USB microphone"), (41, "Webcam microphone")], 41)
        choice = self.window.findChild(QComboBox, "deviceSelector")
        start = self.window.findChild(QPushButton, "startButton")
        stop = self.window.findChild(QPushButton, "stopButton")
        duration = self.window.findChild(QComboBox, "durationSeconds")
        self.assertIsNotNone(duration)
        self.assertEqual(self.window.capture_duration_seconds(), 30)
        duration.setEditText("45")
        self.assertEqual(self.window.capture_duration_seconds(), 45)
        selected = []
        self.window.start_requested.connect(selected.append)

        start.click()
        self.assertEqual(selected, [41])

        self.window.begin_session(choice.currentText())
        self.assertFalse(choice.isEnabled())
        self.assertFalse(start.isEnabled())
        self.assertTrue(stop.isEnabled())
        self.assertFalse(duration.isEnabled())

        self.window.finish_session("Audio file finished", "complete")
        self.assertTrue(choice.isEnabled())
        self.assertTrue(start.isEnabled())
        self.assertFalse(stop.isEnabled())
        self.assertEqual(self.window.capture_duration_seconds(), 45)
        self.assertTrue(duration.isEnabled())

    def test_duration_choices_and_custom_value_survive_reopening_dashboard(self):
        with TemporaryDirectory() as temp:
            path = str(Path(temp) / "ui.ini")
            preferences = QSettings(path, QSettings.Format.IniFormat)
            window = Dashboard(preferences=preferences)
            try:
                selector = window.findChild(QComboBox, "durationSeconds")
                self.assertEqual([selector.itemText(index) for index in range(selector.count())],
                                 ["10 s", "20 s", "30 s", "60 s", "Continue…"])
                self.assertTrue(selector.isEditable())
                selector.setEditText("5999")
                QTest.keyClick(selector.lineEdit(), Qt.Key.Key_Return)
            finally:
                window.close()
            reopened = Dashboard(preferences=QSettings(path, QSettings.Format.IniFormat))
            try:
                self.assertEqual(reopened.capture_duration_seconds(), 5999)
                self.assertEqual(reopened.findChild(QComboBox, "durationSeconds").currentText(), "5999 s")
                selector = reopened.findChild(QComboBox, "durationSeconds")
                selector.setCurrentIndex(selector.count() - 1)
                self.assertIsNone(reopened.capture_duration_seconds())
            finally:
                reopened.close()
            continued = Dashboard(preferences=QSettings(path, QSettings.Format.IniFormat))
            try:
                self.assertIsNone(continued.capture_duration_seconds())
                self.assertEqual(continued.findChild(QComboBox, "durationSeconds").currentText(), "Continue…")
            finally:
                continued.close()

    def test_invalid_duration_edit_restores_last_valid_choice(self):
        selector = self.window.findChild(QComboBox, "durationSeconds")
        self.assertIsNotNone(selector)
        selector.setCurrentIndex(selector.findText("20 s"))
        for text in ("6000", "0", "-4", "1.5", "bad", ""):
            with self.subTest(text=text):
                selector.setEditText(text)
                QTest.keyClick(selector.lineEdit(), Qt.Key.Key_Return)
                self.assertEqual(self.window.capture_duration_seconds(), 20)
                self.assertEqual(selector.currentText(), "20 s")
        selector.setEditText("1 s")
        QTest.keyClick(selector.lineEdit(), Qt.Key.Key_Return)
        self.assertEqual(self.window.capture_duration_seconds(), 1)

    def test_display_profile_updates_the_shell_and_waveforms_and_is_restored(self):
        with TemporaryDirectory() as temp:
            path = str(Path(temp) / "ui.ini")
            window = Dashboard(preferences=QSettings(path, QSettings.Format.IniFormat))
            try:
                window.show()
                self.app.processEvents()
                light = window.findChild(QAction, "clinical-light")
                dark = window.findChild(QAction, "clinical-dark")
                self.assertTrue(light.isChecked())
                shell = window.centralWidget()
                waveform = window.findChild(QWidget, "sourceWaveform")
                light_shell = shell.grab().toImage().pixelColor(4, 4)
                light_plot = waveform.grab().toImage().pixelColor(14, 15)
                dark.trigger()
                self.app.processEvents()
                self.assertFalse(light.isChecked())
                self.assertTrue(dark.isChecked())
                dark_shell = shell.grab().toImage().pixelColor(4, 4)
                self.assertGreater(light_shell.lightness() - dark_shell.lightness(), 100)
                self.assertNotEqual(waveform.grab().toImage().pixelColor(14, 15), light_plot)
            finally:
                window.close()
            reopened = Dashboard(preferences=QSettings(path, QSettings.Format.IniFormat))
            try:
                self.assertTrue(reopened.findChild(QAction, "clinical-dark").isChecked())
            finally:
                reopened.close()

    def test_save_raw_audio_menu_tracks_recording_availability(self):
        save = self.window.findChild(QAction, "saveRawAudioAction")
        self.assertIsNotNone(save)
        self.assertEqual(save.shortcut(), QKeySequence(QKeySequence.StandardKey.Save))
        self.assertFalse(save.isEnabled())
        requested = QSignalSpy(self.window.save_audio_requested)

        self.window.set_audio_save_available(True)
        save.trigger()
        self.assertEqual(requested.count(), 1)

        self.window.begin_session("Input source")
        self.assertFalse(save.isEnabled())
        self.window.finish_session("Capture stopped", "stopped")
        self.assertTrue(save.isEnabled())

    def test_new_session_clears_previous_score_and_events(self):
        score = self.window.findChild(QLabel, "scoreValue")
        count = self.window.findChild(QLabel, "eventValue")
        peak = self.window.findChild(QLabel, "peakValue")
        coverage = self.window.findChild(QLabel, "coverageValue")
        self.assertIsNotNone(coverage)
        self.window.begin_session("Known sample")
        self.window.update_result(1.0, 0.87, 2, True)
        self.window.update_result(1.25, 0.1, 2, False)
        self.window.set_cough_coverage(0.24)
        self.assertEqual(score.text(), "10.0%")
        self.assertEqual(count.text(), "2")
        self.assertEqual(peak.text(), "87.0%")
        self.assertEqual(coverage.text(), "24.0%")

        self.window.begin_session("New recording")
        self.assertEqual(score.text(), "—")
        self.assertEqual(count.text(), "0")
        self.assertEqual(peak.text(), "—")
        self.assertEqual(coverage.text(), "—")

    def test_elapsed_and_amplitude_follow_raw_audio(self):
        elapsed = self.window.findChild(QLabel, "elapsedValue")
        meter = self.window.findChild(QWidget, "amplitudeMeter")
        self.assertIsNotNone(elapsed)
        self.assertIsNotNone(meter)
        self.window.begin_session("Recording")
        self.window.append_waveform(np.full(100, 0.25, dtype=np.float32), 100)
        self.assertEqual(elapsed.text(), "00:01")
        self.assertIn("-12.0 dBFS", meter.accessibleDescription())

        self.window.append_processed_waveform(np.ones(200, dtype=np.float32), 100)
        self.window.update_result(2.0, 0.8, 1, True)
        self.assertEqual(elapsed.text(), "00:01")
        self.assertIn("-12.0 dBFS", meter.accessibleDescription())

        self.window.finish_session("Complete", "complete")
        self.assertEqual(elapsed.text(), "00:01")
        self.assertEqual(meter.accessibleDescription(), "No signal")

    def test_elapsed_display_keeps_counting_past_a_timed_capture_limit(self):
        self.window.begin_session("Continuous recording")
        self.window.append_waveform(np.zeros(6001, dtype=np.float32), 1)
        elapsed = self.window.findChild(QLabel, "elapsedValue")
        self.assertEqual(elapsed.text(), "100:01")

    def test_processing_light_blinks_for_active_audio_and_settles_on_completion(self):
        light = self.window.findChild(QLabel, "processingLed")
        timer = self.window.findChild(QTimer, "processingFlashTimer")
        self.assertIsNotNone(light)
        self.assertIsNotNone(timer)
        self.assertFalse(timer.isActive())
        for state in ("listening", "replaying"):
            self.window.begin_session("Recording")
            self.window.set_status("Analyzing", state)
            self.assertEqual(timer.interval(), 250)
            self.assertTrue(light.property("lit"))
            self.assertTrue(QSignalSpy(timer.timeout).wait(750))
            self.assertFalse(light.property("lit"))
            self.window.finish_session("Complete", "complete")
            self.assertEqual(light.property("state"), "complete")
            self.assertTrue(light.property("lit"))
            self.assertFalse(timer.isActive())
        for state in ("stopped", "error"):
            self.window.finish_session(state, state)
            self.assertNotEqual(light.property("state"), "complete")
            self.assertFalse(timer.isActive())

    def test_dashboard_paints_a_populated_monitor(self):
        self.window.resize(840, 590)
        self.window.begin_session("Render fixture")
        samples = np.linspace(-0.5, 0.5, 16000, dtype=np.float32)
        self.window.append_waveform(samples, 16000)
        self.assertTrue(hasattr(self.window, "append_processed_waveform"))
        self.window.append_processed_waveform(samples * 0.7, 16000)
        self.window.update_result(0.98, 0.71, 1, True)
        self.window.show()
        self.app.processEvents()

        self.assertFalse(self.window.grab().isNull())
        source = self.window.findChild(QWidget, "sourceWaveform")
        processed = self.window.findChild(QWidget, "processedWaveform")
        self.assertTrue(source.isVisible())
        self.assertTrue(processed.isVisible())
        self.assertEqual(source.mapToGlobal(source.rect().topLeft()).y(),
                         processed.mapToGlobal(processed.rect().topLeft()).y())
        self.assertGreater(processed.mapToGlobal(processed.rect().topLeft()).x(),
                           source.mapToGlobal(source.rect().topRight()).x())
        self.assertLessEqual(abs(source.width() - processed.width()), 1)
        for waveform in (source, processed):
            self.assertTrue(waveform.parentWidget().rect().contains(waveform.geometry()))

    def test_clicking_either_waveform_locks_both_to_the_same_zoomed_time_range(self):
        self.window.begin_session("Recording")
        self.window.show()
        self.app.processEvents()
        raw = self.window.findChild(QWidget, "sourceWaveform")
        filtered = self.window.findChild(QWidget, "processedWaveform")
        elapsed = self.window.findChild(QLabel, "elapsedValue")
        samples = np.linspace(-0.5, 0.5, 1200, dtype=np.float32)
        self.window.append_waveform(samples, 100)
        self.window.append_processed_waveform(samples * 0.5, 100)
        self.assertEqual(raw.visible_time_range(), (4.0, 12.0))

        QTest.mouseClick(raw, Qt.MouseButton.LeftButton, pos=raw.rect().center())
        locked = raw.visible_time_range()
        self.assertEqual(filtered.visible_time_range(), locked)
        self.assertAlmostEqual(locked[1] - locked[0], 4.0)
        self.assertTrue(4.0 < locked[0] < 8.0)

        self.window.append_waveform(samples, 100)
        self.window.append_processed_waveform(samples * 0.5, 100)
        self.assertEqual(elapsed.text(), "00:24")
        self.assertEqual(raw.visible_time_range(), locked)
        self.assertEqual(filtered.visible_time_range(), locked)

        QTest.mouseClick(filtered, Qt.MouseButton.LeftButton, pos=filtered.rect().center())
        self.assertEqual(raw.visible_time_range(), (16.0, 24.0))
        self.assertEqual(filtered.visible_time_range(), raw.visible_time_range())

        QTest.mouseClick(filtered, Qt.MouseButton.LeftButton, pos=filtered.rect().center())
        self.assertAlmostEqual(filtered.visible_time_range()[1] - filtered.visible_time_range()[0], 4.0)
        self.assertEqual(raw.visible_time_range(), filtered.visible_time_range())

        self.window.begin_session("New recording")
        self.assertEqual(raw.visible_time_range(), (0.0, 8.0))
        self.assertEqual(filtered.visible_time_range(), raw.visible_time_range())

    def test_wheel_zooms_the_shared_time_axis_from_either_waveform(self):
        self.window.begin_session("Recording")
        self.window.show()
        self.app.processEvents()
        raw = self.window.findChild(QWidget, "sourceWaveform")
        filtered = self.window.findChild(QWidget, "processedWaveform")
        samples = np.linspace(-0.5, 0.5, 1200, dtype=np.float32)
        self.window.append_waveform(samples, 100)
        self.window.append_processed_waveform(samples * 0.5, 100)

        def wheel(plot, delta):
            position = QPoint(3 * plot.width() // 4, plot.height() // 2)
            event = QWheelEvent(QPointF(position), QPointF(plot.mapToGlobal(position)), QPoint(),
                                QPoint(0, delta), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(plot, event)

        wheel(raw, 120)
        first = raw.visible_time_range()
        self.assertEqual(filtered.visible_time_range(), first)
        self.assertLess(first[1] - first[0], 8.0)
        self.assertGreater(first[0], 4.0)

        wheel(filtered, 120)
        closer = filtered.visible_time_range()
        self.assertEqual(raw.visible_time_range(), closer)
        self.assertLess(closer[1] - closer[0], first[1] - first[0])

        self.window.append_waveform(samples, 100)
        self.window.append_processed_waveform(samples * 0.5, 100)
        self.assertEqual(raw.visible_time_range(), closer)

        wheel(raw, -120)
        wider = raw.visible_time_range()
        self.assertEqual(filtered.visible_time_range(), wider)
        self.assertGreater(wider[1] - wider[0], closer[1] - closer[0])
        wheel(filtered, -120)
        self.assertEqual(raw.visible_time_range(), (16.0, 24.0))
        self.assertEqual(filtered.visible_time_range(), raw.visible_time_range())

        QTest.mouseClick(raw, Qt.MouseButton.LeftButton, pos=raw.rect().center())
        clicked = raw.visible_time_range()
        wheel(filtered, 120)
        scrolled = filtered.visible_time_range()
        self.assertEqual(raw.visible_time_range(), scrolled)
        self.assertLess(scrolled[1] - scrolled[0], clicked[1] - clicked[0])

    def test_control_wheel_zooms_amplitude_together_without_moving_time(self):
        self.window.begin_session("Recording")
        self.window.show()
        self.app.processEvents()
        raw = self.window.findChild(QWidget, "sourceWaveform")
        filtered = self.window.findChild(QWidget, "processedWaveform")
        samples = np.linspace(-0.1, 0.1, 1200, dtype=np.float32)
        self.window.append_waveform(samples, 100)
        self.window.append_processed_waveform(samples * 0.5, 100)

        def wheel(plot, delta, modifiers):
            position = plot.rect().center()
            event = QWheelEvent(QPointF(position), QPointF(plot.mapToGlobal(position)), QPoint(),
                                QPoint(0, delta), Qt.MouseButton.NoButton, modifiers,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(plot, event)

        time_range = raw.visible_time_range()
        control = Qt.KeyboardModifier.ControlModifier
        wheel(raw, 120, control)
        self.assertAlmostEqual(raw.amplitude_limit, 1 / 1.5)
        self.assertEqual(filtered.amplitude_limit, raw.amplitude_limit)
        self.assertEqual(raw.visible_time_range(), time_range)
        self.assertEqual(filtered.visible_time_range(), time_range)

        wheel(filtered, 120, control)
        limit = raw.amplitude_limit
        self.assertAlmostEqual(limit, 1 / 2.25)
        self.assertEqual(filtered.amplitude_limit, limit)
        wheel(raw, 120, Qt.KeyboardModifier.NoModifier)
        self.assertNotEqual(raw.visible_time_range(), time_range)
        self.assertEqual(filtered.visible_time_range(), raw.visible_time_range())
        self.assertEqual(raw.amplitude_limit, limit)
        self.assertEqual(filtered.amplitude_limit, limit)

        QTest.keyClick(filtered, Qt.Key.Key_Escape)
        self.assertEqual(raw.visible_time_range(), time_range)
        self.assertEqual(filtered.visible_time_range(), time_range)
        self.assertEqual(raw.amplitude_limit, 1.0)
        self.assertEqual(filtered.amplitude_limit, 1.0)

        wheel(filtered, 120, control)
        self.assertLess(filtered.amplitude_limit, 1.0)
        self.window.begin_session("New recording")
        self.assertEqual(raw.amplitude_limit, 1.0)
        self.assertEqual(filtered.amplitude_limit, 1.0)

    def test_dragging_either_zoomed_plot_pans_both_time_axes(self):
        self.window.begin_session("Recording")
        self.window.show()
        self.app.processEvents()
        raw = self.window.findChild(QWidget, "sourceWaveform")
        filtered = self.window.findChild(QWidget, "processedWaveform")
        samples = np.linspace(-0.5, 0.5, 1200, dtype=np.float32)
        self.window.append_waveform(samples, 100)
        self.window.append_processed_waveform(samples * 0.5, 100)
        QTest.mouseClick(raw, Qt.MouseButton.LeftButton, pos=raw.rect().center())
        initial = raw.visible_time_range()
        width = initial[1] - initial[0]

        def drag(plot, direction):
            start = plot.rect().center()
            end = start + QPoint(direction * (plot.width() // 5), 0)
            before = plot.visible_time_range()
            QTest.mousePress(plot, Qt.MouseButton.LeftButton, pos=start)
            self.assertEqual(plot.visible_time_range(), before)
            move = QMouseEvent(QEvent.Type.MouseMove, QPointF(end), QPointF(plot.mapToGlobal(end)),
                               Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(plot, move)
            self.assertEqual(plot.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
            QTest.mouseRelease(plot, Qt.MouseButton.LeftButton, pos=end)
            self.assertEqual(plot.cursor().shape(), Qt.CursorShape.OpenHandCursor)
            self.assertEqual(raw.visible_time_range(), filtered.visible_time_range())
            left, right = plot.visible_time_range()
            self.assertAlmostEqual(right - left, width)
            return left

        earlier = drag(raw, 1)
        self.assertLess(earlier, initial[0])
        self.assertGreater(drag(filtered, -1), earlier)

        QTest.mouseClick(raw, Qt.MouseButton.LeftButton, pos=raw.rect().center())
        self.assertEqual(raw.visible_time_range(), (4.0, 12.0))
        self.assertEqual(filtered.visible_time_range(), raw.visible_time_range())

    def test_show_reports_can_request_history_without_an_active_session(self):
        reports = self.window.findChild(QPushButton, "showReportsButton")
        self.assertIsNotNone(reports)
        commands = []
        self.window.report_history_requested.connect(lambda: commands.append("reports"))
        reports.click()
        self.assertEqual(commands, ["reports"])

    def test_session_commands_enable_only_when_a_report_is_available(self):
        menus = self.window.menuBar().actions()
        self.assertEqual([menu.text().replace("&", "") for menu in menus],
                         ["File", "Edit", "View", "Help", "Support"])
        export_menu, = [action.menu() for action in menus[0].menu().actions() if action.menu()]
        self.assertEqual(export_menu.title().replace("&", ""), "Export")
        export, = export_menu.actions()
        copy = self.window.findChild(QAction, "copySessionSummaryAction")
        self.assertEqual(export.shortcut(), QKeySequence("Ctrl+Shift+E"))
        self.assertFalse(export.isEnabled())
        self.assertFalse(copy.isEnabled())

        commands = []
        self.window.export_report_requested.connect(lambda: commands.append("export"))
        self.window.copy_summary_requested.connect(lambda: commands.append("copy"))
        self.window.set_report_available(True)
        export.trigger()
        copy.trigger()
        self.assertEqual(commands, ["export", "copy"])

        self.window.begin_session("New audio")
        self.assertFalse(export.isEnabled())
        self.assertFalse(copy.isEnabled())

    def test_menu_audio_controls_share_source_availability(self):
        open_audio = self.window.findChild(QAction, "openAudioAction")
        sample = self.window.findChild(QAction, "trySampleAction")
        refresh = self.window.findChild(QAction, "refreshInputsAction")
        self.assertTrue(open_audio.isEnabled())
        self.assertFalse(sample.isEnabled())
        self.assertTrue(refresh.isEnabled())

        commands = []
        self.window.sample_requested.connect(lambda: commands.append("sample"))
        self.window.refresh_requested.connect(lambda: commands.append("refresh"))
        self.window.set_sample_available(True)
        sample.trigger()
        refresh.trigger()
        self.assertEqual(commands, ["sample", "refresh"])

        self.window.begin_session("Test file")
        self.assertFalse(open_audio.isEnabled())
        self.assertFalse(sample.isEnabled())
        self.assertFalse(refresh.isEnabled())
