"""! Describe recorded cough-like audio coverage using configurable percent ranges."""

from bisect import bisect_left
from dataclasses import dataclass


_DEFAULT_VERY_LITTLE_MAX = 5.0
_DEFAULT_LITTLE_MAX = 20.0
_UNAVAILABLE = "Unavailable"


@dataclass(frozen=True, slots=True)
class AcousticReference:
    """! Display values for a measured share of recorded audio."""

    coverage: str
    label: str
    interval: str


@dataclass(frozen=True, slots=True)
class AcousticReferenceRanges:
    """! Percent boundaries for recording descriptors with inclusive upper ends.

    @param very_little_max_percent Upper bound of the first positive band.
    @param little_max_percent Upper bound of the next positive band.
    @exception ValueError Boundaries must increase from 0% to 100%, exclusive,
        and use at most two decimal places.
    """

    very_little_max_percent: float = _DEFAULT_VERY_LITTLE_MAX
    little_max_percent: float = _DEFAULT_LITTLE_MAX

    def __post_init__(self):
        lower, upper = self.very_little_max_percent, self.little_max_percent
        if (type(lower) not in (int, float) or type(upper) not in (int, float)
                or not 0 < lower < upper < 100
                or lower != round(lower, 2) or upper != round(upper, 2)):
            raise ValueError(
                "The lower boundary must be below the upper boundary. "
                "Use values between 0% and 100% with up to two decimal places."
            )

    def describe(self, fraction: float | None) -> AcousticReference:
        """! Classify the measured audio share before applying display rounding.

        @param fraction Share of recorded audio covered by flagged model windows, in [0, 1].
        @return Coverage text, a recording descriptor, and its applicable interval.
        """
        if fraction is None or not 0.0 <= fraction <= 1.0:
            return AcousticReference(_UNAVAILABLE, _UNAVAILABLE, _UNAVAILABLE)

        lower, upper = self.very_little_max_percent, self.little_max_percent
        ends = (0.0, lower / 100, upper / 100)
        band = bisect_left(ends, fraction)
        label, interval = (
            ("No cough-like audio detected", "0%"),
            ("Very little flagged audio", f">0% to {lower:g}%"),
            ("Little flagged audio", f">{lower:g}% to {upper:g}%"),
            ("More flagged audio", f">{upper:g}% to 100%"),
        )[band]

        # Add precision when rounding would make the displayed value land in another band.
        for places in range(1, 7):
            coverage = f"{fraction:.{places}%}"
            if bisect_left(ends, float(coverage[:-1]) / 100) == band:
                return AcousticReference(coverage, label, interval)
        return AcousticReference(f">{(0, lower, upper)[band - 1]:g}%", label, interval)
