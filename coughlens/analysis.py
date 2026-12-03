"""Rate conversion, streaming score windows, and acoustic event grouping."""

from dataclasses import dataclass
from math import gcd, isfinite
from typing import Protocol

import numpy as np
from scipy.signal import resample_poly


class Predictor(Protocol):
    """! Fixed-window model interface. Implementations return one score in [0, 1]."""

    name: str
    sample_rate: int
    window_samples: int
    hop_samples: int
    threshold: float

    def predict(self, samples: np.ndarray) -> float: ...


@dataclass(frozen=True, slots=True)
class ScorePoint:
    """! A model result timestamped at the end of its window in source audio."""

    seconds: float
    score: float
    event_count: int
    active: bool
    new_event: bool


class StreamAnalyzer:
    """! Consume mono PCM blocks and score them without a UI, file, or microphone dependency."""

    def __init__(self, model: Predictor, input_rate: int, release_seconds: float = 0.75):
        """! Create fresh stream state at the supplied sample rate.

        @param model Fixed-window audio predictor. Uses its default onset threshold.
        @param input_rate Sample rate of incoming PCM blocks, in hertz.
        @param release_seconds Quiet interval required to re-arm event detection.
        """
        if input_rate <= 0 or model.sample_rate <= 0 or model.hop_samples <= 0:
            raise ValueError("Sample rates and model hop must be positive.")
        if not 0 < model.hop_samples <= model.window_samples or not 0 < model.threshold <= 1:
            raise ValueError("Invalid model window, hop, or threshold.")
        if not isfinite(release_seconds) or release_seconds <= 0:
            raise ValueError("Event release interval must be a positive number of seconds.")
        self.model = model
        self.input_rate = input_rate
        self.release_seconds = release_seconds
        divisor = gcd(input_rate, model.sample_rate)
        self._up = model.sample_rate // divisor
        self._down = input_rate // divisor
        self._tail_input_frames = self._input_index(model.window_samples) + 1
        self._buffer = np.empty(0, dtype=np.float32)
        self._buffer_start = 0
        self._received = 0
        self._scored_to = 0
        self._next_model_start = 0
        self._active = False
        self._quiet_since = None
        self._events = 0
        self._finished = False

    def _input_index(self, model_index: int) -> int:
        return (model_index * self._down + self._up - 1) // self._up

    def _evaluate(self, start: int, end: int, seconds: float) -> ScorePoint:
        frames = self._buffer[start - self._buffer_start:end - self._buffer_start]
        if self._up != self._down:
            frames = resample_poly(frames, self._up, self._down)
        frames = frames[:self.model.window_samples]
        if frames.size < self.model.window_samples:
            frames = np.pad(frames, (0, self.model.window_samples - frames.size))
        score = float(self.model.predict(frames))
        if not isfinite(score) or not 0 <= score <= 1:
            raise ValueError("The model returned an invalid cough score.")
        new_event = not self._active and score >= self.model.threshold
        if new_event:
            self._events += 1
            self._active = True
        if score >= self.model.threshold * 0.65:
            self._quiet_since = None
        elif self._active:
            if self._quiet_since is None:
                self._quiet_since = seconds
            if seconds - self._quiet_since >= self.release_seconds:
                self._active = False
        self._scored_to = end
        return ScorePoint(seconds, score, self._events, self._active, new_event)

    def push(self, samples: np.ndarray) -> list[ScorePoint]:
        """! Append one audio block in source order.

        @param samples Sequential mono PCM, in nominal full-scale units [-1, 1].
        @return New scores in timestamp order. An empty list means more audio is needed.
        """
        if self._finished:
            raise RuntimeError("Create a new analyzer after finishing a stream.")
        block = np.asarray(samples, dtype=np.float32)
        if block.ndim != 1 or not np.isfinite(block).all():
            raise ValueError("Expected a one-dimensional block of finite mono PCM samples.")
        if not block.size:
            return []
        self._buffer = np.concatenate((self._buffer, block))
        self._received += block.size
        points = []
        end_model = self._next_model_start + self.model.window_samples
        while (end := self._input_index(end_model)) <= self._received:
            start = self._input_index(self._next_model_start)
            points.append(self._evaluate(start, end, end_model / self.model.sample_rate))
            self._next_model_start += self.model.hop_samples
            end_model += self.model.hop_samples

        # Keep enough recent audio to anchor the final file score at the exact end.
        keep_from = min(self._input_index(self._next_model_start),
                        self._received - self._tail_input_frames)
        if keep_from > self._buffer_start:
            self._buffer = self._buffer[keep_from - self._buffer_start:].copy()
            self._buffer_start = keep_from
        return points

    def finish(self) -> list[ScorePoint]:
        """! Score the remaining file audio once, padding only clips shorter than a window."""
        if self._finished:
            return []
        self._finished = True
        if self._received <= self._scored_to:
            return []
        start = max(0, self._received - self._input_index(self.model.window_samples))
        return [self._evaluate(start, self._received, self._received / self.input_rate)]
