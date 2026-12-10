// IPAUD Design Lab UI. Plain DOM built with createElement: every value from
// the project or a scan is set as text, never parsed as markup.
"use strict";

const TOKEN = document.querySelector('meta[name="lab-token"]').content;
const SEVERITIES = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];
const ROLES = ["color", "radius", "shadow", "space", "font", "size", "motion", "other"];
const $ = (id) => document.getElementById(id);
const state = { project: "", scan: null, tokens: [], original: "", role: "", reviews: [], preview: null };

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

const TABS = ["audit", "history", "tokens", "visual"];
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
  const sev = $("f-severity").value, rule = $("f-rule").value, conf = $("f-confidence").value;
  const path = $("f-path").value.trim().toLowerCase();
  const shown = state.scan.findings
    .filter((f) => (!sev || f.severity === sev) && (!rule || f.rule_id === rule) && (!conf || f.confidence === conf))
    .filter((f) => !path || (f.evidence || []).some((e) => e.path.toLowerCase().includes(path)))
    .sort((a, b) => SEVERITIES.indexOf(a.severity) - SEVERITIES.indexOf(b.severity) || a.rule_id.localeCompare(b.rule_id));
  list.replaceChildren(...shown.map(findingItem));
  empty.hidden = shown.length > 0;
  empty.querySelector("h2").textContent = state.scan.findings.length ? "No findings match these filters" : "No findings";
  empty.querySelector("p").textContent = state.scan.findings.length
    ? "Clear a filter to see the rest."
    : state.scan.status === "ok" ? "The scan completed and no rule fired. Static rules only: still check the rendered page." : "See the errors above.";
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
    el("p", { class: "advice", text: f.recommendation || "" }));
}

$("filters").addEventListener("input", renderFindings);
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
    const { tokens, files_read } = await api("/api/tokens");
    state.tokens = tokens.map((t) => ({ ...t, initial: t.value }));
    state.original = JSON.stringify(tokens);
    renderTokens();
    say(`${tokens.length} tokens from ${files_read} stylesheets.`);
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
    path: $("css-path").value.trim(),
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

for (const input of document.querySelectorAll('input[name="target"], #css-path, #profile')) {
  input.addEventListener("change", () => { state.preview = null; $("write").disabled = true; });
}

// --- visual ---------------------------------------------------------------

async function loadVisual(selectId) {
  try {
    const v = await api("/api/visual");
    state.visual = v;
    $("visual-pending").hidden = v.available;
    $("visual-hint").textContent = v.hint || "";
    $("capture").disabled = !v.available;
    $("pw-info").textContent = v.available ? `Playwright from ${v.playwright_from} · node ${v.node}` : "";
    if (v.job && !state.jobShown) {
      state.jobShown = true;
      $("cap-base").value = v.job.base_url;
      $("cap-routes").value = v.job.routes.join("\n");
      for (const b of document.querySelectorAll('input[name="vp"]')) b.checked = v.job.viewports.includes(Number(b.value));
      for (const b of document.querySelectorAll('input[name="theme"]')) b.checked = v.job.themes.includes(b.value);
    }
    $("baseline-info").textContent = v.baseline
      ? `Baseline: run ${v.baseline.run_id}, approved ${v.baseline.approved_at}, ${v.baseline.shots.length} screenshots.`
      : "No baseline approved yet: the first approved run becomes the reference.";
    $("runs-empty").hidden = v.runs.length > 0;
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
    const run = await api(`/api/visual/runs/${encodeURIComponent(id)}`);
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
      el("td", {}, el("code", { text: c.check }), el("span", { class: "rule-ref", text: ` ${c.rule_id}` })),
      el("td", {}, el("code", { text: c.route || "" })),
      el("td", { text: [c.viewport, c.theme].filter(Boolean).join(" · ") }),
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
    const d = diffs[s.name] || { status: base ? "not compared" : "no baseline" };
    const enc = encodeURIComponent(s.name);
    const label = d.ratio !== undefined ? `${d.status} · ${(d.ratio * 100).toFixed(2)}% of pixels` : d.status;
    const frames = s.status !== "ok" ? [el("p", { class: "shot-error", text: s.error || "capture failed" })] : [
      el("figure", {}, img(`/api/visual/image/${run.id}/shots/${enc}`, `${s.route} at ${s.viewport}px, ${s.theme}`), el("figcaption", { text: "this run" })),
      base && base.shots.includes(s.name) ? el("figure", {}, img(`/api/visual/image/baseline/shots/${enc}`, `Baseline of ${s.route}`), el("figcaption", { text: "baseline" })) : null,
      ["changed", "size-changed"].includes(d.status) ? el("figure", {}, img(`/api/visual/image/${run.id}/diff/${enc}`, `Changed pixels in ${s.route}`), el("figcaption", { text: "difference" })) : null,
    ];
    return el("li", { class: `shot diff-${d.status.replace(/\s+/g, "-")}` },
      el("h3", {}, el("code", { text: s.route }), el("span", { text: ` ${s.viewport}px · ${s.theme}` })),
      el("p", { class: "diff-status", text: label }),
      el("div", { class: "frames" }, ...frames));
  }));
}

$("run-select").addEventListener("change", (e) => showRun(e.target.value));
$("changed-only").addEventListener("change", renderShots);

$("capture-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    base_url: $("cap-base").value.trim(),
    routes: $("cap-routes").value.split("\n").map((r) => r.trim()).filter(Boolean),
    viewports: [...document.querySelectorAll('input[name="vp"]:checked')].map((b) => Number(b.value)),
    themes: [...document.querySelectorAll('input[name="theme"]:checked')].map((b) => b.value),
  };
  const btn = $("capture");
  btn.disabled = true;
  btn.dataset.busy = "true";
  say(`Capturing ${body.routes.length * body.viewports.length * body.themes.length} screenshots…`);
  try {
    const r = await api("/api/visual/capture", body);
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
    const b = await api("/api/visual/approve", { run_id: run.id, confirm: true });
    say(`Baseline is now run ${b.run_id}.`, "ok");
    await loadVisual(run.id);
  } catch (err) {
    say(`Approve refused: ${err.message}`, "error");
  }
});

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
