"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

async function api(path, opts = {}) {
  const res = await fetch(path, {
    method: opts.method || (opts.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", "X-Requested-With": "callclerk" },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
    credentials: "same-origin",
  });
  let data = null;
  try { data = await res.json(); } catch (_) { /* empty */ }
  if (res.status === 401 && !opts.quiet) { show("v-login"); throw new Error("Please log in"); }
  if (!res.ok) throw new Error((data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText);
  return data;
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = bad ? "bad" : "good";
  clearTimeout(toast.t); toast.t = setTimeout(() => t.className = "hidden", 5000);
}

function show(id) {
  ["v-setup", "v-login", "v-app"].forEach(v => $("#" + v).classList.toggle("hidden", v !== id));
  $("#who").classList.toggle("hidden", id !== "v-app");
}

function formData(form) {
  const out = {};
  $$("input[name], select[name], textarea[name]", form).forEach(el => {
    out[el.name] = el.type === "checkbox" ? (el.checked ? (el.value === "on" ? true : el.value) : (el.value === "on" ? false : "0")) : el.value.trim();
  });
  const lists = {};
  $$("input[data-list]", form).forEach(el => { (lists[el.dataset.list] ||= []); if (el.checked) lists[el.dataset.list].push(el.value); });
  Object.entries(lists).forEach(([k, v]) => out[k] = v.join(","));
  return out;
}

function fill(cfg) {
  $$("form.cfg input[name], form.cfg select[name]").forEach(el => {
    const v = cfg[el.name] ?? "";
    if (el.type === "checkbox") el.checked = v === "1";
    else if (el.type === "password") { el.value = ""; el.placeholder = v ? "saved (leave blank to keep)" : "not set"; }
    else el.value = v;
  });
  $$("input[data-list]").forEach(el => el.checked = (cfg[el.dataset.list] || "").split(",").includes(el.value));
}

async function loadApp() {
  const c = await api("/api/config");
  $("#username").textContent = c.username;
  fill(c.config);
  $("#persona").value = c.persona;
  show("v-app");
  loadStatus();
}

async function loadStatus() {
  const box = $("#checks");
  box.textContent = "Checking...";
  try {
    const s = await api("/api/status");
    box.textContent = "";
    const names = { livekit: "Voice server", worker: "AI worker", sip_trunk: "SIP trunk", asterisk: "Phone line registration",
      gemini: "Gemini key and model", resources: "Memory and disk" };
    Object.entries(s.checks).forEach(([k, v]) => {
      const d = document.createElement("div");
      d.className = "check " + (v.ok ? "ok" : "fail");
      d.textContent = `${v.ok ? "OK" : "Needs attention"} - ${names[k] || k}: ${v.detail}`;
      box.appendChild(d);
    });
    (s.render_problems || []).forEach(p => {
      const d = document.createElement("div"); d.className = "check fail"; d.textContent = "Setup: " + p; box.appendChild(d);
    });
    $("#usage").textContent = `Calls in the last 24 h: ${s.calls_last_24h} of ${s.daily_limit}`;
  } catch (e) { box.textContent = e.message; }
}

async function loadCalls() {
  const rows = await api("/api/calls");
  const tb = $("#calls"); tb.textContent = "";
  rows.forEach(r => {
    const tr = document.createElement("tr");
    [r.created_at, `${r.target_name || ""} ${r.phone}`, r.mode, r.status, r.outcome || "", `${r.duration_s || 0}s`]
      .forEach(v => { const td = document.createElement("td"); td.textContent = v; tr.appendChild(td); });
    tr.addEventListener("click", () => showCall(r.call_id));
    tb.appendChild(tr);
  });
}

async function showCall(id) {
  const c = await api("/api/calls/" + encodeURIComponent(id));
  const box = $("#call-detail"); box.textContent = ""; box.classList.remove("hidden");
  const add = (label, text) => { const h = document.createElement("h3"); h.textContent = label; const p = document.createElement("pre"); p.textContent = text || "-"; box.append(h, p); };
  add("Summary", c.summary); add("Action needed", c.follow_up); add("Task", c.task);
  let t = []; try { t = JSON.parse(c.transcript || "[]"); } catch (_) { /* old row */ }
  add("Transcript", t.map(x => `${x.role === "assistant" ? "AI" : "Them"}: ${x.text}`).join("\n"));
  if (c.has_recording) {
    const a = document.createElement("audio"); a.controls = true; a.src = "/api/recordings/" + encodeURIComponent(id); box.appendChild(a);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  $("#f-setup").addEventListener("submit", async e => {
    e.preventDefault();
    try { await api("/api/setup", { body: formData(e.target) }); toast("Admin created"); loadApp(); } catch (err) { toast(err.message, true); }
  });
  $("#f-login").addEventListener("submit", async e => {
    e.preventDefault();
    try { await api("/api/login", { body: formData(e.target), quiet: true }); loadApp(); } catch (err) { toast(err.message, true); }
  });
  $("#logout").addEventListener("click", async () => { await api("/api/logout", { method: "POST" }); show("v-login"); });
  $$("#tabs button").forEach(b => b.addEventListener("click", () => {
    $$("#tabs button").forEach(x => x.classList.toggle("on", x === b));
    $$(".tab").forEach(t => t.classList.toggle("hidden", t.id !== b.dataset.tab));
    if (b.dataset.tab === "t-log") loadCalls();
    if (b.dataset.tab === "t-status") loadStatus();
  }));
  $$("form.cfg").forEach(f => f.addEventListener("submit", async e => {
    e.preventDefault();
    const data = formData(f);
    $$("input[type=checkbox][name]", f).forEach(el => data[el.name] = el.checked ? "1" : "0");
    try {
      const r = await api("/api/config", { body: data });
      toast(r.problems && r.problems.length ? "Saved. Still missing: " + r.problems.join("; ") : "Saved", !!(r.problems && r.problems.length));
      const c = await api("/api/config"); fill(c.config);
    } catch (err) { toast(err.message, true); }
  }));
  $("#save-persona").addEventListener("click", async () => {
    try { await api("/api/persona", { body: { yaml: $("#persona").value } }); toast("Persona saved"); } catch (err) { toast(err.message, true); }
  });
  $("#test-email").addEventListener("click", async () => {
    try { await api("/api/test-email", { method: "POST" }); toast("Test email sent. Check your inbox."); } catch (err) { toast(err.message, true); }
  });
  $("#t-call").addEventListener("submit", async e => {
    e.preventDefault();
    const d = formData(e.target);
    if (!d.dry_run && !confirm(`Really call ${d.phone} now?`)) return;
    try { const r = await api("/api/call", { body: d }); $("#call-result").textContent = JSON.stringify(r, null, 2); }
    catch (err) { $("#call-result").textContent = "Not started: " + err.message; }
  });
  $("#refresh").addEventListener("click", loadStatus);
  $("#load-audit").addEventListener("click", async () => {
    const rows = await api("/api/audit");
    const box = $("#audit"); box.classList.remove("hidden");
    box.textContent = rows.map(r => `${r.at}  ${r.actor}  ${r.action}  ${r.detail || ""}`).join("\n") || "Nothing yet.";
  });
  $("#show-token").addEventListener("click", async () => { $("#token").value = (await api("/api/token")).token; });
  $("#rotate-token").addEventListener("click", async () => {
    if (!confirm("Make a new API token? n8n and MCP stop working until you paste it there.")) return;
    $("#token").value = (await api("/api/token/rotate", { method: "POST" })).token; toast("New token made");
  });
  $("#f-password").addEventListener("submit", async e => {
    e.preventDefault();
    try { await api("/api/password", { body: formData(e.target) }); e.target.reset(); toast("Password changed"); } catch (err) { toast(err.message, true); }
  });

  const st = await api("/api/state", { quiet: true });
  if (st.needs_setup) show("v-setup"); else if (st.logged_in) loadApp(); else show("v-login");
});
