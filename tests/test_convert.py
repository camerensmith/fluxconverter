from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from PIL import Image

from fluxconverter.core.convert import ConvertOptions, Destination, convert_file
from fluxconverter.core.probe import probe
from fluxconverter.core.tools import ffmpeg_path


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("media")
    video = root / "clip.mp4"
    audio = root / "tone.wav"
    image = root / "red.png"
    subprocess.run(
        [
            ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            ffmpeg_path(),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            str(audio),
        ],
        check=True,
        capture_output=True,
    )
    Image.new("RGB", (64, 48), "red").save(image)
    return root


def test_probe_reads_audio_video_and_image(media_dir: Path):
    video = probe(media_dir / "clip.mp4")
    audio = probe(media_dir / "tone.wav")
    image = probe(media_dir / "red.png")
    assert video.kind == "video"
    assert video.width == 320
    assert video.height == 240
    assert audio.kind == "audio"
    assert audio.sample_rate == 44100
    assert image.kind == "image"
    assert image.width == 64
    assert image.height == 48


def test_convert_audio_to_mp3(media_dir: Path, tmp_path: Path):
    result = convert_file(
        media_dir / "tone.wav",
        ConvertOptions(kind="audio", output_format="mp3", audio_bitrate_kbps=128, sample_rate=44100),
        Destination(mode="custom", custom_dir=tmp_path),
    )
    assert result.output_path.exists()
    assert result.output_path.stat().st_size > 0
    info = probe(result.output_path)
    assert info.codec == "mp3"


def test_convert_video_to_webm(media_dir: Path, tmp_path: Path):
    result = convert_file(
        media_dir / "clip.mp4",
        ConvertOptions(kind="video", output_format="webm", video_codec="VP9", resolution="Original"),
        Destination(mode="custom", custom_dir=tmp_path),
    )
    assert result.output_path.exists()
    assert result.output_path.stat().st_size > 0
    info = probe(result.output_path)
    assert info.codec in {"vp9", "vp8"}


def test_convert_image_to_webp_and_resize(media_dir: Path, tmp_path: Path):
    result = convert_file(
        media_dir / "red.png",
        ConvertOptions(
            kind="image",
            output_format="webp",
            quality=80,
            resize=True,
            width=32,
            height=32,
            keep_aspect=True,
        ),
        Destination(mode="custom", custom_dir=tmp_path),
    )
    assert result.output_path.exists()
    assert result.output_path.stat().st_size > 0
    with Image.open(result.output_path) as image:
        assert image.format == "WEBP"
        assert image.size[0] <= 32
        assert image.size[1] <= 32


def test_output_folder_destination(media_dir: Path):
    source = media_dir / "red.png"
    result = convert_file(
        source,
        ConvertOptions(kind="image", output_format="jpg", quality=70),
        Destination(mode="output_folder"),
    )
    assert result.output_path.parent == source.parent / "output"
    assert result.output_path.exists()
