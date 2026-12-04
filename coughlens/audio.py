"""Reusable mono audio inputs for desktop, batch, and test callers."""

from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event
import time

import numpy as np
from numpy.typing import NDArray
import sounddevice as sd
import soundfile as sf


AudioBlock = NDArray[np.float32]


class AudioSourceError(RuntimeError):
    """! An audio input could not supply a continuous sample stream."""


@dataclass(frozen=True, slots=True)
class InputDevice:
    """! A PortAudio capture endpoint shown in the device picker."""

    index: int
    label: str


def list_inputs() -> list[InputDevice]:
    """! List available capture endpoints with their host APIs."""
    try:
        devices = sd.query_devices()
        hosts = sd.query_hostapis()
    except sd.PortAudioError as error:
        raise AudioSourceError(f"Could not list audio inputs: {error}") from error

    return [
        InputDevice(index, f"{device['name']} ({hosts[device['hostapi']]['name']})")
        for index, device in enumerate(devices)
        if device["max_input_channels"] > 0
    ]


def default_input_index() -> int | None:
    """! Return PortAudio's default capture endpoint, if available."""
    index = int(sd.default.device[0])
    return index if index >= 0 else None


class MicrophoneSource:
    """! Transfer mono PortAudio frames to a single consumer thread."""

    def __init__(self, device_index: int | None = None, block_ms: int = 50):
        """! Configure capture without opening a device yet.

        @param device_index A listed endpoint or None for the system default.
        @param block_ms Approximate duration of each capture block in milliseconds.
        """
        if block_ms <= 0:
            raise ValueError("Block duration must be positive")
        self._device_index = device_index
        self._block_ms = block_ms
        self.sample_rate = 0
        self._stream = None
        self._buffer: Queue[AudioBlock] = Queue(maxsize=24)
        self._finished = Event()
        self._failure: str | None = None

    def start(self) -> None:
        """! Open the capture endpoint and set sample_rate to its native rate."""
        if self._stream is not None:
            raise AudioSourceError("Microphone is already open")
        self._buffer = Queue(maxsize=24)
        self._finished.clear()
        self._failure = None
        stream = None
        try:
            device = sd.query_devices(self._device_index, "input")
            sample_rate = int(round(device["default_samplerate"]))
            block_size = max(1, round(sample_rate * self._block_ms / 1000))
            stream = sd.InputStream(
                device=self._device_index,
                samplerate=sample_rate,
                channels=1,
                dtype="float32",
                blocksize=block_size,
                callback=self._on_audio,
                finished_callback=self._finished.set,
            )
            stream.start()
            self.sample_rate = int(round(stream.samplerate))
            self._stream = stream
        except (sd.PortAudioError, ValueError) as error:
            if stream is not None:
                stream.close(ignore_errors=True)
            raise AudioSourceError(f"Could not open microphone: {error}") from error

    def read(self, timeout: float = 0.1) -> AudioBlock | None:
        """! Return a fresh mono audio block or None when the wait expires."""
        self._check_stream()
        try:
            block = self._buffer.get(timeout=timeout)
        except Empty:
            self._check_stream()
            return None
        self._check_stream()
        return block

    def close(self) -> None:
        """! Release the capture endpoint and its callback."""
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close(ignore_errors=True)

    def _on_audio(self, data: AudioBlock, _frames: int, _timing, status) -> None:
        if status:
            self._failure = f"Microphone interrupted: {status}"
            raise sd.CallbackAbort
        try:
            # PortAudio reuses its capture buffer as soon as this callback returns.
            self._buffer.put_nowait(data[:, 0].copy())
        except Full:
            self._failure = "Microphone buffer filled before analysis could catch up"
            raise sd.CallbackAbort from None

    def _check_stream(self) -> None:
        if self._failure is not None:
            raise AudioSourceError(self._failure)
        if self._stream is None:
            raise AudioSourceError("Microphone is closed")
        if self._finished.is_set() or not self._stream.active:
            raise AudioSourceError("Microphone stopped unexpectedly")


class FileSource:
    """! Stream decoded audio through the same interface as capture."""

    def __init__(
        self, path: str | Path, block_ms: int = 50, *, pace: bool = True, loop: bool = False
    ):
        """! Configure replay without opening the file yet.

        @param path Audio file supported by libsndfile.
        @param block_ms Approximate duration of each replay block in milliseconds.
        @param pace Wait until each block is due on the recording's time axis.
        @param loop Repeat a nonempty recording on the same time axis.
        """
        if block_ms <= 0:
            raise ValueError("Block duration must be positive")
        self.path = Path(path)
        self._block_ms = block_ms
        self._pace = pace
        self._loop = loop
        self._stream: sf.SoundFile | None = None
        self.sample_rate = 0
        self._block_size = 0
        self._next_read = 0.0

    def start(self) -> None:
        """! Open the recording at its first frame and read its sample rate."""
        if self._stream is not None:
            raise AudioSourceError("Audio file is already open")
        try:
            self._stream = sf.SoundFile(self.path)
        except (sf.SoundFileError, OSError) as error:
            raise AudioSourceError(f"Could not open {self.path.name}: {error}") from error
        self.sample_rate = self._stream.samplerate
        self._block_size = max(1, round(self.sample_rate * self._block_ms / 1000))
        self._next_read = time.monotonic()

    def read(self, timeout: float = 0.1) -> AudioBlock | None:
        """! Return the next mono block, None while waiting, or raise EOFError."""
        if self._stream is None:
            raise AudioSourceError("Audio file is closed")
        if self._pace:
            wait = self._next_read - time.monotonic()
            if wait > 0:
                if wait > timeout:
                    time.sleep(timeout)
                    return None
                time.sleep(wait)
        try:
            frames = self._stream.read(self._block_size, dtype="float32", always_2d=True)
            if not len(frames) and self._loop and self._stream.frames:
                self._stream.seek(0)
                frames = self._stream.read(self._block_size, dtype="float32", always_2d=True)
        except sf.SoundFileError as error:
            raise AudioSourceError(f"Could not read {self.path.name}: {error}") from error
        if not len(frames):
            raise EOFError
        self._next_read += len(frames) / self.sample_rate
        return _mono(frames)

    def close(self) -> None:
        """! Release the file decoder."""
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close()


def read_audio(path: str | Path) -> tuple[AudioBlock, int]:
    """! Decode a recording in one pass for offline analysis.

    @return Mono float32 samples and their integer sample rate in hertz.
    """
    path = Path(path)
    try:
        frames, rate = sf.read(path, dtype="float32", always_2d=True)
    except (sf.SoundFileError, OSError) as error:
        raise AudioSourceError(f"Could not read {path.name}: {error}") from error
    return _mono(frames), rate


def _mono(frames: AudioBlock) -> AudioBlock:
    if frames.shape[1] == 1:
        return frames[:, 0]
    return frames.mean(axis=1, dtype=np.float32)
