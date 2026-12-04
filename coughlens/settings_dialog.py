"""! Edit the details included on new CoughLens PDF reports."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .report_reference import AcousticReferenceRanges
from .report_settings import (
    MAX_REPORT_NAME_LENGTH,
    MAX_REVIEWER_COMMENT_LENGTH,
    MAX_REVIEWER_COMMENT_LINES,
    ReportSettings,
    ReportSettingsStore,
    load_signature_image,
    validate_reviewer_comment,
)


_STYLE = """
#reportSettings { background: #edf0e8; }
#reportSettings QLabel, #reportSettings QLineEdit, #reportSettings QPushButton,
#reportSettings QDoubleSpinBox, #reportSettings QPlainTextEdit, #reportSettings QTabWidget {
    color: #25372f; font-family: 'Segoe UI'; font-size: 13px;
}
#reportSettings QLabel#reportSettingsHeading { font-size: 24px; font-weight: 700; }
#reportSettings QLabel#reportSettingsIntro { color: #465b4f; }
#reportSettings QLabel[reportField='true'] { font-weight: 600; }
#reportSettingsTabs::pane { background: #f7f9f5; border: 1px solid #b3c3b1; border-radius: 7px; }
#reportSettingsTabs QTabBar::tab {
    background: #e2e9df; color: #465b4f; border: 1px solid #b3c3b1;
    border-top-left-radius: 6px; border-top-right-radius: 6px; padding: 7px 13px;
    margin-right: 4px;
}
#reportSettingsTabs QTabBar::tab:selected { background: #f7f9f5; color: #285c45; font-weight: 600; }
#reportSettings QLineEdit, #reportSettings QPushButton,
#reportSettings QDoubleSpinBox, #reportSettings QPlainTextEdit {
    border: 1px solid #91a68f; border-radius: 7px; padding: 5px 9px; min-height: 21px;
}
#reportSettings QLineEdit, #reportSettings QDoubleSpinBox, #reportSettings QPlainTextEdit {
    background: #ffffff; selection-background-color: #326b51;
}
#reportSettings QPushButton { background: #edf3e8; font-weight: 600; }
#reportSettings QPushButton:hover { background: #fbfdf9; border-color: #648471; }
#reportSettings QLineEdit:focus, #reportSettings QPushButton:focus,
#reportSettings QDoubleSpinBox:focus, #reportSettings QPlainTextEdit:focus { border-color: #326b51; }
#reportSettings QLineEdit:disabled, #reportSettings QPushButton:disabled {
    background: #e2e9df; color: #607164; border-color: #aabaac;
}
#reportSettings QPushButton#saveReportSettingsButton:enabled {
    background: #285c45; color: #f0f9f3; border-color: #285c45;
}
#reportSettings QPushButton#saveReportSettingsButton:hover { background: #347457; }
#reportSettings QPushButton#saveReportSettingsButton:focus { border-color: #9fe0bc; }
#reportSettings QLabel#signaturePreview {
    background: #ffffff; border: 1px solid #b3c3b1; border-radius: 7px; color: #465b4f;
}
#reportSettings QLabel[reportError='true'] {
    background: #f8e6df; border: 1px solid #cfa79a; border-radius: 7px;
    color: #832c26; padding: 8px 10px;
}
"""


class ReportSettingsDialog(QDialog):
    """! Edit report details using an injected store for reading and saving."""

    def __init__(self, store: ReportSettingsStore, parent=None):
        """! Load locally saved details into the dialog without changing the store.

        @param store The location and format adapter for the local report settings.
        @param parent Optional owner of this dialog.
        """
        super().__init__(parent)
        self._store = store
        self._signature_png: bytes | None = None
        self.setObjectName("reportSettings")
        self.setWindowTitle("CoughLens Settings")
        self.setMinimumWidth(500)
        self.setStyleSheet(_STYLE)

        heading = QLabel("Report details")
        heading.setObjectName("reportSettingsHeading")
        intro = QLabel("These details are used for new scans. Scan time and duration are recorded automatically.")
        intro.setObjectName("reportSettingsIntro")
        intro.setWordWrap(True)

        self._load_error = self._error_label("reportSettingsLoadError")
        self._retry = QPushButton("Retry &loading")
        self._retry.setObjectName("retryReportSettingsButton")
        self._retry.clicked.connect(self._load)
        self._error = self._error_label("reportSettingsError")

        self._fields = QTabWidget()
        self._fields.setObjectName("reportSettingsTabs")
        identity = QWidget()
        fields_layout = QVBoxLayout(identity)
        fields_layout.setContentsMargins(16, 14, 16, 14)
        fields_layout.setSpacing(10)
        self._add_name_fields(fields_layout)
        self._add_signature_fields(fields_layout)
        fields_layout.addStretch()
        self._fields.addTab(identity, "Details")
        self._references_tab = self._reference_fields()
        self._fields.addTab(self._references_tab, "References and comments")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self._save = buttons.button(QDialogButtonBox.StandardButton.Save)
        self._save.setObjectName("saveReportSettingsButton")
        self._cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        self._cancel.setObjectName("cancelReportSettingsButton")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(heading)
        layout.addWidget(intro)
        layout.addWidget(self._load_error)
        layout.addWidget(self._retry, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._fields, 1)
        layout.addWidget(self._error)
        layout.addWidget(buttons)
        self._load()
        self.resize(540, self.sizeHint().height())

    def _add_name_fields(self, layout: QVBoxLayout) -> None:
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._name_fields: dict[str, QLineEdit] = {}
        for field, object_name, caption in (
            ("patient_name", "patientName", "&Patient name"),
            ("doctor_name", "doctorName", "&Doctor name"),
            ("laboratory_name", "laboratoryName", "La&boratory name"),
            ("verified_by", "verifiedBy", "Checked/&verified by"),
        ):
            editor = QLineEdit()
            editor.setObjectName(object_name)
            editor.setAccessibleName(caption.replace("&", ""))
            editor.setAccessibleDescription(f"Optional. Up to {MAX_REPORT_NAME_LENGTH} characters.")
            label = QLabel(caption)
            label.setProperty("reportField", True)
            label.setBuddy(editor)
            form.addRow(label, editor)
            self._name_fields[field] = editor
        layout.addLayout(form)

    def _reference_fields(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        intro = QLabel(
            "These ranges describe the share of the recording flagged as cough-like. "
            "A value of 0% is reported as no cough-like audio detected."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        self._very_little_max = self._percent_field("veryLittleMaxPercent", "Very little flagged audio up to")
        self._little_max = self._percent_field("littleMaxPercent", "Little flagged audio up to")
        for editor in (self._very_little_max, self._little_max):
            label = QLabel(editor.accessibleName())
            label.setProperty("reportField", True)
            label.setBuddy(editor)
            form.addRow(label, editor)
        layout.addLayout(form)

        high = QLabel("Coverage above the upper boundary is reported as more flagged audio.")
        high.setWordWrap(True)
        layout.addWidget(high)

        comment_label = QLabel("Reviewer comment (optional)")
        comment_label.setProperty("reportField", True)
        layout.addWidget(comment_label)
        self._reviewer_comment = QPlainTextEdit()
        self._reviewer_comment.setObjectName("reviewerComment")
        self._reviewer_comment.setAccessibleName(comment_label.text())
        self._reviewer_comment.setPlaceholderText("Add a note to the report")
        self._reviewer_comment.setMaximumHeight(88)
        self._reviewer_comment.setTabChangesFocus(True)
        layout.addWidget(self._reviewer_comment)
        comment_label.setBuddy(self._reviewer_comment)

        help_text = (
            f"Up to {MAX_REVIEWER_COMMENT_LENGTH} characters and {MAX_REVIEWER_COMMENT_LINES} lines. "
            "Included in each new scan until cleared."
        )
        comment_hint = QLabel(help_text)
        comment_hint.setWordWrap(True)
        self._reviewer_comment.setAccessibleDescription(help_text)
        layout.addWidget(comment_hint)
        layout.addStretch()
        return page

    @staticmethod
    def _percent_field(name: str, label: str) -> QDoubleSpinBox:
        editor = QDoubleSpinBox()
        editor.setObjectName(name)
        editor.setAccessibleName(label)
        editor.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        editor.setMaximumWidth(146)
        editor.setRange(0.01, 99.99)
        editor.setDecimals(2)
        editor.setSuffix("%")
        return editor

    def _add_signature_fields(self, layout: QVBoxLayout) -> None:
        heading = QLabel("Signature image")
        heading.setProperty("reportField", True)
        layout.addWidget(heading)

        self._preview = QLabel()
        self._preview.setObjectName("signaturePreview")
        self._preview.setAccessibleName("Signature image preview")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumHeight(80)
        choose = QPushButton("Choose &image…")
        choose.setObjectName("chooseSignatureButton")
        choose.setToolTip("Choose a PNG or JPEG image")
        choose.clicked.connect(self._choose_signature)
        self._clear = QPushButton("Clea&r image")
        self._clear.setObjectName("clearSignatureButton")
        self._clear.clicked.connect(self._clear_signature)

        actions = QVBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(choose)
        actions.addWidget(self._clear)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._preview, 1)
        row.addLayout(actions)
        layout.addLayout(row)
        self._set_signature(None)

    @staticmethod
    def _error_label(name: str) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setProperty("reportError", True)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.hide()
        return label

    def _load(self) -> None:
        self._load_error.hide()
        self._retry.hide()
        self._fields.setEnabled(True)
        self._save.setEnabled(True)
        self._save.setText("&Save")
        self._save.setDefault(True)
        try:
            settings = self._store.load()
        except ValueError as error:
            self._load_error.setText(
                f"Saved report settings are invalid. Replace settings to save new details.\n{error}"
            )
            self._load_error.show()
            self._save.setText("R&eplace settings")
            self._cancel.setDefault(True)
            settings = ReportSettings()
        except OSError as error:
            self._load_error.setText(f"Could not read report settings. Check access and retry.\n{error}")
            self._load_error.show()
            self._fields.setEnabled(False)
            self._save.setEnabled(False)
            self._retry.show()
            self._retry.setFocus()
            return

        for name, editor in self._name_fields.items():
            editor.setText(getattr(settings, name))
        self._very_little_max.setValue(settings.reference_ranges.very_little_max_percent)
        self._little_max.setValue(settings.reference_ranges.little_max_percent)
        self._reviewer_comment.setPlainText(settings.reviewer_comment)
        self._set_signature(settings.signature_png)
        self._name_fields["patient_name"].setFocus()

    def _choose_signature(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Choose signature image", "", "Image files (*.png *.jpg *.jpeg)",
        )
        if not filename:
            return
        try:
            signature = load_signature_image(filename)
        except (OSError, ValueError) as error:
            self._error.setText(f"Could not load the signature image.\n{error}")
            self._error.show()
            return
        self._set_signature(signature)
        self._error.hide()

    def _clear_signature(self) -> None:
        self._set_signature(None)
        self._error.hide()

    def _set_signature(self, png: bytes | None) -> None:
        self._signature_png = png
        self._clear.setEnabled(png is not None)
        if png is None:
            self._preview.setText("No image selected")
            self._preview.setAccessibleDescription("No image selected")
            return
        pixmap = QPixmap()
        if not pixmap.loadFromData(png):
            self._preview.setText("Preview unavailable")
            self._preview.setAccessibleDescription("Signature image selected. Preview unavailable.")
            return
        self._preview.setPixmap(pixmap.scaled(
            310, 66, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
        ))
        self._preview.setAccessibleDescription("Signature image selected")

    def accept(self) -> None:
        """! Persist the draft and close only after the write succeeds."""
        if not self._save.isEnabled():
            return
        try:
            reference_ranges = AcousticReferenceRanges(self._very_little_max.value(), self._little_max.value())
            reviewer_comment = validate_reviewer_comment(self._reviewer_comment.toPlainText())
        except ValueError as error:
            self._fields.setCurrentWidget(self._references_tab)
            self._error.setText(str(error))
            self._error.show()
            return
        try:
            settings = ReportSettings(
                signature_png=self._signature_png,
                reference_ranges=reference_ranges,
                reviewer_comment=reviewer_comment,
                **{name: editor.text() for name, editor in self._name_fields.items()},
            )
            self._store.save(settings)
        except (OSError, ValueError) as error:
            self._error.setText(f"Could not save report settings.\n{error}")
            self._error.show()
            return
        super().accept()
