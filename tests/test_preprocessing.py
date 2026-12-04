import unittest

import numpy as np

from coughlens.preprocessing import AudioPreprocessor


class AudioPreprocessorTests(unittest.TestCase):
    def test_chunking_preserves_filter_state_and_leaves_input_intact(self):
        raw = np.random.default_rng(7).uniform(-0.2, 0.2, size=4096).astype(np.float32)
        original = raw.copy()
        whole = AudioPreprocessor(48000).process(raw)
        streaming = AudioPreprocessor(48000)
        chunked = np.concatenate([streaming.process(block) for block in np.split(raw, [37, 404, 3000])])

        self.assertEqual(whole.shape, raw.shape)
        self.assertEqual(whole.dtype, np.float32)
        self.assertFalse(np.shares_memory(whole, raw))
        np.testing.assert_array_equal(raw, original)
        np.testing.assert_array_equal(chunked, whole)

    def test_default_band_pass_preserves_midrange_and_attenuates_out_of_band_audio(self):
        sample_rate = 48000
        seconds = np.arange(sample_rate) / sample_rate

        for frequency, lower, upper in ((20, 0, 0.01), (800, 0.13, 0.15), (12000, 0, 0.01)):
            with self.subTest(frequency=frequency):
                raw = 0.2 * np.sin(2 * np.pi * frequency * seconds)
                filtered = AudioPreprocessor(sample_rate).process(raw)
                rms = float(np.sqrt(np.mean(filtered[sample_rate // 2:] ** 2)))
                self.assertGreaterEqual(rms, lower)
                self.assertLess(rms, upper)

    def test_filter_accepts_lower_sample_rates_and_custom_cutoffs(self):
        sample_rate = 8000
        seconds = np.arange(sample_rate) / sample_rate
        raw = 0.2 * np.sin(2 * np.pi * 800 * seconds)

        default = AudioPreprocessor(sample_rate).process(raw)
        narrow = AudioPreprocessor(sample_rate, low_hz=100, high_hz=300, order=2).process(raw)

        self.assertGreater(float(np.std(default[sample_rate // 2:])), 0.13)
        self.assertLess(float(np.std(narrow[sample_rate // 2:])), 0.02)

    def test_invalid_pcm_does_not_advance_filter_state(self):
        raw = np.full(100, 0.2, dtype=np.float32)
        streaming = AudioPreprocessor(16000)

        for invalid in (np.array([np.nan]), np.zeros((3, 2))):
            with self.assertRaises(ValueError):
                streaming.process(invalid)
        empty = streaming.process(np.empty(0))

        self.assertEqual(empty.dtype, np.float32)
        self.assertEqual(empty.size, 0)
        np.testing.assert_array_equal(streaming.process(raw), AudioPreprocessor(16000).process(raw))

    def test_invalid_filter_parameters_are_rejected(self):
        for sample_rate, settings in (
            (0, {}), (100, {}), (16000, {"low_hz": 0}), (16000, {"high_hz": float("inf")}),
            (16000, {"low_hz": 900, "high_hz": 400}), (16000, {"order": 0}),
            (16000, {"order": 2.5}),
        ):
            with self.subTest(sample_rate=sample_rate, settings=settings), self.assertRaises(ValueError):
                AudioPreprocessor(sample_rate, **settings)
