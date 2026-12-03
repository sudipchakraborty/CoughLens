"""CoughLens dashboard contract checks, runnable without a display."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QPushButton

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
        selected = []
        self.window.start_requested.connect(selected.append)

        start.click()
        self.assertEqual(selected, [41])

        self.window.begin_session(choice.currentText())
        self.assertFalse(choice.isEnabled())
        self.assertFalse(start.isEnabled())
        self.assertTrue(stop.isEnabled())

        self.window.finish_session("Audio file finished", "complete")
        self.assertTrue(choice.isEnabled())
        self.assertTrue(start.isEnabled())
        self.assertFalse(stop.isEnabled())

    def test_new_session_clears_previous_score_and_events(self):
        score = self.window.findChild(QLabel, "scoreValue")
        count = self.window.findChild(QLabel, "eventValue")
        peak = self.window.findChild(QLabel, "peakValue")
        self.window.begin_session("Known sample")
        self.window.update_result(1.0, 0.87, 2, True)
        self.window.update_result(1.25, 0.1, 2, False)
        self.assertEqual(score.text(), "10.0%")
        self.assertEqual(count.text(), "2")
        self.assertEqual(peak.text(), "87.0%")

        self.window.begin_session("New recording")
        self.assertEqual(score.text(), "—")
        self.assertEqual(count.text(), "0")
        self.assertEqual(peak.text(), "—")

    def test_dashboard_paints_a_populated_monitor(self):
        self.window.resize(840, 620)
        self.window.begin_session("Render fixture")
        self.window.append_waveform(np.linspace(-0.5, 0.5, 16000, dtype=np.float32), 16000)
        self.window.update_result(0.98, 0.71, 1, True)
        self.window.show()
        self.app.processEvents()

        self.assertFalse(self.window.grab().isNull())
        open_audio = self.window.findChild(QPushButton, "openAudioButton")
        beep = self.window.findChild(QCheckBox)
        self.assertLess(open_audio.geometry().bottom(), beep.geometry().top())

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
