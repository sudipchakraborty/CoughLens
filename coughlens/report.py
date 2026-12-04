"""! Export and store acoustic session snapshots as local A4 PDFs."""

from bisect import bisect_right
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import re
from shutil import copyfile
from tempfile import NamedTemporaryFile
from uuid import uuid4

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.pdfgen.canvas import Canvas

from .report_settings import ReportSettings, validate_reviewer_comment
from .session import REPORT_TREND_SECONDS, SessionReport


_PAGE_WIDTH, _PAGE_HEIGHT = A4
_MARGIN = 46.0
_RIGHT = _PAGE_WIDTH - _MARGIN
_INK = HexColor("#183345")
_MUTED = HexColor("#4F6471")
_RULE = HexColor("#D6E1E6")
_PANEL = HexColor("#F0F6F8")
_TREND = HexColor("#116D66")
_THRESHOLD = HexColor("#95551E")
_FIELD_GUTTER = 20
_NOT_PROVIDED = "Not provided"
_REPORT_ASSET_PATTERN = re.compile(r"CoughLens-session-([0-9]{8}T[0-9]{12}Z)-[a-f0-9]{32}\.pdf")
_REPORT_DATE_FORMAT = "%Y%m%dT%H%M%S%fZ"
_BREATHING_GUIDANCE_URL = "https://www.nhs.uk/conditions/bronchiolitis/"
_COMMENT_LEADING = 11


@dataclass(frozen=True, slots=True)
class StoredReport:
    """! A persisted PDF with its original session start time in UTC."""

    path: Path
    started_at: datetime


class ReportStore:
    """! Store completed report snapshots in a caller-selected local folder."""

    def __init__(self, directory: str | Path):
        """! Bind the report store to a directory created on the first save."""
        self.directory = Path(directory).expanduser()

    def save(self, report: SessionReport) -> Path:
        """! Persist a new report under a timestamped filename and return its path.

        @param report Completed session snapshot.
        @return The path of the new PDF.
        @throws OSError If the directory or report cannot be written.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = report.started_at.astimezone(timezone.utc).strftime(_REPORT_DATE_FORMAT)
        path = self.directory / f"CoughLens-session-{stamp}-{uuid4().hex}.pdf"
        return export_session_pdf(report, path)

    def list_reports(self) -> list[StoredReport]:
        """! Discover saved reports, newest session first, without reading their contents."""
        reports = []
        try:
            paths = list(self.directory.iterdir())
        except FileNotFoundError:
            return reports
        for path in paths:
            match = _REPORT_ASSET_PATTERN.fullmatch(path.name)
            if match is None or not path.is_file():
                continue
            try:
                started_at = datetime.strptime(match[1], _REPORT_DATE_FORMAT).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            reports.append(StoredReport(path, started_at))
        return sorted(reports, key=lambda report: (report.started_at, report.path.name), reverse=True)


@contextmanager
def _atomic_pdf_path(path: Path):
    with NamedTemporaryFile(dir=path.parent, prefix=".coughlens-", suffix=".pdf", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        yield temporary_path
        with temporary_path.open("r+b") as written:
            os.fsync(written.fileno())
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def export_session_pdf(report: SessionReport, destination: str | Path) -> Path:
    """! Write a single-page acoustic session report to a local destination.

    @param report Immutable session metadata, report settings, scores, and recent trend points.
    @param destination File path selected by the caller.
    @return The path of the exported PDF.
    @throws OSError If the file cannot be written or replaced.
    """
    path = Path(destination).expanduser()
    with _atomic_pdf_path(path) as temporary_path:
        page = Canvas(str(temporary_path), pagesize=A4, pageCompression=1)
        page.setTitle("CoughLens Session Report")
        page.setAuthor("CoughLens")
        page.setSubject("Acoustic cough detection session")
        _draw_report(page, report)
        page.showPage()
        page.save()
    return path


def copy_report_pdf(source: str | Path, destination: str | Path) -> Path:
    """! Save the original PDF bytes to a caller-selected destination atomically.

    @param source The stored PDF to copy.
    @param destination The output PDF path.
    @return The path of the copied PDF.
    @throws OSError If the file cannot be copied or replaced.
    """
    path = Path(destination).expanduser()
    with _atomic_pdf_path(path) as temporary_path:
        copyfile(Path(source).expanduser(), temporary_path)
    return path


def _text(page, value, x, y, size=11, *, font="Helvetica", color=_INK):
    page.setFont(font, size)
    page.setFillColor(color)
    page.drawString(x, y, value)


def _caption(page, value, x, y):
    _text(page, value, x, y, 9, font="Helvetica-Bold", color=_MUTED)


def _rule(page, y):
    page.setStrokeColor(_RULE)
    page.setLineWidth(0.7)
    page.line(_MARGIN, y, _RIGHT, y)


@lru_cache(maxsize=12)
def _load_label_font(path: Path) -> tuple[str, dict[int, int]] | None:
    if not path.is_file():
        return None
    name = f"Source-{path.stem}"
    try:
        font = TTFont(name, str(path))
    except (OSError, TTFError):
        return None
    pdfmetrics.registerFont(font)
    return name, font.face.charToGlyph


def _label_style(text: str) -> tuple[str, str]:
    if text.encode("cp1252", "replace").decode("cp1252") == text:
        return "Helvetica", text

    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    font_paths = (
        fonts / "segoeui.ttf",
        fonts / "Nirmala.ttc",
        fonts / "msyh.ttc",
        fonts / "msgothic.ttc",
        fonts / "malgun.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    )
    best_name = "Helvetica"
    best_text = text.encode("cp1252", "replace").decode("cp1252")
    best_coverage = sum(original == rendered for original, rendered in zip(text, best_text))
    for path in font_paths:
        loaded = _load_label_font(path)
        if loaded is None:
            continue
        name, glyphs = loaded
        coverage = sum(bool(glyphs.get(ord(char))) for char in text)
        if coverage > best_coverage:
            best_name = name
            best_text = "".join(char if glyphs.get(ord(char)) else "?" for char in text)
            best_coverage = coverage
        if coverage == len(text):
            break
    return best_name, best_text


def _field(page, label, value, x, y, width, *, wrap=False):
    """! Draw a labeled value within its column, with an optional second line."""
    _caption(page, label, x, y)
    font, text = _label_style(" ".join(value.split()))
    size = 11

    def text_width(line):
        return pdfmetrics.stringWidth(line, font, size)

    baseline = y - 17
    if wrap and text_width(text) > width:
        cut = bisect_right(range(len(text)), width, key=lambda length: text_width(text[:length])) - 1
        word_end = text.rfind(" ", 0, cut + 1)
        if word_end > 0:
            cut = word_end
        _text(page, text[:cut], x, baseline, size, font=font)
        text = text[cut:].lstrip()
        baseline -= 13
    if text_width(text) > width:
        cut = bisect_right(range(len(text)), width, key=lambda length: text_width(text[:length] + "...")) - 1
        text = text[:max(0, cut)].rstrip() + "..."
    _text(page, text, x, baseline, size, font=font)


def _draw_report_details(page: Canvas, report: SessionReport):
    """! Lay out the saved identity fields and measured scan details."""
    width = _RIGHT - _MARGIN
    column_width = (width - _FIELD_GUTTER) / 2
    second_column = _RIGHT - column_width
    settings = report.settings

    _field(page, "PATIENT NAME", settings.patient_name or _NOT_PROVIDED, _MARGIN, 703, column_width, wrap=True)
    _field(page, "DOCTOR NAME", settings.doctor_name or _NOT_PROVIDED, second_column, 703, column_width, wrap=True)
    _field(page, "LABORATORY NAME", settings.laboratory_name or _NOT_PROVIDED, _MARGIN, 662, column_width, wrap=True)

    offset = report.started_at.strftime("%z")
    zone = f"UTC{offset[:3]}:{offset[3:]}" if offset else "local time"
    date = report.started_at.strftime("%d %b %Y, %H:%M:%S")
    _field(page, "SCAN TIME", f"{date} {zone}", second_column, 662, column_width)
    _field(page, "AUDIO SOURCE", report.source, _MARGIN, 621, width)

    duration_precision = 3 if report.duration_seconds < 1 else 2
    duration = f"{report.duration_seconds:,.{duration_precision}f} s"
    fields = (
        ("SCAN DURATION", duration),
        ("MODEL", report.model_name),
        ("EVENT THRESHOLD", f"{report.threshold:.1%}"),
    )
    column_width = (width - 2 * _FIELD_GUTTER) / 3
    for index, (label, value) in enumerate(fields):
        field_x = _MARGIN + index * (column_width + _FIELD_GUTTER)
        _field(page, label, value, field_x, 584, column_width)


def _draw_verification(page: Canvas, settings: ReportSettings):
    """! Draw the verifier name and fit the supplied transparent PNG into its field."""
    padding = 12
    left = _MARGIN + padding
    signature_x = (_MARGIN + _RIGHT + _FIELD_GUTTER) / 2
    label_y = 80
    page.setFillColor(_PANEL)
    page.roundRect(_MARGIN, 43, _RIGHT - _MARGIN, 54, 8, stroke=0, fill=1)
    _field(page, "VERIFIED BY", settings.verified_by or _NOT_PROVIDED, left, label_y,
           signature_x - _FIELD_GUTTER - left, wrap=True)

    signature_width = _RIGHT - padding - signature_x
    if settings.signature_png is None:
        _field(page, "SIGNATURE", _NOT_PROVIDED, signature_x, label_y, signature_width)
        return

    _caption(page, "SIGNATURE", signature_x, label_y)
    box_height = 29
    image = ImageReader(BytesIO(settings.signature_png))
    pixel_width, pixel_height = image.getSize()
    scale = min(signature_width / pixel_width, box_height / pixel_height)
    image_height = pixel_height * scale
    image_y = 48 + (box_height - image_height) / 2
    page.drawImage(image, signature_x, image_y, width=pixel_width * scale, height=image_height, mask="auto")


def _comment_lines(comment: str, size: float) -> list[tuple[str, str]]:
    """! Wrap a reviewer note to the page width, including words with no breakpoints."""
    width = _RIGHT - _MARGIN
    lines = []
    for paragraph in comment.strip().splitlines():
        font, text = _label_style(" ".join(paragraph.split()))

        def prefix_width(length):
            return pdfmetrics.stringWidth(text[:length], font, size)

        while prefix_width(len(text)) > width:
            cutoff = bisect_right(range(len(text)), width, key=prefix_width) - 1
            word_end = text.rfind(" ", 0, cutoff + 1)
            if word_end > 0:
                cutoff = word_end
            lines.append((font, text[:cutoff]))
            text = text[cutoff:].lstrip()
        lines.append((font, text))
    return lines


def _draw_reading_notes(page: Canvas, comment: list[tuple[str, str]], comment_size: float, offset: float):
    """! Draw acoustic interpretation, symptom-based guidance and any reviewer comment."""
    _text(page, "Scores represent sound matches. Infant calibration and clinical validation are unverified.",
          _MARGIN, 153 + offset, 9.5, color=_MUTED)
    _text(page, "Medical urgency depends on symptoms and clinical evaluation.",
          _MARGIN, 140 + offset, 10, font="Helvetica-Bold")
    _text(page, "If your baby has trouble breathing, pauses in breathing, or blue or grey lips, seek emergency help.",
          _MARGIN, 127 + offset, 9.5, color=_MUTED)
    source = "NHS guidance on breathing symptoms"
    source_y = 114 + offset
    _text(page, source, _MARGIN, source_y, 9, font="Helvetica-Bold", color=_TREND)
    page.linkURL(_BREATHING_GUIDANCE_URL,
                 (_MARGIN, source_y - 2, _MARGIN + pdfmetrics.stringWidth(source, "Helvetica-Bold", 9), source_y + 8))

    if comment:
        _caption(page, "REVIEWER COMMENT", _MARGIN, 98 + offset)
        for index, (font, text) in enumerate(comment):
            _text(page, text, _MARGIN, 84 + offset - index * _COMMENT_LEADING, comment_size, font=font)


def _draw_report(page: Canvas, report: SessionReport):
    width = _RIGHT - _MARGIN
    _text(page, "COUGHLENS", _MARGIN, _PAGE_HEIGHT - _MARGIN, 10, font="Helvetica-Bold", color=_TREND)
    _text(page, "Session report", _MARGIN, 761, 31, font="Helvetica-Bold")
    _text(page, "Acoustic cough detection", _MARGIN, 737, 12, color=_MUTED)
    _field(page, "SESSION STATUS", report.state, _RIGHT - 133, 790, 133)
    _rule(page, 720)
    _draw_report_details(page, report)

    card_width = (width - 27) / 4
    reference = report.settings.reference_ranges.describe(report.cough_coverage)
    metrics = (
        ("COUGH IN RECORDING", reference.coverage),
        ("LATEST COUGH SCORE", f"{report.latest_score:.1%}"),
        ("PEAK COUGH SCORE", f"{report.peak_score:.1%}"),
        ("DETECTED EVENTS", f"{report.event_count:,}"),
    )
    for index, (label, value) in enumerate(metrics):
        x = _MARGIN + index * (card_width + 9)
        page.setFillColor(_PANEL)
        page.roundRect(x, 484, card_width, 64, 8, stroke=0, fill=1)
        _caption(page, label, x + 8, 529)
        size = 24
        if pdfmetrics.stringWidth(value, "Helvetica-Bold", size) > card_width - 16:
            size = 16
        _text(page, value, x + 8, 499, size, font="Helvetica-Bold", color=_TREND)

    _text(page, "Cough in recording is the share of captured audio in windows at or above the event threshold.",
          _MARGIN, 465, 10, color=_MUTED)

    column_width = (width - _FIELD_GUTTER) / 2
    page.setFillColor(_PANEL)
    page.roundRect(_MARGIN, 422, width, 36, 8, stroke=0, fill=1)
    _field(page, "RECORDING DESCRIPTOR", reference.label, _MARGIN + 10, 449, column_width - 10)
    _field(page, "CONFIGURED REFERENCE INTERVAL", reference.interval, _RIGHT - column_width, 449, column_width - 10)

    _text(page, "Recent cough-score trend", _MARGIN, 405, 17, font="Helvetica-Bold")
    trend_caption = f"Latest {REPORT_TREND_SECONDS:g} seconds or less. Summary values cover the full session."
    _text(page, trend_caption, _MARGIN, 389, 10, color=_MUTED)
    comment_size = 10
    reviewer_comment = validate_reviewer_comment(report.settings.reviewer_comment)
    comment = _comment_lines(reviewer_comment, comment_size)
    while len(comment) > 7:
        comment_size -= 0.5
        comment = _comment_lines(reviewer_comment, comment_size)
    comment_offset = 16 + len(comment) * _COMMENT_LEADING if comment else 0
    _draw_trend(page, report, bottom=222 + comment_offset)

    _draw_reading_notes(page, comment, comment_size, comment_offset)
    _draw_verification(page, report.settings)

    _rule(page, 35)
    _text(page, "CoughLens", _MARGIN, 21, 9, font="Helvetica-Bold", color=_MUTED)
    page.drawRightString(_RIGHT, 21, "1 / 1")


def _draw_trend(page: Canvas, report: SessionReport, *, bottom: float):
    left, right = _MARGIN + 43, _RIGHT - 18
    top = 370
    end = report.duration_seconds
    start = max(0.0, end - REPORT_TREND_SECONDS)
    if end <= start:
        end = start + 1.0
    span = end - start

    # Plot coordinates for timestamps relative to session start and scores in [0, 1].
    def x_at(seconds):
        return left + (seconds - start) * (right - left) / span

    def y_at(score):
        return bottom + score * (top - bottom)

    page.setLineWidth(0.6)
    page.setStrokeColor(_RULE)
    for grade in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = y_at(grade)
        page.line(left, y, right, y)
        page.setFillColor(_MUTED)
        page.setFont("Helvetica", 9)
        page.drawRightString(left - 7, y - 3, f"{grade:.0%}")

    tick_precision = 3 if span < 1.0 else 2 if span < 4.0 else 1 if span < 15.0 else 0
    for index in range(5):
        time = start + index * span / 4
        x = x_at(time)
        page.line(x, bottom, x, top)
        page.drawCentredString(x, bottom - 16, f"{time:,.{tick_precision}f}")

    page.setStrokeColor(_THRESHOLD)
    page.setLineWidth(1)
    page.setDash(4, 3)
    page.line(left, y_at(report.threshold), right, y_at(report.threshold))
    page.setDash()
    points = tuple((x_at(seconds), y_at(score)) for seconds, score in report.trend if start <= seconds <= end)
    if points:
        trace = page.beginPath()
        trace.moveTo(*points[0])
        for point in points[1:]:
            trace.lineTo(*point)
        page.setStrokeColor(_TREND)
        page.setLineWidth(1.65)
        page.drawPath(trace)
        page.setFillColor(_TREND)
        page.circle(*points[-1], 2.6, fill=1, stroke=0)

    page.setFillColor(_MUTED)
    page.drawCentredString((left + right) / 2, bottom - 35, "Seconds since session started")
    legend_y = bottom - 51
    page.setStrokeColor(_TREND)
    page.line(left, legend_y, left + 20, legend_y)
    _text(page, "Cough score", left + 27, legend_y - 3, 9, color=_MUTED)
    threshold_x = left + 124
    page.setStrokeColor(_THRESHOLD)
    page.setDash(4, 3)
    page.line(threshold_x, legend_y, threshold_x + 20, legend_y)
    page.setDash()
    _text(page, f"Event threshold ({report.threshold:.1%})", threshold_x + 27, legend_y - 3, 9, color=_MUTED)
