// IPAUD Design Lab browser runs. Started by lab/*.py with a JSON job on stdin;
// prints one JSON result on stdout. job.mode:
// - "capture" (visual.py): screenshots per route x viewport x theme, render
//   checks, pixel diffs against the approved baseline;
// - "motion" (motion.py): computed motion per element, without and with
//   reduced motion emulated;
// - "compare" (compare.py): each route before and after one constructed
//   stylesheet of token edits, and the pixel diff between them.
//
// Uses the user's own Playwright (resolved from job.playwright_from) and only
// loads the user's local dev server. Two layers keep traffic local:
// - every non-loopback connection goes to a proxy on a closed port, so it fails
//   at the network layer (redirects, WebSockets, workers, IP literals included);
//   only localhost, 127.0.0.1 and [::1] bypass it, so the dev server is reached;
// - request interception aborts and counts what the page asked for.
// Writes only into job.out_dir.
import { createHash } from "node:crypto";
import { createRequire } from "node:module";
import { mkdirSync, readFileSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);
const NAV_TIMEOUT = 30_000;
const SETTLE_MS = 400;
const MAX_TABS = 60;
const TINY_PX = 12;
const CHANNEL_TOLERANCE = 24; // antialiasing noise per channel, 0-255
const SAMPLE = 5; // elements listed per check for people
const MAX_TARGETS = 50; // elements recorded per check for matching with static findings
const MAX_ELEMENTS = 5000; // elements read per page by the design checks
const SCALE_THRESHOLD = 4; // distinct radii or shadows, as in the static rules
const PILL_PX = 999;
const MAX_PANELS = 50; // backdrop-filter panels measured per page
const MAX_GLASS_TEXT = 500; // text elements read inside panels per page
const DESIGN_BUDGET_MS = 10000; // in-page time for the design checks
const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const MAX_PAGE_HEIGHT = 8000; // full-page shots taller than this are clipped (and marked)
const DEAD_PROXY = "http://127.0.0.1:1";

const job = JSON.parse(readFileSync(0, "utf8"));
const require = createRequire(join(job.playwright_from, "noop.js"));
const { chromium } = require("playwright");

const isLocal = (url) => {
  try {
    const u = new URL(url);
    return ["data:", "blob:", "about:"].includes(u.protocol) || LOCAL_HOSTS.has(u.hostname);
  } catch {
    return false;
  }
};

// Readable and unique: /a/b and /a-b share a slug but not a hash.
const slug = (route) => `${(route.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "root").slice(0, 60)}` +
  `-${createHash("sha256").update(route).digest("hex").slice(0, 8)}`;
const base = new URL(job.base_url);
const target = (route) => {
  const u = new URL(route, base);
  if (u.origin !== base.origin) throw new Error(`route leaves ${base.origin}: ${route}`);
  return u.href;
};

// --- in-page checks (run inside the browser) --------------------------------

// Functions passed to page.evaluate are serialized: each carries its own helpers.
function pageChecks({ tinyPx, sample, maxTargets, scope }) {
  const root = scope ? document.querySelector(scope) : document.body;
  const nodes = scope ? [root, ...root.querySelectorAll("*")] : [...root.querySelectorAll("*")];
  const tgt = (el) => ({ tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100),
    classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) });
  const sel = (el) => {
    const id = el.id ? `#${el.id.slice(0, 100)}` : "";
    const cls = [...el.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("");
    return `${el.tagName.toLowerCase()}${id}${cls}`;
  };
  const width = window.innerWidth;
  const scrolls = (el) => {
    for (let p = el.parentElement; p; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX;
      if (o === "auto" || o === "scroll" || o === "hidden" || o === "clip") return true;
    }
    return false;
  };
  const wide = [];
  const tiny = [];
  const wideT = [];
  const tinyT = [];
  for (const el of nodes) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    if (r.right > width + 1 && !scrolls(el)) {
      wide.push(`${sel(el)} (right edge ${Math.round(r.right)}px)`);
      wideT.push(tgt(el));
    }
    const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    const cs = hasText && getComputedStyle(el);
    if (hasText && cs.clip === "auto" && r.width > 2 && r.height > 2) {  // visually hidden (sr-only) text is not read by eye
      const size = parseFloat(cs.fontSize);
      if (size < tinyPx) {
        tiny.push(`${sel(el)} (${size}px)`);
        tinyT.push(tgt(el));
      }
    }
  }
  return {
    overflow: { scrollWidth: document.documentElement.scrollWidth, width, items: wide.slice(0, sample), count: wide.length,
      targets: wideT.slice(0, maxTargets) },
    tiny: { items: tiny.slice(0, sample), count: tiny.length, targets: tinyT.slice(0, maxTargets) },
  };
}

// WCAG 2.5.8 Target Size (Minimum), AA: each pointer target is at least 24x24 CSS px, or a
// 24px circle centred on it meets no other target and no other undersized target's circle.
// Exempt: links inside a sentence (inline in a block with other text) and controls the
// browser draws (checkbox, radio with appearance: auto). A control's <label>s add to its target.
const TARGET_PX = 24;
const MAX_POINTER_TARGETS = 500;
function targetSize({ selector, px, sample, maxTargets, limit, scope }) {
  const name = (el) => {
    const named = `${el.id ? `#${el.id.slice(0, 100)}` : ""}${[...el.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("")}`;
    const words = !named && (el.getAttribute("aria-label") || el.innerText || el.value || "").trim().replace(/\s+/g, " ").slice(0, 30);
    return `${el.tagName.toLowerCase()}${named}${words ? ` "${words}"` : ""}`;
  };
  const tgt = (el) => ({ tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100),
    classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) });
  const box = (r) => ({ l: r.left + scrollX, t: r.top + scrollY, r: r.right + scrollX, b: r.bottom + scrollY });
  // Inline and sharing its block with text that belongs to no control: a link in a sentence,
  // not a row of footer links.
  const prosy = new Map();  // block -> has text of its own, read once per block
  const inSentence = (el) => {
    if (getComputedStyle(el).display !== "inline") return false;
    let block = el.parentElement;
    while (block && getComputedStyle(block).display.startsWith("inline")) block = block.parentElement;
    if (!block) return false;
    if (prosy.has(block)) return prosy.get(block);
    let prose = 0;
    const walk = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n && prose <= 3; n = walk.nextNode()) {
      if (!n.parentElement.closest(selector)) prose += n.textContent.replace(/\s+/g, "").length;
    }
    prosy.set(block, prose > 3);
    return prose > 3;
  };
  const root = scope ? document.querySelector(scope) : document;
  const seen = [...(scope && root.matches(selector) ? [root] : []), ...root.querySelectorAll(selector)];
  const list = [];
  let exempt = 0;
  for (const el of seen.slice(0, limit)) {
    const s = getComputedStyle(el);
    // A link wrapped over lines is as big as its largest line box, not their union.
    const r = [...el.getClientRects()].reduce((m, x) => (x.width * x.height > m.width * m.height ? x : m), el.getBoundingClientRect());
    if (el.matches(":disabled") || s.visibility === "hidden" || s.pointerEvents === "none" || r.width <= 2 || r.height <= 2) continue;
    if (inSentence(el) || (/^(checkbox|radio)$/.test(el.type) && s.appearance === "auto")) { exempt++; continue; }
    let b = box(r);
    if (b.r <= 0 || b.b <= 0 || b.l >= document.documentElement.scrollWidth) continue;  // moved off the page: not pressable
    for (const l of el.labels || []) {
      const lr = l.getBoundingClientRect();
      if (lr.width && lr.height) {
        const x = box(lr);
        b = { l: Math.min(b.l, x.l), t: Math.min(b.t, x.t), r: Math.max(b.r, x.r), b: Math.max(b.b, x.b) };
      }
    }
    list.push({ el, b, w: b.r - b.l, h: b.b - b.t, cx: (b.l + b.r) / 2, cy: (b.t + b.b) / 2 });
  }
  const half = px / 2;
  const meetsBox = (a, o) => {
    const dx = a.cx - Math.max(o.b.l, Math.min(a.cx, o.b.r));
    const dy = a.cy - Math.max(o.b.t, Math.min(a.cy, o.b.b));
    return dx * dx + dy * dy < half * half;
  };
  const small = list.filter((a) => a.w < px || a.h < px);
  let spaced = 0;
  const items = [];
  const targets = [];
  let failing = 0;
  for (const a of small) {
    const near = list.find((o) => o !== a && !o.el.contains(a.el) && !a.el.contains(o.el) &&
      (meetsBox(a, o) || ((o.w < px || o.h < px) && Math.hypot(a.cx - o.cx, a.cy - o.cy) < px)));
    if (!near) { spaced++; continue; }
    failing++;
    if (items.length < sample) items.push(`${name(a.el)} ${Math.round(a.w)}x${Math.round(a.h)} (next to ${name(near.el)})`);
    if (targets.length < maxTargets) targets.push(tgt(a.el));
  }
  return { measured: list.length, count: failing, spaced, exempt, items, targets, capped: seen.length > limit };
}

// WCAG 1.4.12 Text Spacing, AA: with line height 1.5, paragraph spacing 2em, letter spacing
// 0.12em and word spacing 0.16em forced, no text may be lost. Containers that clip (overflow
// hidden or clip, line clamp) are read before and after; one that cuts text that fitted
// before fails. The spacing comes from a constructed stylesheet, removed afterwards; when the
// page does not take it, nothing is judged.
const SPACING_CSS = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important;" +
  " transition: none !important; }" +
  " p { margin-bottom: 2em !important; }";
async function textSpacing({ css, sample, maxTargets, maxElements, scope }) {
  const root = scope ? document.querySelector(scope) : document.body;
  const nodes = scope ? [root, ...root.querySelectorAll("*")] : [...root.querySelectorAll("*")];
  const frame = () => new Promise((r) => { requestAnimationFrame(() => r()); setTimeout(r, 500); });
  const name = (el) => {
    const named = `${el.id ? `#${el.id.slice(0, 100)}` : ""}${[...el.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("")}`;
    const words = !named && (el.getAttribute("aria-label") || el.innerText || "").trim().replace(/\s+/g, " ").slice(0, 30);
    return `${el.tagName.toLowerCase()}${named}${words ? ` "${words}"` : ""}`;
  };
  const tgt = (el) => ({ tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100),
    classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) });
  const cuts = (el) => el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1;
  const hides = (v) => v === "hidden" || v === "clip";
  const boxes = [];
  let read = 0;
  for (const el of nodes) {
    if (read++ >= maxElements) break;
    const s = getComputedStyle(el);
    if (!hides(s.overflowX) && !hides(s.overflowY) && s.webkitLineClamp === "none") continue;
    const r = el.getBoundingClientRect();
    if (!el.textContent.trim()) continue;  // cheap first, before layout-bound reads
    if (r.width <= 2 || r.height <= 2 || s.clip !== "auto" || s.visibility === "hidden" || !(el.innerText || "").trim()) continue;
    boxes.push({ el, before: cuts(el) });
  }
  if (!boxes.length) return { applied: true, checked: 0, count: 0, already: 0, items: [], targets: [] };
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(css);
  sheet.ipaudSpacing = true;  // so a caller can take it out if this function dies half-way
  const kept = [...document.adoptedStyleSheets];  // a live array in Chrome: copy it, or the override stays
  const own = getComputedStyle(document.body).letterSpacing;
  const out = { applied: false };
  document.adoptedStyleSheets = [...kept, sheet];
  try {
    await frame();
    await frame();
    const size = parseFloat(getComputedStyle(document.body).fontSize);
    const now = parseFloat(getComputedStyle(document.body).letterSpacing) || 0;
    if (Math.abs(now - 0.12 * size) > 0.5) return out;  // a CSP or a shadow root kept it out
    const lost = boxes.filter((b) => !b.before && cuts(b.el));
    return Object.assign(out, { applied: true, checked: boxes.length, count: lost.length, already: boxes.filter((b) => b.before).length,
      items: lost.slice(0, sample).map((b) => `${name(b.el)} cuts its text`), targets: lost.slice(0, maxTargets).map((b) => tgt(b.el)) });
  } finally {
    document.adoptedStyleSheets = kept;
    // Taking `transition: none` away starts the page's own transitions back: end them now.
    for (const a of document.getAnimations()) if (a instanceof CSSTransition) try { a.finish(); } catch { /* not finishable */ }
    await frame();
    out.restored = getComputedStyle(document.body).letterSpacing === own;  // later checks must see the page's own spacing
  }
}

// Rendered counterparts of the design rules: transition-all, gradient text
// contrast, contrast through translucent panels, radius and shadow scales.
function designChecks({ sample, maxTargets, maxElements, threshold, pillPx, maxPanels, maxGlassText, budgetMs, scope }) {
  const root = scope ? document.querySelector(scope) : document.body;
  const nodes = scope ? [root, ...root.querySelectorAll("*")] : [...root.querySelectorAll("*")];
  const started = performance.now();
  const tgt = (el) => ({ tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100),
    classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) });
  const sel = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id.slice(0, 100)}` : ""}${[...el.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("")}`;
  // Any CSS colour to sRGB through a 1x1 canvas (oklch, color-mix and friends included).
  const ctx = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true });
  const rgba = (c) => {
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = "rgba(0, 0, 0, 0)";
    ctx.fillStyle = c;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3]));
  const lum = (c) => {
    const [r, g, b] = c.map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const needed = (s) => {
    const size = parseFloat(s.fontSize);
    return size >= 24 || (size >= 18.66 && Number(s.fontWeight) >= 700) ? 3 : 4.5;
  };
  const cs = getComputedStyle(document.documentElement).colorScheme;
  const dark = /\bdark\b/.test(cs) && (!/\blight\b/.test(cs) || matchMedia("(prefers-color-scheme: dark)").matches);
  const canvasBg = dark ? [18, 18, 18] : [255, 255, 255];
  // Solid colour behind an element, from its parent up; null when an image or gradient is in the way.
  const backdrop = (el) => {
    const layers = [];
    for (let p = el.parentElement; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.backgroundImage !== "none") return null;
      const c = rgba(s.backgroundColor);
      if (c[3] > 0) layers.push(c);
      if (c[3] >= 1) break;
    }
    return layers.reverse().reduce((bg, c) => over(c, bg), canvasBg);
  };
  const alphas = new WeakMap(); // background alpha per element, read once
  const alpha = (el) => {
    if (!alphas.has(el)) alphas.set(el, rgba(getComputedStyle(el).backgroundColor)[3]);
    return alphas.get(el);
  };
  const hasText = (el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
  const fmt = (n) => `${(Math.floor(n * 10 + 1e-9) / 10).toFixed(1)}:1`;  // floored: 2.99 never reads as 3.0

  const els = nodes.slice(0, maxElements).filter((el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  });
  const out = { transitionAll: { items: [], targets: [], count: 0 },
    gradient: { items: [], targets: [], count: 0, measured: 0, unmeasured: 0 },
    glass: { items: [], targets: [], count: 0, measured: 0, unmeasured: 0, panels: [] },
    radius: new Map(), shadow: new Map(), timedOut: false, glassCut: false };
  let glassText = 0;
  const add = (bucket, el, label) => {
    bucket.count++;
    if (bucket.items.length < sample) bucket.items.push(label);
    if (bucket.targets.length < maxTargets) bucket.targets.push(tgt(el));
  };
  const scale = (map, value, el) => {
    const e = map.get(value) || { count: 0, el };
    e.count++;
    map.set(value, e);
  };
  for (const [index, el] of els.entries()) {
    if (performance.now() - started > budgetMs) { out.timedOut = true; break; }
    const s = getComputedStyle(el);
    // transition: all
    const props = s.transitionProperty.split(",").map((x) => x.trim());
    const durs = s.transitionDuration.split(",").map((x) => parseFloat(x) || 0);
    if (props.some((p, i) => p === "all" && durs[i % durs.length] > 0)) add(out.transitionAll, el, sel(el));
    // gradient text
    const clip = s.backgroundClip === "text" || s.webkitBackgroundClip === "text";
    if (clip && /gradient\(/.test(s.backgroundImage) && el.textContent.trim()) {
      const stops = s.backgroundImage.match(/(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^()]*\)|#[0-9a-fA-F]{3,8}/g) || [];
      const bg = backdrop(el);
      if (!bg || !stops.length) out.gradient.unmeasured++;
      else {
        out.gradient.measured++;
        const worst = Math.min(...stops.map((c) => ratio(over(rgba(c), bg), bg)));
        const solid = rgba(s.color)[3] > 0 && rgba(s.webkitTextFillColor || s.color)[3] > 0;
        if (worst < needed(s)) add(out.gradient, el, `${sel(el)} (${fmt(worst)} at the weakest stop${solid ? "" : ", no solid colour"})`);
      }
    }
    // translucent panels: worst case, black or white content passing beneath the panel's own background
    const bf = s.backdropFilter && s.backdropFilter !== "none" ? s.backdropFilter : s.webkitBackdropFilter;
    if (bf && bf !== "none" && out.glass.panels.length >= maxPanels) out.glassCut = true;
    else if (bf && bf !== "none") {
      out.glass.panels.push(index);
      const own = rgba(s.backgroundColor);
      const bases = [[0, 0, 0], [255, 255, 255]].map((b) => over(own, b));
      let worst = null; // [ratio, needed] with the smallest ratio / needed
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_ELEMENT);
      for (let t = el; t; t = walk.nextNode()) {
        if (!hasText(t)) continue;
        if (++glassText > maxGlassText) { out.glassCut = true; break; }
        let blocked = false;  // an opaque layer between text and panel: not over the glass
        for (let p = t; p && p !== el && !blocked; p = p.parentElement) blocked = alpha(p) >= 0.85;
        if (blocked) continue;
        const ts = getComputedStyle(t);
        const fg = rgba(ts.color);
        if (fg[3] === 0) { out.glass.unmeasured++; continue; } // transparent fill (gradient text): its own check
        for (const b of bases) {
          const r = ratio(over(fg, b), b);
          if (!worst || r / needed(ts) < worst[0] / worst[1]) worst = [r, needed(ts)];
        }
      }
      if (worst) {
        out.glass.measured++;
        if (worst[0] < worst[1]) add(out.glass, el, `${sel(el)} (${fmt(worst[0])} in the worst case, needs ${worst[1]}:1)`);
      }
    }
    // radius and shadow scales
    const four = [s.borderTopLeftRadius, s.borderTopRightRadius, s.borderBottomRightRadius, s.borderBottomLeftRadius];
    // An organic shape (elliptical corners) is one radius style, not four radii.
    const elliptical = four.some((v) => v.includes(" "));
    const corners = new Set(elliptical && new Set(four).size > 1 ? [four.join(" / ")] : four);
    for (const corner of corners) {  // each value counted once per element
      if (corner === "0px" || corner.includes("%") || Math.max(...corner.split(/[\s/]+/).map(parseFloat)) >= pillPx) continue;
      scale(out.radius, corner, el);
    }
    if (s.boxShadow !== "none") scale(out.shadow, s.boxShadow.slice(0, 200), el);
  }
  const summarize = (map) => {
    const entries = [...map.entries()].sort((a, b) => b[1].count - a[1].count);
    return { distinct: entries.length, items: entries.slice(0, sample).map(([v, e]) => `${v} ×${e.count}`),
      targets: entries.slice(0, maxTargets).map(([, e]) => tgt(e.el)), fail: entries.length >= threshold };
  };
  return { ...out, radius: summarize(out.radius), shadow: summarize(out.shadow), elements: els.length };
}

// Count translucent panels whose look changes when reduced transparency is requested.
async function reducedTransparency(page, panels, scope) {
  if (!panels.length) return null;
  const read = () => page.evaluate(({ idx, scope }) => {
    const root = scope ? document.querySelector(scope) : document.body;
    const els = (scope ? [root, ...root.querySelectorAll("*")] : [...root.querySelectorAll("*")]).filter((el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
    return idx.map((i) => els[i] ? [getComputedStyle(els[i]).backdropFilter, getComputedStyle(els[i]).backgroundColor].join("|") : "");
  }, { idx: panels, scope });
  let cdp = null;
  try {
    const before = await read();
    cdp = await page.context().newCDPSession(page);
    await cdp.send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-transparency", value: "reduce" }] });
    const after = await read();
    return before.filter((b, i) => b !== after[i]).length;
  } catch {
    return null;
  } finally {
    // Always undo the emulation: it would otherwise outlive this route on the same page.
    if (cdp) {
      await cdp.send("Emulation.setEmulatedMedia", { features: [] }).catch(() => {});
      await cdp.detach().catch(() => {});
    }
  }
}

// Contrast of one control in its current state: its text against its own
// background (WCAG 1.4.3) and, when asked, its focus indicator (outline, else the
// widest box-shadow ring) against what is behind it (1.4.11, 3:1). Serialized
// alone into the page, so the colour helpers repeat designChecks'; textContrast reuses this
// function by source (a string evaluate, which page CSPs do not block).
function stateContrast(el, { indicator }) {
  const ctx = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true });
  const rgba = (c) => {
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = "rgba(0, 0, 0, 0)";
    ctx.fillStyle = c;
    ctx.fillRect(0, 0, 1, 1);
    const d = ctx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const over = (fg, bg) => [0, 1, 2].map((i) => fg[i] * fg[3] + bg[i] * (1 - fg[3]));
  const lum = (c) => {
    const [r, g, b] = c.map((v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  const cs = getComputedStyle(document.documentElement).colorScheme;
  const dark = /\bdark\b/.test(cs) && (!/\blight\b/.test(cs) || matchMedia("(prefers-color-scheme: dark)").matches);
  const canvasBg = dark ? [18, 18, 18] : [255, 255, 255];
  const backdrop = (node) => {
    const layers = [];
    for (let p = node.parentElement; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.backgroundImage !== "none") return null;
      const c = rgba(s.backgroundColor);
      if (c[3] > 0) layers.push(c);
      if (c[3] >= 1) break;
    }
    return layers.reverse().reduce((bg, c) => over(c, bg), canvasBg);
  };
  const COLOR = /(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^()]*\)|#[0-9a-fA-F]{3,8}|\btransparent\b/g;
  const LEADING_COLOR = new RegExp(`^(?:${COLOR.source})`);
  const TEXTURE_SHARE = 0.05;
  const MAX_CANDIDATES = 64;
  const splitTop = (str) => {  // split at commas outside parentheses
    const out = [];
    let depth = 0, from = 0;
    for (let i = 0; i < str.length; i++) {
      if (str[i] === "(") depth++;
      else if (str[i] === ")") depth--;
      else if (str[i] === "," && !depth) { out.push(str.slice(from, i).trim()); from = i + 1; }
    }
    return [...out, str.slice(from).trim()];
  };
  // Share of its tile a gradient layer paints, from hard px stops: a 1px dot in a 22px tile
  // or a 1.5px rule is texture, not a colour behind the text.
  // ponytail: px stops on horizontal or vertical linears and on circles only; any other
  // layer counts as whole (share 1), so it can only leave text unjudged, never pass it.
  const paintedShare = (layer, w, h) => {
    const m = /^(linear|radial)-gradient\((.*)\)$/s.exec(layer);
    if (!m || !w || !h) return 1;
    const args = splitTop(m[2]);
    let axis = h;
    if (m[1] === "radial" && LEADING_COLOR.test(args[0])) return 1;  // the default shape is an ellipse
    if (!LEADING_COLOR.test(args[0])) {
      const dir = args.shift();
      if (m[1] === "radial") { if (!/^circle\b/.test(dir)) return 1; }
      else if (/^(?:90|270)deg$|^to (?:left|right)$/.test(dir)) axis = w;
      else if (!/^(?:0|180)deg$|^to (?:top|bottom)$/.test(dir)) return 1;
    }
    const stops = [];
    for (const a of args) {
      const c = a.match(LEADING_COLOR);
      const pos = c ? a.slice(c[0].length).trim().split(/\s+/).filter(Boolean) : [];
      if (!c || !pos.length || pos.some((p) => !/^-?[\d.]+px$/.test(p))) return 1;
      const alpha = rgba(c[0])[3];
      for (const p of pos) stops.push({ at: Math.max(parseFloat(p), stops.length ? stops[stops.length - 1].at : -Infinity), alpha });
    }
    const last = stops[stops.length - 1];
    if (m[1] === "radial") {
      if (last.alpha > 0) return 1;
      const k = stops.findLastIndex((st) => st.alpha > 0);
      return k < 0 ? 0 : Math.PI * stops[k + 1].at ** 2 / (w * h);
    }
    let painted = (stops[0].alpha > 0 ? Math.max(stops[0].at, 0) : 0) + (last.alpha > 0 ? Math.max(axis - last.at, 0) : 0);
    for (let i = 1; i < stops.length; i++) if (stops[i - 1].alpha > 0 || stops[i].alpha > 0) painted += stops[i].at - stops[i - 1].at;
    return painted / axis;
  };
  const mid = (a, b) => {  // halfway, premultiplied as browsers blend gradients
    const al = (a[3] + b[3]) / 2;
    return al ? [0, 1, 2].map((i) => (a[i] * a[3] + b[i] * b[3]) / 2 / al).concat(al) : [0, 0, 0, 0];
  };
  const tile = (size, box) => {  // one layer's background-size, in px
    const [x, y = "auto"] = size.split(/\s+/);
    const len = (v, full) => (/px$/.test(v) ? parseFloat(v) : /%$/.test(v) ? full * parseFloat(v) / 100 : full);
    return [len(x, box.width), len(y, box.height)];
  };
  // What may sit behind text painted over gradients (a dotted page, a tinted hero): the
  // colours below with each gradient's stops laid over them, texture layers left out.
  // null for a url() image.
  const candidates = (node) => {
    const layers = [];
    for (let p = node; p; p = p.parentElement) {
      const ps = getComputedStyle(p);
      if (/url\(/.test(ps.backgroundImage)) return null;
      const box = p.getBoundingClientRect();
      const sizes = splitTop(ps.backgroundSize);
      const repeats = splitTop(ps.backgroundRepeat);
      // Each gradient layer, bottom first. One whose stops are all opaque and that tiles
      // without gaps hides what is under it, so that colour is no longer a candidate.
      const grads = ps.backgroundImage === "none" ? [] : splitTop(ps.backgroundImage)
        .map((layer, i) => ({ layer, size: sizes[i % sizes.length], repeat: repeats[i % repeats.length] }))
        .filter(({ layer, size }) => paintedShare(layer, ...tile(size, box)) >= TEXTURE_SHARE)
        .map(({ layer, repeat }) => {
          const stops = (layer.match(COLOR) || []).map(rgba);
          // Between two stops the colour is blended, and a blend can be darker or lighter than
          // both ends (red to green passes through a dark olive): the midpoints are tried too.
          const mids = stops.slice(1).map((b, i) => mid(stops[i], b));
          return { stops: [...stops, ...mids],
            covers: stops.length > 0 && stops.every((st) => st[3] >= 1) && /^(?:repeat|round)(?: (?:repeat|round))?$/.test(repeat) };
        }).reverse();
      const c = rgba(ps.backgroundColor);
      layers.push({ c, grads });
      if (c[3] >= 1) break;
    }
    let out = [canvasBg];
    for (const { c, grads } of layers.reverse()) {
      out = out.map((b) => (c[3] > 0 ? over(c, b) : b));
      for (const { stops, covers } of grads) {
        if (stops.length) out = out.flatMap((b) => [...(covers ? [] : [b]), ...stops.map((st) => over(st, b))]);
        if (out.length > MAX_CANDIDATES) return out;  // too many layers to try them all: the caller does not judge
      }
    }
    return out;
  };
  const s = getComputedStyle(el);
  const behind = backdrop(el);
  const own = rgba(s.backgroundColor);
  const surface = s.backgroundImage !== "none" || !behind ? null : own[3] > 0 ? over(own, behind) : behind;
  const size = parseFloat(s.fontSize);
  const needed = size >= 24 || (size >= 18.66 && Number(s.fontWeight) >= 700) ? 3 : 4.5;
  // WCAG 1.4.3 exempts disabled controls; opacity is not composited here, so a faded
  // control is not judged rather than passed.
  let faded = false;
  for (let p = el; p; p = p.parentElement) if (parseFloat(getComputedStyle(p).opacity) < 1) faded = true;
  const disabled = !!el.closest(':disabled, [aria-disabled="true"]');  // also text inside a disabled control or fieldset
  const fill = rgba(s.webkitTextFillColor || s.color);  // what the glyphs are painted with
  // Over gradients the text is judged only when it passes, or fails, over every colour that
  // may be behind it; a mix (a dark band under white text) is not judged.
  let mixed = false;
  let overGradient = null;
  if (!surface && !disabled && !faded) {
    const cands = candidates(el);
    if (cands && cands.length > MAX_CANDIDATES) mixed = true;
    else if (cands) {
      const rs = cands.map((b) => ratio(over(fill, b), b));
      const lo = Math.min(...rs), hi = Math.max(...rs);
      if (lo >= needed) overGradient = lo;
      else if (hi < needed) overGradient = hi;
      else mixed = true;
    }
  }
  const textWhy = disabled ? "disabled" : faded ? "faded by opacity" : !(el.innerText && el.innerText.trim()) ? "no text"
    : fill[3] === 0 ? "transparent text" : s.textShadow !== "none" ? "with a text shadow"
    : mixed ? "over a gradient it passes only in part"
    : !surface && overGradient === null ? "over an image" : "";
  const text = textWhy ? null : { ratio: surface ? ratio(over(fill, surface), surface) : overGradient, needed };
  // Only what focus itself changed is the indicator: a resting ring or border is not.
  let ring = null;
  let why = "focus changes no outline or ring";
  if (indicator) {
    const outlined = s.outlineStyle !== "none" && parseFloat(s.outlineWidth) >= 1 && rgba(s.outlineColor)[3] > 0;
    if (indicator.outline && outlined && s.outlineStyle === "auto") {
      why = "the browser's default ring";  // painted in two tones, not as its computed colour
    } else if (indicator.outline && outlined) {
      ring = { kind: "outline", color: rgba(s.outlineColor), bg: parseFloat(s.outlineOffset) < 0 ? surface : behind };
    } else if (indicator.shadow && s.boxShadow !== "none") {
      // Computed shadows read "rgb(…) 0px 0px 0px 4px[ inset]": a ring has no offset or blur;
      // the indicator is the widest outer spread.
      for (const part of s.boxShadow.split(/,(?![^(]*\))/)) {
        const color = (part.trim().match(/^[a-z-]+\([^)]*\)|^#\w+|^[a-z]+/i) || [])[0];
        const [x = 0, y = 0, blur = 0, spread = 0] = (part.match(/-?[\d.]+px/g) || []).map(parseFloat);
        if (!color || /\binset\b/.test(part) || spread < 1 || rgba(color)[3] === 0) continue;
        if (x || y || blur > 1) { why = "a soft or offset shadow"; continue; }
        if (!ring || spread > ring.spread) ring = { kind: "ring", color: rgba(color), bg: behind, spread };
      }
    }
  }
  const named = `${el.id ? `#${el.id.slice(0, 100)}` : ""}${[...el.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("")}`;
  // A control with no id or class is told apart by its text: `a "Pricing"`.
  const words = !named && (el.getAttribute("aria-label") || el.innerText || el.value || "").trim().replace(/\s+/g, " ").slice(0, 30);
  const label = `${el.tagName.toLowerCase()}${named}${words ? ` "${words}"` : ""}`;
  return {
    label, target: { tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100), classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) },
    text, textWhy,
    indicator: !indicator ? null : !ring ? { unmeasured: why } : !ring.bg ? { unmeasured: "image or gradient behind" }
      : { kind: ring.kind, ratio: ratio(over(ring.color, ring.bg), ring.bg) },
  };
}

// Floored to one decimal, so a ratio just under a threshold (2.99 against 3:1) never reads as meeting it.
const fmt = (n) => `${(Math.floor(n * 10 + 1e-9) / 10).toFixed(1)}:1`;
const INDICATOR_RATIO = 3;

// WCAG 1.4.3 at rest, page-wide: every visible element with text of its own, measured as
// state-contrast measures a control (`measure` is stateContrast, passed in source form).
// Gradient-filled text is left to gradient-text; text over an image or gradient, faded by
// opacity or on a disabled control is not judged. Failures are grouped by element and ratio.
const TEXT_BUDGET_MS = 5000;
function textContrast(measure, { sample, maxTargets, maxElements, budgetMs, scope }) {
  const start = performance.now();
  const groups = new Map();
  const targets = [];
  let measured = 0, unmeasured = 0, failing = 0, read = 0, cut = "";
  const why = new Map();  // reason -> count, for the detail
  const skip = (reason) => { unmeasured++; why.set(reason, (why.get(reason) || 0) + 1); };
  // Things painted that are not the text's ancestors: an <img> or video under a hero title, a
  // background image, a positioned panel with a fill. Text over one of them is not judged:
  // its real backdrop is not the ancestors' colour.
  const box = (r) => ({ l: r.left + scrollX, t: r.top + scrollY, r: r.right + scrollX, b: r.bottom + scrollY });
  const painters = [];
  for (const p of document.body.querySelectorAll("*")) {
    if (painters.length >= 1000 || performance.now() - start > budgetMs / 2) break;
    const ps = getComputedStyle(p);
    const filled = /^(absolute|fixed)$/.test(ps.position) && !/^(transparent|rgba\(.*,\s*0\))$/.test(ps.backgroundColor);
    if (!/^(img|video|canvas|svg|picture|iframe|object|embed)$/i.test(p.tagName) && ps.backgroundImage === "none" && !filled) continue;
    const r = p.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && ps.visibility !== "hidden" && ps.opacity !== "0") painters.push({ p, b: box(r) });
  }
  const overPainted = (el, b) => painters.some(({ p, b: o }) => !p.contains(el) && !el.contains(p) &&
    o.l < b.r && b.l < o.r && o.t < b.b && b.t < o.b);
  const root = scope ? document.querySelector(scope) : document.body;
  for (const el of scope ? [root, ...root.querySelectorAll("*")] : root.querySelectorAll("*")) {
    if (/^(script|style|noscript|template|option|title)$/i.test(el.tagName)) continue;
    if (![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue;
    if (read++ >= maxElements) { cut = `first ${maxElements} text elements`; break; }
    if (performance.now() - start > budgetMs) { cut = `stopped after ${budgetMs / 1000} s`; break; }
    const s = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (r.width <= 2 || r.height <= 2 || s.visibility === "hidden" || s.clip !== "auto") continue;  // not seen
    if (s.webkitBackgroundClip === "text" || s.backgroundClip === "text") { skip("gradient-filled"); continue; }
    if (overPainted(el, box(r))) { skip("over something painted that is not its ancestor"); continue; }
    const m = measure(el, { indicator: false });
    if (!m.text) { skip(m.textWhy); continue; }
    measured++;
    if (m.text.ratio >= m.text.needed) continue;
    failing++;
    const key = `${m.label} ${(Math.floor(m.text.ratio * 10 + 1e-9) / 10).toFixed(1)}:1 (needs ${m.text.needed}:1)`;
    const g = groups.get(key) || { n: 0, ratio: m.text.ratio };
    groups.set(key, { ...g, n: g.n + 1 });
    if (targets.length < maxTargets) targets.push(m.target);
  }
  const items = [...groups].sort((a, b) => a[1].ratio - b[1].ratio).slice(0, sample)
    .map(([k, g]) => (g.n > 1 ? `${k} x${g.n}` : k));
  const reasons = [...why].sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n} ${k}`).join(", ");
  return { measured, unmeasured, count: failing, items, targets, cut, reasons };
}

// WCAG 2.4.11 Focus Not Obscured: is the focused element entirely hidden by other content
// (a sticky header, a cookie bar)? Nine points inside its part in the viewport are hit-tested;
// a hit counts as covering only when that content paints something (a background, an image,
// text) and is not the element, its ancestor or its label. Invisible, visually hidden (2px or
// less, clipped) and pointer-events: none elements are not judged: hit-testing passes through them.
function focusObscured(el) {
  const ctx = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true });
  const alpha = (c) => {  // any CSS colour syntax Chrome serialises (rgba, oklab, color(), …)
    ctx.clearRect(0, 0, 1, 1);
    ctx.fillStyle = "rgba(0, 0, 0, 0)";
    ctx.fillStyle = c;
    ctx.fillRect(0, 0, 1, 1);
    return ctx.getImageData(0, 0, 1, 1).data[3];
  };
  const name = (n) => `${n.tagName.toLowerCase()}${n.id ? `#${n.id.slice(0, 100)}` : ""}` +
    `${[...n.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("")}`;
  const r = el.getBoundingClientRect();
  let faded = false;
  for (let p = el; p; p = p.parentElement) if (parseFloat(getComputedStyle(p).opacity) === 0) faded = true;
  const own = getComputedStyle(el);
  if (r.width <= 2 || r.height <= 2 || faded || own.visibility === "hidden" || own.pointerEvents === "none" ||
    own.clip !== "auto") return { state: "unmeasured" };
  const x0 = Math.max(0, r.left), x1 = Math.min(innerWidth, r.right);
  const y0 = Math.max(0, r.top), y1 = Math.min(innerHeight, r.bottom);
  if (x1 - x0 < 1 || y1 - y0 < 1) return { state: "offscreen" };
  const labels = [...(el.labels || [])];
  const paints = (hit) => {
    for (let p = hit; p && !p.contains(el); p = p.parentElement) {
      const s = getComputedStyle(p);
      if (parseFloat(s.opacity) === 0 || s.visibility === "hidden") return false;
      if (s.backgroundImage !== "none" || alpha(s.backgroundColor) > 0) return true;
      if (/^(img|video|canvas|svg|iframe|picture)$/i.test(p.tagName)) return true;
      if ([...p.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim())) return true;
    }
    return false;
  };
  const covers = (hit) => hit && !el.contains(hit) && !hit.contains(el) && !labels.some((l) => l.contains(hit)) && paints(hit);
  let covered = 0;
  let by = null;
  for (const fx of [0.1, 0.5, 0.9]) {
    for (const fy of [0.1, 0.5, 0.9]) {
      const hit = document.elementFromPoint(x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy);
      if (covers(hit)) { covered++; by = by || name(hit); }
    }
  }
  return { state: covered === 9 ? "hidden" : covered ? "partly" : "clear", by };
}

// Until the page stops scrolling (two animation frames at the same offset, at most ~1 s).
const scrollSettled = async () => {
  let last = "";
  for (let i = 0, same = 0; i < 60 && same < 2; i++) {
    await new Promise(requestAnimationFrame);
    const now = `${scrollX},${scrollY}`;
    same = now === last ? same + 1 : 0;
    last = now;
  }
};

// WCAG 2.1.2 No Keyboard Trap, level A. Tab past a page's last element lands on <body>; a
// walk that meets an element again before that is caught in a loop. Escape is then pressed:
// a modal that keeps focus on purpose lets it go (back to <body> or to an element before the
// loop); a loop that holds on is a trap. Elements are told apart in the page by a WeakMap.
const WALK_KEY = "ipaud.tabWalk";
// The element that really holds focus: through open shadow roots and same-origin frames
// (document.activeElement stays on the host or the <iframe> while focus moves inside).
// A cross-origin frame is opaque: it is neither recorded nor read.
async function walkStep(page, index) {
  return page.evaluate(({ key, index }) => {
    let el = document.activeElement;
    if (!el || el === document.body) return null;
    let opaque = false;
    for (;;) {
      if (el.shadowRoot && el.shadowRoot.activeElement) { el = el.shadowRoot.activeElement; continue; }
      if (/^(iframe|frame)$/i.test(el.tagName)) {
        let inner = null;
        try { inner = el.contentDocument && el.contentDocument.activeElement; } catch { /* cross-origin */ }
        if (inner && inner !== el.contentDocument.body) { el = inner; continue; }
        opaque = true;
      }
      break;
    }
    const label = `${el.tagName.toLowerCase()}${el.id ? `#${el.id.slice(0, 100)}` : ""}` +
      `${[...el.classList].slice(0, 2).map((c) => `.${c.slice(0, 100)}`).join("")}`;
    const nested = el !== document.activeElement || opaque;
    if (opaque) return { repeat: -1, nested, label };
    const seen = window[Symbol.for(key)];
    if (!seen) return null;  // the page navigated away mid-walk: the walk is over
    if (seen.has(el)) return { repeat: seen.get(el), nested, label };
    seen.set(el, index);
    return { repeat: -1, nested, label };
  }, { key: WALK_KEY, index });
}

// After Escape, focus leaves the loop when it reaches <body>, an element never met, an opaque
// frame or one met before the loop. Escape and these Tabs change the page (a menu or dialog may
// close), so the Tab walk must stay the last check on a loaded page.
async function escapesLoop(page, start, size) {
  await page.keyboard.press("Escape");
  for (let i = 0; i < size + 2; i++) {
    await page.keyboard.press("Tab");
    const step = await walkStep(page, Number.MAX_SAFE_INTEGER);
    if (!step || step.repeat < start) return true;
  }
  return false;
}

const focusTally = () => ({ visited: 0, missing: [], targets: [], text: tally(),
  contrast: { measured: 0, unmeasured: 0, items: [], targets: [], count: 0 },
  hidden: { measured: 0, partly: 0, offscreen: 0, unmeasured: 0, count: 0, items: [], targets: [] } });
const focusResult = (f) => ({ visited: f.visited, items: [...new Set(f.missing)].slice(0, SAMPLE), count: f.missing.length,
  targets: f.targets.slice(0, MAX_TARGETS), contrast: f.contrast, text: f.text, hidden: f.hidden });

// Reads the focused element into f: a visible change on focus, the indicator's and the text's
// contrast, and whether other content hides it. False when nothing is focused.
async function readFocus(page, f) {
  const r = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return null;
    const sig = () => {
      const s = getComputedStyle(el);
      return [s.outlineStyle, s.outlineWidth, s.outlineColor, s.boxShadow, s.borderColor, s.backgroundColor,
        s.color, s.textDecorationLine].join("|");
    };
    const ring = () => { const s = getComputedStyle(el); return [[s.outlineStyle, s.outlineWidth, s.outlineColor, s.outlineOffset].join("|"), s.boxShadow]; };
    const focused = sig();
    const [outlineOn, shadowOn] = ring();
    el.blur();
    const blurred = sig();
    const [outlineOff, shadowOff] = ring();
    el.focus({ preventScroll: true });
    const id = el.id ? `#${el.id}` : "";
    const cls = [...el.classList].slice(0, 2).map((c) => `.${c}`).join("");
    return { selector: `${el.tagName.toLowerCase()}${id}${cls}`, visible: focused !== blurred,
      outlineChanged: outlineOn !== outlineOff, shadowChanged: shadowOn !== shadowOff,
      target: { tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100), classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) } };
  });
  if (!r) return false;
  f.visited++;
  const handle = await page.evaluateHandle(() => document.activeElement);
  await handle.evaluate(settled, SETTLE_MS).catch(() => {});  // focus styles that transition
  const m = await handle.evaluate(stateContrast, { indicator: r.visible && { outline: r.outlineChanged, shadow: r.shadowChanged } })
    .then((v) => v, () => null).finally(() => handle.dispose());
  if (m) tallyText(f.text, m, "focused");
  await page.evaluate(scrollSettled).catch(() => {});  // smooth scrolling moves the element after Tab
  const active = await page.evaluateHandle(() => document.activeElement);
  const o = await active.evaluate(focusObscured).then((v) => v, () => null).finally(() => active.dispose());
  if (!o || o.state === "unmeasured") {
    f.hidden.unmeasured++;
  } else if (o.state === "offscreen") {
    f.hidden.offscreen++;  // a closed drawer or a moved-away link: a focus-visibility question, not 2.4.11
  } else {
    f.hidden.measured++;
    if (o.state === "partly") f.hidden.partly++;
    if (o.state === "hidden") {
      f.hidden.count++;
      if (f.hidden.items.length < SAMPLE) f.hidden.items.push(`${r.selector} hidden by ${o.by}`);
      if (f.hidden.targets.length < MAX_TARGETS) f.hidden.targets.push(r.target);
    }
  }
  if (!r.visible) {
    f.missing.push(r.selector);
    f.targets.push(r.target);
    return true;
  }
  if (!m) {
    f.contrast.unmeasured++;
  } else if (m.indicator.ratio === undefined) {
    f.contrast.unmeasured++;
  } else {
    f.contrast.measured++;
    if (m.indicator.ratio < INDICATOR_RATIO) {
      f.contrast.count++;
      if (f.contrast.items.length < SAMPLE) f.contrast.items.push(`${m.label} ${m.indicator.kind} ${fmt(m.indicator.ratio)}`);
      if (f.contrast.targets.length < MAX_TARGETS) f.contrast.targets.push(m.target);
    }
  }
  return true;
}

async function focusCheck(page) {
  const f = focusTally();
  const walk = { ended: false, loop: null, steps: 0, nested: 0 };
  await page.evaluate((key) => { window[Symbol.for(key)] = new WeakMap(); }, WALK_KEY);
  for (let i = 0; i < MAX_TABS; i++) {
    await page.keyboard.press("Tab");
    const step = await walkStep(page, walk.steps);
    if (!step) { walk.ended = true; break; }
    if (step.repeat >= 0) {
      const size = walk.steps - step.repeat;
      walk.loop = { at: step.label, size, escapes: await escapesLoop(page, step.repeat, size) };
      break;  // past a loop Tab reaches nothing new: the rest of the page is out of keyboard reach
    }
    walk.steps++;
    if (step.nested) { walk.nested++; continue; }  // inside a frame or shadow root: its host is not what is focused
    if (!(await readFocus(page, f))) break;
  }
  await page.evaluate((key) => { delete window[Symbol.for(key)]; }, WALK_KEY).catch(() => {});
  return { ...focusResult(f), walk };
}

// The controls of an element capture (the element itself included), or of the whole page.
const controls = (page, scope) => (scope
  ? page.locator(`css=${scope}`).first().locator(`:scope:is(${INTERACTIVE}), :scope :is(${INTERACTIVE})`)
  : page.locator(INTERACTIVE));

// Element captures: each visible control inside the element is focused in turn, after one Tab
// so the keyboard's focus-visible styles apply. Tab order and traps need the whole page.
async function focusScoped(page, scope) {
  const f = focusTally();
  let skipped = 0;
  await page.keyboard.press("Tab");
  const all = controls(page, scope);
  const total = await all.count();
  const n = Math.min(total, MAX_CONTROLS);
  for (let i = 0; i < n; i++) {
    const control = all.nth(i);
    try {
      if (!(await control.isVisible())) continue;
      await control.focus({ timeout: STATE_TIMEOUT });
      const on = await control.evaluate((el) => el === document.activeElement || el.contains(document.activeElement));
      if (!on || !(await readFocus(page, f))) skipped++;  // not focusable, or focus went elsewhere
    } catch {
      skipped++;  // re-rendered or detached under us: not focused, not judged
    }
  }
  return { ...focusResult(f), skipped, cap: total > MAX_CONTROLS };
}

// Text contrast of controls in a state, summed over a page.
const tally = () => ({ measured: 0, unmeasured: 0, skipped: 0, count: 0, items: [], targets: [] });
function tallyText(t, m, verb, rest) {
  if (!m.text) { t.unmeasured++; return; }
  t.measured++;
  if (m.text.ratio >= m.text.needed) return;
  t.count++;
  if (t.items.length < SAMPLE) {
    t.items.push(`${m.label} ${fmt(m.text.ratio)} ${verb}${rest && rest.text ? `, ${fmt(rest.text.ratio)} at rest` : ""}`);
  }
  if (t.targets.length < MAX_TARGETS) t.targets.push(m.target);
}

function stateCheck(base, state, t, cap) {
  const verb = state === "focus" ? "focused" : "hovered";
  return { ...base, state, check: "state-contrast", rule_id: null,
    status: t.count ? "fail" : t.measured ? "pass" : "n/a",
    detail: `${count(t.measured, "control", "controls")} ${verb} with text measured; ${t.count} below the WCAG ratio when ${verb}` +
      `${t.unmeasured ? `; ${t.unmeasured} not judged (disabled, faded by opacity, no text, or an image or gradient behind)` : ""}` +
      `${t.skipped ? `; ${t.skipped} could not be ${verb}` : ""}${cap ? ` (first ${cap})` : ""}`,
    items: t.items, targets: t.targets };
}

// Every element that animates or transitions, with its computed timing.
function motionInventory({ limit }) {
  const ms = (v) => Math.max(0, ...v.split(",").map((s) => {
    const n = parseFloat(s);
    return Number.isNaN(n) ? 0 : s.trim().endsWith("ms") ? n : n * 1000;
  }));
  const out = [];
  const all = document.querySelectorAll("*");
  for (let i = 0; i < all.length && out.length < limit; i++) {
    const el = all[i];
    const s = getComputedStyle(el);
    const running = el.getAnimations().filter((a) => a.playState === "running");
    const animated = s.animationName !== "none";
    const transMs = ms(s.transitionDuration);
    if (!animated && !transMs && !running.length) continue;
    const id = el.id ? `#${el.id}` : "";
    const cls = [...el.classList].slice(0, 2).map((c) => `.${c}`).join("");
    out.push({
      key: `${i}:${el.tagName}`,
      selector: `${el.tagName.toLowerCase()}${id}${cls}`.slice(0, 120),
      target: { tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100), classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) },
      animation: animated ? { name: s.animationName.slice(0, 80), duration_ms: ms(s.animationDuration),
        iterations: s.animationIterationCount.slice(0, 40), easing: s.animationTimingFunction.slice(0, 120) } : null,
      transition: transMs ? { property: s.transitionProperty.slice(0, 120), duration_ms: transMs,
        easing: s.transitionTimingFunction.slice(0, 120) } : null,
      running: running.length,
      loops: running.some((a) => a.effect && a.effect.getTiming().iterations === Infinity),
    });
  }
  return out;
}

async function motionCheck(page, scope) {
  return page.evaluate((scope) => document.getAnimations()
    .filter((a) => a.playState === "running" && a.effect && a.effect.getTiming().iterations === Infinity
      && (!scope || (a.effect.target && document.querySelector(scope).contains(a.effect.target))))
    .map((a) => {
      const t = a.effect.target;
      if (!t) return { label: "?", target: null };
      return { label: `${t.tagName.toLowerCase()}${t.id ? "#" + t.id : ""}${[...t.classList].slice(0, 2).map((c) => "." + c).join("")}`,
        target: { tag: t.tagName.toLowerCase(), id: t.id.slice(0, 100), classes: [...t.classList].slice(0, 12).map((c) => c.slice(0, 100)) } };
    }), scope ?? null);
}

// --- diff (canvas in a blank page: Chromium decodes the PNGs) ---------------

async function diffPng(page, aPath, bPath) {
  const a = readFileSync(aPath).toString("base64");
  const b = readFileSync(bPath).toString("base64");
  return page.evaluate(async ({ a, b, tol }) => {
    const load = (src) => new Promise((ok, fail) => {
      const img = new Image();
      img.onload = () => ok(img);
      img.onerror = () => fail(new Error("cannot decode image"));
      img.src = `data:image/png;base64,${src}`;
    });
    const [ia, ib] = await Promise.all([load(a), load(b)]);
    const w = Math.max(ia.width, ib.width), h = Math.max(ia.height, ib.height);
    const draw = (img) => {
      const c = new OffscreenCanvas(w, h);
      const x = c.getContext("2d");
      x.drawImage(img, 0, 0);
      return x.getImageData(0, 0, w, h).data;
    };
    const da = draw(ia), db = draw(ib);
    const out = new OffscreenCanvas(w, h);
    const ctx = out.getContext("2d");
    const od = ctx.createImageData(w, h);
    let changed = 0;
    for (let i = 0; i < da.length; i += 4) {
      const diff = Math.max(Math.abs(da[i] - db[i]), Math.abs(da[i + 1] - db[i + 1]),
        Math.abs(da[i + 2] - db[i + 2]), Math.abs(da[i + 3] - db[i + 3]));
      if (diff > tol) {
        changed++;
        od.data[i] = 230; od.data[i + 1] = 20; od.data[i + 2] = 60; od.data[i + 3] = 255;
      } else {
        const g = (db[i] + db[i + 1] + db[i + 2]) / 3;
        od.data[i] = od.data[i + 1] = od.data[i + 2] = 255 - (255 - g) * 0.25; od.data[i + 3] = 255;
      }
    }
    ctx.putImageData(od, 0, 0);
    const blob = await out.convertToBlob({ type: "image/png" });
    const bytes = new Uint8Array(await blob.arrayBuffer());
    let bin = "";
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return { ratio: changed / (w * h), sameSize: ia.width === ib.width && ia.height === ib.height, png: btoa(bin) };
  }, { a, b, tol: CHANNEL_TOLERANCE });
}

// --- run --------------------------------------------------------------------

async function openBrowser(result) {
  // Playwright proxies loopback too unless it is listed: only these go direct.
  const browser = await chromium.launch({ proxy: { server: DEAD_PROXY, bypass: "localhost,127.0.0.1,[::1]" } });
  result.browser = browser.version();
  const blocked = new Set();
  const newContext = (opts) => browser.newContext({ ...opts, serviceWorkers: "block" });
  const guard = async (context) => {
    await context.routeWebSocket(/.*/, (ws) => {
      if (isLocal(ws.url())) return ws.connectToServer();
      blocked.add(new URL(ws.url()).host);
      result.blocked_requests++;
      return ws.close();
    });
    await context.route("**/*", (route) => {
      if (isLocal(route.request().url())) return route.continue();
      blocked.add(new URL(route.request().url()).host);
      result.blocked_requests++;
      return route.abort();
    });
    return context;
  };
  return { browser, blocked, open: async (opts) => guard(await newContext(opts)), blank: () => newContext({}) };
}

const errorText = (err) => String(err.message || err).split("\n")[0];

// A story's theme can come from a Storybook toolbar global (?globals=theme:dark)
// as well as from prefers-color-scheme; the route (and the shot's name) stays the same.
function withGlobals(route, theme) {
  const g = job.storybook && job.storybook.globals;
  const value = g && (theme === "dark" ? g.dark : g.light);
  return value ? `${route}&globals=${encodeURIComponent(g.name)}:${encodeURIComponent(value)}` : route;
}

async function load(page, route, theme = job.themes ? job.themes[0] : "light") {
  const response = await page.goto(target(withGlobals(route, theme)), { waitUntil: "load", timeout: NAV_TIMEOUT });
  // A route the dev server does not have is a capture error, not a page to judge.
  if (response && response.status() >= 400) throw new Error(`the dev server answered HTTP ${response.status()} for ${route}`);
  if (job.storybook) await storyRendered(page);
  else await wake(page);
  await loadImages(page);
  await page.waitForTimeout(SETTLE_MS);
}

// Lazy images load when scrolled near, often after the shot is taken, so two captures of an
// unchanged page differ. Every image is loaded and decoded first, for IMAGES_MS at most.
const IMAGES_MS = 3000;
async function loadImages(page) {
  await page.evaluate(async (ms) => {
    const imgs = [...document.images].filter((i) => i.loading === "lazy" || !i.complete);
    for (const i of imgs) if (i.loading === "lazy") i.loading = "eager";
    await Promise.race([Promise.all(imgs.map((i) => i.decode().catch(() => {}))), new Promise((r) => setTimeout(r, ms))]);
  }, IMAGES_MS).catch(() => {});  // ponytail: a page that navigates meanwhile is shot as it lands
}

// Content revealed on scroll stays hidden (opacity 0) until it has been on screen: when
// some sits below the fold, bring
// the page through the viewport once, back to where it was (a #hash route keeps its place),
// and let the reveals finish. Scrolling stops after WAKE_SCROLL_MS (a very long or endless
// page is woken in part); finite time-based animations get WAKE_MS more.
const WAKE_STEPS = 60;  // half a viewport each: reveal triggers often sit well inside the screen
const WAKE_SCROLL_MS = 3000;
const WAKE_MS = 1500;
async function wake(page) {
  await page.evaluate(async ({ steps, budget, ms }) => {
    const frame = () => new Promise((r) => { requestAnimationFrame(() => setTimeout(r, 30)); setTimeout(r, 100); });
    // Only a page with something hidden below the fold has anything to wake: the others
    // (and their compositors) are left alone.
    const hidden = [...document.body.querySelectorAll("*")].slice(0, 5000)
      .some((el) => el.getBoundingClientRect().top >= innerHeight && getComputedStyle(el).opacity === "0");
    if (!hidden) return;
    const [start, from, step] = [performance.now(), scrollY, innerHeight / 2];
    const end = document.documentElement.scrollHeight;
    for (let i = 1; i <= steps && i * step < end && performance.now() - start < budget; i++) {
      scrollTo({ top: i * step, behavior: "instant" });
      await frame();
    }
    scrollTo({ top: from, behavior: "instant" });
    await frame();
    await Promise.race([
      Promise.all(document.getAnimations().filter((a) => a.timeline instanceof DocumentTimeline && a.effect
        && a.effect.getTiming().iterations !== Infinity).map((a) => a.finished.catch(() => {}))),
      new Promise((r) => setTimeout(r, ms)),
    ]);
  }, { steps: WAKE_STEPS, budget: WAKE_SCROLL_MS, ms: WAKE_MS })
    .catch(() => {});  // ponytail: a page that navigates mid-scroll is read as it lands, unwoken
}

// Storybook's preview marks <body> once a story has rendered (sb-show-main),
// failed (sb-show-errordisplay) or does not exist (sb-show-nopreview).
async function storyRendered(page) {
  await page.waitForFunction(() => ["sb-show-main", "sb-show-errordisplay", "sb-show-nopreview"]
    .some((c) => document.body && document.body.classList.contains(c)), null, { timeout: NAV_TIMEOUT });
  const failed = await page.evaluate(() => {
    if (document.body.classList.contains("sb-show-main")) return null;
    const msg = document.querySelector("#error-message, .sb-errordisplay_main, .sb-nopreview_main");
    return (msg ? msg.textContent : "").trim().slice(0, 300) || "the story did not render";
  });
  if (failed) throw new Error(`story did not render: ${failed}`);
}

// Interaction states of a story's first control: keyboard focus (focus-visible)
// and pointer hover, each on a fresh load so one state does not leak into the other.
const MAX_CONTROLS = 50;
const STATE_TIMEOUT = 5000;
const INTERACTIVE = 'a[href], button, input, select, textarea, summary, [role="button"], [role="link"], [tabindex]:not([tabindex="-1"])';

async function stateShots(page, route, width, theme, result) {
  for (const state of job.storybook.states || []) {
    const name = `${slug(route)}__${width}__${theme}__${state}.png`;
    const shot = { name, route, viewport: width, theme, state, status: "ok" };
    try {
      await load(page, route, theme);
      const root = page.locator("#storybook-root, #root").first();
      const scope = (await root.count()) ? root : page.locator("body");
      const all = scope.locator(INTERACTIVE);
      let control = null;
      for (let i = 0; i < Math.min(await all.count(), MAX_CONTROLS); i++) {
        if (await all.nth(i).isVisible()) { control = all.nth(i); break; }
      }
      if (!control) {
        Object.assign(shot, { status: "skipped", note: `no visible control to ${state}` });
      } else {
        const rest = await control.evaluate(stateContrast, { indicator: false });
        if (state === "focus") {
          await page.keyboard.press("Tab");  // keyboard focus: what :focus-visible styles
          const onControl = await control.evaluate((el) => el === document.activeElement || el.contains(document.activeElement));
          if (!onControl) await control.focus({ timeout: STATE_TIMEOUT });
        } else {
          await control.hover({ timeout: STATE_TIMEOUT });
        }
        await page.waitForTimeout(SETTLE_MS);
        await shoot(page, join(job.out_dir, "shots", name), width, shot);
        const now = await control.evaluate(stateContrast, { indicator: false }).catch(() => null);
        // The story re-rendered under us: keep the shot, drop the check.
        if (now) {
          const t = now.text;
          const verb = state === "focus" ? "focused" : "hovered";
          result.checks.push({ route, viewport: width, theme, state, check: "state-contrast", rule_id: null,
            status: !t ? "n/a" : t.ratio < t.needed ? "fail" : "pass",
            detail: !t ? `${now.label} not judged when ${verb}: ${now.textWhy}`
              : `${now.label} text ${fmt(t.ratio)} when ${verb}${rest.text ? `, ${fmt(rest.text.ratio)} at rest` : ""} (needs ${t.needed}:1)`,
            items: t && t.ratio < t.needed ? [`${now.label} ${fmt(t.ratio)}`] : [],
            targets: t && t.ratio < t.needed ? [now.target] : [] });
        }
      }
    } catch (err) {
      // A control that cannot be hovered or focused (an overlay, a moving target) is a
      // state not shot, not a failed capture: the run stays ok.
      Object.assign(shot, { status: "skipped", note: `could not ${state}: ${errorText(err).slice(0, 200)}` });
    }
    result.shots.push(shot);
    await page.mouse.move(0, 0).catch(() => {});
  }
}

// Hover each visible control of a page in turn and read its text contrast once its own
// transitions end (capped at SETTLE_MS; infinite animations are not waited for).
const MAX_HOVER = 20;
const HOVER_TIMEOUT = 1000;
const settled = (el, ms) => Promise.race([
  Promise.all(el.getAnimations({ subtree: true }).filter((a) => a.effect && a.effect.getTiming().iterations !== Infinity)
    .map((a) => a.finished.catch(() => {}))),
  new Promise((r) => setTimeout(r, ms)),
]);

// Park the pointer on a viewport point with no control under it, so nothing stays hovered.
async function parkPointer(page) {
  const p = await page.evaluate((sel) => {
    for (let y = 2; y < innerHeight; y += 40) {
      for (let x = 2; x < innerWidth; x += 40) {
        const el = document.elementFromPoint(x, y);
        if (!el || !el.closest(sel)) return [x, y];
      }
    }
    return [0, 0];
  }, INTERACTIVE).catch(() => [0, 0]);
  await page.mouse.move(p[0], p[1]).catch(() => {});
}

async function hoverCheck(page, scope) {
  const t = tally();
  const all = controls(page, scope);
  const total = await all.count();
  const n = Math.min(total, MAX_CONTROLS);
  let tried = 0;
  let i = 0;
  for (; i < n && tried < MAX_HOVER; i++) {
    const control = all.nth(i);
    if (!(await control.isVisible().catch(() => false))) continue;
    tried++;
    try {
      await parkPointer(page);  // the previous control may cover or contain this one
      await control.evaluate(settled, SETTLE_MS);
      const rest = await control.evaluate(stateContrast, { indicator: false });
      await control.hover({ timeout: HOVER_TIMEOUT });
      await control.evaluate(settled, SETTLE_MS);
      tallyText(t, await control.evaluate(stateContrast, { indicator: false }), "hovered", rest);
    } catch {
      t.skipped++;  // covered by an overlay, moved or re-rendered: not hovered, not judged
    }
  }
  await parkPointer(page);  // the Tab walk runs next on this page
  return { ...t, cap: i < n ? `${MAX_HOVER} visible controls` : total > MAX_CONTROLS ? `${MAX_CONTROLS} controls` : "" };
}

// Full-page screenshot, clipped (and marked) past MAX_PAGE_HEIGHT; an element capture shoots
// the element's own box.
async function shoot(page, path, width, record, scope) {
  if (scope) {
    // The element's box in page coordinates, clipped like a page past MAX_PAGE_HEIGHT.
    const box = await page.evaluate((s) => {
      const el = document.querySelector(s);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height };
    }, scope);
    if (!box) throw new Error(`the element ${scope} is gone`);
    if (box.width < 1 || box.height < 1) throw new Error(`the first match of ${scope} has no size (hidden or empty)`);
    if (box.height > MAX_PAGE_HEIGHT) {
      box.height = MAX_PAGE_HEIGHT;
      record.clipped_at = MAX_PAGE_HEIGHT;
    }
    await page.screenshot({ path, fullPage: true, clip: box, animations: "disabled" });
    return;
  }
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  const clip = height > MAX_PAGE_HEIGHT ? { x: 0, y: 0, width, height: MAX_PAGE_HEIGHT } : undefined;
  if (clip) record.clipped_at = MAX_PAGE_HEIGHT;
  await page.screenshot({ path, fullPage: true, clip, animations: "disabled" });
}

// The focus checks of a Tab walk (page, f.walk set) or of an element's controls focused in
// turn: visible change, indicator contrast, text contrast, not obscured.
function focusChecks(result, base, f) {
  result.checks.push({ ...base, check: "focus-visible", rule_id: "DK_FOCUS_OUTLINE_REMOVED",
    status: f.count ? "fail" : f.visited ? "pass" : "n/a",
    detail: `${f.walk ? `${f.visited} elements reached with Tab` : `${count(f.visited, "control", "controls")} of the element focused in turn`}; ` +
      `${f.count} show no visible change on focus` +
      `${f.walk && f.walk.nested ? `; ${f.walk.nested} inside a frame or shadow root (not read)` : ""}` +
      `${f.skipped ? `; ${f.skipped} could not be focused` : ""}`, items: f.items,
    targets: f.targets });
  const fc = f.contrast;
  result.checks.push({ ...base, check: "focus-contrast", rule_id: "DK_FOCUS_OUTLINE_REMOVED",
    status: fc.count ? "fail" : fc.measured ? "pass" : "n/a",
    detail: `${count(fc.measured, "focus indicator", "focus indicators")} measured against what is behind them; ` +
      `${fc.count} below ${INDICATOR_RATIO}:1${fc.unmeasured ? `; ${fc.unmeasured} not measurable (no outline or ring added on focus, ` +
      "the browser's default ring, a soft or offset shadow, or an image behind)" : ""}`,
    items: fc.items, targets: fc.targets });
  const cap = f.walk ? f.visited === MAX_TABS && `${MAX_TABS} Tab stops` : f.cap && `${MAX_CONTROLS} controls`;
  if (!job.storybook) result.checks.push(stateCheck(base, "focus", f.text, cap || ""));
  const fh = f.hidden;
  result.checks.push({ ...base, check: "focus-obscured", rule_id: null,
    status: fh.count ? "fail" : fh.measured ? "pass" : "n/a",
    detail: `${count(fh.measured, "focused element", "focused elements")} hit-tested; ${fh.count} entirely hidden by other content ` +
      `(WCAG 2.4.11)${fh.partly ? `; ${fh.partly} partly hidden` : ""}` +
      `${fh.offscreen ? `; ${fh.offscreen} outside the viewport when focused (a closed drawer or a moved-away link: check by hand)` : ""}` +
      `${fh.unmeasured ? `; ${fh.unmeasured} not judged (visually hidden, transparent or not hit-testable)` : ""}`,
    items: fh.items, targets: fh.targets });
}

// Element captures (job.elements): the first element matching a selector on a route; its
// matches are counted so a selector that also hits other elements is visible in the run.
// A component that renders after the load event (fetched data, Suspense, hydration) gets
// MATCH_MS to appear; an invalid selector fails at once with the browser's message.
const MATCH_MS = 5000;
async function matchElement(page, route, selector, shot) {
  await page.waitForFunction((s) => document.querySelector(s), selector, { timeout: MATCH_MS }).catch((err) => {
    if (!/Timeout/.test(errorText(err))) throw err;
  });
  const n = await page.evaluate((s) => document.querySelectorAll(s).length, selector);
  if (!n) throw new Error(`no element matches ${selector} on ${route}`);
  if (n > 1) Object.assign(shot, { matches: n, note: `${n} elements match; the first is captured` });
}

const captureTargets = () => job.elements || job.routes.map((route) => ({ route, selector: null }));

async function captureMode(b, result) {
  mkdirSync(join(job.out_dir, "shots"), { recursive: true });
  for (const theme of job.themes) {
    for (const width of job.viewports) {
      const context = await b.open({ viewport: { width, height: 900 }, colorScheme: theme });
      const page = await context.newPage();
      for (const { route, selector } of captureTargets()) {
        const scope = selector || undefined;
        const name = `${slug(selector ? `${route} ${selector}` : route)}__${width}__${theme}.png`;
        const shot = { name, route, ...(selector && { selector }), viewport: width, theme, status: "ok" };
        try {
          await load(page, route, theme);
          if (selector) await matchElement(page, route, selector, shot);
          await shoot(page, join(job.out_dir, "shots", name), width, shot, scope);
          const c = await page.evaluate(pageChecks, { tinyPx: TINY_PX, sample: SAMPLE, maxTargets: MAX_TARGETS, scope });
          const base = { route, ...(selector && { selector }), viewport: width, theme };
          result.checks.push({ ...base, check: "overflow", rule_id: "DK_FIXED_WIDTH_OVERFLOW",
            status: (scope ? c.overflow.count : c.overflow.scrollWidth > c.overflow.width) ? "fail" : "pass",
            detail: scope ? `${c.overflow.count} elements past the edge of a ${c.overflow.width}px viewport`
              : `page ${c.overflow.scrollWidth}px wide in a ${c.overflow.width}px viewport; ${c.overflow.count} elements past the edge`,
            items: c.overflow.items, targets: c.overflow.targets });
          if (theme === job.themes[0] && width === Math.min(...job.viewports)) {
            result.checks.push({ ...base, check: "tiny-text", rule_id: "DK_TINY_TEXT",
              status: c.tiny.count ? "fail" : "pass", detail: `${c.tiny.count} text elements under ${TINY_PX}px`, items: c.tiny.items, targets: c.tiny.targets });
            const ts = await page.evaluate(targetSize, { selector: INTERACTIVE, px: TARGET_PX, sample: SAMPLE, maxTargets: MAX_TARGETS,
              limit: MAX_POINTER_TARGETS, scope }).catch((err) => ({ error: errorText(err) }));
            if (ts.error) result.checks.push({ ...base, check: "target-size", rule_id: null, status: "error", detail: ts.error, items: [] });
            else result.checks.push({ ...base, check: "target-size", rule_id: null,
              status: ts.count ? "fail" : ts.measured ? "pass" : "n/a",
              detail: `${count(ts.measured, "pointer target", "pointer targets")} measured; ${ts.count} under ${TARGET_PX}x${TARGET_PX}px ` +
                `without the spacing WCAG 2.5.8 allows${ts.spaced ? `; ${ts.spaced} undersized but spaced enough` : ""}` +
                `${ts.exempt ? `; ${ts.exempt} exempt (links inside a sentence, browser-drawn checkboxes and radios)` : ""}` +
                `${ts.capped ? ` (first ${MAX_POINTER_TARGETS})` : ""}`,
              items: ts.items, targets: ts.targets });
            const sp = await page.evaluate(textSpacing, { css: SPACING_CSS, sample: SAMPLE, maxTargets: MAX_TARGETS, maxElements: MAX_ELEMENTS, scope })
              .catch((err) => ({ error: errorText(err) }));
            if (sp.error) {  // its finally may not have run: never leave the override for the checks after it
              await page.evaluate(() => { document.adoptedStyleSheets = document.adoptedStyleSheets.filter((x) => !x.ipaudSpacing); })
                .catch(() => {});
            }
            result.checks.push(sp.error ? { ...base, check: "text-spacing", rule_id: null, status: "error", detail: sp.error, items: [] }
              : !sp.applied ? { ...base, check: "text-spacing", rule_id: null, status: "n/a", items: [],
                detail: "the page did not take the WCAG 1.4.12 spacing override, so nothing was judged" }
              : { ...base, check: "text-spacing", rule_id: null, status: sp.count ? "fail" : sp.checked ? "pass" : "n/a",
                detail: `${count(sp.checked, "clipping container", "clipping containers")} with text read with WCAG 1.4.12 spacing ` +
                  `(line height 1.5, paragraphs 2em, letters 0.12em, words 0.16em); ${sp.count} cut text that fitted before` +
                  `${sp.already ? `; ${sp.already} already cut before (not counted)` : ""}` +
                  `${sp.restored === false ? "; the override could not be removed, later checks on this page may be off" : ""}`,
                items: sp.items, targets: sp.targets });
          }
          if (width === Math.max(...job.viewports)) {
            const d = await page.evaluate(designChecks, { sample: SAMPLE, maxTargets: MAX_TARGETS, maxElements: MAX_ELEMENTS,
              threshold: SCALE_THRESHOLD, pillPx: PILL_PX, maxPanels: MAX_PANELS, maxGlassText: MAX_GLASS_TEXT,
              budgetMs: DESIGN_BUDGET_MS, scope });
            const tc = await page.evaluate(`(${textContrast})(${stateContrast}, ${JSON.stringify({ sample: SAMPLE,
              maxTargets: MAX_TARGETS, maxElements: MAX_ELEMENTS, budgetMs: TEXT_BUDGET_MS, scope: scope ?? null })})`).catch((err) => ({ error: errorText(err) }));
            result.checks.push(tc.error ? { ...base, check: "text-contrast", rule_id: null, status: "error", detail: tc.error, items: [] } : {
              ...base, check: "text-contrast", rule_id: null, status: tc.count ? "fail" : tc.measured ? "pass" : "n/a",
              detail: `${count(tc.measured, "text element", "text elements")} measured at rest; ${tc.count} below the WCAG ratio ` +
                `(4.5:1, or 3:1 for large text)${tc.unmeasured ? `; ${tc.unmeasured} not judged (${tc.reasons})` : ""}` +
                `${tc.cut ? ` (${tc.cut})` : ""}`,
              items: tc.items, targets: tc.targets });
            const rt = await reducedTransparency(page, d.glass.panels, scope ?? null);
            const cut = d.timedOut ? ` (stopped after ${DESIGN_BUDGET_MS / 1000} s; later elements not read)`
              : d.elements >= MAX_ELEMENTS ? ` (first ${MAX_ELEMENTS} elements)` : "";
            const skipped = (n, why) => n ? `; ${n} not measurable (${why})` : "";
            result.checks.push({ ...base, check: "gradient-text", rule_id: "DK_GRADIENT_TEXT",
              status: d.gradient.count ? "fail" : d.gradient.measured ? "pass" : "n/a",
              detail: `${count(d.gradient.measured, "gradient-filled text element", "gradient-filled text elements")} measured against a solid background; ` +
                `${d.gradient.count} below the WCAG ratio at their weakest stop` +
                `${skipped(d.gradient.unmeasured, "image or gradient behind, or no colour stops")}${cut}`, items: d.gradient.items, targets: d.gradient.targets });
            result.checks.push({ ...base, check: "glass-contrast", rule_id: "DK_GLASS_NO_FALLBACK",
              status: d.glass.count ? "fail" : d.glass.measured ? "pass" : "n/a",
              detail: `${count(d.glass.panels.length, "panel", "panels")} with backdrop-filter; ${d.glass.count} with text below the WCAG ratio ` +
                `when black or white content passes beneath; reduced transparency changes ` +
                `${rt === null ? "nothing measurable (not emulated or no panels)" : `${rt} of ${d.glass.panels.length}`}` +
                `${skipped(d.glass.unmeasured, "transparent text fill")}` +
                `${d.glassCut ? ` (first ${MAX_PANELS} panels, ${MAX_GLASS_TEXT} text elements)` : ""}${cut}`,
              items: d.glass.items, targets: d.glass.targets });
            if (theme === job.themes[0]) {
              result.checks.push({ ...base, check: "transition-all", rule_id: "DK_TRANSITION_ALL",
                status: d.transitionAll.count ? "fail" : "pass",
                detail: `${count(d.transitionAll.count, "element transitions", "elements transition")} every property${cut}`,
                items: d.transitionAll.items, targets: d.transitionAll.targets });
              for (const [key, check, rule, what] of [["radius", "radius-scale", "DK_RADIUS_SCALE_DRIFT", "corner radii"],
                ["shadow", "shadow-scale", "DK_SHADOW_SCALE_DRIFT", "box shadows"]]) {
                const sc = d[key];
                result.checks.push({ ...base, check, rule_id: rule, status: sc.fail ? "fail" : "pass",
                  detail: `${sc.distinct} distinct rendered ${what} (scale drift from ${SCALE_THRESHOLD})${cut}`,
                  items: sc.items, targets: sc.targets });
              }
            }
          }
          // Pages: hover every visible control (stories shoot their first control instead).
          if (!job.storybook && width === Math.max(...job.viewports)) {
            const h = await hoverCheck(page, scope);
            result.checks.push(stateCheck(base, "hover", h, h.cap));
          }
          if (scope && theme === job.themes[0] && width === Math.max(...job.viewports)) {
            focusChecks(result, base, await focusScoped(page, scope));
          } else if (theme === job.themes[0] && width === Math.max(...job.viewports)) {
            const f = await focusCheck(page);
            focusChecks(result, base, f);
            const w = f.walk;
            const trapped = w.loop && !w.loop.escapes;
            result.checks.push({ ...base, check: "keyboard-trap", rule_id: null,
              status: trapped ? "fail" : (w.ended && w.steps) || w.loop ? "pass" : "n/a",
              detail: w.loop ? `focus loops among ${count(w.loop.size, "element", "elements")} from ${w.loop.at}; ` +
                  (w.loop.escapes ? "Escape lets it go (a dialog keeping focus on purpose)" : "Escape does not let it go (WCAG 2.1.2)")
                : w.ended && !w.steps ? "no element reachable with Tab"
                : w.ended ? `Tab went through ${count(w.steps, "element", "elements")} and left the page`
                : `${MAX_TABS} Tab stops without reaching the end or a loop: not decided`,
              items: trapped ? [`${w.loop.at} (loop of ${w.loop.size})`] : [], targets: [] });
          }
        } catch (err) {
          Object.assign(shot, { status: "error", error: errorText(err) });
        }
        result.shots.push(shot);
        if (job.storybook && shot.status === "ok" && theme === job.themes[0] && width === Math.max(...job.viewports)) {
          await stateShots(page, route, width, theme, result);
        }
      }
      await context.close();
    }
  }
  // Reduced motion: one pass per route (or element), emulated.
  const reduce = await b.open({ viewport: { width: Math.max(...job.viewports), height: 900 }, reducedMotion: "reduce" });
  const rpage = await reduce.newPage();
  for (const { route, selector } of captureTargets()) {
    const at = { route, ...(selector && { selector }) };
    try {
      await load(rpage, route);
      if (selector) await matchElement(rpage, route, selector, {});
      const running = await motionCheck(rpage, selector);
      result.checks.push({ ...at, viewport: Math.max(...job.viewports), theme: "reduced-motion", check: "reduced-motion",
        rule_id: "DK_MOTION_NO_REDUCED_MOTION", status: running.length ? "fail" : "pass",
        detail: `${running.length} infinite animations still running with reduced motion requested`,
        items: [...new Set(running.map((r) => r.label))].slice(0, SAMPLE),
        targets: running.map((r) => r.target).filter(Boolean).slice(0, MAX_TARGETS) });
    } catch (err) {
      result.checks.push({ ...at, check: "reduced-motion", rule_id: "DK_MOTION_NO_REDUCED_MOTION", status: "error",
        detail: errorText(err), items: [] });
    }
  }
  await reduce.close();

  // Diffs against the approved baseline.
  if (job.baseline_dir) {
    mkdirSync(join(job.out_dir, "diff"), { recursive: true });
    const blank = await (await b.blank()).newPage();
    for (const shot of result.shots) {
      if (shot.status !== "ok") continue;
      const before = join(job.baseline_dir, shot.name);
      if (!existsSync(before)) {
        result.diffs.push({ name: shot.name, status: "new" });
        continue;
      }
      try {
        const d = await diffPng(blank, before, join(job.out_dir, "shots", shot.name));
        const status = !d.sameSize ? "size-changed" : d.ratio === 0 ? "same" : "changed";
        if (status !== "same") writeFileSync(join(job.out_dir, "diff", shot.name), Buffer.from(d.png, "base64"));
        result.diffs.push({ name: shot.name, status, ratio: d.ratio });
      } catch (err) {
        result.diffs.push({ name: shot.name, status: "error", error: errorText(err) });
      }
    }
  }
}

async function motionMode(b, result) {
  const viewport = { width: job.viewport, height: 900 };
  const normal = await b.open({ viewport, reducedMotion: "no-preference" });
  const reduce = await b.open({ viewport, reducedMotion: "reduce" });
  const pages = [await normal.newPage(), await reduce.newPage()];
  for (const route of job.routes) {
    const entry = { route, normal: [], reduce: [], error: null };
    try {
      for (const [i, page] of pages.entries()) {
        await load(page, route);
        entry[i ? "reduce" : "normal"] = await page.evaluate(motionInventory, { limit: job.limit });
      }
    } catch (err) {
      entry.error = errorText(err);
    }
    result.routes.push(entry);
  }
}

async function compareMode(b, result) {
  for (const kind of ["a", "b", "diff"]) mkdirSync(join(job.out_dir, kind), { recursive: true });
  // The page keeps its own CSP: the edits go in as a constructed stylesheet,
  // which style-src does not govern, so no bypassCSP is needed.
  const context = await b.open({ viewport: { width: job.viewport, height: 900 }, colorScheme: job.theme });
  const page = await context.newPage();
  const blank = await (await b.blank()).newPage();
  for (const route of job.routes) {
    const name = `${slug(route)}__${job.viewport}__${job.theme}.png`;
    const entry = { name, route, status: "ok" };
    try {
      await load(page, route);
      await shoot(page, join(job.out_dir, "a", name), job.viewport, entry);
      await page.evaluate((css) => {
        const sheet = new CSSStyleSheet();
        sheet.replaceSync(css);
        document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
      }, job.css);
      await page.waitForTimeout(SETTLE_MS);
      await shoot(page, join(job.out_dir, "b", name), job.viewport, entry);
      const d = await diffPng(blank, join(job.out_dir, "a", name), join(job.out_dir, "b", name));
      entry.ratio = d.ratio;
      entry.same_size = d.sameSize;
      if (d.ratio > 0 || !d.sameSize) writeFileSync(join(job.out_dir, "diff", name), Buffer.from(d.png, "base64"));
    } catch (err) {
      Object.assign(entry, { status: "error", error: errorText(err) });
    }
    result.pages.push(entry);
  }
}

const MODES = { capture: captureMode, motion: motionMode, compare: compareMode };

async function main() {
  const mode = MODES[job.mode || "capture"];
  if (!mode) throw new Error(`unknown mode: ${job.mode}`);
  const result = { shots: [], checks: [], diffs: [], routes: [], pages: [], blocked_requests: 0, browser: "" };
  const b = await openBrowser(result);
  try {
    await mode(b, result);
  } finally {
    await b.browser.close();
  }
  result.blocked_hosts = [...b.blocked].sort().slice(0, 20);
  process.stdout.write(JSON.stringify(result));
}

main().catch((err) => {
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
});
