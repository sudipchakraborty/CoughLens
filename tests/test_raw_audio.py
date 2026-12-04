"""Regression tests for the disk-backed capture and WAV export."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from coughlens.raw_audio import RawAudioCapture


class RawAudioCaptureTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.destination = Path(directory.name) / "raw.wav"
        self.capture = RawAudioCapture(44100)
        self.addCleanup(self.capture.close)

    def test_export_preserves_mono_float_samples_at_the_input_rate(self):
        samples = np.array([0.1234567, -0.0, -1.5, 2.0, 0.25], dtype=np.float32)
        self.capture.append(samples[:3])
        self.capture.append(samples[3:])

        self.assertEqual(self.capture.frames, 5)
        self.assertEqual(self.capture.export(str(self.destination)), self.destination)
        info = sf.info(self.destination)
        exported, rate = sf.read(self.destination, dtype="float32")

        self.assertEqual((info.format, info.subtype, info.channels, rate), ("WAV", "FLOAT", 1, 44100))
        np.testing.assert_array_equal(exported.view(np.uint32), samples.view(np.uint32))

    def test_export_can_be_repeated_after_appending_more_samples(self):
        samples = np.linspace(-1, 1, 262_145, dtype=np.float32)
        self.capture.append(samples)
        self.capture.export(self.destination)
        self.capture.append(np.array([0.75], dtype=np.float32))
        self.capture.export(self.destination)

        exported, _ = sf.read(self.destination, dtype="float32")
        self.assertEqual(exported.shape, (262_146,))
        np.testing.assert_array_equal(exported[:-1], samples)
        self.assertEqual(exported[-1], 0.75)

    def test_failed_replacement_preserves_existing_wav(self):
        sf.write(self.destination, [-0.625], 44100, subtype="FLOAT")
        self.capture.append(np.array([0.125], dtype=np.float32))

        with patch("coughlens.raw_audio.os.replace", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.capture.export(self.destination)

        exported, _ = sf.read(self.destination, dtype="float32")
        np.testing.assert_array_equal(exported, [-0.625])
        self.assertEqual(list(self.destination.parent.iterdir()), [self.destination])
        self.capture.export(self.destination)
        exported, _ = sf.read(self.destination, dtype="float32")
        np.testing.assert_array_equal(exported, [0.125])

    def test_empty_capture_does_not_overwrite_destination(self):
        sf.write(self.destination, [-0.625], 44100, subtype="FLOAT")
        self.capture.append(np.empty(0, dtype=np.float32))

        with self.assertRaises(ValueError):
            self.capture.export(self.destination)

        exported, _ = sf.read(self.destination, dtype="float32")
        np.testing.assert_array_equal(exported, [-0.625])

    def test_exports_as_rf64_when_frames_exceed_wav_capacity(self):
        self.capture.append(np.array([-0.25, 0.25], dtype=np.float32))

        with patch("coughlens.raw_audio._MAX_WAV_FRAMES", 1):
            self.capture.export(self.destination)

        self.assertEqual(sf.info(self.destination).format, "RF64")
        exported, _ = sf.read(self.destination, dtype="float32")
        np.testing.assert_array_equal(exported, [-0.25, 0.25])

    def test_close_is_idempotent_and_releases_recording(self):
        self.capture.append(np.array([0.125], dtype=np.float32))
        self.capture.close()
        self.capture.close()

        with self.assertRaises(ValueError):
            self.capture.export(self.destination)
        with self.assertRaises(ValueError):
            self.capture.append(np.array([0.25], dtype=np.float32))
        self.assertFalse(self.destination.exists())
