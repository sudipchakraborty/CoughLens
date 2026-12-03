import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from coughlens.app import DashboardController
from coughlens.ui import Dashboard


class PositiveFixtureModel:
    name = "Fixture model"
    sample_rate = 8000
    window_samples = 800
    hop_samples = 200
    threshold = 0.5

    def predict(self, samples):
        return 0.85 if np.max(samples) > 0.4 else 0.0


class ControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Dashboard()
        self.addCleanup(self.window.close)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "audio.wav"

    def wait_for_session(self, controller):
        deadline = time.monotonic() + 3
        while controller.worker is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(controller.worker)

    def test_replay_posts_scores_and_requests_one_beep(self):
        sf.write(self.path, np.full(2400, 0.6, dtype=np.float32), 8000)
        controller = DashboardController(self.window, PositiveFixtureModel, self.path)
        with patch.object(QApplication, "beep") as beep:
            self.window.sample_requested.emit()
            self.wait_for_session(controller)
            beep.assert_called_once_with()
        self.assertEqual(self.window.findChild(QLabel, "peakValue").text(), "85.0%")
        self.assertEqual(self.window.findChild(QLabel, "eventValue").text(), "1")

    def test_empty_audio_reports_error_with_muted_checkbox(self):
        sf.write(self.path, np.empty(0), 8000)
        controller = DashboardController(self.window, PositiveFixtureModel, self.path, mute=True)
        controller.start_file(str(self.path))
        self.wait_for_session(controller)
        status = self.window.findChild(QLabel, "sessionStatus")
        self.assertEqual(status.property("state"), "error")
        self.assertIn("no audio", status.text().lower())
        self.assertFalse(self.window.beep_enabled())

    def test_export_action_saves_report_and_preserves_completed_session(self):
        sf.write(self.path, np.full(2400, 0.6, dtype=np.float32), 8000)
        controller = DashboardController(self.window, PositiveFixtureModel, self.path, mute=True)
        target = self.path.with_suffix(".pdf")
        with (
            patch.object(self.window, "choose_report_path", return_value=str(target)) as choose,
            patch.object(self.window, "show_report_saved") as saved,
        ):
            self.window.export_report_requested.emit()
            choose.assert_not_called()

            controller.start_file(str(self.path))
            self.wait_for_session(controller)
            self.window.export_report_requested.emit()
            choose.assert_called_once()
            saved.assert_called_once_with(target)

        self.assertTrue(target.read_bytes().startswith(b"%PDF-"))
        self.assertEqual(self.window.findChild(QLabel, "sessionStatus").property("state"), "complete")
        self.window.copy_summary_requested.emit()
        self.assertIn("Peak cough score  85.0%", self.app.clipboard().text())
