(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const DARK = matchMedia("(prefers-color-scheme: dark)").matches;
const LAYERS = ["Presentation", "Business", "Data", "Utility", "Tests", "Unclassified"];
const LAYER_COLOR = { Presentation: "#2F6FDE", Business: "#0B7A6D", Data: "#98680F", Utility: "#6F58AD", Tests: "#5F6D75", Unclassified: "#6B777D" };
const MODE_HELP = {
  grounded: "The AI gets this function's code plus its callers and callees from the graph.",
  ai_only: "The AI sees only this function's code. Use it as the baseline to compare against.",
  heuristic: "Written from the graph by rules, with no AI model involved.",
};
const S = { pid: null, sum: null, funcs: [], arch: null, cy: null, cur: null, view: "welcome", color: "layer",
            sort: { key: "complexity", dir: -1 }, mode: "heuristic", llm: document.body.dataset.llm || "none", archDrawn: false };

if (typeof mermaid !== "undefined") mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: DARK ? "dark" : "neutral" });

/* ---------- helpers ---------- */
async function api(url, opts) {
  let r;
  try { r = await fetch(url, opts); } catch (e) { throw new Error("Could not reach the CodeAtlas server. Is `python run.py` still running?"); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : r.statusText);
  return data;
}
let toastTimer;
function toast(msg, kind) {
  const t = $("#toast"); t.textContent = msg; t.className = kind || ""; t.hidden = false;
  clearTimeout(toastTimer); if (kind === "info") toastTimer = setTimeout(() => (t.hidden = true), 3500);
}
const chip = (q) => `<button type="button" class="chip${q === S.cur ? " sel" : ""}" data-fn="${esc(q)}" title="${esc(q)}">${esc(q)}</button>`;
const short = (q) => q.split(".").slice(-2).join(".");
const layerOf = (m) => (S.arch && S.arch.metrics[m] && S.arch.metrics[m].layer) || "Unclassified";
const hash = (s) => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
const moduleColor = (m) => `hsl(${hash(m) % 360},55%,${DARK ? 62 : 42}%)`;
const nodeColor = (m) => (S.color === "layer" ? LAYER_COLOR[layerOf(m)] || LAYER_COLOR.Unclassified : moduleColor(m));
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

/* ---------- loading ---------- */
function busy(on) { $$("#btn-sample,#gh-form button,#paste-form button,#drop").forEach((e) => { if (e.disabled !== undefined) e.disabled = on; }); }
async function load(promise) {
  busy(true); toast("Analysing the code...", "info");
  try {
    const sum = await promise;
    S.pid = sum.id; S.sum = sum; S.cy = null; graphP = null; S.cur = null; S.archDrawn = false;
    [S.funcs, S.arch] = await Promise.all([api(`/api/projects/${S.pid}/functions`), api(`/api/projects/${S.pid}/architecture`)]);
    document.body.classList.add("has-project");
    $$(".rail-btn").forEach((b) => (b.disabled = false));
    $("#btn-new").hidden = false;
    $("#proj-name").textContent = sum.name;
    $("#proj-meta").textContent = `Analysed in ${sum.analysis_seconds} seconds`;
    S.mode = S.llm === "none" ? "heuristic" : "grounded";
    renderOverview(); renderArch(); renderFunctions(); fillImpact(); renderSuggestions(); renderInspector();
    $("#chat").innerHTML = "";
    show("overview"); $("#toast").hidden = true;
  } catch (e) { toast(e.message); }
  finally { busy(false); }
}
$("#btn-sample").onclick = () => load(api("/api/analyze/sample", { method: "POST" }));
$("#gh-form").onsubmit = (e) => { e.preventDefault(); const url = $("#gh").value.trim();
  if (!url) return toast("Paste a GitHub repository URL first."); load(api("/api/analyze/github", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) })); };
const EXAMPLE = `class Library:
    def __init__(self):
        self.books = {}

    def add(self, title, copies):
        self.books[title] = self.books.get(title, 0) + copies
        log("added " + title)

    def lend(self, title):
        if self.books.get(title, 0) < 1:
            raise ValueError("not available")
        self.books[title] -= 1
        log("lent " + title)
        return fine_for(title)


def fine_for(title):
    return 0 if len(title) < 20 else 5


def log(message):
    print("[library]", message)


def main():
    lib = Library()
    lib.add("Clean Code", 2)
    print(lib.lend("Clean Code"))


if __name__ == "__main__":
    main()
`;
$("#paste-form").onsubmit = (e) => { e.preventDefault(); const code = $("#paste-code").value;
  if (!code.trim()) return toast("Paste some Python code first.");
  load(api("/api/analyze/code", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code, filename: $("#paste-name").value.trim() }) })); };
$("#btn-example").onclick = () => { $("#paste-code").value = EXAMPLE; $("#paste-name").value = "library_demo.py"; $("#paste-code").scrollTop = 0; $("#paste-code").focus(); };
function upload(files) {
  if (!files.length) return;
  const fd = new FormData(); [...files].forEach((f) => fd.append("files", f));
  load(api("/api/analyze/upload", { method: "POST", body: fd }));
}
$("#file").onchange = (e) => upload(e.target.files);
const drop = $("#drop");
drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#file").click(); } };
["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => upload(e.dataTransfer.files));
$("#btn-new").onclick = () => { document.body.classList.remove("has-project"); $$(".rail-btn").forEach((b) => (b.disabled = true)); $("#btn-new").hidden = true;
  $("#proj-name").textContent = "No project loaded"; $("#proj-meta").textContent = ""; show("welcome"); };

(function pill() { const p = $("#llm-pill"); const on = S.llm !== "none";
  p.textContent = on ? `AI explanations: ${S.llm}` : "AI explanations: off"; p.classList.toggle("on", on);
  p.title = on ? "Explanations use this model." : "No model configured. Explanations are built from the graph. See the README to turn on an AI model."; })();

/* ---------- navigation ---------- */
function show(view) {
  S.view = view;
  $$(".view").forEach((v) => (v.hidden = v.id !== "view-" + view));
  $$(".rail-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  if (view === "graph") drawGraph();
  if (view === "arch") drawMermaid();
}
$$(".rail-btn").forEach((b) => (b.onclick = () => show(b.dataset.view)));
document.addEventListener("click", (e) => { const c = e.target.closest("[data-fn]"); if (c) select(c.dataset.fn); });

/* ---------- overview ---------- */
function renderOverview() {
  const s = S.sum, a = S.arch;
  const fig = (n, l) => `<div><dt>${l}</dt><dd>${n}</dd></div>`;
  const byLayer = {}; Object.entries(a.metrics).forEach(([m, x]) => (byLayer[x.layer] = byLayer[x.layer] || []).push([m, x]));
  const maxLoc = Math.max(1, ...Object.values(a.metrics).map((x) => x.loc));
  const map = LAYERS.filter((l) => byLayer[l]).map((l) => `<div class="lm-row"><div class="lm-name"><i class="sw" style="--c:${LAYER_COLOR[l]}"></i>${l}</div>
    <div class="lm-blocks">${byLayer[l].map(([m, x]) => `<button type="button" class="mod" data-module="${esc(m)}" style="--c:${LAYER_COLOR[l]};--w:${Math.max(1, Math.round((x.loc / maxLoc) * 6))}" title="Show the functions in ${esc(m)}">${esc(m)}<small>${x.functions} functions, ${x.loc} lines</small></button>`).join("")}</div></div>`).join("");

  const finds = [];
  a.violations.forEach((v) => finds.push(["bad", `<b>Layer violation.</b> <code>${esc(v.from)}</code> depends on <code>${esc(v.to)}</code>, which sits in a higher layer (${esc(v.from_layer)} reaching into ${esc(v.to_layer)}).`]));
  a.cycles.forEach((c) => finds.push(["bad", `<b>Import cycle.</b> ${c.map((m) => `<code>${esc(m)}</code>`).join(" and ")} import each other.`]));
  const hot = s.hotspots.filter((h) => h.complexity >= 10);
  hot.forEach((h) => finds.push(["warn", `<b>Complex function.</b> ${chip(h.qname)} has complexity ${h.complexity}. Consider splitting it.`]));
  if (s.dead.length) finds.push(["warn", `<b>${s.dead.length} function${s.dead.length > 1 ? "s" : ""} with no callers.</b> They may be unused. ${s.dead.slice(0, 8).map(chip).join("")}`]);
  if (s.parse_errors.length) finds.push(["warn", `<b>${s.parse_errors.length} file${s.parse_errors.length > 1 ? "s" : ""} could not be parsed.</b> ${esc(s.parse_errors.slice(0, 3).join("; "))}`]);
  if (!finds.length) finds.push(["ok", "<b>No structural problems found.</b> No layer violations, import cycles or very complex functions."]);

  const maxC = Math.max(1, ...s.hotspots.map((h) => h.complexity));
  const hotRows = s.hotspots.map((h) => `<div class="hot"><div>${chip(h.qname)}</div><div class="bar" title="Complexity ${h.complexity}"><i style="width:${(h.complexity / maxC) * 100}%"></i></div><div class="num">${h.fan_in}</div><div class="num">${h.fan_out}</div></div>`).join("");
  const conf = Object.entries(s.edge_confidence);
  $("#view-overview").innerHTML = `
    <div class="ov-head"><div><h1>${esc(s.name)}</h1><p>${esc(s.style)}.</p></div></div>
    <dl class="figures">${fig(s.files, "Files")}${fig(s.loc.toLocaleString(), "Lines of code")}${fig(s.classes, "Classes")}${fig(s.functions, "Functions")}${fig(s.call_edges, "Calls found")}${fig(s.module_edges, "Module links")}</dl>
    <section class="sect"><h2>Layer map</h2><p class="sub">Each block is a module, sized by lines of code. Select one to list its functions.</p>${map}</section>
    <section class="sect"><h2>Findings</h2><p class="sub">Things worth a look before you change this code.</p>${finds.map(([k, h]) => `<div class="finding ${k}"><i class="dot"></i><div>${h}</div></div>`).join("")}</section>
    <section class="sect"><h2>Where the complexity is</h2><p class="sub">Complexity counts the decision paths through a function. Fan-in is how many functions call it, fan-out is how many it calls.</p>
      <div class="hot head"><div>Function</div><div>Complexity</div><div class="num">Fan-in</div><div class="num">Fan-out</div></div>${hotRows}</section>
    <section class="sect"><h2>How sure is the call graph?</h2><p class="sub">${conf.length ? conf.map(([k, v]) => `${v} ${k}`).join(", ") + ". Exact means resolved directly from imports. Inferred means resolved through a variable's type. Heuristic means a best guess from a unique method name." : "No calls were resolved."}</p></section>`;
  $$("#view-overview .mod").forEach((b) => (b.onclick = () => { $("#fn-filter").value = b.dataset.module; renderFunctions(); show("functions"); }));
}

/* ---------- call graph ---------- */
function graphStyle(n) {
  const ink = cssVar("--ink"), edge = DARK ? "#5E7886" : "#9AAEB8";
  return [
    { selector: "node", style: { "background-color": (e) => nodeColor(e.data("module")), width: (e) => 14 + 2.4 * Math.min(e.data("fan_in"), 8), height: (e) => 14 + 2.4 * Math.min(e.data("fan_in"), 8),
        label: n <= 70 ? "data(label)" : "", "font-size": 10, color: ink, "font-family": "Instrument Sans, sans-serif", "text-valign": "bottom", "text-margin-y": 4, "min-zoomed-font-size": 7 } },
    { selector: "edge", style: { width: 1.3, "curve-style": "bezier", "target-arrow-shape": "triangle", "arrow-scale": .8, "line-color": edge, "target-arrow-color": edge, opacity: .8 } },
    { selector: 'edge[confidence = "heuristic"]', style: { "line-style": "dashed" } },
    { selector: "node.lbl", style: { label: "data(label)" } },
    { selector: ".dim", style: { opacity: .1 } },
    { selector: "node.hit", style: { "border-width": 3, "border-color": cssVar("--amber"), label: "data(label)" } },
    { selector: "node.cur", style: { "border-width": 3, "border-color": ink, label: "data(label)" } },
  ];
}
const LAYOUTS = { cose: () => ({ name: "cose", animate: false, nodeRepulsion: 9000, idealEdgeLength: 70, randomize: true }),
  breadthfirst: () => ({ name: "breadthfirst", directed: true, spacingFactor: 1.15, animate: false, roots: S.cy.nodes().filter((n) => n.indegree() === 0) }),
  concentric: () => ({ name: "concentric", animate: false, minNodeSpacing: 18, concentric: (n) => n.degree(), levelWidth: () => 2 }) };

let graphP = null;
function drawGraph() {
  if (S.cy) { S.cy.resize(); return Promise.resolve(); }
  if (!S.pid) return Promise.resolve();
  if (!graphP) graphP = buildGraph().finally(() => { if (!S.cy) graphP = null; });
  return graphP;
}
async function buildGraph() {
  const host = $("#cy");
  if (typeof cytoscape === "undefined") { host.innerHTML = '<p class="empty">The graph library did not load. Check your internet connection and reload the page.</p>'; return; }
  let g; try { g = await api(`/api/projects/${S.pid}/graph`); } catch (e) { return toast(e.message); }
  const n = g.elements.filter((e) => !e.data.source).length;
  if (!n) { host.innerHTML = '<p class="empty">No functions were found, so there is no graph to draw.</p>'; return; }
  S.cy = cytoscape({ container: host, elements: g.elements, wheelSensitivity: .25, minZoom: .15, maxZoom: 3, style: graphStyle(n), layout: LAYOUTS.cose() });
  S.cy.on("tap", "node", (e) => select(e.target.id()));
  S.cy.on("tap", (e) => { if (e.target === S.cy) clearSpot(); });
  S.cy.on("mouseover", "node", (e) => e.target.addClass("lbl"));
  S.cy.on("mouseout", "node", (e) => e.target.removeClass("lbl"));
  drawLegend(); if (S.cur) spotlight(S.cur);
}
function drawLegend() {
  const items = S.color === "layer" ? LAYERS.filter((l) => Object.values(S.arch.metrics).some((x) => x.layer === l)).map((l) => [l, LAYER_COLOR[l]])
    : Object.keys(S.arch.metrics).slice(0, 10).map((m) => [m, moduleColor(m)]);
  $("#legend").innerHTML = items.map(([l, c]) => `<span><i style="--c:${c}"></i>${esc(l)}</span>`).join("");
}
function clearSpot() { if (S.cy) S.cy.elements().removeClass("dim hit cur"); }
function spotlight(q) {
  if (!S.cy) return; const node = S.cy.getElementById(q); clearSpot();
  if (node.empty()) return;
  S.cy.elements().addClass("dim"); node.closedNeighborhood().removeClass("dim"); node.addClass("cur");
}
async function highlight(names) {
  show("graph"); await drawGraph(); if (!S.cy) return; clearSpot(); S.cy.elements().addClass("dim");
  const set = new Set(names); S.cy.nodes().filter((n) => set.has(n.id())).removeClass("dim").addClass("hit");
  S.cy.nodes(".hit").connectedEdges().filter((e) => set.has(e.source().id()) && set.has(e.target().id())).removeClass("dim");
  const hit = S.cy.nodes(".hit"); if (hit.nonempty()) S.cy.fit(hit, 60);
}
$("#graph-filter").oninput = (e) => { if (!S.cy) return; const t = e.target.value.toLowerCase(); clearSpot();
  if (t) { S.cy.elements().addClass("dim"); S.cy.nodes().filter((n) => n.id().toLowerCase().includes(t)).removeClass("dim").addClass("hit"); } };
$("#color-by").onchange = (e) => { S.color = e.target.value; if (S.cy) S.cy.style().update(); drawLegend(); };
$("#layout").onchange = (e) => { if (S.cy) S.cy.layout(LAYOUTS[e.target.value]()).run(); };
$("#btn-fit").onclick = () => S.cy && S.cy.fit(undefined, 40);

/* ---------- architecture ---------- */
function renderArch() {
  const a = S.arch;
  const comps = a.components.map((c) => `<tr><td>Group ${c.id}</td><td>${esc(c.dominant_layer)}</td><td>${c.modules.map(esc).join(", ")}</td><td class="num">${c.loc}</td></tr>`).join("");
  const mets = Object.entries(a.metrics).map(([m, x]) => `<tr><td>${esc(m)}</td><td>${esc(x.layer)}</td><td class="num">${x.ca}</td><td class="num">${x.ce}</td><td class="num">${x.instability}</td></tr>`).join("");
  $("#view-arch").innerHTML = `<h1>${esc(a.style)}</h1>
    <p class="lede">Modules are grouped by how tightly they depend on each other (modularity ${a.modularity}). ${Math.round(a.coupling_ratio * 100)}% of module links cross between groups; lower means cleaner boundaries.</p>
    <section class="sect"><h2>Module diagram</h2><p class="sub">Modules are stacked by layer. Arrows point from the importing module to the one it uses.</p><div id="arch-diagram" class="mermaid-box"><p class="empty">Drawing diagram...</p></div></section>
    <section class="sect"><h2>Detected groups</h2><p class="sub">Found automatically with Louvain community detection, independent of the layer names.</p>
      <table class="grid"><thead><tr><th>Group</th><th>Main layer</th><th>Modules</th><th class="num">Lines</th></tr></thead><tbody>${comps}</tbody></table></section>
    <section class="sect"><h2>Stability by module</h2><p class="sub">Incoming (Ca) and outgoing (Ce) dependencies. Instability = Ce / (Ca + Ce): 0 is a stable foundation, 1 depends on everything.</p>
      <table class="grid"><thead><tr><th>Module</th><th>Layer</th><th class="num">Ca</th><th class="num">Ce</th><th class="num">Instability</th></tr></thead><tbody>${mets}</tbody></table></section>`;
}
async function drawMermaid() {
  if (S.archDrawn || !S.arch) return; const box = $("#arch-diagram"); if (!box) return;
  if (typeof mermaid === "undefined") { box.innerHTML = `<p class="empty">The diagram library did not load. Check your internet connection. Diagram source:</p><pre>${esc(S.arch.mermaid)}</pre>`; return; }
  try { const { svg } = await mermaid.render("arch" + Date.now(), S.arch.mermaid); box.innerHTML = svg; S.archDrawn = true; }
  catch (e) { box.innerHTML = `<p class="empty">The diagram could not be drawn. Source:</p><pre>${esc(S.arch.mermaid)}</pre>`; }
}

/* ---------- functions table ---------- */
function renderFunctions() {
  const t = $("#fn-filter").value.toLowerCase(), { key, dir } = S.sort;
  const rows = S.funcs.filter((f) => f.qname.toLowerCase().includes(t)).sort((a, b) => (typeof a[key] === "string" ? a[key].localeCompare(b[key]) : a[key] - b[key]) * dir);
  const th = (k, l, cls) => `<th data-key="${k}" class="${cls || ""}" aria-sort="${S.sort.key === k ? (dir > 0 ? "ascending" : "descending") : "none"}">${l}${S.sort.key === k ? (dir > 0 ? " ▲" : " ▼") : ""}</th>`;
  $("#fn-table").innerHTML = `<thead><tr>${th("qname", "Function")}${th("complexity", "Complexity", "num")}${th("fan_in", "Called by", "num")}${th("fan_out", "Calls", "num")}</tr></thead>
    <tbody>${rows.length ? rows.map((f) => `<tr data-fn="${esc(f.qname)}" class="${f.qname === S.cur ? "sel" : ""}"><td class="fn"><b>${esc(f.qname.split(".").pop())}</b><span>${esc(f.qname.slice(0, f.qname.lastIndexOf(".")))}</span></td><td class="num">${f.complexity}</td><td class="num">${f.fan_in}</td><td class="num">${f.fan_out}</td></tr>`).join("") : '<tr><td colspan="4" class="empty">No function matches that search.</td></tr>'}</tbody>`;
  $$("#fn-table th").forEach((h) => (h.onclick = () => { const k = h.dataset.key; S.sort = { key: k, dir: S.sort.key === k ? -S.sort.dir : (k === "qname" ? 1 : -1) }; renderFunctions(); }));
}
$("#fn-filter").oninput = renderFunctions;

/* ---------- inspector ---------- */
async function select(q) {
  S.cur = q; spotlight(q); renderFunctions(); $$(".chip").forEach((c) => c.classList.toggle("sel", c.dataset.fn === q));
  try {
    const f = await api(`/api/projects/${S.pid}/function?q=${encodeURIComponent(q)}`);
    renderInspector(f);
    if (S.mode === "heuristic") runExplain();
  } catch (e) { toast(e.message); }
}
function renderInspector(f) {
  const el = $("#inspector");
  if (!f) { el.innerHTML = '<h2>Function details</h2><p class="insp-empty">Select a function in the graph, the functions table, or any highlighted name to see what it does, who calls it and its code.</p>'; return; }
  el.innerHTML = `<div class="insp"><h2>${esc(f.qname.split(".").pop())}</h2>
    <p class="where">${esc(f.qname)}<br>${esc(f.file)}, lines ${f.lineno} to ${f.end_lineno}</p>
    <div class="facts"><div><b>${f.complexity}</b>Complexity</div><div><b>${f.callers.length}</b>Called by</div><div><b>${f.callees.length}</b>Calls</div></div>
    <h3>Explanation</h3>
    <div class="seg" role="group" aria-label="Explanation source">${["grounded", "ai_only", "heuristic"].map((m) => `<button type="button" data-mode="${m}" aria-pressed="${S.mode === m}">${{ grounded: "Graph + AI", ai_only: "AI only", heuristic: "Graph only" }[m]}</button>`).join("")}</div>
    <p class="hint" id="mode-help">${MODE_HELP[S.mode]}</p>
    <div id="explain-out" class="explain"><button type="button" id="btn-explain">Explain this function</button></div>
    <pre><code></code></pre>
    <div class="links"><h3>Called by</h3>${f.callers.map(chip).join("") || '<span class="muted">Nothing in the project calls it.</span>'}
    <h3>Calls</h3>${f.callees.map(chip).join("") || '<span class="muted">It calls nothing else in the project.</span>'}</div></div>`;
  $("pre code", el).textContent = f.source;
  $$(".seg button", el).forEach((b) => (b.onclick = () => { S.mode = b.dataset.mode; $$(".seg button", el).forEach((x) => x.setAttribute("aria-pressed", x === b));
    $("#mode-help").textContent = MODE_HELP[S.mode]; $("#explain-out").innerHTML = '<button type="button" id="btn-explain">Explain this function</button>'; bindExplain(); if (S.mode === "heuristic") runExplain(); }));
  bindExplain();
}
function bindExplain() { const b = $("#btn-explain"); if (b) b.onclick = runExplain; }
async function runExplain() {
  const out = $("#explain-out"); if (!out || !S.cur) return; const q = S.cur, mode = S.mode;
  out.textContent = "Working on it...";
  try {
    const e = await api(`/api/projects/${S.pid}/explain?q=${encodeURIComponent(q)}&mode=${mode}`);
    if (q !== S.cur || !$("#explain-out")) return;
    const v = e.verification, n = v.claims;
    const msg = n === 0 ? "No claims about callers or callees to check."
      : v.unsupported.length ? `${v.unsupported.length} of ${n} claims about callers or callees are not in the graph: ${v.unsupported.map(esc).join(", ")}.`
      : `All ${n} claims about callers and callees match the graph.`;
    $("#explain-out").innerHTML = `<p>${esc(e.summary)}</p>${e.note ? `<p class="hint">${esc(e.note)}</p>` : ""}<p class="verify ${v.unsupported.length ? "bad" : "ok"}">${msg}</p>`;
  } catch (err) { $("#explain-out").innerHTML = `<span class="verify bad">${esc(err.message)}</span>`; }
}

/* ---------- impact and trace ---------- */
function fillImpact() { $("#fn-options").innerHTML = S.funcs.map((f) => `<option value="${esc(f.qname)}">`).join(""); $("#impact-out").innerHTML = ""; $("#trace-out").innerHTML = ""; }
function pick(text) { const t = text.trim().toLowerCase(); return S.funcs.find((f) => f.qname.toLowerCase() === t) || S.funcs.find((f) => f.qname.toLowerCase().endsWith("." + t)) || S.funcs.find((f) => f.qname.toLowerCase().includes(t)); }
$("#impact-form").onsubmit = async (e) => {
  e.preventDefault(); const f = pick($("#impact-fn").value); if (!f) return toast("Pick a function from the list. Start typing to see matches.");
  try {
    const r = await api(`/api/projects/${S.pid}/impact?q=${encodeURIComponent(f.qname)}`);
    const rings = {}; r.affected.forEach((a) => (rings[a.depth] = rings[a.depth] || []).push(a.qname));
    const level = { low: "Low risk", medium: "Medium risk", high: "High risk" }[r.risk_level];
    $("#impact-out").innerHTML = `<div class="risk"><b>${level}</b><div class="meter ${r.risk_level}"><i style="width:${Math.min(100, r.risk_score * 5)}%"></i></div></div>
      <p class="muted">Changing <code>${esc(f.qname)}</code> can affect ${r.affected.length} function${r.affected.length === 1 ? "" : "s"} in ${r.affected_modules.length} other module${r.affected_modules.length === 1 ? "" : "s"}.</p>
      ${Object.keys(rings).map((d) => `<div class="ring"><h3>${d === "1" ? "Call it directly" : `${d} calls away`}</h3>${rings[d].map(chip).join("")}</div>`).join("") || '<p class="empty">Nothing else depends on this function.</p>'}
      ${r.entry_points.length ? `<div class="ring"><h3>Entry points that reach it</h3>${r.entry_points.map(chip).join("")}</div>` : ""}
      ${r.affected.length ? '<p><button type="button" id="btn-hl" class="ghost">Show on the call graph</button></p>' : ""}`;
    const hl = $("#btn-hl"); if (hl) hl.onclick = () => highlight([f.qname, ...r.affected.map((a) => a.qname)]);
    select(f.qname);
  } catch (err) { toast(err.message); }
};
$("#trace-form").onsubmit = async (e) => {
  e.preventDefault(); const kw = $("#feature").value.trim(); if (!kw) return toast("Type a word from the feature first.");
  try {
    const r = await api(`/api/projects/${S.pid}/trace?feature=${encodeURIComponent(kw)}`);
    $("#trace-out").innerHTML = r.seeds.length ? `<p class="muted">Functions mentioning "${esc(kw)}", plus everything they call and everything that calls them.</p>
      <div class="ring"><h3>Starting points</h3>${r.seeds.map(chip).join("")}</div>
      <div class="ring"><h3>Modules involved</h3><p>${r.modules.map(esc).join(", ")}</p></div>
      <div class="ring"><h3>Full call chain (${r.nodes.length})</h3>${r.nodes.map(chip).join("")}</div>
      <p><button type="button" id="btn-hl2" class="ghost">Show on the call graph</button></p>` : `<p class="empty">No function mentions "${esc(kw)}". Try a word from a function name or docstring.</p>`;
    const hl = $("#btn-hl2"); if (hl) hl.onclick = () => highlight(r.nodes);
  } catch (err) { toast(err.message); }
};

/* ---------- ask ---------- */
function renderSuggestions() {
  const top = [...S.funcs].sort((a, b) => b.fan_in - a.fan_in)[0], mid = S.funcs.find((f) => f.fan_out > 1) || top;
  const name = (f) => f ? f.qname.split(".").pop() : "main";
  const qs = [`Who calls ${name(top)}?`, `What is the impact of changing ${name(top)}?`, `Explain ${name(mid)}`, "Show dead code", "What is the architecture?", "Which functions are the most complex?"];
  $("#suggest").innerHTML = qs.map((q) => `<button type="button" class="ghost">${esc(q)}</button>`).join("");
  $$("#suggest button").forEach((b) => (b.onclick = () => ask(b.textContent)));
}
const md = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\n/g, "<br>");
async function ask(question) {
  const chat = $("#chat"); chat.insertAdjacentHTML("beforeend", `<div class="msg me">${esc(question)}</div>`); chat.scrollTop = chat.scrollHeight;
  try {
    const r = await api(`/api/projects/${S.pid}/ask`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
    const how = { graph: "Answered from the call graph.", heuristic: "Answered from the call graph.", retrieval: "Best matches by name and docstring.", none: "", "llm-graph-rag": "Answered by the AI from the matching code." }[r.source] || "";
    chat.insertAdjacentHTML("beforeend", `<div class="msg bot">${md(r.answer)}${r.note ? `<div class="src">${esc(r.note)}</div>` : ""}${how ? `<div class="src">${how}</div>` : ""}${r.references.length ? `<div class="src">${r.references.slice(0, 10).map(chip).join("")}</div>` : ""}</div>`);
  } catch (e) { chat.insertAdjacentHTML("beforeend", `<div class="msg bot">${esc(e.message)}</div>`); }
  chat.scrollTop = chat.scrollHeight;
}
$("#ask-form").onsubmit = (e) => { e.preventDefault(); const q = $("#q").value.trim(); if (!q) return; $("#q").value = ""; ask(q); };

show("welcome");
})();
