"""Disk-backed mono PCM capture and atomic WAV export."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile

import numpy as np
from numpy.typing import NDArray
import soundfile as sf


_SAMPLE_DTYPE = np.dtype("<f4")
_COPY_CHUNK_FRAMES = 262_144
# Leave space for WAV headers and libsndfile's metadata within the 32-bit RIFF size.
_MAX_WAV_FRAMES = (0xFFFFFFFF - 4096) // _SAMPLE_DTYPE.itemsize


class RawAudioCapture:
    """! Retain mono samples at their source rate for a single recording.

    The spool stores four bytes per frame on disk. Export uses bounded chunks
    and retains the input float samples without clipping or quantizing them.
    Callers serialize append, export, and close operations.
    """

    def __init__(self, sample_rate: int):
        """! Open a temporary spool in the operating system's temporary directory.

        @param sample_rate Source sample rate in hertz.
        """
        if sample_rate <= 0:
            raise ValueError("Raw audio requires a positive sample rate")
        self._sample_rate = sample_rate
        self._spool = TemporaryFile(mode="w+b")
        self._frames = 0

    @property
    def frames(self) -> int:
        """! Return the number of samples retained in the spool."""
        return self._frames

    def append(self, samples: NDArray[np.float32]) -> None:
        """! Retain a block of unprocessed mono frames in capture order.

        @param samples One-dimensional array of mono frames.
        """
        if samples.ndim != 1:
            raise ValueError("Raw audio capture requires a mono sample array")
        frames = np.ascontiguousarray(samples, dtype=_SAMPLE_DTYPE)
        self._spool.write(memoryview(frames).cast("B"))
        self._frames += len(frames)

    def export(self, destination: str | Path) -> Path:
        """! Write float32 WAV, using RF64 for recordings that exceed RIFF capacity.

        @param destination WAV path to replace only after a complete encode.
        @return Path to the completed WAV file.
        @throws ValueError The capture has no retained samples.
        """
        if not self._frames:
            raise ValueError("No raw audio frames were captured")

        path = Path(destination)
        file_format = "WAV" if self._frames <= _MAX_WAV_FRAMES else "RF64"
        with NamedTemporaryFile(dir=path.parent, prefix=".raw-audio-", suffix=".wav", delete=False) as file:
            temporary_path = Path(file.name)

        try:
            self._spool.seek(0)
            with sf.SoundFile(
                temporary_path, mode="w", samplerate=self._sample_rate, channels=1,
                format=file_format, subtype="FLOAT", endian="LITTLE",
            ) as output:
                remaining = self._frames
                while remaining:
                    frame_count = min(remaining, _COPY_CHUNK_FRAMES)
                    data = self._spool.read(frame_count * _SAMPLE_DTYPE.itemsize)
                    if len(data) != frame_count * _SAMPLE_DTYPE.itemsize:
                        raise OSError("Raw audio spool ended before all frames could be read")
                    samples = np.frombuffer(data, dtype=_SAMPLE_DTYPE).astype(np.float32, copy=False)
                    output.write(samples)
                    remaining -= frame_count
            os.replace(temporary_path, path)
        finally:
            temporary_path.unlink(missing_ok=True)
            self._spool.seek(self._frames * _SAMPLE_DTYPE.itemsize)

        return path

    def close(self) -> None:
        """! Discard the samples and release the temporary spool."""
        self._frames = 0
        self._spool.close()
