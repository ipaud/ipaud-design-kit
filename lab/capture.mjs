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
const MAX_TABS = 25;
const TINY_PX = 12;
const CHANNEL_TOLERANCE = 24; // antialiasing noise per channel, 0-255
const SAMPLE = 5; // elements listed per check for people
const MAX_TARGETS = 50; // elements recorded per check for matching with static findings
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
function pageChecks({ tinyPx, sample, maxTargets }) {
  const tgt = (el) => ({ tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100),
    classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) });
  const sel = (el) => {
    const id = el.id ? `#${el.id}` : "";
    const cls = [...el.classList].slice(0, 2).map((c) => `.${c}`).join("");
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
  for (const el of document.body.querySelectorAll("*")) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    if (r.right > width + 1 && !scrolls(el)) {
      wide.push(`${sel(el)} (right edge ${Math.round(r.right)}px)`);
      wideT.push(tgt(el));
    }
    const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (hasText) {
      const size = parseFloat(getComputedStyle(el).fontSize);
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

async function focusCheck(page) {
  const missing = [];
  const targets = [];
  let visited = 0;
  for (let i = 0; i < MAX_TABS; i++) {
    await page.keyboard.press("Tab");
    const r = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const sig = () => {
        const s = getComputedStyle(el);
        return [s.outlineStyle, s.outlineWidth, s.outlineColor, s.boxShadow, s.borderColor, s.backgroundColor,
          s.color, s.textDecorationLine].join("|");
      };
      const focused = sig();
      el.blur();
      const blurred = sig();
      el.focus({ preventScroll: true });
      const id = el.id ? `#${el.id}` : "";
      const cls = [...el.classList].slice(0, 2).map((c) => `.${c}`).join("");
      return { selector: `${el.tagName.toLowerCase()}${id}${cls}`, visible: focused !== blurred,
        target: { tag: el.tagName.toLowerCase(), id: el.id.slice(0, 100), classes: [...el.classList].slice(0, 12).map((c) => c.slice(0, 100)) } };
    });
    if (!r) break;
    visited++;
    if (!r.visible) {
      missing.push(r.selector);
      targets.push(r.target);
    }
  }
  return { visited, items: [...new Set(missing)].slice(0, SAMPLE), count: missing.length, targets: targets.slice(0, MAX_TARGETS) };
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

async function motionCheck(page) {
  return page.evaluate(() => document.getAnimations()
    .filter((a) => a.playState === "running" && a.effect && a.effect.getTiming().iterations === Infinity)
    .map((a) => {
      const t = a.effect.target;
      if (!t) return { label: "?", target: null };
      return { label: `${t.tagName.toLowerCase()}${t.id ? "#" + t.id : ""}${[...t.classList].slice(0, 2).map((c) => "." + c).join("")}`,
        target: { tag: t.tagName.toLowerCase(), id: t.id.slice(0, 100), classes: [...t.classList].slice(0, 12).map((c) => c.slice(0, 100)) } };
    }));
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

async function load(page, route) {
  await page.goto(target(route), { waitUntil: "load", timeout: NAV_TIMEOUT });
  await page.waitForTimeout(SETTLE_MS);
}

// Full-page screenshot, clipped (and marked) past MAX_PAGE_HEIGHT.
async function shoot(page, path, width, record) {
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  const clip = height > MAX_PAGE_HEIGHT ? { x: 0, y: 0, width, height: MAX_PAGE_HEIGHT } : undefined;
  if (clip) record.clipped_at = MAX_PAGE_HEIGHT;
  await page.screenshot({ path, fullPage: true, clip, animations: "disabled" });
}

async function captureMode(b, result) {
  mkdirSync(join(job.out_dir, "shots"), { recursive: true });
  for (const theme of job.themes) {
    for (const width of job.viewports) {
      const context = await b.open({ viewport: { width, height: 900 }, colorScheme: theme });
      const page = await context.newPage();
      for (const route of job.routes) {
        const name = `${slug(route)}__${width}__${theme}.png`;
        const shot = { name, route, viewport: width, theme, status: "ok" };
        try {
          await load(page, route);
          await shoot(page, join(job.out_dir, "shots", name), width, shot);
          const c = await page.evaluate(pageChecks, { tinyPx: TINY_PX, sample: SAMPLE, maxTargets: MAX_TARGETS });
          const base = { route, viewport: width, theme };
          result.checks.push({ ...base, check: "overflow", rule_id: "DK_FIXED_WIDTH_OVERFLOW",
            status: c.overflow.scrollWidth > c.overflow.width ? "fail" : "pass",
            detail: `page ${c.overflow.scrollWidth}px wide in a ${c.overflow.width}px viewport; ${c.overflow.count} elements past the edge`,
            items: c.overflow.items, targets: c.overflow.targets });
          if (theme === job.themes[0] && width === Math.min(...job.viewports)) {
            result.checks.push({ ...base, check: "tiny-text", rule_id: "DK_TINY_TEXT",
              status: c.tiny.count ? "fail" : "pass", detail: `${c.tiny.count} text elements under ${TINY_PX}px`, items: c.tiny.items, targets: c.tiny.targets });
          }
          if (theme === job.themes[0] && width === Math.max(...job.viewports)) {
            const f = await focusCheck(page);
            result.checks.push({ ...base, check: "focus-visible", rule_id: "DK_FOCUS_OUTLINE_REMOVED",
              status: f.count ? "fail" : f.visited ? "pass" : "n/a",
              detail: `${f.visited} elements reached with Tab; ${f.count} show no visible change on focus`, items: f.items,
              targets: f.targets });
          }
        } catch (err) {
          Object.assign(shot, { status: "error", error: errorText(err) });
        }
        result.shots.push(shot);
      }
      await context.close();
    }
  }
  // Reduced motion: one pass per route, emulated.
  const reduce = await b.open({ viewport: { width: Math.max(...job.viewports), height: 900 }, reducedMotion: "reduce" });
  const rpage = await reduce.newPage();
  for (const route of job.routes) {
    try {
      await load(rpage, route);
      const running = await motionCheck(rpage);
      result.checks.push({ route, viewport: Math.max(...job.viewports), theme: "reduced-motion", check: "reduced-motion",
        rule_id: "DK_MOTION_NO_REDUCED_MOTION", status: running.length ? "fail" : "pass",
        detail: `${running.length} infinite animations still running with reduced motion requested`,
        items: [...new Set(running.map((r) => r.label))].slice(0, SAMPLE),
        targets: running.map((r) => r.target).filter(Boolean).slice(0, MAX_TARGETS) });
    } catch (err) {
      result.checks.push({ route, check: "reduced-motion", rule_id: "DK_MOTION_NO_REDUCED_MOTION", status: "error",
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
