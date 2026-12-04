"""! Browse the locally stored acoustic session reports in a native Qt dialog."""

from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QColor, QPageLayout, QPageSize
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from .report import ReportStore, copy_report_pdf
from .report_preview import PdfPagePreview, print_pdf_page, render_pdf_page


_PREVIEW_DPI = 144
_STYLE = """
#reportHistory { background: #111e29; }
#reportHistory QLabel { color: #c2d2da; }
#reportHistoryList, #reportPreview, #reportPreviewStatus {
    background: #0a121a; color: #c2d2da; border: 1px solid #365162; border-radius: 6px;
}
#reportHistoryList::item { padding: 8px; }
#reportHistoryList::item:selected { background: #2b5661; color: #ebf5f7; }
#reportHistorySplitter::handle { background: #111e29; }
#reportHistorySplitter::handle:hover { background: #365162; }
#reportHistory QPushButton, #reportHistory QComboBox {
    background: #192c3a; color: #ebf5f7; border: 1px solid #365162; border-radius: 6px;
    padding: 6px 9px; min-height: 20px;
}
#reportHistory QPushButton:hover, #reportHistory QComboBox:hover { border-color: #8cb8fe; }
#reportHistory QPushButton:disabled, #reportHistory QComboBox:disabled { color: #8497a5; }
#reportHistory QComboBox QAbstractItemView { background: #192c3a; color: #ebf5f7; }
"""


class ReportHistoryDialog(QDialog):
    """! Select and preview a saved PDF, print the page, or save an exact copy."""

    def __init__(self, store: ReportStore, parent=None):
        """! Open a history view backed by the supplied report store.

        @param store Directory-backed list of completed sessions.
        @param parent Optional Qt owner of this dialog.
        """
        super().__init__(parent)
        self.setObjectName("reportHistory")
        self.setWindowTitle("CoughLens Report History")
        self.setMinimumSize(640, 440)
        available = self.screen().availableGeometry()
        self.resize(min(900, available.width() - 32), min(720, available.height() - 48))
        self.setStyleSheet(_STYLE)
        self._selected_path: Path | None = None

        self._reports = QListWidget()
        self._reports.setObjectName("reportHistoryList")
        self._reports.setAccessibleName("Saved reports by session start")
        reports_pane = QWidget()
        reports_layout = QVBoxLayout(reports_pane)
        reports_layout.setContentsMargins(0, 0, 0, 0)
        reports_heading = QLabel("Session start (local time)")
        reports_layout.addWidget(reports_heading)
        reports_layout.addWidget(self._reports)

        self._zoom = QComboBox()
        self._zoom.setObjectName("reportPreviewZoom")
        self._zoom.setAccessibleName("Preview zoom")
        self._zoom.addItem("Fit page", None)
        for percent in (100, 125, 150, 200):
            self._zoom.addItem(f"{percent}%", percent / 100)
        preview_heading = QHBoxLayout()
        preview_heading.addWidget(QLabel("A4 preview"))
        preview_heading.addStretch()
        preview_heading.addWidget(self._zoom)

        self._preview = PdfPagePreview()
        self._preview.setObjectName("reportPreview")
        self._preview.setBackgroundBrush(QColor("#0a121a"))
        self._empty_preview = QLabel("Completed session reports will appear here.")
        self._empty_preview.setObjectName("reportPreviewStatus")
        self._empty_preview.setContentsMargins(20, 20, 20, 20)
        self._empty_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_preview.setTextFormat(Qt.TextFormat.PlainText)
        self._empty_preview.setWordWrap(True)
        self._page_stack = QStackedWidget()
        self._page_stack.addWidget(self._empty_preview)
        self._page_stack.addWidget(self._preview)

        preview_pane = QWidget()
        preview_layout = QVBoxLayout(preview_pane)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addLayout(preview_heading)
        preview_layout.addWidget(self._page_stack, 1)
        reports_layout.setSpacing(preview_layout.spacing())

        splitter = QSplitter()
        splitter.setObjectName("reportHistorySplitter")
        splitter.setHandleWidth(9)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(reports_pane)
        splitter.addWidget(preview_pane)
        splitter.setSizes([218, 638])
        splitter.setStretchFactor(1, 1)

        self._feedback = QLabel()
        self._feedback.setTextFormat(Qt.TextFormat.PlainText)
        self._feedback.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self._print = buttons.addButton("Print…", QDialogButtonBox.ButtonRole.ActionRole)
        self._print.setObjectName("printReportButton")
        self._save = buttons.addButton("Save as PDF…", QDialogButtonBox.ButtonRole.ActionRole)
        self._save.setObjectName("saveReportCopyButton")

        footer = QHBoxLayout()
        footer.addWidget(self._feedback, 1)
        footer.addWidget(buttons)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(splitter, 1)
        layout.addLayout(footer)
        self._zoom.ensurePolished()
        reports_heading.setMinimumHeight(self._zoom.sizeHint().height())

        self._reports.currentItemChanged.connect(self._select_report)
        self._zoom.currentIndexChanged.connect(lambda _index: self._preview.set_zoom(self._zoom.currentData()))
        self._print.clicked.connect(self._print_report)
        self._save.clicked.connect(self._save_copy)
        buttons.rejected.connect(self.reject)
        self._set_document_actions(False)

        try:
            reports = store.list_reports()
        except OSError as error:
            self._empty_preview.setText(f"Could not open report history.\n{error}")
            return
        for report in reports:
            local_start = report.started_at.astimezone()
            item = QListWidgetItem(local_start.strftime("%d %b %Y, %H:%M:%S"))
            item.setToolTip(local_start.isoformat(sep=" ", timespec="microseconds"))
            item.setData(Qt.ItemDataRole.UserRole, report.path)
            self._reports.addItem(item)
        if reports:
            self._reports.setCurrentRow(0)
            self._reports.setFocus()

    def _set_document_actions(self, available: bool) -> None:
        self._zoom.setEnabled(available)
        self._print.setEnabled(available)
        self._save.setEnabled(available)

    def _select_report(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self._selected_path = None
        self._set_document_actions(False)
        self._feedback.clear()
        self._feedback.setToolTip("")
        path = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        if path is None:
            self._empty_preview.setText("Select a session to preview its report.")
            self._page_stack.setCurrentWidget(self._empty_preview)
            return
        try:
            image = render_pdf_page(path, dpi=_PREVIEW_DPI)
        except Exception as error:
            self._empty_preview.setText(f"Could not preview the selected report.\n{error}")
            self._page_stack.setCurrentWidget(self._empty_preview)
            return
        self._selected_path = path
        self._page_stack.setCurrentWidget(self._preview)
        self._preview.set_page(image, dpi=_PREVIEW_DPI)
        self._set_document_actions(True)

    def _print_report(self) -> None:
        path = self._selected_path
        if path is None:
            return
        self._feedback.setToolTip("")
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if not printer.isValid() or printer.outputFormat() != QPrinter.OutputFormat.NativeFormat:
            self._feedback.setText("No system printer is available.")
            return
        printer.setDocName("CoughLens Session Report")
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        printer.setPageOrientation(QPageLayout.Orientation.Portrait)
        dialog = QPrintDialog(printer, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        if not accepted:
            return
        try:
            print_pdf_page(path, printer)
        except Exception as error:
            self._feedback.setText(f"Could not print the report. {error}")
        else:
            self._feedback.setText("Report sent to the printer.")

    def _save_copy(self) -> None:
        source = self._selected_path
        if source is None:
            return
        self._feedback.setToolTip("")
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        dialog = QFileDialog(self, "Save Session Report as PDF", documents, "PDF files (*.pdf)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setDefaultSuffix("pdf")
        started_at = self._reports.currentItem().text().replace(":", "").replace(",", "")
        dialog.selectFile(f"CoughLens session {started_at}.pdf")
        try:
            while dialog.exec() == QDialog.DialogCode.Accepted:
                destination = Path(dialog.selectedFiles()[0])
                if destination.suffix.lower() == ".pdf":
                    break
                dialog.setWindowTitle("Confirm PDF File Name")
                dialog.selectFile(str(destination.with_suffix(".pdf")))
            else:
                return
        finally:
            dialog.deleteLater()
        try:
            saved = copy_report_pdf(source, destination)
        except OSError as error:
            self._feedback.setText(f"Could not save the PDF. {error}")
        else:
            self._feedback.setText("PDF copy saved.")
            self._feedback.setToolTip(str(saved))
