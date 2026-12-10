/* ═══════════════════════════════════════════════════════════════
   UPLOAD.JS — URL submit, drag-drop, status polling, language selection
   ═══════════════════════════════════════════════════════════════ */

let pollingInterval = null;
let selectedLanguage = 'english';   // tracks English / Hinglish toggle

/* ── Language Toggle ──────────────────────────────────────────── */
function setLanguage(lang) {
  selectedLanguage = lang;
  document.querySelectorAll('.lang-btn').forEach(btn => btn.classList.remove('active'));
  const active = document.getElementById(`langBtn-${lang}`);
  if (active) active.classList.add('active');
}

/* ── URL Submit ───────────────────────────────────────────────── */
async function handleUrlSubmit() {
  const input = document.getElementById('videoUrl');
  const url   = (input.value || '').trim();

  if (!url) {
    showToast('Please enter a YouTube URL', 'error');
    return;
  }
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    showToast('Please enter a valid URL starting with http:// or https://', 'error');
    return;
  }

  const btn = document.querySelector('.url-input-row button');
  btn.disabled    = true;
  btn.textContent = 'Processing...';

  try {
    resetResultsUI();
    const data = await uploadVideoUrl(url, selectedLanguage);
    showProgressTrack();
    startPolling();
    showToast(`Video submitted (${selectedLanguage})! Processing will take a few minutes…`, 'success');
  } catch (err) {
    showToast(`Upload failed: ${err.message}`, 'error');
    btn.disabled    = false;
    btn.textContent = 'Analyze →';
  }
}

/* ── Drag-Drop zone setup ─────────────────────────────────────── */
function initDropZone() {
  const dropZone  = document.getElementById('dropZone');
  const fileInput = document.getElementById('fileInput');
  if (!dropZone) return;

  dropZone.addEventListener('click', () => fileInput.click());

  dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZone.classList.add('dragover');
  });
  dropZone.addEventListener('dragleave', () => dropZone.classList.remove('dragover'));
  dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZone.classList.remove('dragover');
    const files = e.dataTransfer.files;
    if (files.length > 0) handleFileUpload(files[0]);
  });

  fileInput.addEventListener('change', (e) => {
    if (e.target.files.length > 0) handleFileUpload(e.target.files[0]);
  });
}

/* ── File Upload ──────────────────────────────────────────────── */
async function handleFileUpload(file) {
  const allowed = ['video/mp4', 'video/quicktime', 'video/webm', 'audio/wav', 'audio/mpeg'];
  if (!allowed.includes(file.type) && !file.name.match(/\.(mp4|mov|webm|wav|mp3)$/i)) {
    showToast('Unsupported format. Use MP4, MOV, WebM, WAV, or MP3.', 'error');
    return;
  }
  if (file.size > 500 * 1024 * 1024) {
    showToast('File too large — max 500 MB.', 'error');
    return;
  }

  const btn = document.querySelector('.url-input-row button');
  if (btn) {
    btn.disabled    = true;
    btn.textContent = 'Processing...';
  }

  try {
    resetResultsUI();
    const data = await uploadVideoFile(file, selectedLanguage);
    showProgressTrack();
    startPolling();
    showToast(`"${file.name}" uploaded (${selectedLanguage})! Processing…`, 'success');
  } catch (err) {
    showToast(`Upload failed: ${err.message}`, 'error');
    if (btn) {
      btn.disabled    = false;
      btn.textContent = 'Analyze →';
    }
  }
}

/* ── Progress Track ───────────────────────────────────────────── */
function showProgressTrack() {
  const track = document.getElementById('progressTrack');
  if (track) {
    track.style.display = 'block';
    track.classList.add('fade-in');
  }
}

/* ── Polling ──────────────────────────────────────────────────── */
function startPolling() {
  if (pollingInterval) clearInterval(pollingInterval);
  updateStepUI('pending');

  pollingInterval = setInterval(async () => {
    try {
      const data = await pollStatus();
      updateStepUI(data.status);

      if (data.status === 'ready') {
        clearInterval(pollingInterval);
        pollingInterval = null;
        onPipelineReady(data);
      }

      if (data.status === 'error') {
        clearInterval(pollingInterval);
        pollingInterval = null;
        showToast(`Processing error: ${data.error || 'Unknown error'}`, 'error');
        const btn = document.querySelector('.url-input-row button');
        if (btn) { btn.disabled = false; btn.textContent = 'Analyze →'; }
      }
    } catch (err) {
      console.error('Polling error:', err);
    }
  }, 2500);
}

/* ── Step UI ──────────────────────────────────────────────────── */
function updateStepUI(status) {
  const activeId = {
    pending:      'step-upload',
    transcribing: 'step-transcribe',
    indexing:     'step-index',
    ready:        'step-ready',
  }[status] || 'step-upload';

  const order = ['step-upload', 'step-transcribe', 'step-index', 'step-ready'];
  const activeIdx = order.indexOf(activeId);

  order.forEach((id, i) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.remove('active', 'done');
    if (i < activeIdx) el.classList.add('done');
    else if (i === activeIdx) el.classList.add('active');
  });
}

/* ── Reset Results UI for new video ───────────────────────────── */
function resetResultsUI() {
  const titleEl    = document.getElementById('videoTitle');
  const wordEl     = document.getElementById('wordCount');
  const summaryEl  = document.getElementById('summaryText');
  const actionEl   = document.getElementById('actionItems');
  const decisionEl = document.getElementById('keyDecisions');
  const questionEl = document.getElementById('openQuestions');
  const messagesEl = document.getElementById('messages');

  activeHistoryId = null;

  if (titleEl)    titleEl.textContent  = 'Analyzing your video…';
  if (wordEl)     wordEl.textContent   = '-- words transcribed';
  if (summaryEl)  summaryEl.textContent = 'Generating summary…';
  if (actionEl)   actionEl.textContent   = '—';
  if (decisionEl) decisionEl.textContent = '—';
  if (questionEl) questionEl.textContent = '—';
  if (messagesEl) {
    messagesEl.innerHTML = `
      <div class="message ai">
        <p>Hi! I've finished analyzing your video. Ask me anything about it — the summary is above! 👆</p>
      </div>`;
  }
}

/* ── Pipeline Ready ───────────────────────────────────────────── */
async function onPipelineReady(statusData) {
  const btn = document.querySelector('.url-input-row button');
  if (btn) {
    btn.disabled    = false;
    btn.textContent = 'Analyze →';
  }

  const historyId = statusData && statusData.history_id;
  await refreshHistoryList();

  if (!historyId) {
    showToast('The video finished, but it was not saved to your history.', 'error');
    return;
  }

  const record = await openHistory(historyId);
  if (record) {
    showToast('Video ready! It is saved in your history.', 'success');
  }
}

/* ── Sidebar population ───────────────────────────────────────── */
function populateSidebar(data) {
  if (!data) {
    console.warn('populateSidebar was called with no data.');
    return;
  }
  const titleEl     = document.getElementById('videoTitle');
  const wordEl      = document.getElementById('wordCount');
  const summaryEl   = document.getElementById('summaryText');
  const actionEl    = document.getElementById('actionItems');
  const decisionEl  = document.getElementById('keyDecisions');
  const questionEl  = document.getElementById('openQuestions');

  if (titleEl)    titleEl.textContent    = data.title          || 'Untitled Video';
  if (wordEl)     wordEl.textContent     = `${(data.word_count || 0).toLocaleString()} words transcribed`;
  if (summaryEl)  summaryEl.innerHTML    = renderMarkdown(data.summary        || 'No summary available.');
  if (actionEl)   actionEl.innerHTML     = renderMarkdown(data.action_items   || 'No action items found.');
  if (decisionEl) decisionEl.innerHTML   = renderMarkdown(data.key_decisions  || 'No key decisions found.');
  if (questionEl) questionEl.innerHTML   = renderMarkdown(data.open_questions || 'No open questions found.');
}

/**
 * Lightweight markdown → HTML renderer.
 * Handles: # headings, **bold**, *italic*, `code`,
 *          - bullet lists, 1. numbered lists, --- rules, blank-line paragraphs.
 */
function renderMarkdown(text) {
  if (!text) return '';

  // Safety: escape HTML entities first so we don't inject raw HTML from the LLM
  const escape = (s) => s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  const lines = text.split('\n');
  const out   = [];
  let inUl = false, inOl = false;

  const closeList = () => {
    if (inUl) { out.push('</ul>'); inUl = false; }
    if (inOl) { out.push('</ol>'); inOl = false; }
  };

  // Inline formatting applied after escaping
  const inline = (s) => s
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\*(.+?)\*/g, '<em>$1</em>')
    .replace(/__(.+?)__/g, '<strong>$1</strong>')
    .replace(/_(.+?)_/g,   '<em>$1</em>');

  for (let raw of lines) {
    const line = raw.trimEnd();

    // Horizontal rule
    if (/^---+$/.test(line.trim()) || /^===+$/.test(line.trim())) {
      closeList();
      out.push('<hr class="md-hr">');
      continue;
    }

    // Headings
    const h3 = line.match(/^### (.+)/);
    const h2 = line.match(/^## (.+)/);
    const h1 = line.match(/^# (.+)/);
    if (h1) { closeList(); out.push(`<h3 class="md-h1">${inline(escape(h1[1]))}</h3>`); continue; }
    if (h2) { closeList(); out.push(`<h4 class="md-h2">${inline(escape(h2[1]))}</h4>`); continue; }
    if (h3) { closeList(); out.push(`<h5 class="md-h3">${inline(escape(h3[1]))}</h5>`); continue; }

    // Unordered list
    const ul = line.match(/^\s*[\-\*\+] (.+)/);
    if (ul) {
      if (inOl) { out.push('</ol>'); inOl = false; }
      if (!inUl) { out.push('<ul class="md-ul">'); inUl = true; }
      out.push(`<li>${inline(escape(ul[1]))}</li>`);
      continue;
    }

    // Ordered list
    const ol = line.match(/^\s*\d+[.)] (.+)/);
    if (ol) {
      if (inUl) { out.push('</ul>'); inUl = false; }
      if (!inOl) { out.push('<ol class="md-ol">'); inOl = true; }
      out.push(`<li>${inline(escape(ol[1]))}</li>`);
      continue;
    }

    // Blank line — close lists, add spacer
    if (line.trim() === '') {
      closeList();
      out.push('<div class="md-gap"></div>');
      continue;
    }

    // Normal paragraph line
    closeList();
    out.push(`<p class="md-p">${inline(escape(line))}</p>`);
  }

  closeList();
  return out.join('');
}

// Init
document.addEventListener('DOMContentLoaded', initDropZone);
