from __future__ import annotations

import os
import shutil
from pathlib import Path


def _bundled(name: str) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    return Path(__file__).resolve().parent.parent / "bin" / f"{name}{suffix}"


def find_tool(name: str) -> str:
    bundled = _bundled(name)
    if bundled.exists():
        return str(bundled)

    found = shutil.which(name)
    if found:
        return found

    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass

    raise FileNotFoundError(
        f"{name} was not found. Install FFmpeg and make sure {name} is on PATH."
    )


def ffmpeg_path() -> str:
    return find_tool("ffmpeg")


def ffprobe_path() -> str:
    return find_tool("ffprobe")
