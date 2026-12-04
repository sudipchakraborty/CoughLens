"""! Render and print a local, single-page PDF through Qt."""

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView


def render_pdf_page(path: str | Path, *, dpi: int) -> QImage:
    """! Open the first page of a local PDF and return an independently owned image.

    @param path The PDF document to render.
    @param dpi Raster resolution in dots per inch.
    @return A Qt image suitable for screen preview or printing.
    @note Use from the Qt thread. PDFium calls cannot overlap across threads.
    """
    from pypdfium2 import PdfDocument

    with PdfDocument(Path(path).expanduser()) as pdf:
        if len(pdf) == 0:
            raise ValueError("This PDF does not contain a page.")
        page = pdf[0]
        bitmap = page.render(scale=dpi / 72, rev_byteorder=True)
        try:
            image = QImage(bitmap.buffer, bitmap.width, bitmap.height, bitmap.stride, QImage.Format.Format_RGB888)
            return image.copy()
        finally:
            bitmap.close()


def print_pdf_page(path: str | Path, printer: QPrinter) -> None:
    """! Center the saved page in the selected printer's printable area.

    @param path The PDF document to print.
    @param printer Configured Qt printer or other QPrinter output device.
    @throws OSError If the print device cannot accept the page.
    """
    if not printer.isValid():
        raise OSError("The selected printer is unavailable.")
    printer.setFullPage(False)
    area = printer.pageRect(QPrinter.Unit.DevicePixel)
    if area.isEmpty():
        raise OSError("The selected printer does not have a printable page.")
    image = render_pdf_page(path, dpi=300)
    size = QSizeF(image.size()).scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
    origin = QPointF((area.width() - size.width()) / 2, (area.height() - size.height()) / 2)
    painter = QPainter()
    if not painter.begin(printer):
        raise OSError("Could not open the selected printer.")
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(origin, size), image)
    finally:
        finished = painter.end()
    if not finished or printer.printerState() in (QPrinter.PrinterState.Aborted, QPrinter.PrinterState.Error):
        raise OSError("The printer could not finish the report.")


class PdfPagePreview(QGraphicsView):
    """! Scroll and scale a rendered PDF page while preserving its proportions."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setAccessibleName("PDF page preview")
        self._page = self.scene().addPixmap(QPixmap())
        self._page.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._zoom: float | None = None
        self._page_dpi = 144
        self.set_zoom(None)

    def set_page(self, image: QImage | None, *, dpi: int = 144) -> None:
        """! Show a rendered page or clear the view when no image is supplied."""
        self._page_dpi = dpi
        self._page.setPixmap(QPixmap.fromImage(image) if image is not None else QPixmap())
        self.setSceneRect(self._page.boundingRect().adjusted(-16, -16, 16, 16))
        self._apply_scale()

    def set_zoom(self, multiplier: float | None) -> None:
        """! Set a zoom factor relative to screen size, or fit the entire page for None."""
        self._zoom = multiplier
        policy = (Qt.ScrollBarPolicy.ScrollBarAlwaysOff if multiplier is None
                  else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(policy)
        self.setVerticalScrollBarPolicy(policy)
        self._apply_scale()

    def resizeEvent(self, event) -> None:
        """! Refine the fit when the preview area changes size."""
        super().resizeEvent(event)
        if self._zoom is None:
            self._apply_scale()

    def _apply_scale(self) -> None:
        self.resetTransform()
        if self._page.pixmap().isNull():
            return
        if self._zoom is None:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        else:
            scale = self._zoom * self.logicalDpiX() / self._page_dpi
            self.scale(scale, scale)
