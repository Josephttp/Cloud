"""
Audio Similarity Finder – FastAPI backend.

Endpoints
---------
POST /api/analyze
    Body: multipart form with `file` (audio file)
       OR JSON { "url": "https://..." }   (Spotify or YouTube)
    Returns: { features, recommendations[] }

GET  /api/health
    Returns: { status: "ok" }
"""
import logging
import os
import shutil
import tempfile
import urllib.parse
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from audio_analyzer import extract_features
from spotify_client import (
    extract_spotify_track_id,
    get_recommendations_from_features,
    get_spotify_track_features,
    get_track_info,
)
from youtube_handler import download_audio, download_mp3, is_youtube_url

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(title="Audio Similarity Finder", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ALLOWED_EXTENSIONS = {".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".wma"}
MAX_UPLOAD_MB = 50


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _validate_audio_file(filename: str) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            400,
            f"Unsupported file type '{ext}'. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
        )


def _build_response(features: dict, recommendations: list[dict],
                    source_track: dict | None = None) -> dict:
    return {
        "source_track": source_track,
        "features": {
            k: v for k, v in features.items() if k != "seed_track_id"
        },
        "recommendations": recommendations,
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.post("/api/analyze/file")
async def analyze_file(file: UploadFile = File(...)):
    """Analyse an uploaded audio file and return 10 similar Spotify tracks."""
    _validate_audio_file(file.filename or "")

    # Check size
    contents = await file.read()
    if len(contents) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File too large. Maximum size: {MAX_UPLOAD_MB} MB")

    suffix = Path(file.filename or "audio").suffix.lower()
    tmp_file = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp_file.write(contents)
        tmp_file.flush()
        tmp_file.close()

        logger.info("Analysing uploaded file: %s (%d bytes)", file.filename, len(contents))
        features = extract_features(tmp_file.name)
        recommendations = get_recommendations_from_features(features, limit=10)
        return _build_response(features, recommendations)

    except Exception as exc:
        logger.exception("Error analysing file")
        raise HTTPException(500, str(exc)) from exc
    finally:
        os.unlink(tmp_file.name)


class URLRequest(BaseModel):
    url: str


@app.post("/api/analyze/url")
async def analyze_url(body: URLRequest):
    """
    Analyse from a URL.

    - Spotify track URL  → use Spotify's own audio features + seed track
    - YouTube URL        → download audio, analyse locally with librosa
    """
    url = body.url.strip()

    # --- Spotify ---
    track_id = extract_spotify_track_id(url)
    if track_id:
        logger.info("Spotify track detected: %s", track_id)
        try:
            features = get_spotify_track_features(track_id)
            source_track = get_track_info(track_id)
            seed_track_id = features.pop("seed_track_id", track_id)
            recommendations = get_recommendations_from_features(
                features, limit=10, seed_track_id=seed_track_id
            )
            return _build_response(features, recommendations, source_track)
        except Exception as exc:
            logger.exception("Error processing Spotify URL")
            raise HTTPException(500, str(exc)) from exc

    # --- YouTube ---
    if is_youtube_url(url):
        logger.info("YouTube URL detected: %s", url)
        tmp_audio: Path | None = None
        try:
            tmp_audio = download_audio(url, max_seconds=90)
            features = extract_features(tmp_audio)
            recommendations = get_recommendations_from_features(features, limit=10)
            return _build_response(features, recommendations)
        except Exception as exc:
            logger.exception("Error processing YouTube URL")
            raise HTTPException(500, str(exc)) from exc
        finally:
            if tmp_audio and tmp_audio.exists():
                shutil.rmtree(tmp_audio.parent, ignore_errors=True)

    raise HTTPException(400, "URL must be a Spotify track URL or a YouTube video URL.")


# ---------------------------------------------------------------------------
# Download endpoint
# ---------------------------------------------------------------------------

class DownloadRequest(BaseModel):
    input: str  # YouTube URL, Spotify URL, or "Artist Song" free text


@app.post("/api/download")
async def download_track(body: DownloadRequest, background_tasks: BackgroundTasks):
    """
    Download a track as an MP3 file.

    Accepts:
    - YouTube URL  → download directly
    - Spotify URL  → resolve track info, search YouTube, download
    - Free text    → search YouTube (e.g. "Nirvana Smells Like Teen Spirit")
    """
    raw = body.input.strip()
    if not raw:
        raise HTTPException(400, "Input must not be empty.")

    search_query: str

    # --- Spotify URL → extract track name + artist ---
    track_id = extract_spotify_track_id(raw)
    if track_id:
        logger.info("Spotify URL for download: %s", track_id)
        try:
            info = get_track_info(track_id)
            artist = info["artists"][0] if info.get("artists") else ""
            search_query = f"{artist} {info['name']}"
        except Exception as exc:
            logger.exception("Failed to resolve Spotify URL")
            raise HTTPException(500, f"Could not resolve Spotify track: {exc}") from exc

    # --- YouTube URL → pass through directly ---
    elif is_youtube_url(raw):
        search_query = raw

    # --- Anything else → treat as a search query ---
    else:
        search_query = raw

    try:
        mp3_path, filename = download_mp3(search_query)
    except RuntimeError as exc:
        logger.exception("MP3 download failed")
        raise HTTPException(500, str(exc)) from exc

    # Clean up the temp directory after FastAPI sends the file
    tmp_dir = mp3_path.parent
    background_tasks.add_task(shutil.rmtree, str(tmp_dir), True)

    # RFC 5987 encoded filename for Content-Disposition
    encoded_name = urllib.parse.quote(filename, safe="")
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"{filename}\"; "
            f"filename*=UTF-8''{encoded_name}"
        )
    }

    return FileResponse(
        path=str(mp3_path),
        media_type="audio/mpeg",
        filename=filename,
        headers=headers,
    )


# ---------------------------------------------------------------------------
# Serve the frontend (index.html + static assets) from /
# ---------------------------------------------------------------------------

_frontend_dir = Path(__file__).parent.parent / "frontend"
if _frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")

# ---------------------------------------------------------------------------
# Dev entry-point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
