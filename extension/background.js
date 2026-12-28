'use strict';

const API_BASE = 'http://127.0.0.1:8765';

async function fetchWithTimeout(url, options = {}, timeoutMs = 45000) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const headers = new Headers(options.headers);
    if (options.method === 'POST') {
      const { hc_pairing_token: token } = await chrome.storage.local.get('hc_pairing_token');
      if (!token) throw new Error('Set the pairing token in the Honeycomb popup');
      headers.set('Authorization', `Bearer ${token}`);
    }
    const response = await fetch(url, {
      ...options,
      headers,
      signal: controller.signal,
    });
    if (!response.ok) {
      let detail = '';
      try {
        detail = (await response.text()).slice(0, 200);
      } catch (_err) {
        detail = '';
      }
      throw new Error(`HTTP ${response.status}${detail ? `: ${detail}` : ''}`);
    }
    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      return await response.json();
    }
    return await response.text();
  } finally {
    clearTimeout(timeoutId);
  }
}

function isOfflineError(error) {
  if (!error) return false;
  const name = error.name || '';
  const message = String(error.message || '');
  return (
    name === 'AbortError' ||
    name === 'TypeError' ||
    /Failed to fetch|NetworkError|Load failed|ECONNREFUSED|ERR_CONNECTION_REFUSED/i.test(message)
  );
}

async function handleHealth() {
  try {
    const data = await fetchWithTimeout(`${API_BASE}/api/health`, { method: 'GET' }, 5000);
    return { ok: true, data };
  } catch (error) {
    return {
      ok: false,
      error: error?.message || 'Health check failed',
      offline: isOfflineError(error),
    };
  }
}

async function handleAnalyzePage(payload) {
  try {
    const data = await fetchWithTimeout(
      `${API_BASE}/api/analyze-page`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload ?? {}),
      },
      45000
    );
    return { ok: true, data };
  } catch (error) {
    return {
      ok: false,
      error: error?.message || 'Analyze request failed',
      offline: isOfflineError(error),
    };
  }
}

async function handleVoice(payload) {
  try {
    const data = await fetchWithTimeout(
      `${API_BASE}/api/voice`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload ?? {}),
      },
      45000
    );
    return { ok: true, data };
  } catch (error) {
    return {
      ok: false,
      error: error?.message || 'Voice request failed',
      offline: isOfflineError(error),
    };
  }
}

async function handleExplainSelection(payload) {
  const text = String(payload?.text ?? '').trim();
  const activeParagraph = payload?.active_paragraph ?? {
    id: payload?.paragraph_id || 'sel-0',
    text,
    top: 0,
    height: 120,
    in_viewport: true,
  };
  const voiceBody = {
    transcript: text ? `Explain visually: ${text}` : '',
    active_paragraph: activeParagraph,
    existing_diagrams: Array.isArray(payload?.existing_diagrams) ? payload.existing_diagrams : [],
  };

  try {
    const data = await fetchWithTimeout(
      `${API_BASE}/api/voice`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(voiceBody),
      },
      45000
    );
    return { ok: true, data };
  } catch (error) {
    if (isOfflineError(error)) {
      return {
        ok: false,
        error: error?.message || 'Explain request failed',
        offline: true,
      };
    }
    try {
      const sourceBlock = {
        id: activeParagraph?.id || 'sel-0',
        text: text || String(activeParagraph?.text || ''),
        top: Number(activeParagraph?.top || 0),
        height: Number(activeParagraph?.height || 120),
        in_viewport: true,
      };
      if (activeParagraph?.table && typeof activeParagraph.table === 'object') {
        sourceBlock.table = activeParagraph.table;
      }
      const analyzeBody = {
        paragraphs: [sourceBlock],
        margin_px: Number(payload?.margin_px || 360),
        max_slots: 1,
      };
      const fallback = await fetchWithTimeout(
        `${API_BASE}/api/analyze-page`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(analyzeBody),
        },
        45000
      );
      return { ok: true, data: fallback };
    } catch (fallbackError) {
      return {
        ok: false,
        error: fallbackError?.message || error?.message || 'Explain request failed',
        offline: isOfflineError(fallbackError),
      };
    }
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  (async () => {
    try {
      const type = message?.type;
      let result;
      switch (type) {
        case 'HC_HEALTH':
          result = await handleHealth();
          break;
        case 'HC_ANALYZE_PAGE':
          result = await handleAnalyzePage(message.payload);
          break;
        case 'HC_VOICE':
          result = await handleVoice(message.payload);
          break;
        case 'HC_EXPLAIN_SELECTION':
          result = await handleExplainSelection(message.payload);
          break;
        default:
          result = { ok: false, error: `Unknown message type: ${String(type)}`, offline: false };
      }
      sendResponse(result);
    } catch (error) {
      sendResponse({
        ok: false,
        error: error?.message || 'Unexpected background error',
        offline: isOfflineError(error),
      });
    }
  })();
  return true;
});
