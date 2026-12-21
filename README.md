# FluxConverter

Desktop converter for audio, video, and images.

## Requirements

- Python 3.10+
- FFmpeg and FFprobe on `PATH`

On Windows you can install FFmpeg with:

```powershell
winget install FFmpeg
```

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

## Run

```powershell
fluxconverter
```

Or:

```powershell
python -m fluxconverter.gui.main
```

## What it does

- Convert a queue of audio, video, or image files
- Read file details with FFprobe and Pillow
- Honor format, bitrate, resolution, quality, resize, and destination
- Show progress and the conversion error when a file fails

Images are converted with Pillow. Audio and video are converted with FFmpeg.

## Convert one file from the command line

```powershell
fluxconverter convert .\tone.wav --to mp3 --out .\out
```
