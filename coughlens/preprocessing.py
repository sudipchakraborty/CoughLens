"""Stateful PCM filtering for live and recorded audio sources."""

from math import isfinite

import numpy as np
from scipy.signal import butter, sosfilt


class AudioPreprocessor:
    """! Apply a causal Butterworth band-pass filter to a sequential mono stream."""

    def __init__(
        self,
        sample_rate: int,
        *,
        low_hz: float = 80.0,
        high_hz: float = 5000.0,
        order: int = 4,
    ):
        """! Create independent filter state for one source or replay.

        @param sample_rate Source PCM sample rate in hertz.
        @param low_hz Lower cutoff in hertz.
        @param high_hz Upper cutoff in hertz, capped at 90% of Nyquist.
        @param order Butterworth prototype order.
        """
        if not isfinite(sample_rate) or sample_rate <= 0:
            raise ValueError("Sample rate must be positive and finite.")
        if not 0 < low_hz < high_hz or not isfinite(high_hz):
            raise ValueError("Filter cutoffs must be finite, positive, and increasing.")
        if not isinstance(order, (int, np.integer)) or order <= 0:
            raise ValueError("Filter order must be a positive integer.")
        high_hz = min(high_hz, sample_rate * 0.45)
        if high_hz <= low_hz:
            raise ValueError("Sample rate is too low for the filter's lower cutoff.")

        self._sections = butter(order, (low_hz, high_hz), btype="bandpass", fs=sample_rate, output="sos")
        self._state = np.zeros((self._sections.shape[0], 2), dtype=self._sections.dtype)

    def process(self, samples: np.ndarray) -> np.ndarray:
        """! Filter the next PCM block and carry its state into the next call.

        @param samples One-dimensional finite mono PCM samples in source order.
        @return Same-length mono float32 samples at the source rate, with no normalization.
        """
        block = np.asarray(samples, dtype=np.float32)
        if block.ndim != 1 or not np.isfinite(block).all():
            raise ValueError("Expected a one-dimensional block of finite mono PCM samples.")
        if not block.size:
            return block
        filtered, self._state = sosfilt(self._sections, block, zi=self._state)
        return filtered.astype(np.float32)
