"""Exercise the native settings dialog with a temporary local settings store."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QDoubleSpinBox, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTabWidget

from coughlens.report_reference import AcousticReferenceRanges
from coughlens.settings_dialog import ReportSettingsDialog
from coughlens.report_settings import ReportSettings, ReportSettingsStore


class ReportSettingsDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "config" / "report-settings.json"
        self.store = ReportSettingsStore(self.path)

    def open_dialog(self):
        dialog = ReportSettingsDialog(self.store)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_save_reopens_with_each_report_field(self):
        dialog = self.open_dialog()
        entries = {
            "patientName": "Example Patient",
            "doctorName": "Dr Rao",
            "laboratoryName": "Example Laboratory",
            "verifiedBy": "A. Kaur",
        }
        self.assertFalse(self.path.exists())
        for name, value in entries.items():
            dialog.findChild(QLineEdit, name).setText(value)

        dialog.findChild(QPushButton, "saveReportSettingsButton").click()

        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.store.load(), ReportSettings(
            patient_name="Example Patient",
            doctor_name="Dr Rao",
            laboratory_name="Example Laboratory",
            verified_by="A. Kaur",
        ))
        reopened = self.open_dialog()
        for name, value in entries.items():
            self.assertEqual(reopened.findChild(QLineEdit, name).text(), value)

    def test_cancel_does_not_write_edits(self):
        self.store.save(ReportSettings(patient_name="Saved value"))
        original = self.path.read_bytes()
        dialog = self.open_dialog()
        dialog.findChild(QLineEdit, "patientName").setText("Discard this edit")

        dialog.findChild(QPushButton, "cancelReportSettingsButton").click()

        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(self.path.read_bytes(), original)

    def test_saves_recording_bands_and_optional_comment_on_report_tab(self):
        dialog = self.open_dialog()
        tabs = dialog.findChild(QTabWidget, "reportSettingsTabs")
        tabs.setCurrentIndex(1)
        lower = dialog.findChild(QDoubleSpinBox, "veryLittleMaxPercent")
        upper = dialog.findChild(QDoubleSpinBox, "littleMaxPercent")
        comment = dialog.findChild(QPlainTextEdit, "reviewerComment")
        self.assertEqual((lower.value(), upper.value()), (5.0, 20.0))
        self.assertTrue(comment.isVisible())
        lower.setValue(7.25)
        upper.setValue(33.5)
        comment.setPlainText("Reviewed recording.\nFollow-up discussed.")
        dialog.findChild(QPushButton, "saveReportSettingsButton").click()

        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.store.load(), ReportSettings(
            reference_ranges=AcousticReferenceRanges(7.25, 33.5),
            reviewer_comment="Reviewed recording.\nFollow-up discussed.",
        ))
        reopened = self.open_dialog()
        self.assertEqual(reopened.findChild(QDoubleSpinBox, "veryLittleMaxPercent").value(), 7.25)
        self.assertEqual(reopened.findChild(QDoubleSpinBox, "littleMaxPercent").value(), 33.5)
        self.assertEqual(reopened.findChild(QPlainTextEdit, "reviewerComment").toPlainText(),
                         "Reviewed recording.\nFollow-up discussed.")

    def test_invalid_band_order_keeps_settings_open_and_preserves_prior_values(self):
        self.store.save(ReportSettings(patient_name="Existing patient"))
        dialog = self.open_dialog()
        dialog.findChild(QDoubleSpinBox, "veryLittleMaxPercent").setValue(25)
        dialog.findChild(QPushButton, "saveReportSettingsButton").click()

        error = dialog.findChild(QLabel, "reportSettingsError")
        self.assertTrue(error.isVisible())
        self.assertIn("lower", error.text().lower())
        self.assertEqual(dialog.findChild(QTabWidget, "reportSettingsTabs").currentIndex(), 1)
        self.assertEqual(self.store.load(), ReportSettings(patient_name="Existing patient"))

    def test_signature_selection_previews_persists_and_clears(self):
        source = self.root / "signature.jpg"
        image = QImage(80, 24, QImage.Format.Format_RGB32)
        image.fill(0xFF18254A)
        self.assertTrue(image.save(str(source)))
        dialog = self.open_dialog()
        preview = dialog.findChild(QLabel, "signaturePreview")
        clear = dialog.findChild(QPushButton, "clearSignatureButton")
        self.assertTrue(preview.pixmap().isNull())
        self.assertFalse(clear.isEnabled())

        with patch("coughlens.settings_dialog.QFileDialog.getOpenFileName",
                   return_value=(str(source), "")):
            dialog.findChild(QPushButton, "chooseSignatureButton").click()

        self.assertFalse(preview.pixmap().isNull())
        self.assertTrue(clear.isEnabled())
        dialog.findChild(QPushButton, "saveReportSettingsButton").click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertTrue(self.store.load().signature_png.startswith(b"\x89PNG\r\n\x1a\n"))
        source.unlink()
        reopened = self.open_dialog()
        reopened_preview = reopened.findChild(QLabel, "signaturePreview")
        self.assertFalse(reopened_preview.pixmap().isNull())
        reopened.findChild(QPushButton, "clearSignatureButton").click()
        self.assertTrue(reopened_preview.pixmap().isNull())
        reopened.findChild(QPushButton, "saveReportSettingsButton").click()
        self.assertIsNone(self.store.load().signature_png)

    def test_invalid_signature_displays_error_and_keeps_selected_image(self):
        source = self.root / "signature.png"
        image = QImage(80, 24, QImage.Format.Format_RGB32)
        image.fill(0xFF18254A)
        self.assertTrue(image.save(str(source)))
        invalid = self.root / "invalid.png"
        invalid.write_bytes(b"Invalid image.")
        dialog = self.open_dialog()
        choose = dialog.findChild(QPushButton, "chooseSignatureButton")
        preview = dialog.findChild(QLabel, "signaturePreview")
        error = dialog.findChild(QLabel, "reportSettingsError")

        with patch("coughlens.settings_dialog.QFileDialog.getOpenFileName",
                   side_effect=[(str(source), ""), (str(invalid), "")]):
            choose.click()
            previous = preview.pixmap().toImage()
            self.assertFalse(previous.isNull())
            choose.click()

        self.assertTrue(error.isVisible())
        self.assertIn("signature image", error.text().lower())
        self.assertEqual(preview.pixmap().toImage(), previous)

    def test_malformed_settings_are_preserved_until_explicit_replacement(self):
        self.path.parent.mkdir()
        original = b"{broken json"
        self.path.write_bytes(original)
        dialog = self.open_dialog()
        error = dialog.findChild(QLabel, "reportSettingsLoadError")
        self.assertTrue(error.isVisible())
        self.assertIn("replace", error.text().lower())
        self.assertEqual(self.path.read_bytes(), original)
        dialog.findChild(QPushButton, "cancelReportSettingsButton").click()
        self.assertEqual(self.path.read_bytes(), original)

        reopened = self.open_dialog()
        reopened.findChild(QLineEdit, "doctorName").setText("New value")
        reopened.findChild(QPushButton, "saveReportSettingsButton").click()

        self.assertEqual(reopened.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.store.load().doctor_name, "New value")

    def test_transient_read_error_offers_retry_without_overwrite(self):
        self.path.mkdir(parents=True)
        dialog = self.open_dialog()
        save = dialog.findChild(QPushButton, "saveReportSettingsButton")
        retry = dialog.findChild(QPushButton, "retryReportSettingsButton")
        error = dialog.findChild(QLabel, "reportSettingsLoadError")
        self.assertTrue(error.isVisible())
        self.assertFalse(save.isEnabled())
        self.assertTrue(retry.isVisible())
        self.path.rmdir()
        self.store.save(ReportSettings(verified_by="Recovered value"))

        retry.click()

        self.assertFalse(error.isVisible())
        self.assertTrue(save.isEnabled())
        self.assertEqual(dialog.findChild(QLineEdit, "verifiedBy").text(), "Recovered value")

    def test_save_failure_keeps_dialog_and_edits_open_for_retry(self):
        dialog = self.open_dialog()
        self.path.parent.write_bytes(b"Blocks directory creation.")
        save = dialog.findChild(QPushButton, "saveReportSettingsButton")
        field = dialog.findChild(QLineEdit, "laboratoryName")
        field.setText("Example Laboratory")

        save.click()

        error = dialog.findChild(QLabel, "reportSettingsError")
        self.assertTrue(dialog.isVisible())
        self.assertTrue(error.isVisible())
        self.assertIn("save", error.text().lower())
        self.assertEqual(field.text(), "Example Laboratory")
        self.path.parent.unlink()
        save.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(self.store.load().laboratory_name, "Example Laboratory")


if __name__ == "__main__":
    unittest.main()
