/* ═══════════════════════════════════════════════════════════════
   HISTORY.JS — History panel, record loading, delete, transcript view
   ═══════════════════════════════════════════════════════════════ */

let activeHistoryId = null;
let historyItems = [];
let historyLoading = false;

/* ── Date helper ──────────────────────────────────────────────── */
function formatHistoryDate(iso) {
  if (!iso) return 'Unknown date';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Unknown date';
  return date.toLocaleString(undefined, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/* ── Panel open/close ─────────────────────────────────────────── */
function setHistoryPanelOpen(open) {
  const panel = document.getElementById('historyPanel');
  const backdrop = document.getElementById('historyBackdrop');
  if (!panel) return;

  panel.classList.toggle('open', open);
  panel.setAttribute('aria-hidden', open ? 'false' : 'true');
  if (backdrop) backdrop.classList.toggle('open', open);

  if (open) refreshHistoryList();
}

function toggleHistoryPanel() {
  const panel = document.getElementById('historyPanel');
  if (!panel) return;
  setHistoryPanelOpen(!panel.classList.contains('open'));
}

/* ── Load + render list ───────────────────────────────────────── */
async function refreshHistoryList() {
  const list = document.getElementById('historyList');
  if (!list || historyLoading) return;

  historyLoading = true;
  list.innerHTML = '<div class="history-loading">Loading your history…</div>';

  try {
    const data = await listHistory(50, 0);
    historyItems = (data && data.items) || [];
    renderHistoryList(historyItems, (data && data.total) || 0);
  } catch (err) {
    list.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'history-empty';
    box.textContent = `Could not load history: ${err.message}`;
    list.appendChild(box);
  } finally {
    historyLoading = false;
  }
}

function renderHistoryList(items, total) {
  const list = document.getElementById('historyList');
  if (!list) return;
  list.innerHTML = '';

  if (!items.length) {
    const empty = document.createElement('div');
    empty.className = 'history-empty';
    empty.innerHTML = '<span class="history-empty-icon">🎬</span>';

    const text = document.createElement('p');
    text.textContent = 'No transcripts yet. Upload a video and it will appear here.';
    empty.appendChild(text);

    const jump = document.createElement('button');
    jump.className = 'btn-try';
    jump.textContent = 'Upload a video';
    jump.addEventListener('click', () => {
      setHistoryPanelOpen(false);
      const target = document.getElementById('upload');
      if (target) target.scrollIntoView({ behavior: 'smooth' });
    });
    empty.appendChild(jump);

    list.appendChild(empty);
    return;
  }

  const count = document.createElement('div');
  count.className = 'history-count';
  count.textContent = `${total} ${total === 1 ? 'transcript' : 'transcripts'}`;
  list.appendChild(count);

  items.forEach((item) => {
    const row = document.createElement('div');
    row.className = 'history-item';
    if (item.history_id === activeHistoryId) row.classList.add('active');

    const openBtn = document.createElement('button');
    openBtn.type = 'button';
    openBtn.className = 'history-item-main';
    openBtn.addEventListener('click', () => openHistory(item.history_id));

    const title = document.createElement('span');
    title.className = 'history-item-title';
    title.textContent = item.title || 'Untitled transcript';

    const meta = document.createElement('span');
    meta.className = 'history-item-meta';
    const words = Number(item.word_count || 0).toLocaleString();
    const msgs = Number(item.message_count || 0);
    meta.textContent = `${formatHistoryDate(item.created_at)} · ${words} words · ${msgs} chat ${msgs === 1 ? 'message' : 'messages'}`;

    openBtn.append(title, meta);

    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'history-item-delete';
    del.title = 'Delete this transcript';
    del.setAttribute('aria-label', `Delete ${item.title || 'transcript'}`);
    del.textContent = '🗑';
    del.addEventListener('click', (event) => {
      event.stopPropagation();
      deleteHistoryRecord(item);
    });

    row.append(openBtn, del);
    list.appendChild(row);
  });
}

function markActiveHistoryRow() {
  const rows = document.querySelectorAll('.history-item');
  historyItems.forEach((item, index) => {
    const row = rows[index];
    if (!row) return;
    row.classList.toggle('active', item.history_id === activeHistoryId);
  });
}

/* ── Open one record ──────────────────────────────────────────── */
async function openHistory(historyId, options = {}) {
  if (!historyId) return;

  const section = document.getElementById('chat');
  const titleEl = document.getElementById('videoTitle');

  activeHistoryId = historyId;
  markActiveHistoryRow();

  if (section) section.classList.add('visible');
  if (titleEl) titleEl.textContent = 'Loading transcript…';

  try {
    const record = await getHistoryRecord(historyId);
    renderHistoryDetail(record);
    markActiveHistoryRow();

    if (options.closePanel !== false && window.innerWidth <= 900) {
      setHistoryPanelOpen(false);
    }
    if (section && options.scroll !== false) {
      section.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
    return record;
  } catch (err) {
    activeHistoryId = null;
    if (titleEl) titleEl.textContent = 'Could not open this transcript';
    showToast(`Could not open transcript: ${err.message}`, 'error');
    return null;
  }
}

function renderHistoryDetail(record) {
  if (!record) return;

  const insights = record.insights || {};
  populateSidebar({
    title: record.title,
    word_count: record.word_count,
    summary: record.summary,
    action_items: insights.action_items,
    key_decisions: insights.key_decisions,
    open_questions: insights.open_questions,
  });

  renderTranscript(record.transcript, record.word_count);
  renderMessages(record.messages || []);

  const chatTitle = document.getElementById('chatTitle');
  if (chatTitle) {
    chatTitle.textContent = record.title ? `Ask about: ${record.title}` : 'Ask VideoMind AI';
  }
}

function renderTranscript(transcript, wordCount) {
  const body = document.getElementById('transcriptBody');
  const badge = document.getElementById('transcriptWordCount');
  if (body) body.textContent = transcript || 'No transcript stored for this record.';
  if (badge) badge.textContent = `${Number(wordCount || 0).toLocaleString()} words`;
}

/* ── Delete ───────────────────────────────────────────────────── */
async function deleteHistoryRecord(item) {
  const title = item.title || 'Untitled transcript';
  const confirmed = window.confirm(
    `Delete "${title}"?\n\nThis removes the transcript, summary, insights and chat history. This cannot be undone.`
  );
  if (!confirmed) return;

  try {
    await removeHistoryRecord(item.history_id);
    if (activeHistoryId === item.history_id) clearResults();
    showToast('History record deleted.', 'success');
    await refreshHistoryList();
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, 'error');
  }
}

/* ── Clear the results area ───────────────────────────────────── */
function clearResults() {
  activeHistoryId = null;

  const section = document.getElementById('chat');
  if (section) section.classList.remove('visible');

  const titleEl = document.getElementById('videoTitle');
  const wordEl = document.getElementById('wordCount');
  const summaryEl = document.getElementById('summaryText');
  const actionEl = document.getElementById('actionItems');
  const decisionEl = document.getElementById('keyDecisions');
  const questionEl = document.getElementById('openQuestions');
  const chatTitle = document.getElementById('chatTitle');
  const transcriptBody = document.getElementById('transcriptBody');
  const transcriptBadge = document.getElementById('transcriptWordCount');

  if (titleEl) titleEl.textContent = 'Analyzing your video…';
  if (wordEl) wordEl.textContent = '-- words transcribed';
  if (summaryEl) summaryEl.textContent = 'Generating summary…';
  if (actionEl) actionEl.textContent = '—';
  if (decisionEl) decisionEl.textContent = '—';
  if (questionEl) questionEl.textContent = '—';
  if (chatTitle) chatTitle.textContent = 'Ask VideoMind AI';
  if (transcriptBody) transcriptBody.textContent = '';
  if (transcriptBadge) transcriptBadge.textContent = '';

  clearMessages();
}

/* ── Wiring ───────────────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', () => {
  const openBtn = document.getElementById('historyNavBtn');
  const mobileBtn = document.getElementById('historyBtnMobile');
  const closeBtn = document.getElementById('historyClose');
  const refreshBtn = document.getElementById('historyRefresh');
  const backdrop = document.getElementById('historyBackdrop');

  if (openBtn) openBtn.addEventListener('click', () => setHistoryPanelOpen(true));
  if (mobileBtn) mobileBtn.addEventListener('click', () => {
    const drawer = document.getElementById('mobileDrawer');
    const hamburger = document.getElementById('hamburger');
    if (drawer) drawer.classList.remove('open');
    if (hamburger) hamburger.classList.remove('open');
    setHistoryPanelOpen(true);
  });
  if (closeBtn) closeBtn.addEventListener('click', () => setHistoryPanelOpen(false));
  if (refreshBtn) refreshBtn.addEventListener('click', () => refreshHistoryList());
  if (backdrop) backdrop.addEventListener('click', () => setHistoryPanelOpen(false));

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') setHistoryPanelOpen(false);
  });

  // React to sign-in / sign-out.
  document.addEventListener('auth:change', (event) => {
    const user = event.detail && event.detail.user;
    if (user) {
      refreshHistoryList();
    } else {
      historyItems = [];
      setHistoryPanelOpen(false);
      clearResults();
      const list = document.getElementById('historyList');
      if (list) list.innerHTML = '';
    }
  });
});
