"""Boundary and presentation checks for recording descriptors."""

import unittest

from coughlens.report_reference import AcousticReferenceRanges


class AcousticReferenceRangesTests(unittest.TestCase):
    def test_recording_bands_include_their_upper_bounds(self):
        ranges = AcousticReferenceRanges(7.25, 20.5)
        cases = (
            (0.0, "No cough-like audio detected", "0%"),
            (0.00001, "Very little flagged audio", ">0% to 7.25%"),
            (0.0725, "Very little flagged audio", ">0% to 7.25%"),
            (0.07250001, "Little flagged audio", ">7.25% to 20.5%"),
            (0.205, "Little flagged audio", ">7.25% to 20.5%"),
            (0.20500001, "More flagged audio", ">20.5% to 100%"),
            (1.0, "More flagged audio", ">20.5% to 100%"),
        )
        for fraction, label, interval in cases:
            with self.subTest(fraction=fraction):
                reference = ranges.describe(fraction)
                self.assertEqual(reference.label, label)
                self.assertEqual(reference.interval, interval)

    def test_display_distinguishes_small_positive_coverage_and_boundaries(self):
        ranges = AcousticReferenceRanges()
        self.assertEqual(ranges.describe(0.00123).coverage, "0.1%")
        self.assertEqual(ranges.describe(0.0001).coverage, "0.01%")
        self.assertEqual(ranges.describe(0.05001).coverage, "5.001%")
        self.assertEqual(ranges.describe(0.2).coverage, "20.0%")

    def test_missing_coverage_has_no_band(self):
        reference = AcousticReferenceRanges().describe(None)
        self.assertEqual(reference.coverage, "Unavailable")
        self.assertEqual(reference.label, "Unavailable")
        self.assertEqual(reference.interval, "Unavailable")

    def test_thresholds_are_ordered_finite_percentages_with_two_decimal_places(self):
        for lower, upper in (
            (0, 20), (5, 100), (5, 5), (15, 10), (float("nan"), 10),
            (2, float("inf")), (True, 20), ("5", 20), (0.005, 20),
        ):
            with self.subTest(lower=lower, upper=upper):
                with self.assertRaises(ValueError):
                    AcousticReferenceRanges(lower, upper)
