"""
Audio feature extraction using librosa.
Maps raw audio characteristics to Spotify's feature space:
  energy, valence, danceability, acousticness, instrumentalness, tempo.
"""
import numpy as np
import librosa
import soundfile as sf
from pathlib import Path


# ---------------------------------------------------------------------------
# Key / mode helpers
# ---------------------------------------------------------------------------

_MAJOR = np.array([1, 0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 1], dtype=float)
_MINOR = np.array([1, 0, 1, 1, 0, 1, 0, 1, 1, 0, 0, 1], dtype=float)


def _estimate_mode(chroma_mean: np.ndarray) -> int:
    """Return 1 for major, 0 for minor using template correlation."""
    best_major = max(
        float(np.dot(np.roll(chroma_mean, i), _MAJOR))
        for i in range(12)
    )
    best_minor = max(
        float(np.dot(np.roll(chroma_mean, i), _MINOR))
        for i in range(12)
    )
    return 1 if best_major >= best_minor else 0


# ---------------------------------------------------------------------------
# Feature estimation helpers
# ---------------------------------------------------------------------------

def _to_unit(v: float, lo: float, hi: float) -> float:
    """Linearly clamp v from [lo, hi] → [0, 1]."""
    return float(np.clip((v - lo) / (hi - lo), 0.0, 1.0))


def _estimate_energy(y: np.ndarray) -> float:
    rms = librosa.feature.rms(y=y)[0]
    # Typical music RMS peaks around 0.15–0.25; heavy/loud peaks ~0.3
    return _to_unit(float(np.mean(rms)), 0.0, 0.25)


def _estimate_valence(mode: int, tempo: float, chroma_mean: np.ndarray,
                      spectral_centroid_mean: float, sr: int) -> float:
    """
    Approximate Spotify valence (musical positiveness).
    Major key, faster tempo, and brighter timbre all push valence up.
    """
    mode_score = 0.5 if mode == 1 else 0.1
    tempo_score = _to_unit(tempo, 60.0, 180.0)
    # brightness: spectral centroid normalised to 0–1 (Hz range 200–8000)
    brightness = _to_unit(spectral_centroid_mean, 200.0, 8000.0)
    return float(np.clip(0.45 * mode_score + 0.30 * tempo_score + 0.25 * brightness, 0.0, 1.0))


def _estimate_danceability(tempo: float, beat_frames: np.ndarray,
                            y: np.ndarray, sr: int) -> float:
    """
    Danceability from tempo regularity and beat strength.
    Peaks around 100-128 BPM, penalises very slow or very fast.
    """
    # Tempo score peaks at 120 BPM
    tempo_score = 1.0 - abs(tempo - 120.0) / 120.0
    tempo_score = float(np.clip(tempo_score, 0.0, 1.0))

    # Beat strength: standard deviation of inter-beat intervals (low = steady = more danceable)
    if len(beat_frames) > 1:
        ibi = np.diff(librosa.frames_to_time(beat_frames, sr=sr))
        ibi_cv = float(np.std(ibi) / (np.mean(ibi) + 1e-6))
        regularity = float(np.clip(1.0 - ibi_cv, 0.0, 1.0))
    else:
        regularity = 0.5

    return float(0.5 * tempo_score + 0.5 * regularity)


def _estimate_acousticness(spectral_centroid_mean: float,
                            zcr_mean: float, sr: int) -> float:
    """
    Acoustic sounds tend to have lower spectral centroid and lower ZCR
    than synthesised / electronic sounds.
    """
    # Low centroid → acoustic
    centroid_score = 1.0 - _to_unit(spectral_centroid_mean, 500.0, 6000.0)
    # Low ZCR → acoustic (electric guitars / synths have higher ZCR)
    zcr_score = 1.0 - _to_unit(zcr_mean, 0.02, 0.15)
    return float(np.clip(0.6 * centroid_score + 0.4 * zcr_score, 0.0, 1.0))


def _estimate_instrumentalness(mfcc_mean: np.ndarray) -> float:
    """
    Vocals concentrate energy in MFCC bands 1–4 and cause particular
    patterns in the cepstral coefficients.  This is a rough heuristic.
    """
    # Higher MFCC[1] relative to MFCC[2..4] often indicates vocal presence
    if len(mfcc_mean) < 5:
        return 0.5
    vocal_proxy = float(np.abs(mfcc_mean[1])) / (float(np.mean(np.abs(mfcc_mean[2:5]))) + 1e-6)
    # vocal_proxy > ~2.5 suggests vocals present
    instrumentalness = float(np.clip(1.0 - _to_unit(vocal_proxy, 1.5, 3.5), 0.0, 1.0))
    return instrumentalness


# ---------------------------------------------------------------------------
# Genre guesser (heuristic – seeds the Spotify recommendations call)
# ---------------------------------------------------------------------------

def _guess_genres(tempo: float, energy: float, valence: float,
                  danceability: float, acousticness: float,
                  instrumentalness: float) -> list[str]:
    """
    Produce up to 5 candidate Spotify seed genres based on audio features.
    All genre names are validated Spotify genre seeds.
    """
    genres: list[str] = []

    # Electronic / Dance
    if energy > 0.75 and danceability > 0.65 and acousticness < 0.3:
        if tempo > 140:
            genres.append("techno")
        elif 120 <= tempo <= 140:
            genres.append("house")
        else:
            genres.append("electronic")

    # EDM / Trance
    if tempo > 130 and energy > 0.8 and danceability > 0.7:
        genres.append("edm")

    # Hip-Hop / R&B
    if 70 <= tempo <= 105 and danceability > 0.6 and energy < 0.7:
        if valence < 0.45:
            genres.append("hip-hop")
        else:
            genres.append("r-n-b")

    # Rock / Metal
    if energy > 0.7 and danceability < 0.5 and acousticness < 0.3:
        if energy > 0.88:
            genres.append("metal")
        else:
            genres.append("rock")

    # Pop
    if 0.4 < energy < 0.8 and valence > 0.45 and danceability > 0.5:
        genres.append("pop")

    # Acoustic / Folk
    if acousticness > 0.6 and energy < 0.55:
        if valence > 0.5:
            genres.append("folk")
        else:
            genres.append("acoustic")

    # Ambient / Chill
    if energy < 0.35 and danceability < 0.45:
        genres.append("ambient")

    # Jazz
    if acousticness > 0.5 and instrumentalness > 0.4 and 60 <= tempo <= 140:
        genres.append("jazz")

    # Classical
    if instrumentalness > 0.8 and acousticness > 0.5 and energy < 0.5:
        genres.append("classical")

    # Soul
    if valence > 0.5 and energy < 0.6 and danceability > 0.4 and acousticness > 0.3:
        genres.append("soul")

    # Deduplicate while preserving order and limit to 5 (Spotify max)
    seen: set[str] = set()
    result: list[str] = []
    for g in genres:
        if g not in seen:
            seen.add(g)
            result.append(g)
        if len(result) == 5:
            break

    return result if result else ["pop"]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_features(audio_path: str | Path, duration: float = 60.0) -> dict:
    """
    Load an audio file and return a dict of Spotify-style audio features
    plus a list of candidate seed genres.

    Parameters
    ----------
    audio_path : path to the audio file (WAV, MP3, FLAC, OGG …)
    duration   : seconds of audio to analyse (default 60 s for speed)

    Returns
    -------
    {
        "tempo": float,
        "energy": float,           # 0–1
        "valence": float,           # 0–1
        "danceability": float,      # 0–1
        "acousticness": float,      # 0–1
        "instrumentalness": float,  # 0–1
        "genres": list[str],
    }
    """
    audio_path = Path(audio_path)
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    # Load audio (mono, resampled to 22050 Hz)
    y, sr = librosa.load(str(audio_path), sr=22050, mono=True, duration=duration)

    if len(y) == 0:
        raise ValueError("Could not decode audio – file may be empty or corrupted.")

    # --- Core feature extraction ---
    tempo_arr, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
    tempo = float(tempo_arr) if np.ndim(tempo_arr) == 0 else float(tempo_arr[0])

    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    chroma_mean = np.mean(chroma, axis=1)

    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
    mfcc_mean = np.mean(mfcc, axis=1)

    spectral_centroid = librosa.feature.spectral_centroid(y=y, sr=sr)
    spectral_centroid_mean = float(np.mean(spectral_centroid))

    zcr = librosa.feature.zero_crossing_rate(y)
    zcr_mean = float(np.mean(zcr))

    mode = _estimate_mode(chroma_mean)

    # --- Spotify-style feature mapping ---
    energy = _estimate_energy(y)
    valence = _estimate_valence(mode, tempo, chroma_mean, spectral_centroid_mean, sr)
    danceability = _estimate_danceability(tempo, beat_frames, y, sr)
    acousticness = _estimate_acousticness(spectral_centroid_mean, zcr_mean, sr)
    instrumentalness = _estimate_instrumentalness(mfcc_mean)

    genres = _guess_genres(tempo, energy, valence, danceability,
                           acousticness, instrumentalness)

    return {
        "tempo": round(tempo, 2),
        "energy": round(energy, 4),
        "valence": round(valence, 4),
        "danceability": round(danceability, 4),
        "acousticness": round(acousticness, 4),
        "instrumentalness": round(instrumentalness, 4),
        "mode": mode,
        "genres": genres,
    }
