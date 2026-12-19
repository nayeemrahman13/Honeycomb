// Tests for the Honeycomb Lens simple dock (lens_dock.js).
// Run: node --test tests/canvas/dock.test.mjs
// No dependencies: a tiny in-file DOM shim stands in for jsdom.

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, '..', '..');
const require = createRequire(import.meta.url);
const dockModule = require(path.join(repoRoot, 'lens_dock.js'));
const { createDock, ACTIONS } = dockModule;

function fixture(name) {
  return JSON.parse(
    fs.readFileSync(path.join(repoRoot, 'fixtures', 'canvas', 'dock', name + '.json'), 'utf8')
  );
}

/* -------------------------------------------------------------------------- */
/* Tiny DOM shim                                                              */
/* -------------------------------------------------------------------------- */

class FakeClassList {
  constructor(el) {
    this.el = el;
  }
  _list() {
    return (this.el.className || '').split(/\s+/).filter(Boolean);
  }
  contains(c) {
    return this._list().includes(c);
  }
  add(...cs) {
    const s = new Set(this._list());
    cs.forEach((c) => s.add(c));
    this.el.className = [...s].join(' ');
  }
  remove(...cs) {
    const s = new Set(this._list());
    cs.forEach((c) => s.delete(c));
    this.el.className = [...s].join(' ');
  }
}

class FakeElement {
  constructor(doc, tag) {
    this.ownerDocument = doc;
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = Object.create(null);
    this.listeners = Object.create(null);
    this._text = '';
    this._value = '';
    this.classList = new FakeClassList(this);
  }
  get id() {
    return this.attributes.id || '';
  }
  set id(v) {
    this.attributes.id = String(v);
  }
  get className() {
    return this.attributes.class || '';
  }
  set className(v) {
    this.attributes.class = String(v);
  }
  get hidden() {
    return 'hidden' in this.attributes;
  }
  set hidden(v) {
    if (v) this.attributes.hidden = '';
    else delete this.attributes.hidden;
  }
  get disabled() {
    return 'disabled' in this.attributes;
  }
  set disabled(v) {
    if (v) this.attributes.disabled = '';
    else delete this.attributes.disabled;
  }
  get value() {
    return this._value;
  }
  set value(v) {
    this._value = String(v);
  }
  get placeholder() {
    return this.attributes.placeholder || '';
  }
  set placeholder(v) {
    this.attributes.placeholder = String(v);
  }
  get type() {
    return this.attributes.type || '';
  }
  set type(v) {
    this.attributes.type = String(v);
  }
  get title() {
    return this.attributes.title || '';
  }
  set title(v) {
    this.attributes.title = String(v);
  }
  get textContent() {
    return this._text + this.children.map((c) => c.textContent).join('');
  }
  set textContent(v) {
    for (const c of this.children) c.parentNode = null;
    this.children = [];
    this._text = v === null || v === undefined ? '' : String(v);
  }
  get firstChild() {
    return this.children[0] || null;
  }
  setAttribute(k, v) {
    this.attributes[k] = v === undefined || v === null ? '' : String(v);
  }
  getAttribute(k) {
    return k in this.attributes ? this.attributes[k] : null;
  }
  hasAttribute(k) {
    return k in this.attributes;
  }
  removeAttribute(k) {
    delete this.attributes[k];
  }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const i = this.children.indexOf(child);
    if (i >= 0) {
      this.children.splice(i, 1);
      child.parentNode = null;
    }
    return child;
  }
  remove() {
    if (this.parentNode) this.parentNode.removeChild(this);
  }
  contains(node) {
    let n = node;
    while (n) {
      if (n === this) return true;
      n = n.parentNode;
    }
    return false;
  }
  addEventListener(type, fn, opts) {
    const capture = opts === true || !!(opts && opts.capture);
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push({ fn, capture });
  }
  removeEventListener(type, fn, opts) {
    const capture = opts === true || !!(opts && opts.capture);
    const list = this.listeners[type];
    if (!list) return;
    this.listeners[type] = list.filter((l) => !(l.fn === fn && l.capture === capture));
  }
  dispatchEvent(ev) {
    if (!ev.target) ev.target = this;
    ev.currentTarget = this;
    if (ev.defaultPrevented === undefined) ev.defaultPrevented = false;
    if (!ev.preventDefault) {
      ev.preventDefault = function () {
        this.defaultPrevented = true;
      };
    }
    if (!ev.stopPropagation) {
      ev.stopPropagation = function () {
        this._stopped = true;
      };
    }
    const list = [...(this.listeners[ev.type] || [])];
    for (const l of list) l.fn(ev);
    return ev;
  }
  click() {
    if (this.disabled) return null;
    return this.dispatchEvent({ type: 'click' });
  }
  input(text) {
    this.value = text;
    return this.dispatchEvent({ type: 'input' });
  }
  keydown(key, mods = {}) {
    const ev = {
      type: 'keydown',
      key,
      code: mods.code || '',
      metaKey: !!mods.metaKey,
      ctrlKey: !!mods.ctrlKey,
      shiftKey: !!mods.shiftKey,
      altKey: !!mods.altKey,
      target: this,
      defaultPrevented: false,
      _stopped: false,
      preventDefault() {
        this.defaultPrevented = true;
      },
      stopPropagation() {
        this._stopped = true;
      },
    };
    this.dispatchEvent(ev);
    return ev;
  }
  focus() {
    this.ownerDocument.activeElement = this;
    this.ownerDocument.focusCalls.push(this);
  }
}

class FakeDocument {
  constructor() {
    this.activeElement = null;
    this.focusCalls = [];
    this.listeners = Object.create(null);
  }
  createElement(tag) {
    return new FakeElement(this, tag);
  }
  addEventListener(type, fn, opts) {
    const capture = opts === true || !!(opts && opts.capture);
    if (!this.listeners[type]) this.listeners[type] = [];
    this.listeners[type].push({ fn, capture });
  }
  removeEventListener(type, fn, opts) {
    const capture = opts === true || !!(opts && opts.capture);
    const list = this.listeners[type];
    if (!list) return;
    this.listeners[type] = list.filter((l) => !(l.fn === fn && l.capture === capture));
  }
  dispatchEvent(ev) {
    if (!ev.target) ev.target = this.activeElement || this;
    ev.currentTarget = this;
    if (ev.defaultPrevented === undefined) ev.defaultPrevented = false;
    if (!ev.preventDefault) {
      ev.preventDefault = function () {
        this.defaultPrevented = true;
      };
    }
    if (!ev.stopPropagation) {
      ev.stopPropagation = function () {
        this._stopped = true;
      };
    }
    const list = [...(this.listeners[ev.type] || [])];
    for (const l of list) l.fn(ev);
    return ev;
  }
  keydown(key, mods = {}) {
    const ev = {
      type: 'keydown',
      key,
      code: mods.code || '',
      metaKey: !!mods.metaKey,
      ctrlKey: !!mods.ctrlKey,
      shiftKey: !!mods.shiftKey,
      altKey: !!mods.altKey,
      target: mods.target || this.activeElement || null,
      defaultPrevented: false,
      _stopped: false,
      preventDefault() {
        this.defaultPrevented = true;
      },
      stopPropagation() {
        this._stopped = true;
      },
    };
    this.dispatchEvent(ev);
    return ev;
  }
  click(target) {
    const ev = { type: 'click', target: target || this, defaultPrevented: false };
    return this.dispatchEvent(ev);
  }
}

/* -------------------------------------------------------------------------- */
/* Query helpers                                                              */
/* -------------------------------------------------------------------------- */

function walk(node, fn) {
  fn(node);
  for (const c of node.children || []) walk(c, fn);
}

function byId(root, id) {
  let out = null;
  walk(root, (n) => {
    if (n.id === id) out = n;
  });
  return out;
}

function byClass(root, cls) {
  const out = [];
  walk(root, (n) => {
    if (n.classList && n.classList.contains(cls)) out.push(n);
  });
  return out;
}

function section(root, name) {
  return byClass(root, 'hc-simple-dock-section').find(
    (n) => n.getAttribute('data-section') === name
  );
}

function mount(state, options) {
  const doc = new FakeDocument();
  const host = doc.createElement('div');
  const calls = [];
  const dispatch = (action, payload) => {
    calls.push({ action, payload });
  };
  const dock = createDock(host, dispatch, options);
  if (state) dock.render(state);
  return {
    doc,
    host,
    calls,
    dock,
    root: () => byId(host, 'hcSimpleDock'),
    $: (id) => byId(host, id),
    $$: (cls) => byClass(host, cls),
    last: () => calls[calls.length - 1],
    actions: () => calls.map((c) => c.action),
    reset: () => {
      calls.length = 0;
    },
  };
}

function isVisible(node) {
  return !!node && !node.hidden;
}

/* -------------------------------------------------------------------------- */
/* Module contract                                                            */
/* -------------------------------------------------------------------------- */

test('module loads via CommonJS require and exposes createDock', () => {
  assert.equal(typeof createDock, 'function');
  assert.equal(typeof dockModule.ACTIONS, 'object');
});

test('module loads as a browser script and exposes globalThis.HoneycombLensDock', () => {
  const src = fs.readFileSync(path.join(repoRoot, 'lens_dock.js'), 'utf8');
  const sandbox = {};
  sandbox.globalThis = sandbox;
  vm.runInNewContext(src, sandbox);
  assert.equal(typeof sandbox.HoneycombLensDock, 'object');
  assert.equal(typeof sandbox.HoneycombLensDock.createDock, 'function');
  assert.deepEqual([...sandbox.HoneycombLensDock.ACTIONS], ACTIONS);
});

test('dispatcher action vocabulary is exact', () => {
  assert.deepEqual([...ACTIONS], [
    'select',
    'submit',
    'explain_screen',
    'draw',
    'explain_drawing',
    'tour',
    'watch',
    'stop',
    'dismiss',
    'clear',
  ]);
});

test('createDock validates host and dispatch', () => {
  assert.throws(() => createDock(null, () => {}), /host/);
  const doc = new FakeDocument();
  assert.throws(() => createDock(doc.createElement('div'), null), /dispatch/);
});

/* -------------------------------------------------------------------------- */
/* Ready row                                                                  */
/* -------------------------------------------------------------------------- */

test('Ready row: primary button, labeled field, arrow, More, scope, privacy note', () => {
  const m = mount(fixture('ready'));
  const root = m.root();
  assert.ok(root, 'root mounted');
  assert.equal(root.classList.contains('hc-simple-dock'), true);
  assert.equal(root.getAttribute('data-state'), 'ready');
  assert.equal(root.getAttribute('role'), 'region');
  assert.equal(root.getAttribute('aria-label'), 'Honeycomb Lens');

  // One compact row, only the active section visible.
  assert.equal(m.$$('hc-simple-dock-row').length, 1);
  assert.equal(isVisible(section(m.host, 'ready')), true);
  assert.equal(isVisible(section(m.host, 'selecting')), false);
  assert.equal(isVisible(section(m.host, 'working')), false);
  assert.equal(isVisible(section(m.host, 'drawing')), false);

  // Primary action.
  const circle = m.$('hcSimpleDockCircle');
  assert.equal(circle.textContent, 'Circle to explain');
  assert.equal(circle.classList.contains('is-primary'), true);
  assert.equal(circle.getAttribute('aria-keyshortcuts'), 'Meta+Shift+L');

  // Labeled question field + arrow submit.
  const input = m.$('hcSimpleDockInput');
  assert.equal(input.placeholder, 'Ask about this screen…');
  assert.equal(input.getAttribute('aria-label'), 'Ask about this screen');
  assert.equal(input.getAttribute('placeholder'), 'Ask about this screen…');
  const submit = m.$('hcSimpleDockSubmit');
  assert.equal(submit.textContent, '↑');
  assert.equal(submit.getAttribute('aria-label'), 'Ask');
  assert.equal(submit.disabled, true, 'empty draft disables arrow');

  // More.
  const more = m.$('hcSimpleDockMore');
  assert.equal(more.textContent, '•••');
  assert.equal(more.getAttribute('aria-label'), 'More options');
  assert.equal(more.getAttribute('aria-haspopup'), 'menu');
  assert.equal(more.getAttribute('aria-expanded'), 'false');
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);

  // Scope label visible when idle.
  const scope = m.$('hcSimpleDockScope');
  assert.equal(isVisible(scope), true);
  assert.equal(byClass(scope, 'hc-simple-dock-scope-label')[0].textContent, 'This screen');
  assert.equal(isVisible(m.$('hcSimpleDockScopeRemove')), false);

  // First-use privacy note names Fireworks, screenshot, selected region.
  const privacy = m.$('hcSimpleDockPrivacy');
  assert.equal(isVisible(privacy), true);
  assert.match(privacy.textContent, /Fireworks/);
  assert.match(privacy.textContent, /screenshot/);
  assert.match(privacy.textContent, /selected region/);
  assert.match(privacy.textContent, /asking about this screen/i);
  assert.match(privacy.textContent, /circling/i);

  // Hidden by default: dismiss, suggestions, diagnostics, activity chips, error.
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), false);
  assert.equal(isVisible(m.$('hcSimpleDockTryExample')), false);
  assert.equal(isVisible(m.$('hcSimpleDockStepThrough')), false);
  assert.equal(isVisible(m.$('hcSimpleDockDiag')), false);
  assert.equal(isVisible(m.$('hcSimpleDockWatch')), false);
  assert.equal(isVisible(m.$('hcSimpleDockError')), false);
  assert.equal(isVisible(m.$('hcSimpleDockHint')), false);
  assert.equal(m.calls.length, 0, 'mount dispatches nothing');
});

test('privacy note hides when firstUse is false and after first meaningful use', () => {
  const m = mount(fixture('ready'));
  assert.equal(isVisible(m.$('hcSimpleDockPrivacy')), true);
  m.$('hcSimpleDockInput').input('How can a deleted entry come back?');
  m.$('hcSimpleDockSubmit').click();
  assert.equal(isVisible(m.$('hcSimpleDockPrivacy')), false);

  const m2 = mount({ ...fixture('ready'), firstUse: false });
  assert.equal(isVisible(m2.$('hcSimpleDockPrivacy')), false);
});

test('scope label stays visible with a nonempty draft', () => {
  const m = mount(fixture('ready'));
  const input = m.$('hcSimpleDockInput');
  input.input('Where is the deletion?');
  const scope = m.$('hcSimpleDockScope');
  assert.equal(isVisible(scope), true);
  assert.equal(byClass(scope, 'hc-simple-dock-scope-label')[0].textContent, 'This screen');
  assert.equal(m.$('hcSimpleDockSubmit').disabled, false);
  assert.equal(m.calls.length, 0, 'typing does not dispatch');
});

/* -------------------------------------------------------------------------- */
/* Submit / draft                                                             */
/* -------------------------------------------------------------------------- */

test('Return submits the draft; arrow submits too; empty submit is ignored', () => {
  const m = mount(fixture('ready'));
  const input = m.$('hcSimpleDockInput');
  const submit = m.$('hcSimpleDockSubmit');

  // Empty: neither Return nor arrow dispatches.
  input.keydown('Enter');
  submit.click();
  assert.equal(m.calls.length, 0);

  input.input('How can a deleted entry come back?');
  const ev = input.keydown('Enter');
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.last(), {
    action: 'submit',
    payload: {
      question: 'How can a deleted entry come back?',
      scope: 'screen',
      subjectId: null,
    },
  });
  assert.equal(input.value, '', 'draft cleared after submit');
  assert.equal(m.root().getAttribute('data-state'), 'working');
  assert.equal(isVisible(section(m.host, 'working')), true);
  assert.equal(isVisible(section(m.host, 'ready')), false);

  // Arrow button path.
  m.reset();
  m.dock.render({ ...fixture('ready'), firstUse: false });
  input.input('Where is the deletion?');
  submit.click();
  assert.deepEqual(m.last(), {
    action: 'submit',
    payload: { question: 'Where is the deletion?', scope: 'screen', subjectId: null },
  });
  assert.equal(m.calls.length, 1);
});

/* -------------------------------------------------------------------------- */
/* Selecting / Circle                                                         */
/* -------------------------------------------------------------------------- */

test('Circle to explain starts selection with draft as question; Cancel preserves draft and prior explanation', () => {
  const m = mount(fixture('ready'));
  const input = m.$('hcSimpleDockInput');
  input.input('why?');
  m.reset();

  m.$('hcSimpleDockCircle').click();
  assert.deepEqual(m.last(), { action: 'select', payload: { question: 'why?' } });
  assert.equal(m.root().getAttribute('data-state'), 'selecting');
  assert.equal(isVisible(section(m.host, 'selecting')), true);
  assert.equal(isVisible(section(m.host, 'ready')), false);
  assert.equal(isVisible(m.$('hcSimpleDockScope')), false);
  assert.equal(isVisible(m.$('hcSimpleDockMore')), false);
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), false);
  assert.equal(
    byClass(section(m.host, 'selecting'), 'hc-simple-dock-message')[0].textContent,
    'Draw around what you want explained.'
  );
  const cancel = m.$('hcSimpleDockCancel');
  assert.equal(isVisible(cancel), true);
  assert.equal(cancel.textContent, 'Cancel');
  assert.equal(cancel.getAttribute('aria-label'), 'Cancel selection');
  assert.equal(m.doc.activeElement, cancel, 'focus moves to visible cancel');

  // Cancel dispatches stop for selection only, restores ready, keeps draft.
  m.reset();
  cancel.click();
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'selection' } }]);
  assert.equal(m.root().getAttribute('data-state'), 'ready');
  assert.equal(isVisible(section(m.host, 'ready')), true);
  assert.equal(m.$('hcSimpleDockInput').value, 'why?');
  assert.equal(m.actions().includes('submit'), false);
  assert.equal(m.actions().includes('explain_screen'), false);
});

test('Cancel from a new circle on an answer preserves the previous explanation and draft', () => {
  const m = mount(fixture('answered'));
  const input = m.$('hcSimpleDockInput');
  input.input('Which line puts it back?');
  m.reset();

  m.$('hcSimpleDockCircle').click();
  assert.deepEqual(m.last(), { action: 'select', payload: { question: 'Which line puts it back?' } });
  assert.equal(m.root().getAttribute('data-state'), 'selecting');

  m.reset();
  m.$('hcSimpleDockCancel').click();
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'selection' } }]);
  assert.equal(m.root().getAttribute('data-state'), 'answered');
  assert.equal(isVisible(section(m.host, 'ready')), true);
  assert.equal(byClass(m.$('hcSimpleDockScope'), 'hc-simple-dock-scope-label')[0].textContent, 'Cache invalidation');
  assert.equal(m.$('hcSimpleDockInput').value, 'Which line puts it back?');
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), true);
});

test('a fresh circle always starts a new selection; completing it consumes the draft', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockInput').input('why?');
  m.reset();

  // Start selecting via Circle.
  m.$('hcSimpleDockCircle').click();
  assert.deepEqual(m.last(), { action: 'select', payload: { question: 'why?' } });

  // A second shortcut starts a fresh selection.
  m.reset();
  const ev = m.doc.keydown('l', { metaKey: true, shiftKey: true });
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.calls, [{ action: 'select', payload: { question: 'why?' } }]);
  assert.equal(m.root().getAttribute('data-state'), 'selecting');

  // Host reports selection finished -> working; the consumed draft clears.
  m.dock.render(fixture('working'));
  assert.equal(m.root().getAttribute('data-state'), 'working');
  assert.equal(m.$('hcSimpleDockInput').value, '');
});

test('tiny selection retry hint renders in the dock row without a full-screen scan', () => {
  const m = mount(fixture('retry_hint'));
  const hint = m.$('hcSimpleDockHint');
  assert.equal(isVisible(hint), true);
  assert.match(hint.textContent, /too small|draw around/i);
  assert.equal(m.root().getAttribute('data-state'), 'ready');
  assert.equal(m.calls.length, 0, 'a failed tiny selection never dispatches a scan');
});

test('Escape in Selecting cancels, shows a retry hint, and never triggers a scan', () => {
  const m = mount(fixture('ready'));
  m.$('hcSimpleDockInput').input('draft stays');
  m.$('hcSimpleDockCircle').click();
  m.reset();

  const ev = m.doc.keydown('Escape');
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'selection' } }]);
  assert.equal(m.actions().includes('explain_screen'), false);
  assert.equal(m.actions().includes('submit'), false);
  assert.equal(m.root().getAttribute('data-state'), 'ready');
  assert.equal(m.$('hcSimpleDockInput').value, 'draft stays');
  const hint = m.$('hcSimpleDockHint');
  assert.equal(isVisible(hint), true);
  assert.match(hint.textContent, /circle again|draw around/i);
});

test('host-driven selecting row (no local override) renders and cancels cleanly', () => {
  const m = mount(fixture('selecting'));
  assert.equal(m.root().getAttribute('data-state'), 'selecting');
  assert.equal(isVisible(section(m.host, 'selecting')), true);
  assert.equal(isVisible(m.$('hcSimpleDockCancel')), true);
  m.$('hcSimpleDockCancel').click();
  assert.deepEqual(m.last(), { action: 'stop', payload: { target: 'selection' } });
  assert.equal(m.root().getAttribute('data-state'), 'ready');
});

/* -------------------------------------------------------------------------- */
/* Working / Stop                                                             */
/* -------------------------------------------------------------------------- */

test('Working row: waiting message + Stop, first useful answer replaces the message', () => {
  const m = mount(fixture('working'));
  const working = section(m.host, 'working');
  assert.equal(isVisible(working), true);
  assert.equal(isVisible(section(m.host, 'ready')), false);
  assert.equal(isVisible(m.$('hcSimpleDockMore')), false);
  const msg = m.$('hcSimpleDockWorkingText');
  assert.equal(msg.textContent, 'Explaining your selection…');
  assert.equal(msg.getAttribute('role'), 'status');
  const stop = m.$('hcSimpleDockStop');
  assert.equal(isVisible(stop), true);
  assert.equal(stop.textContent, 'Stop');
  assert.equal(stop.getAttribute('aria-label'), 'Stop explaining');

  // Partial first answer replaces the waiting message; Stop stays available.
  m.dock.render(fixture('working_partial'));
  assert.equal(
    m.$('hcSimpleDockWorkingText').textContent,
    'A pending fetch can put the old value back after invalidation.'
  );
  assert.equal(isVisible(m.$('hcSimpleDockStop')), true);
  m.reset();
  m.$('hcSimpleDockStop').click();
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'working' } }]);

  // Stop while the waiting message is still showing.
  const m2 = mount(fixture('working'));
  m2.$('hcSimpleDockStop').click();
  assert.deepEqual(m2.calls, [{ action: 'stop', payload: { target: 'working' } }]);
  assert.equal(m2.root().getAttribute('data-state'), 'ready', 'returns to prior stable row');
});

test('Working from a prior answer returns to that answer when stopped', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockInput').input('Why?');
  m.$('hcSimpleDockSubmit').click();
  assert.equal(m.root().getAttribute('data-state'), 'working');
  assert.deepEqual(m.last().payload, {
    question: 'Why?',
    scope: 'answer',
    subjectId: 'cache-race',
  });
  m.reset();
  m.$('hcSimpleDockStop').click();
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'working' } }]);
  assert.equal(m.root().getAttribute('data-state'), 'answered');
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), true);
});

/* -------------------------------------------------------------------------- */
/* Answered row                                                               */
/* -------------------------------------------------------------------------- */

test('Answered row: subject scope label with remove, follow-up field, suggestions, dismiss', () => {
  const m = mount(fixture('answered'));
  assert.equal(m.root().getAttribute('data-state'), 'answered');
  assert.equal(isVisible(section(m.host, 'ready')), true);
  assert.equal(isVisible(section(m.host, 'selecting')), false);

  const scope = m.$('hcSimpleDockScope');
  assert.equal(isVisible(scope), true);
  assert.equal(byClass(scope, 'hc-simple-dock-scope-label')[0].textContent, 'Cache invalidation');
  const remove = m.$('hcSimpleDockScopeRemove');
  assert.equal(isVisible(remove), true);
  assert.equal(remove.textContent, '×');
  assert.equal(remove.getAttribute('aria-label'), 'Remove subject Cache invalidation');

  const input = m.$('hcSimpleDockInput');
  assert.equal(input.placeholder, 'Ask about this answer…');
  assert.equal(input.getAttribute('aria-label'), 'Ask about this answer');
  assert.equal(m.$('hcSimpleDockCircle').textContent, 'Circle to explain');

  // Helpers only when host says they help.
  assert.equal(isVisible(m.$('hcSimpleDockTryExample')), true);
  assert.equal(isVisible(m.$('hcSimpleDockStepThrough')), true);
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), true);
  assert.equal(m.$('hcSimpleDockDismiss').getAttribute('aria-label'), 'Dismiss answer');
  assert.equal(m.$('hcSimpleDockDismiss').textContent, '×');

  // Follow-up submit refers to the active explanation.
  input.input('Why?');
  input.keydown('Enter');
  assert.deepEqual(m.last(), {
    action: 'submit',
    payload: { question: 'Why?', scope: 'answer', subjectId: 'cache-race' },
  });
});

test('removing the subject returns to This screen without submitting', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockInput').input('kept draft');
  m.reset();

  m.$('hcSimpleDockScopeRemove').click();
  assert.deepEqual(m.calls, [
    { action: 'dismiss', payload: { target: 'subject', subjectId: 'cache-race' } },
  ]);
  assert.equal(m.actions().includes('submit'), false);
  assert.equal(m.actions().includes('explain_screen'), false);

  const scope = m.$('hcSimpleDockScope');
  assert.equal(byClass(scope, 'hc-simple-dock-scope-label')[0].textContent, 'This screen');
  assert.equal(isVisible(m.$('hcSimpleDockScopeRemove')), false);
  const input = m.$('hcSimpleDockInput');
  assert.equal(input.placeholder, 'Ask about this screen…');
  assert.equal(input.value, 'kept draft');
  // The answer is still dismissible; a new question now targets the screen.
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), true);
  m.reset();
  input.keydown('Enter');
  assert.deepEqual(m.last(), {
    action: 'submit',
    payload: { question: 'kept draft', scope: 'screen', subjectId: null },
  });
});

test('Answered without a subject shows This screen and hides helpers the host did not offer', () => {
  const m = mount(fixture('answered_plain'));
  const scope = m.$('hcSimpleDockScope');
  assert.equal(byClass(scope, 'hc-simple-dock-scope-label')[0].textContent, 'This screen');
  assert.equal(isVisible(m.$('hcSimpleDockScopeRemove')), false);
  assert.equal(m.$('hcSimpleDockInput').placeholder, 'Ask about this screen…');
  assert.equal(isVisible(m.$('hcSimpleDockTryExample')), false);
  assert.equal(isVisible(m.$('hcSimpleDockStepThrough')), false);
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), true);

  // Partial helper offering: only Try an example.
  m.dock.render({ suggestions: { tryExample: true, stepThrough: false } });
  assert.equal(isVisible(m.$('hcSimpleDockTryExample')), true);
  assert.equal(isVisible(m.$('hcSimpleDockStepThrough')), false);
});

test('Try an example and Step through dispatch only when offered', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockTryExample').click();
  assert.deepEqual(m.last(), {
    action: 'submit',
    payload: {
      question: 'Try an example',
      scope: 'answer',
      subjectId: 'cache-race',
      suggestion: 'try_example',
    },
  });
  m.$('hcSimpleDockStepThrough').click();
  assert.deepEqual(m.last(), {
    action: 'submit',
    payload: {
      question: 'Step through',
      scope: 'answer',
      subjectId: 'cache-race',
      suggestion: 'step_through',
    },
  });
});

test('Dismiss closes the answer only; Clear all resets everything', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockInput').input('unsent follow-up');
  m.reset();
  m.$('hcSimpleDockDismiss').click();
  assert.deepEqual(m.calls, [
    { action: 'dismiss', payload: { target: 'answer', subjectId: 'cache-race' } },
  ]);
  assert.equal(m.root().getAttribute('data-state'), 'ready');
  assert.equal(isVisible(section(m.host, 'ready')), true);
  assert.equal(isVisible(m.$('hcSimpleDockDismiss')), false);
  assert.equal(isVisible(m.$('hcSimpleDockScope')), true);
  assert.equal(m.$('hcSimpleDockInput').value, 'unsent follow-up', 'dismiss keeps draft text');

  // Clear all via More menu.
  const m2 = mount({ ...fixture('answered'), watch: { active: true } });
  m2.$('hcSimpleDockInput').input('draft to clear');
  m2.$('hcSimpleDockMore').click();
  const clearItem = m2.$('hcSimpleDockMenuClear');
  assert.equal(clearItem.disabled, false);
  m2.reset();
  clearItem.click();
  assert.deepEqual(m2.calls, [{ action: 'clear', payload: {} }]);
  assert.equal(m2.root().getAttribute('data-state'), 'ready');
  assert.equal(m2.$('hcSimpleDockInput').value, '');
  assert.equal(isVisible(m2.$('hcSimpleDockMenu')), false);
  assert.equal(isVisible(m2.$('hcSimpleDockScope')), true);
});

test('Clear all is disabled when there is nothing to clear and enabled when there is', () => {
  const idle = mount(fixture('ready'));
  idle.$('hcSimpleDockMore').click();
  assert.equal(idle.$('hcSimpleDockMenuClear').disabled, true);

  const watch = mount(fixture('watch_active'));
  watch.$('hcSimpleDockMore').click();
  assert.equal(watch.$('hcSimpleDockMenuClear').disabled, false);

  const working = mount(fixture('working'));
  working.dock.render(fixture('ready'));
  working.$('hcSimpleDockMore').click();
  assert.equal(working.$('hcSimpleDockMenuClear').disabled, true);
  working.dock.render({ status: 'ready', hasContent: true });
  assert.equal(working.$('hcSimpleDockMenuClear').disabled, false);
});

/* -------------------------------------------------------------------------- */
/* More menu                                                                  */
/* -------------------------------------------------------------------------- */

test('More menu exposes the exact labels and shortcuts; Diagnostics stays hidden', () => {
  const m = mount(fixture('ready'));
  m.$('hcSimpleDockMore').click();
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), true);
  assert.equal(m.$('hcSimpleDockMore').getAttribute('aria-expanded'), 'true');
  const menu = m.$('hcSimpleDockMenu');
  assert.equal(menu.getAttribute('role'), 'menu');
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockMenuExplainScreen'), 'focus moves to first item');

  const expected = [
    ['hcSimpleDockMenuExplainScreen', 'Explain screen', '⌘⇧H'],
    ['hcSimpleDockMenuDraw', 'Draw', '⌘⇧P'],
    ['hcSimpleDockMenuTour', 'Guided tour', '⌘⇧A'],
    ['hcSimpleDockMenuWatch', 'Watch for changes', null],
    ['hcSimpleDockMenuClear', 'Clear all', '⌘⇧X'],
    ['hcSimpleDockMenuDiagnostics', 'Diagnostics', null],
  ];
  for (const [id, label, kbd] of expected) {
    const item = m.$(id);
    assert.ok(item, id + ' exists');
    assert.equal(item.getAttribute('role').startsWith('menuitem'), true);
    assert.equal(byClass(item, 'hc-simple-dock-menu-label')[0].textContent, label);
    const kbdEl = byClass(item, 'hc-simple-dock-kbd')[0];
    if (kbd) {
      assert.equal(kbdEl.textContent, kbd);
      assert.equal(item.getAttribute('aria-keyshortcuts'), 'Meta+Shift+' + kbd.slice(-1));
    } else {
      assert.equal(kbdEl, undefined);
    }
  }
  // Diagnostics panel is hidden by default, even with More open.
  assert.equal(isVisible(m.$('hcSimpleDockDiag')), false);
  assert.equal(m.calls.length, 0, 'opening More dispatches nothing');
});

test('menu actions dispatch the shared actions and close More', () => {
  const m = mount(fixture('ready'));
  m.$('hcSimpleDockMore').click();
  m.$('hcSimpleDockMenuExplainScreen').click();
  assert.deepEqual(m.calls, [{ action: 'explain_screen', payload: { scope: 'screen' } }]);
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);

  m.reset();
  m.$('hcSimpleDockInput').input('explain this');
  m.$('hcSimpleDockMore').click();
  m.$('hcSimpleDockMenuDraw').click();
  assert.deepEqual(m.calls, [{ action: 'draw', payload: { question: 'explain this' } }]);
  assert.equal(m.root().getAttribute('data-state'), 'drawing');
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);
});

test('Diagnostics shows model names, agent counts, timing chips and the 3D rig slot', () => {
  const m = mount(fixture('ready'));
  m.$('hcSimpleDockMore').click();
  m.reset();
  m.$('hcSimpleDockMenuDiagnostics').click();
  assert.equal(m.calls.length, 0, 'Diagnostics is local, not a dispatched action');
  assert.equal(isVisible(m.$('hcSimpleDockDiag')), true);
  assert.equal(m.$('hcSimpleDockMenuDiagnostics').getAttribute('aria-expanded'), 'true');
  assert.match(m.$('hcSimpleDockDiagModels').textContent, /fireworks\/auto/);
  assert.match(m.$('hcSimpleDockDiagModels').textContent, /gpt-oss-120b/);
  assert.match(m.$('hcSimpleDockDiagAgents').textContent, /3 agents/);
  assert.match(m.$('hcSimpleDockDiagAgents').textContent, /vision/);
  assert.match(m.$('hcSimpleDockDiagTimings').textContent, /vision 420 ms/);
  assert.match(m.$('hcSimpleDockDiagTimings').textContent, /layout 3 ms/);
  const rig = m.$('hcSimpleDockRig');
  assert.ok(rig, 'rig slot present');
  assert.equal(rig.getAttribute('data-hc-rig-slot'), 'true');

  // Diagnostics updates from pushed state.
  m.dock.render({
    diagnostics: { models: ['fireworks/auto'], agents: 2, timings: [{ label: 'total', ms: 812 }] },
  });
  assert.match(m.$('hcSimpleDockDiagAgents').textContent, /2 agents/);
  assert.match(m.$('hcSimpleDockDiagTimings').textContent, /total 812 ms/);
});

test('Diagnostics separates local Canvas actions from missing provider usage', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockMore').click();
  m.$('hcSimpleDockMenuDiagnostics').click();
  const usage = m.$('hcSimpleDockUsage');
  m.dock.render({ diagnostics: { modelRequests: 1, inputTokens: 1217, outputTokens: 374, localInteractions: 4 } });
  assert.match(usage.textContent, /1 model request/);
  assert.match(usage.textContent, /1,217 input tokens/);
  assert.match(usage.textContent, /374 output tokens/);
  assert.match(usage.textContent, /4 local interactions/);
  m.dock.render({ diagnostics: { modelRequests: 1, totalTokens: null } });
  assert.match(usage.textContent, /Token count unavailable/);
  assert.doesNotMatch(usage.textContent, /0 tokens|local interactions/);
  m.dock.render({ diagnostics: { modelRequests: 0 } });
  assert.match(usage.textContent, /0 model requests/);
  assert.match(usage.textContent, /Answered locally/);
  m.dock.render({ diagnostics: {} });
  assert.equal(isVisible(usage), false);
});

test('More toggles closed on second click and on outside click; closing leaves activity visible', () => {
  const m = mount(fixture('watch_active'));
  const more = m.$('hcSimpleDockMore');
  more.click();
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), true);
  more.click();
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);

  more.click();
  m.doc.click(m.host); // outside root
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);
  assert.equal(isVisible(m.$('hcSimpleDockWatch')), true, 'watch stays visible after closing More');
});

/* -------------------------------------------------------------------------- */
/* Watch and tour                                                             */
/* -------------------------------------------------------------------------- */

test('Watch active shows "Watching · Stop" even when More is closed; Stop dispatches stop watch', () => {
  const m = mount(fixture('watch_active'));
  const chip = m.$('hcSimpleDockWatch');
  assert.equal(isVisible(chip), true);
  assert.equal(chip.textContent, 'Watching · Stop');
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);
  assert.equal(m.root().getAttribute('data-watch'), 'on');
  const stop = m.$('hcSimpleDockWatchStop');
  assert.equal(stop.getAttribute('aria-label'), 'Stop watching');
  stop.click();
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'watch' } }]);

  // Visible in every row, including working and selecting.
  const m2 = mount(fixture('watch_active'));
  m2.dock.render({ ...fixture('working'), watch: { active: true } });
  assert.equal(isVisible(m2.$('hcSimpleDockWatch')), true);
  assert.equal(isVisible(m2.$('hcSimpleDockStop')), true);
  m2.dock.render({ ...fixture('selecting'), watch: { active: true } });
  assert.equal(isVisible(m2.$('hcSimpleDockWatch')), true);
  assert.equal(isVisible(m2.$('hcSimpleDockCancel')), true);
});

test('Watch menu item toggles watch and reflects state; guided tour toggles with Stop tour chip', () => {
  const m = mount(fixture('ready'));
  m.$('hcSimpleDockMore').click();
  const watchItem = m.$('hcSimpleDockMenuWatch');
  assert.equal(watchItem.getAttribute('aria-checked'), 'false');
  watchItem.click();
  assert.deepEqual(m.calls, [{ action: 'watch', payload: {} }]);
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);

  // Host pushes watch active; menu shows checked and item stops it.
  m.dock.render({ watch: { active: true } });
  m.$('hcSimpleDockMore').click();
  assert.equal(watchItem.getAttribute('aria-checked'), 'true');
  m.reset();
  watchItem.click();
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'watch' } }]);

  // Guided tour.
  const t = mount(fixture('ready'));
  t.$('hcSimpleDockMore').click();
  t.$('hcSimpleDockMenuTour').click();
  assert.deepEqual(t.calls, [{ action: 'tour', payload: {} }]);
  t.reset();
  t.dock.render(fixture('tour_active'));
  const tourChip = t.$('hcSimpleDockTour');
  assert.equal(isVisible(tourChip), true);
  assert.equal(tourChip.textContent, 'Tour active · Stop tour');
  t.$('hcSimpleDockTourStop').click();
  assert.deepEqual(t.calls, [{ action: 'stop', payload: { target: 'tour' } }]);
  // Menu item stops an active tour too.
  t.reset();
  t.$('hcSimpleDockMore').click();
  assert.equal(t.$('hcSimpleDockMenuTour').getAttribute('aria-checked'), 'true');
  t.$('hcSimpleDockMenuTour').click();
  assert.deepEqual(t.calls, [{ action: 'stop', payload: { target: 'tour' } }]);
});

/* -------------------------------------------------------------------------- */
/* Drawing                                                                    */
/* -------------------------------------------------------------------------- */

test('Drawing row disables submission for empty ink and dispatches explain_drawing / stop', () => {
  const m = mount(fixture('drawing'));
  assert.equal(m.root().getAttribute('data-state'), 'drawing');
  const explain = m.$('hcSimpleDockExplainDrawing');
  const done = m.$('hcSimpleDockDone');
  assert.equal(isVisible(section(m.host, 'drawing')), true);
  assert.equal(explain.textContent, 'Explain drawing');
  assert.equal(explain.disabled, true, 'empty ink disables submission');
  explain.click();
  assert.equal(m.calls.length, 0, 'empty drawing sends no request');

  m.dock.render(fixture('drawing_inked'));
  assert.equal(explain.disabled, false);
  m.$('hcSimpleDockInput').value = '';
  m.reset();
  explain.click();
  assert.deepEqual(m.calls, [
    { action: 'explain_drawing', payload: { question: '', scope: 'drawing' } },
  ]);
  assert.equal(m.root().getAttribute('data-state'), 'working');

  // Done releases the pointer.
  const m2 = mount(fixture('drawing_inked'));
  m2.$('hcSimpleDockDone').click();
  assert.deepEqual(m2.calls, [{ action: 'stop', payload: { target: 'drawing' } }]);
  assert.equal(m2.root().getAttribute('data-state'), 'ready');

  // Escape stops drawing.
  const m3 = mount(fixture('drawing_inked'));
  m3.doc.keydown('Escape');
  assert.deepEqual(m3.calls, [{ action: 'stop', payload: { target: 'drawing' } }]);
  assert.equal(m3.root().getAttribute('data-state'), 'ready');
});

/* -------------------------------------------------------------------------- */
/* Errors and recovery                                                        */
/* -------------------------------------------------------------------------- */

test('errors and recovery instructions render in the dock row', () => {
  const m = mount(fixture('error'));
  const err = m.$('hcSimpleDockError');
  assert.equal(isVisible(err), true);
  assert.equal(err.getAttribute('role'), 'alert');
  assert.ok(err.parentNode.classList.contains('hc-simple-dock-row'), 'error lives in the dock row');
  assert.match(err.textContent, /no longer on screen/);
  const buttons = byClass(err, 'hc-simple-dock-recovery');
  assert.deepEqual(buttons.map((b) => b.textContent), ['Circle again', 'Ask about this screen']);

  buttons[0].click();
  assert.deepEqual(m.last(), { action: 'select', payload: { question: '' } });
  assert.equal(m.root().getAttribute('data-state'), 'selecting');

  const m2 = mount(fixture('error'));
  byClass(m2.$('hcSimpleDockError'), 'hc-simple-dock-recovery')[1].click();
  assert.deepEqual(m2.last(), { action: 'explain_screen', payload: { scope: 'screen' } });

  // Error clears when host pushes error: null.
  m.dock.render({ error: null });
  assert.equal(isVisible(m.$('hcSimpleDockError')), false);
});

test('retry recovery reuses the last submit payload', () => {
  const m = mount(fixture('ready'));
  const input = m.$('hcSimpleDockInput');
  input.input('How can a deleted entry come back?');
  input.keydown('Enter');
  m.dock.render(fixture('error_retry'));
  m.reset();
  const retry = byClass(m.$('hcSimpleDockError'), 'hc-simple-dock-recovery')[0];
  assert.equal(retry.textContent, 'Try again');
  retry.click();
  assert.deepEqual(m.calls, [
    {
      action: 'submit',
      payload: {
        question: 'How can a deleted entry come back?',
        scope: 'screen',
        subjectId: null,
      },
    },
  ]);
  assert.equal(m.root().getAttribute('data-state'), 'working');
});

/* -------------------------------------------------------------------------- */
/* Escape order and focus                                                     */
/* -------------------------------------------------------------------------- */

test('Escape is handled innermost-out: diagnostics, then menu, then gesture/mode', () => {
  const m = mount(fixture('answered'));
  m.$('hcSimpleDockMore').click();
  m.$('hcSimpleDockMenuDiagnostics').click();
  assert.equal(isVisible(m.$('hcSimpleDockDiag')), true);
  m.reset();

  // 1. Diagnostics closes first; menu stays open.
  let ev = m.doc.keydown('Escape');
  assert.equal(ev.defaultPrevented, true);
  assert.equal(isVisible(m.$('hcSimpleDockDiag')), false);
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), true);
  assert.equal(m.calls.length, 0);

  // 2. Menu closes; focus returns to More.
  ev = m.doc.keydown('Escape');
  assert.equal(ev.defaultPrevented, true);
  assert.equal(isVisible(m.$('hcSimpleDockMenu')), false);
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockMore'));
  assert.equal(m.calls.length, 0);

  // 3. Nothing open and idle/answered: Escape is not intercepted.
  ev = m.doc.keydown('Escape');
  assert.equal(ev.defaultPrevented, false);
  assert.equal(m.calls.length, 0);

  // 4. With a gesture active, the next Escape cancels the gesture.
  m.$('hcSimpleDockCircle').click();
  m.reset();
  ev = m.doc.keydown('Escape');
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'selection' } }]);

  // 5. Menu open beats an active gesture: menu closes first.
  const m2 = mount(fixture('ready'));
  m2.$('hcSimpleDockMore').click();
  // Force a selecting state while menu is open (host-driven race).
  m2.dock.render({ status: 'selecting' });
  // Render closes the menu on mode change; reopen is not possible while selecting.
  assert.equal(isVisible(m2.$('hcSimpleDockMenu')), false);
  m2.reset();
  m2.doc.keydown('Escape');
  assert.deepEqual(m2.calls, [{ action: 'stop', payload: { target: 'selection' } }]);
});

test('Escape stops Working after the menu layer is closed', () => {
  const m = mount(fixture('working'));
  const ev = m.doc.keydown('Escape');
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.calls, [{ action: 'stop', payload: { target: 'working' } }]);
  assert.equal(m.root().getAttribute('data-state'), 'ready');
});

test('focus() targets the right control per row and Escape restores focus from the menu', () => {
  const m = mount(fixture('ready'));
  assert.equal(m.dock.focus(), true);
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockInput'));

  m.dock.render(fixture('selecting'));
  m.dock.focus();
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockCancel'));

  m.dock.render(fixture('working'));
  m.dock.focus();
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockStop'));

  m.dock.render(fixture('drawing_inked'));
  m.dock.focus();
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockExplainDrawing'));

  m.dock.render(fixture('drawing'));
  m.dock.focus();
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockDone'));

  m.dock.render(fixture('answered'));
  m.$('hcSimpleDockMore').click();
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockMenuExplainScreen'));
  m.doc.keydown('ArrowDown');
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockMenuDraw'));
  m.doc.keydown('Escape');
  assert.equal(m.doc.activeElement, m.$('hcSimpleDockMore'));
});

test('accessibility labels exist for every interactive control', () => {
  const m = mount(fixture('answered'));
  const labelled = [
    'hcSimpleDockCircle',
    'hcSimpleDockInput',
    'hcSimpleDockSubmit',
    'hcSimpleDockScopeRemove',
    'hcSimpleDockMore',
    'hcSimpleDockDismiss',
    'hcSimpleDockTryExample',
    'hcSimpleDockStepThrough',
  ];
  for (const id of labelled) {
    const node = m.$(id);
    assert.ok(node, id);
    const name = node.getAttribute('aria-label') || node.textContent.trim();
    assert.ok(name && name.length > 0, id + ' has an accessible name');
  }
  m.dock.render(fixture('selecting'));
  assert.equal(m.$('hcSimpleDockCancel').getAttribute('aria-label'), 'Cancel selection');
  m.dock.render(fixture('working'));
  assert.equal(m.$('hcSimpleDockStop').getAttribute('aria-label'), 'Stop explaining');
  m.dock.render(fixture('watch_active'));
  assert.equal(m.$('hcSimpleDockWatchStop').getAttribute('aria-label'), 'Stop watching');
  m.dock.render(fixture('tour_active'));
  assert.equal(m.$('hcSimpleDockTourStop').getAttribute('aria-label'), 'Stop tour');
  m.dock.render(fixture('drawing'));
  assert.equal(m.$('hcSimpleDockDone').getAttribute('aria-label'), 'Done drawing');
});

/* -------------------------------------------------------------------------- */
/* Keyboard shortcuts                                                         */
/* -------------------------------------------------------------------------- */

test('global shortcuts dispatch the shared actions and mark the event handled', () => {
  const m = mount(fixture('ready'));
  let ev = m.doc.keydown('h', { metaKey: true, shiftKey: true });
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.last(), { action: 'explain_screen', payload: { scope: 'screen' } });

  m.reset();
  ev = m.doc.keydown('p', { metaKey: true, shiftKey: true });
  assert.equal(ev.defaultPrevented, true);
  assert.deepEqual(m.last(), { action: 'draw', payload: { question: '' } });
  assert.equal(m.root().getAttribute('data-state'), 'drawing');

  const m2 = mount(fixture('ready'));
  ev = m2.doc.keydown('a', { metaKey: true, shiftKey: true });
  assert.deepEqual(m2.last(), { action: 'tour', payload: {} });

  // Active tour + shortcut stops the tour.
  m2.reset();
  m2.dock.render(fixture('tour_active'));
  m2.doc.keydown('a', { metaKey: true, shiftKey: true });
  assert.deepEqual(m2.last(), { action: 'stop', payload: { target: 'tour' } });

  m2.reset();
  m2.doc.keydown('x', { metaKey: true, shiftKey: true });
  assert.deepEqual(m2.last(), { action: 'clear', payload: {} });
  assert.equal(m2.root().getAttribute('data-state'), 'ready');

  m2.reset();
  m2.doc.keydown('l', { metaKey: true, shiftKey: true });
  assert.deepEqual(m2.last(), { action: 'select', payload: { question: '' } });
  assert.equal(m2.root().getAttribute('data-state'), 'selecting');
});

test('shortcut matching uses uppercase key or code; unmodified keys are ignored', () => {
  const m = mount(fixture('ready'));
  // Shift turns the key into uppercase on real keyboards.
  m.doc.keydown('H', { metaKey: true, shiftKey: true });
  assert.deepEqual(m.last(), { action: 'explain_screen', payload: { scope: 'screen' } });

  m.reset();
  m.doc.keydown('', { code: 'KeyX', metaKey: true, shiftKey: true });
  assert.deepEqual(m.last(), { action: 'clear', payload: {} });

  m.reset();
  const ev = m.doc.keydown('h');
  assert.equal(ev.defaultPrevented, false);
  m.doc.keydown('h', { metaKey: true });
  m.doc.keydown('h', { shiftKey: true });
  assert.equal(m.calls.length, 0);
});

test('options.shortcuts=false leaves shortcut handling to the native layer', () => {
  const m = mount(fixture('ready'), { shortcuts: false });
  const ev = m.doc.keydown('h', { metaKey: true, shiftKey: true });
  assert.equal(ev.defaultPrevented, false);
  assert.equal(m.calls.length, 0);
  // Escape still works.
  m.dock.render(fixture('selecting'));
  m.doc.keydown('Escape');
  assert.deepEqual(m.last(), { action: 'stop', payload: { target: 'selection' } });
});

/* -------------------------------------------------------------------------- */
/* Lifecycle: dispose and single live dock                                    */
/* -------------------------------------------------------------------------- */

test('dispose removes the dock and its global listeners; focus() becomes a no-op', () => {
  const m = mount(fixture('ready'));
  const root = m.root();
  assert.ok(root.parentNode === m.host);
  m.dock.dispose();
  assert.equal(m.host.children.length, 0);
  assert.equal(root.parentNode, null);
  assert.equal(m.dock.focus(), false);
  m.doc.keydown('h', { metaKey: true, shiftKey: true });
  m.doc.keydown('Escape');
  assert.equal(m.calls.length, 0);
  m.dock.dispose(); // idempotent
  assert.equal(m.host.children.length, 0);
});

test('no two live docks: mounting again retires the previous dock', () => {
  const doc = new FakeDocument();
  const host = doc.createElement('div');
  const aCalls = [];
  const bCalls = [];
  const a = createDock(host, (action, payload) => aCalls.push({ action, payload }));
  a.render(fixture('ready'));
  assert.equal(host.children.length, 1);

  const b = createDock(host, (action, payload) => bCalls.push({ action, payload }));
  b.render(fixture('ready'));
  assert.equal(host.children.length, 1, 'only one dock root mounted');
  assert.equal(byId(host, 'hcSimpleDock'), b.element);

  doc.keydown('h', { metaKey: true, shiftKey: true });
  assert.equal(aCalls.length, 0, 'retired dock no longer receives shortcuts');
  assert.deepEqual(bCalls, [{ action: 'explain_screen', payload: { scope: 'screen' } }]);
  a.dispose(); // must not disturb the live dock
  assert.equal(host.children.length, 1);
  b.dispose();
  assert.equal(host.children.length, 0);
});

test('no two live docks across hosts in the same document', () => {
  const doc = new FakeDocument();
  const hostA = doc.createElement('div');
  const hostB = doc.createElement('div');
  const a = createDock(hostA, () => {});
  const b = createDock(hostB, () => {});
  assert.equal(hostA.children.length, 0, 'first dock retired');
  assert.equal(hostB.children.length, 1);
  a.dispose();
  assert.equal(hostB.children.length, 1);
  b.dispose();
});

/* -------------------------------------------------------------------------- */
/* Stylesheet contract                                                        */
/* -------------------------------------------------------------------------- */

test('lens_dock.css is scoped under .hc-simple-dock and honors reduced motion', () => {
  const css = fs.readFileSync(path.join(repoRoot, 'lens_dock.css'), 'utf8');
  assert.match(css, /\.hc-simple-dock\{/);
  assert.match(css, /\.hc-simple-dock-row\{/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
  assert.match(css, /var\(--amber, #D97706\)|var\(--hc-amber\)/);
  assert.match(css, /12px/);
  // Every selector block outside @keyframes/@media must be rooted at .hc-simple-dock.
  const stripped = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const selectors = [];
  let depth = 0;
  let buf = '';
  for (const ch of stripped) {
    if (ch === '{') {
      if (depth === 0 || depth === 1) {
        const sel = buf.trim();
        if (sel) selectors.push({ sel, depth });
      }
      depth++;
      buf = '';
    } else if (ch === '}') {
      depth--;
      buf = '';
    } else {
      buf += ch;
    }
  }
  const atRules = new Set(['@media', '@keyframes', '@supports']);
  for (const { sel, depth } of selectors) {
    if (depth === 0) {
      const parts = sel.split(',').map((s) => s.trim()).filter(Boolean);
      for (const part of parts) {
        if (part.startsWith('@')) continue;
        assert.ok(
          part.startsWith('.hc-simple-dock'),
          'top-level selector is scoped: ' + part
        );
      }
    } else if (depth === 1) {
      // Inside @media (not @keyframes): every selector must also be scoped.
      if (sel.startsWith('from') || sel.startsWith('to') || /^\d+%/.test(sel)) continue;
      const parts = sel.split(',').map((s) => s.trim()).filter(Boolean);
      for (const part of parts) {
        if (part.startsWith('@')) continue;
        assert.ok(
          part.startsWith('.hc-simple-dock'),
          'media selector is scoped: ' + part
        );
      }
    }
  }
  assert.ok(![...atRules].some((a) => css.includes(a + ' print')));
});
