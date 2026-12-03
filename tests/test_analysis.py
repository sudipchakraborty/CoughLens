import unittest

import numpy as np

from coughlens.analysis import StreamAnalyzer


class ToyEngine:
    sample_rate = 100
    window_samples = 100
    hop_samples = 25
    threshold = 0.5
    name = "Test predictor"

    def predict(self, samples):
        if samples.shape != (self.window_samples,):
            raise AssertionError(samples.shape)
        return float(np.max(samples))


class StreamAnalyzerTests(unittest.TestCase):
    def test_resampling_and_timestamps_are_independent_of_chunk_boundaries(self):
        samples = np.full(220, 0.8, dtype=np.float32)
        one_block = StreamAnalyzer(ToyEngine(), 137).push(samples)
        many = StreamAnalyzer(ToyEngine(), 137)
        chunks = [point for chunk in np.array_split(samples, 13) for point in many.push(chunk)]
        self.assertEqual(one_block, chunks)
        self.assertEqual([point.seconds for point in chunks], [1.0, 1.25, 1.5])
        self.assertEqual([point.new_event for point in chunks], [True, False, False])

    def test_distinct_events_require_a_gap_of_low_scores(self):
        samples = np.r_[np.ones(100), np.zeros(250), np.ones(100)].astype(np.float32)
        analyzer = StreamAnalyzer(ToyEngine(), 100)
        points = analyzer.push(samples)
        self.assertEqual(sum(point.new_event for point in points), 2)
        self.assertEqual(points[-1].event_count, 2)

    def test_eof_evaluates_a_short_nonempty_recording_once(self):
        analyzer = StreamAnalyzer(ToyEngine(), 100)
        self.assertEqual(analyzer.push(np.ones(30, dtype=np.float32)), [])
        tail, = analyzer.finish()
        self.assertEqual((tail.seconds, tail.score, tail.new_event), (0.3, 1.0, True))
        self.assertEqual(analyzer.finish(), [])

    def test_eof_skips_empty_and_already_scored_audio(self):
        empty = StreamAnalyzer(ToyEngine(), 100)
        exact = StreamAnalyzer(ToyEngine(), 100)
        exact.push(np.zeros(100, dtype=np.float32))
        self.assertEqual(empty.finish(), [])
        self.assertEqual(exact.finish(), [])
