"""Native report selection, preview and export checks."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pypdfium2
from PySide6.QtGui import QImage, QPageSize
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QLabel, QListWidget, QPushButton

from coughlens.report import ReportStore
from coughlens.report_history import ReportHistoryDialog
from coughlens.report_preview import PdfPagePreview, print_pdf_page, render_pdf_page
from coughlens.session import SessionReport


class ReportHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.store = ReportStore(self.directory / "reports")
        self.report = SessionReport(
            source="Local replay",
            started_at=datetime(2026, 12, 4, 9, 15, tzinfo=timezone.utc),
            duration_seconds=3.5,
            model_name="YAMNet",
            threshold=0.5,
            state="Complete",
            latest_score=0.125,
            peak_score=0.625,
            event_count=2,
            trend=((0.975, 0.625), (3.5, 0.125)),
        )

    def open_history(self):
        history = ReportHistoryDialog(self.store)
        self.addCleanup(history.close)
        history.show()
        self.app.processEvents()
        return history

    def test_empty_history_disables_document_actions(self):
        history = self.open_history()
        reports = history.findChild(QListWidget, "reportHistoryList")
        status = history.findChild(QLabel, "reportPreviewStatus")
        self.assertEqual(reports.count(), 0)
        self.assertIn("Completed session reports", status.text())
        self.assertFalse(history.findChild(QPushButton, "printReportButton").isEnabled())
        self.assertFalse(history.findChild(QPushButton, "saveReportCopyButton").isEnabled())

    def test_selecting_a_session_previews_the_saved_page_and_can_zoom(self):
        earlier = self.store.save(self.report)
        later = self.store.save(replace(
            self.report, started_at=self.report.started_at + timedelta(minutes=30), source="Microphone",
        ))
        history = self.open_history()
        reports = history.findChild(QListWidget, "reportHistoryList")
        preview = history.findChild(PdfPagePreview, "reportPreview")
        zoom = history.findChild(QComboBox, "reportPreviewZoom")
        self.assertEqual(reports.count(), 2)
        self.assertEqual(reports.currentRow(), 0)

        def preview_image():
            return preview.scene().items()[0].pixmap().toImage().convertToFormat(QImage.Format.Format_RGB888)

        self.assertEqual(preview_image(), render_pdf_page(later, dpi=144))
        fitted_scale = preview.transform().m11()
        zoom.setCurrentIndex(zoom.findText("200%"))
        self.assertGreater(preview.transform().m11(), fitted_scale)
        reports.setCurrentRow(1)
        self.assertEqual(preview_image(), render_pdf_page(earlier, dpi=144))

    def test_save_as_pdf_copies_the_selected_original(self):
        first = self.store.save(self.report)
        self.store.save(replace(self.report, started_at=self.report.started_at + timedelta(minutes=30)))
        history = self.open_history()
        history.findChild(QListWidget, "reportHistoryList").setCurrentRow(1)
        copy_path = self.directory / "Résumé du rapport.pdf"

        with patch("coughlens.report_history.QFileDialog") as dialog:
            dialog.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog.return_value.selectedFiles.return_value = [str(copy_path)]
            history.findChild(QPushButton, "saveReportCopyButton").click()
            dialog.return_value.setDefaultSuffix.assert_called_once_with("pdf")

        self.assertEqual(copy_path.read_bytes(), first.read_bytes())

    def test_print_renders_the_saved_report_to_a_one_page_a4_device(self):
        source = self.store.save(self.report)
        target = self.directory / "print-output.pdf"
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(target))
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        print_pdf_page(source, printer)

        with pypdfium2.PdfDocument(target) as pdf:
            self.assertEqual(len(pdf), 1)
            width, height = pdf[0].get_size()
        self.assertAlmostEqual(width, 210 * 72 / 25.4, delta=0.5)
        self.assertAlmostEqual(height, 297 * 72 / 25.4, delta=0.5)
        printed = render_pdf_page(target, dpi=72)
        self.assertGreater(
            sum(printed.pixelColor(x, y).lightness() < 200
                for y in range(40, 795, 3) for x in range(40, 555, 3)),
            300,
        )
