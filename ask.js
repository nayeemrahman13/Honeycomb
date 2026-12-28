/* Ask Honeycomb: one question, one visual. Loaded by reader.html; active only on /ask. */
(() => {
  'use strict';
  if (!/^\/ask\/?$/.test(location.pathname)) return;

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const REDUCED = Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const LOCAL_ONLY = new URLSearchParams(location.search).has('local');

  const SUGGESTIONS = [
    [
      'How can a heat pump pull heat out of freezing air?',
      'What does the reversing valve do?',
      'Why does an induction stove heat the pan instead of the glass?',
    ],
    [
      'How does hibernation save so much energy?',
      'What happens during deep torpor?',
    ],
    [
      'How does masked self-attention work?',
      'What is the KV cache?',
      "What is Simpson's paradox?",
    ],
  ];

  const state = {
    seq: 0,
    active: null,      // { id, object, card, question }
    history: [],       // [{ id, object, question }], newest first, max 8
    busy: false,
    listening: false,
    explicitPid: null,
    turnSeq: 0,
    articleKey: '',
    selection: '',
  };

  document.documentElement.classList.add('ask-mode');
  const sub = $('.wordmark-sub');
  if (sub) sub.textContent = 'Ask Honeycomb';

  /* ---------------- Dock ---------------- */
  const dock = document.createElement('div');
  dock.className = 'ask-dock';
  dock.setAttribute('role', 'region');
  dock.setAttribute('aria-label', 'Ask Honeycomb');
  dock.innerHTML = `
    <div class="ask-row">
      <button type="button" class="ask-mic" id="askMic" aria-label="Hold or tap to speak your question" title="Speak your question">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <rect x="9" y="2" width="6" height="12" rx="3"/>
          <path d="M5 10a7 7 0 0 0 14 0"/>
          <line x1="12" y1="19" x2="12" y2="22"/>
        </svg>
      </button>
      <input type="text" class="ask-input" id="askInput" placeholder="What are you confused about?" autocomplete="off" aria-label="Ask about this passage">
      <button type="button" class="ask-send" id="askSend">Ask</button>
    </div>
    <div class="ask-sub">
      <span class="ask-status" id="askStatus" role="status" aria-live="polite">Ask what confuses you about this passage.</span>
      <span id="askTrail" style="display:contents"></span>
      <button type="button" class="ask-reset" id="askReset" aria-label="Reset conversation">Reset</button>
    </div>`;
  document.body.appendChild(dock);
  const mic = $('#askMic');
  const input = $('#askInput');
  const send = $('#askSend');
  const statusEl = $('#askStatus');
  const trailEl = $('#askTrail');
  const resetBtn = $('#askReset');

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function cssEsc(s) { return window.CSS && CSS.escape ? CSS.escape(String(s)) : String(s).replace(/"/g, '\\"'); }
  function setStatus(text) { statusEl.textContent = text || ''; }
  function setThinking(on) {
    state.busy = on;
    send.disabled = on;
    if (on) setStatus('Thinking…');
  }

  function articleIndex() {
    const tab = $$('.tab[data-article]').find(t => t.getAttribute('aria-selected') === 'true');
    return tab ? Number(tab.dataset.article) : 0;
  }
  function suggestions() {
    const idx = articleIndex();
    return (SUGGESTIONS[idx] || SUGGESTIONS[0]).slice(0, 2);
  }

  function paragraphs() {
    return $$('#prose .para').map(el => {
      const tableEl = el.querySelector('table.data-table');
      const table = tableEl && window.HoneycombTables ? window.HoneycombTables.extractHtmlTable(tableEl) : null;
      return {
        id: el.dataset.pid,
        text: table
          ? window.HoneycombTables.tableToMarkdown(table)
          : (((el.querySelector('p') || el).textContent || '').trim()),
        table,
        el,
      };
    });
  }
  function activeParagraphId() {
    if (state.explicitPid && $(`.para[data-pid="${cssEsc(state.explicitPid)}"]`)) return state.explicitPid;
    const cur = $('#prose .para.is-active');
    return cur ? cur.dataset.pid : (paragraphs()[0] ? paragraphs()[0].id : 'p-0');
  }

  /* ---------------- Source marking ---------------- */
  function clearSourceMarks() {
    $$('.ask-quote').forEach(m => {
      const p = m.parentNode;
      if (!p) return;
      p.replaceChild(document.createTextNode(m.textContent), m);
      p.normalize();
    });
    $$('.para.ask-anchor-para').forEach(el => el.classList.remove('ask-anchor-para'));
  }

  function markSource(anchor) {
    clearSourceMarks();
    if (!anchor || !anchor.paragraph_id) return null;
    const paraEl = $(`.para[data-pid="${cssEsc(anchor.paragraph_id)}"]`);
    if (!paraEl) return null;
    const p = paraEl.querySelector('p') || paraEl;
    const quote = String(anchor.quote || '').trim();
    const idx = quote ? p.textContent.indexOf(quote) : -1;
    if (idx < 0) {
      paraEl.classList.add('ask-anchor-para');
      return paraEl;
    }
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    let acc = 0, startNode = null, startOff = 0, endNode = null, endOff = 0, node;
    while ((node = walker.nextNode())) {
      const len = node.nodeValue.length;
      if (!startNode && idx < acc + len) { startNode = node; startOff = idx - acc; }
      if (startNode && idx + quote.length <= acc + len) { endNode = node; endOff = idx + quote.length - acc; break; }
      acc += len;
    }
    if (startNode && endNode) {
      const range = document.createRange();
      range.setStart(startNode, startOff);
      range.setEnd(endNode, endOff);
      const mark = document.createElement('mark');
      mark.className = 'ask-quote';
      try { range.surroundContents(mark); } catch (_e) { paraEl.classList.add('ask-anchor-para'); }
    } else {
      paraEl.classList.add('ask-anchor-para');
    }
    return paraEl;
  }

  /* ---------------- SVG sanitize ---------------- */
  function sanitizeSvg(svgStr) {
    if (typeof svgStr !== 'string' || !svgStr.trim()) return '';
    try {
      const doc = new DOMParser().parseFromString(svgStr, 'image/svg+xml');
      const root = doc.documentElement;
      if (!root || root.nodeName.toLowerCase() !== 'svg' || doc.querySelector('parsererror')) return '';
      root.querySelectorAll('script,foreignObject,iframe,object,embed').forEach(n => n.remove());
      // Validate the ROOT element's attributes too, not just descendants —
      // an onload on the <svg> root itself must never survive.
      [root, ...root.querySelectorAll('*')].forEach(el => {
        Array.from(el.attributes).forEach(a => { if (/^on/i.test(a.name) || /^\s*javascript:/i.test(a.value || '')) el.removeAttribute(a.name); });
      });
      return new XMLSerializer().serializeToString(root);
    } catch (_e) {
      return '';
    }
  }

  /* ---------------- Placement ---------------- */
  function placeCard(card, pid) {
    const grid = $('#readerGrid');
    const marginTrack = $('#marginTrack');
    const paraEl = $(`.para[data-pid="${cssEsc(pid)}"]`);
    $$('.para-inline-cards.has-ask-card').forEach(c => { c.classList.remove('has-ask-card'); c.innerHTML = ''; });
    if (marginTrack) marginTrack.innerHTML = '';
    const wide = window.innerWidth > 1040 && marginTrack && marginTrack.offsetWidth >= 260;
    if (grid) grid.classList.toggle('no-margin', !wide);
    if (!wide) {
      const inline = paraEl ? paraEl.querySelector('.para-inline-cards') : null;
      if (inline) { inline.appendChild(card); inline.classList.add('has-ask-card'); }
      else if (paraEl && paraEl.parentNode) paraEl.parentNode.insertBefore(card, paraEl.nextSibling);
      else document.body.appendChild(card);
      card.style.top = '';
      return;
    }
    marginTrack.appendChild(card);
    const mtTop = marginTrack.getBoundingClientRect().top;
    const pTop = paraEl ? paraEl.getBoundingClientRect().top : mtTop;
    const top = Math.max(0, Math.round(pTop - mtTop));
    card.style.top = top + 'px';
    marginTrack.style.minHeight = (top + card.offsetHeight + 24) + 'px';
  }

  /* ---------------- Card rendering ---------------- */
  function buildCard(obj) {
    const card = document.createElement('article');
    card.className = 'mcard ask-card';
    card.setAttribute('aria-label', obj.term || 'Explanation');
    const kindLabel = obj.type === 'diagram'
      ? `${obj.kind} · ${String(obj.theme || '').toUpperCase()}`
      : 'QUICK NOTE';
    const head = document.createElement('div');
    head.className = 'mcard-head';
    head.innerHTML = `<div class="mcard-leader"></div><div class="mcard-headtext"><div class="mcard-kicker">Ask · ${esc(kindLabel)}</div><div class="mcard-title">${esc(obj.term || '')}</div></div>`;
    const dismiss = document.createElement('button');
    dismiss.type = 'button';
    dismiss.className = 'icon-btn';
    dismiss.setAttribute('aria-label', 'Dismiss explanation');
    dismiss.textContent = '×';
    dismiss.addEventListener('click', () => { retireActive(); renderTrail(); setStatus('Ask anything else.'); });
    head.appendChild(dismiss);
    card.appendChild(head);

    if (obj.type === 'diagram') {
      const stage = document.createElement('div');
      stage.className = 'svg-stage';
      stage.dataset.theme = obj.theme || 'general';
      stage.dataset.mode = '0';
      stage.dataset.sim = 'off';
      stage.innerHTML = sanitizeSvg(obj.svg_inline || '');
      if (obj.hero_step != null) {
        const hero = stage.querySelector(`[data-step="${Number(obj.hero_step)}"]`);
        if (hero) hero.classList.add('is-hero');
      }
      card.appendChild(stage);

      const answer = document.createElement('p');
      answer.className = 'ask-answer';
      answer.textContent = obj.answer || obj.subtitle || '';
      card.appendChild(answer);

      const detail = document.createElement('p');
      detail.className = 'ask-step-detail';
      detail.setAttribute('aria-live', 'polite');
      card.appendChild(detail);

      const steps = document.createElement('div');
      steps.className = 'ask-steps';
      (obj.items || []).forEach((it, i) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'ask-step-btn';
        b.dataset.step = String(i);
        b.textContent = `${i + 1} ${it.label}`;
        b.addEventListener('click', () => setStep(i));
        steps.appendChild(b);
      });
      if (steps.children.length) card.appendChild(steps);

      const modes = document.createElement('div');
      modes.className = 'ask-modes';
      (obj.modes || []).forEach((m, i) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'ask-mode-btn';
        b.dataset.mode = String(i);
        b.textContent = m.name || `Mode ${i + 1}`;
        b.addEventListener('click', () => setMode(i));
        modes.appendChild(b);
      });
      if (modes.children.length) card.appendChild(modes);

      const foot = document.createElement('div');
      foot.className = 'ask-card-foot';
      const play = document.createElement('button');
      play.type = 'button';
      play.className = 'ask-play-btn';
      play.textContent = '▶ Play';
      play.addEventListener('click', () => toggleSim());
      foot.appendChild(play);
      card.appendChild(foot);
      card._parts = { stage, detail, steps, modes, play };
    } else {
      const answer = document.createElement('p');
      answer.className = 'ask-answer';
      answer.textContent = obj.answer || '';
      card.appendChild(answer);
      const chip = document.createElement('span');
      chip.className = 'ask-anchor-chip';
      const n = Number(String((obj.anchor || {}).paragraph_id || 'p-0').replace('p-', '')) + 1;
      chip.textContent = `Anchored to paragraph ${n}`;
      card.appendChild(chip);
    }
    return card;
  }

  function updatePlayLabel() {
    if (!state.active || !state.active.card || !state.active.card._parts) return;
    const { stage, play } = state.active.card._parts;
    play.textContent = stage.dataset.sim === 'on' ? '❚❚ Pause' : '▶ Play';
  }

  function revealDiagram(card) {
    if (!card || !card._parts) return;
    const { stage } = card._parts;
    if (REDUCED) {
      stage.classList.add('is-settled');
      return;
    }
    const root = stage.querySelector('svg > g') || stage.querySelector('svg g');
    if (root) {
      let i = 0, p = 0;
      for (const el of root.children) {
        const isPin = Boolean(el.matches && el.matches('[data-step]'));
        if (el.style && el.style.setProperty) el.style.setProperty('--i', String(Math.min(isPin ? p++ : i++, 12)));
        if (isPin) el.querySelectorAll('line,path').forEach(n => { try { n.setAttribute('pathLength', '1'); } catch (_e) {} });
      }
    }
    stage.classList.remove('is-settled');
    void stage.offsetWidth;
    stage.classList.add('is-reveal');
    clearTimeout(stage._revealT);
    stage._revealT = setTimeout(() => {
      stage.classList.remove('is-reveal');
      stage.classList.add('is-settled');
      if (!REDUCED && stage.isConnected) {
        stage.dataset.sim = 'on';
        updatePlayLabel();
      }
    }, 900);
  }

  /* ---------------- Step / mode / sim ---------------- */
  function setStep(i) {
    if (!state.active || !state.active.card || !state.active.card._parts) return;
    const { stage, detail, steps } = state.active.card._parts;
    const items = state.active.object.items || [];
    if (!items.length) return;
    const idx = Math.max(0, Math.min(items.length - 1, Number(i)));
    const cur = stage.getAttribute('data-active-step');
    if (cur === String(idx)) stage.removeAttribute('data-active-step');
    else stage.setAttribute('data-active-step', String(idx));
    const active = stage.getAttribute('data-active-step');
    Array.from(steps.children).forEach(b => b.classList.toggle('is-on', b.dataset.step === active));
    if (active != null) {
      const it = items[Number(active)];
      detail.textContent = it ? `${it.label}: ${it.body}` : '';
    } else {
      detail.textContent = '';
    }
  }

  function setMode(i) {
    if (!state.active || !state.active.card || !state.active.card._parts) return;
    const { stage, detail, modes } = state.active.card._parts;
    const list = state.active.object.modes || [];
    if (!list.length) return;
    const idx = Math.max(0, Math.min(list.length - 1, Number(i)));
    stage.dataset.mode = String(idx);
    stage.dataset.sim = 'on';
    updatePlayLabel();
    Array.from(modes.children).forEach(b => b.classList.toggle('is-on', b.dataset.mode === String(idx)));
    const m = list[idx];
    if (m) detail.textContent = `${m.name}: ${m.summary || ''}`;
  }

  function toggleSim() {
    if (!state.active || !state.active.card || !state.active.card._parts) return;
    const { stage } = state.active.card._parts;
    stage.dataset.sim = stage.dataset.sim === 'on' ? 'off' : 'on';
    updatePlayLabel();
  }

  /* ---------------- Trail ---------------- */
  function renderTrail() {
    trailEl.innerHTML = '';
    if (!state.active && !state.history.length) {
      suggestions().forEach(q => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'ask-chip is-suggestion';
        b.textContent = q;
        b.addEventListener('click', () => submitAsk(q, 'suggestion'));
        trailEl.appendChild(b);
      });
      return;
    }
    state.history.slice(0, 3).forEach(turn => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'ask-chip is-prev';
      b.title = `Bring back: ${turn.object.term}`;
      b.innerHTML = `↺ <b>${esc(turn.object.term || 'Explanation')}</b>`;
      b.addEventListener('click', () => revisit(turn.id));
      trailEl.appendChild(b);
    });
  }

  /* ---------------- Show / retire ---------------- */
  function retireActive() {
    const cur = state.active;
    if (!cur) return;
    state.active = null;
    if (cur.card) {
      if (cur.card._parts && cur.card._parts.stage && cur.card._parts.stage._revealT) {
        clearTimeout(cur.card._parts.stage._revealT);
      }
      cur.card.classList.remove('is-mounted');
      cur.card.classList.add('is-retiring');
      setTimeout(() => cur.card.remove(), REDUCED ? 0 : 160);
    }
    if (cur.object && cur.object.type === 'ink') {
      const gloss = $('.ask-gloss');
      if (gloss) gloss.remove();
    }
    clearSourceMarks();
    $$('.para-inline-cards.has-ask-card').forEach(c => { c.classList.remove('has-ask-card'); c.innerHTML = ''; });
    if (cur.object) {
      state.history.unshift({ id: cur.id, object: cur.object, question: cur.question });
      if (state.history.length > 8) state.history.length = 8;
    }
  }

  function mountObject(obj, question) {
    state.turnSeq += 1;
    const id = 'turn-' + state.turnSeq;
    const pid = (obj.anchor && obj.anchor.paragraph_id) || activeParagraphId();
    const paraEl = markSource(obj.anchor);
    let card = null;
    if (obj.type === 'diagram' || obj.type === 'quick') {
      card = buildCard(obj);
      placeCard(card, pid);
      requestAnimationFrame(() => {
        card.classList.add('is-mounted');
        if (obj.type === 'diagram') revealDiagram(card);
      });
    } else if (obj.type === 'ink') {
      // Ink answers highlight the passage itself and add one quiet gloss in the margin.
      const marginTrack = $('#marginTrack');
      const wide = window.innerWidth > 1040 && marginTrack && marginTrack.offsetWidth >= 260;
      if (wide && marginTrack) {
        const gloss = document.createElement('div');
        gloss.className = 'ask-gloss';
        gloss.textContent = obj.answer || 'It is right here in the passage.';
        marginTrack.innerHTML = '';
        marginTrack.appendChild(gloss);
        const mtTop = marginTrack.getBoundingClientRect().top;
        const pTop = paraEl ? paraEl.getBoundingClientRect().top : mtTop;
        gloss.style.top = Math.max(0, Math.round(pTop - mtTop)) + 'px';
        requestAnimationFrame(() => gloss.classList.add('is-mounted'));
      }
    }
    state.active = { id, object: obj, card, question };
    renderTrail();
  }

  function showObject(obj, question) {
    const finish = () => mountObject(obj, question);
    if (state.active) {
      retireActive();
      if (REDUCED) finish();
      else setTimeout(finish, 150);
    } else {
      finish();
    }
  }

  function revisit(id) {
    const idx = state.history.findIndex(t => t.id === id);
    if (idx < 0) return;
    const turn = state.history[idx];
    state.history.splice(idx, 1);
    const cur = state.active;
    state.active = null;
    if (cur) {
      if (cur.card) { cur.card.classList.remove('is-mounted'); cur.card.classList.add('is-retiring'); setTimeout(() => cur.card.remove(), REDUCED ? 0 : 160); }
      clearSourceMarks();
      state.history.unshift({ id: cur.id, object: cur.object, question: cur.question });
    }
    $$('.para-inline-cards.has-ask-card').forEach(c => { c.classList.remove('has-ask-card'); c.innerHTML = ''; });
    const mount = () => { mountObject(turn.object, turn.question); setStatus(`Showing ${turn.object.term || 'explanation'} again.`); };
    if (REDUCED) mount(); else setTimeout(mount, 150);
  }

  /* ---------------- Controls ---------------- */
  function applyControl(command, value) {
    if (!state.active || !state.active.object) {
      setStatus('Ask a question first, then you can control the diagram.');
      return;
    }
    const obj = state.active.object;
    const isDiagram = obj.type === 'diagram';
    switch (command) {
      case 'next': {
        if (!isDiagram) return;
        const stage = state.active.card._parts.stage;
        const cur = stage.getAttribute('data-active-step');
        const n = (obj.items || []).length;
        const next = cur == null ? Number(obj.hero_step || 0) : (Number(cur) + 1) % Math.max(1, n);
        setStep(next);
        setStatus(`Step ${next + 1} of ${n}.`);
        return;
      }
      case 'prev': {
        if (!isDiagram) return;
        const stage = state.active.card._parts.stage;
        const cur = stage.getAttribute('data-active-step');
        const n = (obj.items || []).length;
        const prev = cur == null ? Number(obj.hero_step || 0) : (Number(cur) - 1 + Math.max(1, n)) % Math.max(1, n);
        setStep(prev);
        setStatus(`Step ${prev + 1} of ${n}.`);
        return;
      }
      case 'step':
        if (isDiagram) { setStep(Number(value || 1) - 1); setStatus(`Step ${Number(value || 1)}.`); }
        return;
      case 'cooling':
      case 'heating': {
        if (!isDiagram) return;
        const modes = obj.modes || [];
        const idx = modes.findIndex(m => String(m.name || '').toLowerCase().includes(command));
        if (idx >= 0) { setMode(idx); setStatus(`${modes[idx].name} mode.`); }
        else setStatus('This explanation has no heating/cooling mode.');
        return;
      }
      case 'play':
        if (isDiagram && state.active.card._parts.stage.dataset.sim !== 'on') toggleSim();
        return;
      case 'pause':
        if (isDiagram && state.active.card._parts.stage.dataset.sim === 'on') toggleSim();
        return;
      case 'back':
        if (state.history.length) revisit(state.history[0].id);
        else setStatus('Nothing earlier to go back to.');
        return;
      case 'replay': {
        const cur = state.active;
        if (!cur) return;
        const obj = cur.object, q = cur.question;
        state.active = null;
        if (cur.card) { cur.card.remove(); }
        clearSourceMarks();
        mountObject(obj, q);
        setStatus('Replayed.');
        return;
      }
      default:
        setStatus('Command not recognized.');
    }
  }

  /* ---------------- Ask ---------------- */
  async function submitAsk(question, source) {
    const q = String(question || '').trim();
    if (!q) { input.focus(); return; }
    const mySeq = ++state.seq;
    setThinking(true);
    const paras = paragraphs();
    const pid = activeParagraphId();
    const prev = state.active && state.active.object ? {
      term: state.active.object.term,
      paragraph_id: (state.active.object.anchor || {}).paragraph_id,
      quote: (state.active.object.anchor || {}).quote,
      answer: state.active.object.answer,
    } : null;
    const body = {
      request_id: mySeq,
      question: q,
      article_title: ($('#articleTitle') || {}).textContent || '',
      active_paragraph_id: pid,
      explicit_paragraph_id: state.explicitPid || undefined,
      paragraphs: paras.map(p => ({ id: p.id, text: p.text, ...(p.table ? { table: p.table } : {}) })),
      selection: state.selection || '',
      previous: prev,
      local_only: LOCAL_ONLY,
    };
    try {
      const resp = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      const res = await resp.json();
      if (mySeq !== state.seq) return; // stale response: a newer question won
      setThinking(false);
      if (res.action === 'control') {
        applyControl(res.command, res.value);
      } else if (res.action === 'show' && res.object) {
        showObject(res.object, q);
        const ms = res.latency_ms != null ? ` (${Math.round(res.latency_ms)} ms)` : '';
        setStatus(`Showing ${res.object.term || 'explanation'}${ms}.`);
      } else if (res.action === 'no_match') {
        setStatus(res.message || "I couldn't find that in this passage.");
        renderTrail();
      } else {
        setStatus('Nothing to show for that question.');
      }
    } catch (err) {
      if (mySeq !== state.seq) return;
      setThinking(false);
      setStatus('Could not reach Honeycomb. Try again.');
    } finally {
      if (mySeq === state.seq) setThinking(false);
    }
  }

  function resetSession(message) {
    state.seq += 1;
    const cur = state.active;
    state.active = null;
    if (cur && cur.card) cur.card.remove();
    const gloss = $('.ask-gloss');
    if (gloss) gloss.remove();
    state.history = [];
    clearSourceMarks();
    $$('.para-inline-cards.has-ask-card').forEach(c => { c.classList.remove('has-ask-card'); c.innerHTML = ''; });
    const marginTrack = $('#marginTrack');
    if (marginTrack) { marginTrack.innerHTML = ''; marginTrack.style.minHeight = ''; }
    state.explicitPid = null;
    $$('.para.is-ask-target').forEach(p => p.classList.remove('is-ask-target'));
    input.value = '';
    setThinking(false);
    setStatus(message || 'Ask what confuses you about this passage.');
    renderTrail();
  }

  /* ---------------- Voice ---------------- */
  let barsEl = null;
  function renderBars(on) {
    if (!on) { if (barsEl) { barsEl.remove(); barsEl = null; } return; }
    if (barsEl) return;
    barsEl = document.createElement('span');
    barsEl.className = 'ask-bars';
    barsEl.setAttribute('aria-hidden', 'true');
    barsEl.innerHTML = '<i></i><i></i><i></i><i></i><i></i>';
    statusEl.appendChild(barsEl);
  }
  function initMic() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      mic.title = 'Speech recognition unavailable — type below';
      mic.addEventListener('click', () => { input.focus(); setStatus('Mic unavailable in this browser — type your question below.'); });
      return;
    }
    const rec = new SR();
    rec.lang = 'en-US';
    rec.interimResults = true;
    rec.continuous = false;
    let finalText = '';
    let submitted = false;
    rec.onstart = () => {
      state.listening = true;
      mic.classList.add('is-listening');
      setStatus('Listening…');
      renderBars(true);
    };
    rec.onend = () => {
      state.listening = false;
      mic.classList.remove('is-listening');
      renderBars(false);
      if (finalText.trim() && !submitted) {
        submitted = true;
        const q = finalText.trim();
        input.value = '';
        submitAsk(q, 'voice');
      }
    };
    rec.onresult = (e) => {
      let interim = '';
      finalText = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript || '';
        if (e.results[i].isFinal) finalText += t;
        else interim += t;
      }
      input.value = (finalText + interim).trim();
    };
    rec.onerror = () => {
      state.listening = false;
      mic.classList.remove('is-listening');
      renderBars(false);
      setStatus('Mic error — type your question below.');
      input.focus();
    };
    mic.addEventListener('click', () => {
      if (state.listening) { try { rec.stop(); } catch (_e) {} return; }
      finalText = '';
      submitted = false;
      try { rec.start(); } catch (_e) { /* already started */ }
    });
  }

  /* ---------------- Wiring ---------------- */
  send.addEventListener('click', () => {
    const q = input.value.trim();
    if (!q) { input.focus(); return; }
    input.value = '';
    submitAsk(q, 'typed');
  });
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      const q = input.value.trim();
      if (!q) return;
      input.value = '';
      submitAsk(q, 'typed');
    }
  });
  resetBtn.addEventListener('click', () => resetSession());
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (state.busy) {
        state.seq += 1;
        setThinking(false);
        setStatus('Cancelled.');
      } else if (state.active) {
        retireActive();
        renderTrail();
        setStatus('Ask anything else.');
      }
    }
  });

  const prose = $('#prose');
  if (prose) {
    prose.addEventListener('click', (e) => {
      if (window.getSelection && String(window.getSelection()).trim()) return;
      const para = e.target.closest('.para');
      if (!para) return;
      state.explicitPid = para.dataset.pid;
      $$('.para.is-ask-target').forEach(p => p.classList.toggle('is-ask-target', p === para));
      setStatus(`Asking about paragraph ${Number(String(para.dataset.pid).replace('p-', '')) + 1}.`);
    });
    prose.addEventListener('mouseup', () => {
      const sel = window.getSelection ? String(window.getSelection()).trim() : '';
      state.selection = sel.slice(0, 240);
      if (sel) {
        const node = window.getSelection().anchorNode;
        const para = node && (node.nodeType === 1 ? node : node.parentElement) && (node.nodeType === 1 ? node : node.parentElement).closest('.para');
        if (para) state.explicitPid = para.dataset.pid;
      }
    });
  }

  // Article switches (tabs, paste, custom) reset the conversation.
  const titleEl = $('#articleTitle');
  if (titleEl && window.MutationObserver) {
    const mo = new MutationObserver(() => {
      const key = (titleEl.textContent || '').trim() + '|' + ($$('#prose .para').length);
      if (state.articleKey && key !== state.articleKey) resetSession('New passage loaded. Ask what confuses you.');
      state.articleKey = key;
    });
    mo.observe(titleEl, { childList: true, characterData: true, subtree: true });
  }

  let resizeT = null;
  window.addEventListener('resize', () => {
    if (!state.active || !state.active.card) return;
    clearTimeout(resizeT);
    resizeT = setTimeout(() => {
      if (state.active && state.active.card) placeCard(state.active.card, (state.active.object.anchor || {}).paragraph_id || activeParagraphId());
    }, 120);
  });

  initMic();
  state.articleKey = ((titleEl && titleEl.textContent) || '').trim() + '|' + $$('#prose .para').length;
  renderTrail();
})();
