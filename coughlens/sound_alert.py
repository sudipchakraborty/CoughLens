"""Play an alert without depending on the configured Windows system event sound."""

from collections.abc import Callable
from functools import lru_cache
from io import BytesIO
import logging
from math import sin, tau
from struct import pack
from threading import Thread
import wave

try:
    import winsound
except ImportError:
    winsound = None


_FREQUENCY_HZ = 880
_DURATION_MS = 240
_SAMPLE_RATE = 24_000


@lru_cache(maxsize=1)
def _tone_wav() -> bytes:
    frame_count = _SAMPLE_RATE * _DURATION_MS // 1000
    fade_frames = _SAMPLE_RATE // 125
    samples = (
        round(16_000 * sin(tau * _FREQUENCY_HZ * frame / _SAMPLE_RATE)
              * min(1, frame / fade_frames, (frame_count - 1 - frame) / fade_frames))
        for frame in range(frame_count)
    )
    buffer = BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, _SAMPLE_RATE, 0, "NONE", "not compressed"))
        audio.writeframes(pack(f"<{frame_count}h", *samples))
    return buffer.getvalue()


class SoundAlert:
    """! Play one short tone for a new event. Call play() from the UI thread."""

    def __init__(self, fallback: Callable[[], None]):
        """! Accept the caller's system-alert function for platforms without winsound."""
        self._fallback = fallback
        self._worker: Thread | None = None

    def play(self) -> None:
        """! Start playback without delaying image updates or inference."""
        if winsound is None:
            self._fallback()
        elif self._worker is None or not self._worker.is_alive():
            # Windows requires synchronous playback for in-memory WAV data.
            self._worker = Thread(target=self._play_windows, name="CoughLens sound alert", daemon=True)
            self._worker.start()

    @staticmethod
    def _play_windows() -> None:
        try:
            winsound.PlaySound(_tone_wav(), winsound.SND_MEMORY | winsound.SND_NODEFAULT)
        except RuntimeError:
            try:
                winsound.Beep(_FREQUENCY_HZ, _DURATION_MS)
            except RuntimeError:
                logging.getLogger(__name__).warning("Windows could not play the CoughLens alert.")
