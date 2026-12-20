/* Honeycomb Lens simple dock (P0).
 *
 * UMD module: `require('./lens_dock.js')` in Node, or a plain <script> in the
 * browser which exposes `globalThis.HoneycombLensDock`.
 *
 * Public entry point:
 *   createDock(host, dispatch, options?) -> { render, update, focus, dispose, element }
 *
 * The dock only presents state and dispatches user intents. It never captures
 * the screen, runs the engine, or owns request state. The host (integration
 * owner G) pushes session state through `render(state)` and answers every
 * action through `dispatch(action, payload)`.
 *
 * Dispatcher actions (exactly these):
 *   select, submit, explain_screen, draw, explain_drawing, tour, watch, stop,
 *   dismiss, clear
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.HoneycombLensDock = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var ACTIONS = [
    'select',
    'submit',
    'explain_screen',
    'draw',
    'explain_drawing',
    'tour',
    'watch',
    'stop',
    'dismiss',
    'clear'
  ];

  var TEXT = {
    circle: 'Circle to explain',
    readyPlaceholder: 'Ask about this screen…',
    answeredPlaceholder: 'Ask about this answer…',
    scopeScreen: 'This screen',
    selecting: 'Draw around what you want explained.',
    working: 'Explaining your selection…',
    drawing: 'Draw on the screen, then explain your drawing.',
    privacy:
      'Asking about this screen sends a screenshot to Fireworks. Circling sends only the selected region.',
    retryHint:
      'That circle was too small to explain. Draw around the part you want explained.',
    escapeRetryHint:
      'Selection cancelled. Circle again and draw around what you want explained.'
  };

  // Labels and shortcuts for the More menu (and the matching native menu F owns).
  var MENU = {
    explainScreen: { label: 'Explain screen', kbd: '⌘⇧H', aria: 'Meta+Shift+H' },
    draw: { label: 'Draw', kbd: '⌘⇧P', aria: 'Meta+Shift+P' },
    tour: { label: 'Guided tour', kbd: '⌘⇧A', aria: 'Meta+Shift+A' },
    watch: { label: 'Watch for changes', kbd: '', aria: '' },
    clear: { label: 'Clear all', kbd: '⌘⇧X', aria: 'Meta+Shift+X' },
    diagnostics: { label: 'Diagnostics', kbd: '', aria: '' }
  };

  // Live dock registry: at most one live dock per host and per document.
  var liveByHost = typeof WeakMap === 'function' ? new WeakMap() : null;
  var liveByDoc = typeof WeakMap === 'function' ? new WeakMap() : null;

  function isOn(value) {
    if (value === true) return true;
    if (value && typeof value === 'object') {
      if (value.active !== undefined) return !!value.active;
      if (value.on !== undefined) return !!value.on;
    }
    return false;
  }

  function answerText(answer) {
    if (!answer) return '';
    if (typeof answer === 'string') return answer;
    if (typeof answer.text === 'string') return answer.text;
    return '';
  }

  function subjectOf(state) {
    var s = state && state.subject;
    if (!s || typeof s !== 'object') return null;
    if (typeof s.label !== 'string' || !s.label.trim()) return null;
    return { id: s.id !== undefined && s.id !== null ? String(s.id) : null, label: s.label };
  }

  function drawingOf(state, status) {
    var d = state ? state.drawing : null;
    var active = isOn(d) || status === 'drawing';
    var hasInk = false;
    if (d && typeof d === 'object' && d.hasInk !== undefined) hasInk = !!d.hasInk;
    else if (state && state.hasInk !== undefined) hasInk = !!state.hasInk;
    return { active: active, hasInk: hasInk };
  }

  function createDock(host, dispatch, options) {
    if (!host) throw new Error('createDock: host element is required');
    if (typeof dispatch !== 'function') throw new Error('createDock: dispatch must be a function');
    options = options || {};

    var doc =
      host.ownerDocument ||
      (typeof document !== 'undefined' ? document : null) ||
      host;

    // Enforce "no two live docks": retire any previous dock on this host/doc.
    if (liveByHost && liveByHost.get(host)) liveByHost.get(host).dispose();
    if (liveByDoc && liveByDoc.get(doc)) liveByDoc.get(doc).dispose();

    var disposed = false;
    var send = dispatch;

    // Host-owned session state (pushed by render()).
    var hostState = {};
    // Dock-owned presentation state.
    var draft = '';
    var subjectDetached = false;
    var lastSubjectId = null;
    var privacyAck = false;
    var lastStableStatus = 'ready';
    var lastSubmit = null;
    // Exact work intent that was last dispatched (action + payload). "Try
    // again" re-dispatches THIS, so a failed scoped capture is retried with
    // its original authorized scope — it can never widen to a screen-wide
    // capture or reuse an unrelated previous submission.
    var lastIntent = null;
    var errorSig = '';
    var local = {
      statusOverride: null,
      menuOpen: false,
      diagOpen: false,
      retryHint: null
    };

    /* ------------------------------------------------------------------ */
    /* Minimal DOM helpers (work with a real DOM or a tiny test shim).     */
    /* ------------------------------------------------------------------ */

    function make(tag, attrs, text) {
      var node = doc.createElement(tag);
      if (attrs) {
        for (var k in attrs) {
          if (!Object.prototype.hasOwnProperty.call(attrs, k)) continue;
          var v = attrs[k];
          if (v === undefined || v === null || v === false) continue;
          if (k === 'class') node.className = v;
          else if (k === 'text') node.textContent = v;
          else node.setAttribute(k, v === true ? '' : String(v));
        }
      }
      if (text !== undefined && text !== null) node.textContent = text;
      return node;
    }

    function setHidden(node, hidden) {
      if (hidden) {
        node.hidden = true;
        node.setAttribute('hidden', '');
      } else {
        node.hidden = false;
        node.removeAttribute('hidden');
      }
    }

    function clearChildren(node) {
      while (node.firstChild) node.removeChild(node.firstChild);
    }

    function on(node, type, fn, capture) {
      node.addEventListener(type, fn, capture === true);
    }

    function focusEl(node) {
      if (!node || typeof node.focus !== 'function') return false;
      if (node.disabled) return false;
      node.focus();
      return true;
    }

    function containsNode(node, target) {
      if (!node || !target) return false;
      if (typeof node.contains === 'function') return node.contains(target);
      var n = target;
      while (n) {
        if (n === node) return true;
        n = n.parentNode;
      }
      return false;
    }

    /* ------------------------------------------------------------------ */
    /* Build the static skeleton once.                                     */
    /* ------------------------------------------------------------------ */

    var root = make('div', {
      id: 'hcSimpleDock',
      class: 'hc-simple-dock',
      role: 'region',
      'aria-label': 'Honeycomb Lens',
      'data-state': 'ready',
      'data-watch': 'off',
      'data-tour': 'off'
    });

    var row = make('div', {
      class: 'hc-simple-dock-row',
      role: 'group',
      'aria-label': 'Lens dock'
    });
    root.appendChild(row);

    // Capture scope label (This screen / active subject).
    var scopeWrap = make('span', {
      id: 'hcSimpleDockScope',
      class: 'hc-simple-dock-scope',
      'aria-live': 'polite'
    });
    var scopeLabel = make('span', { class: 'hc-simple-dock-scope-label' }, TEXT.scopeScreen);
    var scopeRemove = make('button', {
      id: 'hcSimpleDockScopeRemove',
      class: 'hc-simple-dock-scope-remove',
      type: 'button',
      'aria-label': 'Remove subject',
      title: 'Remove subject'
    }, '×');
    scopeWrap.appendChild(scopeLabel);
    scopeWrap.appendChild(scopeRemove);
    row.appendChild(scopeWrap);

    // Error / recovery block (lives in the dock row).
    var errorEl = make('div', {
      id: 'hcSimpleDockError',
      class: 'hc-simple-dock-error',
      role: 'alert'
    });
    var errorText = make('span', { class: 'hc-simple-dock-error-text' });
    var errorActions = make('span', { class: 'hc-simple-dock-error-actions' });
    errorEl.appendChild(errorText);
    errorEl.appendChild(errorActions);
    setHidden(errorEl, true);
    row.appendChild(errorEl);

    // Selection retry hint.
    var hintEl = make('span', {
      id: 'hcSimpleDockHint',
      class: 'hc-simple-dock-hint',
      role: 'status',
      'aria-live': 'polite'
    });
    setHidden(hintEl, true);
    row.appendChild(hintEl);

    // Ready / Answered section: primary circle, question field, arrow submit.
    var secReady = make('div', {
      class: 'hc-simple-dock-section',
      'data-section': 'ready'
    });
    var circleBtn = make('button', {
      id: 'hcSimpleDockCircle',
      class: 'hc-simple-dock-btn is-primary',
      type: 'button',
      title: 'Circle to explain (⌘⇧L)',
      'aria-keyshortcuts': 'Meta+Shift+L'
    }, TEXT.circle);
    var fieldWrap = make('div', { class: 'hc-simple-dock-field' });
    var input = make('input', {
      id: 'hcSimpleDockInput',
      class: 'hc-simple-dock-input',
      type: 'text',
      autocomplete: 'off',
      spellcheck: 'false',
      placeholder: TEXT.readyPlaceholder,
      'aria-label': 'Ask about this screen'
    });
    var submitBtn = make('button', {
      id: 'hcSimpleDockSubmit',
      class: 'hc-simple-dock-submit',
      type: 'button',
      'aria-label': 'Ask',
      title: 'Ask'
    }, '↑');
    fieldWrap.appendChild(input);
    fieldWrap.appendChild(submitBtn);
    secReady.appendChild(circleBtn);
    secReady.appendChild(fieldWrap);
    row.appendChild(secReady);

    // Selecting section.
    var secSelecting = make('div', {
      class: 'hc-simple-dock-section',
      'data-section': 'selecting'
    });
    var selectingMsg = make('span', { class: 'hc-simple-dock-message' }, TEXT.selecting);
    var cancelBtn = make('button', {
      id: 'hcSimpleDockCancel',
      class: 'hc-simple-dock-btn',
      type: 'button',
      'aria-label': 'Cancel selection'
    }, 'Cancel');
    secSelecting.appendChild(selectingMsg);
    secSelecting.appendChild(cancelBtn);
    setHidden(secSelecting, true);
    row.appendChild(secSelecting);

    // Working section.
    var secWorking = make('div', {
      class: 'hc-simple-dock-section',
      'data-section': 'working'
    });
    var workingMsg = make('span', {
      id: 'hcSimpleDockWorkingText',
      class: 'hc-simple-dock-message',
      role: 'status',
      'aria-live': 'polite'
    }, TEXT.working);
    var stopBtn = make('button', {
      id: 'hcSimpleDockStop',
      class: 'hc-simple-dock-btn is-stop',
      type: 'button',
      'aria-label': 'Stop explaining'
    }, 'Stop');
    secWorking.appendChild(workingMsg);
    secWorking.appendChild(stopBtn);
    setHidden(secWorking, true);
    row.appendChild(secWorking);

    // Drawing section (More -> Draw).
    var secDrawing = make('div', {
      class: 'hc-simple-dock-section',
      'data-section': 'drawing'
    });
    var drawingMsg = make('span', { class: 'hc-simple-dock-message' }, TEXT.drawing);
    var explainDrawingBtn = make('button', {
      id: 'hcSimpleDockExplainDrawing',
      class: 'hc-simple-dock-btn is-primary',
      type: 'button',
      'aria-label': 'Explain drawing'
    }, 'Explain drawing');
    var doneBtn = make('button', {
      id: 'hcSimpleDockDone',
      class: 'hc-simple-dock-btn',
      type: 'button',
      'aria-label': 'Done drawing'
    }, 'Done');
    secDrawing.appendChild(drawingMsg);
    secDrawing.appendChild(explainDrawingBtn);
    secDrawing.appendChild(doneBtn);
    setHidden(secDrawing, true);
    row.appendChild(secDrawing);

    // Optional answer helpers (only shown when the host says they help).
    var suggestionsWrap = make('span', { class: 'hc-simple-dock-suggestions' });
    var tryExampleBtn = make('button', {
      id: 'hcSimpleDockTryExample',
      class: 'hc-simple-dock-btn',
      type: 'button'
    }, 'Try an example');
    var stepThroughBtn = make('button', {
      id: 'hcSimpleDockStepThrough',
      class: 'hc-simple-dock-btn',
      type: 'button'
    }, 'Step through');
    suggestionsWrap.appendChild(tryExampleBtn);
    suggestionsWrap.appendChild(stepThroughBtn);
    setHidden(tryExampleBtn, true);
    setHidden(stepThroughBtn, true);
    row.appendChild(suggestionsWrap);

    // Ongoing activity chips: visible even when More is closed.
    var activityWrap = make('span', { class: 'hc-simple-dock-activity' });
    var watchChip = make('span', {
      id: 'hcSimpleDockWatch',
      class: 'hc-simple-dock-chip is-watch'
    });
    var watchText = make('span', { class: 'hc-simple-dock-chip-text' }, 'Watching · ');
    var watchStop = make('button', {
      id: 'hcSimpleDockWatchStop',
      class: 'hc-simple-dock-chip-stop',
      type: 'button',
      'aria-label': 'Stop watching'
    }, 'Stop');
    watchChip.appendChild(watchText);
    watchChip.appendChild(watchStop);
    setHidden(watchChip, true);

    var tourChip = make('span', {
      id: 'hcSimpleDockTour',
      class: 'hc-simple-dock-chip is-tour'
    });
    var tourText = make('span', { class: 'hc-simple-dock-chip-text' }, 'Tour active · ');
    var tourStop = make('button', {
      id: 'hcSimpleDockTourStop',
      class: 'hc-simple-dock-chip-stop',
      type: 'button',
      'aria-label': 'Stop tour'
    }, 'Stop tour');
    tourChip.appendChild(tourText);
    tourChip.appendChild(tourStop);
    setHidden(tourChip, true);

    activityWrap.appendChild(watchChip);
    activityWrap.appendChild(tourChip);
    row.appendChild(activityWrap);

    var moreBtn = make('button', {
      id: 'hcSimpleDockMore',
      class: 'hc-simple-dock-btn is-icon',
      type: 'button',
      'aria-label': 'More options',
      'aria-haspopup': 'menu',
      'aria-expanded': 'false',
      'aria-controls': 'hcSimpleDockMenu'
    }, '•••');
    row.appendChild(moreBtn);

    var dismissBtn = make('button', {
      id: 'hcSimpleDockDismiss',
      class: 'hc-simple-dock-btn is-icon',
      type: 'button',
      'aria-label': 'Dismiss answer',
      title: 'Dismiss answer'
    }, '×');
    setHidden(dismissBtn, true);
    row.appendChild(dismissBtn);

    // More menu.
    var menu = make('div', {
      id: 'hcSimpleDockMenu',
      class: 'hc-simple-dock-menu',
      role: 'menu',
      'aria-label': 'More actions'
    });

    function makeMenuItem(id, def, role) {
      var item = make('button', {
        id: id,
        class: 'hc-simple-dock-menu-item',
        type: 'button',
        role: role || 'menuitem'
      });
      if (def.aria) item.setAttribute('aria-keyshortcuts', def.aria);
      var check = make('span', { class: 'hc-simple-dock-menu-check', 'aria-hidden': 'true' }, '✓');
      setHidden(check, true);
      var label = make('span', { class: 'hc-simple-dock-menu-label' }, def.label);
      item.appendChild(check);
      item.appendChild(label);
      var kbd = null;
      if (def.kbd) {
        kbd = make('kbd', { class: 'hc-simple-dock-kbd' }, def.kbd);
        item.appendChild(kbd);
      }
      return { el: item, label: label, kbd: kbd, check: check };
    }

    var itemExplainScreen = makeMenuItem('hcSimpleDockMenuExplainScreen', MENU.explainScreen);
    var itemDraw = makeMenuItem('hcSimpleDockMenuDraw', MENU.draw);
    var itemTour = makeMenuItem('hcSimpleDockMenuTour', MENU.tour, 'menuitemcheckbox');
    itemTour.el.setAttribute('aria-checked', 'false');
    var itemWatch = makeMenuItem('hcSimpleDockMenuWatch', MENU.watch, 'menuitemcheckbox');
    itemWatch.el.setAttribute('aria-checked', 'false');
    var itemClear = makeMenuItem('hcSimpleDockMenuClear', MENU.clear);
    var menuSep = make('div', { class: 'hc-simple-dock-menu-sep', role: 'separator' });
    var itemDiagnostics = makeMenuItem('hcSimpleDockMenuDiagnostics', MENU.diagnostics);
    itemDiagnostics.el.setAttribute('aria-expanded', 'false');
    itemDiagnostics.el.setAttribute('aria-controls', 'hcSimpleDockDiag');

    menu.appendChild(itemExplainScreen.el);
    menu.appendChild(itemDraw.el);
    menu.appendChild(itemTour.el);
    menu.appendChild(itemWatch.el);
    menu.appendChild(itemClear.el);
    menu.appendChild(menuSep);
    menu.appendChild(itemDiagnostics.el);
    setHidden(menu, true);
    root.appendChild(menu);

    // Diagnostics panel (hidden by default, lives in More -> Diagnostics).
    var diag = make('div', {
      id: 'hcSimpleDockDiag',
      class: 'hc-simple-dock-diag',
      role: 'region',
      'aria-label': 'Diagnostics'
    });
    var diagTitle = make('div', { class: 'hc-simple-dock-diag-title' }, 'Diagnostics');
    var diagUsage = make('div', { id: 'hcSimpleDockUsage', class: 'hc-simple-dock-chips' });
    var diagModelsRow = make('div', { class: 'hc-simple-dock-diag-row' });
    diagModelsRow.appendChild(make('span', { class: 'hc-simple-dock-diag-label' }, 'Models'));
    var diagModels = make('span', { id: 'hcSimpleDockDiagModels', class: 'hc-simple-dock-chips' });
    diagModelsRow.appendChild(diagModels);
    var diagAgentsRow = make('div', { class: 'hc-simple-dock-diag-row' });
    diagAgentsRow.appendChild(make('span', { class: 'hc-simple-dock-diag-label' }, 'Agents'));
    var diagAgents = make('span', { id: 'hcSimpleDockDiagAgents', class: 'hc-simple-dock-chips' });
    diagAgentsRow.appendChild(diagAgents);
    var diagTimingsRow = make('div', { class: 'hc-simple-dock-diag-row' });
    diagTimingsRow.appendChild(make('span', { class: 'hc-simple-dock-diag-label' }, 'Timings'));
    var diagTimings = make('span', { id: 'hcSimpleDockDiagTimings', class: 'hc-simple-dock-chips' });
    diagTimingsRow.appendChild(diagTimings);
    var rigRow = make('div', { class: 'hc-simple-dock-diag-row' });
    rigRow.appendChild(make('span', { class: 'hc-simple-dock-diag-label' }, '3D rig'));
    var rigSlot = make('div', {
      id: 'hcSimpleDockRig',
      class: 'hc-simple-dock-rig',
      'data-hc-rig-slot': 'true'
    });
    rigRow.appendChild(rigSlot);
    diag.appendChild(diagTitle);
    diag.appendChild(diagUsage);
    diag.appendChild(diagModelsRow);
    diag.appendChild(diagAgentsRow);
    diag.appendChild(diagTimingsRow);
    diag.appendChild(rigRow);
    setHidden(diag, true);
    root.appendChild(diag);

    // First-use privacy note.
    var privacyEl = make('div', {
      id: 'hcSimpleDockPrivacy',
      class: 'hc-simple-dock-privacy',
      role: 'note'
    }, TEXT.privacy);
    setHidden(privacyEl, true);
    root.appendChild(privacyEl);

    host.appendChild(root);

    /* ------------------------------------------------------------------ */
    /* State derivation.                                                   */
    /* ------------------------------------------------------------------ */

    function effectiveStatus() {
      if (local.statusOverride) return local.statusOverride;
      if (hostState.status) return hostState.status;
      if (isOn(hostState.drawing)) return 'drawing';
      return 'ready';
    }

    function activeSubject(status) {
      if (status !== 'answered' || subjectDetached) return null;
      return subjectOf(hostState);
    }

    function watchActive() {
      return isOn(hostState.watch);
    }

    function tourActive() {
      return isOn(hostState.tour);
    }

    function canClear(status) {
      if (hostState.canClear === true) return true;
      if (hostState.canClear === false) return false;
      return (
        status !== 'ready' ||
        !!subjectOf(hostState) ||
        watchActive() ||
        tourActive() ||
        isOn(hostState.drawing) ||
        hostState.hasContent === true ||
        !!hostState.answer ||
        !!hostState.error
      );
    }

    /* ------------------------------------------------------------------ */
    /* Rendering.                                                          */
    /* ------------------------------------------------------------------ */

    function renderDiagnostics() {
      clearChildren(diagModels);
      clearChildren(diagAgents);
      clearChildren(diagTimings);
      var d = hostState.diagnostics || {};
      var canvas = Number.isInteger(d.modelRequests);
      diagTitle.textContent = canvas ? 'This answer' : 'Diagnostics';
      setHidden(diagAgentsRow, canvas);
      setHidden(diagModelsRow, canvas && d.modelRequests === 0);
      setHidden(rigRow, canvas);
      setHidden(diagUsage, !canvas);
      clearChildren(diagUsage);
      if (canvas) {
        var chip = function (value) {
          diagUsage.appendChild(make('span', { class: 'hc-simple-dock-chip is-diag' }, value));
        };
        chip(d.modelRequests + (d.modelRequests === 1 ? ' model request' : ' model requests'));
        if (d.modelRequests === 0) {
          chip('Answered locally');
        } else if (Number.isInteger(d.inputTokens) && Number.isInteger(d.outputTokens)) {
          chip(d.inputTokens.toLocaleString('en-US') + ' input tokens');
          chip(d.outputTokens.toLocaleString('en-US') + ' output tokens');
        } else {
          chip(Number.isInteger(d.totalTokens) ? d.totalTokens.toLocaleString('en-US') + ' tokens' : 'Token count unavailable');
        }
        if (d.localInteractions > 0) {
          chip(d.localInteractions + (d.localInteractions === 1 ? ' local interaction' : ' local interactions'));
        }
      }

      var models = Array.isArray(d.models) ? d.models : [];
      models.forEach(function (m) {
        var name = typeof m === 'string' ? m : (m && (m.name || m.id || m.model)) || '';
        if (!name) return;
        diagModels.appendChild(make('span', { class: 'hc-simple-dock-chip is-diag' }, String(name)));
      });

      var agents = d.agents;
      if (typeof agents === 'number') {
        diagAgents.appendChild(
          make('span', { class: 'hc-simple-dock-chip is-diag' }, agents + ' agents')
        );
      } else if (Array.isArray(agents)) {
        diagAgents.appendChild(
          make('span', { class: 'hc-simple-dock-chip is-diag' }, agents.length + ' agents')
        );
        agents.forEach(function (a) {
          if (!a) return;
          var name = typeof a === 'string' ? a : a.label || a.id || a.name || '';
          if (!name) return;
          var status = a && a.status ? ' · ' + a.status : '';
          diagAgents.appendChild(
            make('span', { class: 'hc-simple-dock-chip is-diag' }, String(name) + status)
          );
        });
      }

      var timings = Array.isArray(d.timings) ? d.timings : [];
      timings.forEach(function (t) {
        if (t === null || t === undefined) return;
        var text;
        if (typeof t === 'string') text = t;
        else if (typeof t.ms === 'number') text = (t.label || 'time') + ' ' + t.ms + ' ms';
        else text = String(t.label || t.name || '');
        if (!text) return;
        diagTimings.appendChild(make('span', { class: 'hc-simple-dock-chip is-diag' }, text));
      });
    }

    // The retry recovery re-dispatches the exact original intent. A failed
    // region/drawing capture is retried as a scoped re-capture (submit with
    // scope 'region' — the host re-runs captureRegion), a failed screen
    // request as explain_screen/submit-scope-screen, a follow-up as submit
    // scope 'answer'. Never a silent widening to a screen-wide capture.
    function retrySpec() {
      if (lastIntent) {
        if (lastIntent.action === 'select') {
          return {
            label: 'Try again',
            action: 'submit',
            payload: {
              question: (lastIntent.payload && lastIntent.payload.question) || draft.trim(),
              scope: 'region',
              subjectId: null
            }
          };
        }
        return { label: 'Try again', action: lastIntent.action, payload: lastIntent.payload };
      }
      return {
        label: 'Try again',
        action: 'submit',
        payload: lastSubmit || { question: draft.trim(), scope: 'screen', subjectId: null }
      };
    }

    function renderError() {
      var err = hostState.error;
      if (!err) {
        if (errorSig !== '') {
          errorSig = '';
          clearChildren(errorActions);
        }
        setHidden(errorEl, true);
        return;
      }
      var message = typeof err === 'string' ? err : err.message || 'Something went wrong.';
      var recovery =
        err && typeof err === 'object' && Array.isArray(err.recovery) ? err.recovery : [];
      var usesDraft = recovery.some(function (t) {
        return t === 'selection' || t === 'circle' || t === 'retry';
      });
      var sig =
        message +
        '|' +
        recovery.join(',') +
        '|' +
        (lastSubmit ? JSON.stringify(lastSubmit) : '') +
        '|' +
        (lastIntent ? JSON.stringify(lastIntent) : '') +
        '|' +
        (usesDraft ? draft.trim() : '');
      if (sig !== errorSig) {
        errorSig = sig;
        errorText.textContent = message;
        clearChildren(errorActions);
        recovery.forEach(function (token) {
          var spec = null;
          if (token === 'selection' || token === 'circle') {
            spec = { label: 'Circle again', action: 'select', payload: { question: draft.trim() } };
          } else if (token === 'screen') {
            spec = { label: 'Ask about this screen', action: 'explain_screen', payload: { scope: 'screen' } };
          } else if (token === 'retry') {
            spec = retrySpec();
          }
          if (!spec) return;
          var b = make('button', {
            class: 'hc-simple-dock-btn hc-simple-dock-recovery',
            type: 'button',
            'aria-label': spec.label
          }, spec.label);
          on(b, 'click', function () {
            local.menuOpen = false;
            local.diagOpen = false;
            local.retryHint = null;
            if (spec.action === 'select') {
              lastStableStatus = effectiveStatus() === 'answered' ? 'answered' : lastStableStatus;
              local.statusOverride = 'selecting';
            } else if (spec.action === 'submit' || spec.action === 'explain_drawing' || spec.action === 'explain_screen') {
              local.statusOverride = 'working';
            }
            send(spec.action, spec.payload);
            update();
            if (spec.action === 'select') focusEl(cancelBtn);
          });
          errorActions.appendChild(b);
        });
      } else {
        errorText.textContent = message;
      }
      setHidden(errorEl, false);
    }

    function update() {
      var status = effectiveStatus();
      var subject = activeSubject(status);
      var watch = watchActive();
      var tour = tourActive();
      var drawing = drawingOf(hostState, status);
      var answered = status === 'answered';
      var answeredWithSubject = answered && !!subject;

      root.setAttribute('data-state', status);
      root.setAttribute('data-watch', watch ? 'on' : 'off');
      root.setAttribute('data-tour', tour ? 'on' : 'off');

      // Scope label: visible while idle / answered, including with a draft.
      var showScope = status === 'ready' || answered;
      setHidden(scopeWrap, !showScope);
      if (subject) {
        scopeLabel.textContent = subject.label;
        setHidden(scopeRemove, false);
        scopeRemove.setAttribute('aria-label', 'Remove subject ' + subject.label);
        scopeWrap.setAttribute('aria-label', 'Active subject: ' + subject.label);
        scopeWrap.className = 'hc-simple-dock-scope is-subject';
      } else {
        scopeLabel.textContent = TEXT.scopeScreen;
        setHidden(scopeRemove, true);
        scopeWrap.setAttribute('aria-label', 'Capture scope: ' + TEXT.scopeScreen);
        scopeWrap.className = 'hc-simple-dock-scope';
      }

      // Sections: only the active row is visible.
      setHidden(secReady, !(status === 'ready' || answered));
      setHidden(secSelecting, status !== 'selecting');
      setHidden(secWorking, status !== 'working');
      setHidden(secDrawing, status !== 'drawing');

      // Question field (labeled) + arrow submit.
      var placeholder = answeredWithSubject ? TEXT.answeredPlaceholder : TEXT.readyPlaceholder;
      if (input.placeholder !== placeholder) input.placeholder = placeholder;
      input.setAttribute('placeholder', placeholder);
      input.setAttribute(
        'aria-label',
        answeredWithSubject ? 'Ask about this answer' : 'Ask about this screen'
      );
      if (input.value !== draft) input.value = draft;
      var canSubmit = draft.trim().length > 0;
      submitBtn.disabled = !canSubmit;
      submitBtn.setAttribute('aria-disabled', canSubmit ? 'false' : 'true');

      // Working: first useful answer replaces the waiting message; Stop stays.
      var partial = answerText(hostState.answer);
      var workingText =
        status === 'working' && partial
          ? partial
          : hostState.waitingMessage || TEXT.working;
      if (workingMsg.textContent !== workingText) workingMsg.textContent = workingText;

      // Drawing: submission disabled for empty ink.
      var canExplainDrawing = drawing.hasInk;
      explainDrawingBtn.disabled = !canExplainDrawing;
      explainDrawingBtn.setAttribute('aria-disabled', canExplainDrawing ? 'false' : 'true');

      // Optional helpers only when the host says they help.
      var sug = hostState.suggestions || {};
      setHidden(tryExampleBtn, !(answered && sug.tryExample === true));
      setHidden(stepThroughBtn, !(answered && sug.stepThrough === true));

      // Dismiss closes the current answer.
      setHidden(dismissBtn, !answered);

      // More is available at rest, on an answer, and while drawing.
      var moreVisible = status === 'ready' || answered || status === 'drawing';
      setHidden(moreBtn, !moreVisible);
      if (!moreVisible && local.menuOpen) {
        local.menuOpen = false;
        local.diagOpen = false;
      }
      moreBtn.setAttribute('aria-expanded', local.menuOpen ? 'true' : 'false');
      setHidden(menu, !local.menuOpen);

      // Ongoing activity stays visible even when More is closed.
      setHidden(watchChip, !watch);
      setHidden(tourChip, !tour);
      setHidden(activityWrap, !(watch || tour));

      // Menu item state.
      setHidden(itemWatch.check, !watch);
      itemWatch.el.setAttribute('aria-checked', watch ? 'true' : 'false');
      setHidden(itemTour.check, !tour);
      itemTour.el.setAttribute('aria-checked', tour ? 'true' : 'false');
      var clearOk = canClear(status);
      itemClear.el.disabled = !clearOk;
      itemClear.el.setAttribute('aria-disabled', clearOk ? 'false' : 'true');

      // Diagnostics stays hidden by default; only More -> Diagnostics opens it.
      var diagOpen = local.menuOpen && local.diagOpen;
      setHidden(diag, !diagOpen);
      itemDiagnostics.el.setAttribute('aria-expanded', diagOpen ? 'true' : 'false');
      if (diagOpen) renderDiagnostics();

      // Errors, hints, privacy.
      renderError();

      var hint = local.retryHint || hostState.retryHint || '';
      if (typeof hint === 'string' && hint) {
        hintEl.textContent = hint;
        setHidden(hintEl, false);
      } else {
        hintEl.textContent = '';
        setHidden(hintEl, true);
      }

      var firstUse = hostState.firstUse === undefined ? !privacyAck : hostState.firstUse && !privacyAck;
      setHidden(privacyEl, !(firstUse && status === 'ready'));
    }

    /* ------------------------------------------------------------------ */
    /* Actions (all go through the shared dispatcher).                     */
    /* ------------------------------------------------------------------ */

    function closeMenu(restoreFocus) {
      var wasOpen = local.menuOpen;
      local.menuOpen = false;
      local.diagOpen = false;
      update();
      if (wasOpen && restoreFocus) focusEl(moreBtn);
    }

    function openMenu() {
      local.menuOpen = true;
      update();
      focusEl(itemExplainScreen.el);
    }

    function doSelect() {
      var question = draft.trim();
      if (!local.statusOverride) {
        var cur = effectiveStatus();
        if (cur === 'ready' || cur === 'answered') lastStableStatus = cur;
      }
      local.statusOverride = 'selecting';
      local.retryHint = null;
      local.menuOpen = false;
      local.diagOpen = false;
      privacyAck = true;
      lastIntent = { action: 'select', payload: { question: question } };
      send('select', { question: question });
      update();
      focusEl(cancelBtn);
    }

    function cancelSelection(fromEscape) {
      send('stop', { target: 'selection' });
      local.statusOverride = lastStableStatus;
      if (fromEscape) local.retryHint = TEXT.escapeRetryHint;
      update();
      if (lastStableStatus === 'answered') focusEl(input);
      else focusEl(circleBtn);
    }

    function doSubmit() {
      var question = draft.trim();
      if (!question) return;
      var status = effectiveStatus();
      var subject = activeSubject(status);
      var payload =
        status === 'answered' && subject
          ? { question: question, scope: 'answer', subjectId: subject.id }
          : { question: question, scope: 'screen', subjectId: null };
      lastSubmit = payload;
      lastIntent = { action: 'submit', payload: payload };
      privacyAck = true;
      local.retryHint = null;
      local.menuOpen = false;
      local.diagOpen = false;
      local.statusOverride = 'working';
      draft = '';
      send('submit', payload);
      update();
    }

    function stopWorking() {
      send('stop', { target: 'working' });
      local.statusOverride = lastStableStatus;
      update();
    }

    function doExplainDrawing() {
      var drawing = drawingOf(hostState, effectiveStatus());
      if (!drawing.active || !drawing.hasInk) return;
      var payload = { question: draft.trim(), scope: 'drawing' };
      lastSubmit = payload;
      lastIntent = { action: 'explain_drawing', payload: payload };
      privacyAck = true;
      local.retryHint = null;
      local.menuOpen = false;
      local.diagOpen = false;
      local.statusOverride = 'working';
      draft = '';
      send('explain_drawing', payload);
      update();
    }

    function doExplainScreen() {
      closeMenu(false);
      lastIntent = { action: 'explain_screen', payload: { scope: 'screen' } };
      send('explain_screen', { scope: 'screen' });
    }

    function removeSubject() {
      var subject = subjectOf(hostState);
      if (!subject) return;
      subjectDetached = true;
      send('dismiss', { target: 'subject', subjectId: subject.id });
      update();
      focusEl(input);
    }

    function dismissAnswer() {
      var subject = subjectOf(hostState);
      send('dismiss', { target: 'answer', subjectId: subject ? subject.id : null });
      subjectDetached = false;
      // The dismissed answer's intent is no longer retryable.
      lastSubmit = null;
      lastIntent = null;
      local.statusOverride = 'ready';
      local.retryHint = null;
      local.menuOpen = false;
      local.diagOpen = false;
      update();
    }

    function clearAll() {
      send('clear', {});
      draft = '';
      subjectDetached = false;
      lastSubmit = null;
      lastIntent = null;
      lastStableStatus = 'ready';
      local.statusOverride = 'ready';
      local.retryHint = null;
      local.menuOpen = false;
      local.diagOpen = false;
      errorSig = '';
      update();
      focusEl(circleBtn);
    }

    function toggleWatch() {
      if (watchActive()) send('stop', { target: 'watch' });
      else send('watch', {});
      closeMenu(false);
    }

    function toggleTour() {
      if (tourActive()) send('stop', { target: 'tour' });
      else send('tour', {});
      closeMenu(false);
    }

    function startDraw() {
      local.menuOpen = false;
      local.diagOpen = false;
      local.retryHint = null;
      local.statusOverride = 'drawing';
      privacyAck = true;
      send('draw', { question: draft.trim() });
      update();
    }

    /* ------------------------------------------------------------------ */
    /* Event wiring.                                                       */
    /* ------------------------------------------------------------------ */

    on(circleBtn, 'click', doSelect);
    on(cancelBtn, 'click', function () {
      cancelSelection(false);
    });
    on(stopBtn, 'click', stopWorking);
    on(explainDrawingBtn, 'click', doExplainDrawing);
    on(doneBtn, 'click', function () {
      send('stop', { target: 'drawing' });
      local.statusOverride = lastStableStatus;
      update();
      focusEl(moreBtn);
    });
    on(scopeRemove, 'click', removeSubject);
    on(dismissBtn, 'click', dismissAnswer);
    on(submitBtn, 'click', doSubmit);
    on(tryExampleBtn, 'click', function () {
      var subject = activeSubject(effectiveStatus());
      if (!subject) return;
      var payload = {
        question: 'Try an example',
        scope: 'answer',
        subjectId: subject.id,
        suggestion: 'try_example'
      };
      send('submit', payload);
    });
    on(stepThroughBtn, 'click', function () {
      var subject = activeSubject(effectiveStatus());
      if (!subject) return;
      var payload = {
        question: 'Step through',
        scope: 'answer',
        subjectId: subject.id,
        suggestion: 'step_through'
      };
      send('submit', payload);
    });
    on(watchStop, 'click', function () {
      send('stop', { target: 'watch' });
    });
    on(tourStop, 'click', function () {
      send('stop', { target: 'tour' });
    });
    on(moreBtn, 'click', function () {
      if (local.menuOpen) closeMenu(false);
      else openMenu();
    });

    on(itemExplainScreen.el, 'click', doExplainScreen);
    on(itemDraw.el, 'click', startDraw);
    on(itemTour.el, 'click', toggleTour);
    on(itemWatch.el, 'click', toggleWatch);
    on(itemClear.el, 'click', function () {
      if (itemClear.el.disabled) return;
      clearAll();
    });
    on(itemDiagnostics.el, 'click', function () {
      local.diagOpen = !local.diagOpen;
      update();
    });

    on(input, 'input', function () {
      draft = input.value;
      local.retryHint = null;
      update();
    });
    on(input, 'keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        if (typeof e.stopPropagation === 'function') e.stopPropagation();
        doSubmit();
      }
    });

    function shortcutAction(e) {
      if (!(e.metaKey || e.ctrlKey) || !e.shiftKey || e.altKey) return null;
      var key = String(e.key || '').toLowerCase();
      var code = String(e.code || '');
      if (key === 'h' || code === 'KeyH') return 'explain_screen';
      if (key === 'p' || code === 'KeyP') return 'draw';
      if (key === 'a' || code === 'KeyA') return 'tour';
      if (key === 'x' || code === 'KeyX') return 'clear';
      if (key === 'l' || code === 'KeyL') return 'select';
      return null;
    }

    function menuItems() {
      return [
        itemExplainScreen.el,
        itemDraw.el,
        itemTour.el,
        itemWatch.el,
        itemClear.el,
        itemDiagnostics.el
      ];
    }

    function moveMenuFocus(delta) {
      var items = menuItems().filter(function (n) {
        return !n.disabled;
      });
      if (!items.length) return;
      var idx = -1;
      for (var i = 0; i < items.length; i++) {
        if (items[i] === doc.activeElement) idx = i;
      }
      var next = idx < 0 ? 0 : (idx + delta + items.length) % items.length;
      focusEl(items[next]);
    }

    function onKeyDown(e) {
      if (disposed) return;
      var key = e.key;

      if (key === 'Escape') {
        // Innermost-out: diagnostics -> menu -> gesture -> mode.
        if (local.menuOpen) {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          if (local.diagOpen) {
            local.diagOpen = false;
            update();
          } else {
            closeMenu(true);
          }
          return;
        }
        var status = effectiveStatus();
        if (status === 'selecting') {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          cancelSelection(true);
          return;
        }
        if (status === 'drawing') {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          send('stop', { target: 'drawing' });
          local.statusOverride = lastStableStatus;
          update();
          return;
        }
        if (status === 'working') {
          if (typeof e.preventDefault === 'function') e.preventDefault();
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          stopWorking();
          return;
        }
        // Idle: never intercept Escape.
        return;
      }

      if (local.menuOpen && (key === 'ArrowDown' || key === 'ArrowUp')) {
        if (typeof e.preventDefault === 'function') e.preventDefault();
        moveMenuFocus(key === 'ArrowDown' ? 1 : -1);
        return;
      }

      if (options.shortcuts === false) return;
      var action = shortcutAction(e);
      if (!action) return;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      if (action === 'explain_screen') {
        doExplainScreen();
      } else if (action === 'draw') {
        startDraw();
      } else if (action === 'tour') {
        if (tourActive()) send('stop', { target: 'tour' });
        else send('tour', {});
        closeMenu(false);
      } else if (action === 'clear') {
        clearAll();
      } else if (action === 'select') {
        doSelect();
      }
    }

    function onDocClick(e) {
      if (disposed || !local.menuOpen) return;
      if (containsNode(root, e.target)) return;
      closeMenu(false);
    }

    if (doc && typeof doc.addEventListener === 'function') {
      doc.addEventListener('keydown', onKeyDown);
      doc.addEventListener('click', onDocClick, true);
    }

    /* ------------------------------------------------------------------ */
    /* Public API.                                                         */
    /* ------------------------------------------------------------------ */

    function render(state) {
      if (disposed) return;
      var prevStatus = effectiveStatus();
      if (state && typeof state === 'object') {
        hostState = Object.assign({}, hostState, state);
      }
      local.statusOverride = null;
      var nextStatus = effectiveStatus();

      // A capture that completed consumes the draft that was sent with it.
      if (
        (prevStatus === 'selecting' || prevStatus === 'drawing') &&
        (nextStatus === 'working' || nextStatus === 'answered')
      ) {
        draft = '';
        local.retryHint = null;
      }
      if (nextStatus === 'selecting' || nextStatus === 'working') local.retryHint = null;
      if (nextStatus === 'ready' || nextStatus === 'answered') lastStableStatus = nextStatus;

      // A new subject starts attached; a cleared subject detaches.
      var subject = subjectOf(hostState);
      var sid = subject ? subject.id : null;
      if (sid !== lastSubjectId) {
        lastSubjectId = sid;
        subjectDetached = false;
      }
      if (nextStatus !== 'answered') subjectDetached = false;

      // Menu cannot stay open across a mode change.
      if (nextStatus === 'selecting' || nextStatus === 'working') {
        local.menuOpen = false;
        local.diagOpen = false;
      }

      update();

      if (prevStatus !== 'selecting' && nextStatus === 'selecting') focusEl(cancelBtn);
    }

    function focus() {
      if (disposed) return false;
      var status = effectiveStatus();
      if (status === 'selecting') return focusEl(cancelBtn);
      if (status === 'working') return focusEl(stopBtn);
      if (status === 'drawing') {
        return focusEl(explainDrawingBtn.disabled ? doneBtn : explainDrawingBtn);
      }
      return focusEl(input);
    }

    function dispose() {
      if (disposed) return;
      disposed = true;
      if (doc && typeof doc.removeEventListener === 'function') {
        doc.removeEventListener('keydown', onKeyDown);
        doc.removeEventListener('click', onDocClick, true);
      }
      if (root.parentNode) root.parentNode.removeChild(root);
      if (liveByHost && liveByHost.get(host) === api) liveByHost.delete(host);
      if (liveByDoc && liveByDoc.get(doc) === api) liveByDoc.delete(doc);
      send = function () {};
    }

    var api = {
      render: render,
      update: render,
      focus: focus,
      dispose: dispose,
      element: root,
      actions: ACTIONS.slice()
    };

    if (liveByHost) liveByHost.set(host, api);
    if (liveByDoc) liveByDoc.set(doc, api);

    update();
    return api;
  }

  return {
    createDock: createDock,
    ACTIONS: ACTIONS,
    TEXT: TEXT,
    MENU: MENU
  };
});
