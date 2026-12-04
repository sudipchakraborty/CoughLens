from datetime import datetime, timezone
import unittest

from coughlens.analysis import ScorePoint
from coughlens.session import SessionRecorder


class SessionRecorderTests(unittest.TestCase):
    def setUp(self):
        self.started_at = datetime(2026, 12, 3, 9, 30, tzinfo=timezone.utc)
        self.recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5)

    def test_no_report_until_the_model_returns_a_score(self):
        self.recorder.add_audio(12000, 16000)
        self.assertIsNone(self.recorder.snapshot())

    def test_recent_trend_keeps_whole_session_totals_and_exact_audio_duration(self):
        self.recorder.add_audio(65 * 16000, 16000)
        self.recorder.record_score(ScorePoint(1.0, 0.95, 1, True, True))
        self.recorder.record_score(ScorePoint(5.0, 0.10, 1, False, False))
        self.recorder.record_score(ScorePoint(64.75, 0.55, 2, True, True))
        self.recorder.state = "Complete"
        report = self.recorder.snapshot()

        self.assertEqual(report.trend, ((5.0, 0.1), (64.75, 0.55)))
        self.assertEqual(report.duration_seconds, 65.0)
        self.assertEqual((report.latest_score, report.peak_score, report.event_count), (0.55, 0.95, 2))
        self.assertEqual((report.started_at, report.state), (self.started_at, "Complete"))

    def test_snapshot_remains_consistent_when_more_results_arrive(self):
        self.recorder.add_audio(16000, 16000)
        self.recorder.record_score(ScorePoint(0.975, 0.75, 1, True, True))
        snapshot = self.recorder.snapshot()
        self.recorder.add_audio(4000, 16000)
        self.recorder.record_score(ScorePoint(1.225, 0.8, 1, True, False))

        self.assertEqual((snapshot.duration_seconds, snapshot.latest_score), (1.0, 0.75))
        self.assertEqual(snapshot.trend, ((0.975, 0.75),))
        self.assertIn("75.0%", snapshot.summary_text())

    def test_coverage_remains_unavailable_without_a_window_size(self):
        self.recorder.add_audio(16000, 16000)
        self.recorder.record_score(ScorePoint(1.0, 0.9, 1, True, True))

        self.assertIsNone(self.recorder.cough_coverage)
        self.assertIsNone(self.recorder.snapshot().cough_coverage)
        self.assertNotIn("Cough in Recording", self.recorder.snapshot().summary_text())

    def test_coverage_unions_overlapping_positive_windows_by_score(self):
        recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=1.0)
        recorder.add_audio(4 * 16000, 16000)
        self.assertIsNone(recorder.cough_coverage)

        recorder.record_score(ScorePoint(1.0, 0.8, 1, True, True))
        recorder.record_score(ScorePoint(1.25, 0.5, 1, True, False))
        recorder.record_score(ScorePoint(1.5, 0.4, 1, True, False))
        recorder.record_score(ScorePoint(3.1, 0.9, 2, True, True))
        recorder.record_score(ScorePoint(3.1, 0.9, 2, True, False))

        report = recorder.snapshot()
        self.assertAlmostEqual(recorder.cough_coverage, 0.5625)
        self.assertAlmostEqual(report.cough_coverage, 0.5625)
        self.assertIn("Cough in Recording  56.2%", report.summary_text())

    def test_coverage_updates_for_new_audio_and_clips_a_short_model_window(self):
        recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=1.0)
        recorder.add_audio(6400, 16000)
        recorder.record_score(ScorePoint(0.4, 0.9, 1, True, True))
        snapshot = recorder.snapshot()
        recorder.add_audio(9600, 16000)

        self.assertEqual(snapshot.cough_coverage, 1.0)
        self.assertEqual(recorder.cough_coverage, 0.4)

    def test_coverage_clips_a_score_to_the_captured_audio_end(self):
        recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=1.0)
        recorder.add_audio(32000, 16000)
        recorder.record_score(ScorePoint(2.5, 0.9, 1, True, True))

        self.assertEqual(recorder.cough_coverage, 0.25)
        self.assertEqual(recorder.snapshot().duration_seconds, 2.0)

    def test_coverage_counts_earlier_audio_after_trend_points_expire(self):
        recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=1.0)
        recorder.add_audio(65 * 16000, 16000)
        recorder.record_score(ScorePoint(1.0, 0.9, 1, True, True))
        recorder.record_score(ScorePoint(65.0, 0.9, 2, True, True))

        report = recorder.snapshot()
        self.assertEqual(report.trend, ((65.0, 0.9),))
        self.assertEqual(report.cough_coverage, 2 / 65)

    def test_duration_matches_the_final_frame_after_many_pcm_blocks(self):
        recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=1.0)
        for _ in range(162):
            recorder.add_audio(2400, 48000)
        recorder.add_audio(691, 48000)
        exact_end = (162 * 2400 + 691) / 48000
        recorder.record_score(ScorePoint(exact_end, 0.9, 1, True, True))

        report = recorder.snapshot()
        self.assertEqual(report.duration_seconds, exact_end)
        self.assertEqual(report.trend, ((report.duration_seconds, 0.9),))
        self.assertAlmostEqual(report.cough_coverage, 1.0 / exact_end)

    def test_coverage_is_zero_when_all_scores_are_below_threshold(self):
        recorder = SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=1.0)
        recorder.add_audio(16000, 16000)
        recorder.record_score(ScorePoint(1.0, 0.1, 0, False, False))

        self.assertEqual(recorder.cough_coverage, 0.0)

    def test_coverage_requires_a_finite_positive_window_size(self):
        for duration in (0.0, -0.1, float("inf"), float("nan")):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                SessionRecorder("test.wav", self.started_at, "YAMNet", 0.5, window_seconds=duration)
