"""
Spotify API client built on Spotipy.

Handles:
  - Client-Credentials auth (no user login needed for recommendations/search)
  - Resolving Spotify track URLs → track IDs
  - Fetching audio features for a known Spotify track
  - Building recommendations from audio features + seed genres/tracks
  - Formatting track data for the API response
"""
import os
import re
import logging
from typing import Optional

import spotipy
from spotipy.oauth2 import SpotifyClientCredentials

logger = logging.getLogger(__name__)

# Spotify only allows ≤ 5 seed values in total across genres/tracks/artists
_MAX_SEEDS = 5
_MAX_GENRES_WHEN_SEEDED = 3   # leave room for a track seed
_SPOTIFY_TRACK_RE = re.compile(
    r"open\.spotify\.com/track/([A-Za-z0-9]+)"
)


def _build_client() -> spotipy.Spotify:
    client_id = os.environ.get("SPOTIFY_CLIENT_ID")
    client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError(
            "SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET must be set in environment."
        )
    auth = SpotifyClientCredentials(
        client_id=client_id,
        client_secret=client_secret,
    )
    return spotipy.Spotify(auth_manager=auth)


def extract_spotify_track_id(url: str) -> Optional[str]:
    """Return the Spotify track ID from a track URL, or None."""
    m = _SPOTIFY_TRACK_RE.search(url)
    return m.group(1) if m else None


def _format_track(track: dict) -> dict:
    """Extract the fields we want to return to the client."""
    artists = [a["name"] for a in track.get("artists", [])]
    album = track.get("album", {})
    images = album.get("images", [])
    image_url = images[0]["url"] if images else None
    return {
        "id": track["id"],
        "name": track["name"],
        "artists": artists,
        "album": album.get("name", ""),
        "image_url": image_url,
        "preview_url": track.get("preview_url"),
        "external_url": track.get("external_urls", {}).get("spotify"),
        "popularity": track.get("popularity", 0),
        "duration_ms": track.get("duration_ms", 0),
    }


def get_recommendations_from_features(
    features: dict,
    limit: int = 10,
    seed_track_id: Optional[str] = None,
) -> list[dict]:
    """
    Call Spotify /recommendations with audio features derived from audio
    analysis (or from a known Spotify track).

    Parameters
    ----------
    features      : dict with keys energy, valence, danceability,
                    acousticness, instrumentalness, tempo, genres
    limit         : number of recommendations to return
    seed_track_id : optional Spotify track ID to include as a seed
    """
    sp = _build_client()

    seed_genres: list[str] = features.get("genres", [])
    seed_tracks: list[str] = []

    if seed_track_id:
        seed_tracks = [seed_track_id]
        # When we have a track seed reduce genre seeds so total ≤ 5
        seed_genres = seed_genres[:_MAX_GENRES_WHEN_SEEDED]
    else:
        seed_genres = seed_genres[:_MAX_SEEDS]

    # Build target feature kwargs
    target_kwargs: dict = {}
    for feat in ("energy", "valence", "danceability", "acousticness",
                 "instrumentalness", "tempo"):
        val = features.get(feat)
        if val is not None:
            target_kwargs[f"target_{feat}"] = val

    logger.info(
        "Requesting recommendations: seed_genres=%s seed_tracks=%s targets=%s",
        seed_genres, seed_tracks, target_kwargs,
    )

    results = sp.recommendations(
        seed_genres=seed_genres or None,
        seed_tracks=seed_tracks or None,
        limit=limit,
        **target_kwargs,
    )

    tracks = results.get("tracks", [])
    return [_format_track(t) for t in tracks]


def get_spotify_track_features(track_id: str) -> dict:
    """
    Fetch Spotify's own audio features for a track and reformat them
    into the same schema used by audio_analyzer.extract_features().
    Falls back gracefully if the endpoint is restricted.
    """
    sp = _build_client()
    try:
        af = sp.audio_features([track_id])
        if not af or af[0] is None:
            raise ValueError("No audio features returned")
        f = af[0]
        # Fetch genre seeds by looking at the track's primary artist
        track = sp.track(track_id)
        artist_id = track["artists"][0]["id"] if track.get("artists") else None
        genres: list[str] = []
        if artist_id:
            artist_info = sp.artist(artist_id)
            genres = artist_info.get("genres", [])[:5]
        if not genres:
            genres = ["pop"]

        return {
            "tempo": f.get("tempo", 120),
            "energy": f.get("energy", 0.5),
            "valence": f.get("valence", 0.5),
            "danceability": f.get("danceability", 0.5),
            "acousticness": f.get("acousticness", 0.5),
            "instrumentalness": f.get("instrumentalness", 0.0),
            "mode": f.get("mode", 1),
            "genres": genres,
            "seed_track_id": track_id,
        }
    except Exception as exc:
        logger.warning("Could not fetch audio features for %s: %s – using seed track only", track_id, exc)
        # Graceful fallback: recommend purely from the seed track
        return {
            "tempo": 120,
            "energy": 0.5,
            "valence": 0.5,
            "danceability": 0.5,
            "acousticness": 0.5,
            "instrumentalness": 0.0,
            "mode": 1,
            "genres": ["pop"],
            "seed_track_id": track_id,
        }


def get_track_info(track_id: str) -> dict:
    """Return formatted metadata for a single Spotify track."""
    sp = _build_client()
    track = sp.track(track_id)
    return _format_track(track)
