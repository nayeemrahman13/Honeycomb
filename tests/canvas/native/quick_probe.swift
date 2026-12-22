// Standalone, non-activating WKWebView probe for Honeycomb Lens Quick Explain.
//
// Loads the production /overlay from a loopback server, plays the native side
// of the bridge synthetically (probeNativeBridge -> native_bridge, captureRegion
// -> region_ready with synthetic geometry), waits for a rendered lesson SVG,
// captures WKWebView-only PNGs with takeSnapshot, optionally drives real range
// input events (10 -> 2 -> 0 -> 10) on the quick osmosis card, then verifies
// Clear and a mid-stream Stop/Clear leave no stale visible source.
//
// No real native app, ScreenCaptureKit capture, OCR, permissions, TCC prompt,
// or desktop capture is used. The window is borderless, never key/main, never
// activated, fully transparent (alpha 0), and ordered behind everything.
//
// Compiled by quick_probe.py with: swiftc -swift-version 5 ... -framework AppKit -framework WebKit

import AppKit
import WebKit

final class NonActivatingWindow: NSWindow {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

let guardScript = #"""
(function () {
  if (window.__hcProbeInstalled) return;
  window.__hcProbeInstalled = true;
  var log = { fetches: [], blocked: [], aborted: [], healthDone: false };
  window.__hcProbe = log;
  var origin = location.origin;
  var BLOCKED = [
    '/api/lesson/warm', '/api/lesson/illustration', '/api/capture-local-screen',
    '/api/screen-snapshot', '/api/swarm-screen', '/api/swarm-region',
    '/api/swarm-deepen', '/api/swarm-autopilot'
  ];
  function parseUrl(url) {
    try { return new URL(String(url), location.href); } catch (_e) { return null; }
  }
  function allowed(url) {
    var u = parseUrl(url);
    if (!u || u.origin !== origin) return false;
    return BLOCKED.indexOf(u.pathname) === -1;
  }
  function noteFetch(kind, raw) {
    var u = parseUrl(raw);
    var path = u ? u.pathname : '';
    log.fetches.push({ kind: kind, path: path, url: String(raw), at: performance.now() });
    return path;
  }
  var origFetch = window.fetch ? window.fetch.bind(window) : null;
  if (origFetch) {
    window.fetch = function (input, init) {
      var raw = (typeof input === 'string') ? input : ((input && input.url) || String(input));
      if (!allowed(raw)) {
        log.blocked.push({ kind: 'fetch', url: String(raw) });
        return Promise.reject(new Error('quick_probe blocked request: ' + raw));
      }
      var path = noteFetch('fetch', raw);
      try {
        if (init && init.signal && typeof init.signal.addEventListener === 'function') {
          init.signal.addEventListener('abort', function () {
            log.aborted.push({ kind: 'fetch', path: path, url: String(raw), at: performance.now() });
          });
        }
      } catch (_e) {}
      return origFetch(input, init).then(function (resp) {
        if (path === '/api/health') log.healthDone = true;
        return resp;
      }, function (err) {
        if (path === '/api/health') log.healthDone = true;
        throw err;
      });
    };
  }
  var origOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    if (!allowed(url)) {
      log.blocked.push({ kind: 'xhr', url: String(url) });
      throw new Error('quick_probe blocked xhr: ' + url);
    }
    noteFetch('xhr', url);
    return origOpen.apply(this, arguments);
  };
  if (window.WebSocket) {
    var OrigWS = window.WebSocket;
    window.WebSocket = function (url) {
      log.blocked.push({ kind: 'websocket', url: String(url) });
      throw new Error('quick_probe blocked websocket');
    };
    window.WebSocket.prototype = OrigWS.prototype;
  }
  if (window.EventSource) {
    var OrigES = window.EventSource;
    window.EventSource = function (url) {
      if (!allowed(url)) {
        log.blocked.push({ kind: 'eventsource', url: String(url) });
        throw new Error('quick_probe blocked eventsource');
      }
      noteFetch('eventsource', url);
      return new OrigES(url);
    };
    window.EventSource.prototype = OrigES.prototype;
  }
  if (navigator.sendBeacon) {
    var origBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = function (url, data) {
      if (!allowed(url)) {
        log.blocked.push({ kind: 'beacon', url: String(url) });
        return false;
      }
      return origBeacon(url, data);
    };
  }
})();
"""#

// One unified metrics script: render polling, state recording and stale checks
// all read the actually visible DOM (clipped/offscreen controls are not visible).
let metricsScript = #"""
(function () {
  function rect(el) {
    if (!el) return null;
    var r = el.getBoundingClientRect();
    return { x: +r.left.toFixed(2), y: +r.top.toFixed(2), w: +r.width.toFixed(2), h: +r.height.toFixed(2) };
  }
  function list(sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  }
  function text(el) {
    return String((el && el.textContent) || '').replace(/\s+/g, ' ').trim();
  }
  var card = document.querySelector('.hc-lesson-card');
  var cardRect = rect(card);
  function shown(el) {
    if (!el) return false;
    var r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) return false;
    if (typeof el.checkVisibility === 'function' &&
        !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    var cs = window.getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') === 0) return false;
    if (cardRect && el !== card) {
      if (r.right <= cardRect.x + 1 || r.left >= cardRect.x + cardRect.w - 1 ||
          r.bottom <= cardRect.y + 1 || r.top >= cardRect.y + cardRect.h - 1) return false;
    }
    return true;
  }
  var svgs = [];
  if (card) {
    list('.hc-lesson-beat svg', card).forEach(function (s) {
      var r = s.getBoundingClientRect();
      if (r.width > 1 && r.height > 1) {
        var titleEl = s.querySelector('title');
        svgs.push({
          rect: rect(s), visible: shown(s),
          role: s.getAttribute('role') || null,
          aria_label: s.getAttribute('aria-label') || null,
          title: titleEl ? text(titleEl) : null
        });
      }
    });
  }
  var svgBounds = null;
  if (svgs.length) {
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    svgs.forEach(function (s) {
      var r = s.rect;
      x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y);
      x1 = Math.max(x1, r.x + r.w); y1 = Math.max(y1, r.y + r.h);
    });
    svgBounds = { x: +x0.toFixed(2), y: +y0.toFixed(2), w: +(x1 - x0).toFixed(2), h: +(y1 - y0).toFixed(2) };
  }
  var controls = [];
  if (card) {
    list('button, input, select, textarea, [role="slider"], [data-hc-handle]', card).forEach(function (el) {
      if (!shown(el)) return;
      var cls = el.className && el.className.baseVal !== undefined ? el.className.baseVal : (el.className || '');
      var c = {
        tag: el.tagName.toLowerCase(),
        type: el.getAttribute('type') || null,
        cls: String(cls).slice(0, 60),
        label: String(el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120),
        disabled: !!el.disabled,
        rect: rect(el)
      };
      if (c.tag === 'input' || c.tag === 'select') {
        c.value = el.value; c.min = el.min; c.max = el.max; c.step = el.step;
      }
      controls.push(c);
    });
  }
  var readouts = [];
  if (card) {
    list('.hc-readout', card).forEach(function (el) {
      readouts.push({ text: text(el), rect: rect(el), visible: shown(el) });
    });
  }
  var promptEl = card ? card.querySelector('.hc-inter-prompt') : null;
  var prompt = promptEl ? { text: text(promptEl), rect: rect(promptEl), visible: shown(promptEl) } : null;
  var capEl = card ? card.querySelector('.hc-lesson-caption') : null;
  var caption = capEl ? { text: text(capEl), rect: rect(capEl), visible: shown(capEl) } : null;
  var subjectEl = card ? card.querySelector('.hc-lesson-subject') : null;
  var particles = {}, shapes = {};
  if (card) {
    list('.hc-lesson-beat svg .hc-particle', card).forEach(function (el) {
      var kind = el.getAttribute('data-crosses') === 'true' ? 'crossing' : 'blocked';
      var comp = el.getAttribute('data-compartment') || '?';
      var tag = el.tagName.toLowerCase();
      particles[kind] = particles[kind] || {};
      particles[kind][comp] = (particles[kind][comp] || 0) + 1;
      shapes[kind] = shapes[kind] || {};
      shapes[kind][comp] = shapes[kind][comp] || {};
      shapes[kind][comp][tag] = (shapes[kind][comp][tag] || 0) + 1;
    });
  }
  var sideLabels = {};
  if (card) {
    list('.hc-lesson-beat svg .hc-particles > g[data-compartment] > text', card).forEach(function (t) {
      var id = t.parentNode && t.parentNode.getAttribute ? t.parentNode.getAttribute('data-compartment') : null;
      if (id) sideLabels[id] = text(t);
    });
  }
  var fluxEl = card ? card.querySelector('.hc-flux-badge') : null;
  var flux = fluxEl ? {
    dir: fluxEl.getAttribute('data-flux-dir') || null,
    text: text(fluxEl),
    rect: rect(fluxEl),
    visible: shown(fluxEl)
  } : null;
  var inkSvg = document.getElementById('inkSvg');
  var inkVisible = 0;
  if (inkSvg) {
    Array.prototype.slice.call(inkSvg.children).forEach(function (ch) {
      if (ch.tagName.toLowerCase() !== 'defs') inkVisible += 1;
    });
  }
  var timing = null;
  try {
    if (window.__hcLessonTiming && typeof window.__hcLessonTiming.latest === 'function') {
      timing = window.__hcLessonTiming.latest();
    }
  } catch (_e) { timing = null; }
  var lessonCards = document.querySelectorAll('.hc-lesson-card').length;
  var canvasCards = document.querySelectorAll('.hc-canvas-card').length;
  var pins = document.querySelectorAll('button.hc-pin, .hc-pin-pop').length;
  var qobjs = document.querySelectorAll('.hc-qobj').length;
  var visibleLessonSvgs = document.querySelectorAll('.hc-lesson-card .hc-lesson-beat svg').length;
  var stale = (lessonCards > 0) || (visibleLessonSvgs > 0) || (canvasCards > 0) ||
    (pins > 0) || (qobjs > 0) || (inkVisible > 0);
  return JSON.stringify({
    ready: document.readyState,
    viewport: { w: window.innerWidth, h: window.innerHeight, dpr: window.devicePixelRatio || 1 },
    card: cardRect,
    card_aria_label: card ? (card.getAttribute('aria-label') || null) : null,
    quick_view: !!(card && card.getAttribute('data-quick') === 'true'),
    compact: !!(card && card.getAttribute('data-compact') === 'true'),
    placement: card ? (card.getAttribute('data-placement') || null) : null,
    animating: !!(card && card.getAttribute('data-animating') === 'true'),
    is_new_count: card ? card.querySelectorAll('.hc-lesson-beat.is-new').length : 0,
    subject: subjectEl ? text(subjectEl) : null,
    beats: card ? list('.hc-lesson-beat', card).length : 0,
    captions: card ? list('.hc-lesson-caption', card).map(function (c) { return text(c).slice(0, 200); }) : [],
    caption: caption,
    svg_count: svgs.length,
    svgs: svgs,
    svg_bounds: svgBounds,
    controls: controls,
    readouts: readouts,
    prompt: prompt,
    particles: particles,
    shapes: shapes,
    side_labels: sideLabels,
    flux: flux,
    timing: timing,
    lesson_cards: lessonCards,
    canvas_cards: canvasCards,
    pins: pins,
    qobjs: qobjs,
    ink_svg_visible_children: inkVisible,
    stale_visible_source: stale,
    probe: window.__hcProbe || null
  });
})()
"""#

let lassoScript = #"""
(function (pid) {
  window.__hcNativeEvent({ type: 'lasso' });
  var canvas = document.getElementById('paintCanvas');
  if (!canvas) return 'no-paint-canvas';
  var orig = canvas.setPointerCapture;
  canvas.setPointerCapture = function () {};
  var W = window.innerWidth, H = window.innerHeight;
  var x1 = W * 0.098, y1 = H * 0.196, x2 = W * 0.702, y2 = H * 0.254;
  function ev(type, x, y, buttons) {
    return new PointerEvent(type, {
      bubbles: true, cancelable: true, pointerId: pid, pointerType: 'mouse',
      isPrimary: true, clientX: x, clientY: y, button: 0, buttons: buttons
    });
  }
  canvas.dispatchEvent(ev('pointerdown', x1, y1, 1));
  canvas.dispatchEvent(ev('pointermove', (x1 + x2) / 2, y1, 1));
  canvas.dispatchEvent(ev('pointermove', x2, y1, 1));
  canvas.dispatchEvent(ev('pointermove', x2, y2, 1));
  canvas.dispatchEvent(ev('pointermove', x1, y2, 1));
  canvas.dispatchEvent(ev('pointerup', x1, y2, 0));
  canvas.setPointerCapture = orig;
  return 'dispatched';
})(PID)
"""#

let rangeScript = #"""
(function (value) {
  var range = document.querySelector('.hc-lesson-card input.hc-range') ||
    document.querySelector('.hc-lesson-card input[type="range"]');
  if (!range) return 'no-range';
  var setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
  setter.call(range, String(value));
  range.dispatchEvent(new Event('input', { bubbles: true }));
  range.dispatchEvent(new Event('change', { bubbles: true }));
  return 'dispatched';
})(VALUE)
"""#

func asDouble(_ value: Any?) -> Double? {
    if let n = value as? NSNumber { return n.doubleValue }
    if let d = value as? Double { return d }
    if let i = value as? Int { return Double(i) }
    if let s = value as? String, let d = Double(s) { return d }
    return nil
}

func asBool(_ value: Any?) -> Bool {
    if let b = value as? Bool { return b }
    if let n = value as? NSNumber { return n.boolValue }
    return false
}

func round2(_ value: Double) -> Double {
    return (value * 100.0).rounded() / 100.0
}

func jsonString(_ object: Any) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: object, options: []),
          let text = String(data: data, encoding: .utf8) else {
        return "{}"
    }
    return text
}

final class Probe: NSObject, WKNavigationDelegate, WKScriptMessageHandler {
    let config: [String: Any]
    let outDir: String
    let prefix: String
    let resultPath: String
    let timeoutS: Double
    let stopAfterRegionMs: Double
    let stopWaitMs: Double
    let viewWidth: Double
    let viewHeight: Double
    let sourceBlocks: [[String: Any]]
    let cropRect: [String: Any]
    let fixturePrompt: String
    let cropB64: String
    let rangeStates: [[String: Any]]
    var cropUsed: [String: Any]?

    let t0 = DispatchTime.now().uptimeNanoseconds
    var marks: [String: Double] = [:]
    var webView: WKWebView!
    var window: NonActivatingWindow!
    var pollTimer: Timer?
    var watchdogTimer: Timer?
    var phase = "loading"
    var captureCount = 0
    var bridgeSent = false
    var bridgeSentAt: Double?
    var healthSeenAt: Double?
    var finalObservedAt: Double?
    var openedFullLesson = false
    var settleLastRect: [Double]?
    var settleStablePolls = 0
    var lastRenderMetrics: [String: Any]?
    var renderedMetrics: [String: Any]?
    var clearedMetrics: [String: Any]?
    var stopMetrics: [String: Any]?
    var captures: [String: Any] = [:]
    var rangeStateResults: [[String: Any]] = []
    var pendingRangeIndex = 0
    var pendingRangeValue: Double = 0
    var pendingRangeStartedAt: Double = 0
    var pendingRangeLastSig = ""
    var pendingRangeStableCount = 0
    var blockedCaptureScreen = 0
    var stopMaxVisibleCards = 0
    var stopMaxVisibleSvgs = 0
    var stopClearSentAt: Double?
    var frontmostBeforePid: Int32 = 0
    var appBecameActive = false
    var finished = false

    init(config: [String: Any]) {
        self.config = config
        self.outDir = (config["outDir"] as? String) ?? NSTemporaryDirectory()
        self.prefix = (config["prefix"] as? String) ?? "probe"
        self.resultPath = (config["resultPath"] as? String) ?? ((self.outDir as NSString).appendingPathComponent("result.json"))
        self.timeoutS = asDouble(config["timeoutS"]) ?? 25.0
        self.stopAfterRegionMs = asDouble(config["stopAfterRegionMs"]) ?? 180.0
        self.stopWaitMs = asDouble(config["stopWaitMs"]) ?? 2200.0
        self.viewWidth = asDouble(config["width"]) ?? 1440.0
        self.viewHeight = asDouble(config["height"]) ?? 900.0
        self.sourceBlocks = (config["sourceBlocks"] as? [[String: Any]]) ?? []
        self.cropRect = (config["cropRect"] as? [String: Any]) ?? ["x": 0.05, "y": 0.15, "w": 0.7, "h": 0.2]
        self.fixturePrompt = (config["prompt"] as? String) ?? ""
        self.cropB64 = (config["cropB64"] as? String) ?? "ZmFrZQ=="
        self.rangeStates = (config["rangeStates"] as? [[String: Any]]) ?? []
        super.init()
    }

    func nowMs() -> Double {
        return Double(DispatchTime.now().uptimeNanoseconds - t0) / 1_000_000.0
    }

    func mark(_ name: String) {
        if NSApp.isActive { appBecameActive = true }
        if marks[name] == nil { marks[name] = round2(nowMs()) }
    }

    func start() {
        let front = NSWorkspace.shared.frontmostApplication
        frontmostBeforePid = front?.processIdentifier ?? 0
        mark("probe_start")

        let frame = NSRect(x: 0, y: 0, width: viewWidth, height: viewHeight)
        window = NonActivatingWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.ignoresMouseEvents = true
        window.hasShadow = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.alphaValue = 0.0
        window.level = NSWindow.Level(rawValue: NSWindow.Level.normal.rawValue - 1)

        let wc = WKWebViewConfiguration()
        wc.userContentController.add(self, name: "honeycomb")
        wc.userContentController.addUserScript(
            WKUserScript(source: guardScript, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        )
        webView = WKWebView(frame: frame, configuration: wc)
        webView.navigationDelegate = self
        window.contentView = webView
        window.orderBack(nil)

        let watchdog = Timer(timeInterval: 0.25, repeats: true) { [weak self] _ in
            guard let self = self else { return }
            if self.nowMs() > self.timeoutS * 1000.0 {
                self.fail("watchdog timeout after \(Int(self.timeoutS))s in phase=\(self.phase)")
            }
        }
        watchdogTimer = watchdog
        RunLoop.main.add(watchdog, forMode: .common)

        guard let url = URL(string: (config["url"] as? String) ?? "") else {
            fail("invalid url in config")
            return
        }
        mark("load_requested")
        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10.0))
    }

    // MARK: - Navigation

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        mark("page_did_finish")
        startPolling(interval: 0.05, selector: #selector(pollLoad))
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fail("navigation failed: \(error.localizedDescription)")
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        fail("provisional navigation failed: \(error.localizedDescription)")
    }

    func startPolling(interval: Double, selector: Selector) {
        pollTimer?.invalidate()
        let timer = Timer(timeInterval: interval, target: self, selector: selector, userInfo: nil, repeats: true)
        pollTimer = timer
        RunLoop.main.add(timer, forMode: .common)
    }

    func stopPolling() {
        pollTimer?.invalidate()
        pollTimer = nil
    }

    // MARK: - Bridge (synthetic native side)

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let type = body["type"] as? String else { return }
        DispatchQueue.main.async { [weak self] in
            self?.handleNativeMessage(body, type: type)
        }
    }

    func handleNativeMessage(_ body: [String: Any], type: String) {
        switch type.lowercased() {
        case "probenativebridge":
            if !bridgeSent {
                sendNativeEvent(["type": "native_bridge", "enabled": true]) { [weak self] ok in
                    guard let self = self else { return }
                    self.bridgeSent = ok
                    if ok {
                        self.bridgeSentAt = self.nowMs()
                        self.mark("native_bridge_sent")
                    }
                }
            }
        case "captureregion":
            handleCaptureRegion(body)
        case "capturescreen":
            blockedCaptureScreen += 1
            if let rid = body["request_id"] as? String {
                sendNativeEvent([
                    "type": "error",
                    "reason": "quick_probe_blocked",
                    "message": "quick_probe blocks full-screen capture",
                    "request_id": rid
                ], completion: nil)
            }
        default:
            break
        }
    }

    func sendNativeEvent(_ object: [String: Any], completion: ((Bool) -> Void)?) {
        let js = "window.__hcNativeEvent(\(jsonString(object)));"
        webView.evaluateJavaScript(js) { _, error in
            if let error = error {
                fputs("[quick_probe] evaluateJavaScript error: \(error.localizedDescription)\n", stderr)
                completion?(false)
            } else {
                completion?(true)
            }
        }
    }

    func handleCaptureRegion(_ body: [String: Any]) {
        captureCount += 1
        if captureCount == 1 { mark("capture_request_received") }
        let crop = (body["crop"] as? [String: Any]) ?? cropRect
        cropUsed = crop
        let reqId = (body["request_id"] as? String) ?? ""
        let epoch = asDouble(body["client_epoch"]) ?? 0
        let prompt = (body["prompt"] as? String) ?? fixturePrompt
        var blockMap: [String: Any] = [:]
        var occupancy: [[String: Any]] = []
        var texts: [String] = []
        for b in sourceBlocks {
            guard let id = b["id"] as? String else { continue }
            let r: [String: Any] = [
                "x": asDouble(b["x"]) ?? 0, "y": asDouble(b["y"]) ?? 0,
                "w": asDouble(b["w"]) ?? 0, "h": asDouble(b["h"]) ?? 0
            ]
            blockMap[id] = r
            occupancy.append(r)
            if let t = b["text"] as? String { texts.append(t) }
        }
        let geometry: [String: Any] = [
            "display_id": 1, "generation": 1,
            "blocks": blockMap, "occupancy": occupancy,
            "free_zones": [] as [Any], "pointer": ["x": 0.5, "y": 0.5]
        ]
        let regionReady: [String: Any] = [
            "type": "region_ready", "crop_b64": cropB64, "crop_rect": crop,
            "ocr_text": texts.joined(separator: " "), "prompt": prompt,
            "has_user_ink": false, "request_id": reqId, "client_epoch": Int(epoch),
            "display_id": 1, "generation": 1, "geometry": geometry, "ocr_blocks": sourceBlocks
        ]
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.01) { [weak self] in
            guard let self = self else { return }
            self.sendNativeEvent(regionReady) { ok in
                if ok && self.captureCount == 1 { self.mark("region_ready_sent_1") }
            }
        }
        if captureCount == 2 {
            DispatchQueue.main.asyncAfter(deadline: .now() + stopAfterRegionMs / 1000.0) { [weak self] in
                guard let self = self else { return }
                self.phase = "stopping"
                self.stopClearSentAt = self.nowMs()
                self.mark("stop_clear_sent")
                self.sendNativeEvent(["type": "clear"], completion: nil)
                self.startPolling(interval: 0.1, selector: #selector(self.pollStop))
                DispatchQueue.main.asyncAfter(deadline: .now() + self.stopWaitMs / 1000.0) { [weak self] in
                    self?.finishStop()
                }
            }
        }
    }

    // MARK: - Loading, rendering and range-state polls

    @objc func pollLoad() {
        let js = """
        JSON.stringify({
          hasNative: typeof window.__hcNativeEvent === 'function',
          hasRuntime: !!(window.HoneycombLessonRuntime && window.HoneycombLessonContract),
          healthDone: !!(window.__hcProbe && window.__hcProbe.healthDone)
        })
        """
        webView.evaluateJavaScript(js) { [weak self] value, error in
            guard let self = self else { return }
            guard error == nil, let text = value as? String,
                  let data = text.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
            let healthDone = asBool(obj["healthDone"])
            if healthDone && self.healthSeenAt == nil { self.healthSeenAt = self.nowMs() }
            guard asBool(obj["hasNative"]), asBool(obj["hasRuntime"]), healthDone, self.bridgeSent else { return }
            let bridgeAt = self.bridgeSentAt ?? self.nowMs()
            let healthAt = self.healthSeenAt ?? self.nowMs()
            if self.nowMs() - max(bridgeAt, healthAt) < 90.0 { return }
            self.stopPolling()
            self.startPhase1()
        }
    }

    func dispatchLasso(pointerId: Int, completion: @escaping (Bool) -> Void) {
        let js = lassoScript.replacingOccurrences(of: "PID", with: String(pointerId))
        webView.evaluateJavaScript(js) { value, error in
            if let error = error {
                self.fail("synthetic lasso dispatch failed: \(error.localizedDescription)")
                completion(false)
                return
            }
            if let s = value as? String, s != "dispatched" {
                self.fail("synthetic lasso dispatch returned \(s)")
                completion(false)
                return
            }
            completion(true)
        }
    }

    func startPhase1() {
        phase = "rendering"
        mark("selection_start")
        dispatchLasso(pointerId: 7) { [weak self] ok in
            guard let self = self, ok else { return }
            self.startPolling(interval: 0.05, selector: #selector(self.pollRender))
        }
    }

    func fetchMetrics(_ completion: @escaping ([String: Any]?) -> Void) {
        webView.evaluateJavaScript(metricsScript) { value, error in
            guard error == nil, let text = value as? String,
                  let data = text.data(using: .utf8),
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                completion(nil)
                return
            }
            completion(obj)
        }
    }

    @objc func pollRender() {
        fetchMetrics { [weak self] metrics in
            guard let self = self, let metrics = metrics else { return }
            self.lastRenderMetrics = metrics
            let timing = metrics["timing"] as? [String: Any]
            let flags = timing?["flags"] as? [String: Any]
            let isFinal = asBool(flags?["final"])
            let closed = asBool(timing?["closed"])
            let svgCount = Int(asDouble(metrics["svg_count"]) ?? 0)
            let card = metrics["card"] as? [String: Any]
            let hasCard = card != nil && (asDouble(card?["w"]) ?? 0) > 1 && (asDouble(card?["h"]) ?? 0) > 1
            // Full mode can intentionally start as a pin. Exercise the same
            // Open lesson button as the reader and record that extra action.
            // The quick case must be immediately visible on this fixture.
            if isFinal && closed && hasCard && asBool(metrics["compact"]) {
                if asBool(self.config["quick"]) {
                    self.fail("Quick explanation collapsed to a pin")
                } else if !self.openedFullLesson {
                    self.openedFullLesson = true
                    self.mark("full_lesson_open_clicked")
                    self.webView.evaluateJavaScript("document.querySelector('.hc-lesson-expand').click()") { _, error in
                        if let error = error { self.fail("Open lesson failed: \(error)") }
                    }
                }
                return
            }
            guard isFinal && closed && hasCard && svgCount > 0 else { return }
            if self.finalObservedAt == nil {
                self.finalObservedAt = self.nowMs()
                self.mark("final_dom_observed")
            }
            let rectVals: [Double] = [
                asDouble(card?["x"]) ?? 0, asDouble(card?["y"]) ?? 0,
                asDouble(card?["w"]) ?? 0, asDouble(card?["h"]) ?? 0
            ]
            let animating = asBool(metrics["animating"])
            let isNew = Int(asDouble(metrics["is_new_count"]) ?? 0)
            if !animating && isNew == 0 {
                if let last = self.settleLastRect, last == rectVals {
                    self.settleStablePolls += 1
                } else {
                    self.settleStablePolls = 1
                    self.settleLastRect = rectVals
                }
            } else {
                self.settleStablePolls = 0
                self.settleLastRect = nil
            }
            let sinceFinal = self.nowMs() - (self.finalObservedAt ?? self.nowMs())
            if self.settleStablePolls >= 2 && sinceFinal >= 200.0 {
                self.stopPolling()
                self.finishRender(metrics)
            }
        }
    }

    func clampedCardRect(_ card: [String: Any], metrics: [String: Any]) -> CGRect? {
        let vw = asDouble((metrics["viewport"] as? [String: Any])?["w"]) ?? viewWidth
        let vh = asDouble((metrics["viewport"] as? [String: Any])?["h"]) ?? viewHeight
        let x = max(0, min(vw - 1, asDouble(card["x"]) ?? 0))
        let y = max(0, min(vh - 1, asDouble(card["y"]) ?? 0))
        let w = max(0, min(vw - x, asDouble(card["w"]) ?? 0))
        let h = max(0, min(vh - y, asDouble(card["h"]) ?? 0))
        guard w > 1 && h > 1 else { return nil }
        return CGRect(x: x, y: y, width: w, height: h)
    }

    func finishRender(_ metrics: [String: Any]) {
        mark("render_settled")
        renderedMetrics = metrics
        guard let card = metrics["card"] as? [String: Any] else {
            fail("no card bounds in rendered metrics")
            return
        }
        guard let rect = clampedCardRect(card, metrics: metrics) else {
            fail("rendered card bounds invalid after clamp")
            return
        }
        phase = "snapshot_rendered"
        takeSnapshot(rect: rect, name: "rendered") { [weak self] info in
            guard let self = self else { return }
            self.captures["rendered"] = info
            self.mark("rendered_snapshot_done")
            if !asBool(info["ok"]) {
                self.fail("rendered takeSnapshot failed: \(String(describing: info["error"]))")
                return
            }
            self.runRangeState(index: 0)
        }
    }

    // MARK: - Range state sequence (quick osmosis)

    func runRangeState(index: Int) {
        if index >= rangeStates.count {
            startClear()
            return
        }
        let spec = rangeStates[index]
        if index == 0 {
            fetchMetrics { [weak self] metrics in
                guard let self = self, let metrics = metrics else {
                    self?.fail("could not read metrics for initial range state")
                    return
                }
                self.captureRangeState(index: index, spec: spec, metrics: metrics)
            }
            return
        }
        let value = asDouble(spec["value"]) ?? 0
        let js = rangeScript.replacingOccurrences(of: "VALUE", with: String(format: "%g", value))
        webView.evaluateJavaScript(js) { [weak self] result, error in
            guard let self = self else { return }
            if let error = error {
                self.fail("range event dispatch failed: \(error.localizedDescription)")
                return
            }
            if let s = result as? String, s != "dispatched" {
                self.fail("range event dispatch returned \(s)")
                return
            }
            self.pendingRangeIndex = index
            self.pendingRangeValue = value
            self.pendingRangeStartedAt = self.nowMs()
            self.pendingRangeLastSig = ""
            self.pendingRangeStableCount = 0
            self.startPolling(interval: 0.05, selector: #selector(self.pollRange))
        }
    }

    func stateSignature(_ metrics: [String: Any]) -> String {
        let keys = ["card", "compact", "caption", "controls", "readouts", "prompt",
                    "particles", "shapes", "side_labels", "flux"]
        var subset: [String: Any] = [:]
        for key in keys { subset[key] = metrics[key] ?? NSNull() }
        guard let data = try? JSONSerialization.data(withJSONObject: subset, options: [.sortedKeys]),
              let text = String(data: data, encoding: .utf8) else { return "" }
        return text
    }

    @objc func pollRange() {
        fetchMetrics { [weak self] metrics in
            guard let self = self, let metrics = metrics else { return }
            let sig = self.stateSignature(metrics)
            if sig == self.pendingRangeLastSig {
                self.pendingRangeStableCount += 1
            } else {
                self.pendingRangeLastSig = sig
                self.pendingRangeStableCount = 1
            }
            let elapsed = self.nowMs() - self.pendingRangeStartedAt
            if elapsed >= 120.0 && self.pendingRangeStableCount >= 2 {
                self.stopPolling()
                let idx = self.pendingRangeIndex
                let spec = self.rangeStates[idx]
                self.captureRangeState(index: idx, spec: spec, metrics: metrics)
            } else if elapsed > 2500.0 {
                self.stopPolling()
                self.fail("range move to \(self.pendingRangeValue) did not settle")
            }
        }
    }

    func compactStateMetrics(_ metrics: [String: Any]) -> [String: Any] {
        var out: [String: Any] = [:]
        for key in ["viewport", "card", "card_aria_label", "quick_view", "compact", "placement",
                    "subject", "beats", "caption", "svg_count", "svgs", "svg_bounds",
                    "controls", "readouts", "prompt", "particles", "shapes", "side_labels",
                    "flux", "timing", "stale_visible_source"] {
            if let value = metrics[key] { out[key] = value }
        }
        let probe = (metrics["probe"] as? [String: Any]) ?? [:]
        let fetches = (probe["fetches"] as? [[String: Any]]) ?? []
        let paths = fetches.compactMap { $0["path"] as? String }
        out["planning"] = [
            "region_fetches": paths.filter { $0 == "/api/explain-region" }.count,
            "swarm_fetches": paths.filter { $0.hasPrefix("/api/swarm") || $0 == "/api/explain-screen" }.count,
            "blocked": probe["blocked"] ?? []
        ]
        return out
    }

    func captureRangeState(index: Int, spec: [String: Any], metrics: [String: Any]) {
        let label = (spec["label"] as? String) ?? "s\(index)"
        guard let card = metrics["card"] as? [String: Any],
              let rect = clampedCardRect(card, metrics: metrics) else {
            fail("invalid card bounds in range state \(label)")
            return
        }
        let name = "range_" + label
        takeSnapshot(rect: rect, name: name) { [weak self] info in
            guard let self = self else { return }
            self.captures[name] = info
            self.rangeStateResults.append([
                "label": label,
                "target": spec["value"] ?? NSNull(),
                "dispatched": index > 0,
                "metrics": self.compactStateMetrics(metrics),
                "snapshot": info,
                "at_ms": round2(self.nowMs())
            ])
            if !asBool(info["ok"]) {
                self.fail("range snapshot \(name) failed: \(String(describing: info["error"]))")
                return
            }
            self.runRangeState(index: index + 1)
        }
    }

    func takeSnapshot(rect: CGRect?, name: String, completion: @escaping ([String: Any]) -> Void) {
        let cfg = WKSnapshotConfiguration()
        if let r = rect { cfg.rect = r }
        let started = nowMs()
        webView.takeSnapshot(with: cfg) { image, error in
            let elapsed = round2(self.nowMs() - started)
            guard error == nil, let image = image,
                  let tiff = image.tiffRepresentation,
                  let rep = NSBitmapImageRep(data: tiff),
                  let png = rep.representation(using: .png, properties: [:]) else {
                completion(["ok": false, "error": String(describing: error), "elapsed_ms": elapsed])
                return
            }
            let path = (self.outDir as NSString).appendingPathComponent("\(self.prefix)_\(name).png")
            do {
                try png.write(to: URL(fileURLWithPath: path), options: .atomic)
            } catch {
                completion(["ok": false, "error": "write failed: \(error.localizedDescription)", "elapsed_ms": elapsed])
                return
            }
            var info: [String: Any] = [
                "ok": true, "path": path,
                "width_px": rep.pixelsWide, "height_px": rep.pixelsHigh,
                "bytes": png.count, "elapsed_ms": elapsed
            ]
            if let r = rect {
                info["rect_points"] = [round2(r.origin.x), round2(r.origin.y), round2(r.size.width), round2(r.size.height)]
            }
            completion(info)
        }
    }

    // MARK: - Clear verification

    func startClear() {
        phase = "clearing"
        mark("clear_sent")
        sendNativeEvent(["type": "clear"], completion: nil)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) { [weak self] in
            self?.pollClearOnce(attemptsLeft: 40)
        }
    }

    func pollClearOnce(attemptsLeft: Int) {
        fetchMetrics { [weak self] metrics in
            guard let self = self, let metrics = metrics else { return }
            let stale = asBool(metrics["stale_visible_source"])
            let cards = Int(asDouble(metrics["lesson_cards"]) ?? 0)
            let svgs = Int(asDouble(metrics["svg_count"]) ?? 0)
            if !stale && cards == 0 && svgs == 0 {
                self.clearedMetrics = metrics
                self.mark("clear_verified")
                self.takeSnapshot(rect: nil, name: "cleared") { [weak self] info in
                    guard let self = self else { return }
                    self.captures["cleared"] = info
                    if !asBool(info["ok"]) {
                        self.fail("cleared takeSnapshot failed: \(String(describing: info["error"]))")
                        return
                    }
                    self.startPhase2()
                }
                return
            }
            if attemptsLeft <= 0 {
                self.clearedMetrics = metrics
                self.fail("Clear left visible stale source (cards=\(cards), svgs=\(svgs), stale=\(stale))")
                return
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in
                self?.pollClearOnce(attemptsLeft: attemptsLeft - 1)
            }
        }
    }

    // MARK: - Stop/Clear mid-stream verification

    func startPhase2() {
        phase = "midstream_rendering"
        mark("second_selection_start")
        dispatchLasso(pointerId: 8) { _ in }
    }

    @objc func pollStop() {
        fetchMetrics { [weak self] metrics in
            guard let self = self, let metrics = metrics, self.stopClearSentAt != nil else { return }
            let cards = Int(asDouble(metrics["lesson_cards"]) ?? 0)
            let svgs = Int(asDouble(metrics["svg_count"]) ?? 0)
            self.stopMaxVisibleCards = max(self.stopMaxVisibleCards, cards)
            self.stopMaxVisibleSvgs = max(self.stopMaxVisibleSvgs, svgs)
        }
    }

    func finishStop() {
        stopPolling()
        fetchMetrics { [weak self] metrics in
            guard let self = self, let metrics = metrics else {
                self?.fail("could not read metrics after mid-stream Stop/Clear")
                return
            }
            let cards = Int(asDouble(metrics["lesson_cards"]) ?? 0)
            let svgs = Int(asDouble(metrics["svg_count"]) ?? 0)
            self.stopMaxVisibleCards = max(self.stopMaxVisibleCards, cards)
            self.stopMaxVisibleSvgs = max(self.stopMaxVisibleSvgs, svgs)
            self.stopMetrics = metrics
            self.mark("stop_verified")
            self.phase = "snapshot_stopped"
            self.takeSnapshot(rect: nil, name: "stopped") { [weak self] info in
                guard let self = self else { return }
                self.captures["stopped"] = info
                if !asBool(info["ok"]) {
                    self.fail("stopped takeSnapshot failed: \(String(describing: info["error"]))")
                    return
                }
                self.finishSuccess()
            }
        }
    }

    // MARK: - Result

    func baseResult() -> [String: Any] {
        var out: [String: Any] = [:]
        out["synthetic"] = true
        out["note"] = "Synthetic WKWebView timing only: selection is a synthetic lasso dispatched in a standalone non-activating WKWebView; no ScreenCaptureKit capture, OCR, permissions, or live provider/network time is included. Model output is a deterministic loopback fixture."
        out["url"] = config["url"] ?? ""
        out["prefix"] = prefix
        out["phase"] = phase
        out["marks_ms"] = marks
        out["blocked_capture_screen"] = blockedCaptureScreen
        out["bridge_sent"] = bridgeSent
        let frontAfter = NSWorkspace.shared.frontmostApplication
        let frontAfterPid = frontAfter?.processIdentifier ?? 0
        let selfPid = getpid()
        out["window"] = [
            "app_active": NSApp.isActive,
            "app_became_active": appBecameActive || NSApp.isActive,
            "frontmost_was_self_before": frontmostBeforePid == selfPid,
            "frontmost_was_self_after": frontAfterPid == selfPid,
            "alpha": 0.0,
            "frame_points": [viewWidth, viewHeight]
        ]
        if let v = renderedMetrics { out["rendered"] = v }
        if let v = lastRenderMetrics, renderedMetrics == nil { out["last_render_metrics"] = v }
        if let v = clearedMetrics { out["cleared"] = v }
        if let v = stopMetrics { out["stopped"] = v }
        out["range_states"] = rangeStateResults
        out["crop_rect"] = cropUsed ?? cropRect
        out["captures"] = captures
        out["stop_max_visible_cards_during_wait"] = stopMaxVisibleCards
        out["stop_max_visible_svgs_during_wait"] = stopMaxVisibleSvgs
        out["deltas_ms"] = computeDeltas()
        out["total_ms"] = round2(nowMs())
        return out
    }

    func computeDeltas() -> [String: Double] {
        var d: [String: Double] = [:]
        func span(_ name: String, _ a: String, _ b: String) {
            if let x = marks[a], let y = marks[b] { d[name] = round2(y - x) }
        }
        span("selection_to_capture_request_ms", "selection_start", "capture_request_received")
        span("capture_request_to_region_ready_ms", "capture_request_received", "region_ready_sent_1")
        span("region_ready_to_final_dom_ms", "region_ready_sent_1", "final_dom_observed")
        span("region_ready_to_snapshot_done_ms", "region_ready_sent_1", "rendered_snapshot_done")
        span("selection_to_snapshot_done_ms", "selection_start", "rendered_snapshot_done")
        span("stop_clear_sent_to_stop_verified_ms", "stop_clear_sent", "stop_verified")
        return d
    }

    func finishSuccess() {
        guard !finished else { return }
        finished = true
        watchdogTimer?.invalidate()
        stopPolling()
        var out = baseResult()
        out["ok"] = true
        writeResult(out)
        exit(0)
    }

    func fail(_ message: String) {
        guard !finished else { return }
        finished = true
        watchdogTimer?.invalidate()
        stopPolling()
        var out = baseResult()
        out["ok"] = false
        out["error"] = message
        writeResult(out)
        fputs("[quick_probe] FAIL: \(message)\n", stderr)
        exit(2)
    }

    func writeResult(_ object: [String: Any]) {
        do {
            let data = try JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys])
            try data.write(to: URL(fileURLWithPath: resultPath), options: .atomic)
        } catch {
            fputs("[quick_probe] could not write result: \(error.localizedDescription)\n", stderr)
        }
    }
}

guard CommandLine.arguments.count >= 2 else {
    fputs("usage: quick_probe <config.json>\n", stderr)
    exit(2)
}
let configPath = CommandLine.arguments[1]
let configData: Data
do {
    configData = try Data(contentsOf: URL(fileURLWithPath: configPath))
} catch {
    fputs("[quick_probe] cannot read config: \(error.localizedDescription)\n", stderr)
    exit(2)
}
guard let configObj = try? JSONSerialization.jsonObject(with: configData) as? [String: Any] else {
    fputs("[quick_probe] config is not a JSON object\n", stderr)
    exit(2)
}
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let probe = Probe(config: configObj)
DispatchQueue.main.async { probe.start() }
app.run()
