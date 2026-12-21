from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .probe import MediaInfo, probe
from .tools import ffmpeg_path

ProgressCallback = Callable[[int], None]

AUDIO_FORMATS = ("mp3", "wav", "flac", "m4a", "aac")
VIDEO_FORMATS = ("mp4", "webm", "avi", "mov")
IMAGE_FORMATS = ("webp", "png", "jpg", "jpeg", "bmp", "tiff")

VIDEO_CODECS = {
    "mp4": ("H.264", "H.265", "AV1"),
    "mov": ("H.264", "H.265"),
    "webm": ("VP9", "AV1"),
    "avi": ("H.264",),
}

VIDEO_ENCODERS = {
    "H.264": "libx264",
    "H.265": "libx265",
    "VP9": "libvpx-vp9",
    "AV1": "libaom-av1",
}

AUDIO_ENCODERS = {
    "mp3": "libmp3lame",
    "wav": "pcm_s16le",
    "flac": "flac",
    "m4a": "aac",
    "aac": "aac",
}

CONTAINER_AUDIO = {
    "mp4": "aac",
    "mov": "aac",
    "webm": "libopus",
    "avi": "libmp3lame",
}

RESOLUTIONS = {
    "Original": None,
    "4K (3840x2160)": (3840, 2160),
    "1080p (1920x1080)": (1920, 1080),
    "720p (1280x720)": (1280, 720),
    "480p (854x480)": (854, 480),
}

VIDEO_BITRATES = {
    "Auto": None,
    "50 Mbps": "50M",
    "25 Mbps": "25M",
    "10 Mbps": "10M",
    "5 Mbps": "5M",
    "2 Mbps": "2M",
}


@dataclass
class ConvertOptions:
    kind: str
    output_format: str
    audio_bitrate_kbps: int = 192
    sample_rate: int | None = None
    video_codec: str = "H.264"
    resolution: str = "Original"
    video_bitrate: str = "Auto"
    quality: int = 80
    resize: bool = False
    width: int = 1920
    height: int = 1080
    keep_aspect: bool = True


@dataclass
class Destination:
    mode: str = "custom"
    custom_dir: Path | None = None


@dataclass
class ConvertResult:
    input_path: Path
    output_path: Path
    info: MediaInfo | None = None
    error: str | None = None
    extras: dict = field(default_factory=dict)


def codecs_for_format(output_format: str) -> tuple[str, ...]:
    return VIDEO_CODECS.get(output_format, ("H.264",))


def resolve_output_path(input_path: Path, output_format: str, destination: Destination) -> Path:
    input_path = Path(input_path)
    ext = "jpg" if output_format == "jpeg" else output_format
    filename = f"{input_path.stem}.{ext}"

    if destination.mode == "replace":
        return input_path.with_name(filename)
    if destination.mode == "output_folder":
        out_dir = input_path.parent / "output"
    else:
        if destination.custom_dir is None:
            raise ValueError("Choose a destination folder.")
        out_dir = Path(destination.custom_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    candidate = out_dir / filename
    if candidate.resolve() == input_path.resolve():
        candidate = out_dir / f"{input_path.stem}-converted.{ext}"
    return _unique_path(candidate)


def convert_file(
    input_path: Path | str,
    options: ConvertOptions,
    destination: Destination,
    on_progress: ProgressCallback | None = None,
) -> ConvertResult:
    input_path = Path(input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    output_path = resolve_output_path(input_path, options.output_format, destination)
    replace_original = destination.mode == "replace"
    target = output_path
    temp_path: Path | None = None

    if replace_original:
        suffix = output_path.suffix
        fd, tmp_name = tempfile.mkstemp(prefix=f".{input_path.stem}-", suffix=suffix, dir=str(input_path.parent))
        os.close(fd)
        temp_path = Path(tmp_name)
        target = temp_path

    try:
        if options.kind == "image":
            _convert_image(input_path, target, options, on_progress)
        else:
            _convert_av(input_path, target, options, on_progress)

        if replace_original:
            if output_path.exists() and output_path.resolve() != input_path.resolve():
                output_path.unlink()
            temp_path.replace(output_path)
            if input_path.exists() and input_path.resolve() != output_path.resolve():
                input_path.unlink()
            temp_path = None

        if on_progress:
            on_progress(100)
        return ConvertResult(input_path=input_path, output_path=output_path, info=probe(output_path))
    except Exception:
        if target.exists() and target != input_path:
            target.unlink(missing_ok=True)
        raise
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _convert_image(
    input_path: Path,
    output_path: Path,
    options: ConvertOptions,
    on_progress: ProgressCallback | None,
) -> None:
    if on_progress:
        on_progress(10)
    fmt = options.output_format.lower()
    save_format = {"jpg": "JPEG", "jpeg": "JPEG", "tif": "TIFF", "tiff": "TIFF"}.get(fmt, fmt.upper())

    with Image.open(input_path) as image:
        image.load()
        converted = image
        if options.resize:
            converted = _resize_image(converted, options.width, options.height, options.keep_aspect)
        needs_rgb = (
            save_format == "JPEG" and converted.mode not in {"RGB", "L"}
        ) or (save_format == "BMP" and converted.mode == "RGBA")
        if needs_rgb:
            converted = converted.convert("RGB")

        save_kwargs: dict = {}
        if save_format in {"JPEG", "WEBP"}:
            save_kwargs["quality"] = int(options.quality)
        if save_format == "JPEG":
            save_kwargs["optimize"] = True
        converted.save(output_path, format=save_format, **save_kwargs)

    if on_progress:
        on_progress(90)


def _resize_image(image: Image.Image, width: int, height: int, keep_aspect: bool) -> Image.Image:
    width = max(1, int(width))
    height = max(1, int(height))
    if keep_aspect:
        resized = image.copy()
        resized.thumbnail((width, height), Image.Resampling.LANCZOS)
        return resized
    return image.resize((width, height), Image.Resampling.LANCZOS)


def _convert_av(
    input_path: Path,
    output_path: Path,
    options: ConvertOptions,
    on_progress: ProgressCallback | None,
) -> None:
    info = probe(input_path)
    cmd = _build_av_command(input_path, output_path, options)
    _run_ffmpeg(cmd, info.duration_sec, on_progress)


def _build_av_command(input_path: Path, output_path: Path, options: ConvertOptions) -> list[str]:
    cmd = [
        ffmpeg_path(),
        "-y",
        "-hide_banner",
        "-nostdin",
        "-progress",
        "pipe:1",
        "-nostats",
        "-i",
        str(input_path),
    ]

    if options.kind == "audio":
        fmt = options.output_format
        encoder = AUDIO_ENCODERS.get(fmt)
        if encoder is None:
            raise ValueError(f"Unsupported audio format: {fmt}")
        cmd += ["-vn", "-c:a", encoder]
        if fmt in {"mp3", "m4a", "aac"}:
            cmd += ["-b:a", f"{int(options.audio_bitrate_kbps)}k"]
        if options.sample_rate:
            cmd += ["-ar", str(int(options.sample_rate))]
    else:
        fmt = options.output_format
        allowed = codecs_for_format(fmt)
        codec = options.video_codec if options.video_codec in allowed else allowed[0]
        encoder = VIDEO_ENCODERS[codec]
        audio_encoder = CONTAINER_AUDIO[fmt]
        scale = RESOLUTIONS.get(options.resolution)
        if scale:
            width, height = scale
            cmd += [
                "-vf",
                (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    "scale=trunc(iw/2)*2:trunc(ih/2)*2"
                ),
            ]
        cmd += ["-c:v", encoder, "-c:a", audio_encoder, "-pix_fmt", "yuv420p"]
        bitrate = VIDEO_BITRATES.get(options.video_bitrate)
        if bitrate:
            cmd += ["-b:v", bitrate]
        else:
            cmd += _auto_quality_args(encoder)
        if encoder == "libvpx-vp9":
            cmd += ["-row-mt", "1"]
        if encoder == "libaom-av1":
            cmd += ["-cpu-used", "6"]
        if fmt in {"mp4", "mov"}:
            cmd += ["-movflags", "+faststart"]

    cmd.append(str(output_path))
    return cmd


def _auto_quality_args(encoder: str) -> list[str]:
    if encoder == "libx264":
        return ["-crf", "23", "-preset", "medium"]
    if encoder == "libx265":
        return ["-crf", "28", "-preset", "medium"]
    if encoder == "libvpx-vp9":
        return ["-crf", "32", "-b:v", "0"]
    if encoder == "libaom-av1":
        return ["-crf", "35", "-b:v", "0"]
    return []


def _run_ffmpeg(cmd: list[str], duration_sec: float | None, on_progress: ProgressCallback | None) -> None:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        assert process.stderr is not None
        stderr_chunks.append(process.stderr.read())

    drain = threading.Thread(target=_drain_stderr, daemon=True)
    drain.start()

    assert process.stdout is not None
    for raw in process.stdout:
        line = raw.strip()
        if not on_progress or not duration_sec or duration_sec <= 0:
            continue
        micros = None
        if line.startswith("out_time_us="):
            micros = _parse_int(line.split("=", 1)[1])
        elif line.startswith("out_time_ms="):
            value = _parse_int(line.split("=", 1)[1])
            micros = value * 1000 if value is not None else None
        if micros is None:
            continue
        percent = int(max(0, min(99, (micros / 1_000_000) / duration_sec * 100)))
        on_progress(percent)

    returncode = process.wait()
    drain.join(timeout=5)
    if returncode != 0:
        detail = "".join(stderr_chunks).strip() or f"ffmpeg exited with code {returncode}"
        raise RuntimeError(_short_ffmpeg_error(detail))


def _parse_int(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def _short_ffmpeg_error(detail: str) -> str:
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    useful = [line for line in lines if not line.startswith("frame=") and "time=" not in line]
    tail = useful[-8:] if useful else lines[-8:]
    return "\n".join(tail) if tail else detail


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    index = 1
    while True:
        candidate = path.with_name(f"{stem}-{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1
