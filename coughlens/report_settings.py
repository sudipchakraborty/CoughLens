"""! Persist report details and a self-contained signature in a local JSON file."""

import base64
from dataclasses import asdict, dataclass, field
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import category

from PIL import Image, ImageOps

from .report_reference import AcousticReferenceRanges


MAX_REPORT_NAME_LENGTH = 128
MAX_REVIEWER_COMMENT_LENGTH = 240
MAX_REVIEWER_COMMENT_LINES = 3
_SCHEMA_VERSION = 2
_MAX_UPLOAD_BYTES = 16 * 1024 * 1024
_MAX_UPLOAD_DIMENSIONS = (8192, 8192)
_MAX_UPLOAD_PIXELS = 25_000_000
_SIGNATURE_DIMENSIONS = (1200, 600)
_MAX_SIGNATURE_BYTES = 3 * 1024 * 1024
# Leave space for the encoded signature, report text, and reference ranges.
_MAX_SETTINGS_BYTES = 4 * ((_MAX_SIGNATURE_BYTES + 2) // 3) + 8192
_NAME_FIELDS = {
    "patient_name": "Patient name",
    "doctor_name": "Doctor name",
    "laboratory_name": "Laboratory name",
    "verified_by": "Checked/verified by",
}


@dataclass(frozen=True)
class ReportSettings:
    """! Optional details to include in generated session reports.

    @param patient_name Patient's name.
    @param doctor_name Doctor's name.
    @param laboratory_name Laboratory name.
    @param verified_by Name of the person who checks or verifies the report.
    @param signature_png PNG bytes returned by load_signature_image(), when supplied.
    @param reference_ranges Percent intervals for labeling recorded audio coverage.
    @param reviewer_comment Optional manual note printed on the report.
    """

    patient_name: str = ""
    doctor_name: str = ""
    laboratory_name: str = ""
    verified_by: str = ""
    signature_png: bytes | None = field(default=None, repr=False)
    reference_ranges: AcousticReferenceRanges = field(default_factory=AcousticReferenceRanges)
    reviewer_comment: str = ""


class ReportSettingsStore:
    """! Read and replace a single UTF-8 JSON file at a caller-provided path."""

    def __init__(self, path: str | Path):
        """! @param path Path to the local report settings file."""
        self.path = Path(path)

    def load(self) -> ReportSettings:
        """! Return optional report details, using defaults when the file is missing.

        @exception ValueError The saved JSON, fields, or signature are invalid.
        @exception OSError The settings file could not be read.
        """
        try:
            raw = _read_bounded(self.path, _MAX_SETTINGS_BYTES, "The report settings file is too large.")
        except FileNotFoundError:
            return ReportSettings()
        try:
            values = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as error:
            raise ValueError("The report settings file is not valid UTF-8 JSON.") from error
        if not isinstance(values, dict):
            raise ValueError("The report settings file must contain a JSON object.")
        version = values.get("version")
        if type(version) is not int or version not in (1, _SCHEMA_VERSION):
            raise ValueError("The report settings file has an unsupported version.")

        names = {key: _validate_name(values.get(key, ""), label) for key, label in _NAME_FIELDS.items()}
        signature = values.get("signature_png")
        if signature is not None:
            if not isinstance(signature, str):
                raise ValueError("The saved signature must be base64-encoded text.")
            try:
                signature = base64.b64decode(signature, validate=True)
            except ValueError as error:
                raise ValueError("The saved signature is not valid base64.") from error
            _validate_signature(signature)
        if version == 1:
            return ReportSettings(**names, signature_png=signature)

        references = values.get("reference_ranges", {})
        if not isinstance(references, dict):
            raise ValueError("The saved reference ranges must be a JSON object.")
        try:
            reference_ranges = AcousticReferenceRanges(**references)
        except TypeError as error:
            raise ValueError("The saved reference ranges contain unrecognized fields.") from error
        return ReportSettings(
            **names, signature_png=signature, reference_ranges=reference_ranges,
            reviewer_comment=validate_reviewer_comment(values.get("reviewer_comment", "")),
        )

    def save(self, settings: ReportSettings) -> Path:
        """! Atomically replace the settings file after validating all report details.

        @param settings Names, signature, recording ranges and comment to save.
        @return Path to the saved settings file.
        @exception ValueError A report field or signature is invalid.
        @exception OSError The settings file could not be written.
        """
        if not isinstance(settings, ReportSettings):
            raise ValueError("Expected report settings.")
        names = {key: _validate_name(getattr(settings, key), label) for key, label in _NAME_FIELDS.items()}
        signature = settings.signature_png
        if signature is not None:
            _validate_signature(signature)
        if not isinstance(settings.reference_ranges, AcousticReferenceRanges):
            raise ValueError("Expected acoustic reference ranges.")
        values = {
            "version": _SCHEMA_VERSION,
            **names,
            "signature_png": base64.b64encode(signature).decode("ascii") if signature is not None else None,
            "reference_ranges": asdict(settings.reference_ranges),
            "reviewer_comment": validate_reviewer_comment(settings.reviewer_comment),
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", newline="\n", dir=self.path.parent,
                prefix=f".{self.path.name}.", suffix=".tmp", delete=False,
            ) as stream:
                temporary_path = Path(stream.name)
                json.dump(values, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            temporary_path.replace(self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        return self.path


def validate_reviewer_comment(value: object) -> str:
    """! Return a reviewer comment if it fits the printable report field.

    @param value Candidate text, with optional line breaks.
    @exception ValueError The comment has unsupported characters or exceeds the field limits.
    """
    if not isinstance(value, str) or len(value) > MAX_REVIEWER_COMMENT_LENGTH:
        raise ValueError(f"Reviewer comment must be text of at most {MAX_REVIEWER_COMMENT_LENGTH} characters.")
    if value.count("\n") >= MAX_REVIEWER_COMMENT_LINES:
        raise ValueError(f"Reviewer comment can contain up to {MAX_REVIEWER_COMMENT_LINES} lines.")
    if any(char != "\n" and category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in value):
        raise ValueError("Reviewer comment contains unsupported characters.")
    return value


def load_signature_image(path: str | Path) -> bytes:
    """! Read a PNG or JPEG file and produce an embeddable PNG with transparency intact.

    @param path User-selected file path. The source may be deleted after import.
    @return PNG data, sized within 1200 by 600 pixels, with image metadata removed.
    @exception ValueError The image is invalid or exceeds the file or dimension limits.
    @exception OSError The image file could not be read.
    """
    data = _read_bounded(Path(path), _MAX_UPLOAD_BYTES, "Signature images must be 16 MB or smaller.")
    with _decode_signature(data, ("PNG", "JPEG"), _MAX_UPLOAD_DIMENSIONS) as image, BytesIO() as output:
        image.thumbnail(_SIGNATURE_DIMENSIONS, Image.Resampling.LANCZOS)
        image.save(output, format="PNG")
        return output.getvalue()


def _read_bounded(path: Path, limit: int, too_large: str) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(too_large)
    return data


def _validate_name(value: object, label: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_REPORT_NAME_LENGTH:
        raise ValueError(f"{label} must be text of at most {MAX_REPORT_NAME_LENGTH} characters.")
    if any(category(character) in {"Cc", "Cs", "Zl", "Zp"} for character in value):
        raise ValueError(f"{label} must fit on a single line and contain valid text.")
    return value


def _validate_signature(data: bytes) -> None:
    if not isinstance(data, bytes) or len(data) > _MAX_SIGNATURE_BYTES:
        raise ValueError("The saved signature must be PNG data no larger than 3 MB.")
    _decode_signature(data, ("PNG",), _SIGNATURE_DIMENSIONS).close()


def _decode_signature(data: bytes, formats: tuple[str, ...], dimensions: tuple[int, int]) -> Image.Image:
    try:
        with Image.open(BytesIO(data), formats=formats) as image:
            width, height = image.size
            if width > dimensions[0] or height > dimensions[1] or width * height > _MAX_UPLOAD_PIXELS:
                raise ValueError("The signature image dimensions are too large.")
            if getattr(image, "is_animated", False):
                raise ValueError("The signature image must contain a single frame.")
            image.verify()
        # Pillow requires a new image object after verify() to load the pixels.
        with Image.open(BytesIO(data), formats=formats) as image:
            ImageOps.exif_transpose(image, in_place=True)
            pixels = image.convert("RGBA")
            pixels.info.clear()
            return pixels
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        supported = " or ".join(formats)
        raise ValueError(f"The signature must be a readable {supported} image.") from error
