from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from coughlens.report import export_session_pdf
from coughlens.session import SessionReport


def _session() -> SessionReport:
    return SessionReport(
        source="Microphone Array",
        started_at=datetime(2026, 12, 3, 12, 15, tzinfo=timezone(timedelta(hours=5, minutes=30))),
        duration_seconds=0.975,
        model_name="YAMNet",
        threshold=0.5,
        state="In progress",
        latest_score=0.857,
        peak_score=0.857,
        event_count=1,
        trend=((0.975, 0.857),),
    )


class ExportSessionPdfTests(unittest.TestCase):
    def test_one_point_session_exports_to_unicode_destination(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "CoughLens résumé परीक्षण.pdf"
            exported = export_session_pdf(_session(), destination)
            content = destination.read_bytes()

        self.assertEqual(exported, destination)
        self.assertTrue(content.startswith(b"%PDF-"))
        self.assertTrue(content.rstrip().endswith(b"%%EOF"))
        self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", content)), 1)

    def test_failed_render_preserves_previous_file_and_removes_temporary_file(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "report.pdf"
            destination.write_bytes(b"previous report")
            with patch("coughlens.report._draw_report", side_effect=OSError("Disk error")):
                with self.assertRaisesRegex(OSError, "Disk error"):
                    export_session_pdf(_session(), destination)

            self.assertEqual(destination.read_bytes(), b"previous report")
            self.assertEqual(list(Path(directory).iterdir()), [destination])
