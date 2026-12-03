# CoughLens

CoughLens is a Python desktop app for exploring cough sounds from a microphone or recording. It shows an ECG-style **audio waveform**, a rolling YAMNet cough score, the session peak, and a count of detected sound events. Microphone audio is processed locally in memory.

The percentage is the model's score for the acoustic **Cough** class in the current window. It is uncalibrated for infants and has no clinical interpretation. Crying, speech, and background sounds can produce detections. A cough can also be missed.

## Run on Windows

Open PowerShell in the project folder with 64-bit Python 3.13 available.

```powershell
.\Run-CoughLens.ps1
```

First launch installs dependencies and downloads the model and demo clips. Later sessions run locally. Pass `-Setup` to refresh dependencies and verify the downloads or `-Mute` to start with sound alerts off.

- Choose a microphone and select **Start mic**. **Stop** ends capture and keeps the latest plots visible.
- Select **Open audio** to analyze a WAV, FLAC, OGG, MP3, or AIFF file at recording speed. The file feeds the graphs silently.
- Select **Try sample** to replay a published child-cough clip. **Beep on cough detection** plays the system sound once per new detection.
- Select **Refresh** to re-enumerate input endpoints. If a mic fails to open, check Windows microphone access or choose another endpoint.

## Export a session report

After the first score appears, choose **File → Export → Session Report as PDF…** or press **Ctrl+Shift+E**. Save the PDF to a folder of your choice. You can export during a session or after it ends. The report captures the session as it stood when you chose Export.

The PDF includes the audio source, analyzed duration, model, event threshold, current and peak scores, total detections, and up to 60 seconds of the score trend. It contains no audio. Use **Edit → Copy Session Summary** to copy the key numbers as text.

## How scores are produced

1. PortAudio captures mono frames from the selected device. File replay decodes to mono through libsndfile. The upper plot shows the original-rate waveform.
2. The analyzer resamples each window to 16 kHz. YAMNet scores a 0.975-second window every 0.25 seconds. An end-of-file window includes audio after the last scheduled score.
3. The lower plot displays `100 × Cough class score`. A score at or above 50% opens an event. Consecutive high scores remain part of the same event. The detector rearms once scores stay below 32.5% for 0.75 seconds.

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
| Child cough #1, age 4½ | 2.90 s | 96.9% | 1.225 s | 1 |
| Child cough #2, same child | 0.98 s | 94.1% | 0.975 s | 1 |
| One-month-old baby crying | 89.63 s | 66.8% | 55.975 s | 2 |
| COUGHVID cough, reported age 1 year | 8.10 s | 99.2% | 2.475 s | 1 |

The cry recording crossed the event line twice. These examples show the output of the audio and scoring pipeline. Accuracy for babies under one year old remains unverified.

The three setup clips are unmodified CC0 downloads by Joseph Sardin. [Child cough #1](https://bigsoundbank.com/cough-4-year-old-girl-1-s1423.html) · [Child cough #2](https://bigsoundbank.com/cough-4-year-old-girl-2-s1424.html) · [One-month-old baby crying](https://bigsoundbank.com/1-month-baby-crying-s0881.html)

The extra local COUGHVID test uses Lara Orlandic, Tomas Teijeiro, and David Atienza's EPFL dataset. The pinned Virufy mirror lists the reported age. To recreate the local `samples/coughvid-age1.wav`, download the linked WebM and convert its audio with `ffmpeg -i INPUT.webm -map 0:a:0 -ac 1 -ar 16000 -c:a pcm_s16le -map_metadata -1 samples/coughvid-age1.wav`. The changes are mono downmix, 16 kHz resampling, and conversion to PCM WAV. [COUGHVID dataset](https://zenodo.org/records/4498364) · [Source audio](https://raw.githubusercontent.com/virufy/virufy-cdf-coughvid/43bef26593652bc5ea4024eefbb0337e9359839b/virufy-cdf-coughvid/1d471862-8805-411b-bd10-2b8e9ffdf718.webm) · [Source metadata](https://raw.githubusercontent.com/virufy/virufy-cdf-coughvid/43bef26593652bc5ea4024eefbb0337e9359839b/virufy-cdf-coughvid.csv) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Reuse the modules

`coughlens.audio` provides capture and replay sources. `coughlens.engine` accepts a local YAMNet model path. `coughlens.analysis.StreamAnalyzer(model, input_rate)` works without Qt and accepts any object implementing the `Predictor` protocol. Call `push(mono_block)` for each block and `finish()` at the end of a file. `coughlens.session.SessionRecorder` collects summary metrics and produces an immutable snapshot for `coughlens.report.export_session_pdf(snapshot, path)`. `coughlens.ui.Dashboard` takes data through its public methods so it can be used with another controller. The public interfaces include Doxygen-compatible comments.
