"""AIFORGE banner for the installer. Printed only to interactive terminals, never in pipes, CI or tests."""

import os
import sys
from pathlib import Path

TAGLINE = "AI engineering skills for coding agents  |  free & open source  |  github.com/kumardhruv88/skills"
_ART = (Path(__file__).with_name("banner.txt")).read_text(encoding="utf-8")


def render(color: bool = True) -> str:
    lines = _ART.rstrip("\n").splitlines()
    if color:
        # orange -> red gradient, top to bottom (ANSI 256 colours)
        shades = [214, 208, 202, 196, 160, 124]
        lines = [f"\033[38;5;{shades[i % len(shades)]}m{line}\033[0m" for i, line in enumerate(lines)]
    tag = f"\033[2m{TAGLINE}\033[0m" if color else TAGLINE
    return "\n".join(lines) + "\n" + tag + "\n"


def show(stream=None) -> None:
    """Print the banner if `stream` is a TTY and NO_COLOR/AIFORGE_NO_BANNER aren't set. Never raises."""
    stream = stream or sys.stdout
    try:
        if os.environ.get("AIFORGE_NO_BANNER") or not stream.isatty():
            return
        color = not os.environ.get("NO_COLOR")
        if os.name == "nt" and color:
            os.system("")  # enables ANSI escape processing in classic Windows consoles
        stream.write(render(color) + "\n")
        stream.flush()
    except (UnicodeEncodeError, OSError, ValueError):
        try:
            stream.write("AIFORGE - AI engineering skills for coding agents\n\n")
        except Exception:  # noqa: BLE001 - a banner must never break the installer
            pass
