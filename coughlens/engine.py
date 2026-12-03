"""! Local cough-event scoring with Google's pretrained MediaPipe YAMNet model."""

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

import numpy as np

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite"
MODEL_SHA256 = "4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf"
MODEL_BYTES = 4_126_810
DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "yamnet.tflite"


def fetch_model(destination: str | Path | None = None) -> Path:
    """! Download the pinned YAMNet weights and verify them before installation.

    @param destination Optional local file path. Defaults to the project model path.
    @return The path of the verified local model.
    @exception RuntimeError The downloaded bytes do not match the pinned model.
    """
    path = Path(destination) if destination is not None else DEFAULT_MODEL_PATH
    if path.is_file() and path.stat().st_size == MODEL_BYTES and sha256(path.read_bytes()).hexdigest() == MODEL_SHA256:
        return path

    with urlopen(MODEL_URL, timeout=30) as response:
        content = response.read(MODEL_BYTES + 1)
    if len(content) != MODEL_BYTES or sha256(content).hexdigest() != MODEL_SHA256:
        raise RuntimeError("YAMNet download failed its integrity check.")

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".yamnet-", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        temporary_path.write_bytes(content)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path


class CoughEngine:
    """! Score mono PCM windows for the YAMNet AudioSet Cough class.

    The output is a classifier score for a sound event. The threshold is
    an application default for signaling an event, without calibration for infants.
    The interpreter processes each window independently with no network access.
    """

    name = "YAMNet"
    sample_rate = 16_000
    window_samples = 15_600
    hop_samples = 4_000
    threshold = 0.50

    def __init__(self, model_path: str | Path | None = None):
        """! Load the local MediaPipe YAMNet LiteRT model.

        @param model_path Optional path to a compatible model with embedded labels.
        """
        path = Path(model_path) if model_path is not None else DEFAULT_MODEL_PATH
        if not path.is_file():
            raise FileNotFoundError(f"YAMNet model missing at {path}. Use setup to download the model.")

        try:
            with ZipFile(path) as metadata:
                labels = metadata.read("yamnet_label_list.txt").decode("utf-8-sig").splitlines()
            self._cough_index = labels.index("Cough")
        except (BadZipFile, KeyError, ValueError) as error:
            raise ValueError(f"The model at {path} does not contain the YAMNet sound labels.") from error

        from ai_edge_litert.interpreter import Interpreter

        self._interpreter = Interpreter(model_path=str(path), num_threads=2)
        self._interpreter.allocate_tensors()
        input_tensor, = self._interpreter.get_input_details()
        output_tensor, = self._interpreter.get_output_details()
        self._input_shape = tuple(input_tensor["shape"])
        if (
            self._input_shape not in {(self.window_samples,), (1, self.window_samples)}
            or tuple(output_tensor["shape"]) != (1, len(labels))
            or input_tensor["dtype"] != np.float32
            or output_tensor["dtype"] != np.float32
        ):
            raise ValueError(f"Unexpected YAMNet input or output tensor at {path}.")
        self._input_index = input_tensor["index"]
        self._output_index = output_tensor["index"]
        self._lock = Lock()

    def predict(self, samples: np.ndarray) -> float:
        """! Run local inference on one PCM window.

        @param samples 15600 mono samples at 16 kHz scaled to the range [-1, 1].
        @return AudioSet Cough classifier score in the range [0, 1].
        """
        window = np.asarray(samples, dtype=np.float32)
        if window.shape != (self.window_samples,):
            raise ValueError(f"Expected {self.window_samples} mono samples at {self.sample_rate} Hz.")
        if not np.isfinite(window).all():
            raise ValueError("Expected finite samples in the audio window.")
        window = np.clip(window, -1.0, 1.0).reshape(self._input_shape)
        with self._lock:
            self._interpreter.set_tensor(self._input_index, window)
            self._interpreter.invoke()
            score = float(self._interpreter.get_tensor(self._output_index)[0, self._cough_index])
        if not 0.0 <= score <= 1.0:
            raise RuntimeError("YAMNet returned an invalid cough score.")
        return score
