'use strict';

const STORAGE_KEYS = {
  highlightPill: 'hc_highlight_pill',
  voicePill: 'hc_voice_pill',
};

const RESTRICTED_PREFIXES = [
  'chrome://',
  'edge://',
  'about:',
  'chrome-extension://',
  'moz-extension://',
  'devtools://',
  'view-source:',
  'https://chrome.google.com/webstore',
  'https://chromewebstore.google.com',
];

function $(id) {
  return document.getElementById(id);
}

function setFeedback(text, kind = '') {
  const el = $('feedback');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'feedback' + (kind ? ` ${kind}` : '');
}

function setStatus(online, label, metaText) {
  const dot = $('statusDot');
  const text = $('statusLabel');
  const hint = $('offlineHint');
  const meta = $('backendMeta');
  if (dot) {
    dot.classList.remove('online', 'offline');
    dot.classList.add(online ? 'online' : 'offline');
  }
  if (text) text.textContent = label;
  if (meta) meta.textContent = metaText;
  if (hint) hint.classList.toggle('visible', !online);
}

function isRestrictedUrl(url) {
  if (!url) return false;
  const lower = url.toLowerCase();
  return RESTRICTED_PREFIXES.some((prefix) => lower.startsWith(prefix));
}

async function checkHealth() {
  try {
    const res = await chrome.runtime.sendMessage({ type: 'HC_HEALTH' });
    if (res && res.ok) {
      const { model, degraded } = res.data || {};
      setStatus(
        true,
        degraded ? 'Modal not configured' : 'Connected',
        degraded || (model ? `127.0.0.1:8765 · Modal model="${model}"` : '127.0.0.1:8765')
      );
      return true;
    }
    setStatus(false, 'Offline', 'Local server not reachable at 127.0.0.1:8765');
    return false;
  } catch (_error) {
    setStatus(false, 'Offline', 'Local server not reachable at 127.0.0.1:8765');
    return false;
  }
}

async function getActiveTab() {
  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  return tabs && tabs.length ? tabs[0] : null;
}

async function ensureContentScript(tabId) {
  try {
    const ping = await chrome.tabs.sendMessage(tabId, { type: 'HC_PING' });
    if (ping && ping.ok) return true;
  } catch (_error) {
    // Content script not injected yet; inject on-demand.
  }
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ['table_utils.js', 'diagram-controls.js', 'content.js'],
  });
  return true;
}

async function readPrefs() {
  const stored = await chrome.storage.local.get([
    STORAGE_KEYS.highlightPill,
    STORAGE_KEYS.voicePill,
  ]);
  return {
    highlight: stored[STORAGE_KEYS.highlightPill] !== false,
    voice: stored[STORAGE_KEYS.voicePill] !== false,
  };
}

async function syncPrefsToTab(tabId) {
  const prefs = await readPrefs();
  try {
    await chrome.tabs.sendMessage(tabId, { type: 'HC_SET_PREFS', prefs });
  } catch (_error) {
    // Content script may not be loaded on this tab yet.
  }
}

async function handleIllustrate() {
  const btn = $('illustrateBtn');
  if (btn) btn.disabled = true;
  setFeedback('Measuring negative space & analyzing page…');
  try {
    const online = await checkHealth();
    if (!online) {
      setFeedback('Start the local server with python3 server.py first.', 'err');
      return;
    }
    const tab = await getActiveTab();
    if (!tab || !tab.id) {
      setFeedback('No active tab found.', 'err');
      return;
    }
    if (isRestrictedUrl(tab.url)) {
      setFeedback('This browser page is restricted. Open an article tab.', 'err');
      return;
    }
    await ensureContentScript(tab.id);
    await syncPrefsToTab(tab.id);
    const response = await chrome.tabs.sendMessage(tab.id, { type: 'HC_ILLUSTRATE' });
    if (!response || !response.ok) {
      setFeedback(response?.error || 'Could not illustrate this page.', 'err');
      return;
    }
    const count = Number(response.count ?? 0);
    const marginPx = Number(response.marginPx ?? 0);
    const modeLabel = marginPx >= 280 ? `${marginPx}px margin` : 'compact drawer';
    setFeedback(
      count > 0
        ? `Placed ${count} diagram${count === 1 ? '' : 's'} (${modeLabel}).`
        : 'No high-leverage diagrams needed on this page.',
      'ok'
    );
  } catch (error) {
    setFeedback(error?.message || 'Illustration failed.', 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function handleClear() {
  const btn = $('clearBtn');
  if (btn) btn.disabled = true;
  setFeedback('Clearing marginalia…');
  try {
    const tab = await getActiveTab();
    if (!tab || !tab.id) {
      setFeedback('No active tab found.', 'err');
      return;
    }
    if (isRestrictedUrl(tab.url)) {
      setFeedback('This page is restricted.', 'err');
      return;
    }
    try {
      await chrome.tabs.sendMessage(tab.id, { type: 'HC_CLEAR' });
      setFeedback('Marginalia cleared.', 'ok');
    } catch (_error) {
      setFeedback('No active marginalia on this tab.', 'ok');
    }
  } catch (error) {
    setFeedback(error?.message || 'Clear failed.', 'err');
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function copyCommand() {
  const cmd = $('cmdText')?.textContent || 'python3 server.py';
  try {
    await navigator.clipboard.writeText(cmd);
    const btn = $('copyCmdBtn');
    if (btn) {
      const original = btn.textContent;
      btn.textContent = 'Copied';
      setTimeout(() => {
        btn.textContent = original;
      }, 1200);
    }
  } catch (_error) {
    setFeedback('Copy failed. Select the command manually.', 'err');
  }
}

async function init() {
  $('saveToken').addEventListener('click', async () => {
    const input = $('pairingToken');
    await chrome.storage.local.set({ hc_pairing_token: input.value.trim() });
    input.value = '';
    setFeedback('Pairing token saved', 'ok');
  });
  const prefs = await readPrefs();
  const highlightToggle = $('highlightToggle');
  const voiceToggle = $('voiceToggle');
  if (highlightToggle) highlightToggle.checked = prefs.highlight;
  if (voiceToggle) voiceToggle.checked = prefs.voice;

  await checkHealth();

  const illustrateBtn = $('illustrateBtn');
  const clearBtn = $('clearBtn');
  const copyBtn = $('copyCmdBtn');

  if (illustrateBtn) illustrateBtn.addEventListener('click', handleIllustrate);
  if (clearBtn) clearBtn.addEventListener('click', handleClear);
  if (copyBtn) copyBtn.addEventListener('click', copyCommand);

  if (highlightToggle) {
    highlightToggle.addEventListener('change', async (event) => {
      await chrome.storage.local.set({ [STORAGE_KEYS.highlightPill]: Boolean(event.target.checked) });
      const tab = await getActiveTab();
      if (tab?.id && !isRestrictedUrl(tab.url)) {
        await syncPrefsToTab(tab.id);
      }
    });
  }

  if (voiceToggle) {
    voiceToggle.addEventListener('change', async (event) => {
      await chrome.storage.local.set({ [STORAGE_KEYS.voicePill]: Boolean(event.target.checked) });
      const tab = await getActiveTab();
      if (tab?.id && !isRestrictedUrl(tab.url)) {
        await syncPrefsToTab(tab.id);
      }
    });
  }
}

document.addEventListener('DOMContentLoaded', () => {
  init();
});
