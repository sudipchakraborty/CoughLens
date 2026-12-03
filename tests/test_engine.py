"""Regression checks for model acquisition and the YAMNet inference boundary."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from coughlens.engine import DEFAULT_MODEL_PATH, CoughEngine, fetch_model


class ModelAcquisitionTests(unittest.TestCase):
    def test_wrong_download_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "yamnet.tflite"
            destination.write_bytes(b"previous file")
            response = MagicMock()
            response.__enter__.return_value.read.return_value = b"invalid download"

            with patch("coughlens.engine.urlopen", return_value=response):
                with self.assertRaisesRegex(RuntimeError, "integrity check"):
                    fetch_model(destination)

            self.assertEqual(destination.read_bytes(), b"previous file")

    def test_missing_model_explains_that_setup_is_required(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(FileNotFoundError, "download"):
                CoughEngine(Path(directory) / "absent.tflite")


@unittest.skipUnless(DEFAULT_MODEL_PATH.is_file(), "download the YAMNet model first")
class InferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = CoughEngine()

    def test_silence_has_a_bounded_low_cough_score(self):
        score = self.engine.predict(np.zeros(15600, dtype=np.float32))
        self.assertGreaterEqual(score, 0.0)
        self.assertLess(score, 0.1)

    def test_window_requires_exactly_one_mono_patch(self):
        with self.assertRaisesRegex(ValueError, "15600 mono samples"):
            self.engine.predict(np.zeros((15600, 2), dtype=np.float32))

    def test_nonfinite_audio_is_rejected(self):
        window = np.zeros(15600, dtype=np.float32)
        window[-1] = np.nan
        with self.assertRaisesRegex(ValueError, "finite samples"):
            self.engine.predict(window)
