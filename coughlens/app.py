"""Qt integration for the local audio and model pipeline."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication

from .analysis import Predictor, ScorePoint, StreamAnalyzer
from .audio import FileSource, InputDevice, MicrophoneSource, default_input_index, list_inputs
from .engine import CoughEngine
from .samples import DEFAULT_SAMPLE_PATH
from .session import SessionRecorder
from .ui import Dashboard


class SessionWorker(QThread):
    """! Own audio and inference on a worker thread for one monitoring session."""

    source_opened = Signal(str, float, int)
    audio_ready = Signal(object, int)
    result_ready = Signal(object)
    ended = Signal(str, str)

    def __init__(self, source_factory: Callable[[], FileSource | MicrophoneSource],
                 model_factory: Callable[[], Predictor], replay: bool, parent=None):
        super().__init__(parent)
        self.source_factory = source_factory
        self.model_factory = model_factory
        self.replay = replay

    def run(self):
        """! Publish audio blocks and scores in order and release the input on every exit."""
        source = None
        message, state = "Session stopped", "ready"
        try:
            model = self.model_factory()
            if not self.isInterruptionRequested():
                source = self.source_factory()
                source.start()
                analyzer = StreamAnalyzer(model, source.sample_rate)
                saw_audio = False
                self.source_opened.emit(model.name, model.threshold, model.sample_rate)
                while not self.isInterruptionRequested():
                    try:
                        samples = source.read(timeout=0.08)
                    except EOFError:
                        if not saw_audio:
                            raise ValueError("The file contains no audio frames.") from None
                        for point in analyzer.finish():
                            self.result_ready.emit(point)
                        message, state = "File analysis complete", "complete"
                        break
                    if samples is not None and samples.size:
                        saw_audio = True
                        self.audio_ready.emit(samples, source.sample_rate)
                        for point in analyzer.push(samples):
                            self.result_ready.emit(point)
        except Exception as error:
            message, state = str(error) or type(error).__name__, "error"
        finally:
            if source is not None:
                try:
                    source.close()
                except Exception as error:
                    if state != "error":
                        message, state = str(error) or type(error).__name__, "error"
            self.ended.emit(message, state)


class DashboardController(QObject):
    """! Connect dashboard actions to a model and compatible audio input factories."""

    def __init__(self, window: Dashboard, model_factory: Callable[[], Predictor] = CoughEngine,
                 sample_path: Path = DEFAULT_SAMPLE_PATH, mute: bool = False):
        super().__init__(window)
        self.window = window
        self.model_factory = model_factory
        self.sample_path = Path(sample_path)
        self.worker: SessionWorker | None = None
        self.devices: list[InputDevice] = []
        self._stopping = False
        self._first_result = True
        self._outcome = ("Session stopped", "ready")
        self._session: SessionRecorder | None = None
        self._session_source = ""
        window.start_requested.connect(self.start_microphone)
        window.stop_requested.connect(self.stop)
        window.file_requested.connect(self.start_file)
        window.sample_requested.connect(self.start_sample)
        window.refresh_requested.connect(self.refresh)
        window.export_report_requested.connect(self.export_report)
        window.copy_summary_requested.connect(self.copy_summary)
        window.closing.connect(self.shutdown)
        window.set_model(CoughEngine.name, CoughEngine.threshold)
        window.set_beep_enabled(not mute)
        window.set_sample_available(self.sample_path.is_file())
        self.refresh()

    @Slot()
    def refresh(self):
        """! Reload the capture endpoint list and preserve file mode when no input is present."""
        if self.worker is not None:
            return
        try:
            self.devices = list_inputs()
            self.window.set_devices(self.devices, default_input_index())
            if not self.devices:
                self.window.set_status("No microphone found. You can open an audio file.", "ready")
        except Exception as error:
            self.devices = []
            self.window.set_devices([])
            self.window.set_status(str(error), "error")

    @Slot(object)
    def start_microphone(self, index: int | None):
        """! Start capture from a selected PortAudio endpoint."""
        selected = index if index is not None else default_input_index()
        label = next((device.label for device in self.devices if device.index == selected), "Default microphone")
        self._start(label, lambda: MicrophoneSource(index), replay=False)

    @Slot(str)
    def start_file(self, filename: str):
        """! Replay a local recording through the model and plots at its original pace."""
        path = Path(filename)
        self._start(path.name, lambda: FileSource(path), replay=True)

    @Slot()
    def start_sample(self):
        """! Analyze the downloaded demonstration audio."""
        if not self.sample_path.is_file():
            self.window.set_status("Sample missing. Run setup to download it.", "error")
            return
        self.start_file(str(self.sample_path))

    def _start(self, label, source_factory, replay):
        if self.worker is not None:
            return
        self._stopping = False
        self._first_result = True
        self._outcome = ("Session stopped", "ready")
        self._session = None
        self._session_source = label
        self.window.begin_session(label)
        self.worker = SessionWorker(source_factory, self.model_factory, replay, self)
        self.worker.source_opened.connect(self._opened)
        self.worker.audio_ready.connect(self._append_audio)
        self.worker.result_ready.connect(self._on_result)
        self.worker.ended.connect(self._on_end)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    @Slot()
    def stop(self):
        """! Stop acquisition without blocking the dashboard event loop."""
        if self.worker is not None:
            self._stopping = True
            if self._session is not None:
                self._session.state = "Stopping"
            self.worker.requestInterruption()
            self.window.set_status("Stopping audio", "stopping")

    @Slot()
    def export_report(self):
        """! Save an immutable snapshot of the current session to the user's PDF path."""
        report = self._session.snapshot() if self._session is not None else None
        if report is None:
            return
        proposed_name = f"CoughLens-session-{report.started_at:%Y%m%d-%H%M%S}.pdf"
        destination = self.window.choose_report_path(proposed_name)
        if not destination:
            return
        try:
            from .report import export_session_pdf

            path = export_session_pdf(report, destination)
        except Exception as error:
            self.window.show_report_error(str(error) or type(error).__name__)
        else:
            self.window.show_report_saved(path)

    @Slot()
    def copy_summary(self):
        """! Copy a plain-text session snapshot to the clipboard."""
        report = self._session.snapshot() if self._session is not None else None
        if report is not None:
            QApplication.clipboard().setText(report.summary_text())

    @Slot()
    def shutdown(self):
        """! Wait for the worker to release the source before the window is destroyed."""
        if self.worker is not None:
            self.worker.requestInterruption()
            self.worker.wait()

    @Slot(str, float, int)
    def _opened(self, model_name, threshold, sample_rate):
        if not self._stopping and self.worker is not None:
            self._session = SessionRecorder(
                self._session_source, datetime.now().astimezone(), model_name, threshold,
            )
            self.window.set_model(model_name, threshold, sample_rate)
            state = "replaying" if self.worker.replay else "listening"
            self.window.set_status("Collecting audio for the first score", state)

    @Slot(object, int)
    def _append_audio(self, samples, sample_rate):
        if not self._stopping and self._session is not None:
            self._session.add_audio(samples.size, sample_rate)
            self.window.append_waveform(samples, sample_rate)

    @Slot(object)
    def _on_result(self, point: ScorePoint):
        if self._stopping or self.worker is None or self._session is None:
            return
        self._session.record_score(point)
        if self._first_result:
            status = "Analyzing recording" if self.worker.replay else "Listening to microphone"
            state = "replaying" if self.worker.replay else "listening"
            self.window.set_status(status, state)
            self.window.set_report_available(True)
            self._first_result = False
        self.window.update_result(point.seconds, point.score, point.event_count, point.active)
        if point.new_event and self.window.beep_enabled():
            QApplication.beep()

    @Slot(str, str)
    def _on_end(self, message, state):
        self._outcome = (message, state)

    @Slot()
    def _finished(self):
        worker, self.worker = self.worker, None
        if self._session is not None:
            self._session.state = {"ready": "Stopped", "complete": "Complete", "error": "Interrupted"}[
                self._outcome[1]
            ]
        self.window.finish_session(*self._outcome)
        if worker is not None:
            worker.deleteLater()


def run_dashboard(audio_path: Path | None = None, *, mute: bool = False) -> int:
    """! Run CoughLens from its desktop entry point.

    @param audio_path Optionally replay this local file after opening the dashboard.
    @param mute Start with sound alerts turned off.
    @return Qt application exit code.
    """
    app = QApplication([])
    app.setApplicationName("CoughLens")
    window = Dashboard()
    controller = DashboardController(window, mute=mute)
    app.aboutToQuit.connect(controller.shutdown)
    window.show()
    if audio_path is not None:
        QTimer.singleShot(0, lambda: controller.start_file(str(audio_path)))
    return app.exec()
