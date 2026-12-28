'use strict';

if (!window.__honeycombMarginaliaInit) {
  window.__honeycombMarginaliaInit = true;

  (async function honeycombMarginaliaMain() {
    const HOST_ID = 'honeycomb-marginalia-root';
    const MIN_MARGIN_PX = 280;
    const MIN_GAP = 20;
    const WALKTHROUGH_MS = 1800;
    const MAX_SLOTS = 4;
    const SIM_KEYWORDS = ['motor', 'run', 'spin', 'active', 'on', 'flow', 'grind', 'simulate', 'live'];

    const state = {
      host: null,
      shadow: null,
      wrap: null,
      overlay: null,
      drawer: null,
      drawerToggle: null,
      drawerOpen: false,
      cards: new Map(), // id -> cardRecord
      paragraphs: new Map(),
      paragraphIds: new WeakMap(),
      paragraphEls: new Map(), // id -> Element
      nextParagraphId: 0,
      activeParagraphId: null,
      activeCardId: null,
      marginPx: 0,
      articleEl: null,
      articleRect: null,
      selectionPill: null,
      selectionAnchorParagraphId: null,
      selectionText: '',
      voiceWrap: null,
      voiceBtn: null,
      voiceLabel: null,
      voiceInput: null,
      voiceStatus: null,
      recognition: null,
      listening: false,
      prefs: { highlight: true, voice: true },
      walkthroughTimer: null,
      walkthroughCardId: null,
      rafPending: false,
      resizeObserver: null,
      intersectionObserver: null,
      visibleParagraphIds: new Set(),
      cardSeq: 0,
    };

    /* ------------------------------------------------------------------ */
    /* Utilities                                                           */
    /* ------------------------------------------------------------------ */

    function nextFrame() {
      return new Promise((resolve) => requestAnimationFrame(() => resolve()));
    }

    function clamp(n, min, max) {
      return Math.max(min, Math.min(max, n));
    }

    function uid(prefix) {
      state.cardSeq += 1;
      return `${prefix}-${Date.now().toString(36)}-${state.cardSeq}`;
    }

    function hashCode(str) {
      let h = 0;
      for (let i = 0; i < str.length; i += 1) {
        h = ((h << 5) - h + str.charCodeAt(i)) | 0;
      }
      return h;
    }

    function isInShadow(node) {
      if (!node) return false;
      let cur = node;
      while (cur) {
        if (cur === state.host) return true;
        cur = cur.parentNode || cur.host || null;
      }
      return false;
    }

    function normalizeSteps(diagram) {
      const raw = diagram?.items || diagram?.fields || diagram?.steps || [];
      if (!Array.isArray(raw)) return [];
      return raw.map((item, idx) => {
        if (item && typeof item === 'object' && !Array.isArray(item)) {
          return {
            label: String(item.label ?? item.l ?? `Step ${idx + 1}`),
            body: String(item.body ?? item.b ?? ''),
            stat: String(item.stat ?? ''),
          };
        }
        if (Array.isArray(item)) {
          return {
            label: String(item[0] ?? `Step ${idx + 1}`),
            body: String(item[1] ?? ''),
            stat: String(item[3] ?? ''),
          };
        }
        return { label: `Step ${idx + 1}`, body: String(item ?? ''), stat: '' };
      });
    }

    function modeTriggersSim(mode) {
      const lower = String(mode?.name || mode || '').toLowerCase();
      if (/cutaway|inspect|\boff\b|stop|static|pause/.test(lower)) return false;
      const summary = String(mode?.summary || '').toLowerCase();
      return SIM_KEYWORDS.some(kw => new RegExp(`\\b${kw}\\b`).test(lower + ' ' + summary));
    }

    /* ------------------------------------------------------------------ */
    /* Shadow DOM mount                                                    */
    /* ------------------------------------------------------------------ */

    function ensureHost() {
      if (state.host && state.shadow) {
        if (!state.host.isConnected) document.documentElement.appendChild(state.host);
        return;
      }
      const host = document.createElement('div');
      host.id = HOST_ID;
      host.style.cssText = 'all: initial; position: fixed; inset: 0; z-index: 2147483000; pointer-events: none;';
      document.documentElement.appendChild(host);
      const shadow = host.attachShadow({ mode: 'closed' });
      state.host = host;
      state.shadow = shadow;
      buildShadowDom(shadow);
    }

    function buildShadowDom(shadow) {
      const style = document.createElement('style');
      style.textContent = `
        :host { all: initial; }
        .hc-wrap {
          all: initial;
          --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
          --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);
          --hc-bg: #FAF9F6;
          --hc-surface: #FFFFFF;
          --hc-ink: #1C1917;
          --hc-muted: #78716C;
          --hc-line: #E7E5E4;
          --hc-accent: #D97706;
          --hc-accent-2: #0284C7;
          --hc-accent-3: #0D9488;
          --hc-accent-4: #4F46E5;
          font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
          font-size: 13px;
          line-height: 1.4;
          color: var(--hc-ink);
          position: fixed;
          inset: 0;
          pointer-events: none;
          box-sizing: border-box;
        }
        .hc-wrap *, .hc-wrap *::before, .hc-wrap *::after { box-sizing: border-box; }

        .hc-overlay {
          position: absolute;
          inset: 0;
          pointer-events: none;
        }

        .hc-card {
          position: fixed;
          width: 310px;
          background: var(--hc-surface);
          border: 1px solid var(--hc-line);
          border-radius: 14px;
          box-shadow: 0 1px 2px rgba(28, 25, 23, 0.05), 0 10px 28px rgba(28, 25, 23, 0.08);
          pointer-events: auto;
          overflow: visible;
          opacity: 0;
          transform: translateY(6px) scale(0.985);
          transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
          will-change: transform, opacity;
        }
        .hc-card.hc-in {
          opacity: 1;
          transform: translateY(0) scale(1);
        }
        .hc-card[data-tone="0"] { --tone: var(--hc-accent); }
        .hc-card[data-tone="1"] { --tone: var(--hc-accent-2); }
        .hc-card[data-tone="2"] { --tone: var(--hc-accent-3); }
        .hc-card[data-tone="3"] { --tone: var(--hc-accent-4); }

        .hc-leader {
          position: absolute;
          top: 22px;
          left: -18px;
          width: 18px;
          height: 1px;
          background: var(--hc-line);
          pointer-events: none;
        }
        .hc-leader::before {
          content: "";
          position: absolute;
          left: -3px;
          top: -2.5px;
          width: 6px;
          height: 6px;
          border-radius: 50%;
          background: var(--tone, var(--hc-accent));
        }

        .hc-card-head {
          display: flex;
          align-items: center;
          gap: 8px;
          padding: 9px 10px 8px;
          border-bottom: 1px solid var(--hc-line);
          background: var(--hc-bg);
          border-radius: 14px 14px 0 0;
        }
        .hc-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background: var(--tone, var(--hc-accent));
          flex: 0 0 auto;
        }
        .hc-title {
          font-size: 12px;
          font-weight: 650;
          letter-spacing: -0.01em;
          flex: 1 1 auto;
          min-width: 0;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .hc-kind {
          font-size: 10px;
          font-weight: 650;
          letter-spacing: 0.05em;
          text-transform: uppercase;
          color: var(--hc-muted);
          padding: 2px 6px;
          border-radius: 999px;
          border: 1px solid var(--hc-line);
          background: #fff;
          flex: 0 0 auto;
        }
        .hc-x {
          appearance: none;
          border: 0;
          background: transparent;
          color: var(--hc-muted);
          font-size: 15px;
          line-height: 1;
          width: 22px;
          height: 22px;
          border-radius: 6px;
          cursor: pointer;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          transition: background-color 180ms var(--ease-out), color 180ms var(--ease-out), transform 180ms var(--ease-out);
        }
        .hc-x:active { transform: scale(0.97); }
        @media (hover: hover) and (pointer: fine) {
          .hc-x:hover { background: rgba(28, 25, 23, 0.06); color: var(--hc-ink); }
        }

        .hc-svg-stage {
          padding: 8px 10px 4px;
          display: block;
        }
        .hc-svg-stage svg {
          width: 100%;
          height: auto;
          display: block;
          overflow: visible;
        }
        .hc-svg-stage [data-step] {
          cursor: pointer;
          transition: opacity 180ms var(--ease-out);
        }
        .hc-svg-stage.hc-inspecting [data-step] { opacity: 0.34; }
        .hc-svg-stage.hc-inspecting [data-step].hc-active { opacity: 1; }

        /* SVG Animation Primitives — strict transform-origin: 0 0 on .hc-spin & .hc-needle */
        .hc-svg-stage .hc-spin {
          transform-origin: 0 0;
        }
        .hc-svg-stage[data-sim="on"] .hc-spin {
          animation: hcSpin 1.05s linear infinite;
        }
        .hc-svg-stage .hc-needle {
          transform-origin: 0 0;
          transition: transform 240ms var(--ease-out);
        }
        .hc-svg-stage .hc-flow-line {
          transition: stroke 200ms var(--ease-out), opacity 200ms var(--ease-out);
        }
        .hc-svg-stage[data-sim="on"] .hc-flow-line,
        .hc-svg-stage[data-theme="thermal"] .hc-flow-line {
          stroke-dasharray: 6 5;
          animation: hcFlow 0.9s linear infinite;
        }
        .hc-svg-stage[data-mode="1"] .hc-flow-line {
          animation-direction: reverse;
        }
        .hc-svg-stage .hc-flow-arrow {
          transform-box: fill-box;
          transform-origin: center;
          transition: transform 220ms var(--ease-in-out);
        }
        .hc-svg-stage[data-mode="1"] .hc-flow-arrow {
          transform: rotate(180deg);
        }
        .hc-svg-stage [data-role="coil-cold"],
        .hc-svg-stage [data-role="coil-hot"] {
          transition: stroke 200ms var(--ease-out), fill 200ms var(--ease-out);
        }
        .hc-svg-stage[data-mode="1"] [data-role="coil-cold"] {
          stroke: #EA580C !important;
          fill: #FFF7ED !important;
        }
        .hc-svg-stage[data-mode="1"] [data-role="coil-hot"] {
          stroke: #0284C7 !important;
          fill: #F0F9FF !important;
        }
        .hc-svg-stage .hc-gauge-fill {
          transform-origin: left center;
          transition: transform 240ms var(--ease-out);
        }

        @keyframes hcSpin {
          from { transform: rotate(0deg); }
          to { transform: rotate(360deg); }
        }
        @keyframes hcFlow {
          from { stroke-dashoffset: 0; }
          to { stroke-dashoffset: -22; }
        }

        .hc-steps {
          display: flex;
          flex-wrap: wrap;
          gap: 5px;
          padding: 4px 10px 6px;
        }
        .hc-step-pill {
          appearance: none;
          border: 1px solid var(--hc-line);
          background: #fff;
          color: var(--hc-muted);
          font: inherit;
          font-size: 11px;
          padding: 3px 8px;
          border-radius: 999px;
          cursor: pointer;
          transition: background-color 180ms var(--ease-out), color 180ms var(--ease-out), border-color 180ms var(--ease-out), transform 180ms var(--ease-out);
        }
        .hc-step-pill:active { transform: scale(0.97); }
        .hc-step-pill[aria-pressed="true"] {
          background: var(--tone, var(--hc-accent));
          border-color: var(--tone, var(--hc-accent));
          color: #fff;
        }
        @media (hover: hover) and (pointer: fine) {
          .hc-step-pill:hover { background: var(--hc-bg); color: var(--hc-ink); }
          .hc-step-pill[aria-pressed="true"]:hover { background: var(--tone, var(--hc-accent)); color: #fff; }
        }

        .hc-detail {
          padding: 0 10px 8px;
          font-size: 12px;
          color: var(--hc-muted);
          min-height: 18px;
          transition: opacity 180ms var(--ease-out);
        }
        .hc-detail strong {
          color: var(--hc-ink);
          font-weight: 600;
        }

        .hc-controls {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 6px;
          padding: 8px 10px 10px;
          border-top: 1px solid var(--hc-line);
          background: var(--hc-bg);
          border-radius: 0 0 14px 14px;
        }
        .hc-btn {
          appearance: none;
          border: 1px solid var(--hc-line);
          background: #fff;
          color: var(--hc-ink);
          font: inherit;
          font-size: 11.5px;
          font-weight: 600;
          padding: 5px 9px;
          border-radius: 999px;
          cursor: pointer;
          transition: background-color 180ms var(--ease-out), border-color 180ms var(--ease-out), color 180ms var(--ease-out), transform 180ms var(--ease-out);
        }
        .hc-btn:active { transform: scale(0.97); }
        .hc-btn[aria-pressed="true"] {
          background: var(--tone, var(--hc-accent));
          border-color: var(--tone, var(--hc-accent));
          color: #fff;
        }
        @media (hover: hover) and (pointer: fine) {
          .hc-btn:hover { background: #F5F5F4; }
          .hc-btn[aria-pressed="true"]:hover { filter: brightness(0.95); }
        }

        /* Compact drawer fallback for narrow viewports (<280px margin) */
        .hc-drawer {
          position: fixed;
          right: 16px;
          bottom: 66px;
          width: min(340px, calc(100vw - 32px));
          max-height: min(68vh, 540px);
          overflow-y: auto;
          background: var(--hc-bg);
          border: 1px solid var(--hc-line);
          border-radius: 16px;
          box-shadow: 0 2px 8px rgba(28, 25, 23, 0.08), 0 16px 40px rgba(28, 25, 23, 0.14);
          pointer-events: auto;
          padding: 10px;
          display: none;
          flex-direction: column;
          gap: 10px;
        }
        .hc-drawer.hc-open { display: flex; }
        .hc-drawer .hc-card {
          position: static;
          width: 100%;
          opacity: 1;
          transform: none;
          box-shadow: none;
        }
        .hc-drawer .hc-leader { display: none; }

        .hc-drawer-toggle {
          position: fixed;
          right: 16px;
          bottom: 64px;
          appearance: none;
          border: 1px solid var(--hc-line);
          background: #fff;
          color: var(--hc-ink);
          font: inherit;
          font-size: 12px;
          font-weight: 600;
          padding: 7px 12px;
          border-radius: 999px;
          cursor: pointer;
          pointer-events: auto;
          box-shadow: 0 2px 6px rgba(28, 25, 23, 0.08), 0 8px 20px rgba(28, 25, 23, 0.10);
          transition: transform 180ms var(--ease-out), background-color 180ms var(--ease-out);
          display: none;
        }
        .hc-drawer-toggle.hc-show { display: inline-flex; align-items: center; gap: 6px; }
        .hc-drawer-toggle:active { transform: scale(0.97); }
        @media (hover: hover) and (pointer: fine) {
          .hc-drawer-toggle:hover { background: var(--hc-bg); }
        }

        /* Highlight-to-Explain selection pill */
        .hc-sel-pill {
          position: fixed;
          appearance: none;
          border: 1px solid var(--hc-accent);
          background: var(--hc-ink);
          color: #fff;
          font: inherit;
          font-size: 12px;
          font-weight: 600;
          padding: 6px 12px;
          border-radius: 999px;
          cursor: pointer;
          pointer-events: auto;
          box-shadow: 0 2px 6px rgba(28, 25, 23, 0.18), 0 10px 24px rgba(28, 25, 23, 0.18);
          transition: opacity 180ms var(--ease-out), transform 180ms var(--ease-out), background-color 180ms var(--ease-out);
          opacity: 0;
          transform: translateY(4px) scale(0.985);
          z-index: 20;
        }
        .hc-sel-pill.hc-in { opacity: 1; transform: translateY(0) scale(1); }
        .hc-sel-pill:active { transform: scale(0.97); }
        @media (hover: hover) and (pointer: fine) {
          .hc-sel-pill:hover { background: var(--hc-accent); }
        }

        /* Quiet floating Voice Push-to-Talk pill */
        .hc-voice {
          position: fixed;
          right: 16px;
          bottom: 16px;
          display: inline-flex;
          align-items: center;
          gap: 8px;
          background: rgba(255, 255, 255, 0.96);
          backdrop-filter: blur(8px);
          border: 1px solid var(--hc-line);
          border-radius: 999px;
          padding: 6px 12px;
          box-shadow: 0 2px 8px rgba(28, 25, 23, 0.08), 0 10px 24px rgba(28, 25, 23, 0.10);
          pointer-events: auto;
          z-index: 10;
        }
        .hc-voice.hc-hidden { display: none; }
        .hc-voice-btn {
          appearance: none;
          border: 0;
          background: transparent;
          color: var(--hc-ink);
          font: inherit;
          font-size: 12px;
          font-weight: 600;
          cursor: pointer;
          display: inline-flex;
          align-items: center;
          gap: 6px;
          padding: 2px 4px;
          border-radius: 999px;
          transition: transform 180ms var(--ease-out), color 180ms var(--ease-out);
        }
        .hc-voice-btn:active { transform: scale(0.97); }
        .hc-voice-btn[data-listening="true"] { color: var(--hc-accent); }
        .hc-voice-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background: var(--hc-muted);
          transition: background-color 180ms var(--ease-out);
        }
        .hc-voice-btn[data-listening="true"] .hc-voice-dot {
          background: var(--hc-accent);
          animation: hcPulse 1.1s var(--ease-in-out) infinite;
        }
        .hc-voice-input {
          appearance: none;
          border: 1px solid var(--hc-line);
          border-radius: 999px;
          padding: 4px 10px;
          font: inherit;
          font-size: 12px;
          width: 156px;
          background: var(--hc-bg);
          color: var(--hc-ink);
          outline: none;
          transition: border-color 180ms var(--ease-out);
        }
        .hc-voice-input:focus { border-color: var(--hc-accent); background: #fff; }
        .hc-voice-status {
          font-size: 11px;
          color: var(--hc-muted);
          max-width: 140px;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }

        @keyframes hcPulse {
          0%, 100% { opacity: 1; transform: scale(1); }
          50% { opacity: 0.45; transform: scale(0.84); }
        }

        @media (prefers-reduced-motion: reduce) {
          .hc-card, .hc-sel-pill, .hc-btn, .hc-x, .hc-step-pill, .hc-drawer-toggle, .hc-voice-btn, .hc-needle, .hc-flow-arrow, .hc-detail {
            transition: none !important;
          }
          .hc-svg-stage[data-sim="on"] .hc-spin,
          .hc-svg-stage[data-sim="on"] .hc-flow-line,
          .hc-svg-stage[data-theme="thermal"] .hc-flow-line,
          .hc-voice-btn[data-listening="true"] .hc-voice-dot {
            animation: none !important;
          }
        }
      `;
      shadow.appendChild(style);

      const wrap = document.createElement('div');
      wrap.className = 'hc-wrap';
      shadow.appendChild(wrap);
      state.wrap = wrap;

      const overlay = document.createElement('div');
      overlay.className = 'hc-overlay';
      wrap.appendChild(overlay);
      state.overlay = overlay;

      const drawer = document.createElement('div');
      drawer.className = 'hc-drawer';
      wrap.appendChild(drawer);
      state.drawer = drawer;

      const drawerToggle = document.createElement('button');
      drawerToggle.type = 'button';
      drawerToggle.className = 'hc-drawer-toggle';
      drawerToggle.textContent = 'Marginalia';
      drawerToggle.addEventListener('click', () => {
        state.drawerOpen = !state.drawerOpen;
        drawer.classList.toggle('hc-open', state.drawerOpen);
      });
      wrap.appendChild(drawerToggle);
      state.drawerToggle = drawerToggle;

      buildVoicePill(wrap);
    }

    /* ------------------------------------------------------------------ */
    /* Article & negative-space detection                                  */
    /* ------------------------------------------------------------------ */

    function findArticleContainer() {
      const selectors = [
        'article',
        'main',
        '#mw-content-text',
        '.post-content',
        '[role="main"]',
      ];
      for (const sel of selectors) {
        const el = document.querySelector(sel);
        if (el) {
          const rect = el.getBoundingClientRect();
          if (rect.width > 200 && rect.height > 120) return el;
        }
      }
      let best = null;
      let bestScore = 0;
      const candidates = document.querySelectorAll('div, section, article, main');
      for (const el of candidates) {
        const rect = el.getBoundingClientRect();
        if (rect.width < 200 || rect.height < 100 || rect.width > window.innerWidth * 0.96) continue;
        const textLen = (el.innerText || '').length;
        if (textLen > bestScore) {
          bestScore = textLen;
          best = el;
        }
      }
      return best || document.body;
    }

    function measureNegativeSpace() {
      const article = state.articleEl?.isConnected ? state.articleEl : findArticleContainer();
      state.articleEl = article;
      const rect = article.getBoundingClientRect();
      state.articleRect = rect;
      state.marginPx = Math.max(0, Math.floor(window.innerWidth - rect.right - 20));
      return state.marginPx;
    }

    function getParagraphId(el) {
      let id = state.paragraphIds.get(el);
      if (id === undefined) {
        id = `hc-p-${state.nextParagraphId++}`;
        state.paragraphIds.set(el, id);
      }
      return id;
    }

    function extractParagraphs() {
      const article = findArticleContainer();
      state.articleEl = article;
      const nodes = article.querySelectorAll('p, table');
      const out = [];
      state.paragraphEls.clear();
      for (const node of nodes) {
        if (node.localName === 'p' && node.closest('table')) continue;
        let table = null;
        let text = '';
        if (node.localName === 'table') {
          table = window.HoneycombTables ? window.HoneycombTables.extractHtmlTable(node) : null;
          if (!table) continue;
          text = window.HoneycombTables.tableToMarkdown(table);
        } else {
          text = (node.innerText || '').trim();
          if (text.length < 60) continue;
        }
        const rect = node.getBoundingClientRect();
        if (rect.width < 80 || rect.height < 10) continue;
        const cs = window.getComputedStyle(node);
        if (cs.display === 'none' || cs.visibility === 'hidden' || cs.opacity === '0') continue;
        const id = getParagraphId(node);
        state.paragraphEls.set(id, node);
        const block = {
          id,
          text: text.slice(0, table ? 4000 : 1200),
          top: Math.round(rect.top + window.scrollY),
          height: Math.round(rect.height),
          in_viewport: rect.bottom > 0 && rect.top < window.innerHeight,
        };
        if (table) block.table = table;
        out.push(block);
      }
      state.paragraphs = new Map(out.map(p => [p.id, p]));
      if (!state.paragraphs.has(state.activeParagraphId)) {
        state.activeParagraphId = (out.find(p => p.in_viewport) || out[0])?.id ?? null;
      }
      return out.sort((a, b) => Number(b.in_viewport) - Number(a.in_viewport) ||
        Math.abs(a.top - window.scrollY) - Math.abs(b.top - window.scrollY)).slice(0, 200);
    }

    function setupIntersectionObserver() {
      if (state.intersectionObserver) {
        state.intersectionObserver.disconnect();
      }
      state.visibleParagraphIds.clear();
      const io = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            const id = state.paragraphIds.get(entry.target);
            if (!id) continue;
            if (entry.isIntersecting) {
              state.visibleParagraphIds.add(id);
            } else {
              state.visibleParagraphIds.delete(id);
            }
          }
          if (state.visibleParagraphIds.size > 0) {
            const visible = [...state.visibleParagraphIds].map(id => state.paragraphs.get(id)).filter(Boolean);
            visible.sort((a, b) => a.top - b.top);
            if (visible[0]) state.activeParagraphId = visible[0].id;
          }
        },
        { root: null, rootMargin: '0px 0px -20% 0px', threshold: [0, 0.25, 0.5] }
      );
      state.intersectionObserver = io;
      for (const el of state.paragraphEls.values()) {
        io.observe(el);
      }
    }

    function getActiveParagraph() {
      return state.paragraphs.get(state.activeParagraphId) || state.paragraphs.values().next().value ||
        { id: 'hc-page', text: (document.body?.innerText || '').slice(0, 600), top: 0, height: 120 };
    }

    function getExistingDiagrams() {
      const out = [];
      for (const card of state.cards.values()) {
        if (card.dismissed) continue;
        out.push({
          id: card.id,
          term: card.title,
          title: card.title,
          kind: card.kind,
          theme: card.theme,
          paragraph_id: card.paragraphId || null,
        });
      }
      return out;
    }

    /* ------------------------------------------------------------------ */
    /* SVG sanitization (defense-in-depth)                                 */
    /* ------------------------------------------------------------------ */

    function sanitizeSvg(svgString) {
      if (typeof svgString !== 'string' || !svgString.trim()) return null;
      let cleaned = svgString.trim();
      if (cleaned.startsWith('<?xml')) {
        const idx = cleaned.indexOf('?>');
        if (idx !== -1) cleaned = cleaned.slice(idx + 2).trim();
      }
      let doc;
      try {
        const parser = new DOMParser();
        doc = parser.parseFromString(cleaned, 'image/svg+xml');
      } catch (_err) {
        return null;
      }
      if (doc.querySelector('parsererror')) return null;
      const svg = doc.documentElement;
      const ns = 'http://www.w3.org/2000/svg';
      if (!svg || svg.namespaceURI !== ns || svg.localName !== 'svg' || doc.doctype) return null;

      const tags = new Set('svg g path rect circle ellipse polygon polyline line text tspan title desc defs use'.split(' '));
      const attributes = new Set('id class role aria-labelledby viewBox width height x y x1 y1 x2 y2 cx cy r rx ry d points transform fill fill-opacity stroke stroke-opacity stroke-width stroke-dasharray stroke-linecap stroke-linejoin opacity font-family font-size font-weight letter-spacing text-anchor dx dy href style color'.split(' '));
      const safeStyle = /^(?:transform-box:fill-box|transform-origin:(?:center|left center|0 0)|transform:(?:rotate\(-?\d+(?:\.\d+)?deg\)|scaleX\(\d+(?:\.\d+)?\)))$/;

      const all = [svg, ...svg.querySelectorAll('*')];
      for (const el of all) {
        if (el.namespaceURI !== ns || !tags.has(el.localName)) {
          el.remove();
          continue;
        }
        const attrs = Array.from(el.attributes || []);
        for (const attr of attrs) {
          const name = attr.name;
          const value = attr.value || '';
          if (name === 'xmlns' && el === svg && value === ns) continue;
          if (attr.namespaceURI ||
              (!attributes.has(name) && !/^data-[a-z][a-z0-9-]*$/.test(name)) ||
              (name === 'href' && !/^#[\w.-]+$/.test(value)) ||
              (['fill', 'stroke'].includes(name) && !/^(?:[a-z]+|#[a-f0-9]{3,8}|url\(#[\w.-]+\))$/i.test(value)) ||
              (name === 'style' && !value.split(';').every(part => safeStyle.test(part)))) {
            el.removeAttributeNode(attr);
          }
        }
      }
      return document.importNode(svg, true);
    }

    /* ------------------------------------------------------------------ */
    /* Card interactivity & walkthrough                                    */
    /* ------------------------------------------------------------------ */

    function stopWalkthrough() {
      if (state.walkthroughTimer) {
        clearInterval(state.walkthroughTimer);
        state.walkthroughTimer = null;
      }
      if (state.walkthroughCardId) {
        const prev = state.cards.get(state.walkthroughCardId);
        if (prev?.playBtn) {
          prev.playBtn.setAttribute('aria-pressed', 'false');
          prev.playBtn.textContent = 'Play';
        }
        state.walkthroughCardId = null;
      }
    }

    function setCardStep(record, stepIdx) {
      if (!record) return;
      const stage = record.stage;
      const nodes = Array.from(stage.querySelectorAll('[data-step]'));
      const pills = record.stepPills || [];
      const total = Math.max(nodes.length, pills.length, record.steps.length);

      if (stepIdx === null || stepIdx < 0 || total === 0) {
        record.activeStep = -1;
        stage.classList.remove('hc-inspecting');
        for (const n of nodes) n.classList.remove('hc-active');
        for (const p of pills) p.setAttribute('aria-pressed', 'false');
        record.detailEl.textContent = record.subtitle || 'Click any node to inspect.';
        return;
      }

      const clamped = ((stepIdx % total) + total) % total;
      record.activeStep = clamped;
      state.activeCardId = record.id;

      stage.classList.add('hc-inspecting');
      for (const n of nodes) {
        const idx = Number(n.getAttribute('data-step'));
        n.classList.toggle('hc-active', idx === clamped);
      }
      for (let i = 0; i < pills.length; i += 1) {
        pills[i].setAttribute('aria-pressed', i === clamped ? 'true' : 'false');
      }

      const stepInfo = record.steps[clamped];
      record.detailEl.textContent = '';
      if (stepInfo) {
        const strong = document.createElement('strong');
        strong.textContent = stepInfo.label + (stepInfo.body ? ': ' : '');
        record.detailEl.appendChild(strong);
        if (stepInfo.body) {
          record.detailEl.appendChild(document.createTextNode(stepInfo.body));
        }
      }

      // Sync analog dial needle if present
      const needle = stage.querySelector('.hc-needle[data-angles]');
      if (needle) {
        const angles = String(needle.getAttribute('data-angles') || '')
          .split(',')
          .map((v) => Number(v.trim()))
          .filter((v) => Number.isFinite(v));
        if (angles.length > 0) {
          const angle = angles[clamped % angles.length];
          needle.style.transform = `rotate(${angle}deg)`;
        }
      }
    }

    function setCardMode(record, modeIdx) {
      if (!record) return;
      const idx = Number(modeIdx) || 0;
      record.mode = idx;
      record.stage.setAttribute('data-mode', String(idx));
      if (record.modeBtns) {
        record.modeBtns.forEach((btn, i) => {
          btn.setAttribute('aria-pressed', i === idx ? 'true' : 'false');
        });
      }
      const modeName = record.modes[idx];
      if (modeName && record.hasSim) {
        const simOn = modeTriggersSim(modeName);
        record.stage.setAttribute('data-sim', simOn ? 'on' : 'off');
      }
    }

    function setCardSim(record, on) {
      if (!record) return;
      record.stage.setAttribute('data-sim', on ? 'on' : 'off');
      if (record.simBtn) {
        record.simBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
        record.simBtn.textContent = on ? 'Stop Sim' : 'Run Sim';
      }
    }

    function setCardPhase(record, deg) {
      if (!record || !Number.isFinite(deg)) return false;
      const clamped = clamp(Number(deg) || 0, 0, 180);
      if (!honeycombControls.drawPhase(record.stage, clamped) || record.phase === clamped) return false;
      record.phase = clamped;
      record.detailEl.textContent = `Phase shift: ${clamped}°`;
      return true;
    }

    function toggleWalkthrough(record) {
      if (state.walkthroughCardId === record.id) {
        stopWalkthrough();
        return;
      }
      stopWalkthrough();
      state.walkthroughCardId = record.id;
      if (record.playBtn) {
        record.playBtn.setAttribute('aria-pressed', 'true');
        record.playBtn.textContent = 'Pause';
      }
      let step = record.activeStep >= 0 ? record.activeStep : 0;
      setCardStep(record, step);
      state.walkthroughTimer = setInterval(() => {
        if (!state.cards.has(record.id) || record.dismissed) {
          stopWalkthrough();
          return;
        }
        step += 1;
        setCardStep(record, step);
      }, WALKTHROUGH_MS);
    }

    function createCardRecord(diagram, paragraphId) {
      const id = String(diagram?.id || uid('hc-card'));
      const title = String(diagram?.term || diagram?.title || 'Concept');
      const kind = String(diagram?.kind || 'DIAGRAM').toUpperCase();
      const meta = (diagram?.meta && typeof diagram.meta === 'object') ? diagram.meta : {};
      const theme = String(diagram?.theme || meta.theme || 'general');
      const subtitle = String(diagram?.subtitle || meta.subtitle || '');
      const modes = Array.isArray(diagram?.modes)
        ? diagram.modes
        : Array.isArray(meta.modes)
          ? meta.modes
          : [];
      const steps = normalizeSteps(diagram);

      const card = document.createElement('div');
      card.className = 'hc-card';
      card.dataset.cardId = id;
      card.dataset.tone = String(Math.abs(hashCode(id + title)) % 4);

      const leader = document.createElement('div');
      leader.className = 'hc-leader';
      card.appendChild(leader);

      const head = document.createElement('div');
      head.className = 'hc-card-head';

      const dot = document.createElement('span');
      dot.className = 'hc-dot';
      head.appendChild(dot);

      const titleEl = document.createElement('div');
      titleEl.className = 'hc-title';
      titleEl.textContent = title;
      titleEl.title = title;
      head.appendChild(titleEl);

      const kindEl = document.createElement('span');
      kindEl.className = 'hc-kind';
      kindEl.textContent = kind;
      head.appendChild(kindEl);

      const closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.className = 'hc-x';
      closeBtn.setAttribute('aria-label', `Dismiss ${title}`);
      closeBtn.textContent = '×';
      head.appendChild(closeBtn);
      card.appendChild(head);

      const stage = document.createElement('div');
      stage.className = 'hc-svg-stage';
      stage.setAttribute('data-mode', '0');
      stage.setAttribute('data-theme', theme);

      const svgRaw = diagram?.svg_inline || diagram?.svg || '';
      const svgNode = sanitizeSvg(svgRaw);
      if (svgNode) {
        honeycombControls.scopeLabels(svgNode);
        stage.appendChild(svgNode);
      } else {
        const fallback = document.createElement('div');
        fallback.className = 'hc-detail';
        fallback.textContent = subtitle || 'Diagram preview unavailable.';
        stage.appendChild(fallback);
      }

      const hasSpin = Boolean(stage.querySelector('.hc-spin'));
      const hasFlow = Boolean(stage.querySelector('.hc-flow-line'));
      const hasSim = hasSpin || hasFlow;
      const initialSim = modes.length > 0 ? modeTriggersSim(modes[0]) : theme === 'thermal';
      stage.setAttribute('data-sim', initialSim ? 'on' : 'off');
      card.appendChild(stage);

      // Step pills
      const stepPills = [];
      if (steps.length > 1) {
        const stepsRow = document.createElement('div');
        stepsRow.className = 'hc-steps';
        steps.forEach((st, idx) => {
          const pill = document.createElement('button');
          pill.type = 'button';
          pill.className = 'hc-step-pill';
          pill.setAttribute('aria-pressed', 'false');
          pill.textContent = st.label || `Step ${idx + 1}`;
          stepsRow.appendChild(pill);
          stepPills.push(pill);
        });
        card.appendChild(stepsRow);
      }

      const detailEl = document.createElement('div');
      detailEl.className = 'hc-detail';
      detailEl.textContent = subtitle || (steps.length > 1 ? 'Click any step to inspect.' : '');
      card.appendChild(detailEl);

      // Controls bar
      const controls = document.createElement('div');
      controls.className = 'hc-controls';

      const record = {
        id,
        title,
        kind,
        theme,
        subtitle,
        modes,
        steps,
        hasSim,
        paragraphId: paragraphId || diagram?.paragraph_id || state.activeParagraphId || null,
        el: card,
        stage,
        detailEl,
        stepPills,
        modeBtns: [],
        playBtn: null,
        simBtn: null,
        activeStep: -1,
        mode: 0,
        dismissed: false,
      };

      if (steps.length > 1) {
        const playBtn = document.createElement('button');
        playBtn.type = 'button';
        playBtn.className = 'hc-btn';
        playBtn.setAttribute('aria-pressed', 'false');
        playBtn.textContent = 'Play';
        playBtn.addEventListener('click', () => toggleWalkthrough(record));
        controls.appendChild(playBtn);
        record.playBtn = playBtn;
      }

      if (modes.length > 1) {
        modes.forEach((m, mi) => {
          const mLabel = typeof m === 'string' ? m : String(m?.label || m?.name || `Mode ${mi + 1}`);
          const mBtn = document.createElement('button');
          mBtn.type = 'button';
          mBtn.className = 'hc-btn';
          mBtn.setAttribute('aria-pressed', mi === 0 ? 'true' : 'false');
          mBtn.textContent = mLabel;
          mBtn.addEventListener('click', () => {
            state.activeCardId = record.id;
            setCardMode(record, mi);
          });
          controls.appendChild(mBtn);
          record.modeBtns.push(mBtn);
        });
      } else if (hasSim) {
        const simBtn = document.createElement('button');
        simBtn.type = 'button';
        simBtn.className = 'hc-btn';
        simBtn.setAttribute('aria-pressed', initialSim ? 'true' : 'false');
        simBtn.textContent = initialSim ? 'Stop Sim' : 'Run Sim';
        simBtn.addEventListener('click', () => {
          const next = stage.getAttribute('data-sim') !== 'on';
          setCardSim(record, next);
        });
        controls.appendChild(simBtn);
        record.simBtn = simBtn;
      }

      if (controls.childElementCount > 0) {
        card.appendChild(controls);
      }

      // Wire SVG [data-step] clicks & step pills
      stage.addEventListener('click', (event) => {
        const target = event.target.closest('[data-step]');
        if (!target) return;
        stopWalkthrough();
        const idx = Number(target.getAttribute('data-step'));
        setCardStep(record, record.activeStep === idx ? -1 : idx);
      });

      stepPills.forEach((pill, idx) => {
        pill.addEventListener('click', () => {
          stopWalkthrough();
          setCardStep(record, record.activeStep === idx ? -1 : idx);
        });
      });

      closeBtn.addEventListener('click', () => {
        if (state.walkthroughCardId === record.id) stopWalkthrough();
        record.dismissed = true;
        card.remove();
        state.cards.delete(record.id);
        scheduleLayout();
      });

      return record;
    }

    /* ------------------------------------------------------------------ */
    /* Negative-space anchoring & non-overlapping layout                   */
    /* ------------------------------------------------------------------ */

    function scheduleLayout() {
      if (state.rafPending) return;
      state.rafPending = true;
      requestAnimationFrame(() => {
        state.rafPending = false;
        layoutCards();
      });
    }

    function layoutCards() {
      const marginPx = measureNegativeSpace();
      const activeCards = Array.from(state.cards.values()).filter((c) => !c.dismissed);

      if (activeCards.length === 0) {
        if (state.drawerToggle) state.drawerToggle.classList.remove('hc-show');
        if (state.drawer) state.drawer.classList.remove('hc-open');
        state.drawerOpen = false;
        return;
      }

      const useMargin = marginPx >= MIN_MARGIN_PX && state.articleRect;
      if (!useMargin) {
        // Narrow viewport fallback: move cards into collapsible bottom-right drawer
        for (const rec of activeCards) {
          rec.el.style.top = '';
          rec.el.style.left = '';
          rec.el.style.width = '';
          if (rec.el.parentNode !== state.drawer) {
            state.drawer.appendChild(rec.el);
          }
          rec.el.classList.add('hc-in');
        }
        state.drawerToggle.textContent = `Marginalia (${activeCards.length})`;
        state.drawerToggle.classList.add('hc-show');
        return;
      }

      // Margin mode: anchor beside matching paragraphs in right-hand negative space
      state.drawerToggle.classList.remove('hc-show');
      state.drawer.classList.remove('hc-open');
      state.drawerOpen = false;

      const cardWidth = clamp(marginPx - 16, 260, 360);
      const leftPx = Math.min(window.innerWidth - cardWidth - 14, Math.round(state.articleRect.right + 20));

      const positioned = activeCards.map((rec) => {
        const pEl = rec.paragraphId ? state.paragraphEls.get(rec.paragraphId) : null;
        const idealTop = pEl ? pEl.getBoundingClientRect().top : 88;
        return { rec, idealTop };
      });
      positioned.sort((a, b) => a.idealTop - b.idealTop);

      let prevBottom = -Infinity;
      for (const item of positioned) {
        const { rec, idealTop } = item;
        if (rec.el.parentNode !== state.overlay) {
          state.overlay.appendChild(rec.el);
        }
        rec.el.style.width = `${cardWidth}px`;
        rec.el.style.left = `${leftPx}px`;
        const cardH = rec.el.offsetHeight || 290;
        const y = Math.max(idealTop, prevBottom + MIN_GAP);
        rec.el.style.top = `${Math.round(y)}px`;
        prevBottom = y + cardH;
        rec.el.classList.add('hc-in');
      }
    }

    async function mountDiagrams(diagrams) {
      ensureHost();
      if (!Array.isArray(diagrams) || diagrams.length === 0) return 0;

      // Batch DOM insertion via requestAnimationFrame (MV3 content script best practice)
      let added = 0;
      for (let i = 0; i < diagrams.length; i += 1) {
        const diag = diagrams[i];
        const rec = createCardRecord(diag, diag?.paragraph_id);
        state.cards.set(rec.id, rec);
        if (!state.activeCardId) state.activeCardId = rec.id;
        await nextFrame();
        state.overlay.appendChild(rec.el);
        added += 1;
      }
      await nextFrame();
      layoutCards();
      return added;
    }

    function clearMarginalia() {
      stopWalkthrough();
      for (const rec of state.cards.values()) {
        rec.el.remove();
      }
      state.cards.clear();
      state.activeCardId = null;
      if (state.drawerToggle) state.drawerToggle.classList.remove('hc-show');
      if (state.drawer) state.drawer.classList.remove('hc-open');
      state.drawerOpen = false;
    }

    /* ------------------------------------------------------------------ */
    /* Highlight-to-Explain pill                                           */
    /* ------------------------------------------------------------------ */

    function hideSelectionPill() {
      if (state.selectionPill) {
        state.selectionPill.remove();
        state.selectionPill = null;
      }
    }

    function showSelectionPill(text, rect, paragraphId) {
      if (!state.prefs.highlight) return;
      ensureHost();
      hideSelectionPill();

      state.selectionText = text;
      state.selectionAnchorParagraphId = paragraphId;

      const pill = document.createElement('button');
      pill.type = 'button';
      pill.className = 'hc-sel-pill';
      pill.textContent = 'Visualise';

      const top = clamp(rect.top - 38, 10, window.innerHeight - 44);
      const left = clamp(rect.left + rect.width / 2 - 44, 10, window.innerWidth - 110);
      pill.style.top = `${Math.round(top)}px`;
      pill.style.left = `${Math.round(left)}px`;

      pill.addEventListener('mousedown', (e) => {
        e.preventDefault();
        e.stopPropagation();
      });

      pill.addEventListener('click', async (event) => {
        if (!event.isTrusted) return;
        pill.textContent = 'Visualising…';
        pill.disabled = true;
        try {
          const activePara = state.paragraphs.get(paragraphId) || getActiveParagraph();
          const res = await chrome.runtime.sendMessage({
            type: 'HC_EXPLAIN_SELECTION',
            payload: {
              text,
              paragraph_id: paragraphId,
              active_paragraph: activePara,
              existing_diagrams: getExistingDiagrams(),
              margin_px: measureNegativeSpace(),
            },
          });
          hideSelectionPill();
          if (res && res.ok && res.data) {
            await handleVoiceOrExplainResult(res.data, paragraphId);
          }
        } catch (_err) {
          hideSelectionPill();
        }
      });

      state.wrap.appendChild(pill);
      state.selectionPill = pill;
      requestAnimationFrame(() => pill.classList.add('hc-in'));
    }

    function onSelectionChange(event) {
      if (!state.prefs.highlight) return;
      if (isInShadow(event.target)) return;

      const sel = window.getSelection();
      const text = sel ? sel.toString().trim() : '';
      if (text.length < 12 || text.length > 500 || sel.rangeCount === 0) {
        hideSelectionPill();
        return;
      }
      const range = sel.getRangeAt(0);
      const rect = range.getBoundingClientRect();
      if (rect.width < 4 && rect.height < 4) {
        hideSelectionPill();
        return;
      }

      let anchorEl = range.commonAncestorContainer;
      if (anchorEl.nodeType === Node.TEXT_NODE) anchorEl = anchorEl.parentElement;
      const pEl = anchorEl?.closest ? (anchorEl.closest('table') || anchorEl.closest('p')) : null;
      const paraId = pEl ? getParagraphId(pEl) : state.activeParagraphId;
      if (pEl) state.paragraphEls.set(paraId, pEl);

      showSelectionPill(text, rect, paraId);
    }

    /* ------------------------------------------------------------------ */
    /* Voice Push-to-Talk Pill (Web Speech API + typed fallback)           */
    /* ------------------------------------------------------------------ */

    function setVoiceStatus(msg) {
      if (state.voiceStatus) state.voiceStatus.textContent = msg || '';
    }

    function applyVoiceControl(data) {
      const cards = Array.from(state.cards.values()).filter(c => !c.dismissed);
      const targetId = data?.target_id;
      const record = targetId != null ? cards.find(c => c.id === targetId || c.paragraphId === targetId)
        : cards.find(c => c.id === state.activeCardId) || cards[0];
      if (!record) {
        setVoiceStatus('No diagram active');
        return;
      }
      const cmd = honeycombControls.canonicalCommand(data?.command, data?.value);
      const val = data?.value;
      const before = [record.activeStep, record.mode, record.stage.dataset.sim, state.walkthroughCardId].join('|');
      let phaseChanged = false;

      if (cmd === 'next' || cmd === 'next_step') {
        stopWalkthrough();
        setCardStep(record, record.activeStep + 1);
      } else if (cmd === 'prev' || cmd === 'previous' || cmd === 'back') {
        stopWalkthrough();
        setCardStep(record, record.activeStep <= 0 ? Math.max(0, record.steps.length - 1) : record.activeStep - 1);
      } else if (cmd === 'step' && val !== undefined) {
        stopWalkthrough();
        setCardStep(record, Math.max(0, Number(val) - 1));
      } else if (cmd === 'cooling' || cmd === 'heating') {
        const idx = record.modes.findIndex(mode => String(mode?.name || mode).toLowerCase().includes(cmd));
        if (idx >= 0) setCardMode(record, idx);
      } else if (cmd === 'run_motor' || cmd === 'stop_motor') {
        const on = cmd === 'run_motor';
        const idx = record.modes.findIndex(mode => modeTriggersSim(mode) === on);
        if (record.hasSim && idx >= 0) setCardMode(record, idx);
        else if (record.hasSim) setCardSim(record, on);
      } else if (cmd === 'play') {
        if (state.walkthroughCardId !== record.id) toggleWalkthrough(record);
      } else if (cmd === 'pause') {
        stopWalkthrough();
      } else if (cmd === 'phase') {
        phaseChanged = setCardPhase(record, val);
      } else if (cmd === 'deep_torpor' || cmd === 'torpor') {
        stopWalkthrough();
        setCardStep(record, Math.min(2, Math.max(0, record.steps.length - 1)));
      } else if (cmd === 'arousal') {
        stopWalkthrough();
        setCardStep(record, Math.max(0, record.steps.length - 1));
      }
      const after = [record.activeStep, record.mode, record.stage.dataset.sim, state.walkthroughCardId].join('|');
      setVoiceStatus(phaseChanged || before !== after ? `Applied: ${cmd}` : 'No diagram change');
    }

    async function handleVoiceOrExplainResult(data, fallbackParagraphId) {
      if (!data) return;
      if (data.action === 'control') {
        applyVoiceControl(data);
        return;
      }
      if (data.action === 'spawn_diagram' && data.diagram) {
        const diag = {
          ...data.diagram,
          paragraph_id: data.paragraph_id || data.diagram.paragraph_id || fallbackParagraphId || state.activeParagraphId,
        };
        await mountDiagrams([diag]);
        if (state.marginPx < MIN_MARGIN_PX) {
          state.drawerOpen = true;
          state.drawer.classList.add('hc-open');
        }
        setVoiceStatus(diag.term || 'Diagram added');
        return;
      }
      if (Array.isArray(data.diagrams) && data.diagrams.length > 0) {
        await mountDiagrams(data.diagrams);
        setVoiceStatus(`Added ${data.diagrams.length}`);
      }
    }

    async function sendVoiceTranscript(transcript) {
      const cleaned = String(transcript || '').trim();
      if (!state.prefs.voice || !cleaned) return;
      setVoiceStatus('Thinking…');
      try {
        const res = await chrome.runtime.sendMessage({
          type: 'HC_VOICE',
          payload: {
            transcript: cleaned,
            active_paragraph: getActiveParagraph(),
            existing_diagrams: getExistingDiagrams(),
          },
        });
        if (!res || !res.ok) {
          setVoiceStatus(res?.offline ? 'Server offline' : 'Voice error');
          return;
        }
        await handleVoiceOrExplainResult(res.data, state.activeParagraphId);
      } catch (_err) {
        setVoiceStatus('Voice error');
      }
    }

    function buildVoicePill(parent) {
      const box = document.createElement('div');
      box.className = 'hc-voice';
      box.classList.toggle('hc-hidden', !state.prefs.voice);

      const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition || null;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'hc-voice-btn';
      btn.setAttribute('data-listening', 'false');
      btn.setAttribute('aria-label', 'Voice push-to-talk');

      const dot = document.createElement('span');
      dot.className = 'hc-voice-dot';
      btn.appendChild(dot);

      const lbl = document.createElement('span');
      lbl.textContent = SpeechRec ? 'Ask' : 'Ask';
      btn.appendChild(lbl);
      box.appendChild(btn);

      const input = document.createElement('input');
      input.type = 'text';
      input.className = 'hc-voice-input';
      input.placeholder = SpeechRec ? 'Or type a question…' : 'Ask about this page…';
      input.addEventListener('keydown', async (e) => {
        if (!e.isTrusted) return;
        if (e.key === 'Enter' && input.value.trim()) {
          const q = input.value.trim();
          input.value = '';
          await sendVoiceTranscript(q);
        }
      });
      box.appendChild(input);

      const status = document.createElement('span');
      status.className = 'hc-voice-status';
      box.appendChild(status);

      if (SpeechRec) {
        btn.addEventListener('click', (event) => {
          if (!event.isTrusted) return;
          if (state.listening && state.recognition) {
            state.recognition.stop();
            return;
          }
          const rec = new SpeechRec();
          rec.lang = 'en-US';
          rec.interimResults = false;
          rec.maxAlternatives = 1;
          rec.onstart = () => {
            state.listening = true;
            btn.setAttribute('data-listening', 'true');
            lbl.textContent = 'Listening…';
            setVoiceStatus('');
          };
          rec.onresult = async (event) => {
            const transcript = event.results?.[0]?.[0]?.transcript || '';
            if (transcript) {
              setVoiceStatus(transcript);
              await sendVoiceTranscript(transcript);
            }
          };
          rec.onerror = () => {
            setVoiceStatus('Mic unavailable');
          };
          rec.onend = () => {
            state.listening = false;
            btn.setAttribute('data-listening', 'false');
            lbl.textContent = 'Ask';
          };
          state.recognition = rec;
          try {
            rec.start();
          } catch (_err) {
            setVoiceStatus('Mic blocked');
          }
        });
      } else {
        btn.addEventListener('click', () => input.focus());
      }

      parent.appendChild(box);
      state.voiceWrap = box;
      state.voiceBtn = btn;
      state.voiceLabel = lbl;
      state.voiceInput = input;
      state.voiceStatus = status;
    }

    function applyPrefs(prefs) {
      if (!prefs || typeof prefs !== 'object') return;
      if (typeof prefs.highlight === 'boolean') {
        state.prefs.highlight = prefs.highlight;
        if (!prefs.highlight) hideSelectionPill();
      }
      if (typeof prefs.voice === 'boolean') {
        state.prefs.voice = prefs.voice;
        if (state.voiceWrap) {
          state.voiceWrap.classList.toggle('hc-hidden', !prefs.voice);
        }
      }
    }

    /* ------------------------------------------------------------------ */
    /* Page analysis flow                                                  */
    /* ------------------------------------------------------------------ */

    async function illustratePage() {
      ensureHost();
      const marginPx = measureNegativeSpace();
      const paragraphs = extractParagraphs();
      setupIntersectionObserver();

      if (paragraphs.length === 0) {
        return { ok: false, error: 'No readable paragraphs detected on this page.' };
      }

      const res = await chrome.runtime.sendMessage({
        type: 'HC_ANALYZE_PAGE',
        payload: {
          paragraphs,
          margin_px: marginPx,
          max_slots: MAX_SLOTS,
        },
      });

      if (!res || !res.ok) {
        return {
          ok: false,
          error: res?.offline
            ? 'Local server offline. Run python3 server.py.'
            : (res?.error || 'Failed to analyze page.'),
        };
      }

      clearMarginalia();
      const diagrams = Array.isArray(res.data?.diagrams) ? res.data.diagrams : [];
      const count = await mountDiagrams(diagrams);
      return { ok: true, count, marginPx };
    }

    /* ------------------------------------------------------------------ */
    /* Initialization & event wiring                                       */
    /* ------------------------------------------------------------------ */

    async function loadInitialPrefs() {
      try {
        const stored = await chrome.storage.local.get(['hc_highlight_pill', 'hc_voice_pill']);
        applyPrefs({
          highlight: stored.hc_highlight_pill !== false,
          voice: stored.hc_voice_pill !== false,
        });
      } catch (_err) {
        // Default prefs remain enabled.
      }
    }

    await loadInitialPrefs();
    ensureHost();
    extractParagraphs();
    setupIntersectionObserver();

    window.addEventListener('scroll', scheduleLayout, { passive: true });
    window.addEventListener('resize', scheduleLayout, { passive: true });
    document.addEventListener('mouseup', onSelectionChange, { passive: true });
    document.addEventListener('keyup', onSelectionChange, { passive: true });
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) stopWalkthrough();
    });

    if (typeof ResizeObserver !== 'undefined' && state.articleEl) {
      state.resizeObserver = new ResizeObserver(() => scheduleLayout());
      state.resizeObserver.observe(state.articleEl);
    }

    chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
      (async () => {
        try {
          switch (message?.type) {
            case 'HC_PING':
              sendResponse({ ok: true, count: state.cards.size });
              break;
            case 'HC_ILLUSTRATE':
              sendResponse(await illustratePage());
              break;
            case 'HC_CLEAR':
              clearMarginalia();
              sendResponse({ ok: true });
              break;
            case 'HC_SET_PREFS':
              applyPrefs(message.prefs);
              sendResponse({ ok: true });
              break;
            default:
              sendResponse({ ok: false, error: `Unknown message: ${String(message?.type)}` });
          }
        } catch (error) {
          sendResponse({ ok: false, error: error?.message || 'Content script error' });
        }
      })();
      return true;
    });
  })();
}
