// NemoClaw Learn — interactive layer (vanilla JS, no framework)

(function () {
  'use strict';

  // ====== State ======
  const state = {
    cards: [],          // array of card elements
    activeIndex: 0,     // current focused card
    answeredCount: 0,
    totalCount: 0,
  };

  // ====== Web Speech API: pronounce a word ======
  function speak(text, lang = 'en-US') {
    if (!('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang;
    u.rate = 0.85;
    u.pitch = 1.0;
    window.speechSynthesis.speak(u);
  }

  // ====== AJAX submit "knew / didn't" ======
  async function submitAnswer(form, correct) {
    const vocabId = form.querySelector('input[name="vocab_id"]').value;
    const fd = new FormData();
    fd.append('vocab_id', vocabId);
    fd.append('correct', correct ? 'true' : 'false');
    try {
      const resp = await fetch('/api/answer', { method: 'POST', body: fd });
      if (!resp.ok && resp.status !== 303) throw new Error('Server ' + resp.status);
    } catch (e) {
      console.warn('submit failed, falling back to page reload', e);
      form.submit();
      return;
    }
    onCardAnswered(form.closest('.card'), correct);
  }

  function onCardAnswered(card, correct) {
    if (!card || card.dataset.answered === '1') return;
    card.dataset.answered = '1';
    card.classList.add(correct ? 'card-correct' : 'card-incorrect');
    state.answeredCount++;
    updateProgress();
    if (state.answeredCount >= state.totalCount) {
      triggerCelebration();
    }
    // 1) green/red border flash (700ms)
    // 2) fade animation (350ms) — opacity & scale via CSS transition
    // 3) display:none — removes from grid so the remaining cards reflow
    setTimeout(() => {
      card.classList.add('card-fading');
      setTimeout(() => {
        card.style.display = 'none';
        focusNextActiveCardNoScroll();
      }, 350);
    }, 700);
  }

  // ====== Active card focus + keyboard ======
  function setActive(index) {
    state.cards.forEach((c, i) => c.classList.toggle('active', i === index));
    state.activeIndex = index;
    if (state.cards[index]) {
      state.cards[index].scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }

  function focusNextActiveCard() {
    for (let i = 0; i < state.cards.length; i++) {
      if (state.cards[i].dataset.answered !== '1') {
        setActive(i);
        return;
      }
    }
    setActive(-1); // none left
  }

  // Same as focusNextActiveCard but skips the scrollIntoView side-effect.
  // Used after answering, so the page doesn't jump.
  function focusNextActiveCardNoScroll() {
    let nextIdx = -1;
    for (let i = 0; i < state.cards.length; i++) {
      if (state.cards[i].dataset.answered !== '1') { nextIdx = i; break; }
    }
    state.cards.forEach((c, i) => c.classList.toggle('active', i === nextIdx));
    state.activeIndex = nextIdx;
  }

  function toggleFlip(card) {
    if (!card) return;
    const toggle = card.querySelector('.flip-toggle');
    if (toggle) toggle.checked = !toggle.checked;
  }

  function handleKey(e) {
    if (e.target.matches('input, textarea, select')) return;
    const card = state.cards[state.activeIndex];
    if (!card) return;
    if (e.key === ' ' || e.code === 'Space') {
      e.preventDefault();
      toggleFlip(card);
    } else if (e.key === '1') {
      e.preventDefault();
      const form = card.querySelector('form.actions');
      if (form) submitAnswer(form, false);
    } else if (e.key === '2') {
      e.preventDefault();
      const form = card.querySelector('form.actions');
      if (form) submitAnswer(form, true);
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
      e.preventDefault();
      setActive(Math.min(state.activeIndex + 1, state.cards.length - 1));
    } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
      e.preventDefault();
      setActive(Math.max(state.activeIndex - 1, 0));
    }
  }

  // ====== Progress bar ======
  function updateProgress() {
    const bar = document.getElementById('progress-fill');
    const txt = document.getElementById('progress-text');
    if (!bar || !txt) return;
    const pct = state.totalCount ? (state.answeredCount / state.totalCount) * 100 : 0;
    bar.style.width = pct + '%';
    txt.textContent = `${state.answeredCount} / ${state.totalCount}`;
  }

  // ====== Celebration: confetti + finish banner ======
  function triggerCelebration() {
    spawnConfetti(60);
    const banner = document.getElementById('finish-banner');
    if (banner) banner.classList.add('show');
  }

  function spawnConfetti(n) {
    const colors = ['#fbbf24', '#f87171', '#34d399', '#60a5fa', '#a78bfa', '#fb7185'];
    const container = document.createElement('div');
    container.className = 'confetti-layer';
    document.body.appendChild(container);
    for (let i = 0; i < n; i++) {
      const piece = document.createElement('span');
      piece.className = 'confetti';
      piece.style.left = Math.random() * 100 + 'vw';
      piece.style.background = colors[i % colors.length];
      piece.style.animationDelay = (Math.random() * 0.5) + 's';
      piece.style.animationDuration = (1.6 + Math.random() * 1.6) + 's';
      container.appendChild(piece);
    }
    setTimeout(() => container.remove(), 4000);
  }

  // ====== Boot ======
  function init() {
    state.cards = Array.from(document.querySelectorAll('.card'));
    state.totalCount = state.cards.length;
    state.answeredCount = 0;
    updateProgress();

    // attach speaker buttons + translation toggle
    state.cards.forEach((card) => {
      // word TTS (on .word — capture text before button append)
      const wordEl = card.querySelector('.word');
      if (wordEl) {
        const wordText = wordEl.textContent.trim();
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'speak-btn';
        btn.title = 'Pronounce word';
        btn.setAttribute('aria-label', 'pronounce ' + wordText);
        btn.innerHTML = '🔊';
        btn.addEventListener('click', (e) => {
          e.stopPropagation();
          e.preventDefault();
          speak(wordText);
        });
        wordEl.appendChild(btn);
      }

      // sentence TTS (on .example-en — use data-sentence to avoid quote chars)
      const exampleEl = card.querySelector('.example-en');
      if (exampleEl) {
        const sentence = exampleEl.dataset.sentence
          || exampleEl.textContent.trim().replace(/^["'""]|["'""]$/g, '');
        const sbtn = document.createElement('button');
        sbtn.type = 'button';
        sbtn.className = 'speak-btn speak-btn-sentence';
        sbtn.title = 'Play sentence';
        sbtn.setAttribute('aria-label', 'play sentence');
        sbtn.innerHTML = '🔊';
        sbtn.addEventListener('click', (e) => {
          e.stopPropagation();
          e.preventDefault();
          speak(sentence);
        });
        exampleEl.appendChild(sbtn);
      }

      // translation toggle
      const toggle = card.querySelector('.translation-toggle');
      const panel  = card.querySelector('.translation-panel');
      if (toggle && panel) {
        toggle.addEventListener('click', (e) => {
          e.stopPropagation();
          e.preventDefault();
          const open = !panel.hasAttribute('hidden');
          if (open) {
            panel.setAttribute('hidden', '');
            toggle.classList.remove('open');
            toggle.textContent = '🇹🇼 Show translation';
            toggle.setAttribute('aria-expanded', 'false');
          } else {
            panel.removeAttribute('hidden');
            toggle.classList.add('open');
            toggle.textContent = '🇹🇼 Hide translation';
            toggle.setAttribute('aria-expanded', 'true');
          }
        });
      }

      // hook AJAX submit on the action form
      const form = card.querySelector('form.actions');
      if (form) {
        form.addEventListener('submit', (e) => {
          e.preventDefault();
          const submitter = e.submitter;
          const correct = submitter && submitter.value === 'true';
          submitAnswer(form, correct);
        });
      }
    });

    // mark first as active
    if (state.cards.length) setActive(0);

    document.addEventListener('keydown', handleKey);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
