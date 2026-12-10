/* ═══════════════════════════════════════════════════════════════
   CHAT.JS — Chat logic, message rendering, transcript chatbot
   ═══════════════════════════════════════════════════════════════ */

/**
 * Send a message to the active transcript's chatbot.
 */
async function sendMessage() {
  const input = document.getElementById('chatInput');
  if (!input) return;

  const message = input.value.trim();
  if (!message) return;

  if (!activeHistoryId) {
    showToast('Open a transcript from your history first.', 'error');
    return;
  }

  // Add user message
  appendMessage(message, 'user');
  input.value = '';
  input.style.height = 'auto';

  // Show typing indicator
  showTyping(true);

  try {
    const result = await sendChatMessage(activeHistoryId, message);
    showTyping(false);
    appendMessage(result.answer, 'ai');
  } catch (err) {
    showTyping(false);
    appendMessage(`Error: ${err.message}`, 'ai');
    showToast(`Chat error: ${err.message}`, 'error');
  }
}

/**
 * Render a restored conversation for the opened transcript.
 * @param {Array<{role: string, content: string}>} messages
 */
function renderMessages(messages) {
  const container = document.getElementById('messages');
  if (!container) return;

  container.innerHTML = '';

  if (!messages || !messages.length) {
    appendMessage(
      'This chatbot is ready. Ask anything about this transcript.',
      'ai',
      false
    );
    return;
  }

  messages.forEach((msg) => {
    appendMessage(msg.content, msg.role === 'user' ? 'user' : 'ai', false);
  });

  scrollToBottom();
}

/**
 * Clear the chat window and show the default greeting.
 */
function clearMessages() {
  const container = document.getElementById('messages');
  if (!container) return;
  container.innerHTML = '';
  appendMessage(
    'Upload a video or open a transcript from your history. The chatbot will answer from that transcript only.',
    'ai',
    false
  );
}

/**
 * Append a message bubble to the chat.
 */
function appendMessage(text, type, shouldScroll = true) {
  const container = document.getElementById('messages');
  if (!container) return;

  const msgEl = document.createElement('div');
  msgEl.className = `message ${type}`;

  const cleanText = text || '';

  // Simple markdown-like formatting for AI messages
  if (type === 'ai') {
    const formatted = escapeHtml(cleanText)
      .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
      .replace(/\n/g, '<br>');
    msgEl.innerHTML = `<p>${formatted}</p>`;
  } else {
    msgEl.innerHTML = `<p>${escapeHtml(cleanText)}</p>`;
  }

  container.appendChild(msgEl);
  if (shouldScroll) scrollToBottom();
}

/**
 * Show/hide typing indicator
 */
function showTyping(show) {
  const indicator = document.getElementById('typingIndicator');
  if (!indicator) return;
  indicator.style.display = show ? 'flex' : 'none';
  if (show) scrollToBottom();
}

/**
 * Scroll messages container to bottom
 */
function scrollToBottom() {
  const container = document.getElementById('messages');
  if (container) {
    requestAnimationFrame(() => {
      container.scrollTop = container.scrollHeight;
    });
  }
}

/**
 * Handle keyboard shortcuts in textarea
 */
function handleChatKey(event) {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    sendMessage();
  }
  // Also allow plain Enter (without shift) to send
  if (event.key === 'Enter' && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    sendMessage();
  }
}

/**
 * Copy summary text to clipboard
 */
async function copySummary() {
  const summaryEl = document.getElementById('summaryText');
  // innerText gives the rendered visible text (no HTML tags), textContent would include raw HTML
  const text = summaryEl ? summaryEl.innerText : '';
  if (!text || text.trim() === 'Generating summary…') {
    showToast('Summary not ready yet', 'error');
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    showToast('Summary copied to clipboard!', 'success');
  } catch {
    showToast('Could not copy — please select and copy manually', 'error');
  }
}

/**
 * Auto-resize textarea
 */
function initChatInput() {
  const input = document.getElementById('chatInput');
  if (!input) return;

  input.addEventListener('input', () => {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 160) + 'px';
  });
}

/**
 * Escape HTML to prevent XSS in user messages
 */
function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

// Initialize on page load
document.addEventListener('DOMContentLoaded', initChatInput);
