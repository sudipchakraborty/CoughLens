from datetime import datetime
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
import pypdfium2
import soundfile as sf

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from coughlens.__main__ import main
from coughlens.app import DashboardController, run_dashboard
from coughlens.ui import Dashboard


class PositiveFixtureModel:
    name = "Fixture model"
    sample_rate = 8000
    window_samples = 800
    hop_samples = 200
    threshold = 0.5

    def predict(self, samples):
        return 0.85 if np.max(samples) > 0.4 else 0.0


def fixture_tone(frames):
    return (0.6 * np.sin(2 * np.pi * 800 * np.arange(frames) / 8000)).astype(np.float32)


class CaptureFixture:
    sample_rate = 8000

    def __init__(self):
        self.samples = fixture_tone(10200) + np.float32(0.2)
        self.blocks = iter(np.split(self.samples, 3))
        self.closed = False

    def start(self):
        pass

    def read(self, timeout):
        return next(self.blocks)

    def close(self):
        self.closed = True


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
        self.reports = self.path.parent / "reports"
        self.settings_path = self.path.parent / "settings.json"

    def controller(self, model_factory=PositiveFixtureModel, *, mute=True):
        return DashboardController(self.window, model_factory, self.path, mute=mute,
                                   report_directory=self.reports, settings_path=self.settings_path)

    def test_run_command_forwards_the_selected_data_directory(self):
        data_directory = self.path.parent / "Existing CoughLens data"
        with patch("coughlens.app.run_dashboard", return_value=0) as run:
            self.assertEqual(main(["run", "--data-dir", str(data_directory), "--mute"]), 0)
        run.assert_called_once_with(None, mute=True, data_directory=data_directory)

    def test_dashboard_entry_point_opens_maximized(self):
        with (
            patch("coughlens.app.QApplication") as app,
            patch("coughlens.app.Dashboard") as window,
            patch("coughlens.app.DashboardController"),
        ):
            app.return_value.exec.return_value = 0
            self.assertEqual(run_dashboard(data_directory=self.path.parent), 0)
        window.return_value.showMaximized.assert_called_once_with()

    def wait_for_session(self, controller):
        deadline = time.monotonic() + 3
        while controller.worker is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(controller.worker)

    def test_sample_repeats_to_selected_duration_and_requests_one_beep(self):
        sf.write(self.path, fixture_tone(2400), 8000)
        controller = self.controller(mute=False)
        with (
            patch.object(self.window, "capture_duration_seconds", return_value=1),
            patch("coughlens.app.SoundAlert.play") as beep,
        ):
            self.window.sample_requested.emit()
            self.wait_for_session(controller)
            beep.assert_called_once_with()
        self.assertEqual(self.window.findChild(QLabel, "peakValue").text(), "85.0%")
        self.assertEqual(self.window.findChild(QLabel, "eventValue").text(), "1")
        self.assertEqual(controller._session.snapshot().duration_seconds, 1.0)

    def test_muted_session_still_detects_cough_without_playing_alert(self):
        sf.write(self.path, fixture_tone(2400), 8000)
        controller = self.controller(mute=True)
        with patch("coughlens.app.SoundAlert.play") as beep:
            controller.start_file(str(self.path))
            self.wait_for_session(controller)
        self.assertEqual(controller._session.snapshot().event_count, 1)
        beep.assert_not_called()

    def test_continue_sample_repeats_until_stop_and_archives_the_session(self):
        sf.write(self.path, fixture_tone(2400), 8000)
        controller = self.controller()
        with patch.object(self.window, "capture_duration_seconds", return_value=None):
            self.window.sample_requested.emit()
        elapsed = 0.0
        deadline = time.monotonic() + 3
        while controller.worker is not None and time.monotonic() < deadline:
            report = controller._session.snapshot() if controller._session is not None else None
            elapsed = report.duration_seconds if report is not None else 0.0
            if elapsed >= 0.6:
                break
            QTest.qWait(10)
        self.assertGreaterEqual(elapsed, 0.6)
        self.assertIsNotNone(controller.worker)
        self.window.stop_requested.emit()
        self.wait_for_session(controller)
        self.assertEqual(len(controller.report_store.list_reports()), 1)
        self.assertEqual(controller._session.snapshot().state, "Stopped")

    def test_empty_audio_reports_error_with_muted_checkbox(self):
        sf.write(self.path, np.empty(0), 8000)
        controller = self.controller()
        controller.start_file(str(self.path))
        self.wait_for_session(controller)
        status = self.window.findChild(QLabel, "sessionStatus")
        self.assertEqual(status.property("state"), "error")
        self.assertIn("no audio", status.text().lower())
        self.assertFalse(self.window.beep_enabled())
        self.assertFalse(list(self.reports.glob("*.pdf")))

    def test_raw_spool_error_preserves_analysis_and_disables_audio_export(self):
        sf.write(self.path, fixture_tone(2400), 8000)
        controller = self.controller()
        with patch("coughlens.app.RawAudioCapture", side_effect=OSError("Temporary disk not writable")):
            controller.start_file(str(self.path))
            self.wait_for_session(controller)

        self.assertEqual(len(controller.report_store.list_reports()), 1)
        status = self.window.findChild(QLabel, "sessionStatus")
        self.assertEqual(status.property("state"), "complete")
        self.assertIn("Raw audio could not be retained", status.text())
        self.assertFalse(self.window.findChild(QAction, "saveRawAudioAction").isEnabled())

    def test_export_action_saves_report_and_preserves_completed_session(self):
        sf.write(self.path, fixture_tone(2400), 8000)
        controller = self.controller()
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

    def test_timed_capture_autostops_at_selected_frames_and_archives_once(self):
        capture = CaptureFixture()
        model = PositiveFixtureModel()
        raw_blocks, processed_blocks = [], []
        with (
            patch("coughlens.app.MicrophoneSource", return_value=capture),
            patch.object(self.window, "capture_duration_seconds", lambda: 1, create=True),
            patch.object(self.window, "append_waveform", side_effect=lambda block, _: raw_blocks.append(block)),
            patch.object(self.window, "append_processed_waveform",
                         side_effect=lambda block, _: processed_blocks.append(block), create=True),
            patch.object(model, "predict", wraps=model.predict) as predict,
        ):
            controller = self.controller(lambda: model)
            controller.start_microphone(None)
            self.wait_for_session(controller)

        self.assertTrue(capture.closed)
        status = self.window.findChild(QLabel, "sessionStatus")
        self.assertEqual(status.property("state"), "complete")
        np.testing.assert_array_equal(np.concatenate(raw_blocks), capture.samples[:8000])
        filtered = np.concatenate(processed_blocks)
        self.assertEqual(filtered.size, 8000)
        self.assertFalse(np.array_equal(filtered, capture.samples[:8000]))
        np.testing.assert_array_equal(predict.call_args_list[0].args[0], filtered[:model.window_samples])
        report, = self.reports.glob("*.pdf")
        self.assertTrue(report.read_bytes().startswith(b"%PDF-"))
        self.window.copy_summary_requested.emit()
        self.assertIn("Audio duration  1.00 s", self.app.clipboard().text())
        self.assertIn("Cough in Recording  100.0%", self.app.clipboard().text())

        destination = self.path.parent / "Raw capture.wav"
        with (
            patch.object(self.window, "choose_audio_save_path", return_value=str(destination), create=True),
            patch.object(self.window, "show_audio_saved", create=True) as show_saved,
        ):
            self.window.save_audio_requested.emit()
        show_saved.assert_called_once_with(destination)
        samples, rate = sf.read(destination, dtype="float32")
        self.assertEqual(rate, 8000)
        np.testing.assert_array_equal(samples, capture.samples[:8000])

    def test_capture_failure_reports_original_error_even_if_cleanup_fails(self):
        capture = CaptureFixture()
        with (
            patch("coughlens.app.MicrophoneSource", return_value=capture),
            patch.object(capture, "read", side_effect=RuntimeError("Microphone disconnected")),
            patch.object(capture, "close", side_effect=RuntimeError("Close failed")) as close,
        ):
            controller = self.controller()
            controller.start_microphone(None)
            self.wait_for_session(controller)
        close.assert_called_once_with()
        status = self.window.findChild(QLabel, "sessionStatus")
        self.assertEqual(status.property("state"), "error")
        self.assertEqual(status.text(), "Microphone disconnected")
        self.assertFalse(self.reports.exists())

    def test_settings_command_opens_dialog_with_the_configured_store(self):
        settings_button = self.window.findChild(QPushButton, "settingsButton")
        self.assertIsNotNone(settings_button)
        controller = self.controller()
        with patch("coughlens.settings_dialog.ReportSettingsDialog") as dialog:
            settings_button.click()
            dialog.assert_called_once_with(controller.settings_store, parent=self.window)
            dialog.return_value.exec.assert_called_once_with()

    def test_report_uses_saved_settings_at_start_and_measures_the_scan(self):
        from coughlens.report_settings import ReportSettings, ReportSettingsStore

        sf.write(self.path, fixture_tone(2400), 8000)
        store = ReportSettingsStore(self.settings_path)
        store.save(ReportSettings(patient_name="Patient Example", doctor_name="Dr Example",
                                  laboratory_name="Laboratory Example", verified_by="Reviewer Example"))
        controller = self.controller()
        requested_at = datetime.now().astimezone()
        controller.start_file(str(self.path))
        store.save(ReportSettings(patient_name="Next patient"))
        self.wait_for_session(controller)

        report, = controller.report_store.list_reports()
        self.assertGreaterEqual(report.started_at, requested_at)
        first_pdf = report.path.read_bytes()
        with pypdfium2.PdfDocument(report.path) as document:
            text = document[0].get_textpage().get_text_range()
        self.assertIn("Patient Example", text)
        self.assertIn("Dr Example", text)
        self.assertIn("Laboratory Example", text)
        self.assertIn("Reviewer Example", text)
        self.assertIn("SCAN TIME", text.upper())
        self.assertIn("SCAN DURATION", text.upper())
        self.assertIn("0.300 s", text)
        self.assertNotIn("Next patient", text)

        controller.start_file(str(self.path))
        self.wait_for_session(controller)
        latest, earlier = controller.report_store.list_reports()
        with pypdfium2.PdfDocument(latest.path) as document:
            next_text = document[0].get_textpage().get_text_range()
        self.assertIn("Next patient", next_text)
        self.assertEqual(earlier.path.read_bytes(), first_pdf)

    def test_unreadable_settings_does_not_overwrite_file_or_discard_the_scan(self):
        self.settings_path.write_text("{invalid", encoding="utf-8")
        sf.write(self.path, fixture_tone(2400), 8000)
        controller = self.controller()
        controller.start_file(str(self.path))
        self.wait_for_session(controller)
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), "{invalid")
        self.assertEqual(len(controller.report_store.list_reports()), 1)
        status = self.window.findChild(QLabel, "sessionStatus")
        self.assertEqual(status.property("state"), "complete")
        self.assertIn("Settings could not be read", status.text())
