"""Desktop, download, and batch scoring entry points for CoughLens."""

import argparse
from pathlib import Path
import sys


def _setup(model_only: bool) -> int:
    from .engine import fetch_model
    from .samples import SAMPLES, fetch_sample

    print(f"Model ready at {fetch_model()}")
    if model_only:
        return 0
    failures = 0
    for sample in SAMPLES:
        try:
            print(f"Sample ready at {fetch_sample(sample)}")
        except (OSError, RuntimeError) as error:
            failures += 1
            print(f"Could not download {sample.filename}. {error}", file=sys.stderr)
    return int(failures > 0)


def _score(paths: list[Path]) -> int:
    from .analysis import StreamAnalyzer
    from .audio import AudioSourceError, FileSource
    from .engine import CoughEngine
    from .preprocessing import AudioPreprocessor
    from .samples import SAMPLE_DIRECTORY, SAMPLES

    model = CoughEngine()
    paths = paths or [SAMPLE_DIRECTORY / sample.filename for sample in SAMPLES]
    failures = 0
    print(f"{model.name} acoustic cough scores. Event threshold {model.threshold:.0%}.")
    print(f"{'File':28} {'Duration':>9} {'Peak':>8} {'Peak at':>9} {'Windows':>8} {'Events':>7}")
    for path in paths:
        source = FileSource(path, block_ms=250, pace=False)
        try:
            source.start()
            analyzer = StreamAnalyzer(model, source.sample_rate)
            preprocessor = AudioPreprocessor(source.sample_rate)
            frames_read = 0
            points = []
            while True:
                try:
                    frames = source.read()
                except EOFError:
                    points.extend(analyzer.finish())
                    break
                frames_read += frames.size
                points.extend(analyzer.push(preprocessor.process(frames)))
            if not points:
                raise ValueError("The file contains no audio frames.")
            peak = max(points, key=lambda point: point.score)
            duration = frames_read / source.sample_rate
            print(f"{path.name:28} {duration:8.2f}s {peak.score:8.1%} {peak.seconds:8.3f}s "
                  f"{len(points):8} {points[-1].event_count:7}")
        except (AudioSourceError, ValueError) as error:
            failures += 1
            print(f"Could not score {path.name}. {error}", file=sys.stderr)
        finally:
            source.close()
    return int(failures > 0)


def main(argv: list[str] | None = None) -> int:
    """! Dispatch the default desktop dashboard, setup, or local scoring."""
    parser = argparse.ArgumentParser(prog="python -m coughlens", description="Local acoustic cough detection.")
    commands = parser.add_subparsers(dest="command")
    setup = commands.add_parser("setup", help="Download the model and public demo audio")
    setup.add_argument("--model-only", action="store_true", help="Skip the demo audio downloads")
    score = commands.add_parser("score", help="Score audio files or the demo clips")
    score.add_argument("files", nargs="*", type=Path)
    run = commands.add_parser("run", help="Open the desktop dashboard")
    run.add_argument("--audio", type=Path, help="Analyze this recording on launch")
    run.add_argument("--mute", action="store_true", help="Start with sound alerts turned off")
    run.add_argument("--data-dir", type=Path, help="Directory for local preferences, settings, and reports")
    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            return _setup(args.model_only)
        if args.command == "score":
            return _score(args.files)
        from .app import run_dashboard

        return run_dashboard(getattr(args, "audio", None), mute=getattr(args, "mute", False),
                             data_directory=getattr(args, "data_dir", None))
    except (OSError, ImportError, RuntimeError, ValueError) as error:
        print(f"CoughLens could not start or finish this operation. {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
