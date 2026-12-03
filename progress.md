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
