"""Regression tests for the live and file audio adapters."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import sounddevice as sd
import soundfile as sf

from coughlens.audio import AudioSourceError, FileSource, MicrophoneSource, read_audio


class AudioFileTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "sample.wav"
        frames = np.tile([[0.5, -0.25], [0.0, 0.25]], (215, 1))
        sf.write(self.path, frames, 8000, subtype="FLOAT")

    def test_stereo_samples_reach_consumer_as_mono_float32(self):
        source = FileSource(self.path, block_ms=50, pace=False)
        source.start()
        self.addCleanup(source.close)

        self.assertEqual(source.sample_rate, 8000)
        first = source.read()
        last = source.read()
        self.assertEqual(first.shape, (400,))
        self.assertEqual(last.shape, (30,))
        self.assertEqual(first.dtype, np.float32)
        np.testing.assert_array_equal(first, 0.125)
        np.testing.assert_array_equal(last, 0.125)
        with self.assertRaises(EOFError):
            source.read()

    def test_full_file_decoder_returns_mono_and_sample_rate(self):
        samples, rate = read_audio(self.path)

        self.assertEqual(rate, 8000)
        self.assertEqual(samples.shape, (430,))
        self.assertEqual(samples.dtype, np.float32)
        np.testing.assert_array_equal(samples, 0.125)

    def test_replay_timeout_does_not_consume_the_next_block(self):
        source = FileSource(self.path, block_ms=50)
        with patch("coughlens.audio.time.monotonic", return_value=5.0):
            source.start()
            self.addCleanup(source.close)
            self.assertEqual(source.read(timeout=0).shape, (400,))
            self.assertIsNone(source.read(timeout=0))

        with patch("coughlens.audio.time.monotonic", return_value=5.1):
            self.assertEqual(source.read(timeout=0).shape, (30,))

    def test_loop_replays_file_from_its_start_at_the_next_due_time(self):
        sf.write(self.path, [0.125, 0.25, -0.5], 8, subtype="FLOAT")
        source = FileSource(self.path, block_ms=250, loop=True)
        self.addCleanup(source.close)

        with patch("coughlens.audio.time.monotonic", return_value=5.0) as clock:
            source.start()
            np.testing.assert_array_equal(source.read(timeout=0), [0.125, 0.25])
            clock.return_value = 5.25
            np.testing.assert_array_equal(source.read(timeout=0), [-0.5])
            clock.return_value = 5.374
            self.assertIsNone(source.read(timeout=0))
            clock.return_value = 5.375
            np.testing.assert_array_equal(source.read(timeout=0), [0.125, 0.25])
            self.assertIsNone(source.read(timeout=0))

    def test_empty_looping_source_reaches_end_of_file(self):
        sf.write(self.path, np.empty(0, dtype=np.float32), 8000, subtype="FLOAT")
        source = FileSource(self.path, pace=False, loop=True)
        source.start()
        self.addCleanup(source.close)

        with self.assertRaises(EOFError):
            source.read()


class FakeStream:
    """Keep the real adapter callback and queue outside the hardware double."""

    def __init__(self, *, device, samplerate, channels, dtype, blocksize, callback,
                 finished_callback):
        self.samplerate = samplerate
        self.callback = callback
        self.finished_callback = finished_callback
        self.active = False

    def start(self):
        self.active = True

    def close(self, ignore_errors=True):
        self.active = False


class MicrophoneTests(unittest.TestCase):
    def setUp(self):
        device = {
            "name": "Test microphone", "index": 1, "hostapi": 0,
            "max_input_channels": 1, "max_output_channels": 0,
            "default_low_input_latency": 0.01, "default_low_output_latency": 0,
            "default_high_input_latency": 0.1, "default_high_output_latency": 0,
            "default_samplerate": 48000,
        }
        self.query = patch("coughlens.audio.sd.query_devices", return_value=device)
        self.stream = patch("coughlens.audio.sd.InputStream", side_effect=FakeStream)
        self.query.start()
        self.factory = self.stream.start()
        self.addCleanup(self.query.stop)
        self.addCleanup(self.stream.stop)
        self.source = MicrophoneSource(1)
        self.source.start()
        self.addCleanup(self.source.close)
        self.push_callback = self.factory.call_args.kwargs["callback"]

    def test_callback_buffers_are_copied_before_portaudio_reuses_them(self):
        block = np.array([[0.5], [-0.25]], dtype=np.float32)
        self.push_callback(block, len(block), None, None)
        block.fill(0.0)

        self.assertEqual(self.source.sample_rate, 48000)
        np.testing.assert_array_equal(self.source.read(0), [0.5, -0.25])
        self.assertIsNone(self.source.read(0))

    def test_capture_overflow_surfaces_as_discontinuity(self):
        block = np.zeros((2, 1), dtype=np.float32)
        with self.assertRaises(sd.CallbackAbort):
            self.push_callback(block, len(block), None, "input overflow")

        with self.assertRaises(AudioSourceError):
            self.source.read(0)

    def test_unexpected_stream_exit_surfaces_to_the_consumer(self):
        self.factory.call_args.kwargs["finished_callback"]()

        with self.assertRaises(AudioSourceError):
            self.source.read(0)
