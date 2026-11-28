/* MuleShield dashboard (Part 4). Plain JavaScript, no build step.
   Talks to the Part 3 API on the same address it is served from. */

const state = { caseId: null, txnId: null, graphCenter: null, highlight: new Set(), timer: null };
let cy = null;

// ---------------------------------------------------------------- helpers
// h("div", {class: "x", onclick: fn}, child, child...)  -> element. Text is always inserted as text (safe).
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  kids.flat().forEach(c => { if (c !== null && c !== undefined && c !== false) e.append(c instanceof Node ? c : document.createTextNode(c)); });
  return e;
}
const $ = id => document.getElementById(id);
const fmtMoney = n => "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 0 });
const fmtTime = iso => iso.slice(5, 10) + " " + iso.slice(11, 19);
const shortAcc = a => a.replace("@upi", "");
const ACTION_LABEL = { approve: "Approved", warn: "Warned", block: "Blocked (sim.)" };
const HOLD_LABEL = { normal: "normal", watch: "watch", flagged_for_review: "flagged for review", lien_simulated: "simulated lien" };

async function api(path, opts = {}) {
  let res;
  try {
    res = await fetch(path, opts.body ? { method: "POST", headers: { "content-type": "application/json" }, ...opts, body: JSON.stringify(opts.body) } : opts);
  } catch (e) {
    showBanner("Can't reach the API. Start it with:  cd api && uvicorn main:app   then open http://127.0.0.1:8000/dashboard/");
    throw e;
  }
  if (!res.ok) {
    const msg = await res.text();
    throw Object.assign(new Error(msg), { status: res.status });
  }
  hideBanner();
  return res.json();
}
function showBanner(t) { const b = $("banner"); b.textContent = t; b.hidden = false; }
function hideBanner() { $("banner").hidden = true; }

// ------------------------------------------------------------------ stats
function renderStats(s) {
  const held = Object.values(s.accounts_on_hold).reduce((a, b) => a + b, 0);
  const tiles = [
    ["Payments scored", s.transactions, "teal"], ["Approved", s.approved, "ok"],
    ["Warned (cooling-off)", s.warned, "warn"], ["Blocked (simulated)", s.blocked, "bad"],
    ["Open cases", s.open_cases, "bad"], ["Accounts on hold (sim.)", held, "warn"],
    ["Engine time, median", s.engine_ms_median === null ? "-" : s.engine_ms_median + " ms", "teal"],
  ];
  $("stats").replaceChildren(...tiles.map(([l, n, c]) =>
    h("div", { class: "tile " + c }, h("div", { class: "n" }, typeof n === "number" ? n.toLocaleString("en-IN") : n), h("div", { class: "l" }, l))));
}

// Reasons repeat as a pattern grows ("sent to 10 accounts", "sent to 11 accounts"...). Keep the latest of each kind.
function uniqueReasons(list) {
  const latest = new Map();
  list.forEach(r => latest.set(r.replace(/\d[\d,.]*%?/g, "#"), r));
  return [...latest.values()];
}

// ------------------------------------------------------------------ cases
function renderCases(cases) {
  const box = $("cases");
  if (!cases.length) { box.replaceChildren(h("div", { class: "empty" }, "No cases yet. Click \"Load demo data\" to replay the synthetic payments.")); return; }
  box.replaceChildren(...cases.map(c =>
    h("div", { class: "case" + (c.id === state.caseId ? " sel" : ""), onclick: () => selectCase(c.id), tabindex: "0",
               onkeydown: e => { if (e.key === "Enter") selectCase(c.id); } },
      h("div", { class: "row" },
        h("strong", {}, "Case #" + c.id),
        h("span", {}, h("span", { class: "badge " + c.severity }, c.severity === "high" ? "High risk" : "Suspicious"), " ",
          h("span", { class: "badge status" }, c.status.replace("_", " ")))),
      h("div", { class: "muted" }, `Top score ${c.max_score} · ${c.txn_count} payments · ${c.accounts.length} accounts`),
      h("div", { class: "why" }, c.reasons.length ? uniqueReasons(c.reasons).pop() : ""))));
}

async function selectCase(id) {
  state.caseId = id; state.txnId = null;
  const c = await api("/alerts/" + id);
  state.highlight = new Set(c.accounts);
  renderCaseDetail(c);
  // centre the graph on the account that appears in the most payments of this case
  const count = {};
  c.transactions.forEach(t => { count[t.sender] = (count[t.sender] || 0) + 1; count[t.receiver] = (count[t.receiver] || 0) + 1; });
  const centre = Object.keys(count).sort((a, b) => count[b] - count[a])[0] || c.accounts[0];
  await drawGraph(centre);
  refresh(false);
}

function renderCaseDetail(c) {
  $("detail-title").textContent = "Case #" + c.id;
  const setStatus = status => async () => { await api("/alerts/" + c.id, { method: "PATCH", body: { status } }); await selectCase(c.id); };
  const notes = h("textarea", { placeholder: "Investigator notes" }); notes.value = c.notes || "";
  $("detail").replaceChildren(
    h("div", {}, h("span", { class: "badge " + c.severity }, c.severity === "high" ? "High risk" : "Suspicious"), " ",
      h("span", { class: "badge status" }, c.status.replace("_", " ")), " ",
      h("span", { class: "muted" }, `top score ${c.max_score}, ${c.txn_count} payments`)),
    h("h3", {}, "Why it was flagged"),
    h("ul", {}, uniqueReasons(c.reasons).map(r => h("li", {}, r))),
    h("h3", {}, `Accounts in this case (${c.accounts.length})`),
    h("div", { class: "chips" }, c.accounts.map(a =>
      h("span", { class: "chip " + (c.account_status[a] || ""), title: HOLD_LABEL[c.account_status[a]] || "", onclick: () => drawGraph(a) }, shortAcc(a)))),
    h("h3", {}, "Investigator actions"),
    h("div", { class: "actions" },
      h("button", { class: "btn small", onclick: setStatus("investigating") }, "Mark investigating"),
      h("button", { class: "btn small", onclick: setStatus("closed") }, "Close case"),
      h("button", { class: "btn small", onclick: setStatus("false_positive") }, "False positive (release holds)")),
    notes,
    h("div", { class: "actions" }, h("button", { class: "btn small", onclick: async () => { await api("/alerts/" + c.id, { method: "PATCH", body: { notes: notes.value } }); } }, "Save notes")));
}

function renderTable(txns) {
  const body = $("tbody");
  if (!txns.length) { body.replaceChildren(h("tr", {}, h("td", { colspan: "7", class: "empty" }, "No payments to show."))); return; }
  const colour = { approve: "#1f8a5b", warn: "#e0a030", block: "#b3261e" };
  body.replaceChildren(...txns.map(t =>
    h("tr", { class: t.txn_id === state.txnId ? "sel" : "", onclick: () => selectTxn(t.txn_id) },
      h("td", {}, fmtTime(t.timestamp)), h("td", {}, t.txn_id),
      h("td", {}, shortAcc(t.sender) + " → " + shortAcc(t.receiver)),
      h("td", { class: "num" }, fmtMoney(t.amount)),
      h("td", {}, h("span", { class: "bar" }, h("i", { style: `width:${t.score}%;background:${colour[t.action]}` })), String(t.score)),
      h("td", {}, h("span", { class: "badge " + t.action }, ACTION_LABEL[t.action])),
      h("td", { class: "why" }, t.reasons[0] || ""))));
}

async function selectTxn(id) {
  state.txnId = id; state.caseId = null; state.highlight = new Set();
  const t = await api("/transactions/" + id);
  $("detail-title").textContent = "Payment " + t.txn_id;
  const f = t.features;
  $("detail").replaceChildren(
    h("div", {}, h("span", { class: "badge " + t.action }, ACTION_LABEL[t.action]), " ", h("span", { class: "muted" }, "risk score " + t.score + " / 100")),
    h("dl", { class: "kv" },
      h("dt", {}, "From"), h("dd", {}, t.sender), h("dt", {}, "To"), h("dd", {}, t.receiver),
      h("dt", {}, "Amount"), h("dd", {}, fmtMoney(t.amount)), h("dt", {}, "Time"), h("dd", {}, t.timestamp.replace("T", " ")),
      h("dt", {}, "Device"), h("dd", {}, t.device_id), h("dt", {}, "City"), h("dd", {}, t.geo),
      t.cooling_off_until ? [h("dt", {}, "Held until"), h("dd", {}, t.cooling_off_until.replace("T", " "))] : null),
    h("h3", {}, "Why this score"),
    t.reasons.length ? h("ul", {}, t.reasons.map(r => h("li", {}, r))) : h("p", { class: "muted" }, "No risk pattern found, so the payment was approved."),
    h("h3", {}, "Signals measured"),
    h("dl", { class: "kv" }, Object.entries(f).flatMap(([k, v]) => [h("dt", {}, k.replaceAll("_", " ")), h("dd", {}, String(v))])),
    t.alert_id ? h("div", { class: "actions" }, h("button", { class: "btn small", onclick: () => selectCase(t.alert_id) }, "Open case #" + t.alert_id)) : null);
  await drawGraph(t.sender, 1);
  refresh(false);
}

// ------------------------------------------------------------------ graph
const HOLD_COLOUR = { normal: "#7d96b3", watch: "#e8b53c", flagged_for_review: "#d9772b", lien_simulated: "#b3261e" };

function ensureCy() {
  if (cy) return cy;
  cy = cytoscape({
    container: $("cy"), wheelSensitivity: 0.25, minZoom: 0.2, maxZoom: 3,
    style: [
      { selector: "node", style: { label: "data(label)", "font-size": 10, color: "#1c2b3a", "text-valign": "bottom", "text-margin-y": 4,
          "background-color": "data(colour)", width: 22, height: 22, "min-zoomed-font-size": 7 } },
      { selector: 'node[kind = "device"]', style: { shape: "diamond", width: 20, height: 20, "background-color": "#b9c4cf" } },
      { selector: 'node[kind = "ip"]', style: { shape: "hexagon", width: 18, height: 18, "background-color": "#c9d2db" } },
      { selector: "node.hl", style: { "border-width": 3, "border-color": "#14253f" } },
      { selector: "node.center", style: { width: 30, height: 30 } },
      { selector: "node:selected", style: { "border-width": 3, "border-color": "#17a9a3" } },
      { selector: "edge", style: { width: "data(w)", "line-color": "#aab8c6", "target-arrow-color": "#aab8c6", "target-arrow-shape": "triangle",
          "curve-style": "bezier", label: "data(label)", "font-size": 8, color: "#5d6e7e", "min-zoomed-font-size": 9,
          "text-background-color": "#fafcfd", "text-background-opacity": 0.85, "text-background-padding": 1 } },
      { selector: 'edge[rel != "TRANSACTED"]', style: { "line-style": "dashed", "line-color": "#d3dbe3", "target-arrow-shape": "none", label: "" } },
    ],
  });
  cy.on("tap", "node", ev => { const d = ev.target.data(); if (d.kind === "account") showAccount(d.id); });
  return cy;
}

async function drawGraph(account, hops = 2) {
  state.graphCenter = account;
  $("search-input").value = account;
  let g;
  try { g = await api("/graph?account=" + encodeURIComponent(account) + "&hops=" + hops); }
  catch (e) { if (e.status === 404) { showBanner(`Account "${account}" has not appeared in any payment yet.`); setTimeout(hideBanner, 3500); return; } throw e; }
  $("graph-title").textContent = `Network around ${shortAcc(account)}` + (g.truncated ? " (trimmed)" : "");
  const els = [];
  g.nodes.forEach(n => els.push({ group: "nodes", data: {
    id: n.id, kind: n.kind, label: n.kind === "account" ? shortAcc(n.id) : n.id.replace(/^dev:|^ip:/, ""),
    colour: HOLD_COLOUR[n.hold] || "#7d96b3" },
    classes: [state.highlight.has(n.id) ? "hl" : "", n.id === g.center ? "center" : ""].join(" ") }));
  g.edges.forEach((e, i) => els.push({ group: "edges", data: {
    id: "e" + i, source: e.source, target: e.target, rel: e.rel,
    w: e.rel === "TRANSACTED" ? Math.min(6, 1 + Math.log2(e.count + 1)) : 1,
    label: e.rel === "TRANSACTED" ? fmtMoney(e.amount) + (e.count > 1 ? " ×" + e.count : "") : "" } }));
  const c = ensureCy();
  c.elements().remove();
  c.add(els);
  c.layout({ name: "cose", animate: false, nodeRepulsion: () => 9000, idealEdgeLength: () => 70, padding: 25 }).run();
  c.fit(undefined, 25);
}

async function showAccount(id) {
  state.txnId = null; state.caseId = null;
  const [txns, held] = await Promise.all([api("/transactions?account=" + encodeURIComponent(id) + "&limit=8"), api("/accounts")]);
  const status = (held.find(a => a.account === id) || {}).status || "normal";
  $("detail-title").textContent = "Account " + shortAcc(id);
  $("detail").replaceChildren(
    h("div", {}, h("span", { class: "badge status" }, HOLD_LABEL[status])),
    h("h3", {}, "Latest payments"),
    h("ul", {}, txns.map(t => h("li", {}, `${fmtTime(t.timestamp)} · ${t.sender === id ? "sent " + fmtMoney(t.amount) + " to " + shortAcc(t.receiver) : "received " + fmtMoney(t.amount) + " from " + shortAcc(t.sender)} · score ${t.score}`))),
    h("div", { class: "actions" }, h("button", { class: "btn small", onclick: () => drawGraph(id, 1) }, "Centre graph here")));
}

// --------------------------------------------------------------- refresh
async function refresh(redrawDetail = true) {
  const f = $("filter").value;
  const query = f === "flagged" ? "&min_score=41" : f ? "&action=" + f : "";
  try {
    const [s, cases, txns] = await Promise.all([api("/stats"), api("/alerts"), api("/transactions?limit=80" + query)]);
    renderStats(s); renderCases(cases); renderTable(txns);
  } catch (e) { /* banner already shown */ }
}

async function loadDemo() {
  const b = $("btn-demo"); b.disabled = true; b.textContent = "Replaying 5,000+ payments...";
  try { await api("/replay", { body: {} }); await refresh(); }
  finally { b.disabled = false; b.textContent = "Load demo data"; }
  const first = (await api("/alerts"))[0];
  if (first) selectCase(first.id);
}

$("btn-demo").onclick = loadDemo;
$("btn-reset").onclick = async () => {
  if (!confirm("Clear all payments, cases and holds? (Synthetic data only.)")) return;
  await api("/reset", { body: {} });
  state.caseId = state.txnId = null; state.highlight = new Set();
  if (cy) cy.elements().remove();
  $("graph-title").textContent = "Network graph";
  $("detail-title").textContent = "Details";
  $("detail").replaceChildren(h("p", { class: "muted" }, "Select a case, a payment or a node in the graph."));
  refresh();
};
$("filter").onchange = () => refresh();
$("search").onsubmit = e => { e.preventDefault(); const v = $("search-input").value.trim(); if (v) { state.highlight = new Set(); drawGraph(v, 1); } };
$("auto").onchange = e => {
  clearInterval(state.timer);
  if (e.target.checked) state.timer = setInterval(() => refresh(false), 2500);
};

refresh();

window.addEventListener("resize", () => { if (cy) { cy.resize(); cy.fit(undefined, 25); } });
