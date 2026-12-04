"""Audio-session metadata and immutable report snapshots."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from math import isfinite
from typing import TYPE_CHECKING

from .report_settings import ReportSettings

if TYPE_CHECKING:
    from .analysis import ScorePoint


REPORT_TREND_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class SessionReport:
    """! Report values for one session at a single point in time.

    The trend contains (elapsed seconds, fractional score) pairs from recent audio.
    The peak score and event count cover the whole session up to the snapshot.
    Cough coverage is the fraction of recorded time covered by positive model windows.
    Report settings were frozen when the scan was requested.
    """

    source: str
    started_at: datetime
    duration_seconds: float
    model_name: str
    threshold: float
    state: str
    latest_score: float
    peak_score: float
    event_count: int
    trend: tuple[tuple[float, float], ...]
    cough_coverage: float | None = None
    settings: ReportSettings = field(default_factory=ReportSettings)

    def summary_text(self) -> str:
        """! Format a plain-text session summary for the clipboard."""
        lines = [
            "CoughLens session summary",
            f"Source  {self.source}",
            f"Started  {self.started_at.isoformat(sep=' ', timespec='seconds')}",
            f"Audio duration  {self.duration_seconds:.2f} s",
            f"Status  {self.state}",
            f"Model  {self.model_name}",
            f"Event threshold  {self.threshold:.1%}",
            f"Latest cough score  {self.latest_score:.1%}",
            f"Peak cough score  {self.peak_score:.1%}",
            f"Detected events  {self.event_count}",
        ]
        if self.cough_coverage is not None:
            lines.append(f"Cough in Recording  {self.cough_coverage:.1%}")
        lines.append("Acoustic sound detection only. The scores have no clinical interpretation.")
        return "\n".join(lines)


class SessionRecorder:
    """! Collect report metrics without storing raw audio or depending on Qt."""

    def __init__(
        self,
        source: str,
        started_at: datetime,
        model_name: str,
        threshold: float,
        *,
        window_seconds: float | None = None,
        settings: ReportSettings | None = None,
    ):
        """! Start fresh metrics for the given source and detector configuration.

        @param source Display name of the audio input.
        @param started_at Local start time of the session.
        @param model_name Display name of the scoring model.
        @param threshold Fractional model score that marks a window positive.
        @param window_seconds Model window duration, or None to omit coverage.
        @param settings Report labels and signature to retain across session snapshots.
        """
        if window_seconds is not None and (not isfinite(window_seconds) or window_seconds <= 0):
            raise ValueError("Model window duration must be positive and finite.")
        self.source = source
        self.started_at = started_at
        self.model_name = model_name
        self.threshold = threshold
        self.settings = settings if settings is not None else ReportSettings()
        self.state = "In progress"
        self._duration_seconds = Fraction()
        self._latest: ScorePoint | None = None
        self._peak = 0.0
        self._trend: deque[tuple[float, float]] = deque()
        self._window_seconds = window_seconds
        self._coverage_end = 0.0
        self._covered_seconds = 0.0

    def add_audio(self, frames: int, sample_rate: int) -> None:
        """! Advance the session input duration using only the block's size and rate."""
        # Keep the sum exact so a score at the final frame remains within the report duration.
        self._duration_seconds += Fraction(frames, sample_rate)

    def record_score(self, point: ScorePoint) -> None:
        """! Record a time-ordered score after adding its corresponding input frames."""
        self._latest = point
        self._peak = max(self._peak, point.score)
        if self._window_seconds is not None and point.score >= self.threshold:
            end = min(point.seconds, float(self._duration_seconds))
            # Ordered fixed-size windows can extend the union only beyond its current end.
            start = max(0.0, point.seconds - self._window_seconds, self._coverage_end)
            if end > start:
                self._covered_seconds += end - start
                self._coverage_end = end
        self._trend.append((point.seconds, point.score))
        earliest = point.seconds - REPORT_TREND_SECONDS
        while self._trend and self._trend[0][0] < earliest:
            self._trend.popleft()

    @property
    def cough_coverage(self) -> float | None:
        """! Return the positive-window fraction of captured audio, or None when unavailable."""
        if self._window_seconds is None or self._latest is None:
            return None
        duration = float(self._duration_seconds)
        if duration <= 0:
            return 0.0
        return min(1.0, self._covered_seconds / duration)

    def snapshot(self) -> SessionReport | None:
        """! Freeze the current report, or return None until the first model result."""
        if self._latest is None:
            return None
        duration = float(self._duration_seconds)
        if self._window_seconds is None:
            duration = max(duration, self._latest.seconds)
        earliest = duration - REPORT_TREND_SECONDS
        return SessionReport(
            self.source, self.started_at, duration, self.model_name, self.threshold, self.state,
            self._latest.score, self._peak, self._latest.event_count,
            tuple(point for point in self._trend if point[0] >= earliest),
            self.cough_coverage,
            self.settings,
        )
