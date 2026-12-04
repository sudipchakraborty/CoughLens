# CoughLens progress

## 2026-12-03

- Created a native Python and PySide6 desktop monitor with microphone selection, file replay, a public sample button, an ECG-style audio waveform, a cough-score trend, current and peak percentages, grouped event counts, and a sound toggle.
- Added independently reusable PortAudio and libsndfile sources, model and streaming analyzer modules, and a Qt worker controller. Live audio stays in memory. The worker closes the active source on stop, EOF, or error. Public interfaces include Doxygen comments.
- Integrated Google's pretrained YAMNet AudioSet Cough class through LiteRT. Each 0.975-second model window is scored at 16 kHz. The 50% alert threshold is an uncalibrated application default.
- Added `Run-CoughLens.ps1`, dependency setup, verified model and demo downloads, and batch scoring. Local `.venv/`, `models/`, and `samples/` are ignored by Git. The optional COUGHVID WebM was converted to `samples/coughvid-age1.wav` for local testing. See the README for source attribution and reproduction.
- Scored two cough recordings from the same four-and-a-half-year-old at 96.9% and 94.1% peak, and a COUGHVID cough recording with reported age one year at 99.2% peak. The one-month-old crying example reached 66.8% and produced two detections under the default setting. Clinical accuracy and cough detection for babies under one year remain unverified.
- Verified Python 3.13 dependency consistency, a clean download to a temporary directory, and all 20 automated tests, including actual model inference, replay, and the alert call.
- Verified native Windows rendering with actual sample data, then selected the Realtek microphone and received a live YAMNet result. Verified stop, source switching, and invalid-file recovery without saving microphone audio.
- Ran `Run-CoughLens.ps1` with the child-cough sample and verified the native dashboard window opened.

## 2026-12-03 · Menu bar and reports

- Added a top menu bar with File, Edit, View, Help, and Support. File offers existing audio actions and PDF export. Edit copies the session summary, View refreshes devices and toggles full screen, and Help and Support explain the analysis and microphone setup.
- Added a Qt-independent session recorder and ReportLab PDF exporter. Export is available after the first result and retains the current snapshot during the save dialog. Each PDF contains session metrics, the event threshold, and up to 60 seconds of the score graph. It contains no audio. The writer uses atomic replacement after a successful render.
- Updated Windows startup to refresh the virtual environment when `requirements.txt` changes, including on existing installations upgrading to this version.
- Verified the five menus in native Windows Qt and reproduced a real sample through File → Export. The save dialog applied the `.pdf` extension, and the reopened one-page report displayed the expected 96.9% peak, one detection, and vector score trend. The 28 automated tests passed.

## 2026-12-03 · Initial release check

- Reviewed the source, tests, launcher, and documentation for publication to `origin/main`. The virtual environment, YAMNet weights, downloaded audio, and Python caches stay local.
- Reran all 28 tests, dependency consistency checks, Python compilation, and batch scoring for the three public demo clips. All checks completed successfully.

## 2026-12-04 · Timed recording dashboard and report history

- Rebuilt the desktop dashboard around synchronized original and filtered waveforms, an RMS amplitude bar, red seven-segment readouts, and a processing indicator. Microphone capture defaults to an editable 30 seconds, ends at the requested sample count, and leaves the session results visible. The indicator flashes red twice per second while processing and stays green after completion.
- Added a reusable streaming band-pass filter shared by the desktop and batch scoring paths. The processed waveform shows the filtered samples passed to the analyzer before model-rate conversion. Detection % shows the session peak. Cough in Recording % counts the share of audio covered by above-threshold model windows, without counting overlaps twice. Exact PCM duration keeps the end-of-recording score on the report trend.
- Completed sessions now save one-page A4 PDFs in the project-local `reports/` folder, which Git ignores. Show reports opens the local history with a zoomable preview, native print dialog, and Save as PDF for the selected document. The reusable report store accepts a caller-selected directory. Reports contain acoustic summary data and no recordings.
- Verified timed auto-stop using an injected microphone source, with the filtered samples compared to the classifier input. Replayed a bundled child-cough recording in the native Windows dashboard and inspected its saved A4 preview. It reached a 95.7% peak score, 85.3% recorded coverage, and one event. The newborn-cry control still produced one false detection with the filter enabled.
- All 53 automated tests passed. Verified the system Print dialog and an A4 print to PDF. The Windows launcher now writes the dependency checksum directly as ASCII. Verified a dependency refresh followed by a responsive dashboard window.

## 2026-12-04 · Report settings and signature image

- Added a Settings page for patient, doctor, laboratory, and verifier names. It can import, preview, or remove a PNG or JPEG signature. Saved names and normalized signature PNG data live together in an atomic UTF-8 `settings.json` beside the launcher. The settings file and its temporary writes are Git-ignored.
- Bound saved settings to each scan when it starts. The report records the time at which the audio source opens and the exact analyzed duration. New one-page A4 PDFs include the names, measured time and duration, and the embedded signature image. Renaming a patient or replacing the signature only affects future scans. Older PDFs keep their original contents.
- All 76 tests passed. Verified Settings save and reopen in a native Windows window, then replayed a bundled recording with YAMNet and visually inspected the A4 report with all fields and an embedded test signature. The saved signature still appeared after the imported test image was removed.

## 2026-12-04 · Display profiles, capture modes, and report references

- Added Clinical Light and Clinical Dark under View → Display Profile. The dashboard now labels the controls Input source and Input capture. The top-right duration control accepts presets of 10, 20, 30, and 60 seconds, custom durations, or Continue. The selected profile and duration persist in the project-local `ui-preferences.ini`.
- Try sample now loops the demo for the selected duration and labels its report as demo audio. Continue runs live input or a demo until Stop, which saves a report if the session produced a score. Ordinary file replay still analyzes the selected recording to its end.
- Added File → Save Raw Audio. The reusable capture spool holds the latest unfiltered mono audio locally at its original rate and exports float32 WAV or RF64 for very large captures. Temporary audio is released when the next session begins or the app closes. A spool failure leaves analysis available.
- Added editable acoustic reference limits and a separate reviewer comment to Settings. A4 reports show the measured coverage, its configured interval, and a matching recording descriptor. Reports present symptom-based safety guidance separately from the acoustic measurements and any reviewer-entered comment.
- All 102 automated tests passed. Verified both profiles in native Windows, reopened the saved profile and duration, ran a 10.00-second LiteRT demo, and compared all 480,000 exported float32 frames with the repeated input. Inspected the resulting A4 PDF with custom reference limits and a reviewer note. Automated checks also covered Continue through Stop and raw storage failure recovery.

## 2026-12-04 · Windows executable and desktop shortcut

- Added a reproducible Windows packaging build for `dist/CoughLens/CoughLens.exe`. The distribution includes the Python and Qt runtime, pinned YAMNet model, and the three pinned public demo clips. Its `_internal/` directory must travel with the executable.
- Added a desktop shortcut installer that targets the executable directly. It passes the project directory so existing settings, display preferences, and report history are available in the packaged app. Direct executable launches default to the Windows user's local app data directory. Build output and private runtime data are Git-ignored.
- All 103 source tests passed. With only Windows system folders on its PATH, the packaged app ran YAMNet on the bundled demo, saved an A4 report, and opened it in the native PDF preview. Verified the bundled LiteRT thread runtime and PDFium DLL loaded from the package. Installed and launched the actual Desktop shortcut and confirmed the packaged dashboard responded.

## 2026-12-04 · Maximized startup and audible detection alerts

- Changed the desktop entry point to open maximized. This applies to the Python launcher and the packaged executable, including the existing desktop shortcut.
- Reproduced the silent alert at the Windows render endpoint. Qt's default system beep produced no output signal here. The app now plays a short generated PCM tone on a background thread, with an explicit Windows tone as a fallback if waveform playback fails. The checkbox and `--mute` control whether new detections request sound.
- All 107 tests passed. Rebuilt the Windows executable and opened it from the existing Desktop shortcut. Windows confirmed the dashboard was maximized with Sound alerts on. In isolated packaged demo replays, the Realtek output meter registered one 244 ms alert when enabled and zero output when muted.

## 2026-12-04 · Synchronized waveform inspection

- Clicking the Source Stream or Processed Stream waveform zooms both time axes to the same interval. The amplitude scale stays fixed. The inspected traces hold their position while capture and detection continue. A second click or Esc restores the rolling view, and starting a new recording resets the inspection.
- All 112 tests passed. Native Windows Qt tests exercised clicks on both waveforms and verified that the inspected traces stayed fixed when the live buffer advanced. Rebuilt the Windows executable, verified native replay and waveform rendering, and reopened the dashboard from the existing Desktop shortcut.

## 2026-12-04 · Mouse wheel waveform zoom

- Added wheel-driven horizontal zoom around the pointer on either waveform. The panels share the zoom interval. Scroll up to magnify and down to widen the view or return to the rolling timeline. Inspection retains a bounded copy of the original overview so widening it still shows the relevant audio as the live timeline advances.
- All 118 tests passed. A native Windows Qt check sent wheel events through the dashboard window with no prior click or modifier. Both plots followed the selected interval and zoomed back out to the current rolling view.
- Rebuilt the Windows executable and verified that the existing Desktop shortcut opened the updated dashboard.

## 2026-12-04 · Drag to pan a zoomed waveform

- Added grab-and-drag inspection on either waveform while zoomed. Both time axes move together at the same magnification. The hand cursor closes while dragging. Panning stays within the retained overview while capture and detection continue. A click still toggles the zoom, and the wheel still adjusts it.
- All 124 tests passed. Native Windows Qt verified dragging in both directions, the grab cursor, and the retained time bounds as the live buffer advanced. Verified that the rebuilt executable contains the drag handlers and that the Desktop shortcut opened the updated dashboard.

## 2026-12-04 · Waveform amplitude scale and vertical zoom

- Added normalized amplitude labels every 0.25 at full scale, with finer grid divisions when space allows. The labels adapt to the zoom level so small changes in quiet signals can be read directly.
- Ctrl+wheel on either waveform changes the shared amplitude range from ±1.00 down to ±0.02 while the time range holds its position. The ordinary wheel and grab-and-drag still control time. Esc resets both axes, and a new session starts at full scale.
- All 131 tests passed. Native Windows Qt verified that both signed scales updated, the raw and processed traces grew taller, and horizontal zoom and panning still worked independently. Visually checked the default and magnified scale labels.
- Rebuilt the Windows executable, verified it contains the linked amplitude controls, and opened the updated dashboard from the existing desktop shortcut.

## 2026-12-04 · Dashboard release check

- Reviewed the maximized startup, sound alert, and waveform inspection changes together for publication to `origin/main`. All 131 tests passed. Dependency consistency and Python compilation checks passed.
