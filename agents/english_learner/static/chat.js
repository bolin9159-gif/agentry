// English Tutor — floating chat widget (vanilla JS, no framework)

(function () {
  'use strict';

  const toggle    = document.getElementById('chat-toggle');
  const panel     = document.getElementById('chat-panel');
  const closeBtn  = document.getElementById('chat-close');
  const clearBtn  = document.getElementById('chat-clear');
  const messages  = document.getElementById('chat-messages');
  const form      = document.getElementById('chat-form');
  const input     = document.getElementById('chat-input');

  if (!toggle || !panel) return;

  let sending = false;
  let historyLoaded = false;

  // ===== UI helpers =====
  function addMessage(role, text) {
    const div = document.createElement('div');
    div.className = 'chat-msg chat-msg-' + (role === 'user' ? 'user' : 'bot');
    div.textContent = text;
    messages.appendChild(div);
    messages.scrollTop = messages.scrollHeight;
    return div;
  }

  function addThinking() {
    const div = document.createElement('div');
    div.className = 'chat-msg chat-msg-bot chat-thinking';
    div.innerHTML = '<span class="dot"></span><span class="dot"></span><span class="dot"></span>';
    messages.appendChild(div);
    messages.scrollTop = messages.scrollHeight;
    return div;
  }

  // ===== History =====
  async function loadHistory() {
    if (historyLoaded) return;
    historyLoaded = true;
    try {
      const r = await fetch('/api/chat/history');
      if (!r.ok) return;
      const data = await r.json();
      messages.innerHTML = '';
      if (!data.messages || data.messages.length === 0) {
        addMessage('bot', '你好！我是 English Tutor 🎓\n打 /help 看我能做什麼，或直接問問題（例如「apple 是什麼意思」）。');
        return;
      }
      data.messages.forEach((m) => addMessage(m.role === 'user' ? 'user' : 'bot', m.content));
    } catch (e) {
      console.warn('history load failed', e);
    }
  }

  // ===== Open / close =====
  function openPanel() {
    panel.hidden = false;
    setTimeout(() => panel.classList.add('open'), 10);
    input.focus();
    loadHistory();
  }
  function closePanel() {
    panel.classList.remove('open');
    setTimeout(() => { panel.hidden = true; }, 250);
  }

  // ===== Send =====
  async function send(text) {
    if (sending) return;
    text = (text || '').trim();
    if (!text) return;

    if (text.toLowerCase() === '/reset') {
      await clearHistory(true);
      return;
    }

    sending = true;
    addMessage('user', text);
    input.value = '';

    const thinking = addThinking();

    try {
      const r = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text }),
      });
      thinking.remove();
      if (!r.ok) {
        const errBody = await r.text();
        addMessage('bot', `⚠️ ${r.status}: ${errBody.slice(0, 200)}`);
      } else {
        const data = await r.json();
        addMessage('bot', data.reply || '(empty)');
      }
    } catch (e) {
      thinking.remove();
      addMessage('bot', '⚠️ Network error: ' + e.message);
    }
    sending = false;
  }

  async function clearHistory(silent) {
    if (!silent && !confirm('清空對話記憶？')) return;
    try {
      await fetch('/api/chat/clear', { method: 'POST' });
      messages.innerHTML = '';
      addMessage('bot', '對話已清空。');
    } catch (e) {
      addMessage('bot', '⚠️ 清除失敗：' + e.message);
    }
  }

  // ===== Events =====
  toggle.addEventListener('click', () => panel.hidden ? openPanel() : closePanel());
  if (closeBtn) closeBtn.addEventListener('click', closePanel);
  if (clearBtn) clearBtn.addEventListener('click', () => clearHistory(false));
  form.addEventListener('submit', (e) => { e.preventDefault(); send(input.value); });

  // Esc closes
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && !panel.hidden) closePanel();
  });
})();
