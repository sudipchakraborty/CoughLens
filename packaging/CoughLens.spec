"""! Build the windowed CoughLens executable and its application libraries."""

from os import environ
from pathlib import Path
import sys

from PIL import Image, ImageDraw
from PyInstaller.depend.bindepend import resolve_library_path
from PyInstaller.utils.hooks import collect_dynamic_libs
from PyInstaller.utils.win32.winutils import get_system_path

spec_directory = Path(SPECPATH).resolve()
project_directory = spec_directory.parent
sys.path.insert(0, str(project_directory))

from coughlens.engine import DEFAULT_MODEL_PATH
from coughlens.samples import SAMPLE_DIRECTORY, SAMPLES


def make_icon(destination):
    """! Draw a pulse trace in the dashboard palette as a multi-size Windows icon."""
    image = Image.new("RGBA", (512, 512))
    drawing = ImageDraw.Draw(image)
    drawing.rounded_rectangle((16, 16, 495, 495), radius=110, fill="#122438")
    pulse = [(94, 270), (171, 270), (208, 207), (258, 348), (310, 156), (353, 270), (418, 270)]
    drawing.line(pulse, fill="#64dce6", width=32, joint="curve")
    for x, y in (pulse[0], pulse[-1]):
        drawing.ellipse((x - 16, y - 16, x + 16, y + 16), fill="#64dce6")
    image.save(destination, sizes=[(size, size) for size in (16, 24, 32, 48, 64, 128, 256)])


icon = Path(workpath) / "CoughLens.ico"
make_icon(icon)

# Keep the same resource paths relative to the package root in source and frozen builds.
assets = [(str(DEFAULT_MODEL_PATH), "models")]
assets.extend((str(SAMPLE_DIRECTORY / sample.filename), "samples") for sample in SAMPLES)

thread_runtime = "vcruntime140_threads.dll"
# LiteRT's CPU interpreter loads these libraries beside its Python extension.
litert_binaries = collect_dynamic_libs(
    "ai_edge_litert", search_patterns=["libLiteRt.dll", "pywrap_litert_common.dll", thread_runtime]
)
# The wheel can depend on a separately installed MSVC runtime. PyInstaller skips
# most DLLs from System32, so collect this LiteRT dependency alongside its DLLs.
if all(Path(source).name.lower() != thread_runtime for source, _ in litert_binaries):
    redist_directory = environ.get("VCToolsRedistDir")
    crt_directories = list(Path(redist_directory).glob("*/Microsoft.VC*.CRT")) if redist_directory else []
    runtime_path = resolve_library_path(thread_runtime, [*crt_directories, *get_system_path()])
    if runtime_path is None:
        raise RuntimeError("Install the current Microsoft Visual C++ Redistributable to build LiteRT on Windows.")
    print(f"Collecting the LiteRT C++ thread runtime from {runtime_path}")
    litert_binaries.append((runtime_path, "ai_edge_litert"))

analysis = Analysis(
    [str(spec_directory / "windows_entry.py")],
    pathex=[str(project_directory)],
    binaries=litert_binaries,
    datas=assets,
    hiddenimports=["ai_edge_litert._pywrap_litert_interpreter_wrapper"],
)
archive = PYZ(analysis.pure)
executable = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="CoughLens",
    console=False,
    icon=str(icon),
    upx=False,
)
distribution = COLLECT(executable, analysis.binaries, analysis.datas, name="CoughLens", upx=False)
