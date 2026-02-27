#!/usr/bin/env bash
# ─── SoundMatch – start script ──────────────────────────────────────────────
set -euo pipefail

BACKEND_DIR="$(cd "$(dirname "$0")/backend" && pwd)"
ENV_FILE="$(dirname "$0")/.env"

# ── Require .env ────────────────────────────────────────────────────────────
if [ ! -f "$ENV_FILE" ]; then
  echo "ERROR: .env file not found."
  echo "  Copy .env.example → .env and fill in your Spotify credentials."
  exit 1
fi

# ── Check Python ────────────────────────────────────────────────────────────
if ! command -v python3 &>/dev/null; then
  echo "ERROR: python3 not found. Please install Python 3.10+."
  exit 1
fi

# ── Check / create virtual environment ──────────────────────────────────────
VENV_DIR="$(dirname "$0")/.venv"
if [ ! -d "$VENV_DIR" ]; then
  echo "→ Creating virtual environment…"
  python3 -m venv "$VENV_DIR"
fi

source "$VENV_DIR/bin/activate"

# ── Install / upgrade dependencies ──────────────────────────────────────────
echo "→ Installing dependencies (this may take a minute on first run)…"
pip install --quiet --upgrade pip
pip install --quiet -r "$BACKEND_DIR/requirements.txt"

# ── Check yt-dlp is available ────────────────────────────────────────────────
if ! command -v yt-dlp &>/dev/null; then
  echo "→ Installing yt-dlp (system-level via pip)…"
  pip install --quiet yt-dlp
fi

# ── Start ────────────────────────────────────────────────────────────────────
echo ""
echo "  SoundMatch is starting at http://localhost:8000"
echo "  Press Ctrl+C to stop."
echo ""

cd "$BACKEND_DIR"
exec python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
