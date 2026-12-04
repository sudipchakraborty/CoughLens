# CoughLens

CoughLens is a Python desktop app for exploring cough sounds from a microphone or recording. The dashboard shows the original mono waveform, the filtered waveform sent to the analyzer, the input level, and the elapsed capture time. Audio processing runs locally.

**Detection %** is the highest YAMNet **Cough** score in the current session. **Cough in recording %** is the share of recorded time covered by model windows at or above the event threshold. Overlapping windows count once. The scores describe the recording and are uncalibrated for infants. Crying, speech, and background sounds can produce detections, and the model can miss coughs.

## Windows executable

Open the **CoughLens** desktop shortcut to start the packaged app maximized. The executable runs with the model and demo audio included in the package.

To rebuild the app and recreate the shortcut on a Windows build machine, run these commands from the project folder with 64-bit Python 3.13 available.

```powershell
.\Build-CoughLens.ps1
.\Install-CoughLensShortcut.ps1
```

Keep `dist/CoughLens/CoughLens.exe` and its `_internal/` folder together. The shortcut uses this project's settings, preferences, and report history. Opening the executable directly uses the current Windows user's local CoughLens app data folder. Pass `--data-dir` with a folder path to use another data folder.

## Run from Python on Windows

Open PowerShell in the project folder with 64-bit Python 3.13 available.

```powershell
.\Run-CoughLens.ps1
```

First launch installs dependencies and downloads the model and demo clips. Later sessions run locally. Pass `-Setup` to refresh dependencies and verify the downloads or `-Mute` to start with sound alerts off.

- Choose an **Input source** and select **Duration** at the top right. The presets are 10, 20, 30, and 60 seconds. You can type another duration or choose **Continue…** to capture until you press **Stop**. The red indicator flashes twice a second during capture and turns steady green when a timed session completes.
- Select **Open audio** to analyze a WAV, FLAC, OGG, MP3, or AIFF file at recording speed. The file feeds the graphs silently.
- Select **Try sample** to repeat a published child-cough clip for the selected duration or until you stop a continuous demo. **Sound alerts** plays a short tone once per new detection.
- Select **Refresh** to re-enumerate input endpoints. If a mic fails to open, check Windows microphone access or choose another endpoint.
- Choose a dashboard profile in **View → Display Profile**. CoughLens remembers the profile and duration in `ui-preferences.ini` beside the launcher.

Scroll up over either waveform to zoom both time axes around the pointer. Scroll down to zoom out and return to the rolling view. While zoomed, grab either waveform with the left mouse button and drag left or right to pan both plots. You can also click a waveform to enter time inspection and click again to return.

Both vertical axes show normalized amplitude. At full scale, the labels are spaced 0.25 apart. Hold **Ctrl** while scrolling up over either waveform to magnify quiet signals in both plots. **Ctrl+scroll down** widens the amplitude range. Press **Esc** while a waveform has focus to reset both axes. Capture and detection continue during inspection.

After a session ends, use **File → Save Raw Audio** to save the latest unfiltered mono audio as a float32 WAV at the input sample rate. CoughLens keeps these samples in a temporary local file until another session begins or the app closes. Save the WAV before starting another session if you want to retain it.

## Open and export session reports

Before starting a scan, open **Settings** and enter the patient, doctor, laboratory, and reviewer names. Use **Choose image** to add a PNG or JPEG signature image. Save the settings to use them on new scans. CoughLens records scan time and the actual duration automatically.

The app stores the entered names and the embedded signature image in the local `settings.json` file beside the launcher. Check the patient name before each scan. Changes in Settings apply to future scans and leave existing PDFs intact.

CoughLens automatically saves a one-page A4 PDF in the project's `reports/` folder after a timed capture or demo completes, a recording reaches its end, or you stop a continuous session that produced a score. Select **Show reports** to browse recent sessions. Select a report to preview it, then choose **Print** or **Save as PDF** to make a copy. The local history stores PDF summaries without source audio.

After the first score appears, choose **File → Export → Session Report as PDF…** or press **Ctrl+Shift+E**. Save the PDF to a folder of your choice. You can export during a session or after it ends. The report captures the session as it stood when you chose Export.

The PDF includes the report settings, scan time and duration, audio source, model, event threshold, current and peak scores, cough in recording percentage, total detections, and up to 60 seconds of the score trend. Use **Edit → Copy Session Summary** to copy the key numbers as text.

In **Settings**, you can edit the two acoustic reference boundaries for **Cough in recording %** and enter a separate reviewer comment. The report prints the measured share beside its matching range. The default boundaries of 5% and 20% are display groupings for flagged audio. They have no clinical interpretation, and any reviewer comment is entered manually.

## How scores are produced

1. PortAudio captures mono frames from the selected device. File replay decodes to mono through libsndfile. **Source stream** shows that waveform before filtering. The level meter displays the original signal's relative RMS amplitude.
2. A stateful 80 Hz to 5 kHz band-pass reduces rumble and high-frequency noise. The upper cutoff is lowered if the source rate requires it. **Processed stream** shows these same filtered frames before the analyzer resamples each window to 16 kHz.
3. YAMNet scores a 0.975-second window every 0.25 seconds. A final window covers audio after the last scheduled score when a timed capture or file ends. A score at or above 50% opens an event. Consecutive high scores remain part of the same event. The detector rearms once scores stay below 32.5% for 0.75 seconds.

The event threshold is a software default. The pretrained AudioSet model runs on the CPU through LiteRT. [Google MediaPipe audio classifier](https://developers.google.com/edge/mediapipe/solutions/audio/audio_classifier) · [YAMNet model and class map](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet)

## Sample checks

Run the batch score command after setup. It uses the same analyzer as the live dashboard. Supply local file paths to score other recordings.

```powershell
.\.venv\Scripts\python.exe -m coughlens setup
.\.venv\Scripts\python.exe -m coughlens score
.\.venv\Scripts\python.exe -m coughlens score samples/coughvid-age1.wav
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

| Published recording | Duration | Peak cough score | Peak window ends | Detected events |
| --- | ---: | ---: | ---: | ---: |
| Child cough #1, age 4½ | 2.90 s | 95.7% | 1.225 s | 1 |
| Child cough #2, same child | 0.98 s | 89.1% | 0.975 s | 1 |
| One-month-old baby crying | 89.63 s | 50.0% | 60.725 s | 1 |
| COUGHVID cough, reported age 1 year | 8.10 s | 98.8% | 5.725 s | 1 |

The cry recording produced one false detection with the filter enabled. These runs show how the pipeline responds to individual recordings. Accuracy for babies under one year old remains unverified.

The three setup clips are unmodified CC0 downloads by Joseph Sardin. [Child cough #1](https://bigsoundbank.com/cough-4-year-old-girl-1-s1423.html) · [Child cough #2](https://bigsoundbank.com/cough-4-year-old-girl-2-s1424.html) · [One-month-old baby crying](https://bigsoundbank.com/1-month-baby-crying-s0881.html)

The extra local COUGHVID test uses Lara Orlandic, Tomas Teijeiro, and David Atienza's EPFL dataset. The pinned Virufy mirror lists the reported age. To recreate the local `samples/coughvid-age1.wav`, download the linked WebM and convert its audio with `ffmpeg -i INPUT.webm -map 0:a:0 -ac 1 -ar 16000 -c:a pcm_s16le -map_metadata -1 samples/coughvid-age1.wav`. The changes are mono downmix, 16 kHz resampling, and conversion to PCM WAV. [COUGHVID dataset](https://zenodo.org/records/4498364) · [Source audio](https://raw.githubusercontent.com/virufy/virufy-cdf-coughvid/43bef26593652bc5ea4024eefbb0337e9359839b/virufy-cdf-coughvid/1d471862-8805-411b-bd10-2b8e9ffdf718.webm) · [Source metadata](https://raw.githubusercontent.com/virufy/virufy-cdf-coughvid/43bef26593652bc5ea4024eefbb0337e9359839b/virufy-cdf-coughvid.csv) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Reuse the modules

`coughlens.audio` provides capture and replay sources. `coughlens.preprocessing.AudioPreprocessor(input_rate)` filters successive mono PCM blocks at the source rate. Pass the results to `coughlens.analysis.StreamAnalyzer(model, input_rate)`, which works without Qt and accepts any `Predictor`. Call `push(filtered_block)` for each block and `finish()` at the end. `coughlens.engine` supplies a predictor and accepts a local YAMNet model path. `coughlens.session.SessionRecorder` produces an immutable snapshot for `coughlens.report.export_session_pdf(snapshot, path)` or `coughlens.report.ReportStore(directory)`. `coughlens.ui.Dashboard` takes data through its public methods so it can be used with another controller. The public interfaces include Doxygen-compatible comments.
