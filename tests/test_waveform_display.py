"""Exercise waveform inspection through its Qt input and painting entry points."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from coughlens.monitor_widgets import WaveformDisplay


class WaveformDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.plot = WaveformDisplay(name="Test waveform", empty_text="No audio", color="#3ecbc4")
        self.plot.resize(440, 200)
        self.plot.show()
        self.addCleanup(self.plot.close)

    def scroll(self, angle=0, *, pixels=0, fraction=0.5, horizontal=0, modifiers=Qt.KeyboardModifier.NoModifier):
        area = self.plot._plot_area()
        local = QPointF(area.left() + area.width() * fraction, area.center().y())
        event = QWheelEvent(
            local, self.plot.mapToGlobal(local), QPoint(0, pixels), QPoint(horizontal, angle),
            Qt.MouseButton.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False,
        )
        QApplication.sendEvent(self.plot, event)

    def move_with_left_held(self, position: QPoint):
        event = QMouseEvent(
            QEvent.Type.MouseMove, QPointF(position), QPointF(self.plot.mapToGlobal(position)),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(self.plot, event)

    def test_click_in_short_recording_uses_only_available_audio(self):
        clicked = QPoint(self.plot.width() - 35, self.plot.height() // 2)
        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=clicked)
        self.assertEqual(self.plot.visible_time_range(), (0.0, 8.0))

        self.plot.set_cursor(self.plot.append(np.ones(200, dtype=np.float32), 100))
        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=clicked)
        self.assertEqual(self.plot.visible_time_range(), (0.0, 2.0))

    def test_keyboard_zoom_and_escape_emit_shared_view_changes(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        changes = QSignalSpy(self.plot.view_changed)
        QTest.keyClick(self.plot, Qt.Key.Key_Return)
        self.assertEqual(changes.at(0), [(4.0, 8.0)])

        QTest.keyClick(self.plot, Qt.Key.Key_Escape)
        self.assertEqual(changes.at(1), [None])
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))

        self.plot.set_time_view((2.0, 6.0))
        self.plot.set_time_view(None)
        self.assertEqual(changes.count(), 2)

    def test_zoom_retains_its_rendered_waveform_after_live_buffer_rolls(self):
        self.plot.set_cursor(self.plot.append(np.linspace(-0.8, 0.8, 1000, dtype=np.float32), 100))
        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=self.plot.rect().center())
        zoomed = self.plot.grab().toImage()

        self.plot.set_cursor(self.plot.append(np.zeros(5000, dtype=np.float32), 100))
        self.assertEqual(self.plot.grab().toImage(), zoomed)

        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=self.plot.rect().center())
        self.assertEqual(self.plot.visible_time_range(), (52.0, 60.0))
        self.assertNotEqual(self.plot.grab().toImage(), zoomed)

    def test_shared_zoom_accepts_delayed_frames_inside_its_interval(self):
        self.plot.set_cursor(8.0)
        self.plot.set_time_view((2.0, 6.0))
        pending = self.plot.grab().toImage()

        self.plot.append(np.full(800, 0.6, dtype=np.float32), 100)
        filled = self.plot.grab().toImage()
        self.assertNotEqual(filled, pending)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 6.0))

        self.plot.set_cursor(self.plot.append(np.full(5000, -0.6, dtype=np.float32), 100))
        self.assertEqual(self.plot.grab().toImage(), filled)

    def test_wheel_zooms_around_pointer_and_click_returns_to_rolling_view(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        changes = QSignalSpy(self.plot.view_changed)

        self.scroll(120, fraction=0.25)
        left, right = self.plot.visible_time_range()
        self.assertAlmostEqual(right - left, 8.0 / 1.5)
        self.assertAlmostEqual(left + 0.25 * (right - left), 4.0)
        self.assertEqual(changes.at(0), [(left, right)])

        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=self.plot.rect().center())
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        self.assertEqual(changes.at(1), [None])

    def test_wheel_out_reveals_old_waveform_then_resumes_rolling_view(self):
        self.plot.set_cursor(self.plot.append(np.linspace(-0.8, 0.8, 1000, dtype=np.float32), 100))
        self.scroll(120, fraction=0.0)
        wider_view = self.plot.visible_time_range()
        wider_trace = self.plot.grab().toImage()
        self.scroll(120, fraction=0.0)
        self.assertLess(self.plot.visible_time_range()[1], wider_view[1])

        self.plot.set_cursor(self.plot.append(np.zeros(5000, dtype=np.float32), 100))
        self.scroll(-120, fraction=0.0)
        self.assertAlmostEqual(self.plot.visible_time_range()[1], wider_view[1])
        self.assertEqual(self.plot.grab().toImage(), wider_trace)

        changes = QSignalSpy(self.plot.view_changed)
        self.scroll(-120, fraction=0.0)
        self.assertEqual(self.plot.visible_time_range(), (52.0, 60.0))
        self.assertEqual(changes.at(0), [None])

    def test_wheel_out_renders_delayed_frames_from_outside_initial_zoom(self):
        first = np.linspace(-0.8, 0.8, 400, dtype=np.float32)
        delayed = np.full(200, 0.6, dtype=np.float32)
        self.plot.set_cursor(10.0)
        self.plot.append(first, 100)
        self.plot.set_time_view((2.0, 4.0))
        self.plot.append(delayed, 100)
        self.plot.set_cursor(self.plot.append(np.zeros(5000, dtype=np.float32), 100))

        self.scroll(-120, fraction=0.0)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 5.0))

        reference = WaveformDisplay(name="Reference", empty_text="No audio", color="#3ecbc4")
        self.addCleanup(reference.close)
        reference.resize(self.plot.size())
        reference.set_cursor(10.0)
        reference.append(first, 100)
        reference.append(delayed, 100)
        reference.set_time_view((2.0, 5.0))
        self.assertEqual(self.plot.grab().toImage(), reference.grab().toImage())

    def test_touchpad_zoom_respects_minimum_span_and_escape(self):
        self.plot.set_cursor(self.plot.append(np.ones(200, dtype=np.float32), 100))
        self.scroll(pixels=30)
        left, right = self.plot.visible_time_range()
        self.assertGreater(right - left, 0.1)
        self.assertLess(right - left, 2.0)
        self.scroll(120 * 1000)
        left, right = self.plot.visible_time_range()
        self.assertAlmostEqual(right - left, 0.1)
        self.scroll(120)
        self.assertEqual(self.plot.visible_time_range(), (left, right))

        QTest.keyClick(self.plot, Qt.Key.Key_Escape)
        self.assertEqual(self.plot.visible_time_range(), (0.0, 8.0))

    def test_wheel_without_audio_or_vertical_motion_leaves_view_rolling(self):
        changes = QSignalSpy(self.plot.view_changed)
        self.scroll(120)
        self.assertEqual(self.plot.visible_time_range(), (0.0, 8.0))
        self.plot.set_cursor(self.plot.append(np.ones(200, dtype=np.float32), 100))
        self.scroll(horizontal=120)
        self.scroll(-120)
        self.assertEqual(self.plot.visible_time_range(), (0.0, 8.0))
        self.assertEqual(changes.count(), 0)

    def test_cursor_changes_as_zoomed_waveform_is_dragged_left_and_right(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        self.plot.set_time_view((4.0, 8.0))
        changes = QSignalSpy(self.plot.view_changed)
        self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.OpenHandCursor)

        start = self.plot.rect().center()
        QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=start)
        self.assertEqual(self.plot.visible_time_range(), (4.0, 8.0))
        self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.OpenHandCursor)
        self.move_with_left_held(start + QPoint(70, 12))
        left, right = self.plot.visible_time_range()
        self.assertAlmostEqual(left, 4.0 - 70 * 4.0 / self.plot._plot_area().width())
        self.assertAlmostEqual(right - left, 4.0)
        self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
        self.assertEqual(changes.at(0), [(left, right)])

        end = start - QPoint(80, 0)
        self.move_with_left_held(end)
        left, right = self.plot.visible_time_range()
        self.assertAlmostEqual(left, 4.0 + 80 * 4.0 / self.plot._plot_area().width())
        self.assertAlmostEqual(right - left, 4.0)
        self.assertEqual(changes.at(1), [(left, right)])
        QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(self.plot.visible_time_range(), (left, right))
        self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.OpenHandCursor)
        self.assertEqual(changes.count(), 2)

    def test_drag_is_bounded_by_the_retained_overview_after_live_buffer_rolls(self):
        self.plot.set_cursor(self.plot.append(np.linspace(-0.8, 0.8, 1000, dtype=np.float32), 100))
        self.plot.set_time_view((2.0, 6.0))
        plot_rect = self.plot._plot_area().toAlignedRect()
        earlier_trace = self.plot.grab().toImage().copy(plot_rect)
        self.plot.set_time_view((4.0, 8.0))
        self.plot.set_cursor(self.plot.append(np.zeros(5000, dtype=np.float32), 100))

        left = QPoint(15, 100)
        right = QPoint(420, 100)
        QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=left)
        self.move_with_left_held(right)
        QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=right)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 6.0))
        self.assertEqual(self.plot.grab().toImage().copy(plot_rect), earlier_trace)

        changes = QSignalSpy(self.plot.view_changed)
        QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=left)
        self.move_with_left_held(right)
        QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=right)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 6.0))
        self.assertEqual(changes.count(), 0)

        QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=right)
        self.move_with_left_held(left)
        QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=left)
        self.assertEqual(self.plot.visible_time_range(), (6.0, 10.0))

    def test_small_pointer_movement_still_clicks_on_release(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        start = self.plot.rect().center()
        end = start + QPoint(QApplication.startDragDistance() - 1, 0)
        QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=start)
        self.move_with_left_held(end)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=end)
        left, right = self.plot.visible_time_range()
        self.assertAlmostEqual(right - left, 4.0)

        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=start)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.PointingHandCursor)

    def test_dragging_the_rolling_view_does_not_zoom(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        changes = QSignalSpy(self.plot.view_changed)
        start = self.plot.rect().center()
        end = start + QPoint(50, 0)
        QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=start)
        self.move_with_left_held(end)
        QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        self.assertEqual(changes.count(), 0)

    def test_reset_clear_and_lost_grab_cancel_the_active_drag(self):
        cancellations = {
            "Escape": lambda: QTest.keyClick(self.plot, Qt.Key.Key_Escape),
            "clear": self.plot.clear,
            "lost grab": lambda: QApplication.sendEvent(self.plot, QEvent(QEvent.Type.UngrabMouse)),
        }
        for method, cancel in cancellations.items():
            with self.subTest(method=method):
                self.plot.clear()
                self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
                self.plot.set_time_view((4.0, 8.0))
                start = self.plot.rect().center()
                end = start + QPoint(60, 0)
                QTest.mousePress(self.plot, Qt.MouseButton.LeftButton, pos=start)
                self.move_with_left_held(end)
                self.assertEqual(self.plot.cursor().shape(), Qt.CursorShape.ClosedHandCursor)

                cancel()
                view_after_cancel = self.plot.visible_time_range()
                self.assertNotEqual(self.plot.cursor().shape(), Qt.CursorShape.ClosedHandCursor)
                self.move_with_left_held(end + QPoint(30, 0))
                QTest.mouseRelease(self.plot, Qt.MouseButton.LeftButton, pos=end)
                self.assertEqual(self.plot.visible_time_range(), view_after_cancel)

    def test_ctrl_wheel_changes_only_amplitude_and_click_still_returns_time_to_live(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        amplitude_changes = QSignalSpy(self.plot.amplitude_view_changed)
        time_changes = QSignalSpy(self.plot.view_changed)
        self.assertEqual(self.plot.amplitude_limit, 1.0)

        self.scroll(120, modifiers=Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(self.plot.amplitude_limit, 2.0 / 3.0)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        self.assertEqual(amplitude_changes.at(0), [self.plot.amplitude_limit])
        self.assertEqual(time_changes.count(), 0)

        self.scroll(120)
        self.assertLess(self.plot.visible_time_range()[1] - self.plot.visible_time_range()[0], 8.0)
        QTest.mouseClick(self.plot, Qt.MouseButton.LeftButton, pos=self.plot.rect().center())
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        self.assertAlmostEqual(self.plot.amplitude_limit, 2.0 / 3.0)
        self.assertEqual(amplitude_changes.count(), 1)

    def test_amplitude_zoom_uses_touchpad_motion_and_clamps_in_both_directions(self):
        control = Qt.KeyboardModifier.ControlModifier
        changes = QSignalSpy(self.plot.amplitude_view_changed)
        self.scroll(pixels=60, modifiers=control)
        self.assertAlmostEqual(self.plot.amplitude_limit, 2.0 / 3.0)
        self.scroll(120 * 1000, modifiers=control)
        self.assertEqual(self.plot.amplitude_limit, 0.02)
        self.scroll(120, modifiers=control)
        self.assertEqual(changes.count(), 2)

        self.scroll(-120 * 1000, modifiers=control)
        self.assertEqual(self.plot.amplitude_limit, 1.0)
        self.scroll(-120, modifiers=control)
        self.assertEqual(changes.count(), 3)

    def test_setting_amplitude_and_clearing_the_stream_are_silent(self):
        changes = QSignalSpy(self.plot.amplitude_view_changed)
        self.plot.set_amplitude_limit(0.25)
        self.assertEqual(self.plot.amplitude_limit, 0.25)
        self.plot.clear()
        self.assertEqual(self.plot.amplitude_limit, 1.0)
        self.assertEqual(changes.count(), 0)

    def test_escape_resets_amplitude_and_time_and_emits_only_changed_axes(self):
        self.plot.set_cursor(self.plot.append(np.ones(1000, dtype=np.float32), 100))
        self.plot.set_time_view((4.0, 8.0))
        self.plot.set_amplitude_limit(0.25)
        amplitude_changes = QSignalSpy(self.plot.amplitude_view_changed)
        time_changes = QSignalSpy(self.plot.view_changed)

        QTest.keyClick(self.plot, Qt.Key.Key_Escape)
        self.assertEqual(self.plot.visible_time_range(), (2.0, 10.0))
        self.assertEqual(self.plot.amplitude_limit, 1.0)
        self.assertEqual(time_changes.at(0), [None])
        self.assertEqual(amplitude_changes.at(0), [1.0])

        self.plot.set_amplitude_limit(0.25)
        QTest.keyClick(self.plot, Qt.Key.Key_Escape)
        self.assertEqual(self.plot.amplitude_limit, 1.0)
        self.assertEqual(time_changes.count(), 1)
        self.assertEqual(amplitude_changes.at(1), [1.0])

    def test_amplitude_tick_labels_follow_quarter_scale_and_gain_precision_when_zoomed(self):
        ticks = dict(self.plot._amplitude_ticks(160))
        self.assertEqual(
            [value for value, label in ticks.items() if label is not None],
            [-1.0, -0.75, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0],
        )
        self.assertEqual(ticks[0.25], "+0.25")
        self.assertEqual(ticks[-0.75], "−0.75")
        self.assertIsNone(ticks[0.125])
        self.assertNotIn(0.125, dict(self.plot._amplitude_ticks(100)))

        self.plot.set_amplitude_limit(0.02)
        ticks = dict(self.plot._amplitude_ticks(160))
        self.assertEqual(ticks[0.005], "+0.005")
        self.assertEqual(ticks[-0.005], "−0.005")
        self.assertEqual(ticks[0.0], "0")

    def test_vertical_zoom_magnifies_the_rendered_trace_and_can_restore_it(self):
        self.plot.set_cursor(self.plot.append(np.full(800, 0.1, dtype=np.float32), 100))
        area = self.plot._plot_area()
        plot_rect = area.toAlignedRect()
        x = round(area.center().x())
        original = self.plot.grab().toImage()
        y_at_full_scale = round(area.center().y() - area.height() * 0.05)
        y_at_magnified_scale = round(area.center().y() - area.height() * 0.16875)

        self.scroll(360, modifiers=Qt.KeyboardModifier.ControlModifier)
        magnified = self.plot.grab().toImage()
        self.assertGreater(
            max(original.pixelColor(x, y).green() for y in range(y_at_full_scale - 2, y_at_full_scale + 3)), 125,
        )
        self.assertGreater(
            max(magnified.pixelColor(x, y).green() for y in range(y_at_magnified_scale - 2, y_at_magnified_scale + 3)), 125,
        )
        self.assertLess(
            max(magnified.pixelColor(x, y).green() for y in range(y_at_full_scale - 2, y_at_full_scale + 3)), 125,
        )

        self.scroll(-360, modifiers=Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.plot.grab().toImage().copy(plot_rect), original.copy(plot_rect))
