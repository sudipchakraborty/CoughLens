"""Audio-session metadata and immutable report snapshots."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .analysis import ScorePoint


REPORT_TREND_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class SessionReport:
    """! Report values for one session at a single point in time.

    The trend contains (elapsed seconds, fractional score) pairs from recent audio.
    The peak score and event count cover the whole session up to the snapshot.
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

    def summary_text(self) -> str:
        """! Format a plain-text session summary for the clipboard."""
        return "\n".join((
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
            "Acoustic sound detection only. The scores have no clinical interpretation.",
        ))


class SessionRecorder:
    """! Collect report metrics without storing raw audio or depending on Qt."""

    def __init__(self, source: str, started_at: datetime, model_name: str, threshold: float):
        """! Start fresh metrics for the given source and detector configuration."""
        self.source = source
        self.started_at = started_at
        self.model_name = model_name
        self.threshold = threshold
        self.state = "In progress"
        self._duration_seconds = 0.0
        self._latest: ScorePoint | None = None
        self._peak = 0.0
        self._trend: deque[tuple[float, float]] = deque()

    def add_audio(self, frames: int, sample_rate: int) -> None:
        """! Advance the session input duration using only the block's size and rate."""
        self._duration_seconds += frames / sample_rate

    def record_score(self, point: ScorePoint) -> None:
        """! Record the next time-ordered score and discard older trend points."""
        self._latest = point
        self._peak = max(self._peak, point.score)
        self._trend.append((point.seconds, point.score))
        earliest = point.seconds - REPORT_TREND_SECONDS
        while self._trend and self._trend[0][0] < earliest:
            self._trend.popleft()

    def snapshot(self) -> SessionReport | None:
        """! Freeze the current report, or return None until the first model result."""
        if self._latest is None:
            return None
        duration = max(self._duration_seconds, self._latest.seconds)
        earliest = duration - REPORT_TREND_SECONDS
        return SessionReport(
            self.source, self.started_at, duration, self.model_name, self.threshold, self.state,
            self._latest.score, self._peak, self._latest.event_count,
            tuple(point for point in self._trend if point[0] >= earliest),
        )
