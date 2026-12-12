// IPAUD Design Lab UI. Plain DOM built with createElement: every value from
// the project or a scan is set as text, never parsed as markup.
"use strict";

const TOKEN = document.querySelector('meta[name="lab-token"]').content;
const SEVERITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
const ROLES = ["color", "radius", "shadow", "space", "font", "size", "motion", "other"];
const $ = (id) => document.getElementById(id);
const state = { project: "", scan: null, tokens: [], original: "", role: "", reviews: [], preview: null,
  space: "visual", jobShown: {}, stories: [], picked: new Set() };
const MAX_STORIES_PER_CAPTURE = 30;

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}

function say(message, kind = "") {
  const s = $("status");
  s.textContent = message;
  s.dataset.kind = kind;
}

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Lab-Token": TOKEN },
    body: JSON.stringify(body),
  };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { status: res.status });
  return data;
}

// --- tabs -----------------------------------------------------------------

const TABS = ["audit", "history", "tokens", "visual", "motion"];
function showTab(name, focus = false) {
  for (const t of TABS) {
    const on = t === name;
    $(`tab-${t}`).setAttribute("aria-selected", String(on));
    $(`tab-${t}`).tabIndex = on ? 0 : -1;
    $(`panel-${t}`).hidden = !on;
  }
  if (focus) $(`tab-${name}`).focus();
  say("");
  if (name === "history" && !state.reviews.loaded) loadHistory();
  if (name === "tokens" && !state.original) loadTokens();
  if (name === "visual" && !state.visual) loadVisual();
  if (name === "motion" && !state.motion) loadMotion();
}
for (const t of TABS) $(`tab-${t}`).addEventListener("click", () => showTab(t));
document.querySelector(".tabs").addEventListener("keydown", (e) => {
  const i = TABS.findIndex((t) => $(`tab-${t}`).getAttribute("aria-selected") === "true");
  const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
  if (step) showTab(TABS[(i + step + TABS.length) % TABS.length], true);
});

// --- audit viewer ---------------------------------------------------------

function relPath(p) {
  return p.startsWith(state.project + "/") ? p.slice(state.project.length + 1) : p;
}

function absPath(p) {
  return p.startsWith("/") ? p : `${state.project}/${p}`;
}

function setScan(result, source) {
  if (!result || !Array.isArray(result.findings) || !result.summary) {
    say("That file is not Design Kit or AKOS scan JSON.", "error");
    return;
  }
  // A hand-edited or foreign file may hold odd entries: keep only well-formed ones.
  const findings = result.findings
    .filter((f) => f && typeof f.rule_id === "string" && SEVERITIES.includes(f.severity))
    .map((f) => ({ ...f, evidence: (Array.isArray(f.evidence) ? f.evidence : []).filter((e) => e && typeof e.path === "string") }));
  const dropped = result.findings.length - findings.length;
  result = { ...result, findings, errors: Array.isArray(result.errors) ? result.errors : [] };
  if (dropped) result.errors = [...result.errors, { phase: "viewer", message: `${dropped} malformed findings skipped` }];
  state.scan = result;
  state.evidence = null;
  $("evidence-counts").replaceChildren();
  $("attach-evidence").disabled = false;
  const rules = [...new Set(result.findings.map((f) => f.rule_id))].sort();
  const sel = $("f-rule");
  sel.replaceChildren(el("option", { value: "", text: "Any" }), ...rules.map((r) => el("option", { text: r })));
  for (const sev of SEVERITIES) {
    const n = result.findings.filter((f) => f.severity === sev).length;
    const dd = document.querySelector(`#counts .sev-${sev} dd`);
    dd.textContent = String(n);
    dd.toggleAttribute("data-zero", n === 0);
  }
  const s = result.summary;
  $("scan-meta").textContent =
    `${source} · ${result.mode || "akos"} mode · status ${result.status} · ` +
    `${s.rules_executed ?? "?"}/${s.rules_discovered ?? "?"} rules · ${s.findings} findings`;
  const errs = $("scan-errors");
  errs.replaceChildren();
  if (result.status === "error" || (result.errors || []).length) {
    errs.append(el("div", { class: "alert", role: "alert" },
      el("strong", { text: "Incomplete scan. Do not read the list below as clean." }),
      el("ul", {}, ...(result.errors || []).map((e) =>
        el("li", { text: `[${e.phase || "?"}] ${e.rule_id || ""} ${e.message || ""}` })))));
  }
  renderFindings();
}

function renderFindings() {
  const list = $("findings");
  const empty = $("findings-empty");
  if (!state.scan) return;
  const sev = $("f-severity").value, rule = $("f-rule").value, conf = $("f-confidence").value, rendered = $("f-rendered").value;
  const path = $("f-path").value.trim().toLowerCase();
  const shown = state.scan.findings
    .filter((f) => (!sev || f.severity === sev) && (!rule || f.rule_id === rule) && (!conf || f.confidence === conf))
    .filter((f) => !path || (f.evidence || []).some((e) => e.path.toLowerCase().includes(path)))
    .filter((f) => !rendered || (rendered === "untested" ? !rendering(f) || rendering(f).status === "untested" : (rendering(f) || {}).status === rendered))
    .sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity) || a.rule_id.localeCompare(b.rule_id));
  list.replaceChildren(...shown.map(findingItem));
  empty.hidden = shown.length > 0;
  empty.querySelector("h2").textContent = state.scan.findings.length ? "No findings match these filters" : "No findings";
  empty.querySelector("p").textContent = state.scan.findings.length
    ? "Clear a filter to see the rest."
    : state.scan.status === "ok" ? "The scan completed and no rule fired. Static rules only: still check the rendered page." : "See the errors above.";
}

const RENDERED = { matched: "matched in render (by name)", reproduced: "reproduced in render", not_reproduced: "not reproduced in render", untested: "not render-tested" };

function evidenceKey(rule, path, line) {
  return `${rule}|${path}|${line}`;
}

function rendering(f) {
  if (!state.evidence) return null;
  const ev = (f.evidence || [])[0] || {};
  return state.evidence.byKey.get(evidenceKey(f.rule_id, relPath(ev.path || ""), ev.line_start)) || null;
}

function renderedNote(r) {
  if (!r) return null;
  const matched = r.matched_by.map((m) => m.story
    ? `story ${m.story} (${m.check} at ${m.viewport}px, ${m.via})`
    : `${m.token} (${m.check} on ${m.route} at ${m.viewport}px)`).join(", ");
  return el("p", { class: `rendered-note rendered-${r.status}` },
    el("strong", { text: RENDERED[r.status] || r.status }),
    el("span", { text: ` · ${matched ? `matched by ${matched}` : r.reason || ""}${r.stale ? " · file changed after the capture" : ""}` }));
}

function findingItem(f) {
  const ev = (f.evidence || [])[0] || {};
  const loc = `${relPath(ev.path || "")}:${ev.line_start ?? "?"}`;
  return el("li", { class: `finding sev-${f.severity}` },
    el("div", { class: "finding-head" },
      el("span", { class: "sev", text: f.severity }),
      el("code", { class: "rule", text: f.rule_id }),
      el("span", { class: "conf", text: `Level ${f.level} · ${f.confidence}` })),
    el("h3", { text: f.title || f.rule_id }),
    el("a", { class: "loc", href: `vscode://file/${encodeURI(absPath(ev.path || ""))}:${ev.line_start || 1}`, text: loc }),
    ev.snippet ? el("pre", { class: "snippet", text: ev.snippet }) : null,
    f.detail ? el("p", { class: "detail", text: f.detail }) : null,
    renderedNote(rendering(f)),
    el("p", { class: "advice", text: f.recommendation || "" }));
}

$("filters").addEventListener("input", renderFindings);

$("attach-evidence").addEventListener("click", async () => {
  if (!state.scan) return;
  const btn = $("attach-evidence");
  btn.disabled = true;
  try {
    const ev = await api("/api/evidence", { scan: { mode: state.scan.mode, status: state.scan.status, findings: state.scan.findings } });
    state.evidence = { ...ev, byKey: new Map(ev.findings.map((x) => [evidenceKey(x.rule_id, x.path, x.line), x])) };
    const src = ev.sources;
    $("evidence-meta").textContent = src.visual_run || src.motion_at || src.story_run
      ? [src.visual_run && `Page run ${src.visual_run} (${src.visual_status || "–"}) of ${src.base_url || "?"}`,
         src.story_run && `story run ${src.story_run} (${src.story_status || "–"}) of ${src.storybook_url || "?"}`,
         src.motion_at && `motion comparison ${src.motion_at}`].filter(Boolean).join(" · ") + ". " +
        "Matched means a failing element shares an id or class with the finding's code, or a failing story renders " +
        "the finding's component (same file name): a lead, not proof. " +
        "Run files are local and unsigned, as trustworthy as the project folder. Saved to .ipaud/lab/evidence.json."
      : "No Visual run, story run or Motion comparison yet: capture in the Visual tab first. Saved to .ipaud/lab/evidence.json.";
    $("evidence-counts").replaceChildren(...Object.entries(ev.counts).map(([k, n]) =>
      el("div", { class: `rendered-${k}` }, el("dt", { text: RENDERED[k] }), el("dd", n ? { text: String(n) } : { text: "0", "data-zero": "" }))));
    renderFindings();
    say(`Rendered evidence attached: ${ev.counts.matched} matched, ${ev.counts.reproduced} reproduced.`, "ok");
  } catch (err) {
    say(`Evidence refused: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
});
$("filters").addEventListener("submit", (e) => e.preventDefault());

$("run-scan").addEventListener("click", async () => {
  const btn = $("run-scan");
  btn.disabled = true;
  btn.dataset.busy = "true";
  say("Scanning the project…");
  try {
    const r = await api("/api/scan", {});
    if (!r.ok) throw new Error(r.error);
    setScan(r.result, "live scan");
    say(r.note || `Scan finished (exit ${r.exit_code}).`, r.exit_code === 1 ? "error" : "");
  } catch (err) {
    say(`Scan failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
    delete btn.dataset.busy;
  }
});

$("open-json").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    setScan(JSON.parse(await file.text()), file.name);
    say(`Loaded ${file.name}.`);
  } catch (err) {
    say(`Could not read ${file.name}: ${err.message}`, "error");
  }
  e.target.value = "";
});

// --- history --------------------------------------------------------------

async function loadHistory() {
  say("Reading review history…");
  try {
    const { reviews } = await api("/api/history");
    state.reviews = Object.assign(reviews, { loaded: true });
    $("history-empty").hidden = reviews.length > 0;
    $("history-rows").replaceChildren(...reviews.map(historyRow));
    say(`${reviews.length} reviews.`);
  } catch (err) {
    say(`History unavailable: ${err.message}`, "error");
  }
}

function historyRow(r) {
  if (r.corrupt) {
    return el("tr", { class: "corrupt" }, el("td"), el("td", { text: r.id }),
      el("td", { colspan: "4", text: `corrupt: ${r.corrupt}` }));
  }
  const box = el("input", { type: "checkbox", "aria-label": `Compare ${r.id}`, onchange: renderCompare });
  box.dataset.id = r.id;
  return el("tr", {},
    el("td", {}, box),
    el("td", {}, el("code", { text: r.timestamp || r.id })),
    el("td", { text: r.type || "" }),
    el("td", {}, el("span", { class: `decision d-${String(r.decision ?? "").replace(/\s+/g, "-")}`, text: String(r.decision ?? "?") })),
    el("td", { text: r.profile || "" }),
    el("td", {}, el("button", { class: "link", text: "Open", onclick: () => openReport(r.id) })));
}

function renderCompare() {
  const ids = [...document.querySelectorAll("#history-rows input:checked")].map((b) => b.dataset.id);
  const box = $("compare");
  box.hidden = ids.length !== 2;
  if (ids.length !== 2) return;
  const [b, a] = ids.map((id) => state.reviews.find((r) => r.id === id)); // list is newest first
  const dims = [...new Set([...Object.keys(a.scores), ...Object.keys(b.scores)])].sort();
  box.replaceChildren(
    el("h2", { text: `${a.decision} → ${b.decision}` }),
    el("p", { class: "fineprint", text: `${a.id} → ${b.id}. Scores only: AKOS reports keep findings in prose.` }),
    el("table", {},
      el("thead", {}, el("tr", {}, ...["Dimension", "Before", "After", "Change"].map((h) => el("th", { scope: "col", text: h })))),
      el("tbody", {}, ...dims.map((d) => {
        const x = a.scores[d], y = b.scores[d];
        const delta = typeof x === "number" && typeof y === "number" ? y - x : null;
        return el("tr", {}, el("th", { scope: "row", text: d }), el("td", { text: x ?? "–" }), el("td", { text: y ?? "–" }),
          el("td", { class: delta > 0 ? "up" : delta < 0 ? "down" : "", text: delta === null ? "–" : (delta > 0 ? "+" : "") + delta }));
      }))));
}

async function openReport(id) {
  try {
    const r = await api(`/api/history/${encodeURIComponent(id)}`);
    $("report").hidden = false;
    $("report-title").textContent = `${r.metadata.type || "review"} · ${r.report.decision || ""} · ${id}`;
    $("report-body").textContent = r.markdown;
    $("report").scrollIntoView({ block: "start" });
  } catch (err) {
    say(`Could not open ${id}: ${err.message}`, "error");
  }
}

// --- tokens studio --------------------------------------------------------

async function loadTokens() {
  say("Reading tokens…");
  try {
    const { tokens, files_read, dark_style } = await api("/api/tokens");
    state.tokens = tokens.map((t) => ({ ...t, initial: t.value }));
    $("dark-style").value = dark_style;
    $("dark-style-note").textContent = tokens.some((t) => t.mode === "dark")
      ? `Preset to ${dark_style === "media" ? "the media query" : dark_style}, where this project's dark tokens are now.`
      : "No dark tokens found; .dark is the Tailwind and shadcn default.";
    state.original = JSON.stringify(tokens);
    renderTokens();
    say(`${tokens.length} tokens from ${files_read} stylesheets.`);
    api("/api/compare").then((c) => renderComparison(c.latest))
      .catch((err) => { $("compare-meta").textContent = `Last comparison unavailable: ${err.message}`; });
  } catch (err) {
    say(`Tokens unavailable: ${err.message}`, "error");
  }
}

function swatchColor(t) {
  if (t.role !== "color") return null;
  const v = /^\d/.test(t.value) ? `hsl(${t.value})` : t.value;
  return CSS.supports("color", v) ? v : null;
}

function renderTokens() {
  const shown = state.tokens.filter((t) => !state.role || t.role === state.role);
  $("tokens-empty").hidden = state.tokens.length > 0;
  $("token-rows").replaceChildren(...shown.map((t) => {
    const sw = el("span", { class: "swatch", "aria-hidden": "true" });
    const color = swatchColor(t);
    if (color) sw.style.setProperty("--swatch", color);
    else sw.classList.add("none");
    const input = el("input", { value: t.value, "aria-label": `${t.name} (${t.mode}) value`, maxlength: "500" });
    input.addEventListener("input", () => {
      t.value = input.value;
      input.closest("tr").classList.toggle("edited", t.value !== t.initial);
      const c = swatchColor(t);
      if (c) { sw.classList.remove("none"); sw.style.setProperty("--swatch", c); }
      state.preview = null;
      $("write").disabled = true;
    });
    const role = el("select", { "aria-label": `${t.name} role` }, ...ROLES.map((r) => el("option", { text: r })));
    role.value = t.role;
    role.addEventListener("change", () => { t.role = role.value; state.preview = null; $("write").disabled = true; });
    return el("tr", { class: t.value !== t.initial ? "edited" : "" },
      el("td", {}, sw),
      el("td", {}, el("code", { text: t.name }), t.conflict ? el("span", { class: "flag", title: "Defined again later with a different value", text: "conflict" }) : null),
      el("td", { text: t.mode }),
      el("td", {}, role),
      el("td", {}, input),
      el("td", { class: "src", text: t.source ? `${t.source.path}:${t.source.line}` : "added here" }));
  }));
  const chips = ["", ...ROLES].map((r) => {
    const n = state.tokens.filter((t) => !r || t.role === r).length;
    return el("button", { type: "button", "aria-pressed": String(state.role === r), text: `${r || "all"} ${n}`,
      onclick: () => { state.role = r; renderTokens(); } });
  });
  $("role-filter").replaceChildren(...chips);
}

$("reset-tokens").addEventListener("click", () => { state.original = ""; state.preview = null; $("write").disabled = true; loadTokens(); });

$("add-token").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = { name: $("new-name").value.trim(), value: $("new-value").value.trim(), mode: $("new-mode").value, role: $("new-role").value, initial: "" };
  if (state.tokens.some((x) => x.name === t.name && x.mode === t.mode)) {
    say(`${t.name} already exists for ${t.mode}.`, "error");
    return;
  }
  state.tokens.push(t);
  e.target.reset();
  state.preview = null;
  $("write").disabled = true;
  renderTokens();
  say(`Added ${t.name}.`);
});

function exportBody() {
  const target = document.querySelector('input[name="target"]:checked').value;
  return {
    target,
    path: (target === "tailwind" ? $("tw-path") : $("css-path")).value.trim(),
    dark_style: $("dark-style").value,
    profile: $("profile").value || null,
    tokens: state.tokens.map(({ name, value, mode, role }) => ({ name, value, mode, role })),
  };
}

function renderDiff(text) {
  const pre = $("diff");
  pre.hidden = false;
  pre.replaceChildren(...text.split("\n").map((line) => {
    const kind = line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---") ? "del" : "";
    return el("span", { class: kind, text: line + "\n" });
  }));
}

$("preview").addEventListener("click", async () => {
  try {
    const body = exportBody();
    const p = await api("/api/export/preview", body);
    state.preview = { ...body, base_sha256: p.base_sha256, path: body.path };
    renderDiff(p.diff);
    $("write").disabled = p.diff === "(no change)";
    $("write").textContent = p.exists ? `Replace ${p.path}` : `Create ${p.path}`;
    say(p.exists ? `Preview of changes to ${p.path}.` : `${p.path} does not exist yet; it will be created.`);
  } catch (err) {
    say(`Preview refused: ${err.message}`, "error");
  }
});

$("write").addEventListener("click", async () => {
  if (!state.preview) return;
  try {
    const r = await api("/api/export", { ...state.preview, confirm: true });
    say(`Wrote ${r.written}.`, "ok");
    state.preview = null;
    $("write").disabled = true;
  } catch (err) {
    say(err.status === 409 ? `${err.message}` : `Write refused: ${err.message}`, "error");
  }
});

for (const input of document.querySelectorAll('input[name="target"], #css-path, #tw-path, #dark-style, #profile')) {
  input.addEventListener("change", () => {
    state.preview = null;
    $("write").disabled = true;
    $("dark-style").disabled = exportBody().target === "design-md";  // the DESIGN.md table has no selectors
  });
}

// --- visual ---------------------------------------------------------------

// The Visual tab captures pages (/api/visual), Storybook stories (/api/components) or
// elements of pages (/api/elements), each with its own runs and baseline.
const storyOf = (route) => (/[?&]id=([^&]+)/.exec(route || "") || [])[1];
const routeLabel = (route) => (state.space === "components" && storyOf(route)
  && `${storyOf(route)}${/[?&]args=/.test(route) ? " with args" : ""}`) || route || "";
const targetLabel = (x) => (x.selector ? `${x.route} ${x.selector}` : routeLabel(x.route));
// "/pricing .plan-card" -> { route: "/pricing", selector: ".plan-card" }: the route ends at the first space.
const parseElements = (text) => text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
  const i = l.search(/\s/);
  return i < 0 ? { route: l, selector: "" } : { route: l.slice(0, i), selector: l.slice(i).trim() };
});

async function loadVisual(selectId) {
  try {
    const v = await api(`/api/${state.space}`);
    state.visual = v;
    $("visual-pending").hidden = v.available;
    $("visual-hint").textContent = v.hint || "";
    $("capture").disabled = !v.available;
    $("pw-info").textContent = v.available ? `Playwright from ${v.playwright_from} · node ${v.node}` : "";
    if (v.job && !state.jobShown[state.space]) {
      state.jobShown[state.space] = true;
      if (state.space === "components") {
        $("sb-base").value = v.job.base_url;
        state.picked = new Set(v.stories || []);
        $("sb-args").value = v.args || "";
        const g = v.globals || {};
        $("sb-global").value = g.name || "";
        $("sb-global-light").value = g.light || "light";
        $("sb-global-dark").value = g.dark || "dark";
        for (const b of document.querySelectorAll('input[name="state"]')) b.checked = (v.states || []).includes(b.value);
        renderStories();
      } else if (state.space === "elements") {
        $("el-base").value = v.job.base_url;
        $("el-list").value = (v.job.elements || []).map((e) => `${e.route} ${e.selector}`).join("\n");
      } else {
        $("cap-base").value = v.job.base_url;
        $("cap-routes").value = v.job.routes.join("\n");
      }
      for (const b of document.querySelectorAll('input[name="vp"]')) b.checked = v.job.viewports.includes(Number(b.value));
      for (const b of document.querySelectorAll('input[name="theme"]')) b.checked = v.job.themes.includes(b.value);
    }
    $("baseline-info").textContent = v.baseline
      ? `Baseline: run ${v.baseline.run_id}, approved ${v.baseline.approved_at}, ${v.baseline.shots.length} screenshots.`
      : "No baseline approved yet: the first approved run becomes the reference.";
    $("runs-empty").hidden = v.runs.length > 0;
    $("runs-empty-text").textContent = state.space === "components"
      ? "Start Storybook, load its stories, pick up to 30 and capture. Approve a run to make it the stories' baseline; it is separate from the pages' baseline."
      : state.space === "elements"
      ? "Start your dev server, list up to 30 elements (a route and a CSS selector each) and capture. Approve a run to make it the elements' baseline; it is separate from the pages' baseline."
      : "Start your dev server, list the routes to watch, and capture. Approve a run to make it the baseline; later captures are compared with it.";
    $("run-select").replaceChildren(...v.runs.map((r) => el("option", { value: r.id,
      text: `${r.id} · ${r.status}${r.status === "corrupt" ? "" : ` · ${r.shots} shots · ${r.failed_checks} failed checks · ${r.changed} changed`}` })));
    if (v.runs.length) {
      $("run-select").value = selectId || v.runs[0].id;
      showRun($("run-select").value);
    } else {
      $("run-detail").hidden = true;
      $("approve").disabled = true;
    }
  } catch (err) {
    say(`Visual unavailable: ${err.message}`, "error");
  }
}

async function showRun(id) {
  try {
    const run = await api(`/api/${state.space}/runs/${encodeURIComponent(id)}`);
    state.run = run;
    $("run-detail").hidden = false;
    $("approve").disabled = !(run.shots || []).some((s) => s.status === "ok");
    const job = run.job || {};
    $("run-meta").textContent = `${run.status}${run.error ? `: ${run.error}` : ""} · ${job.base_url || ""} · ` +
      `${(run.shots || []).length} screenshots · browser ${run.browser || "?"} · ` +
      `${run.blocked_requests || 0} external requests blocked${(run.blocked_hosts || []).length ? ` (${run.blocked_hosts.join(", ")})` : ""}`;
    const order = ["fail", "error", "n/a", "pass"];
    const checks = [...(run.checks || [])].sort((x, y) => order.indexOf(x.status) - order.indexOf(y.status));
    $("check-rows").replaceChildren(...checks.map((c) => el("tr", { class: `check-${c.status}` },
      el("td", {}, el("code", { text: c.check }), el("span", { class: "rule-ref", text: ` ${c.rule_id || "no static rule"}` })),
      el("td", {}, el("code", { text: targetLabel(c) })),
      el("td", { text: [c.viewport, c.theme, c.state].filter(Boolean).join(" · ") }),
      el("td", {}, el("span", { class: "result", text: c.status })),
      el("td", {}, el("span", { text: c.detail || "" }),
        (c.items || []).length ? el("ul", { class: "items" }, ...c.items.map((i) => el("li", {}, el("code", { text: i })))) : null))));
    renderShots();
  } catch (err) {
    say(`Could not open run ${id}: ${err.message}`, "error");
  }
}

function img(src, alt) {
  return el("a", { href: src, target: "_blank", rel: "noopener" }, el("img", { src, alt, loading: "lazy" }));
}

function renderShots() {
  const run = state.run;
  if (!run) return;
  const diffs = Object.fromEntries((run.diffs || []).map((d) => [d.name, d]));
  const changedOnly = $("changed-only").checked;
  const base = state.visual && state.visual.baseline;
  const shots = (run.shots || []).filter((s) => !changedOnly || ["changed", "size-changed", "new"].includes((diffs[s.name] || {}).status));
  $("shots").replaceChildren(...shots.map((s) => {
    const d = s.status === "skipped" ? { status: "skipped" } : diffs[s.name] || { status: base ? "not compared" : "no baseline" };
    const enc = encodeURIComponent(s.name);
    const label = d.ratio !== undefined ? `${d.status} · ${(d.ratio * 100).toFixed(2)}% of pixels` : d.status;
    const imgBase = `/api/${state.space}/image`;
    const what = targetLabel(s);
    const frames = s.status !== "ok" ? [el("p", { class: s.status === "skipped" ? "shot-note" : "shot-error", text: s.note || s.error || "capture failed" })] : [
      el("figure", {}, img(`${imgBase}/${run.id}/shots/${enc}`, `${what} at ${s.viewport}px, ${s.theme}${s.state ? `, ${s.state}` : ""}`), el("figcaption", { text: "this run" })),
      base && base.shots.includes(s.name) ? el("figure", {}, img(`${imgBase}/baseline/shots/${enc}`, `Baseline of ${what}`), el("figcaption", { text: "baseline" })) : null,
      ["changed", "size-changed"].includes(d.status) ? el("figure", {}, img(`${imgBase}/${run.id}/diff/${enc}`, `Changed pixels in ${what}`), el("figcaption", { text: "difference" })) : null,
    ];
    return el("li", { class: `shot diff-${d.status.replace(/\s+/g, "-")}` },
      el("h3", {}, el("code", { text: what }), el("span", { text: ` ${s.viewport}px · ${s.theme}${s.state ? ` · ${s.state}` : ""}` })),
      el("p", { class: "diff-status", text: label }),
      el("div", { class: "frames" }, ...frames));
  }));
}

$("run-select").addEventListener("change", (e) => showRun(e.target.value));
$("changed-only").addEventListener("change", renderShots);

$("capture-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const stories = state.space === "components";
  const elements = state.space === "elements";
  const body = {
    base_url: (stories ? $("sb-base") : elements ? $("el-base") : $("cap-base")).value.trim(),
    viewports: [...document.querySelectorAll('input[name="vp"]:checked')].map((b) => Number(b.value)),
    themes: [...document.querySelectorAll('input[name="theme"]:checked')].map((b) => b.value),
  };
  if (stories) {
    body.stories = [...state.picked];
    body.args = $("sb-args").value.trim();
    const name = $("sb-global").value.trim();
    if (name) body.theme_global = { name, light: $("sb-global-light").value.trim(), dark: $("sb-global-dark").value.trim() };
    body.states = [...document.querySelectorAll('input[name="state"]:checked')].map((b) => b.value);
    if (body.args && body.stories.length > MAX_STORIES_PER_CAPTURE / 2) {
      say(`With args each story is captured twice: pick at most ${MAX_STORIES_PER_CAPTURE / 2}.`, "error");
      return;
    }
  }
  else if (elements) body.elements = parseElements($("el-list").value);
  else body.routes = $("cap-routes").value.split("\n").map((r) => r.trim()).filter(Boolean);
  const targets = (body.stories || body.elements || body.routes).length;
  if (!targets) {
    say(stories ? "Pick at least one story." : elements ? "List at least one element." : "List at least one route.", "error");
    return;
  }
  const bare = (body.elements || []).find((x) => !x.selector);
  if (bare) {
    say(`Add a CSS selector after the route: ${bare.route}`, "error");
    return;
  }
  const btn = $("capture");
  btn.disabled = true;
  btn.dataset.busy = "true";
  say(`Capturing ${targets * body.viewports.length * body.themes.length} screenshots…`);
  try {
    const r = await api(`/api/${state.space}/capture`, body);
    say(r.status === "ok" ? `Captured run ${r.id}.` : `Run ${r.id}: ${r.status}${r.error ? ` (${r.error})` : ""}.`, r.status === "ok" ? "ok" : "error");
    await loadVisual(r.id);
  } catch (err) {
    say(`Capture refused: ${err.message}`, "error");
  } finally {
    btn.disabled = !(state.visual && state.visual.available);
    delete btn.dataset.busy;
  }
});

$("approve").addEventListener("click", async () => {
  const run = state.run;
  const n = (run.shots || []).filter((s) => s.status === "ok").length;
  if (!window.confirm(`Replace the baseline with run ${run.id} (${n} screenshots)? Later captures will be compared with it.`)) return;
  try {
    const b = await api(`/api/${state.space}/approve`, { run_id: run.id, confirm: true });
    say(`Baseline is now run ${b.run_id}.`, "ok");
    await loadVisual(run.id);
  } catch (err) {
    say(`Approve refused: ${err.message}`, "error");
  }
});

for (const radio of document.querySelectorAll('input[name="space"]')) {
  radio.addEventListener("change", () => {
    state.space = radio.value;
    $("pages-fields").hidden = state.space !== "visual";
    $("stories-fields").hidden = state.space !== "components";
    $("elements-fields").hidden = state.space !== "elements";
    state.run = null;
    loadVisual();
  });
}

function renderStories() {
  const q = $("story-filter").value.trim().toLowerCase();
  const shown = state.stories.filter((s) => !q || `${s.title} ${s.name} ${s.id}`.toLowerCase().includes(q));
  $("story-list").replaceChildren(el("legend", { text: "Stories" }), ...shown.slice(0, 300).map((s) => {
    const box = el("input", { type: "checkbox", value: s.id });
    box.checked = state.picked.has(s.id);
    box.addEventListener("change", () => {
      if (box.checked && state.picked.size >= MAX_STORIES_PER_CAPTURE) {
        box.checked = false;
        say(`Up to ${MAX_STORIES_PER_CAPTURE} stories per capture.`, "error");
        return;
      }
      if (box.checked) state.picked.add(s.id); else state.picked.delete(s.id);
      countStories(shown.length);
    });
    return el("label", { class: "inline story" }, box, ` ${s.title} / ${s.name}`);
  }));
  countStories(shown.length);
}

function countStories(shown) {
  if (!state.stories.length) return;
  $("story-count").textContent = `${state.picked.size} of ${MAX_STORIES_PER_CAPTURE} picked · ${state.stories.length} stories` +
    `${shown < state.stories.length ? `, ${shown} match the filter` : ""}${shown > 300 ? " (first 300 listed)" : ""}.`;
}

$("load-stories").addEventListener("click", (e) => busy(e.target, async () => {
  try {
    const r = await api("/api/components/stories", { base_url: $("sb-base").value.trim() });
    state.stories = r.stories;
    $("story-filter").disabled = false;
    renderStories();
    say(`${r.stories.length} stories from ${r.base_url}${r.index}${r.truncated ? " (list cut at 2000)" : ""}.`, "ok");
  } catch (err) {
    say(`Stories unavailable: ${err.message}`, "error");
  }
}));
$("story-filter").addEventListener("input", renderStories);

// --- shared: the dev server and routes set in the Visual tab -------------

async function visualTarget() {
  if (!state.visual) await loadVisual();
  const v = state.visual;
  if (!v || !v.available) throw new Error(v ? v.hint : "Visual tab unavailable");
  return {
    base_url: $("cap-base").value.trim(),
    routes: $("cap-routes").value.split("\n").map((r) => r.trim()).filter(Boolean),
  };
}

async function busy(btn, work) {
  btn.disabled = true;
  btn.dataset.busy = "true";
  try {
    await work();
  } finally {
    btn.disabled = false;
    delete btn.dataset.busy;
  }
}

// --- style comparator (tokens tab) ----------------------------------------

function edits() {
  return state.tokens.filter((t) => t.value !== t.initial).map(({ name, value, mode, role }) => ({ name, value, mode, role }));
}

function renderComparison(c) {
  if (!c) return;
  const job = c.job || {};
  $("compare-meta").textContent = `${c.status}${c.error ? `: ${c.error}` : ""} · ${job.viewport}px · ${job.theme} · ` +
    `${(job.tokens || []).map((t) => `${t.name}: ${t.value}`).join("; ")}`;
  $("compare-shots").replaceChildren(...(c.pages || []).map((p) => {
    const enc = encodeURIComponent(p.name);
    const src = (kind) => `/api/compare/image/${c.id}/${kind}/${enc}`;
    const changed = p.ratio > 0 || p.same_size === false;
    const label = p.status !== "ok" ? p.error || "failed"
      : changed ? `${(p.ratio * 100).toFixed(2)}% of pixels change${p.same_size === false ? " (page height changes)" : ""}`
        : "no visible change on this page";
    const frames = p.status !== "ok" ? [] : [
      el("figure", {}, img(src("a"), `${p.route} as it is`), el("figcaption", { text: "as it is" })),
      el("figure", {}, img(src("b"), `${p.route} with the edits`), el("figcaption", { text: "with the edits" })),
      changed ? el("figure", {}, img(src("diff"), `Pixels that change on ${p.route}`), el("figcaption", { text: "difference" })) : null,
    ];
    return el("li", { class: `shot ${p.status !== "ok" ? "diff-error" : changed ? "diff-changed" : "diff-same"}` },
      el("h3", {}, el("code", { text: p.route })),
      el("p", { class: "diff-status", text: label }),
      el("div", { class: "frames" }, ...frames));
  }));
}

$("run-compare").addEventListener("click", () => busy($("run-compare"), async () => {
  const changed = edits();
  if (!changed.length) {
    say("Edit a token value first: the comparison shows your edits against the page as it is.", "error");
    return;
  }
  try {
    const body = { ...(await visualTarget()), viewport: Number($("cmp-viewport").value), theme: $("cmp-theme").value, tokens: changed };
    say(`Rendering ${body.routes.length} routes before and after…`);
    const c = await api("/api/compare", body);
    renderComparison(c);
    say(c.status === "ok" ? "Comparison ready." : `Comparison ${c.status}${c.error ? `: ${c.error}` : ""}.`, c.status === "ok" ? "ok" : "error");
  } catch (err) {
    say(`Comparison refused: ${err.message}`, "error");
  }
}));

// --- motion ---------------------------------------------------------------

const SVG = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  return node;
}

// Unit square, y up; room above and below for overshoot.
function curvePath(c) {
  const X = (x) => (x * 100).toFixed(1);
  const Y = (y) => ((1 - y) * 100).toFixed(1);
  if (c.type === "bezier") {
    const [x1, y1, x2, y2] = c.points;
    return `M0,100 C${X(x1)},${Y(y1)} ${X(x2)},${Y(y2)} 100,0`;
  }
  const n = c.count;
  const jumps = { start: 1, "jump-start": 1, end: 0, "jump-end": 0, "jump-none": -1, "jump-both": 2 }[c.position] ?? 0;
  const levels = n + (jumps === 2 ? 1 : jumps === -1 ? -1 : 0);
  const first = jumps === 1 || jumps === 2 ? 1 : 0;
  let d = "", y = first / levels;
  for (let i = 0; i < n; i++) {
    d += `${i ? "L" : "M"}${X(i / n)},${Y(y)} L${X((i + 1) / n)},${Y(y)} `;
    y = Math.min(1, (first + i + 1) / levels);
  }
  return d;
}

function curveFigure(e) {
  const box = svg("svg", { viewBox: "-6 -12 112 124", class: "curve", "aria-hidden": "true" });
  box.append(svg("rect", { x: 0, y: 0, width: 100, height: 100, class: "curve-frame" }));
  if (e.curve) box.append(svg("path", { d: curvePath(e.curve), class: "curve-line" }));
  return box;
}

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
function play(track, easing) {
  const dot = track.firstChild;
  if (reduceMotion.matches) {
    say("Your system asks for reduced motion, so curves are drawn, not played.");
    return;
  }
  try {
    dot.animate([{ transform: "translateX(0)" }, { transform: `translateX(${track.clientWidth - dot.offsetWidth}px)` }],
      { duration: Number($("play-ms").value), easing, fill: "forwards" });
  } catch {
    say(`The browser cannot play "${easing}".`, "error");
  }
}

const ms = (n) => (n >= 1000 ? `${+(n / 1000).toFixed(2)}s` : `${+n.toFixed(2)}ms`);

function renderMotion(m) {
  const s = m.summary;
  const facts = [["Animations", s.animations], ["Transitions", s.transitions], ["Class lists", s.classes],
    ["Loops", s.loops], ["Durations", s.durations.length], ["Easings", s.easings.length]];
  $("motion-summary").replaceChildren(...facts.map(([k, v]) => el("div", { class: "fact" }, el("dt", { text: k }), el("dd", { text: String(v) }))));
  $("motion-meta").textContent = `${m.files_read} files read${m.truncated ? ", list cut at 2000 items" : ""} · ` +
    (s.reduced_motion_guard ? `reduced-motion handling found (${s.reduced_motion_rules} ${s.reduced_motion_rules === 1 ? "declaration" : "declarations"} in reduced-motion queries)` : "no reduced-motion handling found in any file");
  $("curves").replaceChildren(...s.easings.map((e) => {
    const track = el("span", { class: "track", "aria-hidden": "true" }, el("span", { class: "dot" }));
    return el("li", { class: "curve-card" }, curveFigure(e),
      el("p", {}, el("code", { text: e.value }), el("span", { class: "count-of", text: ` ×${e.count}` })),
      track,
      el("button", { type: "button", text: "Play", "aria-label": `Play ${e.value}`, onclick: () => play(track, e.value) }));
  }));
  const top = Math.max(...s.durations.map((d) => d.ms), 1);
  $("durations").replaceChildren(...s.durations.map((d) => {
    const bar = el("span", { class: "bar", "aria-hidden": "true" });
    bar.style.setProperty("--w", `${Math.max(2, (d.ms / top) * 100)}%`);
    return el("li", {}, el("span", { class: "dur", text: ms(d.ms) }), bar, el("span", { class: "count-of", text: `×${d.count}` }));
  }));
  $("motion-empty").hidden = m.items.length > 0;
  $("motion-rows").replaceChildren(...m.items.map((i) => el("tr", { class: i.reduced_motion === "block" ? "rm-rule" : "" },
    el("td", { class: "src", text: `${i.path}:${i.line}` }),
    el("td", { text: i.kind }),
    el("td", {}, el("code", { text: i.kind === "class" || i.kind === "keyframes" ? i.value : i.selector }),
      i.kind === "class" || i.kind === "keyframes" ? null : el("div", { class: "decl", text: `${i.property}: ${i.value}` })),
    el("td", { text: i.durations_ms.map(ms).join(", ") }),
    el("td", {}, el("code", { text: i.easings.join(", ") })),
    el("td", { text: i.infinite ? "infinite" : "" }),
    el("td", { text: { block: "inside the reduced-motion query", variant: "motion-safe / motion-reduce variant" }[i.reduced_motion] || "" }))));
  renderRendered(m.rendered);
}

function motionText(e) {
  if (!e) return "no motion";
  const parts = [];
  if (e.animation) parts.push(`animation ${e.animation.name} ${ms(e.animation.duration_ms)} × ${e.animation.iterations}`);
  if (e.transition) parts.push(`transition ${e.transition.property} ${ms(e.transition.duration_ms)}`);
  if (e.running) parts.push(`${e.running} running${e.loops ? ", looping" : ""}`);
  return parts.join(" · ") || "no motion";
}

const EFFECTS = { loops: "still loops", unchanged: "unchanged", reduced: "reduced", stops: "stops" };
function renderRendered(r) {
  if (!r) return;
  const job = r.job || {};
  $("rendered-meta").textContent = `${r.status}${r.error ? `: ${r.error}` : ""} · ${r.at || ""} · ${job.base_url || ""} at ${job.viewport}px · ` +
    `${r.blocked_requests || 0} external requests blocked. "Unchanged" is fine for colour fades; check the ones that move things.`;
  $("rendered").replaceChildren(...(r.routes || []).map((p) => {
    const counts = Object.keys(EFFECTS).map((k) => `${p.elements.filter((e) => e.effect === k).length} ${EFFECTS[k]}`).join(" · ");
    return el("section", { class: "rendered-route" },
      el("h3", {}, el("code", { text: p.route })),
      el("p", { class: "fineprint", text: p.error ? `Failed: ${p.error}` : `${p.elements.length} elements with motion · ${counts}` }),
      p.elements.length ? el("div", { class: "table-wrap" }, el("table", {},
        el("thead", {}, el("tr", {}, ...["Element", "Normally", "With reduced motion", "Effect"].map((h) => el("th", { scope: "col", text: h })))),
        el("tbody", {}, ...p.elements.map((e) => el("tr", { class: `effect-${e.effect}` },
          el("td", {}, el("code", { text: e.selector || "" })),
          el("td", { text: motionText(e.normal) }),
          el("td", { text: motionText(e.reduce) }),
          el("td", {}, el("span", { class: "result", text: EFFECTS[e.effect] || e.effect }))))))) : null);
  }));
}

async function loadMotion() {
  try {
    state.motion = await api("/api/motion");
    renderMotion(state.motion);
  } catch (err) {
    $("motion-meta").textContent = "";
    say(`Motion unavailable: ${err.message}`, "error");
  }
}

$("motion-render").addEventListener("click", () => busy($("motion-render"), async () => {
  try {
    const body = { ...(await visualTarget()), viewport: 1440 };
    say(`Loading ${body.routes.length} routes with and without reduced motion…`);
    const r = await api("/api/motion/render", body);
    renderRendered(r);
    say(r.status === "ok" ? "Reduced-motion comparison ready." : `Comparison ${r.status}${r.error ? `: ${r.error}` : ""}.`, r.status === "ok" ? "ok" : "error");
  } catch (err) {
    say(`Comparison refused: ${err.message}`, "error");
  }
}));

// --- boot -----------------------------------------------------------------

(async function boot() {
  $("new-role").replaceChildren(...ROLES.map((r) => el("option", { text: r })));
  try {
    const info = await api("/api/info");
    state.project = info.project;
    $("project-name").textContent = info.project.split("/").pop() || info.project;
    $("project-path").textContent = info.project;
    $("scan-mode").textContent = `scan: ${info.scan_mode}`;
    $("kit-version").textContent = `Kit ${info.kit_version}`;
    $("profile").append(...info.profiles.map((p) => el("option", { value: p.id, text: `${p.name} · ${p.best_for}` })));
  } catch (err) {
    $("project-name").textContent = "Lab server unreachable";
    say(`Could not reach the Lab server: ${err.message}`, "error");
  }
})();
