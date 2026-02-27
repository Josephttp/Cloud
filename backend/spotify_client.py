"""
Spotify API client built on Spotipy.

Handles:
  - Client-Credentials auth (no user login needed for search/track info)
  - Resolving Spotify track URLs → track IDs
  - Fetching audio features for a known Spotify track
  - Finding similar tracks via Search API + related-artist graph
    (replaces the deprecated /recommendations endpoint)
  - Formatting track data for the API response
"""
import os
import re
import logging
from typing import Optional

import spotipy
from spotipy.oauth2 import SpotifyClientCredentials

logger = logging.getLogger(__name__)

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


def _build_genre_queries(features: dict) -> list[str]:
    """
    Build Spotify search query strings from audio feature genres.
    Falls back to energy/acousticness heuristics when no genres are available.
    """
    genres: list[str] = features.get("genres", [])
    if genres:
        return [f"genre:{g}" for g in genres[:4]]

    # Heuristic fallback when genre list is empty
    energy = features.get("energy", 0.5)
    acousticness = features.get("acousticness", 0.5)
    instrumentalness = features.get("instrumentalness", 0.0)
    tempo = features.get("tempo", 120)

    if instrumentalness > 0.7 and acousticness > 0.5:
        return ["genre:classical", "genre:instrumental"]
    if acousticness > 0.6:
        return ["genre:acoustic", "genre:folk"]
    if energy > 0.75 and tempo > 130:
        return ["genre:electronic", "genre:edm"]
    if energy > 0.7:
        return ["genre:rock", "genre:pop"]
    return ["genre:pop"]


def get_recommendations_from_features(
    features: dict,
    limit: int = 10,
    seed_track_id: Optional[str] = None,
) -> list[dict]:
    """
    Find similar tracks using Spotify's Search API and related-artist graph.

    Replaces the deprecated /recommendations endpoint (which returns 404 for
    new apps as of 2024). Three strategies are tried in order until `limit`
    tracks have been collected:

    1. **Related-artist graph** (only when seed_track_id is provided)
       - Fetch the seed track's artists, then call /artists/{id}/related-artists
       - Collect top tracks from related artists

    2. **Genre-based search**
       - Build ``genre:<name>`` queries from the extracted feature genres
       - Call /search for each query

    3. **Broad keyword fallback**
       - Join the top two genres as plain keywords and search again

    All strategies deduplicate results and skip the seed track itself.
    Final list is sorted by Spotify popularity descending and capped at `limit`.
    """
    sp = _build_client()

    seen_ids: set[str] = set()
    if seed_track_id:
        seen_ids.add(seed_track_id)

    results: list[dict] = []

    # -----------------------------------------------------------------------
    # Strategy 1: Related-artist graph
    # -----------------------------------------------------------------------
    if seed_track_id:
        try:
            seed_track = sp.track(seed_track_id)
            artist_ids = [a["id"] for a in seed_track.get("artists", [])[:2]]
            for artist_id in artist_ids:
                if len(results) >= limit * 2:
                    break
                try:
                    related = sp.artist_related_artists(artist_id)
                    for rel_artist in related.get("artists", [])[:5]:
                        if len(results) >= limit * 2:
                            break
                        try:
                            top = sp.artist_top_tracks(rel_artist["id"])
                            for t in top.get("tracks", []):
                                if t["id"] not in seen_ids:
                                    seen_ids.add(t["id"])
                                    results.append(_format_track(t))
                        except Exception as exc:
                            logger.debug(
                                "artist_top_tracks failed for %s: %s",
                                rel_artist["id"], exc,
                            )
                except Exception as exc:
                    logger.debug(
                        "artist_related_artists failed for %s: %s",
                        artist_id, exc,
                    )
        except Exception as exc:
            logger.warning("Related-artist strategy failed: %s", exc)

    # -----------------------------------------------------------------------
    # Strategy 2: Genre-based search
    # -----------------------------------------------------------------------
    genre_queries = _build_genre_queries(features)
    logger.info("Genre search queries: %s", genre_queries)

    for query in genre_queries:
        if len(results) >= limit * 2:
            break
        try:
            res = sp.search(q=query, type="track", limit=min(50, limit * 3))
            for track in res.get("tracks", {}).get("items", []):
                if track["id"] not in seen_ids:
                    seen_ids.add(track["id"])
                    results.append(_format_track(track))
        except Exception as exc:
            logger.warning("Search failed for query %r: %s", query, exc)

    # -----------------------------------------------------------------------
    # Strategy 3: Broad keyword fallback
    # -----------------------------------------------------------------------
    if len(results) < limit:
        genres = features.get("genres", [])
        fallback_query = " ".join(genres[:2]) if genres else "top hits"
        try:
            res = sp.search(q=fallback_query, type="track", limit=min(50, limit * 4))
            for track in res.get("tracks", {}).get("items", []):
                if track["id"] not in seen_ids:
                    seen_ids.add(track["id"])
                    results.append(_format_track(track))
        except Exception as exc:
            logger.warning("Fallback search failed for %r: %s", fallback_query, exc)

    # Sort by popularity (best available proxy for quality/relevance) and cap
    results.sort(key=lambda t: t.get("popularity", 0), reverse=True)
    logger.info(
        "Search-based recommendations: %d candidates → returning %d",
        len(results), min(len(results), limit),
    )
    return results[:limit]


def get_spotify_track_features(track_id: str) -> dict:
    """
    Fetch Spotify's own audio features for a track and reformat them into
    the same schema used by audio_analyzer.extract_features().

    NOTE: The /audio-features endpoint is deprecated for new Spotify apps
    (as of late 2024). This function attempts the call and falls back to
    default values so that the rest of the pipeline can still use the
    Search-based recommendation path.
    """
    sp = _build_client()

    # Fetch track metadata (always available)
    try:
        track = sp.track(track_id)
    except Exception as exc:
        logger.warning("Could not fetch track metadata for %s: %s", track_id, exc)
        track = {}

    # Attempt to get genre seeds from the primary artist
    genres: list[str] = []
    try:
        artist_id = (track.get("artists") or [{}])[0].get("id")
        if artist_id:
            artist_info = sp.artist(artist_id)
            genres = artist_info.get("genres", [])[:5]
    except Exception as exc:
        logger.debug("Could not fetch artist genres: %s", exc)
    if not genres:
        genres = ["pop"]

    # Attempt to fetch audio features (may return 404 for new apps)
    try:
        af = sp.audio_features([track_id])
        if not af or af[0] is None:
            raise ValueError("No audio features returned")
        f = af[0]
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
        logger.warning(
            "audio_features unavailable for %s (%s) – using genre seed only",
            track_id, exc,
        )
        # Graceful fallback: recommendations will use genre search + related
        # artists rather than target audio feature parameters
        return {
            "tempo": 120,
            "energy": 0.5,
            "valence": 0.5,
            "danceability": 0.5,
            "acousticness": 0.5,
            "instrumentalness": 0.0,
            "mode": 1,
            "genres": genres,
            "seed_track_id": track_id,
        }


def get_track_info(track_id: str) -> dict:
    """Return formatted metadata for a single Spotify track."""
    sp = _build_client()
    track = sp.track(track_id)
    return _format_track(track)
