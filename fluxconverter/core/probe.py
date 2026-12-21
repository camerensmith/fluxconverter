from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from .tools import ffprobe_path

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
VIDEO_EXTS = {".mp4", ".webm", ".avi", ".mov", ".mkv", ".m4v", ".wmv", ".flv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}


@dataclass
class MediaInfo:
    kind: str
    size_bytes: int
    duration_sec: float | None = None
    bitrate_kbps: int | None = None
    sample_rate: int | None = None
    channels: int | None = None
    width: int | None = None
    height: int | None = None
    codec: str | None = None
    format_name: str | None = None


def kind_for_path(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in IMAGE_EXTS:
        return "image"
    return None


def probe(path: Path) -> MediaInfo:
    path = Path(path)
    kind = kind_for_path(path)
    size = path.stat().st_size if path.exists() else 0
    if kind == "image":
        return _probe_image(path, size)
    if kind in {"audio", "video"}:
        return _probe_av(path, kind, size)
    raise ValueError(f"Unsupported file type: {path.suffix or path.name}")


def _probe_image(path: Path, size: int) -> MediaInfo:
    with Image.open(path) as image:
        width, height = image.size
        fmt = (image.format or path.suffix.lstrip(".")).lower()
    return MediaInfo(
        kind="image",
        size_bytes=size,
        width=width,
        height=height,
        format_name=fmt,
        codec=fmt,
    )


def _probe_av(path: Path, kind: str, size: int) -> MediaInfo:
    cmd = [
        ffprobe_path(),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    result = subprocess.run(
        cmd, check=False, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "ffprobe failed").strip()
        raise RuntimeError(detail)

    data = json.loads(result.stdout or "{}")
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = _to_float(fmt.get("duration"))
    bitrate = _to_int(fmt.get("bit_rate"))
    info = MediaInfo(
        kind=kind,
        size_bytes=size,
        duration_sec=duration,
        bitrate_kbps=int(bitrate / 1000) if bitrate else None,
        format_name=fmt.get("format_name"),
    )
    if audio:
        info.sample_rate = _to_int(audio.get("sample_rate"))
        info.channels = _to_int(audio.get("channels"))
        if info.bitrate_kbps is None:
            audio_br = _to_int(audio.get("bit_rate"))
            info.bitrate_kbps = int(audio_br / 1000) if audio_br else None
        if kind == "audio":
            info.codec = audio.get("codec_name")
    if video and kind == "video":
        info.width = _to_int(video.get("width"))
        info.height = _to_int(video.get("height"))
        info.codec = video.get("codec_name")
        if duration is None:
            info.duration_sec = _to_float(video.get("duration"))
    return info


def _to_int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
