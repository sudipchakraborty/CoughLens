"""Qt instrument widgets independent of capture, inference, and session storage."""

from collections import deque
from dataclasses import dataclass
from math import ceil, floor, isfinite, log10

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


## @brief Colors shared by painted waveform, numeric display, and meter widgets.
@dataclass(frozen=True)
class InstrumentColors:
    top: str = "#10212f"
    bottom: str = "#091722"
    border: str = "#273e4c"
    grid: str = "#294456"
    minor_grid: str = "#182f3f"
    zero: str = "#45657b"
    text: str = "#a0b8c5"
    lit_digit: str = "#c3f4ff"
    unlit: str = "#263d43"
    normal: str = "#78c99c"
    caution: str = "#f1c377"
    danger: str = "#f9796b"


_DEFAULT_COLORS = InstrumentColors()


## @brief A rolling display of normalized waveform envelopes on an absolute time axis.
class WaveformDisplay(QWidget):
    def __init__(self, *, name: str, empty_text: str, color: str, horizon: int = 8, parent=None):
        super().__init__(parent)
        self.setAccessibleName(name)
        self.setAccessibleDescription(f"Normalized amplitude over the last {horizon} seconds")
        self.setMinimumSize(220, 176)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._horizon = horizon
        self._color = QColor(color)
        self._colors = _DEFAULT_COLORS
        self._empty_text = empty_text
        self._points = deque(maxlen=400 * (horizon + 1))
        self.clear()

    ## @brief Repaint with a new instrument palette and trace color, retaining captured samples.
    def set_display_colors(self, colors: InstrumentColors, trace: str):
        self._colors = colors
        self._color = QColor(trace)
        self.update()

    ## @brief Reset the display to the beginning of a new audio stream.
    def clear(self):
        self._points.clear()
        self._cursor = 0.0
        self._sample_count = 0
        self._sample_rate = 0
        self._offset = 0.0
        self.update()

    ## @brief Append mono samples at their original time resolution using a bounded envelope.
    # @return Elapsed time in seconds at the end of this stream.
    def append(self, samples: np.ndarray, sample_rate: int) -> float:
        if samples.size and sample_rate > 0:
            if self._sample_rate != sample_rate:
                self._offset = self._elapsed()
                self._sample_rate = sample_rate
                self._sample_count = 0
            step = max(1, ceil(sample_rate / 280))
            offsets = np.arange(0, samples.size, step)
            low = np.clip(np.minimum.reduceat(samples, offsets), -1.0, 1.0)
            high = np.clip(np.maximum.reduceat(samples, offsets), -1.0, 1.0)
            times = self._offset + (self._sample_count + offsets) / sample_rate
            self._points.extend(zip(times, low, high))
            self._sample_count += samples.size
            self.update()
        return self._elapsed()

    def _elapsed(self) -> float:
        return self._offset + (self._sample_count / self._sample_rate if self._sample_rate else 0.0)

    ## @brief Set the visible session time shared by all synchronized displays in seconds.
    def set_cursor(self, seconds: float):
        self._cursor = seconds
        oldest = seconds - self._horizon - 0.25
        while len(self._points) > 1 and self._points[1][0] < oldest:
            self._points.popleft()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self._colors
        face = QLinearGradient(0, 0, 0, self.height())
        face.setColorAt(0, QColor(colors.top))
        face.setColorAt(1, QColor(colors.bottom))
        painter.setBrush(face)
        painter.setPen(QPen(QColor(colors.border), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)

        area = QRectF(38, 16, self.width() - 57, self.height() - 43)
        left = max(0.0, self._cursor - self._horizon)
        scale = area.width() / self._horizon
        painter.setFont(QFont("Consolas", 9))
        self._draw_grid(painter, area, left, scale)
        if self._points:
            self._draw_trace(painter, area, left, scale)
        else:
            painter.setFont(QFont("Segoe UI", 10))
            width = painter.fontMetrics().horizontalAdvance(self._empty_text) + 24
            box = QRectF(area.center().x() - width / 2, area.center().y() - 12, width, 24)
            painter.setBrush(QColor(colors.top))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(QColor(colors.text))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._empty_text)

    def _draw_grid(self, painter, area, left, scale):
        colors = self._colors
        painter.setPen(QPen(QColor(colors.grid), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(area)
        for index in range(1, 8):
            y = area.top() + area.height() * index / 8
            color = colors.zero if index == 4 else colors.grid if index % 2 == 0 else colors.minor_grid
            painter.setPen(QPen(QColor(color), 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        first_tick = ceil(left * 2)
        last_tick = floor((left + self._horizon) * 2)
        for index in range(first_tick, last_tick + 1):
            x = area.left() + (index / 2 - left) * scale
            major = index % 4 == 0
            painter.setPen(QPen(QColor(colors.grid if major else colors.minor_grid), 1))
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            if major:
                painter.setPen(QColor(colors.text))
                label_left = max(4.0, min(x - 24, self.width() - 50))
                painter.drawText(QRectF(label_left, area.bottom() + 4, 48, 16),
                                 Qt.AlignmentFlag.AlignCenter, f"{index // 2} s")
        painter.setPen(QColor(colors.text))
        for index, text in enumerate(("+1", "0", "−1")):
            y = area.top() + area.height() * index / 2
            painter.drawText(QRectF(3, y - 8, 28, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)

    def _draw_trace(self, painter, area, left, scale):
        painter.save()
        painter.setClipRect(area)
        center = area.center().y()
        amplitude = area.height() / 2
        line = QPainterPath()
        envelope = QPainterPath()
        for timestamp, low, high in self._points:
            x = area.left() + (timestamp - left) * scale
            top = center - float(high) * amplitude
            bottom = center - float(low) * amplitude
            if line.elementCount() == 0:
                line.moveTo(x, (top + bottom) / 2)
            else:
                line.lineTo(x, (top + bottom) / 2)
            envelope.moveTo(x, top)
            envelope.lineTo(x, bottom)
        envelope_color = QColor(self._color)
        envelope_color.setAlpha(155)
        painter.setPen(QPen(envelope_color, 1.0))
        painter.drawPath(envelope)
        painter.setPen(QPen(self._color, 1.25, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(line)
        if line.elementCount() == 1:
            painter.drawPoint(line.currentPosition())
        painter.restore()


_DIGITS = {
    "0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg",
    "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg",
    " ": "", "-": "g", "—": "g",
}
_SEGMENTS = {
    "a": (4, 2.6, 15), "g": (4, 21.5, 15), "d": (4, 40.4, 15),
    "f": (2.5, 4.2, 16), "b": (20.5, 4.2, 16),
    "e": (2.5, 23.1, 16), "c": (20.5, 23.1, 16),
}
_GLYPH_WIDTHS = {":": 8, ".": 6, "%": 15}


def _segment(x: float, y: float, length: float, vertical: bool) -> QPolygonF:
    tips = ((0, 0), (2, -1.8), (length - 2, -1.8), (length, 0), (length - 2, 1.8), (2, 1.8))
    if vertical:
        return QPolygonF([QPointF(x + v, y + u) for u, v in tips])
    return QPolygonF([QPointF(x + u, y + v) for u, v in tips])


## @brief A drop-in digital readout for elapsed time or percentages with accessible text.
class SevenSegmentDisplay(QLabel):
    def __init__(self, name: str, *, placeholder: str, parent=None):
        super().__init__(parent)
        self._placeholder = placeholder
        self._colors = _DEFAULT_COLORS
        self.setAccessibleName(name)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumSize(112, 59)
        self.setText("—")

    def sizeHint(self) -> QSize:
        return QSize(152, 64)

    ## @brief Repaint the seven-segment face without changing the current value.
    def set_display_colors(self, colors: InstrumentColors):
        self._colors = colors
        self.update()

    ## @brief Set the visible readout and its screen reader value.
    # @param text A value composed of digits and optional separators, or an unavailable marker.
    def setText(self, text: str):
        super().setText(text)
        self.setAccessibleDescription("No measurement" if text == "—" else text)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self._colors
        face = QLinearGradient(0, 0, 0, self.height())
        face.setColorAt(0, QColor(colors.top))
        face.setColorAt(1, QColor(colors.bottom))
        painter.setBrush(face)
        painter.setPen(QPen(QColor(colors.border), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)

        text = self.text()
        glyphs = text.rjust(len(self._placeholder)) if text != "—" else self._placeholder
        span = sum(_GLYPH_WIDTHS.get(glyph, 25) for glyph in glyphs)
        scale = min((self.width() - 15) / span, (self.height() - 14) / 43)
        painter.translate((self.width() - span * scale) / 2, (self.height() - 43 * scale) / 2)
        painter.scale(scale, scale)
        painter.setPen(Qt.PenStyle.NoPen)
        lit = QColor(colors.lit_digit)
        dim = QColor(colors.unlit)
        visible = text != "—"
        for glyph in glyphs:
            if glyph in _DIGITS:
                for key, (x, y, length) in _SEGMENTS.items():
                    painter.setBrush(lit if visible and key in _DIGITS[glyph] else dim)
                    painter.drawPolygon(_segment(x, y, length, key in "bcef"))
            else:
                color = lit if visible else dim
                self._draw_symbol(painter, glyph, color)
            painter.translate(_GLYPH_WIDTHS.get(glyph, 25), 0)
        if not visible:
            painter.resetTransform()
            painter.setPen(QPen(lit, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            center = QRectF(self.rect()).center()
            painter.drawLine(QPointF(center.x() - 5, center.y()), QPointF(center.x() + 5, center.y()))

    def _draw_symbol(self, painter, glyph, color):
        painter.setBrush(color)
        if glyph == ":":
            for y in (15, 29):
                painter.drawEllipse(QPointF(3, y), 1.7, 1.7)
        elif glyph == ".":
            painter.drawEllipse(QPointF(2.5, 40), 1.8, 1.8)
        elif glyph == "%":
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(color, 1.45, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawEllipse(QPointF(3.5, 12), 2.4, 2.4)
            painter.drawLine(QPointF(2.0, 34), QPointF(12.5, 10))
            painter.drawEllipse(QPointF(11.5, 31), 2.4, 2.4)
            painter.restore()


## @brief A vertical segmented audio meter displaying normalized RMS in dBFS.
class AmplitudeMeter(QWidget):
    _FLOOR_DB = -48
    _SEGMENT_COUNT = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors = _DEFAULT_COLORS
        self.setAccessibleName("Source audio amplitude")
        self.setToolTip("Root mean square of source audio in dBFS")
        self.setMinimumSize(88, 110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.set_rms(0.0)

    ## @brief Repaint the meter with the supplied instrument palette.
    def set_display_colors(self, colors: InstrumentColors):
        self._colors = colors
        self.update()

    ## @brief Update the meter using an RMS amplitude between zero and full scale.
    def set_rms(self, rms: float):
        db = min(0.0, 20.0 * log10(rms)) if rms > 0.0 and isfinite(rms) else float("-inf")
        self._lit = ceil(self._SEGMENT_COUNT * max(0.0, (db - self._FLOOR_DB) / -self._FLOOR_DB))
        self.setAccessibleDescription(f"{db:.1f} dBFS" if isfinite(db) else "No signal")
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self._colors
        painter.setBrush(QColor(colors.bottom))
        painter.setPen(QPen(QColor(colors.border), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)
        bars = QRectF(10, 10, self.width() - 48, self.height() - 20)
        spacing = bars.height() / self._SEGMENT_COUNT
        for index in range(self._SEGMENT_COUNT):
            y = bars.bottom() - (index + 1) * spacing
            active = colors.normal if index < 8 else colors.caution if index < 10 else colors.danger
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(active if index < self._lit else colors.unlit))
            painter.drawRoundedRect(QRectF(bars.left(), y, bars.width(), spacing - 2.5), 2, 2)

        painter.setFont(QFont("Consolas", 8))
        painter.setPen(QColor(colors.text))
        for index, label in enumerate(("0", "−16", "−32", "−48")):
            y = bars.top() + index * (bars.height() - 3) / 3
            painter.drawText(QRectF(bars.right() + 5, y - 7, 30, 14),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)


## @brief A processing lamp with two red flashes per second during audio processing.
class ProcessingLamp(QLabel):
    _FLASHING = {"listening", "replaying"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(23, 23)
        self.setAccessibleName("Processing indicator")
        self._flash = QTimer(self)
        self._flash.setObjectName("processingFlashTimer")
        self._flash.setTimerType(Qt.TimerType.PreciseTimer)
        self._flash.setInterval(250)
        self._flash.timeout.connect(self._toggle)
        self.set_state("ready")

    ## @brief Change the lamp between flashing, complete, fault, and standby states.
    def set_state(self, state: str):
        if self.property("state") == state:
            return
        self.setProperty("state", state)
        self.setAccessibleDescription(state.capitalize())
        if state in self._FLASHING:
            if not self._flash.isActive():
                self.setProperty("lit", True)
                self._flash.start()
        else:
            self._flash.stop()
            self.setProperty("lit", state in {"starting", "stopping", "complete", "error"})
        self.update()

    def _toggle(self):
        if self.property("state") in self._FLASHING:
            self.setProperty("lit", not self.property("lit"))
            self.update()

    def paintEvent(self, event):
        state = self.property("state")
        active = self.property("lit")
        color = {"complete": "#79e9a5", "error": "#fa7b57", "stopping": "#f0c575", "starting": "#f0c575"}
        light = QColor(color.get(state, "#ff675b") if active else "#485350")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        center = QRectF(self.rect()).center()
        halo = QRadialGradient(center, 11)
        glow = QColor(light)
        glow.setAlpha(105 if active else 40)
        halo.setColorAt(0.33, glow)
        glow.setAlpha(0)
        halo.setColorAt(1, glow)
        painter.setBrush(halo)
        painter.drawEllipse(center, 11, 11)
        painter.setBrush(light)
        painter.drawEllipse(center, 5, 5)
