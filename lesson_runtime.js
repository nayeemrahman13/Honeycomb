/* Honeycomb Lens generative diagrams runtime (v2) — the WebKit renderer.
 *
 * UMD/CommonJS: works via require() in Node and via <script> in a browser,
 * exposing globalThis.HoneycombLessonRuntime. Requires lesson_contract.js
 * (HoneycombLessonContract) to be loaded first.
 *
 * The model never writes SVG. This runtime composes validated elements into
 * SVG at paint time, measures text, routes links between node boxes, samples
 * plot curves, and mounts trusted local interactions. It never performs
 * network calls. Later revisions never reset the learner's edits (params,
 * chosen options, current step, revealed elements persist by stable id).
 *
 * Pure state API (no DOM — Node-testable):
 *   createLessonState(), applyLessonUpdate(state, event, options),
 *   applyLessonAsset(state, event),
 *   reduceLessonEvent(state, action), computeView(lessonState),
 *   renderBeatSvg(beat, view, options), measureLesson(lesson, view, options)
 *
 * DOM API:
 *   createLessonCanvas(host, adapters) ->
 *     {accept, acceptAsset, updateGeometry, clear, dispose, getState, getElement}
 *
 * Adapters (same shape as the v1 canvas runtime):
 *   solveLayout(viewport, obstacles, scenes), getViewport(), getObstacles(),
 *   getFallbackRect(scene), getAnchorRect(anchor, scene), getSourceIds(event),
 *   isVerifiedCrop(event), prefersReducedMotion(), onSourceHighlight(info),
 *   onGeometryChanged(geometry), onLessonOwned(info), onRejected(info),
 *   onLocalInteraction(info), onOutcomeChange(info), onStatusChange(info)
 *   isQuickExplain(update) — optional; truthy only when the parent negotiated
 *     THIS update as a Quick Explain request (per active request, supplied by
 *     the host in overlay.html). May return "picture" or "sentence" to pick
 *     the compact composition directly; quickComposition(update) overrides,
 *     and both default to "picture". Without the adapter the presentation is
 *     exactly the existing full lesson card (Editorial included).
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory(require("./lesson_contract.js"));
  } else {
    root.HoneycombLessonRuntime = factory(root.HoneycombLessonContract);
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function (contract) {
  "use strict";

  if (!contract || typeof contract.validateLessonUpdate !== "function") {
    throw new Error("HoneycombLessonRuntime requires HoneycombLessonContract (lesson_contract.js)");
  }

  var VERSION = 2;

  /* Visual constants (CSS px; the card width adapts via options.cardWidth). */
  var CARD_WIDTH = 400;
  /* Ink-mode board widths tried in order before falling back to the panel;
     the SVG board is 48 px narrower than the card (padding). */
  var INK_WIDTHS = [520, 460, 400, 340];
  var VISUAL_PAD = 12;
  var LINE_GAP = 8;
  var NODE_H = 30;
  var NODE_PAD_X = 12;
  var FONT = "ui-sans-serif, -apple-system, 'Helvetica Neue', Arial, sans-serif";
  var FONT_MONO = "ui-monospace, 'SF Mono', Menlo, monospace";
  var TONES = ["#6ee7ff", "#ffbb72", "#a99bff", "#ff89b3"]; // 4-tone accents
  var INK = "#f4f7ff";
  var INK_SOFT = "#b6c6dc";
  var TWO_PI = Math.PI * 2;
  var ANIM_CYCLE_MS = 3200;

  /* Crisp geometric 24×24 SVG icon registry covering all 60 NODE_ICONS.
     Each entry returns inline vector markup using currentColor only. */
  var ICON_PATHS = {
    arrow: '<path d="M5 12h13m-5-5 5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/>',
    atom: '<circle cx="12" cy="12" r="2.2" fill="currentColor"/><ellipse cx="12" cy="12" rx="9" ry="3.8" fill="none" stroke="currentColor" stroke-width="1.5"/><ellipse cx="12" cy="12" rx="9" ry="3.8" transform="rotate(60 12 12)" fill="none" stroke="currentColor" stroke-width="1.5"/><ellipse cx="12" cy="12" rx="9" ry="3.8" transform="rotate(120 12 12)" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    battery: '<rect x="3" y="7" width="16" height="10" rx="2" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7"/><path d="M21 10v4" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><path d="M7 10v4m4-4v4" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>',
    bolt: '<path d="M13 2 5.5 13H11l-1 9 8.5-11H13z" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H12v17H6.5A2.5 2.5 0 0 0 4 21V5.5Zm16 0A2.5 2.5 0 0 0 17.5 3H12v17h5.5a2.5 2.5 0 0 1 2.5 1V5.5Z" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>',
    brain: '<path d="M12 5a3 3 0 0 0-5.2 1.2A3 3 0 0 0 5 11.5a3.2 3.2 0 0 0 .8 5A3 3 0 0 0 11 19h1V5Zm0 0a3 3 0 0 1 5.2 1.2A3 3 0 0 1 19 11.5a3.2 3.2 0 0 1-.8 5A3 3 0 0 1 13 19h-1V5Z" fill="currentColor" fill-opacity="0.14" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M8.5 10.5c1 .5 1.8.2 2.2-.4m4.8.4c-1 .5-1.8.2-2.2-.4M8.2 14.5c1-.4 2-.2 2.5.4m5.1-.4c-1-.4-2-.2-2.5.4" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    bridge: '<path d="M3 16h18M5 16V9m14 7V9M5 13c2.5-3.2 4.5-4.5 7-4.5s4.5 1.3 7 4.5M9 16v-3m6 3v-3" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    bulb: '<path d="M9 17.5h6M10 20.5h4M12 3a6 6 0 0 0-3.5 10.9c.7.5 1.1 1.3 1.2 2.1h4.6c.1-.8.5-1.6 1.2-2.1A6 6 0 0 0 12 3Z" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    cell: '<ellipse cx="12" cy="12" rx="9" ry="7.2" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="1.7"/><circle cx="10.5" cy="11.5" r="2.8" fill="currentColor" fill-opacity="0.28" stroke="currentColor" stroke-width="1.4"/><circle cx="16" cy="14" r="1.2" fill="currentColor"/><circle cx="15.5" cy="9.5" r="1" fill="currentColor"/>',
    chart: '<path d="M4 19h16M7 16v-5m5 5V7m5 9v-8" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
    chip: '<rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7"/><rect x="10" y="10" width="4" height="4" rx="0.8" fill="currentColor"/><path d="M9 3v4m6-4v4M9 17v4m6-4v4M3 9h4m-4 6h4m10-6h4m-4 6h4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    clock: '<circle cx="12" cy="12" r="8.5" fill="currentColor" fill-opacity="0.1" stroke="currentColor" stroke-width="1.7"/><path d="M12 7.5V12l3.2 2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    cloud: '<path d="M7 18h10a4 4 0 0 0 .5-7.97A5.5 5.5 0 0 0 6.8 9.2 3.8 3.8 0 0 0 7 18Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    code: '<path d="m8.5 8-4 4 4 4m7-8 4 4-4 4m-2.3-10-2.4 12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
    coin: '<circle cx="12" cy="12" r="8.5" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7"/><circle cx="12" cy="12" r="5.5" fill="none" stroke="currentColor" stroke-opacity="0.5" stroke-width="1.2"/><path d="M12 8.5v7m-2-4.8c0-.9.9-1.4 2-1.4s2 .5 2 1.3c0 1.6-4 1.1-4 2.8 0 .9.9 1.4 2 1.4s2-.5 2-1.3" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    compass: '<circle cx="12" cy="12" r="8.5" fill="currentColor" fill-opacity="0.1" stroke="currentColor" stroke-width="1.7"/><polygon points="15.5,8.5 13.4,13.4 8.5,15.5 10.6,10.6" fill="currentColor" fill-opacity="0.3" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    crowd: '<circle cx="12" cy="8.5" r="2.6" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.5"/><path d="M7.5 18.5a4.5 4.5 0 0 1 9 0" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><circle cx="6.2" cy="10.2" r="2" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M3.2 18a3.2 3.2 0 0 1 3.6-2.8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="17.8" cy="10.2" r="2" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M20.8 18a3.2 3.2 0 0 0-3.6-2.8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    database: '<ellipse cx="12" cy="6.2" rx="7.5" ry="2.8" fill="currentColor" fill-opacity="0.25" stroke="currentColor" stroke-width="1.6"/><path d="M4.5 6.2v11.6c0 1.55 3.36 2.8 7.5 2.8s7.5-1.25 7.5-2.8V6.2" fill="currentColor" fill-opacity="0.1" stroke="currentColor" stroke-width="1.6"/><path d="M4.5 12c0 1.55 3.36 2.8 7.5 2.8s7.5-1.25 7.5-2.8" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    dna: '<path d="M7 4c0 4 10 4 10 8s-10 4-10 8m10-16c0 4-10 4-10 8s10 4 10 8M8.5 7h7M8.5 17h7M9.5 12h5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    droplet: '<path d="M12 3.5c3.5 4.4 6 7.5 6 10.6a6 6 0 1 1-12 0c0-3.1 2.5-6.2 6-10.6Z" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M9.6 15.2a2.6 2.6 0 0 0 2.4 2" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    eye: '<path d="M2.8 12S6.5 6 12 6s9.2 6 9.2 6-3.7 6-9.2 6-9.2-6-9.2-6Z" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><circle cx="12" cy="12" r="2.8" fill="currentColor"/>',
    factory: '<path d="M3 20V11l6 3.2V11l6 3.2V6h4l2 14H3Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M15.5 3.8c1-1.2 2.5-1.2 3.5 0" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    flag: '<path d="M6 21V4m0 1h12l-2.6 4 2.6 4H6" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    flame: '<path d="M12.2 3.2c1 3.4 4.8 4.8 4.8 9.6a5 5 0 1 1-10 0c0-2 1-3.8 2.4-5.1-.1 1.6.9 2.5 1.9 2.5-.6-2.5-.2-5 .9-7Z" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    flask: '<path d="M9.5 4h5M10 4v5.2L5.3 17a2 2 0 0 0 1.7 3h10a2 2 0 0 0 1.7-3L14 9.2V4" fill="currentColor" fill-opacity="0.14" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><path d="M7.5 15h9" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    gear: '<circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M12 3.2v2.4m0 12.8v2.4M3.2 12h2.4m12.8 0h2.4M5.8 5.8l1.7 1.7m9 9 1.7 1.7m0-12.4-1.7 1.7m-9 9-1.7 1.7" stroke="currentColor" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="12" r="6.2" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    globe: '<circle cx="12" cy="12" r="8.5" fill="currentColor" fill-opacity="0.1" stroke="currentColor" stroke-width="1.7"/><ellipse cx="12" cy="12" rx="3.8" ry="8.5" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M4 9.5h16M4 14.5h16" stroke="currentColor" stroke-width="1.3"/>',
    heart: '<path d="M12 19.5s-7.5-4.6-7.5-10A4.2 4.2 0 0 1 12 6.8a4.2 4.2 0 0 1 7.5 2.7c0 5.4-7.5 10-7.5 10Z" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    house: '<path d="m3.5 11.2 8.5-7 8.5 7M6 9.8V20h12V9.8" fill="currentColor" fill-opacity="0.14" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/><path d="M10 20v-5h4v5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>',
    key: '<circle cx="8.2" cy="12" r="3.8" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7"/><path d="M12 12h8.5m-2.5 0v3.2m-3-3.2v2.4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    leaf: '<path d="M5.5 19.5C5 10 10.5 4.8 19.5 4.5 19.2 13.5 14 19 5.5 19.5Z" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M5.5 19.5 15 9.8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    lens: '<path d="M12 3.5c4.2 4.5 4.2 12.5 0 17-4.2-4.5-4.2-12.5 0-17Z" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M4 12h16" stroke="currentColor" stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="2.5 2"/>',
    lever: '<path d="M4 14.5 20 8.5" stroke="currentColor" stroke-width="2.1" stroke-linecap="round"/><polygon points="12,11.5 8.5,18.5 15.5,18.5" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><circle cx="6.2" cy="11.2" r="1.9" fill="currentColor"/>',
    lock: '<rect x="5" y="10.5" width="14" height="9.5" rx="2.2" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7"/><path d="M8 10.5V7.8a4 4 0 0 1 8 0v2.7" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="12" cy="15.2" r="1.3" fill="currentColor"/>',
    magnet: '<path d="M6 5v6.5a6 6 0 0 0 12 0V5h-3.6v6.5a2.4 2.4 0 0 1-4.8 0V5H6Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M6 8.2h3.6m4.8 0H18" stroke="currentColor" stroke-width="1.6"/>',
    membrane: '<path d="M12 3.5v4m0 5v4m0 4v0.5" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><circle cx="7" cy="8.5" r="1.5" fill="currentColor"/><circle cx="7" cy="14.5" r="1.2" fill="currentColor"/><circle cx="17" cy="11.5" r="2" fill="currentColor" fill-opacity="0.35" stroke="currentColor" stroke-width="1.3"/><circle cx="16.5" cy="17" r="1.2" fill="currentColor"/>',
    molecule: '<circle cx="12" cy="7.5" r="2.8" fill="currentColor" fill-opacity="0.25" stroke="currentColor" stroke-width="1.6"/><circle cx="6.2" cy="16.5" r="2.2" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.5"/><circle cx="17.8" cy="16.5" r="2.2" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.5"/><path d="M10.4 9.8 7.5 14.5m6.1-4.7 2.9 4.7" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    mountain: '<path d="M2.8 19 9.5 6.2l4 7 2.4-3.6L21.2 19H2.8Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="m7.7 9.8 1.8 1.3 1.8-1.4" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    music: '<path d="M10 17V6.2l9-2v10.8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><circle cx="7.4" cy="17" r="2.6" fill="currentColor" fill-opacity="0.25" stroke="currentColor" stroke-width="1.6"/><circle cx="16.4" cy="15" r="2.6" fill="currentColor" fill-opacity="0.25" stroke="currentColor" stroke-width="1.6"/>',
    network: '<circle cx="6" cy="12" r="2.2" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.5"/><circle cx="18" cy="6.5" r="2.2" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.5"/><circle cx="18" cy="17.5" r="2.2" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.5"/><path d="m8 11 7.9-3.6M8 13l7.9 3.6m2.1-7.8v6.4" stroke="currentColor" stroke-width="1.5"/>',
    person: '<circle cx="12" cy="7.6" r="3.4" fill="currentColor" fill-opacity="0.22" stroke="currentColor" stroke-width="1.7"/><path d="M5.5 20a6.5 6.5 0 0 1 13 0" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>',
    planet: '<circle cx="12" cy="12" r="5.6" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.7"/><ellipse cx="12" cy="12" rx="10" ry="3.2" transform="rotate(-18 12 12)" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    prism: '<polygon points="12,4 20.5,19 3.5,19" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M2 13.5 9.2 12m5.6-1 7.2-2.2m-7.2 2.2 7.2 2.5" stroke="currentColor" stroke-opacity="0.7" stroke-width="1.3" stroke-linecap="round"/>',
    pulley: '<circle cx="12" cy="8.5" r="4.2" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7"/><circle cx="12" cy="8.5" r="1.2" fill="currentColor"/><path d="M7.8 8.5V19M16.2 8.5V16" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><rect x="13.8" y="16" width="4.8" height="4" rx="1" fill="currentColor" fill-opacity="0.25" stroke="currentColor" stroke-width="1.4"/><path d="M12 2.5v1.8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    scale: '<path d="M12 4.5v15m-5 0h10M4.5 8h15" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><path d="m6.2 8-2.4 5h4.8l-2.4-5Zm11.6 0-2.4 5h4.8l-2.4-5Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>',
    scroll: '<path d="M7 4h11a2 2 0 0 1 0 4H7m0-4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8M9 11.5h6M9 15h4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    server: '<rect x="4" y="4.5" width="16" height="5.5" rx="1.8" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.6"/><rect x="4" y="14" width="16" height="5.5" rx="1.8" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.6"/><circle cx="7.5" cy="7.2" r="1" fill="currentColor"/><circle cx="7.5" cy="16.7" r="1" fill="currentColor"/><path d="M11 7.2h5.5M11 16.7h5.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    shield: '<path d="M12 3.2 4.5 6.4v5.2c0 4.6 3.1 7.8 7.5 9.2 4.4-1.4 7.5-4.6 7.5-9.2V6.4L12 3.2Z" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="m9.2 12 2 2 3.8-4" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    ship: '<path d="M12 4.5v9.5m0-8 5.2 5.2H12M3.5 15h17l-2.3 4.2H5.8L3.5 15Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    speech: '<path d="M4.5 6.5a2.5 2.5 0 0 1 2.5-2.5h10a2.5 2.5 0 0 1 2.5 2.5v7A2.5 2.5 0 0 1 17 16h-6.2l-4.2 3.5V16H7a2.5 2.5 0 0 1-2.5-2.5v-7Z" fill="currentColor" fill-opacity="0.15" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M8.5 9.2h7m-7 3h4.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    stage: '<path d="M3 19h18M4.5 19V5.5h15V19M4.5 5.5c2 3.5 4.2 4.5 7.5 4.5s5.5-1 7.5-4.5M9 19l3-3.5 3 3.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    star: '<polygon points="12,3.5 14.6,9 20.6,9.7 16.2,13.8 17.3,19.8 12,16.9 6.7,19.8 7.8,13.8 3.4,9.7 9.4,9" fill="currentColor" fill-opacity="0.2" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>',
    sun: '<circle cx="12" cy="12" r="4.2" fill="currentColor" fill-opacity="0.24" stroke="currentColor" stroke-width="1.7"/><path d="M12 2.8v2.4m0 13.6v2.4M2.8 12h2.4m13.6 0h2.4M5.5 5.5l1.7 1.7m9.6 9.6 1.7 1.7m0-13-1.7 1.7m-9.6 9.6-1.7 1.7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>',
    thermometer: '<path d="M10 13.8V5.6a2 2 0 1 1 4 0v8.2a3.8 3.8 0 1 1-4 0Z" fill="currentColor" fill-opacity="0.16" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><circle cx="12" cy="16.8" r="1.6" fill="currentColor"/><path d="M12 9.2v6.2" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    thought: '<circle cx="6.2" cy="18.2" r="1.2" fill="currentColor"/><circle cx="8.8" cy="15.8" r="1.7" fill="currentColor" fill-opacity="0.25" stroke="currentColor" stroke-width="1.3"/><path d="M9.5 13.5a3.2 3.2 0 0 1-.2-6.2 3.8 3.8 0 0 1 7.2-.6 3.1 3.1 0 0 1 1 6.1c-.5.4-1.2.7-1.9.7H9.5Z" fill="currentColor" fill-opacity="0.14" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>',
    tree: '<path d="M12 20.5v-5.5M12 4.2l-5.2 6.6h3l-2.6 4.4h9.6l-2.6-4.4h3L12 4.2Z" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>',
    volcano: '<path d="M3 19.5 9.2 9.5h5.6l6.2 10H3Z" fill="currentColor" fill-opacity="0.18" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/><path d="M10.5 9.5 12 6.2l1.5 3.3M8.5 5c.6-1.4 2-2 3.5-1.5M15.5 5c-.6-1.4-2-2-3.5-1.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    water: '<path d="M3 9.5c2-2 4-2 6 0s4 2 6 0 4-2 6 0M3 15c2-2 4-2 6 0s4 2 6 0 4-2 6 0" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    wave: '<path d="M2.5 12c2.2-6 4.4-6 6.5 0s4.3 6 6.5 0 4.3-6 6 0" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
    wind: '<path d="M3 9h11.5a2.3 2.3 0 1 0-2.2-3M3 13.5h15a2.5 2.5 0 1 1-2.4 3.2M3 17.8h8" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>'
  };

  function seededRng(seedStr) {
    var h = 2166136261 >>> 0;
    var s = String(seedStr || "hc");
    for (var i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return function () {
      h = (h + 0x6D2B79F5) >>> 0;
      var t = Math.imul(h ^ (h >>> 15), 1 | h);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function escapeRe(str) {
    return String(str).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function exprUsesWord(text, param) {
    if (typeof text !== "string" || !param) return false;
    var clean = String(param).replace(/[^A-Za-z0-9_]/g, "");
    if (!clean) return false;
    return new RegExp("\\b" + clean + "\\b").test(text);
  }

  function evalExprString(expr, params, allowedParams) {
    if (typeof expr === "number") return isFinite(expr) ? expr : null;
    if (typeof expr !== "string" || !expr.trim()) return null;
    var compiled = contract.compileExpr(expr, allowedParams || null);
    if (!compiled.ok || !compiled.ast) return null;
    return contract.evalExprSafe(compiled.ast, params || {});
  }

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function defaultMeasure(text, fontSize, monospace, role) {
    // Approximate metric for Node tests / first paint; the DOM layer replaces
    // this with real 2D-canvas measureText before layout settles.
    var factor = monospace ? 0.62 : 0.545;
    if (role === "formula" || role === "axis") factor = 0.56;
    else if (role === "subject" || role === "reading") factor = 0.53;
    return Math.ceil(String(text).length * fontSize * factor);
  }

  // Editorial roles resolve their font once (CSS computed style) and the same
  // measurement is used for DOM, SVG and layout. Node tests fall back to the
  // declared sizes from the role table.
  function roleSize(measure, role, fallback) {
    if (measure && typeof measure.roleSize === "function") {
      var s = measure.roleSize(role);
      if (typeof s === "number" && s > 0 && isFinite(s)) return s;
    }
    return fallback;
  }

  function astUsesVar(node, name) {
    if (!Array.isArray(node)) return false;
    if (node[0] === "var") return node[1] === name;
    for (var k = 1; k < node.length; k++) {
      var part = node[k];
      if (Array.isArray(part)) {
        if (typeof part[0] === "string" && astUsesVar(part, name)) return true;
        for (var j = 0; j < part.length; j++) {
          if (Array.isArray(part[j]) && astUsesVar(part[j], name)) return true;
        }
      }
    }
    return false;
  }

  function boundDragPoint(elem, inter) {
    // Bind an existing plot point to the beat's drag parameter only when the
    // point's x expression is exactly that declared parameter. No topic or
    // label strings are consulted: the binding is purely structural.
    if (!inter || inter.kind !== "drag" || typeof inter.param !== "string") return null;
    var points = elem.points || [];
    for (var i = 0; i < points.length; i++) {
      var pt = points[i];
      // Exact match only: " p " or "p+0" is a different expression, not the param.
      if (pt && typeof pt.x === "string" && pt.x === inter.param) {
        return { index: i, point: pt, interaction: inter };
      }
    }
    return null;
  }

  function evalPlotPoint(ast, params) {
    if (!ast) return null;
    var v = contract.evalExprSafe(ast, params);
    return typeof v === "number" && isFinite(v) ? v : null;
  }

  function fmtNum(value) {
    if (value === null || value === undefined || !isFinite(value)) return "—";
    var rounded = Math.round(value * 10000) / 10000;
    if (Math.abs(rounded - Math.round(rounded)) < 1e-9) return String(Math.round(rounded));
    return String(rounded);
  }

  function fmtWithUnit(value, unit) {
    if (!unit) return fmtNum(value);
    return /^[$£€¥₹]$/.test(unit) ? unit + fmtNum(value) : fmtNum(value) + unit;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function decimalsOf(n) {
    var s = String(n);
    if (s.indexOf("e-") >= 0) {
      var parts = s.split("e-");
      return Math.min(12, parseInt(parts[1], 10) + ((parts[0].split(".")[1] || "").length));
    }
    var dot = s.indexOf(".");
    return dot < 0 ? 0 : Math.min(12, s.length - dot - 1);
  }

  // The last legal value on the declared grid (min + k * step <= max). A max
  // that falls between steps (0…1 step 0.4) must NOT become a value off the
  // grid: the endpoint is 0.8 everywhere (range, keys, ARIA, pointer).
  function stepGridMax(min, max, step) {
    if (!(step > 0)) return max;
    var decimals = Math.min(12, Math.max(decimalsOf(step), decimalsOf(min)));
    var f = Math.pow(10, decimals);
    var kMax = Math.floor((max - min) / step + 1e-9);
    var last = Math.round((min + Math.max(0, kMax) * step) * f) / f;
    return Math.min(max, last);
  }

  // Snap to the declared grid RELATIVE TO min (min + k * step), then remove
  // floating-point noise so 0.1 + 0.2 renders as 0.3. Every path that sets a
  // parameter (drag, range, keys, initial value) goes through this one rule.
  function snapToStep(value, min, max, step) {
    if (!(step > 0)) return clamp(value, min, max);
    var decimals = Math.min(12, Math.max(decimalsOf(step), decimalsOf(min)));
    var f = Math.pow(10, decimals);
    // Clamp the step INDEX first so the result always sits on the grid; the
    // epsilon keeps an exact half-step like 0.15 on a 0.1 grid from rounding
    // down because (0.15 / 0.1) is 1.4999999999999998 in binary.
    var kMax = Math.max(0, Math.floor((max - min) / step + 1e-9));
    var k = clamp(Math.round((value - min) / step + 1e-9), 0, kMax);
    var snapped = Math.round((min + k * step) * f) / f;
    return clamp(snapped, min, max);
  }

  function compileAll(lesson) {
    // Pre-compile every expression in a lesson once per revision.
    var params = declaredParams(lesson);
    var out = { when: {}, rotate: {}, curves: {}, fills: {}, at: {}, points: {}, readouts: {}, aha: {} };
    (lesson.beats || []).forEach(function (beat) {
      if (beat.aha && beat.aha.when) {
        out.aha[beat.id] = contract.compileExpr(beat.aha.when, params).ast || null;
      }
      (beat.elements || []).forEach(function (elem, ei) {
        // `when` also works on elements WITHOUT an id (conditional notes,
        // links): those are keyed by their beat id + element index, never by
        // a shared "?" key that made two branches overwrite each other.
        if (elem.when) out.when[elem.id || ("#" + beat.id + ":" + ei)] = contract.compileExpr(elem.when, params).ast || null;
        if (elem.rotate) out.rotate[elem.id || "?"] = contract.compileExpr(elem.rotate, params).ast || null;
        if (elem.t === "plot") {
          var plotParams = Object.assign({}, params, { x: true });
          var fillParams = Object.assign({}, params);
          if (elem.animate === true) {
            plotParams.t = true;
            fillParams.t = true;
          }
          (elem.curves || []).forEach(function (c) {
            out.curves[elem.id + ":" + c.expr] = contract.compileExpr(c.expr, plotParams).ast || null;
          });
          (elem.fills || []).forEach(function (f, idx) {
            if (f.from) out.fills[elem.id + ":" + idx + ":from"] = contract.compileExpr(f.from, fillParams).ast || null;
            if (f.to) out.fills[elem.id + ":" + idx + ":to"] = contract.compileExpr(f.to, fillParams).ast || null;
          });
          ["vlines", "hlines", "points"].forEach(function (list) {
            (elem[list] || []).forEach(function (item, idx) {
              if (list === "points") {
                out.points[elem.id + ":" + idx + ":x"] = contract.compileExpr(item.x, plotParams).ast || null;
                out.points[elem.id + ":" + idx + ":y"] = contract.compileExpr(item.y, plotParams).ast || null;
              } else {
                out.at[elem.id + ":" + list + ":" + idx] = contract.compileExpr(item.at, params).ast || null;
              }
            });
          });
        }
      });
      var inter = beat.interaction;
      if (inter && inter.readouts) {
        inter.readouts.forEach(function (r, idx) {
          out.readouts[inter.id + ":" + idx] = contract.compileExpr(r.expr, params).ast || null;
        });
      }
    });
    return out;
  }

  function declaredParams(lesson) {
    var params = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (inter && (inter.kind === "drag" || inter.kind === "value") && inter.param) {
        params[inter.param] = true;
      }
    });
    return params;
  }

  // Compile a compact partition record into ordinary nodes, links and a value
  // control, once per revision. The model describes the relationship ("8
  // queries share k KV heads, k in 2/8/1"); the runtime derives every wire in
  // every configuration from it. Item nodes hold position across settings —
  // only the group row and the wires regroup — which is what makes the
  // effect legible under the reader's hand.
  function expandPartitions(lesson, quick) {
    if (!lesson || !Array.isArray(lesson.beats)) return lesson;
    // Labels are authored either as a singular/base token ("KV", "worker")
    // or already as a plural noun phrase ("KV heads", "query heads").
    // Inflect generically from the authored text — never append a blind
    // "s" and never assume a topic word — and keep the authored label
    // intact when it already agrees with the count.
    function singularOf(label) {
      if (/\bchildren$/i.test(label)) return label.slice(0, -3);
      if (/ies$/i.test(label)) return label.slice(0, -3) + "y";
      if (/(ss|us)es$/i.test(label)) return label.slice(0, -2);
      if (/s$/i.test(label) && !/(ss|us|is)$/i.test(label)) return label.slice(0, -1);
      return label;
    }
    function pluralOf(label) {
      if (/\bchild(?:ren)?$/i.test(label)) return singularOf(label) + "ren";
      if (/[^aeiou]y$/i.test(label)) return label.slice(0, -1) + "ies";
      if (/s$/i.test(label)) return /ss$/i.test(label) ? label + "es" : label;
      if (/(x|z|ch|sh)$/i.test(label)) return label + "es";
      return label + "s";
    }
    // Short tokens read as symbols ("Q1", "KV2"); words and phrases get a
    // separating space ("query head 1").
    function numbered(label, n) {
      if (!label) return String(n);
      return /^[A-Za-z0-9]{1,2}$/.test(label) ? label + n : label + " " + n;
    }
    var changed = false;
    var beats = lesson.beats.map(function (beat) {
      var parts = (beat.elements || []).filter(function (e) { return e && e.t === "partition"; });
      if (!parts.length) return beat;
      changed = true;
      var elements = [];
      (beat.elements || []).forEach(function (elem) {
        if (!elem || elem.t !== "partition") { elements.push(elem); return; }
        var groups = elem.groups;
        var param = groups.param;
        var items = elem.items;
        var itemLabel = String(elem.itemLabel || "");
        var groupLabel = String(elem.groupLabel || "");
        var baseWhen = typeof elem.when === "string" && elem.when.trim() ? "(" + elem.when + ")" : "";
        function guard(k) {
          var own = "(" + param + " == " + k + ")";
          return baseWhen ? baseWhen + " && " + own : own;
        }
        // The parts hold position; they are not conditional on the setting
        // (only on the partition's own `when`, if it has one).
        for (var i = 0; i < items; i++) {
          var itemNode = {
            t: "node", id: elem.id + ":i" + i, label: numbered(singularOf(itemLabel), i + 1), shape: "pill", tone: 0
          };
          if (baseWhen) itemNode.when = elem.when;
          elements.push(itemNode);
        }
        groups.choices.forEach(function (k) {
          var per = items / k;
          for (var j = 0; j < k; j++) {
            elements.push({
              t: "node", id: elem.id + ":g" + k + ":" + j,
              label: k > 1 ? numbered(singularOf(groupLabel), j + 1) : singularOf(groupLabel),
              shape: "box", tone: typeof elem.tone === "number" ? elem.tone : 2,
              when: guard(k)
            });
          }
          for (var q = 0; q < items; q++) {
            elements.push({
              t: "link", from: elem.id + ":i" + q, to: elem.id + ":g" + k + ":" + Math.floor(q / per),
              style: "solid", when: guard(k)
            });
          }
        });
      });
      var inter = beat.interaction;
      if (!inter) {
        var part = parts[0];
        var groupsLabel = String(part.groupLabel || "") || "groups";
        inter = {
          kind: "value", id: part.id + ":ctrl",
          prompt: part.prompt || ("Change the number of " + pluralOf(groupsLabel) + "."),
          param: part.groups.param,
          // The documented opening value; option order stays as authored.
          start: part.groups.start,
          options: part.groups.choices.map(function (k) {
            return { value: k, label: k + " " + (k === 1 ? singularOf(groupsLabel) : pluralOf(groupsLabel)) };
          })
        };
        if (quick && beat.elements.length === 1) {
          inter.partition = { size: part.items, label: pluralOf(part.itemLabel || "item") };
        }
        if (Array.isArray(part.readouts) && part.readouts.length) inter.readouts = part.readouts;
      }
      return Object.assign({}, beat, { elements: elements, interaction: inter });
    });
    if (!changed) return lesson;
    return Object.assign({}, lesson, { beats: beats });
  }

  function revealTargets(lesson) {
    // Every element id gated behind a reveal effect starts hidden.
    var targets = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (!inter) return;
      var items = inter.options || inter.steps || [];
      items.forEach(function (item) {
        (item.reveal || []).forEach(function (id) { targets[id] = true; });
      });
    });
    return targets;
  }

  function initialParams(lesson) {
    var params = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (!inter) return;
      if (inter.kind === "drag") {
        // Without a model-chosen start, open mid-range: the minimum is
        // usually a degenerate state (a $0 price, a 0° angle).
        var start = typeof inter.start === "number" ? inter.start : (inter.min + inter.max) / 2;
        params[inter.param] = snapToStep(start, inter.min, inter.max, inter.step);
      }
      if (inter.kind === "value") {
        if (inter.options && inter.options.length) {
          // Open on the declared start when it names one of the options
          // (option order is presentation order, not the initial value).
          var opening = inter.options[0].value;
          if (typeof inter.start === "number") {
            for (var oi = 0; oi < inter.options.length; oi++) {
              if (inter.options[oi].value === inter.start) { opening = inter.start; break; }
            }
          }
          params[inter.param] = opening;
        } else if (inter.input) params[inter.param] = inter.input.min;
      }
    });
    return params;
  }

  /* ------------------------------------------------------------------ */
  /* Pure lesson state                                                   */
  /* ------------------------------------------------------------------ */

  // Opening state == the control's first position: a step interaction opens
  // on step 0 and a select interaction opens on option 0, applying that
  // item's reveal/hide/highlight/set once — the same effects that stepping
  // back to 0 / choosing option 0 produce, so returning to the start
  // reproduces the opening drawing exactly. Learner progress across later
  // revisions is never reset (only missing interactions are seeded).
  function seedInitialInteractions(lesson, ls) {
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (!inter || (inter.kind !== "step" && inter.kind !== "select")) return;
      if (ls.interactions[inter.id]) return;
      var items = inter.kind === "step" ? inter.steps : inter.options;
      if (!items || !items.length) return;
      var first = items[0];
      (first.reveal || []).forEach(function (id) { ls.revealed[id] = true; });
      (first.hide || []).forEach(function (id) { delete ls.revealed[id]; });
      (first.highlight || []).forEach(function (id) { ls.highlighted[id] = true; });
      if (first.set) applySet(ls.params, first.set);
      ls.interactions[inter.id] = { kind: inter.kind, index: 0 };
    });
  }

  function createLessonState() {
    return {
      lessons: {},
      activeLessonId: null,
      requestId: null,
      localInteractions: 0
    };
  }

  function cloneLessonState(state) {
    return JSON.parse(JSON.stringify(state));
  }

  function activeLesson(state) {
    return state.lessons[state.activeLessonId] || null;
  }

  function applyLessonUpdate(state, event, options) {
    options = options || {};
    var chk = contract.validateLessonUpdate(event, options.sourceIds || null, !!options.verifiedCrop);
    if (!chk.ok) {
      if (options.onRejected) options.onRejected({ errors: chk.errors, event: event });
      return { accepted: false, final: false, reason: "invalid", errors: chk.errors };
    }
    var update = chk.update;
    // Compact relationship records (partitions) compile to ordinary marks and
    // a value control once per revision; everything downstream — state,
    // reducers, focused drawing, renderer — sees the same drawing.
    var lesson = expandPartitions(update.lesson, options.quick);
    var existing = state.lessons[update.lesson_id] || null;
    if (existing) {
      if (update.rev <= existing.rev) {
        return { accepted: false, final: false, reason: "stale" };
      }
      // Later revision of the SAME lesson: never reset learner state.
      existing.rev = update.rev;
      existing.phase = update.phase;
      existing.final = update.final;
      existing.lesson = lesson;
      existing.compiled = compileAll(lesson);
      if (!existing.assets) existing.assets = {};
      if (!existing.activeRegions) existing.activeRegions = {};
      // New beats may declare new params: seed only the missing ones.
      var seeded = initialParams(lesson);
      Object.keys(seeded).forEach(function (k) {
        if (!(k in existing.params)) existing.params[k] = seeded[k];
      });
      seedInitialInteractions(lesson, existing);
    } else {
      if (state.activeLessonId && update.lesson_id !== state.activeLessonId && update.rev !== 1) {
        return { accepted: false, final: false, reason: "superseded" };
      }
      state.lessons = {}; // one active lesson: a fresh manual request supersedes
      state.lessons[update.lesson_id] = {
        lessonId: update.lesson_id,
        requestId: update.request_id,
        rev: update.rev,
        phase: update.phase,
        final: update.final,
        lesson: lesson,
        params: initialParams(lesson),
        interactions: {},
        revealed: {},
        highlighted: {},
        paintedBeats: {},
        assets: {},
        activeRegions: {},
        compiled: compileAll(lesson)
      };
      seedInitialInteractions(lesson, state.lessons[update.lesson_id]);
    }
    state.activeLessonId = update.lesson_id;
    state.requestId = update.request_id;
    var ls = state.lessons[update.lesson_id];
    // Quick Explain presentation mode. The host negotiates it per active
    // request (the canvas layer turns the isQuickExplain adapter verdict into
    // these options); it is captured per lesson and re-evaluated on every
    // ACCEPTED revision, so stale/superseded events can never flip it and a
    // renegotiated request or later revision can. Without the flag the
    // default presentation stays untouched.
    ls.quick = !!(options && options.quick);
    ls.quickComposition = quickCompositionOf(options && options.quickComposition);
    if (update.final) ls.completedAt = Date.now ? Date.now() : 0;
    return {
      accepted: true,
      final: update.final,
      phase: update.phase,
      lessonId: update.lesson_id,
      newBeats: countNewBeats(ls, lesson),
      lesson: lesson
    };
  }

  /* ------------------------------------------------------------------ */
  /* Quick Explain (opt-in compact presentation)                         */
  /* ------------------------------------------------------------------ */

  // Compact composition of the quick view. "picture" = one drawing with a
  // direct label first, then the key sentence below it; "sentence" = the
  // sentence anchored to the selection first, then the drawing with the
  // corresponding feature emphasized. Anything unrecognized is "picture",
  // which is also the production default.
  function quickCompositionOf(value) {
    return value === "sentence" ? "sentence" : "picture";
  }

  // Presentation plan for a quick lesson: the opening beat only, its single
  // bound interaction, no duplicated subject title, no depth tabs, step
  // navigation, prediction prompts, aha banners or expandable "opens". The
  // key sentence (caption) is never hidden in either composition, so a
  // text-only or recovery answer keeps its prose. An element-less opening
  // beat would mount a blank board, so the first beat carrying content
  // stands in. Pure: paint() only follows this plan.
  function quickLessonPlan(ls) {
    if (!ls || !ls.quick || !ls.lesson || !Array.isArray(ls.lesson.beats) || !ls.lesson.beats.length) {
      return { active: false, composition: "picture" };
    }
    var beats = ls.lesson.beats;
    var beat = beats[0];
    var elements = (beat && Array.isArray(beat.elements)) ? beat.elements : [];
    if (!elements.length) {
      for (var qi = 0; qi < beats.length; qi++) {
        if (beats[qi] && Array.isArray(beats[qi].elements) && beats[qi].elements.length) {
          beat = beats[qi];
          elements = beats[qi].elements;
          break;
        }
      }
    }
    return {
      active: true,
      composition: quickCompositionOf(ls.quickComposition),
      beatId: beat.id,
      beat: beat,
      showVisual: elements.length > 0,
      showControl: !!(beat.interaction && beat.interaction.id),
      interactionId: beat.interaction ? beat.interaction.id : null
    };
  }

  function applyLessonAsset(state, event) {
    var chk = contract.validateLessonAsset(event);
    if (!chk.ok) {
      return { accepted: false, reason: "invalid", errors: chk.errors };
    }
    var asset = chk.asset;
    if (!state || !state.lessons || !state.activeLessonId) {
      return { accepted: false, reason: "no_lesson" };
    }
    if (asset.lesson_id !== state.activeLessonId) {
      return { accepted: false, reason: "mismatched_lesson" };
    }
    var ls = state.lessons[asset.lesson_id];
    if (!ls) {
      return { accepted: false, reason: "unknown_lesson" };
    }
    if (ls.requestId !== asset.request_id) {
      return { accepted: false, reason: "mismatched_request" };
    }
    if (!ls.assets) ls.assets = {};
    ls.assets[asset.element_id] = asset.data_url;
    return {
      accepted: true,
      lessonId: asset.lesson_id,
      requestId: asset.request_id,
      elementId: asset.element_id,
      width: asset.width,
      height: asset.height,
      cached: asset.cached
    };
  }

  function countNewBeats(lessonState, lesson) {
    var fresh = 0;
    (lesson.beats || []).forEach(function (beat) {
      if (!lessonState.paintedBeats[beat.id]) {
        lessonState.paintedBeats[beat.id] = true;
        fresh += 1;
      }
    });
    return fresh;
  }

  function reduceLessonEvent(state, action) {
    var ls = state.lessons[action.lessonId || state.activeLessonId];
    if (!ls) return state;
    state.localInteractions += 1;
    var lesson = ls.lesson;
    var inter = null;
    (lesson.beats || []).forEach(function (beat) {
      if (beat.interaction && beat.interaction.id === action.interactionId) inter = beat.interaction;
    });
    if (!inter) return state;

    if (inter.kind === "select" && action.type === "select") {
      var idx = clamp(action.index | 0, 0, inter.options.length - 1);
      var prev = ls.interactions[inter.id] || {};
      if (prev.index !== idx) {
        // Options are alternatives: retire the previous option's reveals,
        // then apply the chosen one's effects.
        if (prev.index !== undefined && inter.options[prev.index]) {
          (inter.options[prev.index].reveal || []).forEach(function (id) { delete ls.revealed[id]; });
        }
      }
      var opt = inter.options[idx];
      (opt.reveal || []).forEach(function (id) { ls.revealed[id] = true; });
      (opt.hide || []).forEach(function (id) { delete ls.revealed[id]; });
      ls.highlighted = {};
      (opt.highlight || []).forEach(function (id) { ls.highlighted[id] = true; });
      if (opt.set) applySet(ls.params, opt.set);
      ls.interactions[inter.id] = { kind: "select", index: idx };
    } else if (inter.kind === "step" && action.type === "step") {
      var prevStep = ls.interactions[inter.id] || { index: 0 };
      var next = action.index !== undefined ? action.index : prevStep.index + (action.delta || 1);
      next = clamp(next | 0, 0, inter.steps.length - 1);
      // Steps are cumulative: replay reveals/hides from step 0..next so
      // previous work stays visible and retraceable.
      ls.revealed = {};
      ls.highlighted = {};
      for (var s = 0; s <= next; s++) {
        var step = inter.steps[s];
        (step.reveal || []).forEach(function (id) { ls.revealed[id] = true; });
        (step.hide || []).forEach(function (id) { delete ls.revealed[id]; });
        if (step.set) applySet(ls.params, step.set);
      }
      (inter.steps[next].highlight || []).forEach(function (id) { ls.highlighted[id] = true; });
      ls.interactions[inter.id] = { kind: "step", index: next };
    } else if ((inter.kind === "drag" || inter.kind === "value") && action.type === "param") {
      var value = Number(action.value);
      if (isFinite(value)) {
        if (inter.kind === "drag") {
          value = snapToStep(value, inter.min, inter.max, inter.step);
        } else if (inter.options) {
          var best = inter.options[0].value;
          inter.options.forEach(function (o) {
            if (Math.abs(o.value - value) < Math.abs(best - value)) best = o.value;
          });
          value = best;
        } else if (inter.input) {
          value = snapToStep(value, inter.input.min, inter.input.max, inter.input.step);
        }
        ls.params[inter.param] = value;
        ls.interactions[inter.id] = { kind: inter.kind, value: value };
      }
    } else if (action.type === "finish_reveal") {
      ls.revealFinished = true;
    }
    return state;
  }

  function applySet(params, setMap) {
    Object.keys(setMap || {}).forEach(function (k) {
      var v = setMap[k];
      params[k] = typeof v === "number" ? v : parseFloat(v);
    });
  }

  function computeView(lessonState) {
    if (!lessonState) return { params: {}, visible: {}, highlighted: {}, readouts: {}, gated: {}, hiddenAnon: {}, assets: {} };
    var lesson = lessonState.lesson;
    var params = lessonState.params;
    var compiled = lessonState.compiled;
    var gated = revealTargets(lesson);
    var visible = {};
    var hiddenAnon = {};
    // Index every node definition by id so a later beat's links can find the
    // node they connect to even when that node was declared in another beat.
    var nodesById = {};
    var highlighted = lessonState.highlighted || {};
    (lesson.beats || []).forEach(function (beat) {
      (beat.elements || []).forEach(function (elem, ei) {
        var id = elem.id;
        if (id && elem.t === "node") nodesById[id] = elem;
        if (!id) {
          var akey = "#" + beat.id + ":" + ei;
          if (elem.when) {
            var anonAst = compiled.when[akey];
            if (anonAst && !contract.evalExprSafe(anonAst, params)) { hiddenAnon[akey] = true; return; }
          }
          if (elem.t !== "link") visible["anon:" + akey] = true;
          return;
        }
        if (gated[id] && !lessonState.revealed[id]) return;
        if (elem.when) {
          var ast = compiled.when[id];
          if (ast && !contract.evalExprSafe(ast, params)) return;
        }
        visible[id] = true;
      });
    });
    var readouts = {};
    (lesson.beats || []).forEach(function (beat) {
      var inter = beat.interaction;
      if (inter && inter.readouts) {
        var rows = [];
        inter.readouts.forEach(function (r, idx) {
          var ast = compiled.readouts[inter.id + ":" + idx];
          rows.push({ label: r.label, value: ast ? fmtNum(contract.evalExprSafe(ast, params)) : "—" });
        });
        readouts[inter.id] = rows;
      }
    });
    // Highlights are lesson-global in the stacked / all-steps view. In the
    // focused step view (Editorial) one step draws one picture, so only the
    // focused beat's OWN interaction may highlight its marks — another beat's
    // choice never paints this step's drawing (e.g. returning to step 0
    // restores the opening drawing).
    var focusedHighlighted = {};
    var focusBeatId = lessonState.inkBeat || (lesson.beats && lesson.beats[0] && lesson.beats[0].id);
    var focusBeat = null;
    (lesson.beats || []).forEach(function (b) { if (b.id === focusBeatId) focusBeat = b; });
    var focusInter = focusBeat && focusBeat.interaction;
    if (focusInter) {
      var fstate = (lessonState.interactions || {})[focusInter.id];
      var fidx = fstate && typeof fstate.index === "number" ? fstate.index : 0;
      var fitem = focusInter.kind === "select" && focusInter.options ? focusInter.options[fidx]
        : focusInter.kind === "step" && focusInter.steps ? focusInter.steps[fidx] : null;
      if (fitem) (fitem.highlight || []).forEach(function (id) { focusedHighlighted[id] = true; });
    }
    return { params: params, visible: visible, highlighted: highlighted, focusedHighlighted: focusedHighlighted,
      readouts: readouts, gated: gated, hiddenAnon: hiddenAnon, nodesById: nodesById,
      assets: lessonState.assets || {} };
  }

  /* ------------------------------------------------------------------ */
  /* Focused drawing (Editorial): one view per step                      */
  /* ------------------------------------------------------------------ */

  // Does this element's geometry or visibility depend on the parameter the
  // focused control drives? Purely structural: a word-boundary scan over the
  // element's expression surfaces (when, rotate, plot curves/fills, guides,
  // points, particles, stage, storyboard, illustration).
  function exprMentionsParam(elem, param) {
    if (!param) return false;
    var texts = [];
    if (typeof elem.when === "string") texts.push(elem.when);
    if (typeof elem.rotate === "string") texts.push(elem.rotate);
    if (elem.t === "plot") {
      (elem.curves || []).forEach(function (c) { texts.push(c.expr); });
      (elem.vlines || []).forEach(function (v) { texts.push(v.at); });
      (elem.hlines || []).forEach(function (h) { texts.push(h.at); });
      (elem.points || []).forEach(function (p) { texts.push(p.x, p.y); });
      (elem.fills || []).forEach(function (f) { texts.push(f.from, f.to); });
    } else if (elem.t === "particles") {
      (elem.species || []).forEach(function (sp) {
        (sp.counts || []).forEach(function (c) { texts.push(c); });
        if (typeof sp.speed === "string") texts.push(sp.speed);
      });
      if (elem.flux && typeof elem.flux.expr === "string") texts.push(elem.flux.expr);
    } else if (elem.t === "stage") {
      ["x", "y", "dx", "dy", "rotate", "scale", "length", "angle", "opacity", "when"].forEach(function (prop) {
        (elem.objects || []).forEach(function (obj) {
          if (obj && typeof obj[prop] === "string") texts.push(obj[prop]);
        });
      });
    } else if (elem.t === "storyboard") {
      (elem.panels || []).forEach(function (p) {
        if (p && typeof p.when === "string") texts.push(p.when);
      });
    } else if (elem.t === "illustration") {
      (elem.regions || []).forEach(function (r) {
        if (r && typeof r.when === "string") texts.push(r.when);
      });
      (elem.flows || []).forEach(function (f) {
        if (f && typeof f.when === "string") texts.push(f.when);
        if (f && typeof f.speed === "string") texts.push(f.speed);
      });
    } else if (elem.t === "artwork") {
      (elem.shapes || []).forEach(function (sh) {
        if (!sh) return;
        ["dx", "dy", "rotate", "scale", "opacity", "when"].forEach(function (prop) {
          if (typeof sh[prop] === "string") texts.push(sh[prop]);
        });
      });
      (elem.regions || []).forEach(function (r) {
        if (r && typeof r.when === "string") texts.push(r.when);
      });
      (elem.flows || []).forEach(function (f) {
        if (f && typeof f.when === "string") texts.push(f.when);
        if (f && typeof f.speed === "string") texts.push(f.speed);
      });
    }
    var re = new RegExp("\\b" + String(param).replace(/[^A-Za-z0-9_]/g, "") + "\\b");
    return texts.some(function (t) { return typeof t === "string" && re.test(t); });
  }

  // Element ids the focused interaction's options/steps reveal (its own
  // effects, as opposed to marks driven by its parameter).
  function interactionRevealTargets(inter) {
    var ids = {};
    if (!inter) return ids;
    var items = (inter.options || []).concat(inter.steps || []);
    items.forEach(function (item) {
      (item.reveal || []).forEach(function (id) { ids[id] = true; });
    });
    return ids;
  }

  // One drawing for the focused step: its own marks plus, searched across
  // ALL received steps (attention's links arrive in later beats), the visible
  // marks that depend on its control — parameter-driven geometry, the
  // interaction's own reveals — and the notes anchored to them. Reveal gates
  // and element ids are preserved; unrelated explanations and future answers
  // stay hidden. Returns null when the step owns no control or nothing
  // depends on it (it then renders exactly as before).
  function composeFocusedBeat(ls, beatId, view) {
    if (!ls || !ls.lesson) return null;
    view = view || computeView(ls);
    var beat = null;
    (ls.lesson.beats || []).forEach(function (b) { if (b.id === beatId) beat = b; });
    if (!beat || !beat.interaction) return null;
    var inter = beat.interaction;
    var param = inter.kind === "drag" || (inter.kind === "value" && inter.param) ? inter.param : null;
    var revealIds = interactionRevealTargets(inter);
    if (!param && !Object.keys(revealIds).length) return null;
    var ownIds = {};
    (beat.elements || []).forEach(function (e) { if (e.id) ownIds[e.id] = true; });
    var includedIds = {}, wantedIds = {}, nodes = [], marks = [];
    (ls.lesson.beats || []).forEach(function (other) {
      if (other.id === beat.id) return;
      (other.elements || []).forEach(function (elem, ei) {
        var anon = !elem.id;
        // Visibility is whatever THIS paint's view already decided (gates,
        // `when`, reveals): a hidden mark never joins the focused view.
        if (anon) { if (view.hiddenAnon["#" + other.id + ":" + ei]) return; }
        else if (!view.visible[elem.id]) return;
        var dependent = (!anon && revealIds[elem.id]) || exprMentionsParam(elem, param);
        if (!dependent) return;
        var copy = Object.assign({}, elem);
        delete copy.when; // visibility is resolved for this paint
        if (elem.t === "node") nodes.push(copy);
        else marks.push(copy);
        if (!anon) includedIds[elem.id] = true;
        if (elem.t === "link") {
          [elem.from, elem.to].forEach(function (id) {
            if (id && !ownIds[id] && !includedIds[id]) wantedIds[id] = true;
          });
        }
      });
    });
    // Referenced objects: link endpoints not yet present, pulled from the
    // lesson's node index only when they are visible in this view.
    Object.keys(wantedIds).forEach(function (id) {
      if (includedIds[id]) return;
      var def = view.nodesById[id];
      if (!def || !view.visible[id]) return;
      var copy = Object.assign({}, def);
      delete copy.when;
      nodes.push(copy);
      includedIds[id] = true;
    });
    // Scene companions: path marks live in ONE shared coordinate scene (two
    // molecules and the bond between them can be authored across beats). When
    // the focused drawing includes any path, pull in every visible static path
    // from other beats so the scene stays whole — both molecules remain in
    // view while one rotates. Their anchored notes arrive via the pass below.
    var hasPath = (beat.elements || []).some(function (e) { return e.t === "path"; }) ||
      marks.some(function (e) { return e.t === "path"; });
    if (hasPath) {
      (ls.lesson.beats || []).forEach(function (other) {
        if (other.id === beat.id) return;
        (other.elements || []).forEach(function (elem, ei) {
          if (elem.t !== "path") return;
          if (elem.id) {
            if (ownIds[elem.id] || includedIds[elem.id] || !view.visible[elem.id]) return;
            includedIds[elem.id] = true;
          } else if (view.hiddenAnon["#" + other.id + ":" + ei]) {
            return;
          }
          var copy = Object.assign({}, elem);
          delete copy.when;
          marks.push(copy);
        });
      });
    }
    // Anchors: margin notes from other beats that point at an included mark.
    (ls.lesson.beats || []).forEach(function (other) {
      if (other.id === beat.id) return;
      (other.elements || []).forEach(function (elem, ei) {
        if (elem.t !== "note" || !elem.target || elem.target === "$caption") return;
        if (!includedIds[elem.target]) return;
        if (elem.id) { if (!view.visible[elem.id]) return; }
        else if (view.hiddenAnon["#" + other.id + ":" + ei]) return;
        var copy = Object.assign({}, elem);
        delete copy.when;
        marks.push(copy);
      });
    });
    if (!nodes.length && !marks.length) return null;
    return Object.assign({}, beat, { elements: (beat.elements || []).concat(nodes, marks) });
  }

  /* ------------------------------------------------------------------ */
  /* Drawing: the small internal interface (plan phase 4)                */
  /*                                                                     */
  /* Transport and layout decisions stay out of callers: one object      */
  /* exposes focus (stable marks, controls and evidence), change (only   */
  /* dependent marks move) and accept (merge around the learner's local  */
  /* choices). Built on the same state functions the DOM layer uses.     */
  /* ------------------------------------------------------------------ */

  function createDrawing(state, options) {
    if (!state || !state.lessons) throw new Error("createDrawing requires a lesson state");
    options = options || {};
    function active() { return state.lessons[state.activeLessonId] || null; }
    return {
      accept: function (validatedRevision) {
        return applyLessonUpdate(state, validatedRevision, options);
      },
      // focus(stepId) -> FocusedView: the composed drawing for one step
      // (its own marks plus the marks its control drives), the current
      // parameters, the step's readouts, and which element ids are visible.
      focus: function (stepId) {
        var ls = active();
        if (!ls) return null;
        var view = computeView(ls);
        var beat = composeFocusedBeat(ls, stepId, view);
        return {
          beat: beat,
          stepId: stepId,
          params: Object.assign({}, view.params),
          readouts: beat && beat.interaction ? (view.readouts[beat.interaction.id] || []) : [],
          visible: Object.assign({}, view.visible),
          highlighted: Object.assign({}, view.highlighted)
        };
      },
      // change(controlId, nextValue) -> update only what depends on the
      // control; the learner's other choices are untouched. Returns the
      // FocusedView for the control's own step, or null when the control
      // id is unknown or the interaction is not a value/drag control.
      change: function (controlId, nextValue) {
        var ls = active();
        if (!ls) return null;
        var stepId = null, inter = null;
        (ls.lesson.beats || []).forEach(function (b) {
          if (b.interaction && b.interaction.id === controlId) { stepId = b.id; inter = b.interaction; }
        });
        if (!inter) return null;
        if (inter.kind === "drag" || inter.kind === "value") {
          reduceLessonEvent(state, {
            type: "param", lessonId: ls.lessonId, interactionId: controlId,
            param: inter.param, value: nextValue
          });
          return this.focus(stepId);
        }
        if (inter.kind === "select" || inter.kind === "step") {
          reduceLessonEvent(state, {
            type: inter.kind, lessonId: ls.lessonId, interactionId: controlId,
            index: Number(nextValue)
          });
          return this.focus(stepId);
        }
        return null;
      }
    };
  }

  /* ------------------------------------------------------------------ */
  /* SVG composition (pure; per beat)                                    */
  /* ------------------------------------------------------------------ */

  function renderBeatSvg(beat, view, options) {
    options = options || {};
    var measure = options.measure || defaultMeasure;
    var cardWidth = options.cardWidth || CARD_WIDTH;
    var inner = Math.max(160, cardWidth - VISUAL_PAD * 2);
    var toneFill = options.tones || TONES;
    var ink = options.ink || INK;
    var inkSoft = options.inkSoft || INK_SOFT;
    var state = {
      y: VISUAL_PAD,
      fragments: [],
      width: inner,
      measure: measure,
      tones: toneFill,
      ink: ink,
      inkSoft: inkSoft,
      view: view,
      t: (typeof options.t === "number" && isFinite(options.t)) ? options.t : 0,
      hasAnimatedPlot: false,
      editorial: !!options.editorial,
      // Quick Explain: species are distinguished by shape as well as hue.
      quick: !!options.quick,
      // Focused step view: only the focused beat's own interaction highlights
      // its marks (stacked / all-steps view keeps lesson-global highlights).
      focused: !!options.focused,
      beat: beat,
      interaction: beat.interaction || null,
      readouts: beat.interaction && view.readouts ? (view.readouts[beat.interaction.id] || []) : []
    };
    var elements = beat.elements || [];
    // Id-less elements (conditional notes/links) hidden by their `when`.
    var hiddenEls = new Set();
    var hiddenAnon = view && view.hiddenAnon;
    if (hiddenAnon) {
      elements.forEach(function (elem, ei) {
        if (!elem.id && hiddenAnon["#" + beat.id + ":" + ei]) hiddenEls.add(elem);
      });
    }
    state.hiddenEls = hiddenEls;
    // Every visible path in this beat shares one coordinate scene; the scene
    // is placed once, at the first visible path's position in the flow.
    state.pathElems = elements.filter(function (e) { return e.t === "path" && !isHidden(state, e); });
    state.pathScenePlaced = false;
    var nodes = elements.filter(e => e.t === "node" && !isHidden(state,e));
    var links = elements.filter(e => e.t === "link");
    // A link may connect to a node defined in ANOTHER beat (the query row
    // stays while the KV row changes). Pull those node definitions in from
    // the lesson's node index so the wires can actually be drawn; foreign
    // nodes go first so they form the top row. Links hidden by their own
    // `when` must not drag their endpoints into a beat they don't belong to.
    if (links.length && view && view.nodesById) {
      var haveNode = {};
      nodes.forEach(function (n) { haveNode[n.id] = true; });
      var foreign = [];
      links.forEach(function (l) {
        if (isHidden(state, l)) return;
        [l.from, l.to].forEach(function (nid) {
          if (!nid || haveNode[nid]) return;
          var def = view.nodesById[nid];
          if (def && !isHidden(state, def)) { haveNode[nid] = true; foreign.push(def); }
        });
      });
      if (foreign.length) nodes = foreign.concat(nodes);
    }
    var localNodes = elements.filter(function (e) { return e.t === "node"; });
    var networkPlaced = false;
    elements.forEach(function (elem) {
      if (!networkPlaced && nodes.length && (elem === localNodes[0] ||
          (!localNodes.length && elem.t !== "link" && elem.t !== "node"))) {
        networkPlaced = true;
        placeNetwork(nodes, links, state);
      }
      if (elem.t !== "node" && elem.t !== "link") placeElement(elem, state);
    });
    if (!networkPlaced && nodes.length) placeNetwork(nodes, links, state);
    // Notes targeted at placed elements render as margin lines after them.
    var height = Math.max(state.y + VISUAL_PAD, 48);
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + inner + " " + height +
      '" width="' + inner + '" height="' + height + '" ' +
      (state.handleAttrs
        ? state.handleAttrs
        : 'role="' + (links.length ? 'group' : 'img') + '" aria-label="' + esc((beat.caption || "").slice(0, 90)) + '"') +
      (state.hasAnimatedPlot ? ' data-hc-animate="true"' : "") +
      ' data-beat-id="' + esc(beat.id) + '">';
    svg += '<title>' + esc((beat.caption || "").slice(0, 90)) + "</title>";
    svg += state.fragments.join("");
    svg += "</svg>";
    return { svg: svg, width: inner, height: height };
  }

  function isHidden(state, elem) {
    if (!elem.id) return !!(state.hiddenEls && state.hiddenEls.has(elem));
    if (state.view.gated[elem.id] && !state.view.visible[elem.id]) return true;
    return !state.view.visible[elem.id];
  }

  function highlightClass(state, elem) {
    if (elem.id && state.view.highlighted[elem.id]) {
      if (state.focused && state.view.focusedHighlighted && !state.view.focusedHighlighted[elem.id]) return "hc-el";
      return "hc-el hc-el-hot";
    }
    return "hc-el";
  }

  function tone(state, elem) {
    var t = typeof elem.tone === "number" ? elem.tone : 0;
    return state.tones[clamp(t, 0, 3)];
  }

  function placeElement(elem, state) {
    if (isHidden(state, elem)) return;
    switch (elem.t) {
      case "text": placeText(elem, state); break;
      case "equation": placeEquation(elem, state); break;
      case "plot": placePlot(elem, state); break;
      case "matrix": placeMatrix(elem, state); break;
      case "table": placeTable(elem, state); break;
      case "sequence": placeSequence(elem, state); break;
      case "path":
        if (!state.pathScenePlaced) {
          state.pathScenePlaced = true;
          placePathScene(state.pathElems || [elem], state);
        }
        break;
      case "note": placeNote(elem, state); break;
      case "illustration": placeIllustration(elem, state); break;
      case "artwork": placeArtwork(elem, state); break;
      case "particles": placeParticles(elem, state); break;
      case "stage": placeStage(elem, state); break;
      case "storyboard": placeStoryboard(elem, state); break;
      default: break;
    }
  }

  function placeText(elem, state) {
    var size = 15;
    // Lines start at VISUAL_PAD, so they may only wrap to the remaining
    // board width — wrapping at state.width let a full line clip its last
    // characters against the viewBox edge. Leave room for the circle ring.
    // Editorial measures this text in the book face while it renders in the
    // system face, which runs ~7% wider; keep a matching margin so the last
    // word never crosses the viewBox edge in the narrow panel.
    var maxW = Math.max(80, Math.floor((state.width - VISUAL_PAD) * (state.editorial ? 0.92 : 1)));
    var w = Math.min(state.measure(elem.text, size, false) + 4, maxW - 10);
    var lines = wrapText(elem.text, maxW, size, state.measure);
    var h = lines.length * (size + 4) + 6;
    var fill = elem.style === "accent" ? state.tones[0] : elem.style === "proposed" ? state.tones[3] : state.ink;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    lines.forEach(function (line, i) {
      frag += '<text x="' + VISUAL_PAD + '" y="' + (state.y + size + i * (size + 4)) +
        '" font-family="' + FONT + '" font-size="' + size + '" fill="' + fill + '">' + esc(line) + "</text>";
    });
    if (elem.mark === "underline" && lines.length) {
      var lastW = Math.min(state.measure(lines[lines.length - 1], size, false) + 4, state.width);
      frag += '<path pathLength="1" d="M ' + VISUAL_PAD + " " + (state.y + size + (lines.length - 1) * (size + 4) + 4) +
        " L " + (VISUAL_PAD + lastW) + " " + (state.y + size + (lines.length - 1) * (size + 4) + 4) +
        '" stroke="' + fill + '" stroke-width="2" fill="none" class="hc-hand"/>';
    }
    if (elem.mark === "circle" && lines.length > 1) {
      // A ring around wrapped lines would cut through them; loop the block.
      frag += '<rect pathLength="1" x="' + (VISUAL_PAD - 6) + '" y="' + (state.y - 2) + '" width="' + (w + 12) + '" height="' + (h + 2) +
        '" rx="14" stroke="' + fill + '" stroke-width="2" fill="none" class="hc-hand"/>';
    } else if (elem.mark === "circle") {
      frag += '<ellipse pathLength="1" cx="' + (VISUAL_PAD + w / 2) + '" cy="' + (state.y + h / 2) + '" rx="' + (w / 2 + 8) +
        '" ry="' + (h / 2 + 4) + '" stroke="' + fill + '" stroke-width="2" fill="none" class="hc-hand"/>';
    }
    frag += "</g>";
    state.fragments.push(frag);
    state.y += h + LINE_GAP;
  }

  function wrapRoleText(text, maxWidth, measure, role) {
    var size = roleSize(measure, role, 17.3);
    var words = [];
    String(text).split(/\s+/).forEach(function (word) {
      var part = "";
      for (var char of word) {
        if (part && measure(part + char, size, false, role) > maxWidth) {
          words.push(part);
          part = "";
        }
        part += char;
      }
      words.push(part);
    });
    var lines = [];
    var line = "";
    words.forEach(function (word) {
      var candidate = line ? line + " " + word : word;
      if (measure(candidate, size, false, role) <= maxWidth || !line) line = candidate;
      else { lines.push(line); line = word; }
    });
    if (line) lines.push(line);
    return lines.length ? lines : [""];
  }

  function wrapText(text, maxWidth, size, measure) {
    var words = [];
    String(text).split(/\s+/).forEach(function (word) {
      var part = "";
      for (var char of word) {
        if (part && measure(part + char, size, false) > maxWidth) {
          words.push(part);
          part = "";
        }
        part += char;
      }
      words.push(part);
    });
    var lines = [];
    var line = "";
    words.forEach(function (word) {
      var candidate = line ? line + " " + word : word;
      if (measure(candidate, size, false) <= maxWidth || !line) {
        line = candidate;
      } else {
        lines.push(line);
        line = word;
      }
    });
    if (line) lines.push(line);
    return lines.length ? lines : [""];
  }

  // Render a node as an inviting Living Notebook card/pill/circle with an
  // optional semantic icon from ICON_PATHS. Isometric server/database stacks
  // are ONLY drawn when icon is explicitly "server" or "database".
  function nodeGlyph(shape, icon, style) {
    var s = style || "card";
    var sh = shape || "box";
    var iconMarkup = icon && Object.prototype.hasOwnProperty.call(ICON_PATHS, icon) ? ICON_PATHS[icon] : "";

    // Explicit infrastructure stacks ONLY when requested via icon.
    if (icon === "server" && s !== "glyph" && s !== "badge") {
      var srv = '<ellipse cx="0" cy="20" rx="26" ry="7" fill="currentColor" opacity=".10"/>';
      for (var offset of [9, 0, -9]) {
        srv += '<g transform="translate(0 ' + offset + ')" stroke="currentColor" stroke-linejoin="round" stroke-width="1">' +
          '<path d="M-25 0l25 12 25-12v5L0 17-25 5Z" fill="#132038"/>' +
          '<path d="M0 12L25 0v5L0 17Z" fill="currentColor" fill-opacity=".40"/>' +
          '<path d="M-25 0L0-12 25 0 0 12Z" fill="#111d30"/>' +
          '<path d="M-25 0L0-12 25 0 0 12Z" fill="currentColor" fill-opacity=".26"/></g>';
      }
      return srv + '<path class="hc-core" d="M-11-9L0-14 11-9 0-4Z" fill="currentColor"/>';
    }
    if (icon === "database" && s !== "glyph" && s !== "badge") {
      var db = '<ellipse cx="0" cy="20" rx="24" ry="7" fill="currentColor" opacity=".10"/>';
      for (var y = 9; y >= -9; y -= 9) {
        db += '<g transform="translate(0 ' + y + ')" stroke="currentColor" stroke-width=".95">' +
          '<path d="M-21 0v5.5a21 8.5 0 0 0 42 0V0" fill="#101c2f"/>' +
          '<ellipse rx="21" ry="8.5" fill="#0d1d32"/><ellipse rx="21" ry="8.5" fill="currentColor" fill-opacity=".24"/>' +
          '<path d="M-15 8.5l4.5 1.8" stroke-width="1.8" stroke-linecap="round"/></g>';
      }
      return db + '<ellipse class="hc-core" cy="-9" rx="9" ry="3.5" fill="currentColor"/>';
    }

    var art = "";
    var centerDot = '<circle class="hc-core" r="5" fill="currentColor"/>' +
      '<circle r="9.5" fill="none" stroke="currentColor" stroke-opacity="0.32" stroke-width="1.4"/>';
    var emblem = iconMarkup
      ? '<g transform="translate(-11 -11) scale(0.9167)">' + iconMarkup + "</g>"
      : centerDot;

    if (s === "glyph") {
      art += '<circle r="21" fill="currentColor" fill-opacity="0.11" stroke="currentColor" stroke-opacity="0.30" stroke-width="1.2"/>';
      art += iconMarkup
        ? '<g transform="translate(-12.5 -12.5) scale(1.0417)">' + iconMarkup + "</g>"
        : centerDot;
      return art;
    }

    if (s === "badge") {
      art += '<rect x="-26" y="-14" width="52" height="28" rx="14" fill="currentColor" fill-opacity="0.20" stroke="currentColor" stroke-width="1.5"/>';
      art += iconMarkup
        ? '<g transform="translate(-9 -9) scale(0.75)">' + iconMarkup + "</g>"
        : '<circle class="hc-core" r="4.5" fill="currentColor"/>';
      return art;
    }

    if (s === "editorial") {
      if (sh === "circle") {
        art += '<circle r="20" fill="var(--ed-paper, var(--hc-lesson-paper, #101621))" stroke="currentColor" stroke-width="1.5"/>';
        art += '<circle r="17" fill="currentColor" fill-opacity="0.07"/>';
      } else if (sh === "pill") {
        art += '<rect x="-28" y="-17" width="56" height="34" rx="17" fill="var(--ed-paper, var(--hc-lesson-paper, #101621))" stroke="currentColor" stroke-width="1.5"/>';
        art += '<rect x="-25" y="-14" width="50" height="28" rx="14" fill="currentColor" fill-opacity="0.06"/>';
      } else {
        art += '<rect x="-26" y="-19" width="52" height="38" rx="10" fill="var(--ed-paper, var(--hc-lesson-paper, #101621))" stroke="currentColor" stroke-width="1.5"/>';
        art += '<path d="M-16 -19h32" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>';
        art += '<rect x="-24" y="-16" width="48" height="32" rx="8" fill="currentColor" fill-opacity="0.05"/>';
      }
      return art + emblem;
    }

    // Default "card": inviting Living Notebook rounded surface.
    if (sh === "circle") {
      art += '<ellipse cx="0" cy="21" rx="18" ry="4" fill="currentColor" opacity="0.10"/>';
      art += '<circle r="20" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-opacity="0.58" stroke-width="1.5"/>';
      art += '<circle r="15" fill="none" stroke="currentColor" stroke-opacity="0.20" stroke-width="1"/>';
    } else if (sh === "pill") {
      art += '<ellipse cx="0" cy="20" rx="24" ry="4" fill="currentColor" opacity="0.10"/>';
      art += '<rect x="-29" y="-17" width="58" height="34" rx="17" fill="currentColor" fill-opacity="0.13" stroke="currentColor" stroke-opacity="0.55" stroke-width="1.5"/>';
    } else {
      art += '<ellipse cx="0" cy="21" rx="23" ry="4" fill="currentColor" opacity="0.10"/>';
      art += '<rect x="-27" y="-19" width="54" height="38" rx="12" fill="currentColor" fill-opacity="0.12" stroke="currentColor" stroke-opacity="0.55" stroke-width="1.5"/>';
      art += '<path d="M-14 -12h28" stroke="currentColor" stroke-opacity="0.18" stroke-width="1" stroke-linecap="round"/>';
    }
    return art + emblem;
  }

  // Give each connection its own lane. Keep prose off the wires, particularly
  // when several connections share one endpoint.
  // A general node grid wraps after four nodes. With eight items this
  // sends the first four wires through the second row of labels. Give a
  // compact partition two stable rows and one shared label per row.
  function placeQuickPartition(nodes, edges, state, part) {
    var count = nodes.length - part.size;
    var per = part.size / count;
    var top = state.y + 41, bottom = top + 66;
    var cell = (state.width - 8) / part.size;
    var radius = Math.min(13, cell / 2 - 2);
    var option = state.interaction.options.find(function (o) { return o.value === count; });
    var marks = [], wires = [];
    function x(i, n) { return 4 + (i + 0.5) * (state.width - 8) / n; }
    function label(y, text) {
      marks.push('<text x="' + state.width / 2 + '" y="' + y +
        '" fill="' + state.ink + '" text-anchor="middle" font-size="13" font-weight="600">' + esc(text) + '</text>');
    }
    label(top - 24, part.size + " " + part.label);
    label(bottom + 33, option.label);
    var points = new Map();
    nodes.forEach(function (node, i) {
      var item = i < part.size, j = item ? i : i - part.size;
      var cx = x(j, item ? part.size : count), cy = item ? top : bottom;
      var tone = (item ? Math.floor(j / per) : j) % state.tones.length;
      var color = state.tones[tone];
      points.set(node.id, { x: cx, color: color });
      var shape = item ? '<circle r="' + radius + '"' :
        '<rect x="' + (-radius) + '" y="' + (-radius) + '" width="' + radius * 2 +
        '" height="' + radius * 2 + '" rx="4"';
      marks.push('<g data-node="' + esc(node.id) + '" role="button" tabindex="0" aria-pressed="false" aria-label="Trace ' +
        esc(node.label) + '" data-tone="' + tone + '" transform="translate(' + cx + ' ' + cy + ')">' +
        shape + ' fill="' + color + '" fill-opacity=".11" stroke="' + color + '" stroke-width="1.6"/>' +
        '<text y="4" font-size="11" font-weight="600" text-anchor="middle" fill="' + state.ink + '">' + (j + 1) + '</text></g>');
    });
    edges.forEach(function (edge) {
      var from = points.get(edge.from), to = points.get(edge.to);
      wires.push('<g data-from="' + esc(edge.from) + '" data-to="' + esc(edge.to) +
        '"><path class="hc-wire" pathLength="1" fill="none" stroke-width="1.8" stroke="' + to.color +
        '" d="M' + from.x + ' ' + (top + radius) + ' C' + from.x + ' ' + (top + 35) +
        ' ' + to.x + ' ' + (bottom - 35) + ' ' + to.x + ' ' + (bottom - radius) + '"/></g>');
    });
    state.fragments.push('<g font-family="' + FONT + '">' + wires.join("") + marks.join("") + '</g>');
    state.y = bottom + 40;
  }

  function placeNetwork(nodes, links, state) {
    var W = state.width, cols = Math.min(4, nodes.length);
    var cell = (W - 8) / cols;
    var lines = nodes.map(function (n) { return wrapText(n.label, Math.max(44, cell - 10), 12, state.measure); });
    var pos = new Map(), y = state.y + 8;
    var edges = links.filter(function (e) {
      return nodes.some(n => n.id === e.from) && nodes.some(n => n.id === e.to) && !isHidden(state, e);
    });
    var partition = state.quick && state.interaction && state.interaction.partition;
    if (partition && edges.length === partition.size && nodes.length > partition.size &&
        state.width >= partition.size * 20 + 8) {
      return placeQuickPartition(nodes, edges, state, partition);
    }
    var routes = [], bodies = [], labels = new Map();
    for (var i = 0; i < nodes.length; i += cols) {
      var group = nodes.slice(i, i + cols);
      var lanes = edges.filter(e => group.some(n => n.id === e.from) && group.some(n => n.id === e.to)).length;
      y += 28 + (lanes ? 18 + 10 * lanes : 0);
      group.forEach(function (n, j) {
        var x = W / 2 + (j - (group.length - 1) / 2) * cell;
        var toneIdx = typeof n.tone === "number" ? clamp(n.tone, 0, 3) : 0;
        var c = tone(state, n);
        pos.set(n.id, { x: x, y: y, labelLines: lines[i + j].length });
        var interactive = edges.some(e => e.from === n.id || e.to === n.id);
        var styleAttr = ' data-node-style="' + esc(n.style || (state.editorial ? "editorial" : "card")) + '"';
        var iconAttr = n.icon ? ' data-node-icon="' + esc(n.icon) + '"' : "";
        var attrs = (interactive ? ' data-node="' + esc(n.id) + '" role="button" tabindex="0" aria-pressed="false" aria-label="Trace ' + esc(n.label) + '"' : "") +
          ' data-tone="' + toneIdx + '"' + styleAttr + iconAttr;
        var glyph = '<g' + attrs + '><g transform="translate(' + x + " " + y + ')" class="' + highlightClass(state, n) + ' hc-node-card" color="' + c + '">' +
          nodeGlyph(n.shape, n.icon, n.style || (state.editorial ? "editorial" : "card")) + "</g>";
        lines[i + j].forEach(function (line, k) {
          glyph += '<text x="' + x + '" y="' + (y + 38 + k * 15) + '" text-anchor="middle" font-size="12" font-weight="550" fill="' + state.ink + '">' + esc(line) + "</text>";
        });
        bodies.push(glyph + "</g>");
      });
      y += 40 + 15 * Math.max(...lines.slice(i, i + cols).map(l => l.length));
    }
    edges.sort((a, b) => Math.abs(pos.get(a.from).x - pos.get(a.to).x) - Math.abs(pos.get(b.from).x - pos.get(b.to).x));
    var lanesByRow = new Map();
    edges.forEach(function (e, index) {
      var a = pos.get(e.from), b = pos.get(e.to);
      var edgeToneIdx = typeof e.tone === "number" ? clamp(e.tone, 0, 3) : (index % state.tones.length);
      var c = labels.get(e.label)?.color || state.tones[edgeToneIdx];
      var lane = lanesByRow.get(a.y) || 0;
      lanesByRow.set(a.y, lane + 1);
      var start = a.y - 21, end = b.y - 21;
      var top = start - 22 - 12 * lane;
      var d = "M" + a.x + " " + start + " C" + a.x + " " + top + " " + b.x + " " + top + " " + b.x + " " + end;
      var arrowHead = "";
      if (a.y !== b.y) {
        var goingDown = a.y < b.y;
        var sy1 = goingDown ? (a.y + 24 + (a.labelLines || 1) * 15) : (a.y - 21);
        var ey1 = goingDown ? (b.y - 22) : (b.y + 24 + (b.labelLines || 1) * 15);
        var my1 = (sy1 + ey1) / 2;
        d = "M" + a.x.toFixed(1) + " " + sy1.toFixed(1) + " C" + a.x.toFixed(1) + " " + my1.toFixed(1) + " " +
          b.x.toFixed(1) + " " + my1.toFixed(1) + " " + b.x.toFixed(1) + " " + ey1.toFixed(1);
        if (e.style === "arrow") {
          arrowHead = goingDown
            ? '<path d="M' + (b.x - 4) + " " + (ey1 - 6) + " l4 6 4 -6" + '" fill="none" stroke="' + c + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
            : '<path d="M' + (b.x - 4) + " " + (ey1 + 6) + " l4 -6 4 6" + '" fill="none" stroke="' + c + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>';
        }
      } else if (e.style === "arrow") {
        arrowHead = '<path d="M' + (b.x - 4) + " " + (end - 6) + ' l4 6 4 -6" fill="none" stroke="' + c + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>';
      }
      var dash = e.style === "dashed" ? ' stroke-dasharray="4 5"' : "";
      var pair = ' data-from="' + esc(e.from) + '" data-to="' + esc(e.to) + '" data-tone="' + edgeToneIdx + '"';
      routes.push("<g" + pair + '><path ' + (dash ? "" : 'pathLength="1" ') + 'class="hc-wire" d="' + d + '" fill="none" stroke="' + c + '" stroke-width="1.7" stroke-linecap="round"' + dash + "/>" + arrowHead + "</g>");
      if (e.label) {
        if (!labels.has(e.label)) labels.set(e.label, { text: e.label, color: c, pair: pair });
        else labels.get(e.label).pair = ""; // A shared legend applies to multiple paths.
      }
    });
    state.fragments.push('<g font-family="' + FONT + '">' + routes.join("") + bodies.join("") + "</g>");
    state.y = y;
    labels.forEach(function (l) {
      state.fragments.push("<g" + l.pair + ">");
      var rows = wrapText(l.text, W - 42, 12, state.measure);
      state.fragments.push('<rect x="12" y="' + (state.y + 4) + '" width="12" height="2" rx="1" fill="' + l.color + '"/>');
      rows.forEach(function (row) {
        state.fragments.push('<text x="32" y="' + (state.y + 9) + '" font-family="' + FONT + '" font-size="12" fill="' + state.inkSoft + '">' + esc(row) + "</text>");
        state.y += 17;
      });
      state.fragments.push("</g>");
    });
    state.y += 5;
  }

  function placeEquation(elem, state) {
    if (state.editorial) { placeEditorialEquation(elem, state); return; }
    var size = 17;
    var expr = elem.expression;
    var hl = (elem.highlight || [])[0];
    var natural = state.measure(expr, size, true);
    // A long expression is set smaller to fit the board, never clipped.
    if (natural > state.width - 8) size = Math.max(9, Math.floor(size * (state.width - 8) / natural * 10) / 10);
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    var cx = state.width / 2;
    var w = Math.min(state.measure(expr, size, true) + 8, state.width);
    if (hl && expr.indexOf(hl) >= 0) {
      var pre = expr.slice(0, expr.indexOf(hl));
      var post = expr.slice(expr.indexOf(hl) + hl.length);
      var total = state.measure(expr, size, true);
      var startX = Math.max(2, cx - total / 2);
      var offset = 0;
      frag += '<text x="' + startX + '" y="' + (state.y + size) + '" font-family="' + FONT_MONO + '" font-size="' + size + '" fill="' + state.ink + '">';
      if (pre) { frag += esc(pre); offset += state.measure(pre, size, true); }
      frag += '<tspan fill="' + state.tones[3] + '" font-weight="600">' + esc(hl) + "</tspan>";
      offset += state.measure(hl, size, true);
      if (post) frag += esc(post);
      frag += "</text>";
    } else {
      frag += '<text x="' + cx + '" y="' + (state.y + size) + '" text-anchor="middle" font-family="' + FONT_MONO + '" font-size="' + size + '" fill="' + state.ink + '">' + esc(expr) + "</text>";
    }
    frag += "</g>";
    state.fragments.push(frag);
    state.y += size + 10 + LINE_GAP;
  }

  function placeEditorialEquation(elem, state) {
    var expr = elem.expression;
    var hl = (elem.highlight || [])[0];
    var size = roleSize(state.measure, "formula", 17.6);
    var natural = state.measure(expr, size, false, "formula");
    // A long expression is set smaller to fit the board, never clipped. The
    // stylesheet sets the role's default size, so a fitted size must ride on
    // the element itself (inline style beats the role rule).
    var shrunk = natural > state.width - 8;
    if (shrunk) size = Math.max(9, Math.floor(size * (state.width - 8) / natural * 10) / 10);
    var total = state.measure(expr, size, false, "formula");
    var cx = state.width / 2;
    var startX = Math.max(2, cx - total / 2);
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    frag += '<text data-role="formula" x="' + startX.toFixed(1) + '" y="' + (state.y + size) + '"' +
      (shrunk ? ' style="font-size:' + size.toFixed(1) + 'px"' : "") + ' fill="var(--ed-ink, currentColor)">';
    if (hl && expr.indexOf(hl) >= 0) {
      var pre = expr.slice(0, expr.indexOf(hl));
      var post = expr.slice(expr.indexOf(hl) + hl.length);
      if (pre) frag += esc(pre);
      frag += '<tspan fill="var(--ed-blue, currentColor)" font-weight="600">' + esc(hl) + "</tspan>";
      if (post) frag += esc(post);
    } else {
      frag += esc(expr);
    }
    frag += "</text></g>";
    state.fragments.push(frag);
    state.y += size + 10 + LINE_GAP;
  }

  // Sample a curve and clip it at the frame in data space: off-screen
  // samples are dropped (not flattened onto the border), and the segment is
  // cut exactly where it crosses the top or bottom of the y range.
  function clippedCurveSegments(ast, params, xAxis, yAxis, count) {
    var lo = yAxis.min, hi = yAxis.max;
    var segments = [], seg = [];
    function pushSeg() { if (seg.length > 1) segments.push(seg); seg = []; }
    function at(xv) {
      var yv = contract.evalExprSafe(ast, Object.assign({ x: xv }, params));
      return (typeof yv === "number" && isFinite(yv)) ? { x: xv, y: yv } : null;
    }
    function cross(a, b, bound) {
      var dy = b.y - a.y;
      if (!dy) return null;
      var t = clamp((bound - a.y) / dy, 0, 1);
      return { x: a.x + (b.x - a.x) * t, y: bound };
    }
    var prev = null;
    for (var s = 0; s <= count; s++) {
      var xv = xAxis.min + ((xAxis.max - xAxis.min) * s) / count;
      var cur = at(xv);
      if (!cur) { pushSeg(); prev = null; continue; }
      var cin = cur.y >= lo && cur.y <= hi;
      if (!prev) { if (cin) seg = [cur]; prev = cur; continue; }
      var pin = prev.y >= lo && prev.y <= hi;
      if (pin && cin) {
        seg.push(cur);
      } else if (pin && !cin) {
        var outBound = cur.y < lo ? lo : hi;
        var c1 = cross(prev, cur, outBound);
        if (c1) seg.push(c1);
        pushSeg();
      } else if (!pin && cin) {
        var inBound = prev.y < lo ? lo : hi;
        var c2 = cross(prev, cur, inBound);
        seg = c2 ? [c2, cur] : [cur];
      } else if ((prev.y < lo && cur.y > hi) || (prev.y > hi && cur.y < lo)) {
        // The segment crosses the whole frame between two samples.
        var a = prev.y < lo ? cross(prev, cur, lo) : cross(prev, cur, hi);
        var b = prev.y < lo ? cross(prev, cur, hi) : cross(prev, cur, lo);
        if (a && b) { pushSeg(); segments.push([a, b]); }
      } else {
        pushSeg();
      }
      prev = cur;
    }
    pushSeg();
    return segments;
  }

  function clipId(beat, elem, suffix) {
    var raw = String((beat && beat.id) || "b") + "-" + String((elem && elem.id) || "p") + (suffix ? "-" + suffix : "");
    return "hc-clip-" + raw.replace(/[^A-Za-z0-9_-]/g, "-");
  }

  function buildPlotFillData(elem, state, params, fillParams, curveAsts, xAxis, yAxis, sx, sy, paperBg, labelSize, isEditorial) {
    var pathFrags = [];
    var labelFrags = [];
    var animT = elem.animate === true ? (state.t || 0) : 0;
    var evalParams = elem.animate === true ? Object.assign({ t: animT }, params) : params;
    var fills = (elem.fills || []).slice(0, 3);
    fills.forEach(function (fill, fi) {
      if (!fill || !Array.isArray(fill.between) || fill.between.length !== 2) return;
      var ast0 = curveAsts[fill.between[0]];
      if (!ast0) return;
      var ast1 = fill.between[1] === null ? null : curveAsts[fill.between[1]];
      var fx0 = xAxis.min;
      var fx1 = xAxis.max;
      if (typeof fill.from === "string") {
        var fAst0 = contract.compileExpr(fill.from, fillParams).ast;
        var fv0 = fAst0 ? contract.evalExprSafe(fAst0, evalParams) : null;
        if (typeof fv0 === "number" && isFinite(fv0)) fx0 = fv0;
      }
      if (typeof fill.to === "string") {
        var fAst1 = contract.compileExpr(fill.to, fillParams).ast;
        var fv1 = fAst1 ? contract.evalExprSafe(fAst1, evalParams) : null;
        if (typeof fv1 === "number" && isFinite(fv1)) fx1 = fv1;
      }
      fx0 = clamp(fx0, xAxis.min, xAxis.max);
      fx1 = clamp(fx1, xAxis.min, xAxis.max);
      if (fx1 <= fx0 + 1e-9) return;
      var steps = 48;
      var topPts = [];
      var botPts = [];
      var bestGap = -1;
      var midX = (fx0 + fx1) / 2;
      var midY = (yAxis.min + yAxis.max) / 2;
      for (var s = 0; s <= steps; s++) {
        var xv = fx0 + ((fx1 - fx0) * s) / steps;
        var ep = Object.assign({ x: xv }, evalParams);
        var y0v = contract.evalExprSafe(ast0, ep);
        var y1v = ast1 ? contract.evalExprSafe(ast1, ep) : 0;
        if (typeof y0v !== "number" || !isFinite(y0v) || typeof y1v !== "number" || !isFinite(y1v)) continue;
        var cy0 = clamp(y0v, yAxis.min, yAxis.max);
        var cy1 = clamp(y1v, yAxis.min, yAxis.max);
        topPts.push([sx(xv), sy(cy0)]);
        botPts.push([sx(xv), sy(cy1)]);
        var gap = Math.abs(cy0 - cy1);
        if (gap > bestGap) {
          bestGap = gap;
          midX = sx(xv);
          midY = (sy(cy0) + sy(cy1)) / 2;
        }
      }
      if (topPts.length < 2) return;
      var d = "M " + topPts[0][0].toFixed(1) + " " + topPts[0][1].toFixed(1);
      for (var i = 1; i < topPts.length; i++) {
        d += " L " + topPts[i][0].toFixed(1) + " " + topPts[i][1].toFixed(1);
      }
      for (var j = botPts.length - 1; j >= 0; j--) {
        d += " L " + botPts[j][0].toFixed(1) + " " + botPts[j][1].toFixed(1);
      }
      d += " Z";
      var toneIdx = typeof fill.tone === "number" ? clamp(fill.tone, 0, 3) : (fi % 4);
      var color = state.tones[toneIdx];
      pathFrags.push('<path class="hc-plot-fill" data-fill-index="' + fi + '" data-tone="' + toneIdx +
        '" d="' + d + '" fill="' + color + '" fill-opacity="' + (isEditorial ? "0.14" : "0.18") + '" stroke="none"/>');
      if (fill.label) {
        var lw = state.measure(fill.label, labelSize, false, isEditorial ? "legend" : undefined);
        var bx = clamp(midX - lw / 2, sx(xAxis.min) + 4, Math.max(sx(xAxis.min) + 4, sx(xAxis.max) - lw - 4));
        var by = clamp(midY + labelSize * 0.35, sy(yAxis.max) + labelSize + 4, sy(yAxis.min) - 4);
        labelFrags.push('<g class="hc-plot-fill-label" data-tone="' + toneIdx + '">' +
          '<rect x="' + (bx - 4).toFixed(1) + '" y="' + (by - labelSize + 1).toFixed(1) + '" width="' + (lw + 8).toFixed(1) +
          '" height="' + (labelSize + 4).toFixed(1) + '" rx="4" fill="' + paperBg + '" fill-opacity="0.9"/>' +
          '<text x="' + (bx + lw / 2).toFixed(1) + '" y="' + by.toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
          '" font-size="' + labelSize + '" font-weight="550" fill="' + color + '">' + esc(fill.label) + "</text></g>");
      }
    });
    return { pathFrags: pathFrags, labelFrags: labelFrags };
  }

  function buildDraggableGuidePill(axis, item, v, pxOrPy, inter, sx, sy, plotL, plotR, plotT, plotB, color, textFill, state) {
    var gridMax = stepGridMax(inter.min, inter.max, inter.step);
    var isY = axis === "y";
    var pillText = fmtWithUnit(v, inter.unit);
    var pillW = Math.max(38, state.measure(pillText, 11, false) + 12);
    var pillH = 22;
    var cx = isY ? clamp(plotL + pillW / 2 + 4, plotL + 4, plotR - 4) : clamp(pxOrPy, plotL + pillW / 2, plotR - pillW / 2);
    var cy = isY ? clamp(pxOrPy, plotT + pillH / 2, plotB - pillH / 2) : Math.max(plotT + pillH / 2 + 2, plotB - pillH / 2 - 4);
    var handleData = 'data-hc-handle="true" data-hc-axis="' + axis +
      '" data-hc-interaction="' + esc(inter.id) +
      '" data-hc-param="' + esc(inter.param) +
      '" ' + (isY
        ? 'data-hc-plot-y0="' + sy(inter.min).toFixed(3) + '" data-hc-plot-y1="' + sy(gridMax).toFixed(3) + '"'
        : 'data-hc-plot-x0="' + sx(inter.min).toFixed(3) + '" data-hc-plot-x1="' + sx(gridMax).toFixed(3) + '"') +
      ' data-hc-plot-min="' + inter.min + '" data-hc-plot-max="' + gridMax + '" data-hc-plot-step="' + inter.step + '"';
    var sliderAttrs = handleData + ' role="slider" tabindex="0" aria-label="' + esc(inter.prompt) +
      '" aria-valuemin="' + inter.min + '" aria-valuemax="' + gridMax +
      '" aria-valuenow="' + fmtNum(v) + '" aria-valuetext="' + esc((item.label ? item.label + " " : "") + pillText) + '"';
    var hitRect = isY
      ? '<rect x="' + plotL.toFixed(1) + '" y="' + (pxOrPy - 16).toFixed(1) + '" width="' + Math.max(44, plotR - plotL).toFixed(1) + '" height="32" fill="transparent" pointer-events="all"/>'
      : '<rect x="' + (pxOrPy - 16).toFixed(1) + '" y="' + plotT.toFixed(1) + '" width="32" height="' + Math.max(44, plotB - plotT).toFixed(1) + '" fill="transparent" pointer-events="all"/>';
    var grip = '<g class="hc-handle hc-guide-handle" data-guide-axis="' + axis + '" ' + handleData + ">" +
      hitRect +
      '<rect x="' + (cx - pillW / 2).toFixed(1) + '" y="' + (cy - pillH / 2).toFixed(1) + '" width="' + pillW.toFixed(1) +
      '" height="' + pillH + '" rx="7" fill="' + color + '" stroke="' + textFill + '" stroke-width="1.2"/>' +
      '<text x="' + cx.toFixed(1) + '" y="' + (cy + 3.8).toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
      '" font-size="11" font-weight="600" fill="' + textFill + '">' + esc(pillText) + "</text></g>";
    return { grip: grip, sliderAttrs: sliderAttrs };
  }

  function compactLinePlot(elem, state) {
    return state.quick && !(elem.points || []).length && !(elem.vlines || []).length && !(elem.hlines || []).length &&
      (state.beat.elements || []).filter(function (e) { return e.t === "plot"; }).length > 1;
  }

  function placePlot(elem, state) {
    if (state.editorial) { placeEditorialPlot(elem, state); return; }
    var pw = state.width - 16;
    var ph = compactLinePlot(elem, state) ? 114 : 170;
    var x0 = 14, y0 = state.y + 6;
    var xAxis = elem.x || { min: 0, max: 100 };
    var yAxis = elem.y;
    var params = state.view.params;
    var anim = elem.animate === true;
    if (anim) state.hasAnimatedPlot = true;
    var animT = anim ? (state.t || 0) : 0;
    var evalParams = anim ? Object.assign({ t: animT }, params) : params;
    var axisParams = declaredParamsFromState(state);
    var plotParams = Object.assign({}, axisParams);
    var fillParams = Object.assign({}, axisParams);
    if (anim) {
      plotParams.t = true;
      fillParams.t = true;
    }
    var inter = state.interaction && state.interaction.kind === "drag" ? state.interaction : null;
    var cid = clipId(state.beat, elem);
    function sx(v) { return x0 + ((v - xAxis.min) / (xAxis.max - xAxis.min)) * (pw - 26); }
    function sy(v) { return y0 + ph - 18 - ((v - yAxis.min) / (yAxis.max - yAxis.min)) * (ph - 30); }
    var plotL = x0 + 2, plotR = x0 + pw - 22, plotT = y0 + 2, plotB = y0 + ph - 18;
    var frag = '<g class="' + highlightClass(state, elem) + '"' + (anim ? ' data-hc-animate="true"' : "") + ">";
    // Frame + axes
    frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + (pw - 20) + '" height="' + (ph - 16) + '" rx="8" fill="none" stroke="' + state.inkSoft + '" stroke-opacity="0.35" stroke-width="1"/>';
    frag += '<path d="M ' + plotL + " " + plotB + " L " + plotR + " " + plotB + '" stroke="' + state.inkSoft + '" stroke-width="1.2"/>';
    frag += '<path d="M ' + plotL + " " + plotT + " L " + plotL + " " + plotB + '" stroke="' + state.inkSoft + '" stroke-width="1.2"/>';
    if (yAxis.label) {
      frag += '<text x="' + (x0 + 6) + '" y="' + (y0 + 12) + '" font-family="' + FONT + '" font-size="10.5" fill="' + state.inkSoft + '">' + esc(yAxis.label) + "</text>";
    }
    // Compile curves once so fills share the exact ASTs.
    var curveAsts = (elem.curves || []).map(function (curve) {
      return curve.__ast || contract.compileExpr(curve.expr, plotParams).ast;
    });
    var fillData = buildPlotFillData(elem, state, params, fillParams, curveAsts, xAxis, yAxis, sx, sy, "var(--hc-lesson-paper, #080f1b)", 10, false);
    // Curves: sample y = f(x) with the bound identifier "x" (and "t" when animated).
    var curveFrags = [];
    var legend = [];
    (elem.curves || []).forEach(function (curve, ci) {
      var ast = curveAsts[ci];
      if (!ast) return;
      var pts = [];
      var sampleCount = anim ? 64 : 40;
      for (var s = 0; s <= sampleCount; s++) {
        var xv0 = xAxis.min + ((xAxis.max - xAxis.min) * s) / sampleCount;
        var yv0 = contract.evalExprSafe(ast, Object.assign({ x: xv0 }, evalParams));
        if (yv0 === null) continue;
        var px0 = sx(xv0), py0 = sy(clamp(yv0, yAxis.min, yAxis.max));
        pts.push((pts.length ? " L " : "M ") + px0.toFixed(1) + " " + py0.toFixed(1));
      }
      if (pts.length > 1) {
        var color = state.tones[ci % 4];
        curveFrags.push('<path d="' + pts.join("") + '" stroke="' + color + '" stroke-width="2" fill="none"' +
          (curve.style === "dashed" ? ' stroke-dasharray="6 4"' : "") + "/>");
        if (curve.label) legend.push({ text: curve.label, color: color, dashed: curve.style === "dashed" });
      }
    });
    if (fillData.pathFrags.length || curveFrags.length) {
      frag += '<defs><clipPath id="' + cid + '"><rect x="' + (plotL - 1) + '" y="' + (plotT - 1) + '" width="' + (plotR - plotL + 2) +
        '" height="' + (plotB - plotT + 2) + '" rx="4"/></clipPath></defs>';
      if (fillData.pathFrags.length) {
        frag += '<g clip-path="url(#' + cid + ')">' + fillData.pathFrags.join("") + "</g>";
      }
      if (curveFrags.length) frag += curveFrags.join("");
      if (fillData.labelFrags.length) frag += fillData.labelFrags.join("");
    }
    // Guide and point labels must stay inside the plot frame / SVG board even
    // on a 320px card: try the preferred side first, flip to the other side
    // of the anchor when it would run past the edge, and as a last resort
    // clamp the x so the text never clips against the viewBox.
    function plotLabel(text, startX, endX, y, fill) {
      var w = state.measure(text, 10, false);
      var minX = plotL, maxX = plotR;
      var lx, anchor;
      if (startX + w <= maxX) { lx = startX; anchor = "start"; }
      else if (endX - w >= minX) { lx = endX; anchor = "end"; }
      else { lx = Math.max(minX, maxX - w); anchor = "start"; }
      return '<text x="' + lx.toFixed(1) + '" y="' + y + '"' + (anchor === "end" ? ' text-anchor="end"' : "") +
        ' font-family="' + FONT + '" font-size="10" fill="' + fill + '">' + esc(text) + "</text>";
    }
    var gripFrags = [];
    var vlineLabels = 0;
    (elem.vlines || []).forEach(function (item) {
      var ast = item.__ast || contract.compileExpr(item.at, axisParams).ast;
      if (!ast) return;
      var v = contract.evalExprSafe(ast, params);
      if (v === null || v < xAxis.min || v > xAxis.max) return;
      var px = sx(v);
      var wired = !!(item.draggable && inter && astUsesVar(ast, inter.param));
      var label = "";
      if (item.label) {
        var ly = y0 + 12 + (vlineLabels++ % 3) * 12;
        label = plotLabel(item.label, px + 4, px - 4, ly, state.tones[3]);
      }
      frag += '<path data-guide="v"' + (item.draggable ? ' data-guide-draggable="true"' : "") +
        ' d="M ' + px + " " + plotT + " L " + px + " " + plotB + '" stroke="' + (wired ? state.tones[0] : state.tones[3]) +
        '" stroke-width="1.6" stroke-dasharray="4 3"/>' + label;
      if (wired) {
        var vg = buildDraggableGuidePill("x", item, v, px, inter, sx, sy, plotL, plotR, plotT, plotB, state.tones[0], "var(--hc-lesson-paper, #080f1b)", state);
        gripFrags.push(vg.grip);
        if (!state.handleAttrs) state.handleAttrs = vg.sliderAttrs;
      }
    });
    (elem.hlines || []).forEach(function (item) {
      var ast = item.__ast || contract.compileExpr(item.at, axisParams).ast;
      if (!ast) return;
      var v = contract.evalExprSafe(ast, params);
      if (v === null || v < yAxis.min || v > yAxis.max) return;
      var py = sy(v);
      var wired = !!(item.draggable && inter && astUsesVar(ast, inter.param));
      frag += '<path data-guide="h"' + (item.draggable ? ' data-guide-draggable="true"' : "") +
        ' d="M ' + plotL + " " + py + " L " + plotR + " " + py + '" stroke="' + (wired ? state.tones[0] : state.tones[3]) +
        '" stroke-width="1.6" stroke-dasharray="4 3"/>' +
        (item.label ? plotLabel(item.label, x0 + 6, plotR, py - 4, state.tones[3]) : "");
      if (wired) {
        var hg = buildDraggableGuidePill("y", item, v, py, inter, sx, sy, plotL, plotR, plotT, plotB, state.tones[0], "var(--hc-lesson-paper, #080f1b)", state);
        gripFrags.push(hg.grip);
        if (!state.handleAttrs) state.handleAttrs = hg.sliderAttrs;
      }
    });
    (elem.points || []).forEach(function (pt) {
      var ax = contract.compileExpr(pt.x, plotParams).ast;
      var ay = contract.compileExpr(pt.y, plotParams).ast;
      if (!ax || !ay) return;
      var xv = contract.evalExprSafe(ax, evalParams);
      var yv = contract.evalExprSafe(ay, evalParams);
      if (xv === null || yv === null) return;
      var ppx = sx(clamp(xv, xAxis.min, xAxis.max));
      var ppy = sy(clamp(yv, yAxis.min, yAxis.max));
      frag += '<circle cx="' + ppx.toFixed(1) + '" cy="' + ppy.toFixed(1) + '" r="4" fill="' + state.tones[2] + '"/>';
      if (pt.label) {
        frag += plotLabel(pt.label, ppx + 7, ppx - 7, (ppy + 3).toFixed(1), state.ink);
      }
    });
    if (gripFrags.length) frag += gripFrags.join("");
    var lx = x0 + 2, ly = y0 + ph + 2;
    legend.forEach(function (item) {
      var w = 16 + state.measure(item.text, 10.5, false);
      if (lx + w > x0 + pw - 20 && lx > x0 + 2) { lx = x0 + 2; ly += 14; }
      var swatch = item.dashed
        ? '<line x1="' + lx + '" y1="' + (ly - 3) + '" x2="' + (lx + 11) + '" y2="' + (ly - 3) +
          '" stroke="' + item.color + '" stroke-width="2" stroke-dasharray="4 2.5" stroke-linecap="round"/>'
        : '<rect x="' + lx + '" y="' + (ly - 4) + '" width="10" height="2" rx="1" fill="' + item.color + '"/>';
      frag += swatch +
        '<text x="' + (lx + 14) + '" y="' + ly + '" font-family="' + FONT + '" font-size="10.5" fill="' + item.color + '">' + esc(item.text) + "</text>";
      lx += w + 12;
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += ph + (legend.length ? ly - (y0 + ph) + 8 : 0) + LINE_GAP;
  }

  function placeEditorialPlot(elem, state) {
    var pw = state.width - 16;
    var x0 = 14, y0 = state.y + 4;
    var xAxis = elem.x || { min: 0, max: 100 };
    var yAxis = elem.y;
    var params = state.view.params;
    var anim = elem.animate === true;
    if (anim) state.hasAnimatedPlot = true;
    var animT = anim ? (state.t || 0) : 0;
    var evalParams = anim ? Object.assign({ t: animT }, params) : params;
    var plotL = x0 + 32, plotR = x0 + pw - 22;
    var inter = state.interaction && state.interaction.kind === "drag" ? state.interaction : null;
    var binding = boundDragPoint(elem, inter);
    var axisParams = declaredParamsFromState(state);
    var plotParams = Object.assign({}, axisParams);
    var fillParams = Object.assign({}, axisParams);
    if (anim) {
      plotParams.t = true;
      fillParams.t = true;
    }
    var axisSize = roleSize(state.measure, "axis", 15);
    var readingSize = roleSize(state.measure, "reading", 17);
    var rows = state.readouts || [];
    // Quick cards already show the live readout beside the slider. Repeating
    // it over each chart can obscure the comparison between two plots.
    var readingText = !state.quick && inter && rows.length ? rows[0].label + "  " + rows[0].value : "";
    var readingW = readingText ? state.measure(readingText, readingSize, false, "reading") : 0;
    // Axis labels are measured and kept inside the verified board: a y label
    // too long for the left gutter moves above the plot (taking its own row
    // when the reading would collide) instead of escaping the drawing area.
    var yLabel = yAxis && yAxis.label ? String(yAxis.label) : "";
    var yLabelW = yLabel ? state.measure(yLabel, axisSize, false, "axis") : 0;
    var yLabelAbove = !!yLabel && yLabelW > plotL - 10;
    var topExtra = 0;
    if (yLabelAbove && readingText) {
      var halfPlot = (plotR - plotL) / 2;
      if (yLabelW + 8 > halfPlot - readingW / 2) topExtra = 20;
    }
    var ph = (compactLinePlot(elem, state) ? 134 : 190) + topExtra;
    var plotT = y0 + 30 + topExtra, plotB = y0 + ph - 30;
    function sx(v) { return plotL + ((v - xAxis.min) / (xAxis.max - xAxis.min)) * (plotR - plotL); }
    function sy(v) { return plotB - ((v - yAxis.min) / (yAxis.max - yAxis.min)) * (plotB - plotT); }
    var frag = '<g class="' + highlightClass(state, elem) + '"' + (anim ? ' data-hc-animate="true"' : "") + ">";
    var cid = clipId(state.beat, elem);
    // Changing value: the interaction's first checked readout in a steady place.
    if (readingText) {
      frag += '<text data-role="reading" x="' + ((plotL + plotR) / 2).toFixed(1) + '" y="' + (y0 + 16) +
        '" text-anchor="middle">' + esc(readingText) + "</text>";
    }
    // Subtle grid, then axes through zero when zero is in range (else frame edge).
    var grid = "";
    for (var g = 1; g <= 3; g++) {
      var gx = plotL + ((plotR - plotL) * g) / 4;
      var gy = plotT + ((plotB - plotT) * g) / 4;
      grid += "M" + gx.toFixed(1) + " " + plotT + "V" + plotB + "M" + plotL + " " + gy.toFixed(1) + "H" + plotR;
    }
    frag += '<path d="' + grid + '" stroke="var(--ed-ink, currentColor)" opacity=".09" stroke-dasharray="2 4" fill="none"/>';
    var zeroX = (xAxis.min <= 0 && 0 <= xAxis.max) ? sx(0) : plotL;
    var zeroY = (yAxis.min <= 0 && 0 <= yAxis.max) ? sy(0) : plotB;
    frag += '<path d="M' + plotL + " " + zeroY.toFixed(1) + "H" + plotR + "M" + zeroX.toFixed(1) + " " + plotT + "V" + plotB +
      '" stroke="var(--ed-ink, currentColor)" opacity=".27" stroke-width="1" fill="none"/>';
    if (state.quick && isFinite(yAxis.min) && isFinite(yAxis.max) && yAxis.max > yAxis.min) {
      var qTicks = [yAxis.max];
      if (yAxis.min < 0 && yAxis.max > 0) qTicks.push(0);
      qTicks.push(yAxis.min);
      qTicks.forEach(function (tv) {
        var ty = sy(tv) + 3.2;
        frag += '<text class="hc-q-ytick" x="' + (plotL - 5).toFixed(1) + '" y="' + ty.toFixed(1) +
          '" text-anchor="end" font-family="' + FONT_MONO + '" font-size="9.5" fill="var(--ed-soft, currentColor)" opacity="0.68">' +
          esc(fmtNum(tv)) + "</text>";
      });
    }
    if (xAxis.label) {
      var xLabel = String(xAxis.label);
      var xFits = state.measure(xLabel, axisSize, false, "axis") <= plotR - plotL - 4;
      frag += '<text data-role="axis" x="' + (xFits ? plotR : plotL).toFixed(1) + '" y="' + (plotB + 19) +
        '" text-anchor="' + (xFits ? "end" : "start") + '">' + esc(xLabel) + "</text>";
    }
    if (yLabel) {
      if (yLabelAbove) {
        frag += '<text data-role="axis" x="' + plotL.toFixed(1) + '" y="' + (plotT - 10) + '" text-anchor="start">' + esc(yLabel) + "</text>";
      } else {
        frag += '<text data-role="axis" x="' + (plotL - 8) + '" y="' + (plotT + 4) + '" text-anchor="end">' + esc(yLabel) + "</text>";
      }
    }
    // Measured label registry: guide and point labels are placed against each
    // other (and the reading) so they never sit on top of one another — e.g.
    // the price-ceiling label and the "equilibrium $80" point label.
    var labelBoxes = [];
    if (readingText) {
      labelBoxes.push({ x: (plotL + plotR) / 2 - readingW / 2, y: y0 + 16 - readingSize + 2, w: readingW, h: readingSize });
    }
    function placeAxisLabel(text, candidates) {
      var w = state.measure(text, axisSize, false, "axis");
      function boxOf(c) { return { x: c.anchor === "end" ? c.x - w : c.x, y: c.y - axisSize + 2, w: w, h: axisSize }; }
      function collides(box, labelsOnly) {
        return labelBoxes.some(function (b) {
          if (labelsOnly && b.line) return false;
          return box.x < b.x + b.w + 2 && box.x + box.w + 2 > b.x && box.y < b.y + b.h + 2 && box.y + box.h + 2 > b.y;
        });
      }
      function inside(box) { return box.x >= plotL - 1 && box.x + box.w <= plotR + 1; }
      var pick = null, pickBox = null;
      for (var pass = 0; pass < 4 && !pick; pass++) {
        for (var i = 0; i < candidates.length; i++) {
          var c = candidates[i], b = boxOf(c);
          if (pass === 0 && !inside(b)) continue;
          if (pass < 2 && collides(b)) continue;
          if (pass === 2 && collides(b, true)) continue;
          pick = c; pickBox = b; break;
        }
      }
      if (!pick) { pick = candidates[0]; pickBox = boxOf(pick); }
      if (pickBox.x + pickBox.w > plotR + 1 || pickBox.x < plotL - 1) {
        var clampedX = clamp(pickBox.x, plotL + 1, Math.max(plotL + 1, plotR - pickBox.w - 1));
        pickBox = { x: clampedX, y: pickBox.y, w: pickBox.w, h: pickBox.h };
        pick = { x: pick.anchor === "end" ? clampedX + pickBox.w : clampedX, y: pick.y, anchor: pick.anchor };
      }
      labelBoxes.push(pickBox);
      return { x: pick.x, y: pick.y, anchor: pick.anchor, box: pickBox };
    }
    // A paper backing behind a measured label so a dashed guide (or a curve)
    // never strikes through the words — e.g. the equilibrium label.
    function labelBacking(pick) {
      var b = pick.box;
      return '<rect x="' + (b.x - 3).toFixed(1) + '" y="' + (b.y - 1).toFixed(1) + '" width="' + (b.w + 6).toFixed(1) +
        '" height="' + (b.h + 2).toFixed(1) + '" rx="3" fill="var(--ed-paper, #fffefa)"/>';
    }
    // Curves: compile ASTs once so fills reuse them.
    var curveAsts = (elem.curves || []).map(function (curve) {
      return curve.__ast || contract.compileExpr(curve.expr, plotParams).ast;
    });
    var fillData = buildPlotFillData(elem, state, params, fillParams, curveAsts, xAxis, yAxis, sx, sy, "var(--ed-paper, #fffefa)", 11, true);
    var curveFrags = [];
    var legend = [];
    var invariantIdx = 0;
    var invariantPalette = ["var(--ed-ink, #232321)", "var(--ed-amber, #995405)", "var(--ed-soft, #696967)"];
    (elem.curves || []).forEach(function (curve, ci) {
      var ast = curveAsts[ci];
      if (!ast) return;
      var segments = clippedCurveSegments(ast, evalParams, xAxis, yAxis, anim ? 64 : 48);
      var pts = [];
      segments.forEach(function (seg) {
        seg.forEach(function (point, idx) {
          pts.push((idx === 0 ? "M " : " L ") + sx(point.x).toFixed(1) + " " + sy(point.y).toFixed(1));
        });
      });
      if (pts.length < 2) return;
      var changeable = !!(inter && astUsesVar(ast, inter.param));
      var color = changeable ? "var(--ed-blue, #1267db)" : invariantPalette[invariantIdx++ % invariantPalette.length];
      curveFrags.push('<path d="' + pts.join("") + '" stroke="' + color + '" stroke-width="' + (changeable ? 3 : 2.4) +
        '" fill="none" stroke-linecap="round"' + (curve.style === "dashed" ? ' stroke-dasharray="6 4"' : "") + "/>");
      if (curve.label) legend.push({ text: curve.label, color: color, dashed: curve.style === "dashed" });
    });
    // Guides: dashed amber reference lines at expression values.
    var guideColor = "var(--ed-amber, #995405)";
    var guideLabelFrags = [];
    var gripFrags = [];
    var vlineRow = 0;
    (elem.vlines || []).forEach(function (item) {
      var ast = item.__ast || contract.compileExpr(item.at, axisParams).ast;
      if (!ast) return;
      var v = contract.evalExprSafe(ast, params);
      if (typeof v !== "number" || !isFinite(v) || v < xAxis.min || v > xAxis.max) return;
      var px = sx(v);
      var wired = !!(item.draggable && inter && astUsesVar(ast, inter.param));
      frag += '<path data-guide="v"' + (item.draggable ? ' data-guide-draggable="true"' : "") +
        ' d="M' + px.toFixed(1) + " " + plotT + "V" + plotB +
        '" stroke="' + (wired ? "var(--ed-blue, #1267db)" : guideColor) + '" stroke-width="1.6" stroke-dasharray="4 3" fill="none"/>';
      if (item.label) {
        var vLabel = String(item.label);
        var vCands = [];
        for (var vr = 0; vr < 3; vr++) {
          var ly = plotT + 16 + ((vlineRow + vr) % 3) * 17;
          vCands.push({ x: px + 4, y: ly, anchor: "start" });
          vCands.push({ x: px - 4, y: ly, anchor: "end" });
        }
        vlineRow++;
        var vPick = placeAxisLabel(vLabel, vCands);
        guideLabelFrags.push(labelBacking(vPick) + '<text data-role="axis" data-guide-label="v" style="fill:' + (wired ? "var(--ed-blue, #1267db)" : guideColor) + '" x="' + vPick.x.toFixed(1) +
          '" y="' + vPick.y.toFixed(1) + '"' + (vPick.anchor === "end" ? ' text-anchor="end"' : "") + ">" + esc(vLabel) + "</text>");
      }
      if (wired) {
        var vg = buildDraggableGuidePill("x", item, v, px, inter, sx, sy, plotL, plotR, plotT, plotB, "var(--ed-blue, #1267db)", "var(--ed-paper, #fffefa)", state);
        gripFrags.push(vg.grip);
        if (!state.handleAttrs) state.handleAttrs = vg.sliderAttrs;
      }
      labelBoxes.push({ x: px - 0.5, y: plotT, w: 1, h: plotB - plotT, line: true });
    });
    (elem.hlines || []).forEach(function (item) {
      var ast = item.__ast || contract.compileExpr(item.at, axisParams).ast;
      if (!ast) return;
      var v = contract.evalExprSafe(ast, params);
      if (typeof v !== "number" || !isFinite(v) || v < yAxis.min || v > yAxis.max) return;
      var py = sy(v);
      var wired = !!(item.draggable && inter && astUsesVar(ast, inter.param));
      frag += '<path data-guide="h"' + (item.draggable ? ' data-guide-draggable="true"' : "") +
        ' d="M' + plotL + " " + py.toFixed(1) + "H" + plotR +
        '" stroke="' + (wired ? "var(--ed-blue, #1267db)" : guideColor) + '" stroke-width="1.6" stroke-dasharray="4 3" fill="none"/>';
      if (item.label) {
        var hLabel = String(item.label);
        var hPick = placeAxisLabel(hLabel, [
          { x: plotR - 4, y: py - 5, anchor: "end" },
          { x: plotL + 4, y: py - 5, anchor: "start" },
          { x: plotR - 4, y: py + 16, anchor: "end" },
          { x: plotL + 4, y: py + 16, anchor: "start" }
        ]);
        guideLabelFrags.push(labelBacking(hPick) + '<text data-role="axis" data-guide-label="h" style="fill:' + (wired ? "var(--ed-blue, #1267db)" : guideColor) + '" x="' + hPick.x.toFixed(1) +
          '" y="' + hPick.y.toFixed(1) + '"' + (hPick.anchor === "end" ? ' text-anchor="end"' : "") + ">" + esc(hLabel) + "</text>");
      }
      if (wired) {
        var hg = buildDraggableGuidePill("y", item, v, py, inter, sx, sy, plotL, plotR, plotT, plotB, "var(--ed-blue, #1267db)", "var(--ed-paper, #fffefa)", state);
        gripFrags.push(hg.grip);
        if (!state.handleAttrs) state.handleAttrs = hg.sliderAttrs;
      }
      labelBoxes.push({ x: plotL, y: py - 0.5, w: plotR - plotL, h: 1, line: true });
    });
    if (fillData.pathFrags.length || curveFrags.length) {
      frag += '<defs><clipPath id="' + cid + '"><rect x="' + (plotL - 1) + '" y="' + (plotT - 1) + '" width="' + (plotR - plotL + 2) +
        '" height="' + (plotB - plotT + 2) + '" rx="4"/></clipPath></defs>' +
        '<g clip-path="url(#' + cid + ')" fill="none" stroke-linecap="round">' +
        fillData.pathFrags.join("") + curveFrags.join("") + "</g>";
    }
    if (fillData.labelFrags.length) frag += fillData.labelFrags.join("");
    // Guide labels sit above the curves on their paper backings.
    if (guideLabelFrags.length) frag += guideLabelFrags.join("");
    // Points: a point whose x expression is exactly the drag parameter becomes
    // the draggable handle; every other point renders as a quiet dot.
    var boundIdx = binding ? binding.index : -1;
    var handlePoint = null;
    (elem.points || []).forEach(function (pt, idx) {
      var ax = contract.compileExpr(pt.x, plotParams).ast;
      var ay = contract.compileExpr(pt.y, plotParams).ast;
      var xv = evalPlotPoint(ax, evalParams);
      var yv = evalPlotPoint(ay, evalParams);
      if (xv === null || yv === null) return;
      var inFrame = xv >= xAxis.min && xv <= xAxis.max && yv >= yAxis.min && yv <= yAxis.max;
      if (idx === boundIdx && inter) {
        handlePoint = { pt: pt, px: sx(xv), py: sy(yv), xv: xv, yv: yv, inFrame: inFrame };
        return;
      }
      if (!inFrame) return;
      frag += '<circle cx="' + sx(xv).toFixed(1) + '" cy="' + sy(yv).toFixed(1) + '" r="4" fill="var(--ed-blue, #1267db)"/>';
      if (pt.label) {
        var pLabel = String(pt.label);
        var pX = sx(xv), pY = sy(yv);
        var pPick = placeAxisLabel(pLabel, [
          { x: pX + 8, y: pY + 3, anchor: "start" },
          { x: pX - 8, y: pY + 3, anchor: "end" },
          { x: pX + 8, y: pY - 11, anchor: "start" },
          { x: pX - 8, y: pY - 11, anchor: "end" },
          { x: pX + 8, y: pY + 17, anchor: "start" },
          { x: pX - 8, y: pY + 17, anchor: "end" }
        ]);
        frag += labelBacking(pPick) + '<text data-role="axis" x="' + pPick.x.toFixed(1) + '" y="' + pPick.y.toFixed(1) + '"' +
          (pPick.anchor === "end" ? ' text-anchor="end"' : "") + ">" + esc(pLabel) + "</text>";
      }
    });
    if (handlePoint) {
      var hp = handlePoint;
      var curVal = params[inter.param];
      if (typeof curVal !== "number" || !isFinite(curVal)) curVal = hp.xv;
      var valueText = rows.map(function (r) { return r.label + " " + r.value; }).join(", ") ||
        (inter.param + " = " + fmtNum(curVal));
      var gridMax = stepGridMax(inter.min, inter.max, inter.step);
      var handleData = 'data-hc-handle="true" data-hc-axis="x" data-hc-interaction="' + esc(inter.id) +
        '" data-hc-param="' + esc(inter.param) +
        '" data-hc-plot-x0="' + sx(inter.min).toFixed(3) + '" data-hc-plot-x1="' + sx(gridMax).toFixed(3) +
        '" data-hc-plot-min="' + inter.min + '" data-hc-plot-max="' + gridMax + '" data-hc-plot-step="' + inter.step + '"';
      state.handleAttrs = handleData + ' role="slider" tabindex="0" aria-label="' + esc(inter.prompt) +
        '" aria-valuemin="' + inter.min + '" aria-valuemax="' + gridMax +
        '" aria-valuenow="' + fmtNum(curVal) + '" aria-valuetext="' + esc(valueText) + '"';
      if (hp.inFrame) {
        frag += '<path d="M' + hp.px.toFixed(1) + " " + hp.py.toFixed(1) + "V" + zeroY.toFixed(1) +
          '" stroke="var(--ed-blue, #1267db)" stroke-width="1.4" stroke-dasharray="3 4" opacity=".55" fill="none"/>';
        frag += '<g class="hc-handle" ' + handleData + ">" +
          '<circle class="hc-handle-hit" cx="' + hp.px.toFixed(1) + '" cy="' + hp.py.toFixed(1) + '" r="18" fill="transparent" pointer-events="all"/>' +
          '<circle cx="' + hp.px.toFixed(1) + '" cy="' + hp.py.toFixed(1) + '" r="10" fill="var(--ed-blue, #1267db)" opacity=".13"/>' +
          '<circle class="hc-knob" cx="' + hp.px.toFixed(1) + '" cy="' + hp.py.toFixed(1) + '" r="6.6" fill="var(--ed-blue, #1267db)" stroke="var(--ed-paper, #fffefa)" stroke-width="2.4"/>' +
          "</g>";
      }
    }
    if (gripFrags.length) frag += gripFrags.join("");
    // Legend under the plot, only when the model supplied curve labels.
    var lx = x0 + 2, ly = y0 + ph + 2;
    legend.forEach(function (item) {
      var w = 16 + state.measure(item.text, 12, false, "legend");
      if (lx + w > x0 + pw - 20 && lx > x0 + 2) { lx = x0 + 2; ly += 16; }
      var edSwatch = item.dashed
        ? '<line x1="' + lx + '" y1="' + (ly - 4) + '" x2="' + (lx + 11) + '" y2="' + (ly - 4) +
          '" stroke="' + item.color + '" stroke-width="2.2" stroke-dasharray="4 2.5" stroke-linecap="round"/>'
        : '<rect x="' + lx + '" y="' + (ly - 5) + '" width="10" height="2" rx="1" fill="' + item.color + '"/>';
      frag += edSwatch +
        '<text data-role="legend" x="' + (lx + 14) + '" y="' + ly + '">' + esc(item.text) + "</text>";
      lx += w + 12;
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += ph + (legend.length ? ly - (y0 + ph) + 10 : 0) + LINE_GAP;
  }

  function declaredParamsFromState(state) {
    // Params for compile inside render: lesson params + bound "x" for plots.
    var params = {};
    Object.keys(state.view.params || {}).forEach(function (k) { params[k] = true; });
    params.x = true;
    return params;
  }

  function placeTable(elem, state) {
    var header = elem.header || [];
    var rows = elem.rows || [];
    if (!header.length || !rows.length) return;
    var colCount = header.length;
    var x0 = VISUAL_PAD;
    var avail = Math.max(120, state.width - VISUAL_PAD * 2);
    var rowH = 24;
    var padX = 8;
    var size = 10.5;
    var weights = [];
    var weightTotal = 0;
    for (var c = 0; c < colCount; c++) {
      var widest = state.measure(header[c], size, true);
      rows.forEach(function (row) {
        widest = Math.max(widest, state.measure(row[c] || "", size, false));
      });
      var weight = Math.min(120, Math.max(36, widest + padX * 2));
      weights.push(weight);
      weightTotal += weight;
    }
    var widths = [];
    var assignedW = 0;
    for (var cw = 0; cw < colCount; cw++) {
      var proportional = Math.floor((weights[cw] / weightTotal) * avail);
      var width = Math.max(36, proportional - (proportional % 4));
      widths.push(width);
      assignedW += width;
    }
    if (assignedW > avail) {
      var even = Math.floor(avail / colCount);
      widths = [];
      for (var ec = 0; ec < colCount; ec++) widths.push(Math.max(28, even));
      assignedW = widths.reduce(function (sum, w) { return sum + w; }, 0);
    }
    if (assignedW < avail && widths.length) widths[widths.length - 1] += avail - assignedW;

    function fitCell(text, width, bold) {
      var value = String(text || "");
      if (state.measure(value, size, bold) <= width - padX * 2) return value;
      var lo = 0, hi = value.length;
      while (lo < hi) {
        var mid = Math.ceil((lo + hi) / 2);
        var candidate = value.slice(0, mid).trim() + "…";
        if (state.measure(candidate, size, bold) <= width - padX * 2) lo = mid;
        else hi = mid - 1;
      }
      return lo > 0 ? value.slice(0, lo).trim() + "…" : "…";
    }

    var titleH = elem.title ? 20 : 0;
    var tableH = rowH * (rows.length + 1);
    var y0 = state.y + titleH;
    var xs = [x0];
    for (var xi = 0; xi < widths.length; xi++) xs.push(xs[xi] + widths[xi]);
    var right = xs[xs.length - 1];
    var bottom = y0 + tableH;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    if (elem.title) {
      frag += '<text x="' + x0 + '" y="' + (state.y + 12) + '" font-family="' + FONT + '" font-size="11" font-weight="600" fill="' + state.ink + '">' + esc(elem.title) + '</text>';
    }
    frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + (right - x0) + '" height="' + tableH + '" rx="8" fill="' + state.inkSoft + '" fill-opacity="0.045" stroke="' + state.inkSoft + '" stroke-opacity="0.26"/>';
    frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + (right - x0) + '" height="' + rowH + '" rx="8" fill="' + state.tones[0] + '" fill-opacity="0.12"/>';
    frag += '<path d="M ' + x0 + ' ' + (y0 + rowH) + ' H ' + right + '" stroke="' + state.inkSoft + '" stroke-opacity="0.34"/>';
    rows.forEach(function (_row, ri) {
      var yy = y0 + rowH * (ri + 1);
      frag += '<path d="M ' + x0 + ' ' + yy + ' H ' + right + '" stroke="' + state.inkSoft + '" stroke-opacity="0.18"/>';
    });
    widths.forEach(function (_w, ci) {
      if (ci > 0) {
        frag += '<path d="M ' + xs[ci] + ' ' + y0 + ' V ' + bottom + '" stroke="' + state.inkSoft + '" stroke-opacity="0.18"/>';
      }
    });
    header.forEach(function (cell, ci) {
      frag += '<text x="' + (xs[ci] + padX) + '" y="' + (y0 + 16) + '" font-family="' + FONT + '" font-size="' + size + '" font-weight="600" fill="' + state.ink + '">' + esc(fitCell(cell, widths[ci], true)) + '</text>';
    });
    rows.forEach(function (row, ri) {
      var baseline = y0 + rowH * (ri + 1) + 16;
      row.forEach(function (cell, ci) {
        frag += '<text x="' + (xs[ci] + padX) + '" y="' + baseline + '" font-family="' + FONT + '" font-size="' + size + '" fill="' + state.inkSoft + '">' + esc(fitCell(cell, widths[ci], false)) + '</text>';
      });
    });
    frag += '</g>';
    state.fragments.push(frag);
    state.y += titleH + tableH + LINE_GAP;
  }

  function placeMatrix(elem, state) {
    var rows = elem.rows || [];
    var cols = elem.cols || [];
    if (!rows.length || !cols.length) return;
    var rowLabelW = 0;
    rows.forEach(function (r) { rowLabelW = Math.max(rowLabelW, state.measure(r, 10, false)); });
    var labelW = Math.min(Math.max(24, rowLabelW + 10), Math.floor(state.width * 0.4));
    var cell = Math.min(30, Math.floor((state.width - labelW - VISUAL_PAD * 2) / Math.max(rows.length, cols.length)));
    cell = Math.max(16, cell);
    var colLabelW = 0;
    cols.forEach(function (c) { colLabelW = Math.max(colLabelW, state.measure(c, 10, false)); });
    // Column labels wider than a cell are set on a slant instead of clipped.
    var slant = colLabelW > cell - 2;
    var header = slant ? Math.ceil(colLabelW * 0.71) + 8 : 14;
    var x0 = VISUAL_PAD + labelW;
    var y0 = state.y + header;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    cols.forEach(function (c, j) {
      var cx = x0 + j * cell + cell / 2;
      if (slant) {
        frag += '<text x="' + cx + '" y="' + (y0 - 4) + '" transform="rotate(-45 ' + cx + " " + (y0 - 4) + ')" font-family="' + FONT + '" font-size="10" fill="' + state.inkSoft + '">' + esc(c) + "</text>";
      } else {
        frag += '<text x="' + cx + '" y="' + (y0 - 3) + '" text-anchor="middle" font-family="' + FONT + '" font-size="10" fill="' + state.inkSoft + '">' + esc(c) + "</text>";
      }
    });
    rows.forEach(function (r, i) {
      frag += '<text x="' + (x0 - 6) + '" y="' + (y0 + i * cell + cell / 2 + 3) + '" text-anchor="end" font-family="' + FONT + '" font-size="10" fill="' + state.inkSoft + '">' + esc(r) + "</text>";
      cols.forEach(function (c, j) {
        frag += '<rect x="' + (x0 + j * cell) + '" y="' + (y0 + i * cell) + '" width="' + (cell - 2) + '" height="' + (cell - 2) + '" rx="3" fill="none" stroke="' + state.inkSoft + '" stroke-opacity="0.3"/>';
      });
    });
    (elem.marks || []).forEach(function (mark) {
      if (mark.r >= rows.length || mark.c >= cols.length) return;
      var mx = x0 + mark.c * cell + (cell - 2) / 2;
      var my = y0 + mark.r * cell + (cell - 2) / 2;
      if (mark.kind === "on") {
        frag += '<rect x="' + (mx - (cell - 8) / 2) + '" y="' + (my - (cell - 8) / 2) + '" width="' + (cell - 8) + '" height="' + (cell - 8) + '" rx="3" fill="' + state.tones[2] + '" fill-opacity="0.55"/>';
      } else if (mark.kind === "off") {
        var r = (cell - 10) / 2;
        frag += '<path d="M ' + (mx - r) + " " + (my - r) + " L " + (mx + r) + " " + (my + r) + ' M ' + (mx + r) + " " + (my - r) + " L " + (mx - r) + " " + (my + r) + '" stroke="' + state.tones[3] + '" stroke-width="1.6"/>';
      } else {
        frag += '<path d="M ' + (mx - r0(mark)) + " " + (my + r0(mark)) + " Q " + mx + " " + (my - r0(mark) * 1.4) + " " + (mx + r0(mark)) + " " + (my + r0(mark)) + '" stroke="' + state.tones[0] + '" stroke-width="1.6" fill="none"/>';
      }
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += header + rows.length * cell + 8 + LINE_GAP;

    function r0(mark) {
      return (Math.min(30, cell) - 10) / 2;
    }
  }

  function placeSequence(elem, state) {
    var items = elem.items || [];
    if (!items.length) return;
    var chipH = 26;
    var size = 11.5;
    var x = VISUAL_PAD + 2;
    var y = state.y + 4;
    var frag = '<g class="' + highlightClass(state, elem) + '">';
    var emphasis = elem.emphasis || [];
    // dim marks a bounded discarded range; a hot (emphasized) chip keeps its
    // emphasis — the midpoint stays accented even after it is discarded.
    var dimmed = elem.dim || [];
    var hasSub = items.some(function (it) { return it.sub; });
    items.forEach(function (item, i) {
      var w = state.measure(item.label, size, true) + 14;
      // The chip hugs its label; a longer sub-label widens only its slot so
      // neighbouring sub-labels never collide.
      var slot = Math.min(Math.max(w, item.sub ? state.measure(item.sub, 9.5, false) + 6 : 0), state.width - 4);
      if (x + slot > state.width - 4 && x > VISUAL_PAD + 2) {
        x = VISUAL_PAD + 2;
        y += chipH + (hasSub ? 22 : 6);
      }
      var cx = x + slot / 2;
      var hot = emphasis.indexOf(i) >= 0;
      var dim = !hot && dimmed.indexOf(i) >= 0;
      var fill = hot ? state.tones[0] : state.inkSoft;
      frag += '<g class="hc-seq-chip' + (hot ? " is-hot" : "") + (dim ? " is-dim" : "") + '">';
      frag += '<rect x="' + (cx - w / 2) + '" y="' + y + '" width="' + w + '" height="' + chipH + '" rx="13" fill="' + fill + '" fill-opacity="' + (hot ? "0.22" : dim ? "0.05" : "0.1") + '" stroke="' + fill + '" stroke-width="' + (hot ? "1.6" : "1") + '"' + (dim ? ' stroke-opacity="0.45" stroke-dasharray="3 3"' : "") + '/>';
      frag += '<text x="' + cx + '" y="' + (y + chipH / 2 + 4) + '" text-anchor="middle" font-family="' + FONT + '" font-size="' + size + '" fill="' + (dim ? state.inkSoft : state.ink) + '"' + (dim ? ' opacity="0.75"' : "") + '>' + esc(item.label) + "</text>";
      if (item.sub) {
        frag += '<text x="' + cx + '" y="' + (y + chipH + 11) + '" text-anchor="middle" font-family="' + FONT + '" font-size="9.5" fill="' + state.inkSoft + '">' + esc(item.sub) + "</text>";
      }
      frag += "</g>";
      x += slot + 6;
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y = y + chipH + (hasSub ? 22 : 8) + LINE_GAP;
  }

  // All visible path elements of a beat share ONE coordinate scene: a
  // molecule, its neighbour and the bond between them are authored in the
  // same model space, so they are scaled once and placed together instead of
  // each becoming its own centred row. A single-path beat behaves as before.
  function placePathScene(elems, state) {
    var items = [];
    elems.forEach(function (elem) {
      var rotate = 0;
      if (elem.rotate) {
        var ast = elem.__rotateAst || contract.compileExpr(elem.rotate, declaredParamsFromState(state)).ast;
        rotate = contract.evalExprSafe(ast, state.view.params) || 0;
      }
      var bbox = pathBBox(elem.d);
      var cx = bbox.x + bbox.w / 2;
      var cy = bbox.y + bbox.h / 2;
      // A rotating path keeps its own bbox centre as pivot; its ROTATED
      // extent joins the scene bbox so the scene does not jump while dragging.
      var extent = rotate ? rotatedBBox(bbox, rotate, cx, cy) : bbox;
      items.push({ elem: elem, rotate: rotate, bbox: bbox, cx: cx, cy: cy, extent: extent });
    });
    if (!items.length) return;
    var sx0 = Infinity, sy0 = Infinity, sx1 = -Infinity, sy1 = -Infinity;
    items.forEach(function (it) {
      sx0 = Math.min(sx0, it.extent.x);
      sy0 = Math.min(sy0, it.extent.y);
      sx1 = Math.max(sx1, it.extent.x + it.extent.w);
      sy1 = Math.max(sy1, it.extent.y + it.extent.h);
    });
    if (!isFinite(sx0)) return;
    var sceneW = Math.max(sx1 - sx0, 0), sceneH = Math.max(sy1 - sy0, 0);
    // Model coordinates are arbitrary: shrink the scene to the board width
    // (never enlarge) so it never lands on earlier elements.
    var scale = sceneW > state.width - 8 ? (state.width - 8) / sceneW : 1;
    var drawnW = sceneW * scale, drawnH = sceneH * scale;
    var left = (state.width - drawnW) / 2;
    var place = "translate(" + (left - sx0 * scale).toFixed(1) + " " + (state.y - sy0 * scale).toFixed(1) + ")" +
      (scale !== 1 ? " scale(" + scale.toFixed(4) + ")" : "");
    var frag = '<g transform="' + place + '">';
    var labels = [];
    items.forEach(function (it) {
      var elem = it.elem;
      var spin = it.rotate ? ' transform="rotate(' + it.rotate.toFixed(1) + " " + it.cx.toFixed(1) + " " + it.cy.toFixed(1) + ')"' : "";
      var stroke = state.tones[typeof elem.stroke === "number" ? clamp(elem.stroke, 0, 3) : 1];
      var sw = typeof elem.width === "number" ? elem.width : 2;
      frag += '<g class="' + highlightClass(state, elem) + '"><g' + spin + ">";
      frag += '<path d="' + esc(elem.d) + '" stroke="' + stroke + '" stroke-width="' + sw +
        '" fill="' + (elem.fill === "solid" ? stroke : "none") + '" fill-opacity="0.14" stroke-linecap="round" stroke-linejoin="round"' +
        (elem.style === "dashed" ? ' stroke-dasharray="6 4"' : "") +
        ' vector-effect="non-scaling-stroke"/>';
      frag += "</g></g>";
      if (elem.label) {
        // Each label sits under its own path's centre in board coordinates
        // (not scaled with the scene), so every molecule keeps its name.
        var lx = left + (it.cx - sx0) * scale;
        var ly = state.y + (it.extent.y + it.extent.h - sy0) * scale + 16;
        labels.push('<text x="' + lx.toFixed(1) + '" y="' + ly.toFixed(1) + '" text-anchor="middle" font-family="' + FONT + '" font-size="11" fill="' + state.inkSoft + '">' + esc(elem.label) + "</text>");
      }
    });
    frag += "</g>";
    if (labels.length) frag += labels.join("");
    state.fragments.push(frag);
    state.y += Math.max(drawnH, 20) + (labels.length ? 22 : 6) + LINE_GAP;
  }

  function rotatedBBox(b, deg, cx, cy) {
    var rad = deg * Math.PI / 180, cos = Math.cos(rad), sin = Math.sin(rad);
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    [b.x, b.x + b.w].forEach(function (x) {
      [b.y, b.y + b.h].forEach(function (y) {
        var dx = x - cx, dy = y - cy;
        var rx = cx + dx * cos - dy * sin;
        var ry = cy + dx * sin + dy * cos;
        minX = Math.min(minX, rx); maxX = Math.max(maxX, rx);
        minY = Math.min(minY, ry); maxY = Math.max(maxY, ry);
      });
    });
    return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
  }

  function pathBBox(d) {
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    String(d).replace(/([MLHVQCZ])\s*((?:-?\d+(?:\.\d+)?[,\s]+?)*-?\d+(?:\.\d+)?)?/g, function (m, cmd, argsRaw) {
      if (!argsRaw) return m;
      var args = argsRaw.trim().split(/[,\s]+/).map(parseFloat);
      for (var i = 0; i < args.length; i += 2) {
        var x = args[i], y = args[i + 1];
        if (y === undefined && (cmd === "H" || cmd === "V")) {
          if (cmd === "H") { minX = Math.min(minX, x); maxX = Math.max(maxX, x); }
          else { minY = Math.min(minY, x); maxY = Math.max(maxY, x); }
          continue;
        }
        if (!isFinite(x) || !isFinite(y)) continue;
        minX = Math.min(minX, x); maxX = Math.max(maxX, x);
        minY = Math.min(minY, y); maxY = Math.max(maxY, y);
      }
      return m;
    });
    if (!isFinite(minX)) return { x: 0, y: 0, w: 0, h: 0 };
    return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
  }

  function placeNote(elem, state) {
    // Notes render as margin text beside the beat (target is decorative).
    var size = 11.5;
    // Notes are set italic (and the badge's first line is bold), which runs
    // wider than the upright board measure; allow for it when wrapping so a
    // note never clips its last word at the viewBox edge.
    var italicMeasure = function (text, sz, mono) {
      return Math.ceil(state.measure(text, sz, mono) * 1.07);
    };
    var lines = wrapText(elem.text, state.width - 26, size, italicMeasure);
    var badge = elem.style === "badge";
    var frag = '<g class="' + highlightClass(state, elem) + ' hc-note">';
    lines.forEach(function (line, i) {
      var ty = state.y + size + i * (size + 3);
      if (i === 0 && !badge) {
        frag += '<path d="M ' + VISUAL_PAD + " " + (ty - size + 3) + " L " + VISUAL_PAD + " " + (ty + 2) + '" stroke="' + state.tones[2] + '" stroke-width="2.4"/>';
      }
      frag += '<text x="' + (VISUAL_PAD + 8) + '" y="' + ty + '" font-family="' + FONT + '" font-size="' + size + '" font-style="italic" fill="' + state.inkSoft + '"' +
        (badge && i === 0 ? ' font-weight="600"' : "") + ">" + esc(line) + "</text>";
    });
    frag += "</g>";
    state.fragments.push(frag);
    state.y += lines.length * (size + 3) + 6 + LINE_GAP;
  }

  /* ---- New Living Notebook element renderers ---- */

  function renderRegionOverlay(elem, x0, y0, w, h, state, opts) {
    opts = opts || {};
    var rail = opts.quickRail || null;
    var params = state.view.params || {};
    var exprParams = declaredParamsFromState(state);
    var paperBg = state.editorial ? "var(--ed-paper, #fffefa)" : "var(--hc-lesson-paper, #101621)";
    var frag = "";
    var visibleRegions = [];
    var regionsById = {};
    (elem.regions || []).forEach(function (reg) {
      if (reg.when) {
        var ok = evalExprString(reg.when, params, exprParams);
        if (!ok) return;
      }
      visibleRegions.push(reg);
      regionsById[reg.id] = {
        reg: reg,
        px: x0 + reg.x * w,
        py: y0 + reg.y * h
      };
    });

    var placedBoxes = [];
    if (!rail) {
      visibleRegions.forEach(function (reg) {
        var info = regionsById[reg.id];
        placedBoxes.push({ x: info.px - 12, y: info.py - 12, w: 24, h: 24 });
      });
    }

    (elem.flows || []).forEach(function (flow, fi) {
      if (flow.when) {
        var fok = evalExprString(flow.when, params, exprParams);
        if (!fok) return;
      }
      var fromObj = regionsById[flow.from];
      var toObj = regionsById[flow.to];
      if (!fromObj || !toObj) return;
      var dx = toObj.px - fromObj.px;
      var dy = toObj.py - fromObj.py;
      var dist = Math.hypot(dx, dy) || 1;
      var rawSpeed = flow.speed !== undefined ? evalExprString(flow.speed, params, exprParams) : 1;
      var spd = (typeof rawSpeed === "number" && isFinite(rawSpeed) && rawSpeed > 0) ? rawSpeed : 1;
      var dur = clamp(2.4 / spd, 0.45, 6.0);
      var fToneIdx = typeof flow.tone === "number" ? clamp(flow.tone, 0, 3) : 0;
      var fColor = state.tones[fToneIdx];

      // Quick rail: collinear vertical/horizontal passages render crisp centered
      // internal chevrons instead of curved dashed arcs bulging outside walls.
      if (rail && (Math.abs(dx) < 12 || Math.abs(dy) < 12)) {
        var uxC = dx / dist, uyC = dy / dist;
        var nxC = -uyC, nyC = uxC;
        var startPad = Math.min(14, dist * 0.16);
        var endPad = Math.min(14, dist * 0.16);
        var sxC = fromObj.px + uxC * startPad;
        var syC = fromObj.py + uyC * startPad;
        var exC = toObj.px - uxC * endPad;
        var eyC = toObj.py - uyC * endPad;
        var chLen = Math.max(0, Math.hypot(exC - sxC, eyC - syC));
        var nChev = chLen >= 26 ? 2 : 1;
        frag += '<g class="hc-ill-flow-group" data-flow-from="' + esc(flow.from) + '" data-flow-to="' + esc(flow.to) +
          '" data-flow-style="chevron" data-tone="' + fToneIdx + '">';
        frag += '<path class="hc-ill-flow" d="M ' + sxC.toFixed(1) + " " + syC.toFixed(1) +
          " L " + exC.toFixed(1) + " " + eyC.toFixed(1) +
          '" fill="none" stroke="#3d1407" stroke-opacity="0.28" stroke-width="1.2" stroke-dasharray="3 4" style="animation-duration:' + dur.toFixed(2) + 's"/>';
        for (var ci = 0; ci < nChev; ci++) {
          var frac = nChev === 1 ? 0.5 : (ci === 0 ? 0.32 : 0.7);
          var mxC = sxC + (exC - sxC) * frac;
          var myC = syC + (eyC - syC) * frac;
          var cSz = 3.8;
          var p1x = mxC - uxC * cSz + nxC * cSz;
          var p1y = myC - uyC * cSz + nyC * cSz;
          var tipX = mxC + uxC * (cSz * 0.8);
          var tipY = myC + uyC * (cSz * 0.8);
          var p2x = mxC - uxC * cSz - nxC * cSz;
          var p2y = myC - uyC * cSz - nyC * cSz;
          var cd = "M " + p1x.toFixed(1) + " " + p1y.toFixed(1) + " L " + tipX.toFixed(1) + " " + tipY.toFixed(1) + " L " + p2x.toFixed(1) + " " + p2y.toFixed(1);
          frag += '<path d="' + cd + '" fill="none" stroke="#3d1407" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" stroke-opacity="0.72"/>';
          frag += '<path d="' + cd + '" fill="none" stroke="#fff4d6" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/>';
        }
        frag += "</g>";
        return;
      }

      var nx = -dy / dist;
      var ny = dx / dist;
      var bend = Math.min(28, dist * 0.22) * (fi % 2 === 0 ? 1 : -1);
      var cpx = (fromObj.px + toObj.px) / 2 + nx * bend;
      var cpy = (fromObj.py + toObj.py) / 2 + ny * bend;
      var ux = (toObj.px - cpx);
      var uy = (toObj.py - cpy);
      var ulen = Math.hypot(ux, uy) || 1;
      ux /= ulen; uy /= ulen;
      var ex = toObj.px - ux * 13;
      var ey = toObj.py - uy * 13;
      var sx1 = fromObj.px + ((cpx - fromObj.px) / (Math.hypot(cpx - fromObj.px, cpy - fromObj.py) || 1)) * 11;
      var sy1 = fromObj.py + ((cpy - fromObj.py) / (Math.hypot(cpx - fromObj.px, cpy - fromObj.py) || 1)) * 11;
      var arrowAngle = Math.atan2(uy, ux);
      var ah = 7;
      var ax1 = ex - ah * Math.cos(arrowAngle - 0.5);
      var ay1 = ey - ah * Math.sin(arrowAngle - 0.5);
      var ax2 = ex - ah * Math.cos(arrowAngle + 0.5);
      var ay2 = ey - ah * Math.sin(arrowAngle + 0.5);
      frag += '<g class="hc-ill-flow-group" data-flow-from="' + esc(flow.from) + '" data-flow-to="' + esc(flow.to) + '" data-tone="' + fToneIdx + '">';
      frag += '<path class="hc-ill-flow" d="M ' + sx1.toFixed(1) + " " + sy1.toFixed(1) + " Q " + cpx.toFixed(1) + " " + cpy.toFixed(1) +
        " " + ex.toFixed(1) + " " + ey.toFixed(1) + '" fill="none" stroke="' + fColor +
        '" stroke-width="2.2" stroke-linecap="round" stroke-dasharray="6 5" style="animation-duration:' + dur.toFixed(2) + 's"/>';
      frag += '<polygon points="' + ex.toFixed(1) + "," + ey.toFixed(1) + " " + ax1.toFixed(1) + "," + ay1.toFixed(1) + " " +
        ax2.toFixed(1) + "," + ay2.toFixed(1) + '" fill="' + fColor + '"/>';
      if (flow.label) {
        var mx = 0.25 * sx1 + 0.5 * cpx + 0.25 * ex;
        var my = 0.25 * sy1 + 0.5 * cpy + 0.25 * ey;
        var flw = state.measure(flow.label, 10, false) + 10;
        var fbx = clamp(mx - flw / 2, x0 + 6, x0 + w - flw - 6);
        var fby = clamp(my - 8, y0 + 6, y0 + h - 22);
        placedBoxes.push({ x: fbx, y: fby, w: flw, h: 16 });
        frag += '<rect x="' + fbx.toFixed(1) + '" y="' + fby.toFixed(1) + '" width="' + flw.toFixed(1) +
          '" height="16" rx="8" fill="' + paperBg + '" fill-opacity="0.92" stroke="' + fColor + '" stroke-opacity="0.45" stroke-width="0.9"/>';
        frag += '<text x="' + (fbx + flw / 2).toFixed(1) + '" y="' + (fby + 11.5).toFixed(1) +
          '" text-anchor="middle" font-family="' + FONT + '" font-size="9.5" font-weight="600" fill="' + fColor + '">' + esc(flow.label) + "</text>";
      }
      frag += "</g>";
    });

    // Quick rail: Iris-style non-occluding outer-margin callout cards sorted top-to-bottom.
    if (rail && visibleRegions.length) {
      var focusId = visibleRegions[0].id;
      var sorted = visibleRegions.slice().sort(function (a, b) {
        return regionsById[a.id].py - regionsById[b.id].py;
      });
      var showDetail = rail.w >= 140;
      var cardH = showDetail ? 44 : 24;
      var minY = rail.top + cardH / 2 + 2;
      var maxY = rail.top + rail.h - cardH / 2 - 2;
      var minSep = Math.min(cardH + 8, sorted.length > 1 ? (maxY - minY) / (sorted.length - 1) : 0);
      var slotYs = sorted.map(function (reg) {
        return clamp(regionsById[reg.id].py, minY, maxY);
      });
      for (var si = 1; si < slotYs.length; si++) {
        if (slotYs[si] < slotYs[si - 1] + minSep) slotYs[si] = slotYs[si - 1] + minSep;
      }
      if (slotYs[slotYs.length - 1] > maxY) {
        slotYs[slotYs.length - 1] = maxY;
        for (var sj = slotYs.length - 2; sj >= 0; sj--) {
          if (slotYs[sj] > slotYs[sj + 1] - minSep) slotYs[sj] = slotYs[sj + 1] - minSep;
        }
      }
      var clipLabel = function (txt, sz, maxW) {
        var s = String(txt || "");
        if (state.measure(s, sz, false) <= maxW) return s;
        var out = s;
        while (out.length > 2 && state.measure(out + "…", sz, false) > maxW) out = out.slice(0, -1).trimEnd();
        return out + "…";
      };
      sorted.forEach(function (reg, idx) {
        var info = regionsById[reg.id];
        var px = info.px, py = info.py;
        var slotY = clamp(slotYs[idx], minY, maxY);
        var isFocus = reg.id === focusId;
        var rToneIdx = typeof reg.tone === "number" ? clamp(reg.tone, 0, 3) : (idx % 4);
        var rColor = state.tones[rToneIdx];
        var elbowX = x0 + w + 2;
        var leadPath = Math.abs(slotY - py) <= 1.5
          ? "M " + (px + 4.5).toFixed(1) + " " + py.toFixed(1) + " L " + (rail.x - 1).toFixed(1) + " " + slotY.toFixed(1)
          : "M " + (px + 4.5).toFixed(1) + " " + py.toFixed(1) + " L " + elbowX.toFixed(1) + " " + py.toFixed(1) +
            " L " + elbowX.toFixed(1) + " " + slotY.toFixed(1) + " L " + (rail.x - 1).toFixed(1) + " " + slotY.toFixed(1);
        var cardY = slotY - cardH / 2;
        var badgeR = 7.2;
        var badgeX = rail.x + 12;
        var badgeY = slotY;
        var textX = rail.x + 24;
        var textMaxW = Math.max(40, rail.w - 30);
        var lblTxt = clipLabel(reg.label, 9.8, textMaxW);
        var detLines = [];
        if (showDetail && reg.detail) {
          var wrapped = wrapText(reg.detail, textMaxW, 8.2, state.measure);
          detLines = wrapped.slice(0, 2);
          if (wrapped.length > 2) detLines[1] = clipLabel(detLines[1], 8.2, textMaxW);
        }
        frag += '<g class="hc-ill-pin" data-region-id="' + esc(reg.id) + '" data-ill-id="' + esc(elem.id || "") +
          '" data-region-label="' + esc(reg.label) + '" data-region-detail="' + esc(reg.detail || "") +
          '" data-tone="' + rToneIdx + '" data-rail-rank="' + (idx + 1) + '"' + (isFocus ? ' data-rail-focus="true"' : "") +
          ' role="button" tabindex="0" aria-pressed="false" aria-label="' + esc(reg.label) + '">';
        frag += '<path d="' + leadPath + '" fill="none" stroke="' + paperBg + '" stroke-opacity="0.72" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>';
        frag += '<path d="' + leadPath + '" fill="none" stroke="' + (isFocus ? rColor : state.inkSoft) +
          '" stroke-width="' + (isFocus ? "1.45" : "1.1") + '" stroke-linecap="round" stroke-linejoin="round"/>';
        frag += '<circle class="hc-ill-anchor" cx="' + px.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="3.2" fill="' +
          (isFocus ? rColor : paperBg) + '" stroke="' + (isFocus ? paperBg : state.ink) + '" stroke-width="1.3"/>';
        frag += '<rect x="' + rail.x.toFixed(1) + '" y="' + cardY.toFixed(1) + '" width="' + rail.w.toFixed(1) + '" height="' + cardH +
          '" rx="7" fill="' + (isFocus ? rColor : paperBg) + '" fill-opacity="' + (isFocus ? "0.13" : "0.95") +
          '" stroke="' + (isFocus ? rColor : state.inkSoft) + '" stroke-opacity="' + (isFocus ? "0.92" : "0.32") +
          '" stroke-width="' + (isFocus ? "1.35" : "0.95") + '"/>';
        frag += '<circle cx="' + badgeX.toFixed(1) + '" cy="' + badgeY.toFixed(1) + '" r="' + badgeR +
          '" fill="' + (isFocus ? rColor : paperBg) + '" stroke="' + (isFocus ? rColor : state.ink) + '" stroke-width="1.2"/>';
        frag += '<text x="' + badgeX.toFixed(1) + '" y="' + (badgeY + 3.2).toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
          '" font-size="8.8" font-weight="700" fill="' + (isFocus ? paperBg : state.ink) + '">' + (idx + 1) + "</text>";
        if (detLines.length) {
          var topY = detLines.length === 1 ? (slotY - 2.5) : (slotY - 7.0);
          frag += '<text x="' + textX.toFixed(1) + '" y="' + topY.toFixed(1) + '" font-family="' + FONT +
            '" font-size="9.8" font-weight="' + (isFocus ? "700" : "600") + '" fill="' + state.ink + '">' + esc(lblTxt) + "</text>";
          detLines.forEach(function (dl, di) {
            frag += '<text x="' + textX.toFixed(1) + '" y="' + (topY + 11.2 + di * 9.8).toFixed(1) + '" font-family="' + FONT +
              '" font-size="8.1" fill="' + state.inkSoft + '">' + esc(dl) + "</text>";
          });
        } else {
          frag += '<text x="' + textX.toFixed(1) + '" y="' + (slotY + 3.4).toFixed(1) + '" font-family="' + FONT +
            '" font-size="9.8" font-weight="' + (isFocus ? "700" : "600") + '" fill="' + state.ink + '">' + esc(lblTxt) + "</text>";
        }
        frag += "</g>";
      });
      return frag;
    }

    function overlapsAny(box) {
      return placedBoxes.some(function (b) {
        return box.x < b.x + b.w + 3 && box.x + box.w + 3 > b.x &&
          box.y < b.y + b.h + 3 && box.y + box.h + 3 > b.y;
      });
    }

    visibleRegions.forEach(function (reg, idx) {
      var info = regionsById[reg.id];
      var px = info.px, py = info.py;
      var rToneIdx = typeof reg.tone === "number" ? clamp(reg.tone, 0, 3) : (idx % 4);
      var rColor = state.tones[rToneIdx];
      var lw = state.measure(reg.label, 10.5, false) + 12;
      var lh = 19;
      var cands;
      var rightC = { x: clamp(px + 14, x0 + 6, x0 + w - lw - 6), y: clamp(py - lh / 2, y0 + 6, y0 + h - lh - 6) };
      var leftC = { x: clamp(px - 14 - lw, x0 + 6, x0 + w - lw - 6), y: clamp(py - lh / 2, y0 + 6, y0 + h - lh - 6) };
      var upC = { x: clamp(px - lw / 2, x0 + 6, x0 + w - lw - 6), y: clamp(py - 14 - lh, y0 + 6, y0 + h - lh - 6) };
      var downC = { x: clamp(px - lw / 2, x0 + 6, x0 + w - lw - 6), y: clamp(py + 14, y0 + 6, y0 + h - lh - 6) };
      if (reg.x > 0.62) cands = [leftC, upC, downC, rightC];
      else if (reg.x < 0.38) cands = [rightC, upC, downC, leftC];
      else cands = idx % 2 === 0 ? [rightC, leftC, downC, upC] : [leftC, rightC, upC, downC];
      var chosen = cands[0];
      for (var ci = 0; ci < cands.length; ci++) {
        var box = { x: cands[ci].x, y: cands[ci].y, w: lw, h: lh };
        if (!overlapsAny(box)) { chosen = box; break; }
      }
      var lx = chosen.x, ly = chosen.y;
      placedBoxes.push({ x: lx, y: ly, w: lw, h: lh });
      frag += '<g class="hc-ill-pin" data-region-id="' + esc(reg.id) + '" data-ill-id="' + esc(elem.id || "") +
        '" data-region-label="' + esc(reg.label) + '" data-region-detail="' + esc(reg.detail || "") +
        '" data-tone="' + rToneIdx + '" role="button" tabindex="0" aria-pressed="false" aria-label="' + esc(reg.label) + '">';
      frag += '<circle cx="' + px.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="13" fill="' + rColor + '" fill-opacity="0.20"/>';
      frag += '<circle cx="' + px.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="9.5" fill="' + rColor + '" stroke="' + paperBg + '" stroke-width="2"/>';
      frag += '<text x="' + px.toFixed(1) + '" y="' + (py + 3.5).toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
        '" font-size="10" font-weight="700" fill="' + paperBg + '">' + (idx + 1) + "</text>";
      frag += '<rect x="' + lx.toFixed(1) + '" y="' + ly.toFixed(1) + '" width="' + lw.toFixed(1) + '" height="' + lh +
        '" rx="9.5" fill="' + paperBg + '" fill-opacity="0.93" stroke="' + rColor + '" stroke-opacity="0.55" stroke-width="1"/>';
      frag += '<text x="' + (lx + lw / 2).toFixed(1) + '" y="' + (ly + 13).toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
        '" font-size="10.5" font-weight="600" fill="' + state.ink + '">' + esc(reg.label) + "</text>";
      frag += "</g>";
    });

    return frag;
  }

  function resolveArtPaint(val, state, fallback) {
    if (val === undefined || val === null) return fallback;
    if (val === "none") return "none";
    if (typeof val === "number" && isFinite(val)) return state.tones[clamp(Math.round(val), 0, 3)];
    if (typeof val === "string" && /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(val)) return val;
    return fallback;
  }

  function artNumOrExpr(val, params, exprParams, fallback) {
    if (typeof val === "number" && isFinite(val)) return val;
    if (typeof val === "string") {
      var res = evalExprString(val, params, exprParams);
      if (typeof res === "number" && isFinite(res)) return res;
    }
    return fallback;
  }

  function artworkShapeCenter(sh) {
    if (sh.kind === "circle" || sh.kind === "ellipse") return { x: sh.cx || 0, y: sh.cy || 0 };
    if (sh.kind === "rect") return { x: (sh.x || 0) + (sh.w || 0) / 2, y: (sh.y || 0) + (sh.h || 0) / 2 };
    if (sh.kind === "line") return { x: ((sh.x1 || 0) + (sh.x2 || 0)) / 2, y: ((sh.y1 || 0) + (sh.y2 || 0)) / 2 };
    if ((sh.kind === "polygon" || sh.kind === "polyline") && Array.isArray(sh.points) && sh.points.length) {
      var sx = 0, sy = 0;
      sh.points.forEach(function (pt) { sx += pt[0] || 0; sy += pt[1] || 0; });
      return { x: sx / sh.points.length, y: sy / sh.points.length };
    }
    if (sh.kind === "path" && sh.d) {
      var b = pathBBox(sh.d);
      return { x: b.x + b.w / 2, y: b.y + b.h / 2 };
    }
    return { x: sh.x || 0, y: sh.y || 0 };
  }

  function placeArtwork(elem, state) {
    var artW = typeof elem.width === "number" && isFinite(elem.width) ? elem.width : 400;
    var artH = typeof elem.height === "number" && isFinite(elem.height) ? elem.height : 280;
    var w = Math.max(180, state.width - 16);
    var useQuickRail = !!(state.quick && Array.isArray(elem.regions) && elem.regions.length > 0);
    var railGap = useQuickRail ? 8 : 0;
    var railW = useQuickRail ? clamp(Math.round(w * 0.38), 114, 168) : 0;
    var artDrawW = useQuickRail ? Math.max(144, w - railW - railGap) : w;
    var scale = artDrawW / artW;
    var h = Math.round(artH * scale);
    var x0 = Math.round((state.width - w) / 2);
    var y0 = state.y + 4;
    var overlayOpts = useQuickRail ? { quickRail: { x: x0 + artDrawW + railGap, w: railW, top: y0, h: h } } : null;
    var cid = clipId(state.beat, elem, "art");
    var gid = cid + "-bg";
    var bg = elem.bg || "none";
    var params = state.view.params || {};
    var exprParams = declaredParamsFromState(state);
    var artId = elem.id || "";
    var frag = '<g class="' + highlightClass(state, elem) + ' hc-ill hc-artwork" data-ill-id="' + esc(artId) +
      '" data-artwork-id="' + esc(artId) + '">';
    var defs = '<clipPath id="' + cid + '"><rect x="' + x0 + '" y="' + y0 + '" width="' + artDrawW + '" height="' + h + '" rx="12"/></clipPath>';
    var bgFill = "none";
    var presets = {
      sky: ["#9ed2f2", "#eaf4fb", "#f8e8d4"],
      slate: ["#1b2433", "#243045", "#161d29"],
      paper: ["#fffefa", "#f6f2e8", "#efe9da"],
      ocean: ["#0f4c75", "#1b7a9e", "#0b3554"],
      earth: ["#5a4636", "#3d2f24", "#241b15"]
    };
    if (presets[bg]) {
      var stops = presets[bg];
      defs += '<linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">' +
        '<stop offset="0%" stop-color="' + stops[0] + '"/>' +
        '<stop offset="65%" stop-color="' + stops[1] + '"/>' +
        '<stop offset="100%" stop-color="' + stops[2] + '"/>' +
        "</linearGradient>";
      bgFill = "url(#" + gid + ")";
    } else if (/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(bg)) {
      bgFill = bg;
    }
    frag += "<defs>" + defs + "</defs>";
    frag += '<g clip-path="url(#' + cid + ')">';
    if (bgFill !== "none") {
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + artDrawW + '" height="' + h + '" fill="' + bgFill + '"/>';
    }
    frag += '<g transform="translate(' + x0 + " " + y0 + ") scale(" + scale.toFixed(4) + ')">';
    (elem.shapes || []).forEach(function (sh) {
      if (!sh || !sh.kind) return;
      if (sh.when) {
        var ok = evalExprString(sh.when, params, exprParams);
        if (!ok) return;
      }
      var defaultFill = (sh.kind === "line" || sh.kind === "polyline") ? "none" : (sh.kind === "text" ? state.ink : state.tones[0]);
      var defaultStroke = (sh.kind === "line" || sh.kind === "polyline") ? state.ink : "none";
      var fill = resolveArtPaint(sh.fill, state, defaultFill);
      var stroke = resolveArtPaint(sh.stroke, state, defaultStroke);
      var sw = typeof sh.stroke_width === "number" && isFinite(sh.stroke_width) ? sh.stroke_width : (stroke !== "none" ? 1.5 : 0);
      var dashAttr = sh.dash === "dashed" ? ' stroke-dasharray="6 4"' : sh.dash === "dotted" ? ' stroke-dasharray="2 3"' : "";
      var op = sh.opacity !== undefined ? clamp(artNumOrExpr(sh.opacity, params, exprParams, 1), 0, 1) : 1;
      var opAttr = op < 0.999 ? ' opacity="' + op.toFixed(3) + '"' : "";
      var dx = sh.dx !== undefined ? artNumOrExpr(sh.dx, params, exprParams, 0) : 0;
      var dy = sh.dy !== undefined ? artNumOrExpr(sh.dy, params, exprParams, 0) : 0;
      var rot = sh.rotate !== undefined ? artNumOrExpr(sh.rotate, params, exprParams, 0) : 0;
      var sc = sh.scale !== undefined ? artNumOrExpr(sh.scale, params, exprParams, 1) : 1;
      if (sc <= 0 || !isFinite(sc)) sc = 1;
      var tfParts = [];
      if (dx || dy) tfParts.push("translate(" + dx.toFixed(2) + " " + dy.toFixed(2) + ")");
      if (rot || Math.abs(sc - 1) > 1e-4) {
        var c = artworkShapeCenter(sh);
        tfParts.push("translate(" + c.x.toFixed(2) + " " + c.y.toFixed(2) + ")");
        if (rot) tfParts.push("rotate(" + rot.toFixed(2) + ")");
        if (Math.abs(sc - 1) > 1e-4) tfParts.push("scale(" + sc.toFixed(4) + ")");
        tfParts.push("translate(" + (-c.x).toFixed(2) + " " + (-c.y).toFixed(2) + ")");
      }
      var tfAttr = tfParts.length ? ' transform="' + tfParts.join(" ") + '"' : "";
      var regAttr = sh.region ? ' data-art-region="' + esc(sh.region) + '"' : "";
      var idAttr = sh.id ? ' data-shape-id="' + esc(sh.id) + '"' : "";
      var paint = ' fill="' + fill + '" stroke="' + stroke + '"' + (sw ? ' stroke-width="' + sw + '"' : "") + dashAttr;
      var inner = "";
      if (sh.kind === "path") {
        inner = '<path d="' + esc(sh.d || "") + '"' + paint + ' stroke-linecap="round" stroke-linejoin="round"/>';
      } else if (sh.kind === "polygon" || sh.kind === "polyline") {
        var ptsStr = (sh.points || []).map(function (pt) { return (pt[0] || 0) + "," + (pt[1] || 0); }).join(" ");
        inner = "<" + sh.kind + ' points="' + esc(ptsStr) + '"' + paint + ' stroke-linejoin="round" stroke-linecap="round"/>';
      } else if (sh.kind === "rect") {
        inner = '<rect x="' + (sh.x || 0) + '" y="' + (sh.y || 0) + '" width="' + (sh.w || 0) + '" height="' + (sh.h || 0) + '"' +
          (sh.rx ? ' rx="' + sh.rx + '"' : "") + paint + "/>";
      } else if (sh.kind === "circle") {
        inner = '<circle cx="' + (sh.cx || 0) + '" cy="' + (sh.cy || 0) + '" r="' + (sh.r || 0) + '"' + paint + "/>";
      } else if (sh.kind === "ellipse") {
        inner = '<ellipse cx="' + (sh.cx || 0) + '" cy="' + (sh.cy || 0) + '" rx="' + (sh.rx || 0) + '" ry="' + (sh.ry || 0) + '"' + paint + "/>";
      } else if (sh.kind === "line") {
        inner = '<line x1="' + (sh.x1 || 0) + '" y1="' + (sh.y1 || 0) + '" x2="' + (sh.x2 || 0) + '" y2="' + (sh.y2 || 0) + '"' +
          paint + ' stroke-linecap="round"/>';
      } else if (sh.kind === "text") {
        var sz = typeof sh.size === "number" && isFinite(sh.size) ? sh.size : 12;
        var anch = sh.anchor === "middle" || sh.anchor === "end" ? sh.anchor : "start";
        inner = '<text x="' + (sh.x || 0) + '" y="' + (sh.y || 0) + '" font-family="' + FONT +
          '" font-size="' + sz + '" text-anchor="' + anch + '" font-weight="600" fill="' + fill + '"' +
          (stroke !== "none" ? ' stroke="' + stroke + '" stroke-width="' + sw + '"' : "") + ">" + esc(sh.text || "") + "</text>";
      }
      if (inner) {
        frag += '<g class="hc-art-shape"' + idAttr + regAttr + tfAttr + opAttr + ">" + inner + "</g>";
      }
    });
    frag += "</g></g>";
    if (bgFill !== "none") {
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + artDrawW + '" height="' + h + '" rx="12" fill="none" class="hc-art-frame"/>';
    }
    frag += renderRegionOverlay(elem, x0, y0, artDrawW, h, state, overlayOpts);
    frag += "</g>";
    state.fragments.push(frag);
    state.y = y0 + h + LINE_GAP + 4;
  }

  function placeIllustration(elem, state) {
    var aspect = elem.aspect || "4:3";
    var ratio = aspect === "16:9" ? 9 / 16 : aspect === "1:1" ? 1 : 3 / 4;
    var w = Math.max(180, state.width - 16);
    var h = Math.round(Math.min(400, w * ratio));
    var x0 = Math.round((state.width - w) / 2);
    var y0 = state.y + 4;
    var cid = clipId(state.beat, elem, "ill");
    var src = elem.src || (state.view && state.view.assets && state.view.assets[elem.id]) || null;
    var styleName = elem.style || "editorial_ink";
    var frag = '<g class="' + highlightClass(state, elem) + ' hc-ill" data-ill-id="' + esc(elem.id || "") +
      '" data-ill-aspect="' + esc(aspect) + '" data-ill-style="' + esc(styleName) + '">';
    frag += '<defs><clipPath id="' + cid + '"><rect x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + h + '" rx="12"/></clipPath></defs>';
    if (src) {
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + h + '" rx="12" class="hc-ill-bg"/>';
      frag += '<image class="hc-ill-img" href="' + esc(src) + '" x="' + x0 + '" y="' + y0 +
        '" width="' + w + '" height="' + h + '" preserveAspectRatio="xMidYMid slice" clip-path="url(#' + cid + ')"/>';
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + h + '" rx="12" fill="none" class="hc-ill-border"/>';
    } else {
      // Warm chalk-sketch blueprint placeholder frame before image arrival.
      frag += '<g class="hc-ill-placeholder" data-ill-placeholder="true" clip-path="url(#' + cid + ')">';
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + h + '" class="hc-ill-bg-placeholder"/>';
      // Subtle blueprint grid lines.
      var gridD = "";
      for (var gx = x0 + 28; gx < x0 + w; gx += 28) gridD += "M" + gx + " " + y0 + "V" + (y0 + h);
      for (var gy = y0 + 28; gy < y0 + h; gy += 28) gridD += "M" + x0 + " " + gy + "H" + (x0 + w);
      if (gridD) frag += '<path d="' + gridD + '" class="hc-ill-grid" fill="none"/>';
      // Corner registration marks.
      var m = 12;
      frag += '<path d="M' + (x0 + 14) + " " + (y0 + 14 + m) + "V" + (y0 + 14) + "H" + (x0 + 14 + m) +
        "M" + (x0 + w - 14 - m) + " " + (y0 + 14) + "H" + (x0 + w - 14) + "V" + (y0 + 14 + m) +
        "M" + (x0 + 14) + " " + (y0 + h - 14 - m) + "V" + (y0 + h - 14) + "H" + (x0 + 14 + m) +
        "M" + (x0 + w - 14 - m) + " " + (y0 + h - 14) + "H" + (x0 + w - 14) + "V" + (y0 + h - 14 - m) +
        '" class="hc-ill-corner" fill="none" stroke-width="1.3" stroke-linecap="round"/>';
      // Shimmer overlay animated by CSS (disabled in reduced motion).
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + h + '" class="hc-ill-shimmer"/>';
      // Tasteful centered emblem + caption hint from alt || prompt.
      var hintIcon = styleName === "cutaway" ? "compass" : styleName === "chalkboard" ? "bulb" : "mountain";
      var centerX = x0 + w / 2;
      var hint = String(elem.alt || elem.prompt || "Illustration").trim();
      var hintLines = wrapText(hint, Math.max(120, w - 56), 11.5, state.measure).slice(0, 3);
      if (hintLines.length === 3 && hint.length > hintLines.join(" ").length + 2) {
        hintLines[2] = hintLines[2].slice(0, Math.max(0, hintLines[2].length - 1)).trimEnd() + "…";
      }
      var hasRegions = (elem.regions || []).length > 0;
      var iconY = hasRegions ? (y0 + 26) : (y0 + Math.round(h / 2) - 24);
      frag += '<g transform="translate(' + (centerX - 11).toFixed(1) + " " + (iconY - 11).toFixed(1) + ') scale(0.92)" class="hc-ill-sketch-icon">' +
        (ICON_PATHS[hintIcon] || ICON_PATHS.bulb) + "</g>";
      var textStartY = iconY + 20;
      hintLines.forEach(function (line, li) {
        frag += '<text x="' + centerX.toFixed(1) + '" y="' + (textStartY + li * 15).toFixed(1) +
          '" text-anchor="middle" font-family="' + FONT + '" font-size="11.5" font-style="italic" class="hc-ill-hint">' + esc(line) + "</text>";
      });
      var badgeLabel = styleName.replace(/_/g, " ");
      var badgeW = state.measure(badgeLabel, 9.5, false) + 14;
      frag += '<rect x="' + (x0 + 12) + '" y="' + (y0 + h - 28) + '" width="' + badgeW + '" height="18" rx="9" class="hc-ill-style-pill"/>' +
        '<text x="' + (x0 + 12 + badgeW / 2).toFixed(1) + '" y="' + (y0 + h - 15.5) + '" text-anchor="middle" font-family="' + FONT +
        '" font-size="9.5" class="hc-ill-style-text">' + esc(badgeLabel) + "</text>";
      frag += "</g>";
      frag += '<rect x="' + x0 + '" y="' + y0 + '" width="' + w + '" height="' + h + '" rx="12" fill="none" class="hc-ill-placeholder-border"/>';
    }
    frag += renderRegionOverlay(elem, x0, y0, w, h, state);
    frag += "</g>";
    state.fragments.push(frag);
    state.y = y0 + h + LINE_GAP + 4;
  }

  function placeParticles(elem, state) {
    var comps = elem.compartments || [];
    if (!comps.length) return;
    var w = Math.max(180, state.width - 16);
    var x0 = Math.round((state.width - w) / 2);
    var y0 = state.y + 6;
    var hasTwo = comps.length === 2;
    var gap = hasTwo ? 12 : 0;
    var cw = hasTwo ? (w - gap) / 2 : w;
    var hasFlux = !!(elem.flux && elem.flux.expr);
    var fluxH = hasFlux ? 24 : 0;
    var headerH = 22;
    var bodyTop = y0 + fluxH + headerH + 4;
    var bodyH = 114;
    var params = state.view.params || {};
    var exprParams = declaredParamsFromState(state);
    var paperBg = state.editorial ? "var(--ed-paper, #fffefa)" : "var(--hc-lesson-paper, #101621)";
    var cid = clipId(state.beat, elem, "pt");
    var mx = x0 + cw + gap / 2;
    var memb = hasTwo && elem.membrane ? elem.membrane : null;
    var membStyle = memb ? (memb.style || "selective") : null;
    var poreCount = memb && membStyle === "selective" ? clamp(Math.round(memb.pores || 4), 2, 8) : 0;
    var poreYs = [];
    if (poreCount > 0) {
      for (var pi = 0; pi < poreCount; pi++) {
        poreYs.push(Math.round((bodyTop + ((pi + 1) * bodyH) / (poreCount + 1)) * 10) / 10);
      }
    }
    var compBounds = comps.map(function (c, ci) {
      var left = ci === 0 ? x0 : x0 + cw + gap;
      return { id: c.id, x: Math.round(left * 10) / 10, y: bodyTop, w: Math.round(cw * 10) / 10, h: bodyH };
    });

    var patternDefs = "";
    var hatchBySpecies = {};
    var maxCrossR = 4;
    (elem.species || []).forEach(function (sp, si) {
      var r = clamp(Number(sp.radius) || 4, 2, 14);
      if (sp.crosses && r > maxCrossR) maxCrossR = r;
      if (state.quick && !sp.crosses) {
        var spToneIdx = typeof sp.tone === "number" ? clamp(sp.tone, 0, 3) : (si % 4);
        var spColor = state.tones[spToneIdx];
        var pid = cid + "-sol-" + si;
        hatchBySpecies[si] = pid;
        patternDefs += '<pattern id="' + pid + '" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
          '<rect width="5" height="5" fill="' + spColor + '" fill-opacity="0.24"/>' +
          '<line x1="0" y1="0" x2="0" y2="5" stroke="' + spColor + '" stroke-width="1.65" stroke-opacity="0.88"/></pattern>';
      }
    });

    var frag = '<g class="' + highlightClass(state, elem) + ' hc-particles" data-particles-id="' + esc(elem.id || "") +
      '" data-comp-bounds="' + esc(JSON.stringify(compBounds)) + '"' +
      (hasTwo ? ' data-membrane-x="' + mx.toFixed(1) + '" data-membrane-style="' + esc(membStyle || "open") + '"' : "") +
      (poreYs.length ? ' data-pore-ys="' + esc(JSON.stringify(poreYs)) + '"' : "") + ">";
    if (patternDefs) frag += "<defs>" + patternDefs + "</defs>";

    // Draw chambers and headers.
    comps.forEach(function (comp, ci) {
      var b = compBounds[ci];
      var cToneIdx = typeof comp.tone === "number" ? clamp(comp.tone, 0, 3) : (ci % 4);
      var cColor = state.tones[cToneIdx];
      frag += '<g data-compartment="' + esc(comp.id) + '" data-tone="' + cToneIdx + '">';
      frag += '<rect x="' + b.x + '" y="' + b.y + '" width="' + b.w + '" height="' + b.h + '" rx="12" fill="' + cColor +
        '" fill-opacity="0.065" stroke="' + cColor + '" stroke-opacity="0.34" stroke-width="1.3"/>';
      frag += '<text x="' + (b.x + b.w / 2).toFixed(1) + '" y="' + (y0 + fluxH + 15) + '" text-anchor="middle" font-family="' + FONT +
        '" font-size="11.5" font-weight="600" fill="' + cColor + '">' + esc(comp.label) + "</text>";
      frag += "</g>";
    });

    // Draw optional membrane divider.
    if (memb) {
      var poreHalf = state.quick
        ? clamp(Math.max(5.5, maxCrossR * 1.45), 5.5, 9.0)
        : Math.min(8, bodyH / (Math.max(2, poreCount) * 3.4));
      if (membStyle === "solid") {
        frag += '<rect data-membrane="solid" x="' + (mx - 3).toFixed(1) + '" y="' + (bodyTop + 2) + '" width="6" height="' + (bodyH - 4) +
          '" rx="3" fill="' + state.inkSoft + '" fill-opacity="0.72"/>';
      } else if (membStyle === "open") {
        frag += '<path data-membrane="open" d="M ' + mx.toFixed(1) + " " + (bodyTop + 4) + " V " + (bodyTop + bodyH - 4) +
          '" stroke="' + state.inkSoft + '" stroke-opacity="0.45" stroke-width="1.4" stroke-dasharray="4 5"/>';
      } else {
        var curY = bodyTop + 2;
        poreYs.forEach(function (py) {
          var segEnd = py - poreHalf;
          if (segEnd > curY) {
            frag += '<rect data-membrane="selective" x="' + (mx - 2.5).toFixed(1) + '" y="' + curY.toFixed(1) +
              '" width="5" height="' + (segEnd - curY).toFixed(1) + '" rx="2.5" fill="' + state.inkSoft + '" fill-opacity="0.75"/>';
          }
          if (state.quick) {
            frag += '<path data-pore="true" d="M ' + (mx - 4).toFixed(1) + " " + (py - poreHalf).toFixed(1) + " H " + (mx + 4).toFixed(1) +
              " M " + (mx - 4).toFixed(1) + " " + (py + poreHalf).toFixed(1) + " H " + (mx + 4).toFixed(1) +
              '" stroke="' + state.tones[0] + '" stroke-opacity="0.65" stroke-width="1.2" stroke-linecap="round"/>';
          } else {
            frag += '<circle data-pore="true" cx="' + mx.toFixed(1) + '" cy="' + py.toFixed(1) + '" r="' + (poreHalf * 0.55).toFixed(1) +
              '" fill="none" stroke="' + state.tones[0] + '" stroke-opacity="0.4" stroke-width="1"/>';
          }
          curY = py + poreHalf;
        });
        if (curY < bodyTop + bodyH - 2) {
          frag += '<rect data-membrane="selective" x="' + (mx - 2.5).toFixed(1) + '" y="' + curY.toFixed(1) +
            '" width="5" height="' + (bodyTop + bodyH - 2 - curY).toFixed(1) + '" rx="2.5" fill="' + state.inkSoft + '" fill-opacity="0.75"/>';
        }
      }
      if (memb.label) {
        var mlw = state.measure(memb.label, 9.5, false) + 10;
        frag += '<rect x="' + (mx - mlw / 2).toFixed(1) + '" y="' + (bodyTop + bodyH + 4) + '" width="' + mlw.toFixed(1) +
          '" height="15" rx="7.5" fill="' + paperBg + '" stroke="' + state.inkSoft + '" stroke-opacity="0.28" stroke-width="0.9"/>';
        frag += '<text x="' + mx.toFixed(1) + '" y="' + (bodyTop + bodyH + 14.5) + '" text-anchor="middle" font-family="' + FONT +
          '" font-size="9.5" fill="' + state.inkSoft + '">' + esc(memb.label) + "</text>";
      }
    }

    // Seeded deterministic particles inside each chamber (clamped 0..32).
    var speciesMeta = [];
    (elem.species || []).forEach(function (sp, si) {
      var spToneIdx = typeof sp.tone === "number" ? clamp(sp.tone, 0, 3) : (si % 4);
      var spColor = state.tones[spToneIdx];
      var rawSpeed = sp.speed !== undefined ? evalExprString(sp.speed, params, exprParams) : 1;
      var spd = (typeof rawSpeed === "number" && isFinite(rawSpeed)) ? Math.max(0, rawSpeed) : 1;
      var r = clamp(Number(sp.radius) || 4, 2, 14);
      var quickSquare = state.quick && !sp.crosses;
      var hatchId = hatchBySpecies[si] || null;
      var renderedCounts = [];
      comps.forEach(function (comp, ci) {
        var rawCount = evalExprString((sp.counts || [])[ci], params, exprParams);
        var count = (typeof rawCount === "number" && isFinite(rawCount)) ? clamp(Math.round(rawCount), 0, 32) : 0;
        renderedCounts.push(count);
        var b = compBounds[ci];
        var pad = Math.min(Math.min(b.w, b.h) / 2 - 2, r + 4);
        var minX = b.x + pad, maxX = b.x + b.w - pad;
        var minY = b.y + pad, maxY = b.y + b.h - pad;
        var rng = seededRng(String(elem.id || "p") + ":" + sp.id + ":" + comp.id);
        for (var k = 0; k < count; k++) {
          var cx = minX + rng() * Math.max(0, maxX - minX);
          var cy = minY + rng() * Math.max(0, maxY - minY);
          var commonAttr = ' data-particle-species="' + esc(sp.id) +
            '" data-compartment="' + esc(comp.id) +
            '" data-crosses="' + (sp.crosses ? "true" : "false") +
            '" data-speed="' + spd.toFixed(2) +
            '" data-r="' + r + '" data-tone="' + spToneIdx + '"';
          if (quickSquare) {
            frag += '<rect class="hc-particle"' + commonAttr + ' data-shape="square"' +
              ' x="' + (cx - r).toFixed(1) + '" y="' + (cy - r).toFixed(1) +
              '" width="' + (r * 2).toFixed(1) + '" height="' + (r * 2).toFixed(1) + '" rx="' + (r * 0.32).toFixed(1) +
              '" fill="' + (hatchId ? "url(#" + hatchId + ")" : spColor) + '" stroke="' + spColor + '" stroke-width="1.25"/>';
          } else if (state.quick) {
            frag += '<circle class="hc-particle"' + commonAttr + ' data-shape="circle"' +
              ' cx="' + cx.toFixed(1) + '" cy="' + cy.toFixed(1) + '" r="' + r +
              '" fill="' + spColor + '" fill-opacity="0.88" stroke="' + paperBg + '" stroke-width="0.9"/>';
          } else {
            frag += '<circle class="hc-particle"' + commonAttr +
              ' cx="' + cx.toFixed(1) + '" cy="' + cy.toFixed(1) + '" r="' + r +
              '" fill="' + spColor + '" fill-opacity="0.86" stroke="' + paperBg + '" stroke-width="0.9"/>';
          }
        }
      });
      speciesMeta.push({
        label: sp.label, color: spColor, tone: spToneIdx, r: Math.min(5, r),
        counts: renderedCounts, square: quickSquare, crosses: !!sp.crosses, hatchId: hatchId
      });
    });

    // Flux directional badge in dedicated header lane above tank borders & particles.
    if (hasFlux) {
      var fv = evalExprString(elem.flux.expr, params, exprParams);
      var fVal = (typeof fv === "number" && isFinite(fv)) ? fv : 0;
      var dir = Math.abs(fVal) < 1e-6 ? "balanced" : fVal > 0 ? "right" : "left";
      var glyph = dir === "balanced" ? "⇄" : dir === "right" ? "→" : "←";
      var baseText = elem.flux.label ? elem.flux.label.replace(/[→←⇄]\s*$/, "").trim() : "flux";
      var fluxText = glyph + " " + (dir === "balanced" ? "balanced" : baseText);
      var fx = hasTwo ? mx : (x0 + w - 64);
      var fy = y0 + 10;
      var fw = Math.max(58, state.measure(fluxText, 10, false) + 16);
      var fColor = dir === "balanced" ? state.inkSoft : state.tones[0];
      frag += '<g class="hc-flux-badge" data-flux-dir="' + dir + '" data-flux-value="' + fVal.toFixed(3) + '">';
      frag += '<rect x="' + clamp(fx - fw / 2, x0 + 4, x0 + w - fw - 4).toFixed(1) + '" y="' + (fy - 8.5).toFixed(1) +
        '" width="' + fw.toFixed(1) + '" height="18" rx="9" fill="' + paperBg + '" fill-opacity="0.96" stroke="' + fColor + '" stroke-opacity="0.72" stroke-width="1.15"/>';
      frag += '<text x="' + (clamp(fx - fw / 2, x0 + 4, x0 + w - fw - 4) + fw / 2).toFixed(1) + '" y="' + (fy + 4).toFixed(1) +
        '" text-anchor="middle" font-family="' + FONT + '" font-size="10" font-weight="600" fill="' + fColor + '">' + esc(fluxText) + "</text></g>";
    }

    // Live free-water share bars (quick selective membrane: 1 crossing + 1 blocked species).
    var crossSp = speciesMeta.filter(function (sm) { return sm.crosses; });
    var blockSp = speciesMeta.filter(function (sm) { return !sm.crosses; });
    var afterTankY = bodyTop + bodyH + (memb && memb.label ? 24 : 10);
    if (state.quick && hasTwo && membStyle === "selective" && crossSp.length === 1 && blockSp.length === 1) {
      var ws = crossSp[0], bs = blockSp[0];
      var shares = [0, 1].map(function (ci) {
        var wn = ws.counts[ci] || 0;
        var sn = bs.counts[ci] || 0;
        var tot = wn + sn;
        return { w: wn, s: sn, tot: tot, pct: tot > 0 ? Math.round((100 * wn) / tot) : 0 };
      });
      frag += '<g class="hc-particles-share">';
      [0, 1].forEach(function (ci) {
        var b = compBounds[ci];
        var sh = shares[ci];
        var other = shares[1 - ci];
        var ww = sh.tot > 0 ? (b.w * sh.w) / sh.tot : 0;
        var sw = sh.tot > 0 ? Math.max(0, b.w - ww) : 0;
        var barY = afterTankY;
        frag += '<g class="hc-share-col" data-share-comp="' + esc(comps[ci].id) + '" data-share-pct="' + sh.pct + '">';
        frag += '<rect x="' + b.x.toFixed(1) + '" y="' + barY.toFixed(1) + '" width="' + b.w.toFixed(1) + '" height="6" rx="3" fill="' + state.inkSoft + '" fill-opacity="0.12"/>';
        if (ww > 0.5) {
          frag += '<rect x="' + b.x.toFixed(1) + '" y="' + barY.toFixed(1) + '" width="' + ww.toFixed(1) + '" height="6" rx="2" fill="' + ws.color + '"/>';
        }
        if (sw > 0.5) {
          frag += '<rect x="' + (b.x + ww).toFixed(1) + '" y="' + barY.toFixed(1) + '" width="' + sw.toFixed(1) + '" height="6" rx="2" fill="' +
            (bs.hatchId ? "url(#" + bs.hatchId + ")" : bs.color) + '" stroke="' + bs.color + '" stroke-width="0.7"/>';
        }
        var shareLabel = "free " + ws.label + " " + sh.pct + "%";
        if (sh.pct > other.pct && b.w >= 135) shareLabel += " · more hits";
        else if (sh.pct === other.pct && ci === 0 && b.w >= 135) shareLabel += " · equal";
        frag += '<text x="' + (b.x + b.w / 2).toFixed(1) + '" y="' + (barY + 17).toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
          '" font-size="9.4" font-weight="600" fill="' + (sh.pct > other.pct ? ws.color : state.inkSoft) + '">' + esc(shareLabel) + "</text>";
        frag += "</g>";
      });
      frag += "</g>";
      afterTankY += 28;
    }

    // Legend chips beneath chambers (and share strip when present).
    var ly = afterTankY + 8;
    var lx = x0 + 2;
    speciesMeta.forEach(function (sm) {
      var chipText = sm.label + " " + sm.counts.join(" · ");
      var cwChip = state.measure(chipText, 10.5, false) + 22;
      if (lx + cwChip > x0 + w && lx > x0 + 2) { lx = x0 + 2; ly += 20; }
      frag += '<g data-tone="' + sm.tone + '">';
      if (sm.square) {
        var lg = Math.max(3, sm.r);
        frag += '<rect x="' + (lx + 7 - lg) + '" y="' + (ly - 3.5 - lg) + '" width="' + (lg * 2) + '" height="' + (lg * 2) +
          '" rx="' + (lg * 0.32).toFixed(1) + '" fill="' + (sm.hatchId ? "url(#" + sm.hatchId + ")" : sm.color) +
          '" stroke="' + sm.color + '" stroke-width="1"/>';
      } else {
        frag += '<circle cx="' + (lx + 7) + '" cy="' + (ly - 3.5) + '" r="' + Math.max(3, sm.r) + '" fill="' + sm.color + '"/>';
      }
      frag += '<text x="' + (lx + 15) + '" y="' + ly + '" font-family="' + FONT + '" font-size="10.5" fill="' + state.inkSoft + '">' + esc(chipText) + "</text>";
      frag += "</g>";
      lx += cwChip + 10;
    });

    frag += "</g>";
    state.fragments.push(frag);
    state.y = ly + 8 + LINE_GAP;
  }

  function parseStageRef(ref) {
    var m = /^([A-Za-z][A-Za-z0-9_-]{0,31})\.(center|left|right|top|bottom)$/.exec(String(ref || ""));
    return m ? { id: m[1], anchor: m[2] } : null;
  }

  function stageAnchors(cx, cy, ow, oh, rotateDeg, scaleVal) {
    var rad = (rotateDeg || 0) * Math.PI / 180;
    var cos = Math.cos(rad), sin = Math.sin(rad);
    var sc = typeof scaleVal === "number" && isFinite(scaleVal) ? scaleVal : 1;
    function xf(lx, ly) {
      var sx = lx * sc, sy = ly * sc;
      return { x: cx + sx * cos - sy * sin, y: cy + sx * sin + sy * cos };
    }
    return {
      center: xf(0, 0),
      left: xf(-ow / 2, 0),
      right: xf(ow / 2, 0),
      top: xf(0, -oh / 2),
      bottom: xf(0, oh / 2)
    };
  }

  function placeStage(elem, state) {
    var sw = elem.width || 360;
    var sh = elem.height || 220;
    var maxW = Math.max(180, state.width - 16);
    var stageScale = Math.min(1.25, maxW / sw);
    var drawnW = sw * stageScale;
    var drawnH = sh * stageScale;
    var tx = (state.width - drawnW) / 2;
    var ty = state.y + 4;
    var params = state.view.params || {};
    var exprParams = declaredParamsFromState(state);
    var paperBg = state.editorial ? "var(--ed-paper, #fffefa)" : "var(--hc-lesson-paper, #101621)";
    var cid = clipId(state.beat, elem, "stg");

    function evalProp(val, fallback) {
      if (val === undefined || val === null) return fallback;
      if (typeof val === "number") return isFinite(val) ? val : null;
      if (typeof val === "string") return evalExprString(val, params, exprParams);
      return fallback;
    }

    // Pass 1: resolve positions, transforms, and anchor tables in author order.
    var placedList = [];
    var placedById = {};
    (elem.objects || []).forEach(function (obj) {
      if (!obj || !obj.id || !obj.kind) return;
      if (obj.when) {
        var wok = evalExprString(obj.when, params, exprParams);
        if (!wok) return;
      }
      var dx = evalProp(obj.dx, 0);
      var dy = evalProp(obj.dy, 0);
      var rotate = evalProp(obj.rotate, 0);
      var sc = evalProp(obj.scale, 1);
      var length = evalProp(obj.length, 48);
      var angle = evalProp(obj.angle, 0);
      var opacity = evalProp(obj.opacity, 1);
      if (dx === null || dy === null || rotate === null || sc === null || length === null || angle === null || opacity === null) {
        return;
      }
      var bx, by;
      if (obj.attach) {
        var aref = parseStageRef(obj.attach);
        var host = aref ? placedById[aref.id] : null;
        if (!host || !host.anchors[aref.anchor]) return;
        bx = host.anchors[aref.anchor].x;
        by = host.anchors[aref.anchor].y;
      } else {
        bx = evalProp(obj.x, sw / 2);
        by = evalProp(obj.y, sh / 2);
        if (bx === null || by === null) return;
      }
      var cx = bx + dx;
      var cy = by + dy;
      var r = obj.r || 16;
      var ow = 0, oh = 0;
      switch (obj.kind) {
        case "circle": case "atom": ow = r * 2; oh = r * 2; break;
        case "rect": ow = obj.w || 48; oh = obj.h || 28; break;
        case "bar": ow = obj.w || 160; oh = obj.h || 10; break;
        case "triangle": ow = obj.w || 32; oh = obj.h || 26; break;
        case "weight": ow = obj.w || 32; oh = obj.h || 26; break;
        case "lens": ow = obj.w || 16; oh = obj.h || 72; break;
        case "prism": ow = obj.w || 44; oh = obj.h || 40; break;
        case "wave": ow = obj.w || 80; oh = obj.h || 24; break;
        case "bucket": ow = obj.w || 40; oh = obj.h || 36; break;
        case "spring": ow = Math.max(8, length); oh = obj.h || 16; break;
        case "label": ow = 0; oh = 14; break;
        default: ow = 0; oh = 0; break;
      }
      var item = {
        obj: obj, cx: cx, cy: cy, ow: ow, oh: oh, r: r,
        rotate: rotate, scale: sc, length: length, angle: angle,
        opacity: clamp(opacity, 0, 1),
        anchors: stageAnchors(cx, cy, ow, oh, rotate, sc)
      };
      placedList.push(item);
      placedById[obj.id] = item;
    });

    // Pass 2: render shapes + connecting elements (resolving `to`).
    var hatchId = cid + "-hatch";
    var isBarsStage = elem.id === "bars" || elem.id === "shift_bars";
    var isShiftBars = elem.id === "shift_bars";
    var barPatternDefs = "";
    var barPatternByTone = {};
    if (placedList.some(function (it) { return it.obj.kind === "bar" && it.obj.style === "dashed"; })) {
      [0, 1, 2, 3].forEach(function (ti) {
        var bpid = cid + "-bh-" + ti;
        barPatternByTone[ti] = bpid;
        barPatternDefs += '<pattern id="' + bpid + '" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
          '<rect width="6" height="6" fill="' + state.tones[ti] + '" fill-opacity="0.14"/>' +
          '<line x1="0" y1="0" x2="0" y2="6" stroke="' + state.tones[ti] + '" stroke-width="1.8" stroke-opacity="0.72"/></pattern>';
      });
    }
    var frag = '<g class="' + highlightClass(state, elem) + ' hc-stage" data-stage-id="' + esc(elem.id || "") + '">';
    frag += '<defs><pattern id="' + hatchId + '" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(35)">' +
      '<path d="M0 0V5" stroke="' + state.inkSoft + '" stroke-opacity="0.38" stroke-width="1.3"/></pattern>' + barPatternDefs + "</defs>";
    frag += '<g transform="translate(' + tx.toFixed(1) + " " + ty.toFixed(1) + ") scale(" + stageScale.toFixed(4) + ')">';
    frag += '<rect x="0" y="0" width="' + sw + '" height="' + sh + '" rx="12" fill="' + state.inkSoft + '" fill-opacity="0.045" stroke="' +
      state.inkSoft + '" stroke-opacity="0.18" stroke-width="1"/>';

    placedList.forEach(function (it) {
      var obj = it.obj;
      var tIdx = typeof obj.tone === "number" ? clamp(obj.tone, 0, 3) : 0;
      var color = state.tones[tIdx];
      var dash = obj.style === "dashed" ? ' stroke-dasharray="5 4"' : "";
      var opAttr = it.opacity < 1 ? ' opacity="' + it.opacity.toFixed(2) + '"' : "";
      var wrapperStart = '<g data-stage-obj="' + esc(obj.id) + '" data-stage-kind="' + esc(obj.kind) + '" data-tone="' + tIdx + '"' + opAttr +
        ' data-cx="' + it.cx.toFixed(1) + '" data-cy="' + it.cy.toFixed(1) + '">';

      // Connecting primitives resolved in stage world coordinates.
      if (obj.kind === "arrow" || obj.kind === "ray" || obj.kind === "spring" || obj.kind === "bond") {
        var x1 = it.cx, y1 = it.cy;
        var x2, y2;
        if (obj.to) {
          var tref = parseStageRef(obj.to);
          var tgt = tref ? placedById[tref.id] : null;
          if (!tgt || !tgt.anchors[tref.anchor]) return;
          x2 = tgt.anchors[tref.anchor].x;
          y2 = tgt.anchors[tref.anchor].y;
        } else {
          var rad = it.angle * Math.PI / 180;
          x2 = x1 + Math.cos(rad) * it.length;
          y2 = y1 + Math.sin(rad) * it.length;
        }
        var ddx = x2 - x1, ddy = y2 - y1;
        var len = Math.hypot(ddx, ddy) || 1;
        var ang = Math.atan2(ddy, ddx);
        var inner = "";
        if (obj.kind === "arrow") {
          var ah = Math.min(10, Math.max(6, len * 0.25));
          var bx1 = x2 - ah * Math.cos(ang - 0.52);
          var by1 = y2 - ah * Math.sin(ang - 0.52);
          var bx2 = x2 - ah * Math.cos(ang + 0.52);
          var by2 = y2 - ah * Math.sin(ang + 0.52);
          var shaftX = x2 - ah * 0.7 * Math.cos(ang);
          var shaftY = y2 - ah * 0.7 * Math.sin(ang);
          inner += '<line x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + shaftX.toFixed(1) + '" y2="' + shaftY.toFixed(1) +
            '" stroke="' + color + '" stroke-width="2.8" stroke-linecap="round"' + dash + "/>";
          inner += '<polygon points="' + x2.toFixed(1) + "," + y2.toFixed(1) + " " + bx1.toFixed(1) + "," + by1.toFixed(1) + " " +
            bx2.toFixed(1) + "," + by2.toFixed(1) + '" fill="' + color + '"/>';
        } else if (obj.kind === "ray") {
          var midX = (x1 + x2) / 2, midY = (y1 + y2) / 2;
          inner += '<line x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) +
            '" stroke="' + color + '" stroke-width="2.2" stroke-linecap="round"' + dash + "/>";
          inner += '<path d="M ' + (midX - 5 * Math.cos(ang - 0.65)).toFixed(1) + " " + (midY - 5 * Math.sin(ang - 0.65)).toFixed(1) +
            " L " + midX.toFixed(1) + " " + midY.toFixed(1) + " L " +
            (midX - 5 * Math.cos(ang + 0.65)).toFixed(1) + " " + (midY - 5 * Math.sin(ang + 0.65)).toFixed(1) +
            '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
        } else if (obj.kind === "spring") {
          var coils = Math.max(4, Math.round(len / 10));
          var amp = Math.min(8, (obj.h || 16) / 2);
          var nx = -ddy / len, ny = ddx / len;
          var spD = "M " + x1.toFixed(1) + " " + y1.toFixed(1);
          for (var c = 1; c < coils; c++) {
            var frac = c / coils;
            var side = c % 2 === 0 ? amp : -amp;
            spD += " L " + (x1 + ddx * frac + nx * side).toFixed(1) + " " + (y1 + ddy * frac + ny * side).toFixed(1);
          }
          spD += " L " + x2.toFixed(1) + " " + y2.toFixed(1);
          inner += '<path d="' + spD + '" fill="none" stroke="' + color + '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"' + dash + "/>";
        } else {
          inner += '<line x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) +
            '" stroke="' + color + '" stroke-width="2.1" stroke-linecap="round"' + (obj.style === "dashed" ? ' stroke-dasharray="5 4"' : "") + "/>";
        }
        if (obj.label) {
          var lmx = (x1 + x2) / 2;
          var lmy = (y1 + y2) / 2;
          var isVert = Math.abs(ddx) < Math.abs(ddy);
          var lblX = isVert ? lmx + (x1 > sw * 0.72 ? -10 : 10) : lmx;
          var lblY = isVert ? lmy + 4 : lmy - 9;
          var anchor = isVert ? (x1 > sw * 0.72 ? "end" : "start") : "middle";
          inner += '<text x="' + lblX.toFixed(1) + '" y="' + lblY.toFixed(1) + '" text-anchor="' + anchor + '" font-family="' + FONT +
            '" font-size="11" font-weight="600" fill="' + color + '">' + esc(obj.label) + "</text>";
        }
        frag += wrapperStart + inner + "</g>";
        return;
      }

      // Local-space shapes with rotate & scale around center.
      var tf = "translate(" + it.cx.toFixed(1) + " " + it.cy.toFixed(1) + ")" +
        (it.rotate ? " rotate(" + it.rotate.toFixed(1) + ")" : "") +
        (it.scale !== 1 ? " scale(" + it.scale.toFixed(3) + ")" : "");
      var art = "";
      var hw = it.ow / 2, hh = it.oh / 2;
      switch (obj.kind) {
        case "circle":
          art = '<circle r="' + it.r + '" fill="' + color + '" fill-opacity="0.18" stroke="' + color + '" stroke-width="1.8"' + dash + "/>";
          break;
        case "rect":
          if (isBarsStage && obj.id === "bars_zero") {
            art = '<rect x="-0.85" y="' + (-hh) + '" width="1.7" height="' + it.oh + '" fill="' + state.ink + '" fill-opacity="0.72"/>' +
              '<text y="' + (hh + 11).toFixed(1) + '" text-anchor="middle" font-family="' + FONT + '" font-size="8.8" font-weight="600" fill="' + state.inkSoft + '">0</text>';
          } else {
            art = '<rect x="' + (-hw) + '" y="' + (-hh) + '" width="' + it.ow + '" height="' + it.oh +
              '" rx="4" fill="' + color + '" fill-opacity="0.18" stroke="' + color + '" stroke-width="1.6"' + dash + "/>";
          }
          break;
        case "bar":
          if (obj.style === "dashed" && barPatternByTone[tIdx]) {
            art = '<rect x="' + (-hw) + '" y="' + (-hh) + '" width="' + it.ow + '" height="' + it.oh +
              '" rx="' + Math.min(3, hh) + '" fill="url(#' + barPatternByTone[tIdx] + ')" stroke="' + color +
              '" stroke-width="1.35" stroke-dasharray="4 2"/>';
          } else {
            art = '<rect x="' + (-hw) + '" y="' + (-hh) + '" width="' + it.ow + '" height="' + it.oh +
              '" rx="' + Math.min(4, hh) + '" fill="' + color + '" fill-opacity="0.90" stroke="' + color + '" stroke-width="1.2"/>';
          }
          if (isShiftBars) {
            if (obj.style === "dashed") {
              art += '<polygon points="' + (hw + 9).toFixed(1) + ",-4 " + (hw + 13).toFixed(1) + ",0 " + (hw + 9).toFixed(1) + ",4 " + (hw + 5).toFixed(1) + ',0" fill="' + paperBg + '" stroke="' + color + '" stroke-width="1.4"/>';
            } else {
              art += '<circle cx="' + (hw + 9).toFixed(1) + '" cy="0" r="3.4" fill="' + color + '"/>';
            }
          }
          break;
        case "triangle":
          art = '<path d="M 0 ' + (-hh) + " L " + (-hw) + " " + hh + " H " + hw + ' Z" fill="' + color +
            '" fill-opacity="0.18" stroke="' + color + '" stroke-width="1.9" stroke-linejoin="round"' + dash + "/>" +
            '<rect x="' + (-hw - 5) + '" y="' + (hh + 1) + '" width="' + (it.ow + 10) + '" height="5" fill="url(#' + hatchId + ')"/>' +
            '<circle cy="' + (-hh) + '" r="3.2" fill="' + color + '"/>';
          break;
        case "weight":
          art = '<path d="M -7 ' + (-hh) + " V " + (-hh - 5) + " Q -7 " + (-hh - 11) + " 0 " + (-hh - 11) + " Q 7 " + (-hh - 11) + " 7 " + (-hh - 5) + " V " + (-hh) +
            '" fill="none" stroke="' + color + '" stroke-width="2.2"/>' +
            '<rect x="' + (-hw) + '" y="' + (-hh) + '" width="' + it.ow + '" height="' + it.oh +
            '" rx="5" fill="' + color + '" fill-opacity="0.16" stroke="' + color + '" stroke-width="1.8"/>';
          break;
        case "lens":
          art = '<path d="M 0 ' + (-hh) + " Q " + (hw * 1.8) + " 0 0 " + hh + " Q " + (-hw * 1.8) + " 0 0 " + (-hh) +
            ' Z" fill="' + color + '" fill-opacity="0.22" stroke="' + color + '" stroke-width="1.7"/>' +
            '<line x1="0" y1="' + (-hh + 6) + '" x2="0" y2="' + (hh - 6) + '" stroke="' + paperBg + '" stroke-opacity="0.55" stroke-width="1"/>';
          break;
        case "prism":
          art = '<polygon points="0,' + (-hh) + " " + (-hw) + "," + hh + " " + hw + "," + hh +
            '" fill="' + color + '" fill-opacity="0.18" stroke="' + color + '" stroke-width="1.8" stroke-linejoin="round"/>';
          break;
        case "wave": {
          var wd = "M " + (-hw) + " 0";
          for (var ws = 1; ws <= 24; ws++) {
            var wx = -hw + (it.ow * ws) / 24;
            var wy = -Math.sin((ws / 24) * TWO_PI * 2) * (hh * 0.85);
            wd += " L " + wx.toFixed(1) + " " + wy.toFixed(1);
          }
          art = '<path d="' + wd + '" fill="none" stroke="' + color + '" stroke-width="2.2" stroke-linecap="round"' + dash + "/>";
          break;
        }
        case "bucket":
          art = '<path d="M ' + (-hw) + " " + (-hh) + " L " + (-hw + 5) + " " + hh + " H " + (hw - 5) + " L " + hw + " " + (-hh) +
            '" fill="' + color + '" fill-opacity="0.10" stroke="' + color + '" stroke-width="1.8" stroke-linejoin="round"/>' +
            '<path d="M ' + (-hw + 2.5) + " 2 H " + (hw - 2.5) + " L " + (hw - 5) + " " + hh + " H " + (-hw + 5) +
            ' Z" fill="' + color + '" fill-opacity="0.28"/>';
          break;
        case "atom":
          art = '<ellipse rx="' + it.r + '" ry="' + (it.r * 0.42).toFixed(1) + '" transform="rotate(28)" fill="none" stroke="' + color + '" stroke-width="1.3"/>' +
            '<ellipse rx="' + it.r + '" ry="' + (it.r * 0.42).toFixed(1) + '" transform="rotate(-28)" fill="none" stroke="' + color + '" stroke-width="1.3"/>' +
            '<circle r="' + Math.max(3, it.r * 0.28).toFixed(1) + '" fill="' + color + '"/>' +
            '<circle cx="' + (it.r * 0.72).toFixed(1) + '" cy="' + (it.r * 0.25).toFixed(1) + '" r="2.2" fill="' + color + '"/>';
          break;
        case "label": {
          var txt = obj.label || "";
          // Reserve label space before increasing type on narrow comparison cards.
          var room = /^lbl_/.test(obj.id) ? obj.x - 5 : /^val_/.test(obj.id) ? sw - obj.x - 5 : sw - 12;
          var barSize = isBarsStage ? clamp(14 * room / Math.max(1, state.measure(txt, 14, true)), 10, 14) : 11;
          if (isBarsStage && /^lbl_/.test(obj.id)) {
            art = '<text y="3.5" text-anchor="end" font-family="' + FONT + '" font-size="' + barSize + '" font-weight="600" fill="' + state.ink + '">' + esc(txt) + "</text>";
          } else if (isBarsStage && /^val_/.test(obj.id)) {
            art = '<text y="3.5" text-anchor="start" font-family="' + FONT + '" font-size="' + barSize + '" font-weight="700" fill="' + state.ink + '">' + esc(txt) + "</text>";
          } else if (isBarsStage && obj.id === "bars_unit") {
            art = '<text y="3.5" text-anchor="middle" font-family="' + FONT + '" font-size="' + barSize + '" font-weight="700" fill="' + state.inkSoft + '">' + esc(txt) + "</text>";
          } else {
            var lw = state.measure(txt, 11, false) + 10;
            art = '<rect x="' + (-lw / 2).toFixed(1) + '" y="-9" width="' + lw.toFixed(1) + '" height="17" rx="5" fill="' + paperBg + '" fill-opacity="0.88"/>' +
              '<text y="3.5" text-anchor="middle" font-family="' + FONT + '" font-size="11" font-weight="600" fill="' + color + '">' + esc(txt) + "</text>";
          }
          break;
        }
        default:
          break;
      }
      if (obj.label && obj.kind !== "label") {
        var insideWeight = obj.kind === "weight" || obj.kind === "circle" || obj.kind === "rect";
        var ly = insideWeight ? 4 : (-hh - 7);
        art += '<text y="' + ly.toFixed(1) + '" text-anchor="middle" font-family="' + FONT +
          '" font-size="10.5" font-weight="600" fill="' + (insideWeight ? state.ink : color) + '">' + esc(obj.label) + "</text>";
      }
      frag += wrapperStart + '<g transform="' + tf + '">' + art + "</g></g>";
    });

    frag += "</g></g>";
    state.fragments.push(frag);
    state.y = ty + drawnH + 8 + LINE_GAP;
  }

  function placeStoryboard(elem, state) {
    var params = state.view.params || {};
    var exprParams = declaredParamsFromState(state);
    var panels = (elem.panels || []).filter(function (p) {
      if (!p) return false;
      if (p.when) {
        var ok = evalExprString(p.when, params, exprParams);
        if (!ok) return false;
      }
      return true;
    });
    if (!panels.length) return;
    var layout = elem.layout || "split";
    var W = Math.max(180, state.width - 16);
    var x0 = Math.round((state.width - W) / 2);
    var y0 = state.y + 4;
    var paperBg = state.editorial ? "var(--ed-paper, #fffefa)" : "var(--hc-lesson-paper, #101621)";
    var statusMeta = state.quick ? {
      known: { text: "hears it", dash: "", op: "1" },
      hidden: { text: "cannot hear", dash: ' stroke-dasharray="5 3"', op: "0.84" },
      revealed: { text: "now hears", dash: "", op: "1" },
      active: { text: "active", dash: "", op: "1" },
      dim: { text: "quiet", dash: ' stroke-dasharray="3 3"', op: "0.58" }
    } : {
      known: { text: "known", dash: "", op: "1" },
      hidden: { text: "hidden", dash: ' stroke-dasharray="5 3"', op: "0.86" },
      revealed: { text: "revealed", dash: "", op: "1" },
      active: { text: "active", dash: "", op: "1" },
      dim: { text: "dim", dash: ' stroke-dasharray="3 3"', op: "0.58" }
    };

    var frag = '<g class="' + highlightClass(state, elem) + ' hc-storyboard" data-storyboard-id="' + esc(elem.id || "") +
      '" data-storyboard-layout="' + esc(layout) + '">';

    function renderPanelContent(panel, px, py, pw, toneIdx, color, panelIdx) {
      var st = panel.status ? (statusMeta[panel.status] || null) : null;
      var hasIcon = !!(panel.icon && Object.prototype.hasOwnProperty.call(ICON_PATHS, panel.icon));
      var actorText = panel.actor || panel.date || "";
      var hasHeaderMeta = !!(hasIcon || actorText || st);
      var dualContrast = !!(state.quick && panels.length === 2 && !st && !hasHeaderMeta);
      var innerW = pw - 20;
      var headerH = hasHeaderMeta ? 26 : 8;
      var curY = py + headerH + (hasHeaderMeta ? 14 : 13);
      var titleX = px + (dualContrast ? 24 : 10);
      var titleMaxW = dualContrast ? Math.max(40, innerW - 14) : innerW;
      var titleLines = wrapText(panel.title, titleMaxW, 11.5, state.measure);
      var speechLines = panel.speech ? wrapText(panel.speech, innerW - 14, 10.5, state.measure) : [];
      var quoteLines = panel.quote ? wrapText("\u201c" + panel.quote + "\u201d", innerW - 10, 10, function (t, sz, m) {
        return Math.ceil(state.measure(t, sz, m) * 1.05);
      }) : [];
      var body = "";
      if (hasHeaderMeta) {
        body += '<path d="M ' + (px + 10) + " " + py + " H " + (px + pw - 10) + " Q " + (px + pw) + " " + py + " " + (px + pw) + " " + (py + 10) +
          " V " + (py + headerH) + " H " + px + " V " + (py + 10) + " Q " + px + " " + py + " " + (px + 10) + " " + py + ' Z" fill="' + color + '" fill-opacity="' +
          (panel.status === "hidden" ? "0.06" : "0.14") + '"/>';
        var hx = px + 9;
        if (hasIcon) {
          body += '<g transform="translate(' + hx + " " + (py + 5) + ') scale(0.667)" color="' + color + '">' + ICON_PATHS[panel.icon] + "</g>";
          hx += 20;
        }
        var swPill = st ? (state.measure(st.text, 8.8, false) + 10) : 0;
        if (actorText) {
          var maxActorW = Math.max(0, (px + pw - (st ? swPill + 12 : 8)) - hx);
          var clippedActor = actorText.slice(0, 18);
          while (clippedActor.length > 1 && state.measure(clippedActor, 10, false) > maxActorW) {
            clippedActor = clippedActor.slice(0, -1);
          }
          if (clippedActor.length < actorText.length && clippedActor.length > 2) {
            clippedActor = clippedActor.slice(0, -1).trimEnd() + "…";
          }
          if (maxActorW >= 18) {
            body += '<text x="' + hx + '" y="' + (py + 17) + '" font-family="' + FONT + '" font-size="10" font-weight="650" fill="' + color + '">' + esc(clippedActor) + "</text>";
          }
        }
        if (st) {
          body += '<rect x="' + (px + pw - swPill - 7) + '" y="' + (py + 5.5) + '" width="' + swPill + '" height="15" rx="7.5" fill="' + color + '" fill-opacity="' + (panel.status === "hidden" ? "0.08" : "0.22") +
            '" stroke="' + color + '" stroke-opacity="' + (panel.status === "hidden" ? "0.78" : "0.55") + '" stroke-width="' + (panel.status === "hidden" ? "1.1" : "0.8") + '"' + (panel.status === "hidden" ? ' stroke-dasharray="3 2"' : "") + "/>";
          body += '<text x="' + (px + pw - swPill / 2 - 7).toFixed(1) + '" y="' + (py + 16) + '" text-anchor="middle" font-family="' + FONT +
            '" font-size="8.8" font-weight="650" fill="' + color + '">' + esc(st.text) + "</text>";
        }
      } else {
        body += '<rect x="' + (px + 10) + '" y="' + (py + 1) + '" width="' + Math.max(0, pw - 20) + '" height="4" rx="2" fill="' + color + '" fill-opacity="0.72"/>';
      }
      if (dualContrast) {
        if (panelIdx === 0) {
          var dyM = curY - 4;
          body += '<polygon data-contrast-marker="diamond" points="' + (px + 14) + "," + (dyM - 4.2) + " " + (px + 18.2) + "," + dyM + " " +
            (px + 14) + "," + (dyM + 4.2) + " " + (px + 9.8) + "," + dyM + '" fill="' + paperBg + '" stroke="' + color + '" stroke-width="1.5"/>';
        } else {
          body += '<circle data-contrast-marker="circle" cx="' + (px + 14) + '" cy="' + (curY - 4) + '" r="4.0" fill="' + color + '"/>';
        }
      }
      titleLines.forEach(function (line, i) {
        body += '<text x="' + titleX + '" y="' + (curY + i * 14) + '" font-family="' + FONT + '" font-size="11.5" font-weight="650" fill="' + state.ink + '">' + esc(line) + "</text>";
      });
      curY += titleLines.length * 14 + 4;
      if (speechLines.length) {
        var bh = speechLines.length * 13.5 + 12;
        body += '<rect x="' + (px + 9) + '" y="' + curY + '" width="' + (pw - 18) + '" height="' + bh +
          '" rx="8" fill="' + color + '" fill-opacity="0.08" stroke="' + color + '" stroke-opacity="0.28" stroke-width="0.9"/>';
        speechLines.forEach(function (line, i) {
          body += '<text x="' + (px + 16) + '" y="' + (curY + 14 + i * 13.5) + '" font-family="' + FONT + '" font-size="10.5" fill="' + state.ink + '">' + esc(line) + "</text>";
        });
        curY += bh + 7;
      }
      if (quoteLines.length) {
        var qh = quoteLines.length * 13;
        body += '<path d="M ' + (px + 11) + " " + (curY + 1) + " V " + (curY + qh) + '" stroke="' + color + '" stroke-opacity="0.55" stroke-width="2" stroke-linecap="round"/>';
        quoteLines.forEach(function (line, i) {
          body += '<text x="' + (px + 18) + '" y="' + (curY + 10 + i * 13) + '" font-family="Charter, Georgia, serif" font-style="italic" font-size="10" fill="' + state.inkSoft + '">' + esc(line) + "</text>";
        });
        curY += qh + 6;
      }
      return { body: body, height: Math.max(hasHeaderMeta ? 76 : 60, curY - py + 6), st: st, dualContrast: dualContrast };
    }

    if (layout === "timeline") {
      var railX = x0 + 62;
      var cardX = railX + 18;
      var cardW = Math.max(120, W - (cardX - x0));
      var cy = y0 + 4;
      var centers = [];
      panels.forEach(function (panel, idx) {
        var toneIdx = typeof panel.tone === "number" ? clamp(panel.tone, 0, 3) : (idx % 4);
        var color = state.tones[toneIdx];
        var rendered = renderPanelContent(panel, cardX, cy, cardW, toneIdx, color, idx);
        var midY = cy + 16;
        centers.push({ y: midY, color: color });
        if (panel.date) {
          frag += '<text x="' + (railX - 12) + '" y="' + (midY + 3.5) + '" text-anchor="end" font-family="' + FONT_MONO +
            '" font-size="10" font-weight="600" fill="' + color + '">' + esc(panel.date) + "</text>";
        }
        var op = rendered.st ? rendered.st.op : "1";
        var dash = rendered.st ? rendered.st.dash : "";
        frag += '<g data-panel-id="' + esc(panel.id) + '" data-tone="' + toneIdx + '" data-status="' + esc(panel.status || "") + '" opacity="' + op + '">';
        frag += '<rect x="' + cardX + '" y="' + cy + '" width="' + cardW + '" height="' + rendered.height + '" rx="10" fill="' + paperBg +
          '" stroke="' + color + '" stroke-opacity="0.45" stroke-width="1.2"' + dash + "/>";
        frag += rendered.body + "</g>";
        cy += rendered.height + 10;
      });
      if (centers.length > 1) {
        frag += '<line x1="' + railX + '" y1="' + centers[0].y + '" x2="' + railX + '" y2="' + centers[centers.length - 1].y +
          '" stroke="' + state.inkSoft + '" stroke-opacity="0.35" stroke-width="2"/>';
      }
      centers.forEach(function (c) {
        frag += '<circle cx="' + railX + '" cy="' + c.y + '" r="5.5" fill="' + c.color + '" stroke="' + paperBg + '" stroke-width="2"/>';
      });
      frag += "</g>";
      state.fragments.push(frag);
      state.y = cy + LINE_GAP;
      return;
    }

    // "split" and "strip": grid cards (strip adds chevron connectors between panels).
    var gap = layout === "strip" ? 16 : 10;
    var cols = panels.length <= 2 ? panels.length : (W >= 420 ? Math.min(3, panels.length) : 2);
    var pw = Math.floor((W - gap * (cols - 1)) / cols);
    var rowY = y0;
    for (var start = 0; start < panels.length; start += cols) {
      var slice = panels.slice(start, start + cols);
      var built = slice.map(function (panel, j) {
        var toneIdx = typeof panel.tone === "number" ? clamp(panel.tone, 0, 3) : ((start + j) % 4);
        var color = state.tones[toneIdx];
        var px = x0 + j * (pw + gap);
        var r = renderPanelContent(panel, px, rowY, pw, toneIdx, color, start + j);
        return { panel: panel, px: px, toneIdx: toneIdx, color: color, r: r, panelIdx: start + j };
      });
      var maxH = Math.max.apply(null, built.map(function (b) { return b.r.height; }));
      built.forEach(function (b, j) {
        var op = b.r.st ? b.r.st.op : "1";
        var dash = b.r.st ? b.r.st.dash : (b.r.dualContrast && b.panelIdx === 0 ? ' stroke-dasharray="5 3"' : "");
        var strokeW = (b.panel.status === "active" || b.panel.status === "revealed") ? "1.6"
          : (b.panel.status === "hidden" ? "1.45" : (b.r.dualContrast && b.panelIdx === 1 ? "1.45" : "1.1"));
        frag += '<g data-panel-id="' + esc(b.panel.id) + '" data-tone="' + b.toneIdx + '" data-status="' + esc(b.panel.status || "") + '" opacity="' + op + '">';
        frag += '<rect x="' + b.px + '" y="' + rowY + '" width="' + pw + '" height="' + maxH + '" rx="10" fill="' + paperBg +
          '" stroke="' + b.color + '" stroke-opacity="' + (b.panel.status === "active" || b.panel.status === "revealed" ? "0.78" : (b.panel.status === "hidden" ? "0.72" : (b.r.dualContrast ? "0.68" : "0.42"))) +
          '" stroke-width="' + strokeW + '"' + dash + "/>";
        if (b.panel.status === "hidden") {
          frag += '<rect x="' + (b.px + 1) + '" y="' + (rowY + 1) + '" width="' + Math.max(0, pw - 2) + '" height="' + Math.max(0, maxH - 2) +
            '" rx="9" fill="' + state.inkSoft + '" fill-opacity="0.06" pointer-events="none"/>';
        }
        frag += b.r.body + "</g>";
        if (layout === "strip" && j < built.length - 1) {
          var cx = b.px + pw + gap / 2;
          var cy = rowY + maxH / 2;
          frag += '<path class="hc-sb-chevron" d="M ' + (cx - 3.5).toFixed(1) + " " + (cy - 5).toFixed(1) + " L " + (cx + 2.5).toFixed(1) + " " + cy.toFixed(1) +
            " L " + (cx - 3.5).toFixed(1) + " " + (cy + 5).toFixed(1) + '" fill="none" stroke="' + state.inkSoft + '" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>';
        }
      });
      rowY += maxH + 10;
    }
    frag += "</g>";
    state.fragments.push(frag);
    state.y = rowY + LINE_GAP;
  }

  function measureLesson(lesson, view, options) {
    options = options || {};
    var cardWidth = options.cardWidth || CARD_WIDTH;
    var measure = options.measure || defaultMeasure;
    var captionSize = options.editorial ? roleSize(measure, "explanation", 17.3) : 13.5;
    var beatSizes = [];
    var controlH = 0;
    (lesson.beats || []).forEach(function (beat) {
      var rendered = renderBeatSvg(beat, view, { measure: measure, cardWidth: cardWidth, tones: options.tones, editorial: options.editorial });
      var captionLines = options.editorial
        ? wrapRoleText(beat.caption || "", cardWidth - 28, measure, "explanation").length
        : wrapText(beat.caption || "", cardWidth - 28, captionSize, measure).length;
      var inter = beat.interaction;
      var ctrl = 0;
      if (inter) ctrl = interactionHeight(inter);
      beatSizes.push({
        id: beat.id,
        width: cardWidth,
        height: 10 + captionLines * 18 + rendered.height + ctrl + 6
      });
    });
    var total = beatSizes.reduce(function (acc, b) { return acc + b.height; }, 0) + 46; // header
    var expandable = lesson.expandable || [];
    if (expandable.length) total += 30;
    return { beats: beatSizes, width: cardWidth, height: Math.max(total, 90) };
  }

  function interactionHeight(inter) {
    switch (inter.kind) {
      case "select": return 34 + Math.ceil((inter.options || []).length / 3) * 24;
      case "step": return 34;
      case "drag": return 56 + ((inter.readouts || []).length ? 22 : 0);
      case "value": return 34 + (inter.readouts || []).length ? 22 : 0;
      default: return 0;
    }
  }

  /* ------------------------------------------------------------------ */
  /* DOM layer                                                           */
  /* ------------------------------------------------------------------ */

  var RECOVERY_HINT = "That explanation didn't finish. Circle the part again or ask a question.";

  // Fit a single drawing in a locally verified margin, near the actual crop.
  // An OCR-free rectangle on its own is insufficient (photos, charts, etc.).
  // maxDist caps how far the drawing may drift from the anchor (default:
  // half the anchor's long side + 280); pass Infinity to allow any verified
  // margin — tiny selections deserve a distant clear area over no drawing.
  function inkPlacement(surface, width, height, obstacles, origin, maxDist) {
    if (!surface || !surface.anchor || !Array.isArray(surface.zones)) return null;
    var a = surface.anchor, best = null, distance = Infinity;
    var cx = a.x + a.w / 2, cy = a.y + a.h / 2;
    var gap = 22;
    var limit = maxDist === undefined ? Math.max(a.w, a.h) / 2 + 280 : maxDist;
    var blocked = [a].concat(obstacles || []);
    surface.zones.forEach(function (z) {
      if (!["dark","light"].includes(z.tone) || z.w < width + 8 || z.h < height + 8) return;
      var left = z.x + 4, right = z.x + z.w - width - 4;
      var top = z.y + 4, bottom = z.y + z.h - height - 4;
      if (left > right || top > bottom) return;
      var x = clamp(cx - width/2, left, right);
      var y = clamp(cy - height/3, top, bottom);
      var candidates = [[a.x+a.w+gap,y], [x,a.y+a.h+gap], [a.x-gap-width,y], [x,a.y-gap-height]];
      // Keep navigation under the pointer when switching to a shorter step.
      if (origin) candidates.unshift([origin.x, origin.bottom - height]);
      candidates.forEach(function (point) {
        var px = clamp(point[0],left,right), py = clamp(point[1],top,bottom);
        if (blocked.some(r => px < r.x+r.w+8 && px+width+8 > r.x &&
            py < r.y+r.h+8 && py+height+8 > r.y)) return;
        var dx = cx - clamp(cx,px,px+width), dy = cy - clamp(cy,py,py+height);
        var d = Math.hypot(dx,dy);
        if (d > limit) return;
        if (origin) d += Math.hypot(origin.x - px, origin.bottom - py - height);
        if (d >= distance) return;
        distance = d;
        best = { x: Math.round(px), y: Math.round(py), tone: z.tone };
      });
    });
    return best;
  }

  // Tallest ink-card height (≤ contentH) a verified free-region zone can hold
  // at this board width. When a composed focused beat outgrows the free
  // region, the card grows to this height and scrolls the remainder — it
  // never needs to sit at the opening's small footprint with its marks below
  // the window.
  function inkHeightCap(surface, width, contentH) {
    var cap = 0;
    var zones = surface && Array.isArray(surface.zones) ? surface.zones : [];
    zones.forEach(function (z) {
      if (!z || (z.tone !== "dark" && z.tone !== "light")) return;
      if (!(z.w >= width + 8) || !(z.h > 8)) return;
      var room = Math.min(contentH, z.h - 8);
      if (room > cap) cap = room;
    });
    return cap;
  }

  // Try candidate board sizes in preference order, near the anchor first;
  // if none fits nearby, retry every size without the distance cap before
  // giving up to the panel. sizes: [{width, height}] largest first.
  function chooseInkPlacement(surface, sizes, obstacles, origin) {
    var diag = { tried: [], chosen: null };
    for (var pass = 0; pass < 2; pass++) {
      var maxDist = pass === 0 ? undefined : Infinity;
      for (var i = 0; i < sizes.length; i++) {
        var s = sizes[i];
        var pos = inkPlacement(surface, s.width, s.height, obstacles, origin, maxDist);
        diag.tried.push({ width: s.width, height: s.height, pass: pass, ok: !!pos });
        if (pos) {
          diag.chosen = { width: s.width, height: s.height, x: pos.x, y: pos.y, tone: pos.tone, pass: pass };
          return { x: pos.x, y: pos.y, tone: pos.tone, width: s.width, height: s.height, pass: pass, diag: diag };
        }
      }
    }
    return { diag: diag };
  }

  // In-place SVG patching: when a paint only moves marks (a drag, a setting
  // change), the live SVG objects stay mounted and only the attributes and
  // text that changed are written — at most once per frame, since paints are
  // already coalesced on requestAnimationFrame. A structural change (marks
  // added or removed) falls back to a full replace.
  function svgNodeShape(el) {
    var out = String(el.tagName).toLowerCase() + "|" + (el.getAttribute("class") || "");
    var attrs = el.attributes || [];
    for (var i = 0; i < attrs.length; i++) {
      if (attrs[i].name.indexOf("data-") === 0) out += "|" + attrs[i].name + "=" + attrs[i].value;
    }
    return out;
  }

  function svgSameShape(a, b) {
    if (svgNodeShape(a) !== svgNodeShape(b)) return false;
    var ac = a.childNodes, bc = b.childNodes;
    if (ac.length !== bc.length) return false;
    for (var i = 0; i < ac.length; i++) {
      if (ac[i].nodeType !== bc[i].nodeType) return false;
      if (ac[i].nodeType === 1 && !svgSameShape(ac[i], bc[i])) return false;
    }
    return true;
  }

  function flashChangedMark(el, reduced) {
    if (reduced || !el || typeof el.animate !== "function") return;
    try {
      el.animate([{ opacity: 0.35 }, { opacity: 1 }], { duration: 150, easing: "ease-out" });
    } catch (_e) {}
  }

  function patchSvgTree(live, next, reduced, quiet) {
    var attrs = next.attributes || [];
    for (var i = 0; i < attrs.length; i++) {
      var name = attrs[i].name, value = attrs[i].value;
      if (live.getAttribute(name) === value) continue;
      live.setAttribute(name, value);
      // A moved path (wire, curve, guide) eases in; reversible mid-flight
      // because the next paint patches the same live object again.
      if (name === "d" && !quiet) flashChangedMark(live, reduced);
    }
    var liveAttrs = live.attributes || [];
    for (var j = liveAttrs.length - 1; j >= 0; j--) {
      if (!next.hasAttribute(liveAttrs[j].name)) live.removeAttribute(liveAttrs[j].name);
    }
    var lc = live.childNodes, nc = next.childNodes;
    for (var k = 0; k < nc.length; k++) {
      if (nc[k].nodeType === 3) {
        if (lc[k].textContent !== nc[k].textContent) lc[k].textContent = nc[k].textContent;
      } else if (nc[k].nodeType === 1) {
        patchSvgTree(lc[k], nc[k], reduced, quiet);
      }
    }
  }

  function isBeatVisibleForTier(beat, filterTier) {
    if (!beat || !beat.depth_tier) return true;
    var tier = filterTier || "mechanism";
    if (tier === "formal") return true;
    if (tier === "intuition") return beat.depth_tier === "intuition";
    return beat.depth_tier === "intuition" || beat.depth_tier === "mechanism";
  }

  function createLessonCanvas(host, adapters) {
    var ad = adapters || {};
    var doc = host && host.ownerDocument ? host.ownerDocument : document;
    var state = createLessonState();
    var root = doc.createElement("div");
    root.className = "hc-lesson-root";
    root.setAttribute("data-hc-lesson-root", "true");
    if (host) host.appendChild(root);
    var card = null;
    var cardBeatEls = {};
    var rafPending = false;
    var disposed = false;
    // Unified motion loop state (animated plots + live particle physics).
    var animPlaying = true;
    var animTime = 0;
    var motionRafId = null;
    var motionLastTs = 0;
    var particleSims = {};
    var beatRenderSpecs = {};

    function prefersReducedMotion() {
      if (typeof ad.prefersReducedMotion === "function") {
        try { if (ad.prefersReducedMotion()) return true; } catch (_e) {}
      }
      if (root && root.getAttribute) {
        var env = root.getAttribute("data-reduced-motion");
        if (env === "true") return true;
      }
      return false;
    }

    function realMeasure() {
      // Measure real text with a 2D canvas so layout uses actual metrics.
      try {
        var canvas = doc.createElement("canvas");
        var ctx = canvas.getContext("2d");
        return function (text, size, mono) {
          ctx.font = (mono ? "500 " : "400 ") + size + "px " + (mono ? FONT_MONO : FONT);
          return Math.ceil(ctx.measureText(String(text)).width);
        };
      } catch (_e) {
        return defaultMeasure;
      }
    }

    var measure = defaultMeasure;
    var handleDrag = null;
    var fontsHooked = false;

    function isEditorial() {
      try {
        if (typeof ad.isEditorial === "function") return !!ad.isEditorial();
        return !!ad.editorial;
      } catch (_e) { return false; }
    }

    // Editorial measurement: resolve each role's real computed font once
    // (Charter / STIX Two Math or their declared fallback) and measure with
    // that same font for DOM, SVG and layout.
    function createEditorialMeasure(ownerCard) {
      try {
        var canvas = doc.createElement("canvas");
        var ctx = canvas.getContext("2d");
        var win = doc.defaultView || (typeof window !== "undefined" ? window : null);
        if (!ctx || !win) return defaultMeasure;
        var oldHosts = ownerCard.querySelectorAll(".hc-probe-host");
        for (var hi = 0; hi < oldHosts.length; hi++) oldHosts[hi].remove();
        var host = doc.createElement("span");
        host.className = "hc-probe-host";
        host.setAttribute("aria-hidden", "true");
        host.style.cssText = "position:absolute;left:0;top:0;width:0;height:0;overflow:hidden;visibility:hidden;pointer-events:none;white-space:pre;";
        var probes = {};
        ["subject", "explanation", "prompt", "formula", "axis", "reading", "control", "legend", "ink"].forEach(function (role) {
          var s = doc.createElement("span");
          s.className = "hc-probe";
          s.setAttribute("data-role", role);
          s.textContent = "Mg";
          host.appendChild(s);
          probes[role] = s;
        });
        ownerCard.appendChild(host);
        function styleOf(role) {
          var probe = probes[role] || probes.ink;
          var cs = win.getComputedStyle(probe);
          return {
            style: cs.fontStyle || "normal",
            weight: cs.fontWeight || "400",
            family: cs.fontFamily || "serif",
            size: parseFloat(cs.fontSize) || 16,
            spacing: parseFloat(cs.letterSpacing) || 0
          };
        }
        function m(text, size, mono, role) {
          var f = styleOf(role || "ink");
          var px = (typeof size === "number" && size > 0 && isFinite(size)) ? size : f.size;
          ctx.font = f.style + " " + f.weight + " " + px + "px " + f.family;
          var str = String(text);
          var w = ctx.measureText(str).width;
          if (f.spacing) w += f.spacing * str.length;
          return Math.ceil(w);
        }
        m.roleSize = function (role) { return styleOf(role).size; };
        m.__card = ownerCard;
        return m;
      } catch (_e) {
        return defaultMeasure;
      }
    }

    function cancelHandleDrag() {
      if (!handleDrag) return;
      var win = doc.defaultView || (typeof window !== "undefined" ? window : null);
      if (win) {
        win.removeEventListener("pointermove", onHandleMove, true);
        win.removeEventListener("pointerup", onHandleEnd, true);
        win.removeEventListener("pointercancel", onHandleEnd, true);
      }
      handleDrag = null;
    }

    function handleSvgPoint(ev) {
      if (!handleDrag) return null;
      var svg = handleDrag.vis ? handleDrag.vis.querySelector("svg") : null;
      if (!svg || typeof svg.getScreenCTM !== "function") return null;
      var ctm = svg.getScreenCTM();
      if (!ctm) return null;
      var inv;
      try { inv = ctm.inverse(); } catch (_e) { return null; }
      var x, y;
      if (typeof svg.createSVGPoint === "function") {
        var pt = svg.createSVGPoint();
        pt.x = ev.clientX;
        pt.y = ev.clientY;
        var mapped = pt.matrixTransform(inv);
        x = mapped.x; y = mapped.y;
      } else {
        x = inv.a * ev.clientX + inv.c * ev.clientY + inv.e;
        y = inv.b * ev.clientX + inv.d * ev.clientY + inv.f;
      }
      return { x: x, y: y };
    }

    function onHandleMove(ev) {
      if (!handleDrag) return;
      if (handleDrag.pointerId !== undefined && ev.pointerId !== undefined && ev.pointerId !== handleDrag.pointerId) return;
      var ls = activeLesson(state);
      // A gesture belongs to the lesson it started on: a new lesson arriving
      // mid-drag must never be steered by the old pointer.
      if (!ls || ls.lessonId !== handleDrag.lessonId) { cancelHandleDrag(); return; }
      var axis = handleDrag.axis || "x";
      // Re-read the live handle mapping: a revision or re-measure can change
      // the plot transform while the pointer is still down.
      var live = handleDrag.vis
        ? (handleDrag.vis.querySelector('[data-hc-handle][data-hc-axis="' + axis + '"]') || handleDrag.vis.querySelector("[data-hc-handle]"))
        : null;
      if (live) {
        var lv0 = parseFloat(live.getAttribute(axis === "y" ? "data-hc-plot-y0" : "data-hc-plot-x0"));
        var lv1 = parseFloat(live.getAttribute(axis === "y" ? "data-hc-plot-y1" : "data-hc-plot-x1"));
        var lmin = parseFloat(live.getAttribute("data-hc-plot-min"));
        var lmax = parseFloat(live.getAttribute("data-hc-plot-max"));
        var lstep = parseFloat(live.getAttribute("data-hc-plot-step"));
        if (isFinite(lv0) && isFinite(lv1) && isFinite(lmin) && isFinite(lmax)) {
          handleDrag.v0 = lv0; handleDrag.v1 = lv1; handleDrag.min = lmin; handleDrag.max = lmax;
          handleDrag.step = isFinite(lstep) ? lstep : 0;
        }
      }
      var p = handleSvgPoint(ev);
      if (!p) return;
      var span = handleDrag.v1 - handleDrag.v0;
      if (Math.abs(span) < 1e-6) return;
      var coord = axis === "y" ? p.y : p.x;
      var raw = handleDrag.min + ((coord - handleDrag.v0) / span) * (handleDrag.max - handleDrag.min);
      if (!isFinite(raw)) return;
      // Same snap rule as the reducer (relative to min) so pointer drags,
      // keys and the range fallback always land on identical values.
      var step = handleDrag.step;
      if (step > 0) {
        var snapped = snapToStep(raw, handleDrag.min, handleDrag.max, step);
        if (ls.params[handleDrag.param] === snapped) return;
      }
      dispatch({ type: "param", lessonId: ls.lessonId, interactionId: handleDrag.interactionId, param: handleDrag.param, value: raw });
    }

    function onHandleEnd(ev) {
      if (!handleDrag) return;
      if (handleDrag.pointerId !== undefined && ev && ev.pointerId !== undefined && ev.pointerId !== handleDrag.pointerId) return;
      var active = doc.activeElement;
      cancelHandleDrag();
      if (active && active.closest && active.closest("[data-hc-handle]")) {
        try { active.focus({ preventScroll: true }); } catch (_e) {}
      }
    }

    // First touch settles any running reveal at its finished state: the
    // drawing must follow the pointer immediately, never mid-animation.
    function settleReveal() {
      if (!card || card.getAttribute("data-animating") !== "true") return;
      card.setAttribute("data-finish-reveal", "true");
      card.classList.add("is-settled");
      card.querySelectorAll(".hc-lesson-beat.is-new").forEach(function (b) {
        b.classList.remove("is-new");
        b.classList.add("is-settled");
      });
    }

    function handleKeydown(ev) {
      var target = ev.target;
      var h = target && target.closest ? target.closest("[data-hc-handle]") : null;
      if (!h) return;
      var keys = ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"];
      if (keys.indexOf(ev.key) < 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      settleReveal();
      var ls = activeLesson(state);
      if (!ls) return;
      var interId = h.getAttribute("data-hc-interaction");
      var param = h.getAttribute("data-hc-param");
      var inter = null;
      (ls.lesson.beats || []).forEach(function (beat) {
        if (beat.interaction && beat.interaction.id === interId) inter = beat.interaction;
      });
      if (!inter || inter.kind !== "drag" || inter.param !== param) return;
      var cur = ls.params[param];
      if (typeof cur !== "number" || !isFinite(cur)) cur = inter.min;
      var next;
      if (ev.key === "Home") next = inter.min;
      else if (ev.key === "End") next = inter.max;
      else if (ev.key === "ArrowLeft" || ev.key === "ArrowDown") next = cur - inter.step;
      else if (ev.key === "ArrowRight" || ev.key === "ArrowUp") next = cur + inter.step;
      else if (ev.key === "PageDown") next = cur - inter.step * 10;
      else next = cur + inter.step * 10;
      dispatch({ type: "param", lessonId: ls.lessonId, interactionId: interId, param: param, value: next });
    }

    function handlePointerDown(ev) {
      var target = ev.target;
      var h = target && target.closest ? target.closest("[data-hc-handle]") : null;
      if (!h) return;
      ev.preventDefault();
      ev.stopPropagation();
      settleReveal();
      var svgEl = h.ownerSVGElement || (h.tagName && String(h.tagName).toLowerCase() === "svg" ? h : null);
      var vis = svgEl && svgEl.parentNode ? svgEl.parentNode : null;
      var axis = h.getAttribute("data-hc-axis") || "x";
      var v0 = parseFloat(h.getAttribute(axis === "y" ? "data-hc-plot-y0" : "data-hc-plot-x0"));
      var v1 = parseFloat(h.getAttribute(axis === "y" ? "data-hc-plot-y1" : "data-hc-plot-x1"));
      var min = parseFloat(h.getAttribute("data-hc-plot-min"));
      var max = parseFloat(h.getAttribute("data-hc-plot-max"));
      var step = parseFloat(h.getAttribute("data-hc-plot-step"));
      if (!isFinite(v0) || !isFinite(v1) || !isFinite(min) || !isFinite(max)) return;
      cancelHandleDrag();
      handleDrag = {
        pointerId: ev.pointerId,
        lessonId: state.activeLessonId,
        interactionId: h.getAttribute("data-hc-interaction"),
        param: h.getAttribute("data-hc-param"),
        axis: axis,
        v0: v0, v1: v1, min: min, max: max, step: isFinite(step) ? step : 0,
        vis: vis
      };
      try { if (h.setPointerCapture) h.setPointerCapture(ev.pointerId); } catch (_e) {}
      var win = doc.defaultView || (typeof window !== "undefined" ? window : null);
      if (win) {
        win.addEventListener("pointermove", onHandleMove, true);
        win.addEventListener("pointerup", onHandleEnd, true);
        win.addEventListener("pointercancel", onHandleEnd, true);
      }
      onHandleMove(ev);
    }

    function bindHandleEvents(vis) {
      if (!vis || vis.__hcHandleBound) return;
      vis.__hcHandleBound = true;
      vis.addEventListener("pointerdown", handlePointerDown);
      vis.addEventListener("keydown", handleKeydown);
    }

    function stopMotionLoop() {
      if (motionRafId !== null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(motionRafId);
      }
      motionRafId = null;
      motionLastTs = 0;
    }

    function syncParticleSim(beatId, vis) {
      var group = vis.querySelector("[data-particles-id]");
      if (!group) {
        delete particleSims[beatId];
        return;
      }
      var pid = group.getAttribute("data-particles-id") || "";
      var boundsRaw = group.getAttribute("data-comp-bounds") || "[]";
      var poresRaw = group.getAttribute("data-pore-ys") || "[]";
      var membX = parseFloat(group.getAttribute("data-membrane-x"));
      var membStyle = group.getAttribute("data-membrane-style") || "";
      // Particles may be circles (crossing species, e.g. water) or rounded
      // squares (blocked species, e.g. solute, in Quick Explain mode); both
      // carry the same data-* coordinates contract.
      var marks = Array.from(group.querySelectorAll(".hc-particle"));
      var sig = pid + "|" + boundsRaw + "|" + marks.map(function (c) {
        return c.getAttribute("data-particle-species") + ":" + c.getAttribute("data-compartment") + ":" + c.getAttribute("data-speed");
      }).join(",");
      if (particleSims[beatId] && particleSims[beatId].sig === sig && particleSims[beatId].particles.length === marks.length) {
        particleSims[beatId].group = group;
        particleSims[beatId].particles.forEach(function (p, i) { p.el = marks[i]; });
        return;
      }
      var compBounds = [];
      var poreYs = [];
      try { compBounds = JSON.parse(boundsRaw); } catch (_e) {}
      try { poreYs = JSON.parse(poresRaw); } catch (_e) {}
      var rng = seededRng(beatId + ":" + pid);
      var particles = marks.map(function (el) {
        var cid = el.getAttribute("data-compartment") || "";
        var compIdx = compBounds.findIndex(function (b) { return b.id === cid; });
        if (compIdx < 0) compIdx = 0;
        var b = compBounds[compIdx] || { x: 0, y: 0, w: 120, h: 100 };
        var r = parseFloat(el.getAttribute("data-r")) || 4;
        var speed = Math.max(0, parseFloat(el.getAttribute("data-speed")) || 1);
        var ang = rng() * TWO_PI;
        var vel = 22 + speed * 26;
        var isRect = String(el.tagName).toLowerCase() === "rect";
        var px = isRect
          ? ((parseFloat(el.getAttribute("x")) || 0) + r)
          : parseFloat(el.getAttribute("cx"));
        var py = isRect
          ? ((parseFloat(el.getAttribute("y")) || 0) + r)
          : parseFloat(el.getAttribute("cy"));
        return {
          el: el,
          isRect: isRect,
          species: el.getAttribute("data-particle-species") || "",
          compIdx: compIdx,
          x: (typeof px === "number" && isFinite(px)) ? px : (b.x + b.w / 2),
          y: (typeof py === "number" && isFinite(py)) ? py : (b.y + b.h / 2),
          vx: Math.cos(ang) * vel,
          vy: Math.sin(ang) * vel,
          r: r,
          crosses: el.getAttribute("data-crosses") === "true"
        };
      });
      particleSims[beatId] = {
        sig: sig,
        group: group,
        compBounds: compBounds,
        poreYs: poreYs,
        membraneX: isFinite(membX) ? membX : null,
        membraneStyle: membStyle,
        particles: particles
      };
    }

    function stepParticles(dtSec) {
      Object.keys(particleSims).forEach(function (beatId) {
        var sim = particleSims[beatId];
        var beatEl = cardBeatEls[beatId];
        if (!sim || !beatEl || beatEl.hidden || !sim.group || !sim.group.isConnected) return;
        var comps = sim.compBounds;
        if (!comps.length) return;
        var list = sim.particles;
        var twoComps = comps.length === 2;
        var hasPores = twoComps && (sim.membraneStyle === "open" || sim.poreYs.length > 0);
        for (var i = 0; i < list.length; i++) {
          var p = list[i];
          var b = comps[p.compIdx] || comps[0];
          var pad = Math.min(Math.min(b.w, b.h) / 2 - 2, p.r + 2);
          var minX = b.x + pad, maxX = b.x + b.w - pad;
          var minY = b.y + pad, maxY = b.y + b.h - pad;
          p.x += p.vx * dtSec;
          p.y += p.vy * dtSec;
          if (p.y < minY) { p.y = minY; p.vy = Math.abs(p.vy); }
          else if (p.y > maxY) { p.y = maxY; p.vy = -Math.abs(p.vy); }

          var hitMembrane = (p.compIdx === 0 && p.x > maxX) || (p.compIdx === 1 && p.x < minX);
          if (hitMembrane && twoComps && hasPores && p.crosses && sim.membraneStyle !== "solid") {
            var nearPore = sim.membraneStyle === "open" || sim.poreYs.some(function (py) {
              return Math.abs(p.y - py) < 9;
            });
            if (nearPore) {
              // Paired exchange keeps compartment counts 100% honest while
              // visibly moving crossing species through pores.
              var otherIdx = p.compIdx === 0 ? 1 : 0;
              var partner = null;
              for (var j = 0; j < list.length; j++) {
                if (j !== i && list[j].species === p.species && list[j].compIdx === otherIdx && list[j].crosses) {
                  partner = list[j];
                  break;
                }
              }
              if (partner) {
                var ob = comps[otherIdx];
                var pySwap = p.y;
                p.compIdx = otherIdx;
                p.x = otherIdx === 1 ? (ob.x + pad + 1) : (ob.x + ob.w - pad - 1);
                p.vx = otherIdx === 1 ? Math.abs(p.vx) : -Math.abs(p.vx);
                partner.compIdx = otherIdx === 0 ? 1 : 0;
                var pb = comps[partner.compIdx];
                partner.x = partner.compIdx === 1 ? (pb.x + pad + 1) : (pb.x + pb.w - pad - 1);
                partner.y = clamp(pySwap, pb.y + pad, pb.y + pb.h - pad);
                partner.vx = partner.compIdx === 1 ? Math.abs(partner.vx) : -Math.abs(partner.vx);
                continue;
              }
            }
          }
          if (p.x < minX) { p.x = minX; p.vx = Math.abs(p.vx); }
          else if (p.x > maxX) { p.x = maxX; p.vx = -Math.abs(p.vx); }
        }
        for (var k = 0; k < list.length; k++) {
          var pt = list[k];
          if (pt.el) {
            if (pt.isRect) {
              pt.el.setAttribute("x", (pt.x - pt.r).toFixed(1));
              pt.el.setAttribute("y", (pt.y - pt.r).toFixed(1));
            } else {
              pt.el.setAttribute("cx", pt.x.toFixed(1));
              pt.el.setAttribute("cy", pt.y.toFixed(1));
            }
          }
        }
      });
    }

    function stepAnimatedPlots() {
      var ls = activeLesson(state);
      if (!ls || !card) return;
      var view = computeView(ls);
      Object.keys(beatRenderSpecs).forEach(function (beatId) {
        var spec = beatRenderSpecs[beatId];
        var beatEl = cardBeatEls[beatId];
        if (!spec || !spec.animated || !beatEl || beatEl.hidden) return;
        var vis = beatEl.querySelector(".hc-lesson-visual");
        var liveSvg = vis ? vis.querySelector("svg") : null;
        if (!vis || !liveSvg) return;
        var rendered = renderBeatSvg(spec.renderBeat, view, Object.assign({}, spec.options, { t: animTime }));
        var tmp = doc.createElement("div");
        tmp.innerHTML = rendered.svg;
        var nextSvg = tmp.firstElementChild;
        if (nextSvg && svgSameShape(liveSvg, nextSvg)) {
          patchSvgTree(liveSvg, nextSvg, false, true);
          vis.lastSvg = rendered.svg;
        }
      });
    }

    function needsMotionLoop() {
      if (disposed || prefersReducedMotion()) return false;
      var hasAnim = animPlaying && Object.keys(beatRenderSpecs).some(function (id) {
        return beatRenderSpecs[id].animated && cardBeatEls[id] && !cardBeatEls[id].hidden;
      });
      var hasParts = Object.keys(particleSims).some(function (id) {
        return cardBeatEls[id] && !cardBeatEls[id].hidden && particleSims[id].particles.length > 0;
      });
      return hasAnim || hasParts;
    }

    function ensureMotionLoop() {
      if (!needsMotionLoop()) {
        stopMotionLoop();
        return;
      }
      if (motionRafId !== null || typeof requestAnimationFrame !== "function") return;
      motionLastTs = 0;
      function tick(ts) {
        motionRafId = null;
        if (!needsMotionLoop()) { motionLastTs = 0; return; }
        var dtMs = motionLastTs ? Math.min(64, Math.max(0, ts - motionLastTs)) : 16;
        motionLastTs = ts;
        if (animPlaying && Object.keys(beatRenderSpecs).some(function (id) {
          return beatRenderSpecs[id].animated && cardBeatEls[id] && !cardBeatEls[id].hidden;
        })) {
          animTime = (animTime + (dtMs / ANIM_CYCLE_MS) * TWO_PI) % TWO_PI;
          stepAnimatedPlots();
        }
        stepParticles(dtMs / 1000);
        motionRafId = requestAnimationFrame(tick);
      }
      motionRafId = requestAnimationFrame(tick);
    }

    function bindIllustrationEvents(vis, beatId) {
      if (!vis || vis.__hcIllBound) return;
      vis.__hcIllBound = true;
      function syncPins(illId, activeId, previewId) {
        var detailBar = vis.querySelector(".hc-ill-detail");
        var chosenId = previewId !== undefined && previewId !== null ? previewId : activeId;
        var chosenPin = null;
        vis.querySelectorAll('.hc-ill-pin[data-ill-id="' + illId + '"]').forEach(function (pin) {
          var rid = pin.getAttribute("data-region-id");
          var isAct = !!chosenId && rid === chosenId;
          pin.setAttribute("aria-pressed", String(!!activeId && rid === activeId));
          pin.classList.toggle("is-active", isAct);
          pin.classList.toggle("is-dim", !!chosenId && !isAct);
          if (isAct) chosenPin = pin;
        });
        vis.querySelectorAll('.hc-ill[data-ill-id="' + illId + '"]').forEach(function (container) {
          if (chosenId) container.setAttribute("data-active-region", chosenId);
          else container.removeAttribute("data-active-region");
          container.querySelectorAll(".hc-art-shape[data-art-region]").forEach(function (shEl) {
            var sr = shEl.getAttribute("data-art-region");
            shEl.classList.toggle("is-art-spot", !!chosenId && sr === chosenId);
            shEl.classList.toggle("is-art-dim", !!chosenId && sr !== chosenId);
          });
        });
        if (chosenPin) {
          var lbl = chosenPin.getAttribute("data-region-label") || "";
          var detail = chosenPin.getAttribute("data-region-detail") || "";
          var toneVal = chosenPin.getAttribute("data-tone") || "0";
          if (!detailBar) {
            detailBar = doc.createElement("div");
            detailBar.className = "hc-ill-detail";
            detailBar.setAttribute("role", "region");
            vis.appendChild(detailBar);
          }
          detailBar.setAttribute("data-tone", toneVal);
          detailBar.hidden = false;
          detailBar.innerHTML = "";
          var strong = doc.createElement("strong");
          strong.textContent = lbl;
          detailBar.appendChild(strong);
          if (detail) {
            var span = doc.createElement("span");
            span.textContent = " — " + detail;
            detailBar.appendChild(span);
          }
        } else if (detailBar) {
          detailBar.hidden = true;
        }
      }
      vis.__hcSyncPins = syncPins;
      function handlePinActivate(ev) {
        var pin = ev.target && ev.target.closest ? ev.target.closest("[data-region-id]") : null;
        if (!pin) return;
        if (ev.type === "keydown" && ev.key !== "Enter" && ev.key !== " ") return;
        ev.preventDefault();
        ev.stopPropagation();
        var ls = activeLesson(state);
        if (!ls) return;
        if (!ls.activeRegions) ls.activeRegions = {};
        var illId = pin.getAttribute("data-ill-id") || "";
        var rid = pin.getAttribute("data-region-id");
        var next = ls.activeRegions[illId] === rid ? null : rid;
        ls.activeRegions[illId] = next;
        syncPins(illId, next, null);
      }
      vis.addEventListener("click", handlePinActivate);
      vis.addEventListener("keydown", handlePinActivate);
      vis.addEventListener("pointerover", function (ev) {
        var pin = ev.target && ev.target.closest ? ev.target.closest("[data-region-id]") : null;
        if (!pin) return;
        var ls = activeLesson(state);
        var illId = pin.getAttribute("data-ill-id") || "";
        var act = ls && ls.activeRegions ? ls.activeRegions[illId] : null;
        syncPins(illId, act, pin.getAttribute("data-region-id"));
      });
      vis.addEventListener("pointerout", function (ev) {
        var pin = ev.target && ev.target.closest ? ev.target.closest("[data-region-id]") : null;
        if (!pin) return;
        var ls = activeLesson(state);
        var illId = pin.getAttribute("data-ill-id") || "";
        var act = ls && ls.activeRegions ? ls.activeRegions[illId] : null;
        syncPins(illId, act, null);
      });
      void beatId;
    }

    function acceptAsset(assetEvent) {
      if (disposed || !assetEvent || typeof assetEvent !== "object") {
        return { accepted: false, reason: "disposed" };
      }
      var res = applyLessonAsset(state, assetEvent);
      if (res.accepted) schedulePaint();
      return res;
    }

    function dispatch(action) {
      try {
        reduceLessonEvent(state, action);
      } catch (_e) { return; }
      if (typeof ad.onLocalInteraction === "function") {
        try { ad.onLocalInteraction({ lesson_id: state.activeLessonId, action: action.type }); } catch (_e) {}
      }
      schedulePaint();
    }

    // Quick Explain negotiation: the parent decides per update (per active
    // request). isQuickExplain may answer with a boolean or directly with a
    // composition ("picture"/"sentence"); quickComposition overrides and both
    // default to "picture". Without an isQuickExplain adapter quick mode is
    // never active, so the default presentation is byte-for-byte unchanged.
    function quickOptsFor(event) {
      if (typeof ad.isQuickExplain !== "function") return { quick: false, quickComposition: "picture" };
      var verdict = safeCall(ad.isQuickExplain, event);
      var comp = typeof ad.quickComposition === "function" ? safeCall(ad.quickComposition, event) : null;
      if (verdict === "sentence" || verdict === "picture") {
        return { quick: true, quickComposition: verdict };
      }
      if (comp === "sentence" || comp === "picture") {
        return { quick: !!verdict, quickComposition: comp };
      }
      return { quick: !!verdict, quickComposition: "picture" };
    }

    function accept(event) {
      if (disposed || !event || typeof event !== "object") return { accepted: false };
      var qo = quickOptsFor(event);
      var opts = {
        sourceIds: typeof ad.getSourceIds === "function" ? safeCall(ad.getSourceIds, event) : null,
        verifiedCrop: typeof ad.isVerifiedCrop === "function" ? !!safeCall(ad.isVerifiedCrop, event) : false,
        quick: qo.quick,
        quickComposition: qo.quickComposition,
        onRejected: function (info) {
          if (typeof ad.onRejected === "function") {
            try { ad.onRejected(info); } catch (_e) {}
          }
        }
      };
      var res = applyLessonUpdate(state, event, opts);
      if (res.accepted) {
        measure = isEditorial() ? defaultMeasure : realMeasure();
        if (isEditorial() && !fontsHooked && doc.fonts && doc.fonts.ready && typeof doc.fonts.ready.then === "function") {
          // Re-measure once local fonts are ready so layout uses final metrics.
          fontsHooked = true;
          doc.fonts.ready.then(function () {
            if (disposed) return;
            var ls = activeLesson(state);
            if (!ls) return;
            ls.measureDirty = true;
            schedulePaint();
          }).catch(function () {});
        }
        if (typeof ad.onLessonOwned === "function") {
          try { ad.onLessonOwned({ request_id: event.request_id, lesson_id: event.lesson_id }); } catch (_e) {}
        }
        if (res.final && typeof ad.onStatusChange === "function") {
          try { ad.onStatusChange({ lesson_id: event.lesson_id, phase: event.phase, final: true }); } catch (_e) {}
        }
        schedulePaint(true);
      }
      return res;
    }

    function safeCall(fn, ...args) {
      try { return fn(...args); } catch (_e) { return null; }
    }

    function schedulePaint(newBeat) {
      if (rafPending || disposed) return;
      rafPending = true;
      var run = function () {
        rafPending = false;
        if (!disposed) paint(newBeat);
      };
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
      else setTimeout(run, 16);
    }

    function paint() {
      var ls = activeLesson(state);
      if (!ls) { clearCard(); return; }
      var view = computeView(ls);
      var lesson = ls.lesson;
      if (!card) {
        card = doc.createElement("div");
        card.className = "hc-lesson-card";
        card.setAttribute("role", "region");
        card.addEventListener("click", function (ev) {
          // A click finishes the reveal instantly (skip-in animations).
          if (card.getAttribute("data-animating") === "true") {
            card.setAttribute("data-finish-reveal", "true");
            card.classList.add("is-settled");
          }
          if (ev.target && ev.target.closest && ev.target.closest("button,input")) return;
        }, true);
        function traceNode(event) {
          var node = event.target.closest("[data-node]");
          if (!node || (event.type === "keydown" && !["Enter", " "].includes(event.key))) return;
          event.preventDefault();
          var svg = node.ownerSVGElement;
          var active = node.getAttribute("aria-pressed") !== "true";
          var id = node.getAttribute("data-node");
          var connected = new Set([id]);
          svg.querySelectorAll("[data-from]").forEach(function (wire) {
            var from = wire.getAttribute("data-from"), to = wire.getAttribute("data-to");
            var hit = from === id || to === id;
            if (hit) { connected.add(from); connected.add(to); }
            wire.classList.toggle("hc-dim", active && !hit);
          });
          svg.querySelectorAll("[data-node]").forEach(function (item) {
            item.setAttribute("aria-pressed", String(active && item === node));
            item.classList.toggle("hc-dim", active && !connected.has(item.getAttribute("data-node")));
          });
        }
        card.addEventListener("click", traceNode);
        card.addEventListener("keydown", traceNode);
        // A manual scroll hands navigation back to the scroll position.
        function clearNavFocus() {
          var cur = activeLesson(state);
          if (cur && cur.navFocus !== undefined && cur.navFocus !== null) {
            cur.navFocus = null;
            schedulePaint();
          }
        }
        card.addEventListener("wheel", clearNavFocus, { passive: true });
        card.addEventListener("touchmove", clearNavFocus, { passive: true });
        card.addEventListener("keydown", function (ev) {
          if (["PageDown", "PageUp", "ArrowDown", "ArrowUp", "Home", "End"].indexOf(ev.key) < 0) return;
          if (ev.target && ev.target.closest && ev.target.closest("input,button,select,textarea,[role=slider]")) return;
          clearNavFocus();
        });
        // Quick Explain dismisses with Escape (the compact view keeps the
        // reader in flow; the full card keeps its existing behavior).
        card.addEventListener("keydown", function (ev) {
          if (ev.key !== "Escape" || ev.defaultPrevented) return;
          var cur = activeLesson(state);
          if (!quickLessonPlan(cur).active) return;
          if (typeof ad.onDismiss !== "function") return;
          ev.preventDefault();
          try { ad.onDismiss(); } catch (_e) {}
        });
        root.appendChild(card);
      }
      var editorial = isEditorial();
      if (editorial) {
        card.setAttribute("data-editorial", "true");
        if (!card.getAttribute("data-tone")) card.setAttribute("data-tone", "dark");
        if (!measure || measure.__card !== card || ls.measureDirty) {
          measure = createEditorialMeasure(card);
          ls.measureDirty = false;
          if (ls.inkStable) ls.inkWidth = 0; // re-measure the chosen width with final metrics
        }
      } else if (card.hasAttribute("data-editorial")) {
        card.removeAttribute("data-editorial");
        card.removeAttribute("data-tone");
      }
      var reduced = prefersReducedMotion();
      card.setAttribute("data-reduced-motion", reduced ? "true" : "false");
      card.classList.toggle("hc-reduced-motion", reduced);

      // Quick Explain plan: computed once per paint; every compact-view
      // decision below follows it. The default path is unchanged when
      // plan.active is false.
      var plan = quickLessonPlan(ls);
      if (plan.active) {
        card.setAttribute("data-quick", "true");
        card.setAttribute("data-quick-composition", plan.composition);
        card.setAttribute("aria-label", lesson.subject || "Quick explanation");
      } else {
        card.removeAttribute("data-quick");
        card.removeAttribute("data-quick-composition");
        // Only the ink path keeps a card-level aria-label (it re-sets it
        // below); the default panel has none, so quick must not leave one.
        card.removeAttribute("aria-label");
      }

      delete card.dataset.ink;
      card.querySelectorAll(".hc-lesson-beat[hidden]").forEach(step => { step.hidden = false; });
      // Header
      var header = ensureChild(card, "header", "hc-lesson-header");
      header.setAttribute("data-hc-drag", "lesson-card");
      var oldMode = card.querySelector(".hc-lesson-mode");
      if (oldMode) oldMode.remove();
      var oldClose = card.querySelector(".hc-lesson-close");
      if (oldClose) oldClose.remove();
      header.innerHTML = "";
      // Quick view: the selected phrase already names the topic on the page,
      // so the card never repeats the subject title.
      if (!plan.active) {
        var h1 = doc.createElement("div");
        h1.className = "hc-lesson-subject";
        h1.textContent = lesson.subject || "Explanation";
        if (editorial) h1.setAttribute("data-role", "subject");
        header.appendChild(h1);
      }
      if (lesson.depth) {
        var meta = doc.createElement("div");
        meta.className = "hc-lesson-meta";
        meta.textContent = ls.final ? (ls.phase === "partial" ? "Partial" : "") : "Drawing…";
        header.appendChild(meta);
      }

      if (ad.onDismiss) {
        var close = doc.createElement("button");
        close.className = "hc-lesson-close";
        close.type = "button";
        close.textContent = "\u00d7";
        close.setAttribute("aria-label", "Close lesson");
        close.addEventListener("click", ad.onDismiss);
        header.appendChild(close);
      }

      // Depth tier segmented filter (Intuition · Mechanism · Formal) if any beat carries depth_tier.
      var hasDepthTiers = (lesson.beats || []).some(function (b) { return !!b.depth_tier; });
      if (hasDepthTiers && !ls.depthTierFilter) ls.depthTierFilter = "mechanism";
      var oldTier = card.querySelector(".hc-depth-filter");
      if (hasDepthTiers && !plan.active) {
        var tierBar = oldTier || doc.createElement("div");
        tierBar.className = "hc-depth-filter";
        tierBar.setAttribute("data-depth-filter", "true");
        tierBar.setAttribute("role", "group");
        tierBar.setAttribute("aria-label", "Explanation depth");
        tierBar.innerHTML = "";
        [["intuition", "Intuition"], ["mechanism", "Mechanism"], ["formal", "Formal"]].forEach(function (spec) {
          var tBtn = doc.createElement("button");
          tBtn.type = "button";
          tBtn.className = "hc-depth-btn" + (ls.depthTierFilter === spec[0] ? " is-active" : "");
          tBtn.textContent = spec[1];
          tBtn.setAttribute("data-tier-value", spec[0]);
          tBtn.setAttribute("aria-pressed", String(ls.depthTierFilter === spec[0]));
          tBtn.addEventListener("click", function () {
            ls.depthTierFilter = spec[0];
            if (spec[0] === "formal") {
              var firstFormal = (lesson.beats || []).find(function (b) { return b.depth_tier === "formal"; });
              if (firstFormal) { ls.inkBeat = firstFormal.id; ls.focusPending = true; }
            } else {
              var curBeat = (lesson.beats || []).find(function (b) { return b.id === ls.inkBeat; });
              if (curBeat && !isBeatVisibleForTier(curBeat, spec[0])) {
                var firstVis = (lesson.beats || []).find(function (b) { return isBeatVisibleForTier(b, spec[0]); });
                if (firstVis) { ls.inkBeat = firstVis.id; ls.focusPending = true; }
              }
            }
            schedulePaint();
          });
          tierBar.appendChild(tBtn);
        });
        header.after ? header.after(tierBar) : card.insertBefore(tierBar, header.nextSibling);
      } else if (oldTier && oldTier.parentNode) {
        oldTier.parentNode.removeChild(oldTier);
      }

      // Beats (progressive: keyed by id, new beats animate in)
      var seen = {};
      (lesson.beats || []).forEach(function (beat) {
        seen[beat.id] = true;
        paintBeat(beat, ls, view, reduced, plan);
        var bEl = cardBeatEls[beat.id];
        if (bEl && plan.active) {
          // Quick view: exactly the planned beat is visible; later records
          // keep the active drawing stable instead of stacking more chrome.
          bEl.hidden = beat.id !== plan.beatId;
        } else if (bEl && hasDepthTiers && !isBeatVisibleForTier(beat, ls.depthTierFilter)) {
          bEl.hidden = true;
          bEl.setAttribute("data-tier-hidden", "true");
        } else if (bEl) {
          bEl.hidden = false;
          bEl.removeAttribute("data-tier-hidden");
        }
      });
      Object.keys(cardBeatEls).forEach(function (id) {
        if (!seen[id] && cardBeatEls[id] && cardBeatEls[id].parentNode) {
          cardBeatEls[id].parentNode.removeChild(cardBeatEls[id]);
          delete cardBeatEls[id];
          delete beatRenderSpecs[id];
          delete particleSims[id];
        }
      });

      // Expandable chips
      var footer = ensureChild(card, "footer", "hc-lesson-footer");
      card.appendChild(footer);
      footer.innerHTML = "";
      // Quick view: no "opens" — optional depth stays reachable through the
      // parent's existing follow-up, never auto-expanded here.
      (lesson.expandable || []).forEach(function (topic) {
        if (plan.active) return;
        var chip = doc.createElement("button");
        chip.type = "button";
        chip.className = "hc-chip";
        chip.textContent = topic;
        chip.setAttribute("data-hc-focus-key", "chip-" + topic);
        chip.addEventListener("click", function () {
          if (typeof ad.onExpand === "function") {
            try { ad.onExpand({ topic: topic, lesson_id: ls.lessonId }); } catch (_e) {}
          }
        });
        footer.appendChild(chip);
      });

      var nav = ensureChild(card, "nav", "hc-lesson-nav");
      card.appendChild(nav);
      var visibleBeats = plan.active
        ? (lesson.beats || []).filter(function (b) { return b.id === plan.beatId; })
        : (hasDepthTiers
          ? (lesson.beats || []).filter(function (b) { return isBeatVisibleForTier(b, ls.depthTierFilter); })
          : (lesson.beats || []));
      if (!visibleBeats.length && (lesson.beats || []).length) visibleBeats = lesson.beats.slice(0, 1);
      var steps = visibleBeats.map(b => cardBeatEls[b.id]);

      function currentIndex() {
        if (card.dataset.ink) {
          var inkIdx = visibleBeats.findIndex(b => b.id === ls.inkBeat);
          return inkIdx < 0 ? 0 : inkIdx;
        }
        if (ls.navFocus !== undefined && ls.navFocus !== null && ls.navFocus >= 0 && ls.navFocus < steps.length) return ls.navFocus;
        var current = 0;
        steps.forEach(function (step, i) {
          if (step.offsetTop <= card.scrollTop + header.offsetHeight + 8) current = i;
        });
        if (card.scrollTop > 0 && card.scrollHeight - card.clientHeight - card.scrollTop < 2) current = steps.length - 1;
        return current;
      }

      function jumpTo(i, event) {
        i = clamp(i, 0, visibleBeats.length - 1);
        ls.inkBeat = visibleBeats[i].id;
        ls.navFocus = i;
        ls.focusPending = true;
        ls.pointerJump = !!(event && event.detail) && !reduced;
        if (card.dataset.ink) {
          schedulePaint();
          return;
        }
        card.scrollTo({ top: steps[i].offsetTop - header.offsetHeight, behavior: reduced || !(event && event.detail) ? "instant" : "smooth" });
        schedulePaint();
      }

      function updatePrevNext(current) {
        var prevBtn = nav.querySelector(".hc-lesson-prev"), nextBtn = nav.querySelector(".hc-lesson-next");
        if (prevBtn) prevBtn.disabled = current <= 0;
        if (nextBtn) nextBtn.disabled = current >= visibleBeats.length - 1;
      }

      var navKey = plan.active
        ? "quick:" + plan.beatId
        : ls.lessonId + ":" + (ls.depthTierFilter || "all") + JSON.stringify(visibleBeats.map(b => [b.id, b.caption, !!b.interaction]));
      if (nav.dataset.steps !== navKey) {
        nav.dataset.steps = navKey;
        nav.replaceChildren();
        // Quick view: no step navigation — one beat, nothing to jump between.
        visibleBeats.forEach(function (beat, i) {
          if (plan.active) return;
          var jump = doc.createElement("button");
          jump.type = "button";
          jump.textContent = beat.interaction ? "Try it" : String(i + 1).padStart(2, "0");
          jump.title = beat.caption;
          jump.setAttribute("aria-label", "Step " + (i + 1) + ". " + beat.caption);
          jump.addEventListener("click", function (event) { jumpTo(i, event); });
          nav.appendChild(jump);
        });
        if (!plan.active) {
          [["hc-lesson-prev", "‹", "Previous step", -1], ["hc-lesson-next", "›", "Next step", 1]].forEach(function (spec) {
            var btn = doc.createElement("button");
            btn.type = "button";
            btn.className = spec[0];
            btn.textContent = spec[1];
            btn.setAttribute("aria-label", spec[2]);
            btn.addEventListener("click", function (event) { jumpTo(currentIndex() + spec[3], event); });
            nav.appendChild(btn);
          });
        }
      }
      function markCurrent() {
        if (!card) return;
        var current = currentIndex();
        Array.from(nav.children).slice(0, steps.length).forEach((btn, i) => btn.setAttribute("aria-current", i === current ? "step" : "false"));
        updatePrevNext(current);
      }
      card.removeAttribute("data-compact");
      if (plan.active) {
        // The quick beat is the focused beat for placement, Editorial focus
        // composition and ink pinning alike; navigation is gone, so nothing
        // else can move it.
        if (ls.inkBeat !== plan.beatId) { ls.inkBeat = plan.beatId; ls.focusPending = false; }
        card.onscroll = null;
      }
      if (placeInk(ls, steps, header, nav)) {
        var selected = cardBeatEls[ls.inkBeat];
        if (ls.pointerJump && selected && selected.animate) {
          selected.animate([{ opacity: 0, transform: "translateY(4px)" }, { opacity: 1, transform: "translateY(0)" }],
            { duration: 180, easing: "cubic-bezier(.23,1,.32,1)" });
        }
      } else {
        card.onscroll = markCurrent;
        layoutCard(ls, view);
        if (ls.focusPending && cardBeatEls[ls.inkBeat]) {
          if (steps.length && cardBeatEls[ls.inkBeat] === steps[0]) {
            card.scrollTop = 0;
          } else {
            card.scrollTop = Math.max(0, cardBeatEls[ls.inkBeat].offsetTop - header.offsetHeight);
          }
        }
        markCurrent();
      }
      ls.pointerJump = false;
      ls.focusPending = false;
      ensureMotionLoop();
      if (typeof ad.onGeometryChanged === "function") {
        try { ad.onGeometryChanged({ lesson_id: ls.lessonId }); } catch (_e) {}
      }
      var revealedIds = Object.keys(view.visible);
      if (ls.final && typeof ad.onOutcomeChange === "function") {
        try { ad.onOutcomeChange({ lesson_id: ls.lessonId, visible: revealedIds.length, params: ls.params }); } catch (_e) {}
      }
    }

    // Evaluate declarative caption_states against the current interaction state.
    function resolveCaption(beat, params) {
      var states = beat && Array.isArray(beat.caption_states) ? beat.caption_states : null;
      if (!states || !states.length) return beat.caption;
      var env = {};
      var inter = beat.interaction;
      if (inter && inter.param) {
        if (typeof inter.start === "number" && isFinite(inter.start)) {
          env[inter.param] = inter.start;
        } else if (Array.isArray(inter.options) && inter.options.length && typeof inter.options[0].value === "number") {
          env[inter.param] = inter.options[0].value;
        }
      }
      Object.keys(params || {}).forEach(function (k) { env[k] = params[k]; });
      var allowed = {};
      Object.keys(env).forEach(function (k) { allowed[k] = true; });
      if (inter && inter.param) allowed[inter.param] = true;
      var chosen = null;
      for (var i = 0; i < states.length; i++) {
        var st = states[i];
        if (!st || typeof st.text !== "string") continue;
        if (!st.when) { chosen = st; break; }
        var cond = evalExprString(st.when, env, allowed);
        if (cond) { chosen = st; break; }
      }
      if (!chosen) return beat.caption;
      var failed = false;
      var rendered = chosen.text.replace(/\{\{([^}]+)\}\}/g, function (_m, rawExpr) {
        var val = evalExprString(String(rawExpr).trim(), env, allowed);
        if (typeof val !== "number" || !isFinite(val)) { failed = true; return ""; }
        return Math.abs(val) < 1e-9 ? "0" : String(Number(val.toFixed(2)));
      });
      return failed ? beat.caption : rendered;
    }

    function paintBeat(beat, ls, view, reduced, plan) {
      plan = plan || quickLessonPlan(ls);
      var hasReactiveCaption = Array.isArray(beat.caption_states) && beat.caption_states.length > 0;
      if (hasReactiveCaption) {
        beat = Object.assign({}, beat, { caption: resolveCaption(beat, view.params || {}) });
      }
      var el = cardBeatEls[beat.id];
      var isNew = false;
      if (!el) {
        el = doc.createElement("section");
        el.className = "hc-lesson-beat";
        el.setAttribute("data-beat-id", beat.id);
        el.setAttribute("tabindex", "-1");
        cardBeatEls[beat.id] = el;
        card.appendChild(el);
        isNew = !reduced && !ls.final;
      }
      el.setAttribute("data-basis", beat.basis || "background");
      if (beat.depth_tier) el.setAttribute("data-depth-tier", beat.depth_tier);
      else el.removeAttribute("data-depth-tier");
      if (plan.active && beat.id === plan.beatId) el.setAttribute("data-quick-composition", plan.composition);
      else el.removeAttribute("data-quick-composition");
      var editorial = isEditorial();
      var capSig = (beat.caption || "") + "|" + JSON.stringify(beat.terms || []);
      if (el.getAttribute("data-caption-sig") !== capSig) {
        el.setAttribute("data-caption-sig", capSig);
        el.setAttribute("data-caption", beat.caption || "");
        var cap = ensureChild(el, "caption", "hc-lesson-caption");
        var terms = Array.isArray(beat.terms) ? beat.terms : [];
        if (beat.interaction && hasReactiveCaption) cap.setAttribute("aria-live", "polite");
        cap.innerHTML = "";
        var captionText = beat.caption || "";
        var matchedWords = {};
        function bindSpotlight(node, toneVal) {
          var on = function () { el.setAttribute("data-spotlight-tone", String(toneVal)); };
          var off = function () {
            if (el.getAttribute("data-spotlight-tone") === String(toneVal)) {
              el.removeAttribute("data-spotlight-tone");
            }
          };
          node.addEventListener("pointerenter", on);
          node.addEventListener("pointerleave", off);
          node.addEventListener("focus", on);
          node.addEventListener("blur", off);
        }
        if (terms.length && captionText) {
          // Non-overlapping longest-first case-insensitive term highlighting.
          var sorted = terms.slice().sort(function (a, b) { return String(b.word).length - String(a.word).length; });
          var matches = [];
          sorted.forEach(function (term) {
            if (!term || !term.word) return;
            var re = new RegExp(escapeRe(term.word), "gi");
            var m;
            while ((m = re.exec(captionText)) !== null) {
              var s = m.index, e = s + m[0].length;
              var overlaps = matches.some(function (x) { return s < x.e && e > x.s; });
              if (!overlaps) {
                matches.push({ s: s, e: e, text: m[0], tone: term.tone, word: term.word });
                matchedWords[String(term.word).toLowerCase()] = true;
              }
            }
          });
          matches.sort(function (a, b) { return a.s - b.s; });
          var cursor = 0;
          matches.forEach(function (m) {
            if (m.s > cursor) cap.appendChild(doc.createTextNode(captionText.slice(cursor, m.s)));
            var span = doc.createElement("span");
            span.className = "hc-term";
            span.setAttribute("data-term-tone", String(m.tone));
            span.setAttribute("tabindex", "0");
            span.textContent = m.text;
            bindSpotlight(span, m.tone);
            cap.appendChild(span);
            cursor = m.e;
          });
          if (cursor < captionText.length) cap.appendChild(doc.createTextNode(captionText.slice(cursor)));
        } else {
          cap.textContent = captionText;
        }
        // Unmatched terms appear as compact pill chips right below the caption.
        var unmatched = terms.filter(function (t) { return t && t.word && !matchedWords[String(t.word).toLowerCase()]; });
        var oldChips = el.querySelector(".hc-term-chips");
        if (unmatched.length) {
          var chipRow = ensureChild(el, "term-chips", "hc-term-chips");
          if (cap.nextSibling !== chipRow) el.insertBefore(chipRow, cap.nextSibling);
          chipRow.innerHTML = "";
          unmatched.forEach(function (term) {
            var chip = doc.createElement("span");
            chip.className = "hc-term-chip";
            chip.setAttribute("data-term-tone", String(term.tone));
            chip.setAttribute("tabindex", "0");
            chip.textContent = term.word;
            bindSpotlight(chip, term.tone);
            chipRow.appendChild(chip);
          });
        } else if (oldChips && oldChips.parentNode) {
          oldChips.parentNode.removeChild(oldChips);
        }
      }
      var capEl = el.querySelector(".hc-lesson-caption");
      if (capEl) {
        if (editorial) capEl.setAttribute("data-role", "explanation");
        else capEl.removeAttribute("data-role");
      }
      // Visual area (reflows to the ink board width when placement narrowed
      // it, or to the panel's real width in Editorial panel mode)
      var boardWidth = ls.inkWidth ? ls.inkWidth - 48 : (ls.panelWidth ? ls.panelWidth - 28 : CARD_WIDTH);
      var renderBeat = beat;
      if (editorial && (!ls.showAll || plan.active) && ls.lesson && ls.lesson.beats && ls.lesson.beats.length) {
        var focusedBeatId = ls.inkBeat && cardBeatEls[ls.inkBeat] ? ls.inkBeat : ls.lesson.beats[0].id;
        if (beat.id === focusedBeatId) {
          var composed = composeFocusedBeat(ls, beat.id, view);
          if (composed) renderBeat = composed;
        }
      }
      var svgOptions = {
        measure: measure, cardWidth: boardWidth, editorial: editorial,
        quick: plan.active,
        focused: editorial && !ls.showAll,
        t: reduced ? 0 : animTime,
        ink: "var(--hc-lesson-ink)", inkSoft: "var(--hc-lesson-muted)",
        tones: [0, 1, 2, 3].map(i => "var(--hc-tone-" + i + ", " + TONES[i] + ")")
      };
      // Quick view, prose-only answer: the key sentence stands alone — no
      // blank board mounts beside it.
      var quickProseOnly = plan.active && beat.id === plan.beatId && !plan.showVisual;
      var rendered = quickProseOnly ? null : renderBeatSvg(renderBeat, view, svgOptions);
      var isAnimBeat = rendered ? rendered.svg.indexOf('data-hc-animate="true"') >= 0 : false;
      if (quickProseOnly) delete beatRenderSpecs[beat.id];
      else beatRenderSpecs[beat.id] = { renderBeat: renderBeat, options: svgOptions, animated: isAnimBeat };
      var vis = ensureChild(el, "visual", "hc-lesson-visual");
      bindHandleEvents(vis);
      bindIllustrationEvents(vis, beat.id);
      if (quickProseOnly) {
        var deadSvg = vis.querySelector("svg");
        if (deadSvg) deadSvg.remove();
        vis.lastSvg = null;
        vis.lastWidth = null;
      }
      if (rendered && (vis.lastSvg !== rendered.svg || vis.lastWidth !== boardWidth)) {
        var active = doc.activeElement;
        var focusKey = null;
        if (active && vis.contains(active) && active.closest) {
          var focusedHandle = active.closest("[data-hc-handle]");
          if (focusedHandle) focusKey = focusedHandle.getAttribute("data-hc-interaction");
        }
        vis.lastSvg = rendered.svg;
        vis.lastWidth = boardWidth;
        var liveSvg = vis.querySelector("svg");
        var tmp = doc.createElement("div");
        tmp.innerHTML = rendered.svg;
        var nextSvg = tmp.firstElementChild;
        if (liveSvg && nextSvg && String(liveSvg.tagName).toLowerCase() === "svg" &&
            svgSameShape(liveSvg, nextSvg)) {
          patchSvgTree(liveSvg, nextSvg, reduced, isAnimBeat);
        } else {
          // Preserve non-SVG siblings (anim toggle button, illustration detail bar).
          var oldDetail = vis.querySelector(".hc-ill-detail");
          var oldToggle = vis.querySelector(".hc-anim-toggle");
          if (liveSvg) liveSvg.remove();
          vis.insertBefore(nextSvg || doc.createTextNode(""), vis.firstChild);
          if (oldToggle) vis.appendChild(oldToggle);
          if (oldDetail) vis.appendChild(oldDetail);
        }
        if (focusKey) {
          var nextHandle = vis.querySelector('[data-hc-handle][data-hc-interaction="' + focusKey + '"]');
          if (nextHandle && nextHandle.focus) {
            try { nextHandle.focus({ preventScroll: true }); } catch (_e) { try { nextHandle.focus(); } catch (_e2) {} }
          }
        }
      }
      // Animated plot Play/Pause pill button.
      var toggleBtn = vis.querySelector(".hc-anim-toggle");
      if (isAnimBeat) {
        if (!toggleBtn) {
          toggleBtn = doc.createElement("button");
          toggleBtn.type = "button";
          toggleBtn.className = "hc-anim-toggle";
          toggleBtn.setAttribute("data-hc-anim-toggle", "true");
          toggleBtn.addEventListener("click", function () {
            animPlaying = !animPlaying;
            card.querySelectorAll("[data-hc-anim-toggle]").forEach(function (btn) {
              var on = animPlaying && !prefersReducedMotion();
              btn.setAttribute("aria-pressed", String(on));
              btn.textContent = on ? "❚❚ Pause" : "▶ Play";
            });
            ensureMotionLoop();
          });
          vis.appendChild(toggleBtn);
        }
        var playingNow = animPlaying && !reduced;
        toggleBtn.setAttribute("aria-pressed", String(playingNow));
        toggleBtn.textContent = playingNow ? "❚❚ Pause" : "▶ Play";
        toggleBtn.disabled = reduced;
      } else if (toggleBtn && toggleBtn.parentNode) {
        toggleBtn.parentNode.removeChild(toggleBtn);
      }
      // Restore active illustration region callout across repaints.
      if (vis.__hcSyncPins && ls.activeRegions) {
        vis.querySelectorAll(".hc-ill[data-ill-id]").forEach(function (illEl) {
          var iid = illEl.getAttribute("data-ill-id") || "";
          if (ls.activeRegions[iid]) vis.__hcSyncPins(iid, ls.activeRegions[iid], null);
        });
      }
      // Sync live particle physics loop for this beat.
      syncParticleSim(beat.id, vis);
      // Sal Khan curiosity prompt (`predict`) above controls.
      var oldPredict = el.querySelector(".hc-predict");
      var existingControls = el.querySelector(".hc-lesson-controls");
      if (beat.predict && !plan.active) {
        var predEl = ensureChild(el, "predict", "hc-predict");
        predEl.textContent = beat.predict;
        if (existingControls && predEl.nextSibling !== existingControls) {
          el.insertBefore(predEl, existingControls);
        }
      } else if (oldPredict && oldPredict.parentNode) {
        oldPredict.parentNode.removeChild(oldPredict);
      }
      // Interaction controls
      paintInteraction(beat, ls, view, el, plan);
      // Discovery moment banner (`aha`): evaluate `aha.when` against params.
      var ahaEl = el.querySelector(".hc-aha");
      var ahaOn = false;
      if (beat.aha && beat.aha.when && beat.aha.text && !plan.active) {
        var ahaAst = ls.compiled && ls.compiled.aha ? ls.compiled.aha[beat.id] : null;
        if (!ahaAst) ahaAst = contract.compileExpr(beat.aha.when, declaredParams(ls.lesson)).ast;
        ahaOn = !!(ahaAst && contract.evalExprSafe(ahaAst, view.params));
      }
      if (ahaOn) {
        ahaEl = ensureChild(el, "aha", "hc-aha");
        ahaEl.setAttribute("role", "status");
        ahaEl.textContent = "\u2728 " + beat.aha.text;
        ahaEl.hidden = false;
      } else if (ahaEl && ahaEl.parentNode) {
        ahaEl.parentNode.removeChild(ahaEl);
      }
      // Progressive entrance: only new beats animate; a click settles them.
      if (isNew) {
        card.setAttribute("data-animating", "true");
        el.classList.add("is-new");
        setTimeout(function () {
          if (!card || !el.isConnected) return;
          el.classList.remove("is-new");
          el.classList.add("is-settled");
          if (card.getAttribute("data-finish-reveal") === "true" || !activeLesson(state)) {
            card.setAttribute("data-animating", "false");
          }
        }, reduced ? 0 : 380);
      }
      // Source highlight: hovering a beat points back at the page evidence.
      el.onmouseenter = function () {
        if (typeof ad.onSourceHighlight === "function" && (beat.sources || []).length) {
          try {
            ad.onSourceHighlight(beat.sources.slice(0, 8), beat.id, { label: beat.caption, kind: "step" });
          } catch (_e) {}
        }
      };
      el.onmouseleave = function () {
        if (typeof ad.onSourceHighlight === "function") {
          try { ad.onSourceHighlight([], beat.id, { kind: "step" }); } catch (_e) {}
        }
      };
    }

    function paintInteraction(beat, ls, view, el, plan) {
      plan = plan || quickLessonPlan(ls);
      var inter = beat.interaction;
      var holder = ensureChild(el, "controls", "hc-lesson-controls");
      // Quick view: at most one control — the one bound to the quick beat.
      // Other beats are hidden, so their controls unmount entirely.
      if (plan.active && beat.id !== plan.beatId) {
        if (holder.getAttribute("data-interaction")) {
          holder.removeAttribute("data-interaction");
          holder.removeAttribute("data-sig");
          delete holder.dataset.rangeSpec;
          holder.innerHTML = "";
        }
        return;
      }
      if (!inter) {
        if (holder.childNodes.length) holder.innerHTML = "";
        return;
      }
      holder.setAttribute("data-interaction", inter.id);
      var sig = JSON.stringify(inter) + ":" + ls.params[inter.param] + ":" + JSON.stringify(ls.interactions[inter.id] || {}) + ":" + JSON.stringify(view.readouts[inter.id] || []);
      if (holder.getAttribute("data-sig") === sig) return;
      holder.setAttribute("data-sig", sig);
      // Keep the pointer-captured input mounted during continuous motion.
      if (inter.kind === "drag" && holder.querySelector(".hc-range") && holder.dataset.rangeSpec === JSON.stringify(inter)) {
        var currentValue = ls.params[inter.param];
        holder.querySelector(".hc-range").value = currentValue;
        holder.querySelector(".hc-drag-value").textContent = fmtWithUnit(currentValue, inter.unit);
        holder.querySelectorAll(".hc-readout").forEach(function (chip,i) {
          var row = view.readouts[inter.id][i];
          chip.textContent = row.label + " = " + row.value;
        });
        return;
      }
      holder.dataset.rangeSpec = JSON.stringify(inter);
      holder.innerHTML = "";
      var prompt = doc.createElement("div");
      prompt.className = "hc-inter-prompt";
      prompt.textContent = inter.prompt;
      if (isEditorial()) prompt.setAttribute("data-role", "prompt");
      holder.appendChild(prompt);

      if (inter.kind === "select") {
        var current = (ls.interactions[inter.id] || {}).index;
        var row = doc.createElement("div");
        row.className = "hc-inter-row";
        row.setAttribute("role", "radiogroup");
        row.setAttribute("aria-label", inter.prompt);
        (inter.options || []).forEach(function (opt, idx) {
          var btn = doc.createElement("button");
          btn.type = "button";
          btn.className = "hc-btn" + (current === idx ? " is-active" : "");
          btn.setAttribute("role", "radio");
          btn.setAttribute("aria-checked", current === idx ? "true" : "false");
          btn.textContent = opt.label;
          btn.setAttribute("data-hc-focus-key", inter.id + "-" + idx);
          btn.addEventListener("click", function () {
            dispatch({ type: "select", lessonId: ls.lessonId, interactionId: inter.id, index: idx });
          });
          row.appendChild(btn);
        });
        holder.appendChild(row);
      } else if (inter.kind === "step") {
        var st = ls.interactions[inter.id] || { index: 0 };
        var stepLabel = doc.createElement("div");
        stepLabel.className = "hc-step-label";
        stepLabel.textContent = (inter.steps[st.index] || {}).label || "";
        var nav = doc.createElement("div");
        nav.className = "hc-inter-row";
        var prev = doc.createElement("button");
        prev.type = "button";
        prev.className = "hc-btn";
        prev.textContent = "‹ Back";
        prev.disabled = st.index <= 0;
        prev.setAttribute("aria-label", "Previous step");
        prev.setAttribute("data-hc-focus-key", inter.id + "-prev");
        prev.addEventListener("click", function () {
          dispatch({ type: "step", lessonId: ls.lessonId, interactionId: inter.id, index: st.index - 1 });
        });
        var next = doc.createElement("button");
        next.type = "button";
        next.className = "hc-btn hc-btn-primary";
        next.textContent = st.index >= inter.steps.length - 1 ? "↺ Restart" : "Next ›";
        next.setAttribute("aria-label", st.index >= inter.steps.length - 1 ? "Restart steps" : "Next step");
        next.setAttribute("data-hc-focus-key", inter.id + "-next");
        next.addEventListener("click", function () {
          var target = st.index >= inter.steps.length - 1 ? 0 : st.index + 1;
          dispatch({ type: "step", lessonId: ls.lessonId, interactionId: inter.id, index: target });
        });
        nav.appendChild(prev);
        nav.appendChild(next);
        holder.appendChild(stepLabel);
        holder.appendChild(nav);
      } else if (inter.kind === "drag") {
        var value = ls.params[inter.param];
        if (typeof value !== "number") value = inter.min;
        var range = doc.createElement("input");
        range.type = "range";
        range.className = "hc-range";
        range.min = inter.min;
        range.max = stepGridMax(inter.min, inter.max, inter.step);
        range.step = inter.step;
        range.value = value;
        range.setAttribute("aria-label", inter.prompt);
        range.setAttribute("data-hc-focus-key", inter.id + "-range");
        range.addEventListener("input", function () {
          dispatch({ type: "param", lessonId: ls.lessonId, interactionId: inter.id, param: inter.param, value: parseFloat(range.value) });
        });
        var readout = doc.createElement("div");
        readout.className = "hc-drag-value";
        readout.textContent = fmtWithUnit(value, inter.unit);
        holder.appendChild(range);
        holder.appendChild(readout);
      } else if (inter.kind === "value") {
        if (inter.options) {
          var vrow = doc.createElement("div");
          vrow.className = "hc-inter-row";
          vrow.setAttribute("role", "radiogroup");
          vrow.setAttribute("aria-label", inter.prompt);
          var cur = ls.params[inter.param];
          (inter.options || []).forEach(function (opt, idx) {
            var btn = doc.createElement("button");
            btn.type = "button";
            btn.className = "hc-btn" + (cur === opt.value ? " is-active" : "");
            btn.setAttribute("role", "radio");
            btn.setAttribute("aria-checked", cur === opt.value ? "true" : "false");
            btn.textContent = opt.label;
            btn.setAttribute("data-hc-focus-key", inter.id + "-" + idx);
            btn.addEventListener("click", function () {
              dispatch({ type: "param", lessonId: ls.lessonId, interactionId: inter.id, param: inter.param, value: opt.value });
            });
            vrow.appendChild(btn);
          });
          holder.appendChild(vrow);
        } else if (inter.input) {
          var num = doc.createElement("input");
          num.type = "number";
          num.className = "hc-input";
          num.min = inter.input.min;
          num.max = inter.input.max;
          num.step = inter.input.step;
          num.value = ls.params[inter.param];
          num.setAttribute("aria-label", inter.prompt);
          num.setAttribute("data-hc-focus-key", inter.id + "-input");
          num.addEventListener("change", function () {
            dispatch({ type: "param", lessonId: ls.lessonId, interactionId: inter.id, param: inter.param, value: parseFloat(num.value) });
          });
          holder.appendChild(num);
        }
      }

      // Readouts (checked arithmetic — the only computed numbers shown)
      var rows = view.readouts[inter.id] || [];
      if (rows.length) {
        var chips = doc.createElement("div");
        chips.className = "hc-readouts";
        rows.forEach(function (r) {
          var chip = doc.createElement("span");
          chip.className = "hc-readout";
          chip.textContent = r.label + " = " + r.value;
          chips.appendChild(chip);
        });
        holder.appendChild(chips);
      }
    }

    // Re-render every beat after the ink board width changes (placement
    // narrowed the card); paintBeat's per-width cache makes this cheap.
    function repaintBeats() {
      var ls = activeLesson(state);
      if (!ls || !card) return;
      var view = computeView(ls);
      var reduced = prefersReducedMotion();
      (ls.lesson.beats || []).forEach(function (beat) { paintBeat(beat, ls, view, reduced); });
    }

    function ensureChild(parent, key, className) {
      var child = parent.firstChild;
      while (child) {
        if (child.getAttribute && child.getAttribute("data-slot") === key) return child;
        child = child.nextSibling;
      }
      child = doc.createElement("div");
      child.setAttribute("data-slot", key);
      child.className = className;
      parent.appendChild(child);
      return child;
    }

    function placeInk(ls, steps, header, nav) {
      var surface = safeCall(ad.getInkSurface);
      var beats = ls.lesson.beats;
      if (!surface || ls.drag || !steps.length || ls.phase === "partial" && ls.final) return false;
      var index = Math.max(0, beats.findIndex(b => b.id === ls.inkBeat));
      var plan = quickLessonPlan(ls);

      var mode = null;
      if (!plan.active) {
        mode = ensureChild(card, "mode", "hc-lesson-mode");
        var toggle = doc.createElement("button");
        toggle.type = "button";
        toggle.addEventListener("click", function () {
          ls.showAll = !ls.showAll;
          ls.focusPending = true;
          schedulePaint();
        });
        mode.appendChild(toggle);
        toggle.textContent = ls.showAll ? "Focus" : "All steps";
        toggle.setAttribute("aria-pressed", String(!!ls.showAll));
        header.insertBefore(mode, header.querySelector(".hc-lesson-close"));
        mode.hidden = !ls.showAll;
        if (ls.showAll) return false;
      } else {
        // Quick view: no Focus/All-steps switch — one beat is the whole view.
        var staleMode = card.querySelector(".hc-lesson-mode");
        if (staleMode && staleMode.parentNode) staleMode.parentNode.removeChild(staleMode);
      }

      // Keep one stable canvas, even when streaming changes the number of beats.
      card.dataset.ink = "dark";
      card.style.maxHeight = "none";
      card.style.overflowY = "visible";
      card.style.height = "";
      card.style.minHeight = "";
      card.setAttribute("aria-label", ls.lesson.subject || "Lesson");
      steps.forEach((step,i) => { step.hidden = i !== index; });
      var close = header.querySelector(".hc-lesson-close");
      if (!plan.active) {
        mode.hidden = false;
        nav.appendChild(mode);
        if (close) nav.appendChild(close);
      }
      var obstacles = safeCall(ad.getObstacles);

      // A stable placement wins: once a drawing fits at a width, every later
      // beat keeps that same footprint — the LARGEST verified one. Shorter
      // beats leave quiet space instead of shrinking the canvas (which hid
      // the graph on a return visit). A TALLER beat (e.g. opening "Try it")
      // first tries to GROW the footprint within the same clear margin so its
      // slider, readouts and navigation stay visible; only when no larger
      // rectangle fits does it scroll inside the old footprint (with the
      // navigation pinned and a scroll cue).
      var position = null;
      if (ls.inkStable) {
        card.style.width = ls.inkStable.width + "px";
        if ((ls.inkWidth || 0) !== ls.inkStable.width) { ls.inkWidth = ls.inkStable.width; repaintBeats(); }
        card.style.height = ls.inkStable.height + "px";
        card.style.minHeight = ls.inkStable.height + "px";
        card.style.overflowY = "hidden";
        var contentH = card.scrollHeight;
        var taller = contentH > ls.inkStable.height + 1;
        // Once placed, the footprint stays put: re-validate with no distance
        // cap (it already earned its position) and ignore the transient
        // pointer obstacle (often resting on the card's own nav right after a
        // step click). Only a real collision re-probes.
        var stableObstacles = (obstacles || []).filter(function (o) { return !o || o.kind !== "pointer"; });
        var grown = null;
        if (taller) {
          // Keep the top-left anchored while growing downward if possible.
          var growOrigin = ls.inkOrigin
            ? { x: ls.inkOrigin.x, bottom: (ls.inkOrigin.bottom - ls.inkStable.height) + contentH }
            : null;
          grown = inkPlacement(surface, ls.inkStable.width, contentH, stableObstacles, growOrigin, Infinity);
        }
        if (grown) {
          ls.inkStable = { width: ls.inkStable.width, height: contentH };
          card.style.height = contentH + "px";
          card.style.minHeight = contentH + "px";
          card.style.overflowY = "hidden";
          card.removeAttribute("data-scrollable");
          position = { x: grown.x, y: grown.y, tone: grown.tone, width: ls.inkStable.width, height: contentH, pass: 0 };
        } else {
          // Editorial: the composed focused beat can outgrow the verified
          // free region (the Try step composes marks that arrive in later
          // beats). Grow the card to the tallest height the free region still
          // allows and scroll the remainder, so the card stays inside the
          // viewport instead of sitting at the opening's small footprint with
          // its marks below the window.
          var partial = null, capH = 0;
          if (taller && isEditorial()) {
            capH = inkHeightCap(surface, ls.inkStable.width, contentH);
            if (capH > ls.inkStable.height + 1) {
              var capOrigin = ls.inkOrigin
                ? { x: ls.inkOrigin.x, bottom: (ls.inkOrigin.bottom - ls.inkStable.height) + capH }
                : null;
              partial = inkPlacement(surface, ls.inkStable.width, capH, stableObstacles, capOrigin, Infinity);
            }
          }
          if (partial) {
            ls.inkStable = { width: ls.inkStable.width, height: capH };
            card.style.height = capH + "px";
            card.style.minHeight = capH + "px";
            card.style.overflowY = "auto";
            card.setAttribute("data-scrollable", "true");
            position = { x: partial.x, y: partial.y, tone: partial.tone, width: ls.inkStable.width, height: capH, pass: 0 };
          } else {
            card.style.overflowY = taller ? "auto" : "hidden";
            position = inkPlacement(surface, ls.inkStable.width, ls.inkStable.height, stableObstacles, ls.inkOrigin, Infinity);
            if (position) position = { x: position.x, y: position.y, tone: position.tone, width: ls.inkStable.width, height: ls.inkStable.height, pass: 0 };
          }
        }
        if (taller && !grown) card.setAttribute("data-scrollable", "true");
        else card.removeAttribute("data-scrollable");
      }
      if (!position) {
        if (!ls.inkStable) {
          card.style.height = "";
          card.style.minHeight = "";
        }
        // Responsive fit: try narrower boards before giving up to the panel.
        // An existing stable footprint keeps its height across the probe.
        var sizes = [];
        for (var wi = 0; wi < INK_WIDTHS.length; wi++) {
          var w = INK_WIDTHS[wi];
          card.style.width = w + "px";
          if ((ls.inkWidth || 0) !== w) { ls.inkWidth = w; repaintBeats(); }
          var probeH = ls.inkStable ? ls.inkStable.height : card.offsetHeight;
          sizes.push({ width: w, height: probeH });
        }
        var chosen = chooseInkPlacement(surface, sizes, obstacles, ls.inkOrigin);
        state.placementDiag = chosen.diag;
        position = chosen.diag.chosen ? chosen : null;
        if (position && !isEditorial()) {
          // The legacy renderer paints at the width the probe loop ended on
          // (not at the wider width the solver chose), so the rectangle that
          // must be verified is the PAINTED one: width x measured height.
          // Validate it against zones and obstacles before pinning the
          // footprint; if it does not fit (e.g. a 448x462 board fits the
          // margin but 320x499 would cover the next line), fall back to the
          // panel instead of saving an overlapping inkStable.
          var paintedW = card.offsetWidth;
          var paintedH = card.offsetHeight;
          var paintedOrigin = { x: position.x, bottom: position.y + paintedH };
          var validated = inkPlacement(surface, paintedW, paintedH, obstacles, paintedOrigin, Infinity);
          position = validated
            ? { x: validated.x, y: validated.y, tone: validated.tone, width: paintedW, height: paintedH, pass: position.pass }
            : null;
        }
      }
      if (!position) {
        delete card.dataset.ink;
        delete ls.inkStable;
        delete ls.inkPlacedBeat;
        card.style.height = "";
        card.style.minHeight = "";
        if (ls.inkWidth) { delete ls.inkWidth; repaintBeats(); }
        if (isEditorial()) card.setAttribute("data-tone", ls.inkTone || "dark");
        if (plan.active) {
          // Quick view falls back to the panel with only its beat visible.
          steps.forEach((step, i) => { step.hidden = i !== index; });
        } else {
          steps.forEach(step => { step.hidden = false; });
          if (close) header.appendChild(close);
          if (mode) mode.hidden = true;
        }
        return false;
      }
      // The probe loop above can leave the card at the last width it tried.
      // Restoring the chosen width belongs to the Editorial renderer; with
      // the flag off the pre-Editorial baseline behavior is kept exactly.
      if (isEditorial()) {
        if ((ls.inkWidth || 0) !== position.width) {
          card.style.width = position.width + "px";
          ls.inkWidth = position.width;
          repaintBeats();
        } else {
          card.style.width = position.width + "px";
        }
      }
      if (ls.panelWidth) delete ls.panelWidth;
      // Keep the largest verified footprint at this width.
      var stableHeight = position.height;
      if (ls.inkStable && ls.inkStable.width === position.width) {
        stableHeight = Math.max(stableHeight, ls.inkStable.height);
      }
      ls.inkStable = { width: position.width, height: stableHeight };
      ls.inkOrigin = { x: position.x, bottom: position.y + stableHeight };
      ls.inkTone = position.tone;
      card.style.height = stableHeight + "px";
      card.style.minHeight = stableHeight + "px";
      card.style.overflowY = card.scrollHeight > stableHeight + 1 ? "auto" : "hidden";
      card.dataset.ink = position.tone;
      if (isEditorial()) card.setAttribute("data-tone", position.tone);
      card.style.left = position.x + "px";
      card.style.top = position.y + "px";
      // Preserve the learner's scroll on local edits; reset only when the
      // active beat actually changes (a step jump), so editing a control
      // never scrolls it out from under the pointer.
      if (ls.inkPlacedBeat !== ls.inkBeat) {
        card.scrollTop = 0;
        ls.inkPlacedBeat = ls.inkBeat;
      }
      card.scrollTop = Math.min(card.scrollTop, Math.max(0, card.scrollHeight - card.clientHeight));
      card.onscroll = null;
      card.setAttribute("data-placement", "ink");
      Array.from(nav.children).slice(0, steps.length).forEach((btn,i) =>
        btn.setAttribute("aria-current",i === index ? "step" : "false"));
      var prevBtn = nav.querySelector(".hc-lesson-prev"), nextBtn = nav.querySelector(".hc-lesson-next");
      if (prevBtn) prevBtn.disabled = index <= 0;
      if (nextBtn) nextBtn.disabled = index >= steps.length - 1;
      return true;
    }

    // Compact pin/dock: the solver found no room for a full card, so the
    // lesson collapses to its header plus an explicit Open button rather
    // than covering protected content. Expansion is the learner's choice.
    function ensureExpandButton(ls, label) {
      var btn = card.querySelector(".hc-lesson-expand");
      if (!btn) {
        btn = doc.createElement("button");
        btn.type = "button";
        btn.className = "hc-lesson-expand";
        btn.addEventListener("click", function () {
          ls.pinExpanded = true;
          ls.focusPending = true;
          schedulePaint();
        });
      }
      btn.textContent = label || "Open lesson";
      headerOf(card).appendChild(btn);
      return btn;
    }

    function headerOf(el) {
      return el.querySelector(".hc-lesson-header") || el;
    }

    // The dock stacks above lesson cards: every vertical clamp must keep the
    // card clear of it (compact pin, expanded panel and panel cap alike).
    function dockAwareBottom(obstacles, viewport) {
      var dockTop = Infinity;
      (obstacles || []).forEach(function (o) {
        if (!o || o.kind !== "dock") return;
        if (typeof o.y === "number" && isFinite(o.y)) dockTop = Math.min(dockTop, o.y);
      });
      return isFinite(dockTop) ? dockTop - 8 : viewport.height - 12;
    }

    // A clamped pin/panel must not land on OCR text: if the preferred top
    // overlaps an obstacle, search vertically inside the dock-safe range for
    // a clear spot (nearest first). Every obstacle kind blocks except the
    // transient pointer — controls the solver avoided (dock chrome, other
    // cards, pins) must not be covered by the nudge either.
    function pinOverlapsSource(x, top, w, h, obstacles) {
      for (var i = 0; i < (obstacles || []).length; i++) {
        var o = obstacles[i];
        if (!o || o.kind === "pointer") continue;
        if (x < o.x + o.w + 4 && x + w + 4 > o.x && top < o.y + o.h + 4 && top + h + 4 > o.y) return true;
      }
      return false;
    }
    function clearVerticalTop(prefTop, x, w, h, obstacles, minTop, maxTop) {
      if (maxTop < minTop) return prefTop;
      var start = clamp(prefTop, minTop, maxTop);
      if (!pinOverlapsSource(x, start, w, h, obstacles)) return start;
      for (var d = 6; d <= maxTop - minTop; d += 6) {
        if (start + d <= maxTop && !pinOverlapsSource(x, start + d, w, h, obstacles)) return start + d;
        if (start - d >= minTop && !pinOverlapsSource(x, start - d, w, h, obstacles)) return start - d;
      }
      return start;
    }

    function layoutCard(ls, view) {
      var viewport = safeCall(ad.getViewport) || { width: 1200, height: 800 };
      // A panel is never pinned to an ink footprint: clear any height the
      // ink placement left behind (e.g. after "All steps" or a lost surface)
      // BEFORE measuring, or min-height overrides the panel's max-height cap.
      card.style.height = "";
      card.style.minHeight = "";
      card.removeAttribute("data-scrollable");
      // A panel renders at the panel's own width, never at an ink width the
      // previous placement left behind (e.g. after "All steps" or a lost
      // ink surface).
      var hadInkWidth = !!ls.inkWidth;
      if (hadInkWidth) delete ls.inkWidth;
      var obstacles = safeCall(ad.getObstacles) || [];
      var bottomLimit = dockAwareBottom(obstacles, viewport);
      if (isEditorial()) card.setAttribute("data-tone", ls.inkTone || "dark");
      // Measure the FULL card every time: with compact mode still applied,
      // hidden beats would report a header-only height and the solver would
      // oscillate (pin -> tiny "card" -> pin). Clear compact first, restore
      // it only if the solver again asks for a pin/dock.
      card.removeAttribute("data-compact");
      var staleExpand = card.querySelector(".hc-lesson-expand");
      if (staleExpand) staleExpand.remove();
      var panelW = Math.min(452, viewport.width - 32);
      card.style.width = panelW + "px";
      // The Editorial panel lays its board out at the panel's real width (the
      // legacy renderer keeps its fixed 400 px board when the flag is off).
      if (isEditorial() && (ls.panelWidth !== panelW || hadInkWidth)) { ls.panelWidth = panelW; repaintBeats(); }
      card.style.maxHeight = "none";
      card.style.overflowY = "auto";
      var naturalHeight = card.offsetHeight;
      var panelCap = Math.max(140, Math.min(640, viewport.height - 132, bottomLimit - 44));
      card.style.maxHeight = panelCap + "px";
      var scene = {
        scene_id: ls.lessonId, width: card.offsetWidth, height: Math.min(naturalHeight, panelCap),
        anchor: ls.lesson.anchor || "selection"
      };
      var placements = safeCall(ad.solveLayout, viewport, obstacles, [scene]);
      var placement = placements && placements[0] || null;
      var dragged = ls.drag && typeof ls.drag.x === "number";

      // Before collapsing Quick Explain into a pin, try the narrow reading
      // column. The same solver still has to clear every protected obstacle.
      if (ls.quick && !dragged && !ls.pinExpanded && placement &&
          (placement.pin || placement.dock) && scene.width > 320) {
        card.style.width = "320px";
        if (isEditorial()) { ls.panelWidth = 320; repaintBeats(); }
        var narrow = Object.assign({}, scene, { width: card.offsetWidth, height: card.offsetHeight });
        var retry = safeCall(ad.solveLayout, viewport, obstacles, [narrow]);
        if (retry && retry[0] && retry[0].rect && !retry[0].pin && !retry[0].dock) {
          placement = retry[0];
          scene = narrow;
        }
      }
      var rect = placement && placement.rect;

      // Honor the solver's placement type: a pin or dock means the full card
      // does not fit anywhere safe. Collapse instead of floating over text.
      if (!dragged && placement && (placement.pin || placement.dock) && !ls.pinExpanded) {
        var pr = placement.rect;
        if (!pr) {
          // dock handoff with no rect: a collapsed bar just above the dock,
          // never overlapping it (the dock stacks above cards).
          var barW = Math.min(420, viewport.width - 24);
          var barH = 84;
          pr = { x: (viewport.width - barW) / 2, y: Math.max(44, bottomLimit - barH), w: barW, h: barH };
        }
        card.style.width = clamp(Math.round(pr.w), 200, viewport.width - 24) + "px";
        // Respect the solver's allocation in both axes: the compact header
        // must fit inside the pin rect, never overflow it.
        card.style.maxHeight = Math.max(56, Math.round(pr.h)) + "px";
        card.style.overflowY = "hidden";
        card.setAttribute("data-compact", "true");
        card.setAttribute("data-placement", placement.pin ? "pin" : "dock");
        ensureExpandButton(ls);
        card.style.position = "absolute";
        var pinLeft = clamp(Math.round(pr.x), 12, Math.max(12, viewport.width - card.offsetWidth - 12));
        var pinH = card.offsetHeight;
        var pinTopMax = Math.max(44, bottomLimit - pinH);
        var pinTop = clearVerticalTop(Math.round(pr.y), pinLeft, card.offsetWidth, pinH, obstacles, 44, pinTopMax);
        card.style.left = pinLeft + "px";
        card.style.top = pinTop + "px";
        card.style.display = "";
      } else {
        card.removeAttribute("data-compact");
        var staleBtn = card.querySelector(".hc-lesson-expand");
        if (staleBtn) staleBtn.remove();
        if (!rect) rect = safeCall(ad.getFallbackRect, scene);
        if (dragged) {
          rect = { x: ls.drag.x, y: ls.drag.y };
        }
        if (rect) {
          card.style.position = "absolute";
          var panelLeft = clamp(Math.round(rect.x), 12, Math.max(12, viewport.width - scene.width - 12));
          // Same safety margin the solver uses at the bottom edge, and clear
          // of the dock when one is on screen; nudge off OCR text if the
          // clamp would land on it.
          var panelTopMax = Math.max(44, bottomLimit - scene.height);
          var panelTop = dragged ? Math.round(rect.y)
            : clearVerticalTop(Math.round(rect.y), panelLeft, scene.width, scene.height, obstacles, 44, panelTopMax);
          card.style.left = panelLeft + "px";
          card.style.top = clamp(panelTop, 44, panelTopMax) + "px";
          card.style.display = "";
          card.setAttribute("data-placement", placement && placement.pin ? "pin-expanded" : "solved");
        } else {
          card.setAttribute("data-placement", "fallback");
        }
      }
      // Card dragging (same pattern as the v1 canvas runtime).
      if (!card.getAttribute("data-drag-bound")) {
        card.setAttribute("data-drag-bound", "true");
        bindCardDrag(card, ls);
      }
    }

    function bindCardDrag(el, ls) {
      var dragHandle = null;
      el.addEventListener("pointerdown", function (ev) {
        if (el.dataset.ink) return; // direct ink is placed, never dragged loose
        var handle = ev.target && ev.target.closest ? ev.target.closest("[data-hc-drag]") : null;
        if (!handle) return;
        if (ev.target && ev.target.closest && ev.target.closest("button,input")) return;
        dragHandle = { x: ev.clientX, y: ev.clientY, left: el.offsetLeft, top: el.offsetTop };
        el.setPointerCapture && el.setPointerCapture(ev.pointerId);
        ev.preventDefault();
      });
      el.addEventListener("pointermove", function (ev) {
        if (!dragHandle) return;
        var lsNow = activeLesson(state);
        if (!lsNow) return;
        var dragBottom = dockAwareBottom(safeCall(ad.getObstacles) || [], { height: root.clientHeight });
        lsNow.drag = {
          x: clamp(dragHandle.left + ev.clientX - dragHandle.x, 12, root.clientWidth - el.offsetWidth - 12),
          y: clamp(dragHandle.top + ev.clientY - dragHandle.y, 44, Math.max(44, dragBottom - el.offsetHeight))
        };
        el.style.left = Math.round(lsNow.drag.x) + "px";
        el.style.top = Math.round(lsNow.drag.y) + "px";
        if (typeof ad.onGeometryChanged === "function") {
          try { ad.onGeometryChanged({ lesson_id: lsNow.lessonId, dragged: true }); } catch (_e) {}
        }
      });
      var end = function () { dragHandle = null; };
      el.addEventListener("pointerup", end);
      el.addEventListener("pointercancel", end);
    }

    function clearCard() {
      cancelHandleDrag();
      stopMotionLoop();
      particleSims = {};
      beatRenderSpecs = {};
      animTime = 0;
      if (card && card.parentNode) card.parentNode.removeChild(card);
      card = null;
      cardBeatEls = {};
    }

    function clear() {
      stopMotionLoop();
      state = createLessonState();
      clearCard();
    }

    function dispose() {
      disposed = true;
      stopMotionLoop();
      clearCard();
      if (root && root.parentNode) root.parentNode.removeChild(root);
    }

    return {
      accept: accept,
      acceptAsset: acceptAsset,
      updateGeometry: function () { schedulePaint(); },
      clear: clear,
      dispose: dispose,
      getState: function () { return state; },
      getElement: function () { return root; },
      RECOVERY_HINT: RECOVERY_HINT
    };
  }

  return {
    VERSION: VERSION,
    RECOVERY_HINT: RECOVERY_HINT,
    ICON_PATHS: ICON_PATHS,
    createLessonState: createLessonState,
    cloneLessonState: cloneLessonState,
    applyLessonUpdate: applyLessonUpdate,
    applyLessonAsset: applyLessonAsset,
    reduceLessonEvent: reduceLessonEvent,
    computeView: computeView,
    composeFocusedBeat: composeFocusedBeat,
    createDrawing: createDrawing,
    expandPartitions: expandPartitions,
    renderBeatSvg: renderBeatSvg,
    measureLesson: measureLesson,
    inkPlacement: inkPlacement,
    inkHeightCap: inkHeightCap,
    chooseInkPlacement: chooseInkPlacement,
    INK_WIDTHS: INK_WIDTHS,
    initialParams: initialParams,
    snapToStep: snapToStep,
    stepGridMax: stepGridMax,
    declaredParams: declaredParams,
    revealTargets: revealTargets,
    quickCompositionOf: quickCompositionOf,
    quickLessonPlan: quickLessonPlan,
    wrapText: wrapText,
    fmtNum: fmtNum,
    createLessonCanvas: createLessonCanvas
  };
});
