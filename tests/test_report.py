from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from coughlens.report import ReportStore, export_session_pdf
from coughlens.report_reference import AcousticReferenceRanges
from coughlens.report_settings import ReportSettings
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

    def test_a4_report_includes_cough_coverage_separately_from_peak(self):
        import pypdfium2

        with TemporaryDirectory() as directory:
            destination = Path(directory) / "session.pdf"
            export_session_pdf(replace(_session(), cough_coverage=0.375), destination)
            with pypdfium2.PdfDocument(destination) as pdf:
                self.assertEqual(len(pdf), 1)
                page = pdf[0]
                width, height = page.get_size()
                text = page.get_textpage().get_text_range()

        self.assertAlmostEqual(width, 210 * 72 / 25.4, places=3)
        self.assertAlmostEqual(height, 297 * 72 / 25.4, places=3)
        self.assertRegex(text, r"COUGH IN RECORDING\s+37\.5%")
        self.assertRegex(text, r"PEAK COUGH SCORE\s+85\.7%")
        self.assertIn("share of captured audio", text)
        self.assertIn("Recent cough-score trend", text)

    def test_scan_details_use_the_original_timestamp_and_measured_duration(self):
        import pypdfium2

        with TemporaryDirectory() as directory:
            destination = export_session_pdf(_session(), Path(directory) / "session.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                text = pdf[0].get_textpage().get_text_range()

        self.assertRegex(text, r"SCAN TIME\s+03 Dec 2026, 12:15:00 UTC\+05:30")
        self.assertRegex(text, r"SCAN DURATION\s+0\.975 s")

    def test_report_prints_the_snapshot_band_and_reviewer_comment(self):
        import pypdfium2

        settings = ReportSettings(
            reference_ranges=AcousticReferenceRanges(7.2, 30.5),
            reviewer_comment="Reviewed recording.\nDiscussed follow-up.",
        )
        report = replace(_session(), settings=settings, cough_coverage=0.0720001)
        with TemporaryDirectory() as directory:
            destination = export_session_pdf(report, Path(directory) / "session.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                page = pdf[0]
                text = page.get_textpage().get_text_range()
                self.assertEqual(len(pdf), 1)

        self.assertRegex(text, r"COUGH IN RECORDING\s+7\.20001%")
        self.assertRegex(text, r"RECORDING DESCRIPTOR\s+Little flagged audio")
        self.assertRegex(text, r"CONFIGURED REFERENCE INTERVAL\s+>7\.2% to 30\.5%")
        self.assertRegex(text, r"REVIEWER COMMENT\s+Reviewed recording\.\s+Discussed follow-up\.")
        self.assertIn("Medical urgency depends on symptoms and clinical evaluation.", text)
        self.assertRegex(text, r"seek emergency help")

    def test_report_wraps_the_maximum_comment_with_no_omitted_characters(self):
        import pypdfium2

        comment = f"{'W' * 119}\n{'W' * 118}\nW"
        settings = ReportSettings(reviewer_comment=comment)
        with TemporaryDirectory() as directory:
            destination = export_session_pdf(replace(_session(), settings=settings), Path(directory) / "session.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                text = pdf[0].get_textpage().get_text_range()
                self.assertEqual(len(pdf), 1)
        self.assertEqual(text.split("REVIEWER COMMENT", 1)[1].split("VERIFIED BY", 1)[0].count("W"), 238)

    def test_report_includes_the_saved_patient_and_verification_fields(self):
        import pypdfium2

        settings = ReportSettings(
            patient_name="Zoë Alexandra Elizabeth Catherine Montgomery Whitfield",
            doctor_name="Dr. A. Rao",
            laboratory_name="Northside Audio Lab",
            verified_by="R. Sen",
        )
        with TemporaryDirectory() as directory:
            report = replace(_session(), settings=settings)
            destination = export_session_pdf(report, Path(directory) / "session.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                text = pdf[0].get_textpage().get_text_range()

        self.assertIn(
            "PATIENT NAME Zoë Alexandra Elizabeth Catherine Montgomery Whitfield",
            " ".join(text.split()),
        )
        self.assertRegex(text, r"DOCTOR NAME\s+Dr\. A\. Rao")
        self.assertRegex(text, r"LABORATORY NAME\s+Northside Audio Lab")
        self.assertRegex(text, r"VERIFIED BY\s+R\. Sen")

    def test_maximum_length_names_fit_the_report_columns(self):
        import pypdfium2

        settings = ReportSettings(
            patient_name="W" * 128,
            doctor_name="M" * 128,
            laboratory_name="O" * 128,
            verified_by="A" * 128,
        )
        with TemporaryDirectory() as directory:
            report = replace(_session(), settings=settings)
            destination = export_session_pdf(report, Path(directory) / "session.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                self.assertEqual(len(pdf), 1)
                text = pdf[0].get_textpage().get_text_range()

        self.assertRegex(text, r"PATIENT NAME\s+W+\s+W+\.\.\.")
        self.assertRegex(text, r"DOCTOR NAME\s+M+\s+M+\.\.\.")
        self.assertRegex(text, r"LABORATORY NAME\s+O+\s+O+\.\.\.")
        self.assertRegex(text, r"VERIFIED BY\s+A+\s+A+\.\.\.")

    def test_blank_signature_does_not_embed_an_image(self):
        import pypdfium2

        with TemporaryDirectory() as directory:
            destination = export_session_pdf(_session(), Path(directory) / "session.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                page = pdf[0]
                self.assertFalse(list(page.get_objects(filter=[pypdfium2.raw.FPDF_PAGEOBJ_IMAGE])))
                text = page.get_textpage().get_text_range()

        self.assertRegex(text, r"VERIFIED BY\s+Not provided")
        self.assertRegex(text, r"SIGNATURE\s+Not provided")

    def test_signature_pdf_image_preserves_aspect_ratio_and_alpha(self):
        from PIL import Image
        import pypdfium2

        with BytesIO() as png:
            image = Image.new("RGBA", (80, 20), (0, 0, 0, 0))
            ink = (122, 23, 99)
            image.paste((*ink, 255), (25, 5, 55, 15))
            image.save(png, format="PNG")
            settings = ReportSettings(signature_png=png.getvalue())

        with TemporaryDirectory() as directory:
            report = replace(_session(), settings=settings)
            destination = export_session_pdf(report, Path(directory) / "signed.pdf")
            with pypdfium2.PdfDocument(destination) as pdf:
                page = pdf[0]
                images = list(page.get_objects(filter=[pypdfium2.raw.FPDF_PAGEOBJ_IMAGE]))
                self.assertEqual(len(images), 1)
                signature = images[0]
                self.assertEqual(signature.get_px_size(), (80, 20))
                left, bottom, right, top = signature.get_bounds()
                self.assertAlmostEqual((right - left) / (top - bottom), 4.0, places=3)
                rendered = page.render().to_pil().convert("RGB")
                middle_y = int(page.get_height() - (top + bottom) / 2)
                self.assertEqual(rendered.getpixel((int((left + right) / 2), middle_y)), ink)
                self.assertEqual(
                    rendered.getpixel((int(left + 5), middle_y)),
                    rendered.getpixel((int(left - 2), middle_y)),
                )

    def test_failed_render_preserves_previous_file_and_removes_temporary_file(self):
        with TemporaryDirectory() as directory:
            destination = Path(directory) / "report.pdf"
            destination.write_bytes(b"previous report")
            with patch("coughlens.report._draw_report", side_effect=OSError("Disk error")):
                with self.assertRaisesRegex(OSError, "Disk error"):
                    export_session_pdf(_session(), destination)

            self.assertEqual(destination.read_bytes(), b"previous report")
            self.assertEqual(list(Path(directory).iterdir()), [destination])


class ReportStoreTests(unittest.TestCase):
    def test_fresh_store_discovers_unique_reports_in_session_order(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary) / "saved reports"
            store = ReportStore(directory)
            self.assertEqual(store.list_reports(), [])
            earlier = _session()
            later = replace(earlier, started_at=datetime(2026, 12, 3, 7, tzinfo=timezone.utc))
            latest_path = store.save(later)
            first_path = store.save(earlier)
            second_path = store.save(earlier)
            (directory / "user-export.pdf").write_bytes(b"unrelated PDF")
            (directory / ".coughlens-partial.pdf").write_bytes(b"partial report")
            entries = ReportStore(directory).list_reports()

            self.assertEqual(entries[0].path, latest_path)
            self.assertEqual(entries[0].started_at, later.started_at)
            self.assertCountEqual([entry.path for entry in entries[1:]], [first_path, second_path])
            self.assertNotEqual(first_path, second_path)
            for path in (first_path, second_path, latest_path):
                self.assertEqual(path.parent, directory)
                self.assertTrue(path.read_bytes().startswith(b"%PDF-"))

    def test_failed_save_does_not_add_a_report_or_a_partial_file(self):
        with TemporaryDirectory() as directory:
            store = ReportStore(directory)
            first = store.save(_session())
            prior_content = first.read_bytes()
            with patch("coughlens.report._draw_report", side_effect=OSError("Disk error")):
                with self.assertRaisesRegex(OSError, "Disk error"):
                    store.save(_session())
            self.assertEqual(list(Path(directory).iterdir()), [first])
            self.assertEqual(first.read_bytes(), prior_content)
