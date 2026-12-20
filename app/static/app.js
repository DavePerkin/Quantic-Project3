const $ = (id) => document.getElementById(id);
const log = $("log"), input = $("input"), send = $("send"), employee = $("employee");
let history = [];   // {role, content} pairs sent back to the server (it is stateless apart from pending actions)

function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }

// Very small markdown subset: **bold**, "- " bullets, paragraphs, and [DOC §x] citation chips.
function render(text, uid) {
  const lines = esc(text).split("\n"); let html = "", list = false;
  const inline = (t) => t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\[(HR-[A-Z]+-\d{3}) §([^\]]+)\]/g, (m, d, s) => `<span class="cite" data-doc="${d}" data-sec="${s.trim()}">${d} §${s.trim()}</span>`);
  for (const l of lines) {
    if (/^\s*[-*] /.test(l)) { if (!list) { html += "<ul>"; list = true; } html += `<li>${inline(l.replace(/^\s*[-*] /, ""))}</li>`; }
    else { if (list) { html += "</ul>"; list = false; } if (l.trim()) html += `<p>${inline(l)}</p>`; }
  }
  return html + (list ? "</ul>" : "");
}

function addUser(text) {
  log.insertAdjacentHTML("beforeend", `<div class="msg user"><div class="bubble">${esc(text)}</div></div>`);
  log.scrollTop = log.scrollHeight;
}
function addTyping() {
  const el = document.createElement("div"); el.className = "msg bot";
  el.innerHTML = '<div class="bubble typing">Thinking…</div>'; log.appendChild(el); log.scrollTop = log.scrollHeight; return el;
}

function kv(obj) { return `<div class="kv">${Object.entries(obj).map(([k, v]) => `<span>${esc(k)}</span><span>${esc(v)}</span>`).join("")}</div>`; }

function artifactsHtml(arts) {
  return arts.map((a) => {
    if (a.type === "email_draft") return `<div class="card"><h4>Email draft (not sent)</h4>${kv({ To: `${a.to_name} <${a.to}>`, Subject: a.subject })}<pre>${esc(a.body)}</pre></div>`;
    if (a.type === "ticket_created") return `<div class="card"><h4>Mock ticket created</h4>${kv({ Ticket: a.ticket_id, Category: a.category, Priority: a.priority, "Assigned to": a.assigned_to, Status: a.status || "open" })}</div>`;
    return "";
  }).join("");
}

function pendingHtml(pending) {
  return pending.map((p) => `<div class="card" data-action="${esc(p.action_id)}"><h4>${esc(p.label)} — waiting for your confirmation</h4>
    ${kv(Object.fromEntries(Object.entries(p.preview).filter(([k]) => ["category", "summary", "priority", "confidential", "assigned_to"].includes(k))))}
    <div class="actions"><button class="btn confirm">Confirm</button><button class="btn secondary cancel">Cancel</button></div></div>`).join("");
}

function sourcesHtml(cites, uid) {
  if (!cites.length) return "";
  return `<details class="sources" open><summary>Sources (${cites.length})</summary>${cites.map((c) =>
    `<div class="source" data-doc="${esc(c.doc_id)}" data-secs="${esc(c.section)}"><b>${esc(c.doc_id)} §${esc(c.section)}</b> · ${esc(c.title)}<div>${esc(c.snippet)}</div></div>`).join("")}</details>`;
}

function traceHtml(r) {
  const steps = r.tool_trace.map((t) => `<li><b>${esc(t.tool)}</b> <code>${esc(JSON.stringify(t.arguments))}</code> → ${esc(t.summary)} <i>(${t.duration_ms} ms${t.origin === "orchestrator" ? ", seeded by the orchestrator" : ""}${t.ok ? "" : ", failed"})</i></li>`);
  const other = r.trace.filter((s) => ["route", "guardrail", "clarification", "escalation"].includes(s.type))
    .map((s) => `<li>${esc(s.type)}: <code>${esc(JSON.stringify(Object.fromEntries(Object.entries(s).filter(([k]) => !["step", "type", "t_ms"].includes(k)))).slice(0, 220))}</code></li>`);
  return `<details class="trace"><summary>How I got this (${r.tool_trace.length} tool call${r.tool_trace.length === 1 ? "" : "s"})</summary><ol>${[...other.slice(0, 1), ...steps, ...other.slice(1)].join("")}</ol></details>`;
}

let counter = 0;
function addBot(r) {
  const uid = "m" + (++counter);
  const esc_ = r.escalation ? `<div class="card cards-esc"><h4>Escalation</h4>${esc(r.escalation.target)}: ${esc(r.escalation.reason)}</div>` : "";
  const html = `<div class="msg bot"><div class="bubble">${render(r.answer, uid)}${esc_}${artifactsHtml(r.artifacts.filter((a) => a.type !== "ticket_preview"))}${pendingHtml(r.pending_actions)}${sourcesHtml(r.citations, uid)}${traceHtml(r)}<div class="meta">${r.latency_ms} ms · intent: ${esc(r.intent)}${r.degraded ? " · degraded mode" : ""}</div></div></div>`;
  log.insertAdjacentHTML("beforeend", html);
  log.scrollTop = log.scrollHeight;
}

async function api(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) { let d = res.statusText; try { d = (await res.json()).detail || d; } catch (e) {} throw new Error(typeof d === "string" ? d : JSON.stringify(d)); }
  return res.json();
}

async function ask(text) {
  text = text.trim(); if (!text) return;
  addUser(text); input.value = ""; send.disabled = true;
  const typing = addTyping();
  try {
    const r = await api("/chat", { message: text, employee_id: employee.value || null, history: history.slice(-8) });
    typing.remove(); addBot(r);
    history.push({ role: "user", content: text }, { role: "assistant", content: r.answer });
  } catch (e) {
    typing.remove(); log.insertAdjacentHTML("beforeend", `<div class="msg bot"><div class="bubble">Sorry, that request failed: ${esc(e.message)}</div></div>`);
  } finally { send.disabled = false; input.focus(); }
}

$("form").addEventListener("submit", (e) => { e.preventDefault(); ask(input.value); });
document.querySelectorAll(".example").forEach((b) => b.addEventListener("click", () => {
  employee.value = b.dataset.emp; history = []; ask(b.dataset.q);
}));
employee.addEventListener("change", () => { history = []; });

log.addEventListener("click", async (e) => {
  const chip = e.target.closest(".cite");
  if (chip) {
    const sec = chip.dataset.sec, doc = chip.dataset.doc;
    const matches = (secs) => secs === sec || secs.split("-").includes(sec) || secs.split("-").some((x) => x.startsWith(sec + "."));
    const el = [...chip.closest(".bubble").querySelectorAll(".source")].find((x) => x.dataset.doc === doc && matches(x.dataset.secs));
    if (el) { el.classList.add("flash"); el.scrollIntoView({ block: "nearest" }); setTimeout(() => el.classList.remove("flash"), 1200); }
    return;
  }
  const card = e.target.closest("[data-action]"); if (!card) return;
  const id = card.dataset.action; const buttons = card.querySelectorAll("button"); buttons.forEach((b) => (b.disabled = true));
  try {
    if (e.target.classList.contains("confirm")) { const r = await api("/confirm", { action_id: id, employee_id: employee.value || null }); card.remove(); addBot(r); }
    else if (e.target.classList.contains("cancel")) { await api("/cancel", { action_id: id }); card.innerHTML = "<h4>Cancelled</h4>Nothing was created."; }
  } catch (err) { card.insertAdjacentHTML("beforeend", `<div class="meta">${esc(err.message)}</div>`); buttons.forEach((b) => (b.disabled = false)); }
});

// ---- start-up: health badge, cold-start banner, tool list, sign-in list
const badge = $("status"), banner = $("banner");
async function checkHealth(first) {
  const t0 = performance.now();
  const slow = setTimeout(() => { if (first) banner.hidden = false; }, 3000);
  try {
    const res = await fetch("/health"); const h = await res.json(); clearTimeout(slow);
    const ok = h.status === "ok";
    badge.className = "chip " + (ok ? "chip-ok" : "chip-bad");
    badge.textContent = ok ? `healthy · MCP ${h.mcp.tools} tools` : "degraded";
    badge.title = `MCP connected: ${h.mcp.connected} · index chunks: ${h.index.chunks} · uptime ${h.uptime_seconds}s`;
    if (ok) banner.hidden = true;
    return ok;
  } catch (e) { clearTimeout(slow); badge.className = "chip chip-wait"; badge.textContent = "waking up…"; if (first) banner.hidden = false; return false; }
}
(async () => {
  let ok = await checkHealth(true);
  while (!ok) { await new Promise((r) => setTimeout(r, 4000)); ok = await checkHealth(false); }
  setInterval(() => checkHealth(false), 30000);
  const emps = await (await fetch("/employees")).json();
  employee.insertAdjacentHTML("beforeend", emps.employees.map((e) => `<option value="${e.employee_id}">${esc(e.name)} (${e.employee_id}) · ${esc(e.title)}</option>`).join(""));
  const tools = await (await fetch("/tools")).json();
  $("tools").innerHTML = tools.tools.map((t) => `<li title="${esc(t.description)}">${esc(t.name)}</li>`).join("");
  document.querySelectorAll(".example").forEach((b) => (b.disabled = false));
})();
