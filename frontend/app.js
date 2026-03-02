/**
 * SoundMatch – frontend logic
 *
 * Handles:
 *  - Tab switching (file / url)
 *  - Drag-and-drop + click-to-browse file selection
 *  - URL validation and submission
 *  - API calls to the FastAPI backend
 *  - Rendering feature bars + track list + 30-second preview player
 */

'use strict';

// ── Config ─────────────────────────────────────────────────────────────────
// Backend URL.  When the frontend is served by the same FastAPI server (default)
// use a relative path.  Override by setting window.BACKEND_URL before loading.
const API_BASE = (typeof window.BACKEND_URL !== 'undefined')
  ? window.BACKEND_URL
  : '';

// ── Element references ──────────────────────────────────────────────────────
const tabBtns       = document.querySelectorAll('.tab');
const panels        = document.querySelectorAll('.panel');
const dropZone      = document.getElementById('drop-zone');
const fileInput     = document.getElementById('file-input');
const fileDisplay   = document.getElementById('file-name-display');
const urlInput      = document.getElementById('url-input');
const dlInput       = document.getElementById('dl-input');
const dlStatus      = document.getElementById('dl-status');
const findBtn       = document.getElementById('find-btn');
const loadingEl     = document.getElementById('loading');
const loadingMsg    = document.getElementById('loading-msg');
const errorEl       = document.getElementById('error-box');
const resultsEl     = document.getElementById('results');
const sourceTrackEl = document.getElementById('source-track');
const sourceInner   = document.getElementById('source-track-inner');
const featuresCard  = document.getElementById('features-card');
const featureBars   = document.getElementById('feature-bars');
const recsCard      = document.getElementById('recs-card');
const trackList     = document.getElementById('track-list');
const recsCount     = document.getElementById('recs-count');

// ── State ───────────────────────────────────────────────────────────────────
let selectedFile  = null;
let activeTab     = 'file';
let currentAudio  = null;   // HTMLAudioElement for preview

// ── Tab switching ───────────────────────────────────────────────────────────
const BTN_LABELS = {
  file:     ['<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>', 'Find Similar Tracks'],
  url:      ['<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>', 'Find Similar Tracks'],
  download: ['<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>', 'Download MP3'],
};

tabBtns.forEach(btn => {
  btn.addEventListener('click', () => {
    const target = btn.dataset.tab;
    activeTab = target;
    tabBtns.forEach(b => {
      b.classList.toggle('active', b.dataset.tab === target);
      b.setAttribute('aria-selected', b.dataset.tab === target);
    });
    panels.forEach(p => {
      p.classList.toggle('active', p.id === `panel-${target}`);
    });
    const [icon, label] = BTN_LABELS[target] || BTN_LABELS.file;
    findBtn.innerHTML = `${icon} ${label}`;
    // Reset dl status when leaving download tab
    if (target !== 'download') {
      dlStatus.classList.add('hidden');
    }
    updateFindBtn();
  });
});

// ── File selection ──────────────────────────────────────────────────────────
function handleFileSelect(file) {
  if (!file) return;
  const allowed = ['.wav','.mp3','.flac','.ogg','.m4a','.aac','.wma'];
  const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase();
  if (!allowed.includes(ext)) {
    showError(`Unsupported file type: ${ext}. Please upload one of: ${allowed.join(', ')}`);
    return;
  }
  selectedFile = file;
  fileDisplay.textContent = `Selected: ${file.name} (${formatBytes(file.size)})`;
  fileDisplay.classList.remove('hidden');
  clearError();
  updateFindBtn();
}

// Click to open file picker
dropZone.addEventListener('click', e => {
  if (e.target !== fileInput) fileInput.click();
});
dropZone.addEventListener('keydown', e => {
  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); }
});
fileInput.addEventListener('change', e => handleFileSelect(e.target.files[0]));

// Drag and drop
dropZone.addEventListener('dragover', e => {
  e.preventDefault();
  dropZone.classList.add('dragover');
});
dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragover'));
dropZone.addEventListener('drop', e => {
  e.preventDefault();
  dropZone.classList.remove('dragover');
  handleFileSelect(e.dataTransfer.files[0]);
});

// ── URL input ───────────────────────────────────────────────────────────────
urlInput.addEventListener('input', () => { clearError(); updateFindBtn(); });
urlInput.addEventListener('keydown', e => {
  if (e.key === 'Enter') findBtn.click();
});

// ── Download input ──────────────────────────────────────────────────────────
dlInput.addEventListener('input', () => { clearError(); updateFindBtn(); });
dlInput.addEventListener('keydown', e => {
  if (e.key === 'Enter') findBtn.click();
});

function isValidUrl(str) {
  return str.startsWith('http://') || str.startsWith('https://');
}

// ── Enable / disable find button ────────────────────────────────────────────
function updateFindBtn() {
  if (activeTab === 'file') {
    findBtn.disabled = !selectedFile;
  } else if (activeTab === 'url') {
    findBtn.disabled = !isValidUrl(urlInput.value.trim());
  } else if (activeTab === 'download') {
    findBtn.disabled = dlInput.value.trim().length === 0;
  }
}

// ── Submit ──────────────────────────────────────────────────────────────────
findBtn.addEventListener('click', async () => {
  clearError();

  if (activeTab === 'file' && selectedFile) {
    hideResults();
    await analyzeFile(selectedFile);
  } else if (activeTab === 'url') {
    hideResults();
    await analyzeUrl(urlInput.value.trim());
  } else if (activeTab === 'download') {
    await downloadMp3(dlInput.value.trim());
  }
});

async function analyzeFile(file) {
  showLoading('Analysing your audio…');
  const form = new FormData();
  form.append('file', file);
  try {
    const res = await fetch(`${API_BASE}/api/analyze/file`, {
      method: 'POST',
      body: form,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Analysis failed');
    hideLoading();
    renderResults(data);
  } catch (err) {
    hideLoading();
    showError(err.message);
  }
}

async function analyzeUrl(url) {
  const isSpotify = url.includes('spotify.com');
  const isYoutube = url.includes('youtube.com') || url.includes('youtu.be');

  if (!isSpotify && !isYoutube) {
    showError('Please enter a Spotify track URL or a YouTube video URL.');
    return;
  }

  showLoading(isYoutube
    ? 'Downloading YouTube audio (this may take ~30 s)…'
    : 'Fetching Spotify audio features…');

  try {
    const res = await fetch(`${API_BASE}/api/analyze/url`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Analysis failed');
    hideLoading();
    renderResults(data);
  } catch (err) {
    hideLoading();
    showError(err.message);
  }
}

async function downloadMp3(input) {
  setDlStatus('loading', 'Searching and downloading… this can take up to a minute.');
  findBtn.disabled = true;

  try {
    const res = await fetch(`${API_BASE}/api/download`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ input }),
    });

    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || `Server error ${res.status}`);
    }

    // Derive filename from Content-Disposition or fallback
    const cd = res.headers.get('Content-Disposition') || '';
    let filename = 'download.mp3';
    const utf8Match = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const plainMatch = cd.match(/filename="?([^";]+)"?/i);
    if (utf8Match) {
      filename = decodeURIComponent(utf8Match[1]);
    } else if (plainMatch) {
      filename = plainMatch[1];
    }

    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);

    setDlStatus('success', `Downloaded: ${filename}`);
  } catch (err) {
    setDlStatus('error', err.message);
  } finally {
    updateFindBtn();
  }
}

function setDlStatus(type, msg) {
  dlStatus.className = `dl-status dl-status--${type}`;
  dlStatus.textContent = msg;
  dlStatus.classList.remove('hidden');
}

// ── Render ──────────────────────────────────────────────────────────────────
function renderResults(data) {
  const { features, recommendations, source_track } = data;

  // Source track
  if (source_track) {
    renderSourceTrack(source_track);
  } else {
    sourceTrackEl.classList.add('hidden');
  }

  // Feature bars
  if (features) {
    renderFeatureBars(features);
    featuresCard.classList.remove('hidden');
  } else {
    featuresCard.classList.add('hidden');
  }

  // Recommendations
  renderTrackList(recommendations);
  recsCount.textContent = `${recommendations.length} tracks`;

  resultsEl.classList.remove('hidden');
  resultsEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function renderSourceTrack(track) {
  sourceInner.innerHTML = `
    ${track.image_url
      ? `<img src="${esc(track.image_url)}" alt="${esc(track.name)} cover" />`
      : ''}
    <div class="source-track-meta">
      <div class="track-name">${esc(track.name)}</div>
      <div class="track-artist">${esc(track.artists.join(', '))}</div>
      <div class="track-album">${esc(track.album)}</div>
    </div>
  `;
  sourceTrackEl.classList.remove('hidden');
}

const FEATURE_LABELS = {
  energy:           'Energy',
  valence:          'Positivity',
  danceability:     'Danceability',
  acousticness:     'Acousticness',
  instrumentalness: 'Instrumental',
};

function renderFeatureBars(features) {
  featureBars.innerHTML = '';
  for (const [key, label] of Object.entries(FEATURE_LABELS)) {
    const val = features[key];
    if (val === undefined || val === null) continue;
    const pct = Math.round(val * 100);
    const row = document.createElement('div');
    row.className = 'feature-row';
    row.innerHTML = `
      <span class="feature-label">${label}</span>
      <div class="feature-track">
        <div class="feature-fill" style="width:0%" data-target="${pct}%"></div>
      </div>
      <span class="feature-value">${pct}%</span>
    `;
    featureBars.appendChild(row);
  }

  // Tempo as its own row (different scale)
  if (features.tempo) {
    const bpm = Math.round(features.tempo);
    const row = document.createElement('div');
    row.className = 'feature-row';
    row.innerHTML = `
      <span class="feature-label">Tempo</span>
      <div class="feature-track">
        <div class="feature-fill" style="width:0%"
             data-target="${Math.min(100, Math.round(bpm / 2))}%"></div>
      </div>
      <span class="feature-value">${bpm} BPM</span>
    `;
    featureBars.appendChild(row);
  }

  // Animate bars after paint
  requestAnimationFrame(() => {
    requestAnimationFrame(() => {
      featureBars.querySelectorAll('.feature-fill').forEach(el => {
        el.style.width = el.dataset.target;
      });
    });
  });
}

function renderTrackList(tracks) {
  trackList.innerHTML = '';
  tracks.forEach((track, i) => {
    const item = document.createElement('div');
    item.className = 'track-item';
    item.innerHTML = `
      <span class="track-num">${i + 1}</span>
      <div class="track-art">
        ${track.image_url
          ? `<img src="${esc(track.image_url)}" alt="${esc(track.name)} cover" loading="lazy" />`
          : '<div style="width:56px;height:56px;background:#2a2a2a;border-radius:6px"></div>'}
        ${track.preview_url
          ? `<button class="play-btn" aria-label="Preview ${esc(track.name)}" data-preview="${esc(track.preview_url)}">
               <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
                 <polygon points="5,3 19,12 5,21"/>
               </svg>
             </button>`
          : ''}
      </div>
      <div class="track-info">
        <div class="track-name" title="${esc(track.name)}">${esc(track.name)}</div>
        <div class="track-artist" title="${esc(track.artists.join(', '))}">${esc(track.artists.join(', '))}</div>
        <div class="track-album">${esc(track.album)}</div>
      </div>
      <div class="track-actions">
        ${track.external_url
          ? `<a class="open-spotify" href="${esc(track.external_url)}" target="_blank" rel="noopener">
               <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor">
                 <path d="M12 0C5.4 0 0 5.4 0 12s5.4 12 12 12 12-5.4 12-12S18.66 0 12 0zm5.521 17.34c-.24.359-.66.48-1.021.24-2.82-1.74-6.36-2.101-10.561-1.141-.418.122-.779-.179-.899-.539-.12-.421.18-.78.54-.9 4.56-1.021 8.52-.6 11.64 1.32.42.18.479.659.301 1.02zm1.44-3.3c-.301.42-.841.6-1.262.3-3.239-1.98-8.159-2.58-11.939-1.38-.479.12-1.02-.12-1.14-.6-.12-.48.12-1.021.6-1.141C9.6 9.9 15 10.561 18.72 12.84c.361.181.54.78.241 1.2zm.12-3.36C15.24 8.4 8.82 8.16 5.16 9.301c-.6.179-1.2-.181-1.38-.721-.18-.601.18-1.2.72-1.381 4.26-1.26 11.28-1.02 15.721 1.621.539.3.719 1.02.419 1.56-.299.421-1.02.599-1.559.3z"/>
               </svg>
               Open
             </a>`
          : ''}
        ${!track.preview_url ? '<span class="no-preview">No preview</span>' : ''}
      </div>
    `;

    // Preview play button
    const playBtn = item.querySelector('.play-btn');
    if (playBtn) {
      playBtn.addEventListener('click', e => {
        e.stopPropagation();
        togglePreview(playBtn.dataset.preview, playBtn);
      });
    }

    trackList.appendChild(item);
  });
}

// ── Audio preview ────────────────────────────────────────────────────────────
function togglePreview(url, btn) {
  if (currentAudio && !currentAudio.paused) {
    // Stop currently playing
    currentAudio.pause();
    currentAudio = null;
    // Reset all play buttons
    document.querySelectorAll('.play-btn').forEach(b => {
      b.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
        <polygon points="5,3 19,12 5,21"/>
      </svg>`;
    });
    // If clicking the same button, just stop
    if (btn.dataset.preview === url) return;
  }

  // Play new track
  currentAudio = new Audio(url);
  currentAudio.volume = 0.8;
  currentAudio.play().catch(() => {});
  btn.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
    <rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>
  </svg>`;
  currentAudio.addEventListener('ended', () => {
    btn.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
      <polygon points="5,3 19,12 5,21"/>
    </svg>`;
    currentAudio = null;
  });
}

// ── UI helpers ───────────────────────────────────────────────────────────────
function showLoading(msg = 'Loading…') {
  loadingMsg.textContent = msg;
  loadingEl.classList.remove('hidden');
  findBtn.disabled = true;
}

function hideLoading() {
  loadingEl.classList.add('hidden');
  updateFindBtn();
}

function showError(msg) {
  errorEl.textContent = `Error: ${msg}`;
  errorEl.classList.remove('hidden');
}

function clearError() {
  errorEl.textContent = '';
  errorEl.classList.add('hidden');
}

function hideResults() {
  resultsEl.classList.add('hidden');
  sourceTrackEl.classList.add('hidden');
  featuresCard.classList.add('hidden');
  if (currentAudio) { currentAudio.pause(); currentAudio = null; }
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1048576) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1048576).toFixed(1)} MB`;
}

// Simple HTML escaping to prevent XSS from API data
function esc(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
