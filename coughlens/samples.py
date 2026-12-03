"""Pinned, public audio fixtures for functional testing."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

SAMPLE_DIRECTORY = Path(__file__).resolve().parents[1] / "samples"


@dataclass(frozen=True, slots=True)
class Sample:
    """! Provenance and integrity metadata for one publisher-supplied clip."""

    filename: str
    source_id: str
    source_page: str
    size: int
    digest: str

    @property
    def url(self) -> str:
        return f"https://bigsoundbank.com/UPLOAD/flac/{self.source_id}.flac"


# Joseph Sardin / BigSoundBank, CC0. The files are downloaded without modification.
SAMPLES = (
    Sample("child-cough.flac", "1423", "https://bigsoundbank.com/cough-4-year-old-girl-1-s1423.html",
           284_253, "5d5030a9eb537bfcc6c58020d17c53b4e7b444418e6ff97c650f16d9a223d10b"),
    Sample("child-cough-2.flac", "1424", "https://bigsoundbank.com/cough-4-year-old-girl-2-s1424.html",
           103_929, "a5e02d2ded6971cf35a3a5cb559e895c0486a77ca18675fa50bba2a6a25ee363"),
    Sample("newborn-cry.flac", "0881", "https://bigsoundbank.com/1-month-baby-crying-s0881.html",
           3_858_984, "14ab60a77164d1ed9f3cf2367a51061c1f037dda3cc2a7f496bd33e41e75bc2f"),
)
DEFAULT_SAMPLE_PATH = SAMPLE_DIRECTORY / SAMPLES[0].filename


def fetch_sample(sample: Sample, directory: Path = SAMPLE_DIRECTORY) -> Path:
    """! Install or reuse one verified public audio fixture in the requested directory."""
    path = directory / sample.filename
    if path.is_file() and path.stat().st_size == sample.size and sha256(path.read_bytes()).hexdigest() == sample.digest:
        return path
    with urlopen(sample.url, timeout=25) as response:
        content = response.read(sample.size + 1)
    if len(content) != sample.size or sha256(content).hexdigest() != sample.digest:
        raise RuntimeError(f"Download failed its integrity check. File {sample.filename}.")

    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, prefix=".sample-", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        temporary_path.write_bytes(content)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path
