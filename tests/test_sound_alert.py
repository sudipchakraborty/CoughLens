from io import BytesIO
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

from coughlens.sound_alert import SoundAlert


class SoundAlertTests(unittest.TestCase):
    def test_windows_plays_a_pcm_tone_without_blocking_the_caller(self):
        started, release, finished = Event(), Event(), Event()
        fallback = Mock()
        calls = []

        def play_sound(payload, flags):
            calls.append((payload, flags))
            started.set()
            release.wait(2)
            finished.set()

        native = SimpleNamespace(PlaySound=play_sound, SND_MEMORY=4, SND_NODEFAULT=2)
        with patch("coughlens.sound_alert.winsound", native):
            try:
                alert = SoundAlert(fallback)
                alert.play()
                self.assertTrue(started.wait(2))
                self.assertFalse(finished.is_set())
                alert.play()
            finally:
                release.set()
            self.assertTrue(finished.wait(2))

        (payload, flags), = calls
        self.assertEqual(flags, native.SND_MEMORY | native.SND_NODEFAULT)
        with wave.open(BytesIO(payload), "rb") as file:
            self.assertEqual((file.getnchannels(), file.getsampwidth()), (1, 2))
            self.assertGreater(file.getnframes() / file.getframerate(), 0.1)
            self.assertGreater(len(set(file.readframes(file.getnframes()))), 1)
        fallback.assert_not_called()

    def test_non_windows_uses_the_supplied_system_alert(self):
        fallback = Mock()
        with patch("coughlens.sound_alert.winsound", None):
            SoundAlert(fallback).play()
        fallback.assert_called_once_with()
