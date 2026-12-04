"""Qt integration for the local audio and model pipeline."""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
import sys
from time import monotonic

from PySide6.QtCore import QObject, QSettings, QStandardPaths, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication

from .analysis import Predictor, ScorePoint, StreamAnalyzer
from .audio import AudioSourceError, FileSource, InputDevice, MicrophoneSource, default_input_index, list_inputs
from .engine import CoughEngine
from .preprocessing import AudioPreprocessor
from .raw_audio import RawAudioCapture
from .report import ReportStore, export_session_pdf
from .report_settings import ReportSettings, ReportSettingsStore
from .samples import DEFAULT_SAMPLE_PATH
from .session import SessionRecorder
from .sound_alert import SoundAlert
from .ui import Dashboard


_PROJECT_DIRECTORY = Path(__file__).resolve().parents[1]
DEFAULT_REPORT_DIRECTORY = _PROJECT_DIRECTORY / "reports"
DEFAULT_REPORT_SETTINGS_PATH = _PROJECT_DIRECTORY / "settings.json"


def _discard_raw_audio(recording: RawAudioCapture | None) -> None:
    if recording is not None:
        try:
            recording.close()
        except OSError:
            pass


class SessionWorker(QThread):
    """! Own audio and inference on a worker thread for one monitoring session."""

    source_opened = Signal(str, float, int, float, object)
    audio_ready = Signal(object, int)
    processed_audio_ready = Signal(object, int)
    result_ready = Signal(object)
    ended = Signal(str, str)

    def __init__(self, source_factory: Callable[[], FileSource | MicrophoneSource],
                 model_factory: Callable[[], Predictor], replay: bool, parent=None,
                 *, duration_seconds: int | None = None):
        """! Configure one source with an optional limit in seconds of captured PCM."""
        super().__init__(parent)
        if duration_seconds is not None and duration_seconds <= 0:
            raise ValueError("Capture duration must be positive.")
        self.source_factory = source_factory
        self.model_factory = model_factory
        self.replay = replay
        self.duration_seconds = duration_seconds
        self.raw_audio: RawAudioCapture | None = None
        self.raw_audio_warning = ""

    def run(self):
        """! Publish audio blocks and scores in order and release the input on every exit."""
        message, state = "Session stopped", "ready"
        try:
            model = self.model_factory()
            if self.isInterruptionRequested():
                return
            source = self.source_factory()
            try:
                source.start()
                started_at = datetime.now().astimezone()
                analyzer = StreamAnalyzer(model, source.sample_rate)
                self.source_opened.emit(model.name, model.threshold, model.sample_rate,
                                        model.window_samples / model.sample_rate, started_at)
                message, state = self._collect(source, analyzer)
            except Exception as error:
                message, state = str(error) or type(error).__name__, "error"
            finally:
                try:
                    source.close()
                except Exception:
                    if state != "error":
                        raise
            if state in {"complete", "ready"}:
                for point in analyzer.finish():
                    self.result_ready.emit(point)
        except Exception as error:
            message, state = str(error) or type(error).__name__, "error"
        finally:
            self.ended.emit(message, state)

    def _collect(self, source, analyzer: StreamAnalyzer) -> tuple[str, str]:
        rate = source.sample_rate
        preprocessor = AudioPreprocessor(rate)
        try:
            self.raw_audio = RawAudioCapture(rate)
        except OSError:
            self.raw_audio_warning = " Raw audio could not be retained for export."
        duration = self.duration_seconds
        frame_limit = rate * duration if duration is not None else None
        # Allow for audio-driver buffering, but fail a stalled capture rather than waiting indefinitely.
        deadline = monotonic() + duration + 1.0 if duration is not None and not self.replay else None
        frames_read = 0
        while not self.isInterruptionRequested():
            if deadline is not None and monotonic() >= deadline:
                raise AudioSourceError("The microphone did not deliver the requested audio duration.")
            try:
                samples = source.read(timeout=0.08)
            except EOFError:
                if self.replay and not frames_read:
                    raise ValueError("The file contains no audio frames.") from None
                if frame_limit is not None or not self.replay:
                    raise AudioSourceError("Capture ended unexpectedly.") from None
                return "File analysis complete", "complete"
            if self.isInterruptionRequested():
                break
            if samples is None or not samples.size:
                continue
            if frame_limit is not None:
                samples = samples[:frame_limit - frames_read]
            frames_read += samples.size
            if self.raw_audio is not None:
                try:
                    self.raw_audio.append(samples)
                except OSError:
                    _discard_raw_audio(self.raw_audio)
                    self.raw_audio = None
                    self.raw_audio_warning = " Raw audio could not be retained for export."
            processed = preprocessor.process(samples)
            self.audio_ready.emit(samples, rate)
            self.processed_audio_ready.emit(processed, rate)
            for point in analyzer.push(processed):
                self.result_ready.emit(point)
            if frames_read == frame_limit:
                return ("Demo replay complete" if self.replay else "Capture complete"), "complete"
        return "Session stopped", "ready"


class DashboardController(QObject):
    """! Connect dashboard actions to a model and compatible audio input factories."""

    def __init__(self, window: Dashboard, model_factory: Callable[[], Predictor] = CoughEngine,
                 sample_path: Path = DEFAULT_SAMPLE_PATH, mute: bool = False,
                 *, report_directory: Path = DEFAULT_REPORT_DIRECTORY,
                 settings_path: Path = DEFAULT_REPORT_SETTINGS_PATH):
        """! Connect a dashboard to an injectable model and local report and settings paths.

        @param report_directory Directory for completed PDFs.
        @param settings_path JSON file for report details and the optional signature image.
        """
        super().__init__(window)
        self.window = window
        self.model_factory = model_factory
        self.sample_path = Path(sample_path)
        self.report_store = ReportStore(report_directory)
        self.settings_store = ReportSettingsStore(settings_path)
        self._sound_alert = SoundAlert(QApplication.beep)
        self.worker: SessionWorker | None = None
        self.devices: list[InputDevice] = []
        self._stopping = False
        self._archive_on_stop = False
        self._first_result = True
        self._outcome = ("Session stopped", "ready")
        self._session: SessionRecorder | None = None
        self._session_source = ""
        self._scan_settings = ReportSettings()
        self._settings_warning = ""
        self._raw_audio: RawAudioCapture | None = None
        window.start_requested.connect(self.start_microphone)
        window.stop_requested.connect(self.stop)
        window.file_requested.connect(self.start_file)
        window.sample_requested.connect(self.start_sample)
        window.refresh_requested.connect(self.refresh)
        window.export_report_requested.connect(self.export_report)
        window.save_audio_requested.connect(self.save_raw_audio)
        window.report_history_requested.connect(self.show_report_history)
        window.settings_requested.connect(self.show_settings)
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
        """! Capture the selected duration from one PortAudio endpoint."""
        selected = index if index is not None else default_input_index()
        label = next((device.label for device in self.devices if device.index == selected), "Default microphone")
        duration = self.window.capture_duration_seconds()
        self._start(label, lambda: MicrophoneSource(index), replay=False,
                    duration_seconds=duration, archive_on_stop=duration is None)

    @Slot(str)
    def start_file(self, filename: str):
        """! Replay a local recording through the model and plots at its original pace."""
        path = Path(filename)
        self._start(path.name, lambda: FileSource(path), replay=True)

    @Slot()
    def start_sample(self):
        """! Repeat the built-in demonstration audio for the selected capture duration."""
        if not self.sample_path.is_file():
            self.window.set_status("Sample missing. Run setup to download it.", "error")
            return
        duration = self.window.capture_duration_seconds()
        self._start(f"Demo loop · {self.sample_path.name}", lambda: FileSource(self.sample_path, loop=True),
                    replay=True, duration_seconds=duration, archive_on_stop=duration is None)

    def _start(self, label, source_factory, replay, *, duration_seconds=None, archive_on_stop=False):
        if self.worker is not None:
            return
        self._stopping = False
        self._archive_on_stop = archive_on_stop
        self._first_result = True
        self._outcome = ("Session stopped", "ready")
        self._session = None
        self._session_source = label
        self._settings_warning = ""
        _discard_raw_audio(self._raw_audio)
        self._raw_audio = None
        self.window.set_audio_save_available(False)
        try:
            self._scan_settings = self.settings_store.load()
        except (OSError, ValueError):
            self._scan_settings = ReportSettings()
            self._settings_warning = " Settings could not be read. Open Settings to review the file."
        self.window.begin_session(label)
        self.worker = SessionWorker(source_factory, self.model_factory, replay, self,
                                    duration_seconds=duration_seconds)
        self.worker.source_opened.connect(self._opened)
        self.worker.audio_ready.connect(self._append_audio)
        self.worker.processed_audio_ready.connect(self._append_processed_audio)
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
            path = export_session_pdf(report, destination)
        except Exception as error:
            self.window.show_report_error(str(error) or type(error).__name__)
        else:
            self.window.show_report_saved(path)

    @Slot()
    def save_raw_audio(self):
        """! Write the last capture's original mono frames to a user-selected WAV file."""
        capture = self._raw_audio
        if self.worker is not None or self._session is None or capture is None:
            return
        filename = f"CoughLens-raw-{self._session.started_at:%Y%m%d-%H%M%S}.wav"
        destination = self.window.choose_audio_save_path(filename)
        if not destination or self._raw_audio is not capture:
            return
        try:
            path = capture.export(destination)
        except (OSError, RuntimeError, ValueError) as error:
            self.window.show_audio_save_error(str(error) or type(error).__name__)
        else:
            self.window.show_audio_saved(path)

    @Slot()
    def show_report_history(self):
        """! Browse and print the completed reports stored in the project."""
        from .report_history import ReportHistoryDialog

        dialog = ReportHistoryDialog(self.report_store, parent=self.window)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    @Slot()
    def show_settings(self):
        """! Open the local editor for report information used by future scans."""
        from .settings_dialog import ReportSettingsDialog

        dialog = ReportSettingsDialog(self.settings_store, parent=self.window)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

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
            _discard_raw_audio(self.worker.raw_audio)
            self.worker.raw_audio = None
        _discard_raw_audio(self._raw_audio)
        self._raw_audio = None

    @Slot(str, float, int, float, object)
    def _opened(self, model_name, threshold, sample_rate, window_seconds, started_at):
        self._session = SessionRecorder(
            self._session_source, started_at, model_name, threshold,
            window_seconds=window_seconds, settings=self._scan_settings,
        )
        self.window.set_model(model_name, threshold, sample_rate)
        if not self._stopping and self.worker is not None:
            state = "replaying" if self.worker.replay else "listening"
            self.window.set_status("Collecting audio for the first score", state)

    @Slot(object, int)
    def _append_audio(self, samples, sample_rate):
        if self._session is not None:
            self._session.add_audio(samples.size, sample_rate)
            self.window.append_waveform(samples, sample_rate)
            if not self._first_result:
                self.window.set_cough_coverage(self._session.cough_coverage)

    @Slot(object, int)
    def _append_processed_audio(self, samples, sample_rate):
        self.window.append_processed_waveform(samples, sample_rate)

    @Slot(object)
    def _on_result(self, point: ScorePoint):
        if self.worker is None or self._session is None:
            return
        self._session.record_score(point)
        if self._first_result:
            status = "Analyzing recording" if self.worker.replay else "Listening to microphone"
            state = "replaying" if self.worker.replay else "listening"
            if not self._stopping:
                self.window.set_status(status, state)
            self.window.set_report_available(True)
            self._first_result = False
        self.window.update_result(point.seconds, point.score, point.event_count, point.active)
        self.window.set_cough_coverage(self._session.cough_coverage)
        if point.new_event and not self._stopping and self.window.beep_enabled():
            self._sound_alert.play()

    @Slot(str, str)
    def _on_end(self, message, state):
        self._outcome = (message, state)

    @Slot()
    def _finished(self):
        worker, self.worker = self.worker, None
        message, state = self._outcome
        if worker is not None:
            capture, worker.raw_audio = worker.raw_audio, None
            if capture is not None and capture.frames:
                self._raw_audio = capture
            else:
                _discard_raw_audio(capture)
            self.window.set_audio_save_available(self._raw_audio is not None)
        if self._session is not None:
            self._session.state = {"ready": "Stopped", "complete": "Complete", "error": "Interrupted"}[state]
            self.window.set_cough_coverage(self._session.cough_coverage)
            report = self._session.snapshot()
            archive = state == "complete" or (state == "ready" and self._stopping and self._archive_on_stop)
            if archive and report is not None:
                try:
                    self.report_store.save(report)
                except Exception as error:
                    message = f"{message}. Could not save the report: {error}"
                else:
                    message = f"{message}. Report saved."
        if worker is not None:
            message += worker.raw_audio_warning
            worker.deleteLater()
        self.window.finish_session(message + self._settings_warning, state)


def run_dashboard(audio_path: Path | None = None, *, mute: bool = False,
                  data_directory: Path | None = None) -> int:
    """! Run CoughLens from its desktop entry point.

    @param audio_path Optionally replay this local file after opening the dashboard.
    @param mute Start with sound alerts turned off.
    @param data_directory Optional shared location for settings, preferences, and reports.
                          Source mode defaults to the project. Packaged mode uses local app data.
    @return Qt application exit code.
    """
    app = QApplication([])
    app.setApplicationName("CoughLens")
    if data_directory is None:
        data_directory = _PROJECT_DIRECTORY
        if getattr(sys, "frozen", False):
            location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
            data_directory = Path(location)
    data_directory = data_directory.expanduser().resolve()
    preferences = QSettings(str(data_directory / "ui-preferences.ini"), QSettings.Format.IniFormat)
    window = Dashboard(preferences=preferences)
    controller = DashboardController(window, mute=mute, report_directory=data_directory / "reports",
                                     settings_path=data_directory / "settings.json")
    app.aboutToQuit.connect(controller.shutdown)
    window.showMaximized()
    if audio_path is not None:
        QTimer.singleShot(0, lambda: controller.start_file(str(audio_path)))
    return app.exec()
