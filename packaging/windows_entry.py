"""! Windowed Windows launcher for the CoughLens desktop command."""

from contextlib import redirect_stderr, redirect_stdout
from ctypes import windll
from io import StringIO
import sys

from coughlens.__main__ import main


def launch() -> int:
    """! Pass Windows launch options to the desktop command and surface startup errors."""
    arguments = ["run", *sys.argv[1:]]
    if sys.stderr is not None:
        return main(arguments)

    # The windowed bootloader has no console streams for diagnostics or argparse.
    output = StringIO()
    try:
        with redirect_stderr(output), redirect_stdout(output):
            exit_code = main(arguments)
    except SystemExit as error:
        exit_code = error.code

    message = output.getvalue().strip()
    if exit_code or (message and any(option in arguments for option in ("--help", "-h"))):
        icon = 0x10 if exit_code else 0x40  # MB_ICONERROR or MB_ICONINFORMATION.
        windll.user32.MessageBoxW(None, message or "CoughLens could not open.", "CoughLens", icon)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(launch())
