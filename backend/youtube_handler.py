"""
YouTube URL handler.

Downloads the first `max_seconds` of audio from a YouTube URL using yt-dlp
and returns a temporary file path for further analysis.
"""
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_YOUTUBE_RE = re.compile(
    r"(https?://)?(www\.)?(youtube\.com/watch\?v=|youtu\.be/)[\w\-]+"
)


def is_youtube_url(url: str) -> bool:
    return bool(_YOUTUBE_RE.search(url))


def download_audio(url: str, max_seconds: int = 90) -> Path:
    """
    Download audio from a YouTube URL and return the path to a temporary WAV file.

    Uses yt-dlp with `--download-sections` to limit download to `max_seconds`.

    Parameters
    ----------
    url         : YouTube video URL
    max_seconds : Seconds of audio to download (default 90)

    Returns
    -------
    Path to a temporary WAV file.  Caller is responsible for deleting it.
    """
    tmp_dir = Path(tempfile.mkdtemp(prefix="audio_sim_"))
    out_template = str(tmp_dir / "audio.%(ext)s")

    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--extract-audio",
        "--audio-format", "wav",
        "--audio-quality", "5",          # medium quality – faster download
        "--download-sections", f"*0:00-0:{max_seconds:02d}",
        "--force-keyframes-at-cuts",
        "--output", out_template,
        "--quiet",
        "--no-warnings",
        url,
    ]

    logger.info("Downloading YouTube audio: %s", url)
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("YouTube download timed out after 120 s") from exc

    if result.returncode != 0:
        raise RuntimeError(
            f"yt-dlp failed (exit {result.returncode}): {result.stderr.strip()}"
        )

    # Find the output file
    wav_files = list(tmp_dir.glob("*.wav"))
    if not wav_files:
        # yt-dlp may have produced a different extension if ffmpeg not available
        any_files = list(tmp_dir.iterdir())
        if not any_files:
            raise RuntimeError("yt-dlp produced no output file.")
        return any_files[0]

    return wav_files[0]
