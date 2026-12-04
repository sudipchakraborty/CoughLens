"""Qt instrument widgets independent of capture, inference, and session storage."""

from collections import deque
from dataclasses import dataclass
from math import ceil, floor, isclose, isfinite, log10

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QWidget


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


@dataclass
class _WaveformPress:
    position: QPointF
    view: tuple[float, float] | None
    plot_width: float
    dragged: bool = False


## @brief A rolling display of normalized waveform envelopes with a fixed inspection view.
class WaveformDisplay(QWidget):
    _WHEEL_STEP_FACTOR = 1.5
    _WHEEL_PIXELS_PER_STEP = 60
    _MIN_WHEEL_SPAN = 0.1
    _DEFAULT_AMPLITUDE_LIMIT = 1.0
    _MIN_AMPLITUDE_LIMIT = 0.02

    ## @brief Emits the selected time interval or None when the user returns to the rolling view.
    view_changed = Signal(object)

    ## @brief Emits the positive normalized amplitude limit selected by the user.
    amplitude_view_changed = Signal(float)

    def __init__(self, *, name: str, empty_text: str, color: str, horizon: int = 8, parent=None):
        super().__init__(parent)
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(220, 176)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._horizon = horizon
        self._color = QColor(color)
        self._colors = _DEFAULT_COLORS
        self._empty_text = empty_text
        self._grid_font = QFont("Consolas", 9)
        self._points = deque(maxlen=400 * (horizon + 1))
        self._view_points = deque(maxlen=self._points.maxlen)
        self.clear()

    ## @brief Repaint with a new instrument palette and trace color, retaining captured samples.
    def set_display_colors(self, colors: InstrumentColors, trace: str):
        self._colors = colors
        self._color = QColor(trace)
        self.update()

    ## @brief Reset the display to the beginning of a new audio stream.
    def clear(self):
        self._points.clear()
        self._view_points.clear()
        self._time_view = None
        self._inspection_bounds = None
        self._amplitude_limit = self._DEFAULT_AMPLITUDE_LIMIT
        self._press = None
        self._cursor = 0.0
        self._sample_count = 0
        self._sample_rate = 0
        self._offset = 0.0
        self._update_view_help()
        self._update_pointer_cursor()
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
            if self._time_view is None:
                self.update()
            else:
                # The filtered stream can deliver samples anywhere in the retained overview.
                left, right = self._inspection_bounds
                if times[0] <= right and times[-1] >= left:
                    start = times.searchsorted(left)
                    end = times.searchsorted(right, side="right")
                    self._view_points.extend(zip(times[start:end], low[start:end], high[start:end]))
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
        if self._time_view is None:
            self.update()

    ## @brief Return the absolute time interval currently drawn, in seconds.
    def visible_time_range(self) -> tuple[float, float]:
        if self._time_view is not None:
            return self._time_view
        left = max(0.0, self._cursor - self._horizon)
        return left, left + self._horizon

    def _overview_bounds(self) -> tuple[float, float]:
        left = max(0.0, self._cursor - self._horizon)
        # Use the shared session cursor so both plots keep the same bounds even if filtering lags.
        return left, min(left + self._horizon, self._cursor or self._elapsed())

    ## @brief Apply a shared inspection interval without emitting view_changed.
    # @param view An increasing pair of absolute times in seconds, or None for the rolling view.
    def set_time_view(self, view: tuple[float, float] | None):
        was_rolling = self._time_view is None
        if view == self._time_view:
            if view is None:
                self._cancel_pointer_gesture()
            return
        if view is not None:
            left, right = view
            if not (0.0 <= left < right and isfinite(right)):
                raise ValueError("The waveform view requires increasing, nonnegative times")
        if view is None:
            self._inspection_bounds = None
            self._press = None
            self._view_points.clear()
        elif self._inspection_bounds is None or left < self._inspection_bounds[0] or right > self._inspection_bounds[1]:
            overview_left, overview_right = self._overview_bounds()
            self._inspection_bounds = min(left, overview_left), max(right, overview_right)
            # Snapshot the overview so expansion still works after the live samples roll away.
            start, end = self._inspection_bounds
            self._view_points.clear()
            self._view_points.extend(point for point in self._points if start <= point[0] <= end)
        self._time_view = view
        if was_rolling != (view is None):
            self._update_view_help()
            self._update_pointer_cursor()
        self.update()

    def _select_time_view(self, view: tuple[float, float] | None):
        if view != self._time_view:
            self.set_time_view(view)
            self.view_changed.emit(view)

    ## @brief Return the positive limit of the symmetric normalized amplitude display.
    @property
    def amplitude_limit(self) -> float:
        return self._amplitude_limit

    ## @brief Apply a shared amplitude limit without emitting amplitude_view_changed.
    # @param limit Positive finite normalized amplitude, clamped to the supported display range.
    def set_amplitude_limit(self, limit: float):
        if not isfinite(limit) or limit <= 0.0:
            raise ValueError("The waveform amplitude limit must be positive and finite")
        limit = max(self._MIN_AMPLITUDE_LIMIT, min(self._DEFAULT_AMPLITUDE_LIMIT, limit))
        if limit != self._amplitude_limit:
            self._amplitude_limit = limit
            self.update()

    def _select_amplitude_limit(self, limit: float):
        before = self._amplitude_limit
        self.set_amplitude_limit(limit)
        if self._amplitude_limit != before:
            self.amplitude_view_changed.emit(self._amplitude_limit)

    def _update_view_help(self):
        if self._time_view is None:
            self.setToolTip("Scroll or click to zoom time. Ctrl+scroll to zoom amplitude.")
            self.setAccessibleDescription(
                f"Normalized amplitude on a rolling {self._horizon}-second timeline. "
                "Scroll to zoom time around the pointer, or hold Control while scrolling to zoom amplitude. "
                "Click or press Enter or Space to zoom in on time. Press Escape to reset both axes."
            )
        else:
            self.setToolTip("Drag to pan time. Scroll to zoom time or Ctrl+scroll to zoom amplitude. "
                            "Click to return to the rolling waveform.")
            self.setAccessibleDescription(
                "Inspecting a fixed time window. Drag left or right to pan, or scroll to zoom time. "
                "Hold Control while scrolling to zoom amplitude. Click or press Enter or Space to return "
                "to the rolling view. Press Escape to reset both axes."
            )

    def _update_pointer_cursor(self):
        if self._time_view is None:
            shape = Qt.CursorShape.PointingHandCursor
        elif self._press is not None and self._press.dragged:
            shape = Qt.CursorShape.ClosedHandCursor
        else:
            shape = Qt.CursorShape.OpenHandCursor
        self.setCursor(shape)

    def _cancel_pointer_gesture(self):
        if self._press is not None:
            self._press = None
            self._update_pointer_cursor()

    def _plot_area(self) -> QRectF:
        left = QFontMetrics(self._grid_font, self).horizontalAdvance("−0.025") + 12
        return QRectF(left, 16, self.width() - left - 19, self.height() - 43)

    def _plot_fraction(self, x: float) -> float:
        area = self._plot_area()
        return max(0.0, min(1.0, (x - area.left()) / area.width()))

    def _toggle_time_view(self, fraction: float):
        if self._time_view is not None:
            self._select_time_view(None)
            return
        if not self._points:
            return
        left, right = self.visible_time_range()
        available_left = max(left, float(self._points[0][0]))
        available_right = min(right, self._elapsed())
        span = min(self._horizon / 2, available_right - available_left)
        if span <= 0:
            return
        center = left + (right - left) * fraction
        start = max(available_left, min(center - span / 2, available_right - span))
        self._select_time_view((start, start + span))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = _WaveformPress(event.position(), self._time_view, self._plot_area().width())
            event.accept()
            return
        super().mousePressEvent(event)

    def _drag_to(self, position: QPointF):
        press = self._press
        delta = position - press.position
        if not press.dragged:
            if delta.manhattanLength() < QApplication.startDragDistance():
                return
            press.dragged = True
            self._update_pointer_cursor()
        if press.view is not None:
            left, right = press.view
            span = right - left
            bounds_left, bounds_right = self._inspection_bounds
            # The trace follows the hand. Moving it right brings earlier samples into view.
            start = max(bounds_left, min(left - delta.x() * span / press.plot_width, bounds_right - span))
            self._select_time_view((start, min(start + span, bounds_right)))

    def mouseMoveEvent(self, event):
        if self._press is not None:
            if event.buttons() & Qt.MouseButton.LeftButton:
                self._drag_to(event.position())
                event.accept()
                return
            self._cancel_pointer_gesture()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        press = self._press
        if event.button() == Qt.MouseButton.LeftButton and press is not None:
            self._drag_to(event.position())
            self._cancel_pointer_gesture()
            if not press.dragged and self.rect().contains(event.position().toPoint()):
                self._toggle_time_view(self._plot_fraction(press.position.x()))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def event(self, event):
        if event.type() in (QEvent.Type.UngrabMouse, QEvent.Type.WindowDeactivate, QEvent.Type.Hide):
            self._cancel_pointer_gesture()
        return super().event(event)

    ## @brief Zoom time about the pointer, or zoom amplitude about zero with Control held.
    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120 or event.pixelDelta().y() / self._WHEEL_PIXELS_PER_STEP
        if not steps:
            event.ignore()
            return

        scale = self._WHEEL_STEP_FACTOR ** max(-64.0, min(64.0, -steps))
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._select_amplitude_limit(self._amplitude_limit * scale)
            event.accept()
            return
        if self._time_view is None and (not self._points or steps < 0):
            event.ignore()
            return

        bounds_left, bounds_right = self._inspection_bounds or self._overview_bounds()
        available_span = bounds_right - bounds_left
        left, right = self.visible_time_range()
        current_span = right - left if self._time_view is not None else available_span
        span = max(self._MIN_WHEEL_SPAN, current_span * scale)

        if span >= available_span or isclose(span, available_span):
            if steps < 0:
                self._select_time_view(None)
        elif not isclose(span, current_span):
            fraction = self._plot_fraction(event.position().x())
            anchor = left + (right - left) * fraction
            start = max(bounds_left, min(anchor - fraction * span, bounds_right - span))
            end = min(bounds_right, start + span)
            self._cancel_pointer_gesture()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self._select_time_view((start, end))
        event.accept()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if not event.isAutoRepeat():
                self._toggle_time_view(0.5)
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and (
            self._time_view is not None or self._amplitude_limit != self._DEFAULT_AMPLITUDE_LIMIT
        ):
            self._cancel_pointer_gesture()
            self._select_time_view(None)
            self._select_amplitude_limit(self._DEFAULT_AMPLITUDE_LIMIT)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = self._colors
        face = QLinearGradient(0, 0, 0, self.height())
        face.setColorAt(0, QColor(colors.top))
        face.setColorAt(1, QColor(colors.bottom))
        painter.setBrush(face)
        painter.setPen(QPen(QColor(colors.zero if self.hasFocus() else colors.border), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)

        area = self._plot_area()
        left, right = self.visible_time_range()
        scale = area.width() / (right - left)
        points = self._points if self._time_view is None else [
            point for point in self._view_points if left <= point[0] <= right
        ]
        painter.setFont(self._grid_font)
        self._draw_grid(painter, area, left, right, scale)
        if points:
            self._draw_trace(painter, area, left, scale, points)
        else:
            painter.setFont(QFont("Segoe UI", 10))
            width = painter.fontMetrics().horizontalAdvance(self._empty_text) + 24
            box = QRectF(area.center().x() - width / 2, area.center().y() - 12, width, 24)
            painter.setBrush(QColor(colors.top))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(box, 6, 6)
            painter.setPen(QColor(colors.text))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._empty_text)
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        painter.setPen(QColor(colors.text))
        painter.drawText(QRectF(area.left() + 4, 1, 70, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "Amplitude")
        if self._time_view is not None:
            painter.drawText(QRectF(area.right() - 65, 1, 65, 14),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "Zoomed")

    def _amplitude_ticks(self, height: float):
        goal = self._amplitude_limit / 4
        order = floor(log10(goal))
        magnitude = 10 ** order
        multiplier = next(value for value in (1, 2, 2.5, 5, 10) if value * magnitude >= goal)
        spacing = multiplier * magnitude
        precision = -order + (1 if multiplier == 2.5 else 0)
        minor = spacing / 2
        show_minor = height * minor / (2 * self._amplitude_limit) >= 7
        last = floor(self._amplitude_limit / minor + 1e-9)
        for index in range(-last, last + 1):
            value = index * minor
            if index == 0:
                yield value, "0"
            elif index % 2 == 0:
                yield value, f"{value:+.{precision}f}".replace("-", "−")
            elif show_minor:
                yield value, None

    def _draw_amplitude_grid(self, painter, area):
        colors = self._colors
        for value, label in self._amplitude_ticks(area.height()):
            y = area.center().y() - value * area.height() / (2 * self._amplitude_limit)
            color = colors.zero if value == 0.0 else colors.minor_grid if label is None else colors.grid
            painter.setPen(QPen(QColor(color), 1))
            painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            if label is not None:
                painter.setPen(QColor(colors.text))
                painter.drawText(QRectF(3, y - 8, area.left() - 9, 16),
                                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)

    def _draw_grid(self, painter, area, left, right, scale):
        colors = self._colors
        painter.setPen(QPen(QColor(colors.grid), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(area)
        # Use the same time-based tick spacing on synchronized plots, regardless of pixel width.
        target = (right - left) / 4
        magnitude = 10 ** floor(log10(target))
        major_step = next(step * magnitude for step in (1, 2, 5, 10) if step * magnitude >= target)
        minor_step = major_step / 4
        precision = max(0, -floor(log10(major_step)))
        first_tick = ceil(left / minor_step)
        last_tick = floor(right / minor_step)
        for index in range(first_tick, last_tick + 1):
            timestamp = index * minor_step
            x = area.left() + (timestamp - left) * scale
            major = index % 4 == 0
            painter.setPen(QPen(QColor(colors.grid if major else colors.minor_grid), 1))
            painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            if major:
                painter.setPen(QColor(colors.text))
                label = f"{timestamp:.{precision}f} s"
                label_width = painter.fontMetrics().horizontalAdvance(label) + 4
                label_left = max(4.0, min(x - label_width / 2, self.width() - label_width - 4))
                painter.drawText(QRectF(label_left, area.bottom() + 4, label_width, 16),
                                 Qt.AlignmentFlag.AlignCenter, label)
        self._draw_amplitude_grid(painter, area)

    def _draw_trace(self, painter, area, left, scale, points):
        painter.save()
        painter.setClipRect(area)
        center = area.center().y()
        amplitude = area.height() / (2 * self._amplitude_limit)
        line = QPainterPath()
        envelope = QPainterPath()
        for timestamp, low, high in points:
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
