/* ═══════════════════════════════════════════════════════════════
   API.JS — All fetch calls to the Python FastAPI backend

   Every user-specific request carries the Clerk session token as a
   Bearer header. The backend verifies it and never trusts a user id
   sent by this page.
   ═══════════════════════════════════════════════════════════════ */

const API_BASE = window.location.origin;

class ApiError extends Error {
  constructor(message, status = 0, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

async function getSessionToken(skipCache = false) {
  if (typeof ClerkAuth === 'undefined') return null;
  return ClerkAuth.getToken(skipCache);
}

/**
 * Fetch with the Clerk session token attached.
 * A 401 is retried once with a freshly minted token before the user is
 * sent back to the sign-in gate.
 */
async function authFetch(path, options = {}) {
  const token = await getSessionToken();
  if (!token) {
    if (typeof ClerkAuth !== 'undefined') ClerkAuth.onUnauthorized();
    throw new ApiError('Please sign in to continue.', 401);
  }

  const headers = new Headers(options.headers || {});
  headers.set('Authorization', `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  } catch (err) {
    throw new ApiError('Cannot reach the server. Check your connection.', 0);
  }

  if (res.status === 401) {
    const fresh = await getSessionToken(true);
    if (fresh && fresh !== token) {
      headers.set('Authorization', `Bearer ${fresh}`);
      try {
        res = await fetch(`${API_BASE}${path}`, { ...options, headers });
      } catch {
        throw new ApiError('Cannot reach the server. Check your connection.', 0);
      }
    }
  }

  if (res.status === 401) {
    if (typeof ClerkAuth !== 'undefined') ClerkAuth.onUnauthorized();
    throw new ApiError('Your session expired. Please sign in again.', 401);
  }

  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }

  if (!res.ok) {
    const message = (data && (data.detail || data.error)) || `Request failed (${res.status})`;
    throw new ApiError(typeof message === 'string' ? message : 'Request failed.', res.status, data);
  }
  return data;
}

/* ── Profile ─────────────────────────────────────────────────── */
async function fetchMe() {
  return authFetch('/api/me');
}

/* ── Upload + processing ─────────────────────────────────────── */
/**
 * Upload a YouTube URL for processing.
 * @param {string} url
 * @param {string} language  "english" | "hinglish"
 */
async function uploadVideoUrl(url, language = 'english') {
  const data = await authFetch('/api/upload', {
    method: 'POST',
    body: JSON.stringify({ url, language }),
  });
  sessionStorage.setItem('session_id', data.session_id);
  return data;
}

/**
 * Upload a video/audio file for processing.
 * @param {File}   file
 * @param {string} language  "english" | "hinglish"
 */
async function uploadVideoFile(file, language = 'english') {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('language', language);

  const data = await authFetch('/api/upload-file', {
    method: 'POST',
    body: formData,
  });
  sessionStorage.setItem('session_id', data.session_id);
  return data;
}

/**
 * Poll pipeline status for the current upload session.
 */
async function pollStatus() {
  const sessionId = sessionStorage.getItem('session_id');
  if (!sessionId) throw new ApiError('No session ID found');
  return authFetch(`/api/status?session_id=${encodeURIComponent(sessionId)}`);
}

/* ── History ─────────────────────────────────────────────────── */
async function listHistory(limit = 20, offset = 0) {
  return authFetch(`/api/history?limit=${limit}&offset=${offset}`);
}

async function getHistoryRecord(historyId) {
  return authFetch(`/api/history/${encodeURIComponent(historyId)}`);
}

async function removeHistoryRecord(historyId) {
  return authFetch(`/api/history/${encodeURIComponent(historyId)}`, { method: 'DELETE' });
}

async function createHistoryFromTranscript(transcript, title = null, language = 'english') {
  return authFetch('/api/history', {
    method: 'POST',
    body: JSON.stringify({ transcript, title, language }),
  });
}

/**
 * Send a message to one transcript's chatbot. The backend persists
 * both the question and the answer.
 * @param {string} historyId
 * @param {string} message
 */
async function sendChatMessage(historyId, message) {
  const data = await authFetch(`/api/history/${encodeURIComponent(historyId)}/chat`, {
    method: 'POST',
    body: JSON.stringify({ message }),
  });
  if (!data || typeof data.answer !== 'string') {
    throw new ApiError('The chatbot returned an empty answer.');
  }
  return data;
}
