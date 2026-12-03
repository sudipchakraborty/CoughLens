"""! Render an acoustic session snapshot to a local PDF."""

from bisect import bisect_right
from functools import lru_cache
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFError
from reportlab.pdfgen.canvas import Canvas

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


def export_session_pdf(report: SessionReport, destination: str | Path) -> Path:
    """! Write a single-page acoustic session report to a local destination.

    @param report Immutable session metadata, scores, and recent trend points.
    @param destination File path selected by the caller.
    @return The path of the exported PDF.
    @throws OSError If the file cannot be written or replaced.
    """
    path = Path(destination).expanduser()
    with NamedTemporaryFile(dir=path.parent, prefix=".coughlens-", suffix=".pdf", delete=False) as temporary:
        temporary_path = Path(temporary.name)

    try:
        page = Canvas(str(temporary_path), pagesize=A4, pageCompression=1)
        page.setTitle("CoughLens Session Report")
        page.setAuthor("CoughLens")
        page.setSubject("Acoustic cough detection session")
        _draw_report(page, report)
        page.showPage()
        page.save()
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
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


def _field(page, label, value, x, y, width):
    _caption(page, label, x, y)
    font, text = _label_style(" ".join(value.split()))
    size = 11
    if pdfmetrics.stringWidth(text, font, size) > width:
        cut = bisect_right(range(len(text)), width, key=lambda length: pdfmetrics.stringWidth(text[:length] + "...", font, size)) - 1
        text = text[:max(0, cut)].rstrip() + "..."
    _text(page, text, x, y - 17, size, font=font)


def _draw_report(page: Canvas, report: SessionReport):
    width = _RIGHT - _MARGIN
    _text(page, "COUGHLENS", _MARGIN, 791, 10, font="Helvetica-Bold", color=_TREND)
    _text(page, "Session report", _MARGIN, 752, 31, font="Helvetica-Bold")
    _text(page, "Acoustic cough detection", _MARGIN, 730, 12, color=_MUTED)
    _field(page, "SESSION STATUS", report.state, _RIGHT - 133, 782, 133)
    _rule(page, 711)

    _field(page, "AUDIO SOURCE", report.source, _MARGIN, 690, width)
    column = _MARGIN + width / 2 + 10
    offset = report.started_at.strftime("%z")
    zone = f"UTC{offset[:3]}:{offset[3:]}" if offset else "local time"
    date = report.started_at.strftime("%d %b %Y, %H:%M:%S")
    _field(page, "SESSION START", f"{date} {zone}", _MARGIN, 645, column - _MARGIN - 16)
    _field(page, "MODEL", report.model_name, column, 645, _RIGHT - column)
    duration_precision = 3 if report.duration_seconds < 1 else 2
    duration = f"{report.duration_seconds:,.{duration_precision}f} s"
    _field(page, "ANALYZED DURATION", duration, _MARGIN, 605, column - _MARGIN - 16)
    _field(page, "EVENT THRESHOLD", f"{report.threshold:.1%}", column, 605, _RIGHT - column)

    card_width = (width - 24) / 3
    metrics = (
        ("LATEST COUGH SCORE", f"{report.latest_score:.1%}"),
        ("PEAK COUGH SCORE", f"{report.peak_score:.1%}"),
        ("DETECTED EVENTS", f"{report.event_count:,}"),
    )
    for index, (label, value) in enumerate(metrics):
        x = _MARGIN + index * (card_width + 12)
        page.setFillColor(_PANEL)
        page.roundRect(x, 492, card_width, 67, 8, stroke=0, fill=1)
        _caption(page, label, x + 13, 539)
        _text(page, value, x + 13, 509, 24, font="Helvetica-Bold", color=_TREND)

    _text(page, "Recent cough-score trend", _MARGIN, 453, 17, font="Helvetica-Bold")
    trend_caption = f"Latest {REPORT_TREND_SECONDS:g} seconds or less. Summary values cover the full session."
    _text(page, trend_caption, _MARGIN, 433, 10, color=_MUTED)
    _draw_trend(page, report)

    _rule(page, 150)
    _caption(page, "HOW TO READ THIS REPORT", _MARGIN, 126)
    _text(page, "The score describes how strongly the model matched a cough-like sound.", _MARGIN, 106, 10, color=_MUTED)
    _text(page, "For acoustic detection only. Infant calibration and clinical validation are unverified.", _MARGIN, 89, 10, color=_MUTED)
    _rule(page, 60)
    _text(page, "CoughLens", _MARGIN, 38, 9, font="Helvetica-Bold", color=_MUTED)
    page.drawRightString(_RIGHT, 38, "1 / 1")


def _draw_trend(page: Canvas, report: SessionReport):
    left, right = _MARGIN + 43, _RIGHT - 18
    bottom, top = 247, 409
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
    page.drawCentredString((left + right) / 2, 211, "Seconds since session started")
    page.setStrokeColor(_TREND)
    page.line(left, 185, left + 20, 185)
    _text(page, "Cough score", left + 27, 182, 9, color=_MUTED)
    threshold_x = left + 124
    page.setStrokeColor(_THRESHOLD)
    page.setDash(4, 3)
    page.line(threshold_x, 185, threshold_x + 20, 185)
    page.setDash()
    _text(page, f"Event threshold ({report.threshold:.1%})", threshold_x + 27, 182, 9, color=_MUTED)
