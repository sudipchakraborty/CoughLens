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
