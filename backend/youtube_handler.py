"""
YouTube URL handler.

Downloads the first `max_seconds` of audio from a YouTube URL using yt-dlp
and returns a temporary file path for further analysis.
Also supports full MP3 downloads from a URL or search query.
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


def download_mp3(url_or_query: str) -> tuple[Path, str]:
    """
    Download a full song as MP3 from a YouTube URL or a free-text search query.

    Parameters
    ----------
    url_or_query : A YouTube URL, or a plain search string like "Artist Song".
                  Plain text is automatically prefixed with "ytsearch1:".

    Returns
    -------
    (path_to_mp3, safe_filename)
        path_to_mp3   – Path inside a temp dir; caller must delete the dir.
        safe_filename – Suggested filename for the Content-Disposition header.
    """
    if not is_youtube_url(url_or_query):
        # Treat as a search query
        target = f"ytsearch1:{url_or_query}"
    else:
        target = url_or_query

    tmp_dir = Path(tempfile.mkdtemp(prefix="mp3dl_"))
    out_template = str(tmp_dir / "%(title)s.%(ext)s")

    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--extract-audio",
        "--audio-format", "mp3",
        "--audio-quality", "0",          # best VBR quality
        "--output", out_template,
        "--quiet",
        "--no-warnings",
        target,
    ]

    logger.info("Downloading MP3: %s", target)
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("MP3 download timed out after 300 s") from exc

    if result.returncode != 0:
        raise RuntimeError(
            f"yt-dlp failed (exit {result.returncode}): {result.stderr.strip()}"
        )

    mp3_files = list(tmp_dir.glob("*.mp3"))
    if not mp3_files:
        any_files = list(tmp_dir.iterdir())
        if not any_files:
            raise RuntimeError("yt-dlp produced no output file.")
        return any_files[0], any_files[0].name

    mp3 = mp3_files[0]
    return mp3, mp3.name
