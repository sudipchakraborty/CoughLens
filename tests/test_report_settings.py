"""Local report settings persistence and signature import checks."""

import base64
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from coughlens.report_reference import AcousticReferenceRanges
from coughlens.report_settings import MAX_REPORT_NAME_LENGTH, ReportSettings, ReportSettingsStore, load_signature_image


class ReportSettingsTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.store = ReportSettingsStore(self.directory / "local" / "report-settings.json")

    def test_missing_settings_return_defaults_without_creating_a_file(self):
        self.assertEqual(self.store.load(), ReportSettings())
        self.assertFalse(self.store.path.exists())

    def test_loads_version_one_identity_and_signature_with_reference_defaults(self):
        self.store.path.parent.mkdir()
        with BytesIO() as stream, Image.new("RGBA", (8, 4)) as image:
            image.save(stream, format="PNG")
            signature = stream.getvalue()
        self.store.path.write_text(json.dumps({
            "version": 1,
            "patient_name": "Existing patient",
            "doctor_name": "Existing doctor",
            "laboratory_name": "Existing laboratory",
            "verified_by": "Existing verifier",
            "signature_png": base64.b64encode(signature).decode("ascii"),
        }), encoding="utf-8")

        self.assertEqual(self.store.load(), ReportSettings(
            "Existing patient", "Existing doctor", "Existing laboratory", "Existing verifier", signature,
        ))

    def test_reference_ranges_and_multiline_reviewer_comment_round_trip(self):
        settings = ReportSettings(
            reference_ranges=AcousticReferenceRanges(2.75, 33.3),
            reviewer_comment="Recording reviewed.\nFollow-up noted by Dr. Álvarez.",
        )
        self.store.save(settings)
        self.assertEqual(self.store.load(), settings)
        self.assertEqual(json.loads(self.store.path.read_text(encoding="utf-8"))["version"], 2)

    def test_invalid_v2_recording_references_are_rejected(self):
        self.store.path.parent.mkdir()
        for values in (
            {"reference_ranges": []},
            {"reference_ranges": {"very_little_max_percent": 50, "little_max_percent": 40}},
            {"reviewer_comment": "X" * 241},
            {"reviewer_comment": "One\nTwo\nThree\nFour"},
            {"reviewer_comment": "Control\x00"},
            {"reviewer_comment": "Unicode\u2028separator"},
        ):
            with self.subTest(values=values):
                self.store.path.write_text(json.dumps({"version": 2, **values}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    self.store.load()

    def test_saved_names_and_signature_survive_removal_of_original_image(self):
        source = self.directory / "signature.png"
        with Image.new("RGBA", (60, 20), (15, 26, 37, 96)) as image:
            image.save(source)
        settings = ReportSettings(
            patient_name="রিয়া সেন",
            doctor_name="Dr. Álvarez",
            laboratory_name="検査室",
            verified_by="É. Roy",
            signature_png=load_signature_image(source),
        )

        self.assertEqual(self.store.save(settings), self.store.path)
        source.unlink()

        raw = self.store.path.read_text(encoding="utf-8")
        self.assertIn("রিয়া সেন", raw)
        self.assertEqual(ReportSettingsStore(self.store.path).load(), settings)
        with Image.open(BytesIO(settings.signature_png)) as signature:
            self.assertEqual(signature.getpixel((30, 10)), (15, 26, 37, 96))

    def test_invalid_settings_file_reports_an_error(self):
        self.store.path.parent.mkdir()
        invalid = (
            b"{broken",
            b"\xff",
            b"[]",
            b'{"version": true}',
            b'{"version": 1, "patient_name": []}',
            b'{"version": 1, "doctor_name": "one\\ntwo"}',
            b'{"version": 1, "verified_by": "\\ud800"}',
            b'{"version": 1, "signature_png": "invalid@base64"}',
            json.dumps({"version": 1, "signature_png": base64.b64encode(b"not a PNG").decode()}).encode(),
        )
        for contents in invalid:
            with self.subTest(contents=contents):
                self.store.path.write_bytes(contents)
                with self.assertRaises(ValueError):
                    self.store.load()

    def test_validate_before_overwriting_existing_settings(self):
        original = ReportSettings(patient_name="Original patient")
        self.store.save(original)
        invalid = (
            replace(original, patient_name="A" * (MAX_REPORT_NAME_LENGTH + 1)),
            replace(original, signature_png=b"not a PNG"),
            replace(original, reviewer_comment="A" * 241),
        )
        for settings in invalid:
            with self.subTest(settings=settings):
                with self.assertRaises(ValueError):
                    self.store.save(settings)
                self.assertEqual(self.store.load(), original)

    def test_failed_atomic_replace_keeps_existing_settings_and_cleans_up(self):
        original = ReportSettings(doctor_name="Dr. Original")
        self.store.save(original)

        with patch.object(Path, "replace", side_effect=PermissionError("Destination is busy")):
            with self.assertRaises(PermissionError):
                self.store.save(ReportSettings(doctor_name="Dr. New"))

        self.assertEqual(self.store.load(), original)
        self.assertEqual(list(self.store.path.parent.iterdir()), [self.store.path])

    def test_import_normalizes_large_jpeg_to_png(self):
        source = self.directory / "signature.jpg"
        with Image.new("RGB", (1600, 800), (45, 50, 55)) as image:
            image.save(source)

        encoded = load_signature_image(str(source))

        with Image.open(BytesIO(encoded)) as signature:
            self.assertEqual(signature.format, "PNG")
            self.assertEqual(signature.size, (1200, 600))

    def test_import_rejects_unsupported_or_overdimensioned_images(self):
        source = self.directory / "signature.png"
        with Image.new("RGB", (10, 10)) as image:
            image.save(source, format="GIF")
        with self.assertRaises(ValueError):
            load_signature_image(source)

        with Image.new("L", (10_000, 10)) as image:
            image.save(source)
        with self.assertRaises(ValueError):
            load_signature_image(source)

    def test_import_propagates_filesystem_errors(self):
        with self.assertRaises(FileNotFoundError):
            load_signature_image(self.directory / "missing.png")
