/* ==========================================================================
   InstaTrace OSINT v2 dashboard — vanilla JS, no framework, no CDN.
   Public or explicitly authorized data only.
   ========================================================================== */
"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const state = {
  boot: null,
  providers: [],
  modules: [],
  job: null,
  jobId: null,
  scanId: null,
  ws: null,
  wsRetry: null,
  wsRetries: 0,
  pollTimer: null,
  elapsedTimer: null,
  startedAt: null,
  finishedAt: null,
  results: {
    page: 1,
    pageSize: 50,
    query: "",
    category: "",
    verification: "",
    origin: "",
    module: "",
    status: "",
    sort: "first_seen:desc",
    total: 0,
    pages: 1,
    scanId: null,
  },
  detail: null,
  settings: null,
  updateInfo: null,
  system: null,
  systemTimer: null,
  searchTimer: null,
};

const TITLES = {
  overview: ["Overview", "Discover public Instagram information, monitor scans and inspect evidence."],
  results: ["Results", "Searchable, filterable evidence with source attribution and confidence."],
  history: ["Scan history", "Every local scan, with resume, cancel and download controls."],
  queries: ["Search queries", "The exact dorks executed for this scan and each provider's response."],
  comments: ["Comment records", "Authorized comment history and clearly labelled indexed snippets."],
  settings: ["Settings", "Rate limits, providers, API keys and access control."],
  about: ["Version & updates", "Build information, system resources and release checks."],
};

/* ------------------------------------------------------------------ utils */
const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
function esc(value) {
  return String(value === null || value === undefined ? "" : value).replace(/[&<>"']/g, (c) => ESCAPES[c]);
}
function safeHref(value) {
  const raw = String(value || "").trim();
  // Only absolute public web links are clickable.  Sources can legitimately be
  // labels such as "interactive paste" or a local export filename.
  if (!/^https?:\/\//i.test(raw)) return "#";
  try {
    const url = new URL(raw);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : "#";
  } catch {
    return "#";
  }
}
function num(value) {
  const n = Number(value || 0);
  return Number.isFinite(n) ? n.toLocaleString() : "0";
}
function fmtBytes(bytes) {
  const value = Number(bytes || 0);
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(units.length - 1, Math.floor(Math.log(value) / Math.log(1024)));
  return `${(value / Math.pow(1024, i)).toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}
function fmtDate(value, withTime = true) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const opts = withTime
    ? { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" }
    : { year: "numeric", month: "short", day: "2-digit" };
  return date.toLocaleString(undefined, opts);
}
function fmtDuration(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h ? `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
           : `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
function titleCase(value) {
  return String(value || "").replace(/[_-]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
function debounce(fn, wait = 300) {
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(fn, wait);
}
function toast(message, type = "info") {
  const box = $("#toasts");
  if (!box) return;
  const item = document.createElement("div");
  item.className = `toast ${type}`;
  item.textContent = message;
  box.appendChild(item);
  setTimeout(() => {
    item.style.opacity = "0";
    setTimeout(() => item.remove(), 250);
  }, 5200);
}
function showAlert(message, type = "error") {
  const box = $("#global-alert");
  box.textContent = message;
  box.className = `alert ${type}`;
  clearTimeout(showAlert._timer);
  showAlert._timer = setTimeout(() => box.classList.add("hidden"), 7000);
}
function hideAlert() {
  $("#global-alert").classList.add("hidden");
}
function setBusy(button, busy, label) {
  if (!button) return;
  if (busy) {
    button.dataset.label = button.innerHTML;
    button.disabled = true;
    button.innerHTML = label || "Working…";
  } else {
    button.disabled = false;
    if (button.dataset.label) button.innerHTML = button.dataset.label;
  }
}

async function api(path, options = {}) {
  const config = { credentials: "same-origin", headers: {}, ...options };
  if (config.body && !(config.body instanceof FormData)) {
    config.headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, config);
  if (response.status === 401) {
    window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
    throw new Error("Authentication required");
  }
  const text = await response.text();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { detail: text }; }
  if (!response.ok) {
    const detail = payload && (payload.detail || payload.error || payload.message);
    if (typeof detail === "string") throw new Error(detail);
    if (Array.isArray(detail)) {
      throw new Error(detail.map((item) => item.msg || JSON.stringify(item)).join("; "));
    }
    throw new Error(`Request failed (HTTP ${response.status})`);
  }
  return payload;
}

/* ------------------------------------------------------------------- nav */
function setView(name) {
  if (!TITLES[name]) name = "overview";
  $$(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.view === name));
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  const [title, subtitle] = TITLES[name];
  $("#view-title").textContent = title;
  $("#view-subtitle").textContent = subtitle;
  closeSidebar();
  if (name === "settings" && !state.settings) loadSettings();
  if (name === "about") {
    loadVersion();
    loadSystem();
  }
  if (name === "history") refreshScans();
  if (name === "results" && state.scanId) fetchResults();
}

function openSidebar() {
  $("#sidebar").classList.add("open");
  $("#scrim").hidden = false;
}
function closeSidebar() {
  $("#sidebar").classList.remove("open");
  $("#scrim").hidden = true;
}

/* ----------------------------------------------------------------- theme */
function setTheme(theme, persist = true) {
  const value = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = value;
  $$("[data-theme-set]").forEach((button) => button.classList.toggle("active", button.dataset.themeSet === value));
  if (persist) {
    try { localStorage.setItem("instatrace-theme", value); } catch { /* private mode */ }
  }
}
function initTheme() {
  let stored = "";
  try { stored = localStorage.getItem("instatrace-theme") || ""; } catch { stored = ""; }
  if (stored) setTheme(stored, false);
  else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) setTheme("light", false);
  else setTheme("dark", false);
  $$("[data-theme-set]").forEach((button) => {
    button.addEventListener("click", () => setTheme(button.dataset.themeSet));
  });
}

/* ----------------------------------------------------------------- modal */
function openModal(title, html) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = html;
  const dialog = $("#modal");
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
}
function closeModal() {
  const dialog = $("#modal");
  if (typeof dialog.close === "function") dialog.close();
  else dialog.removeAttribute("open");
}

/* -------------------------------------------------------------- rendering */
function renderModuleChips() {
  const container = $("#module-chips");
  const defaults = new Set((state.boot && state.boot.defaults.modules) || ["profile", "posts", "reels", "mentions", "comments"]);
  const modules = (state.modules || []).filter((item) => item.name !== "urls" && item.name !== "liked" && item.name !== "comment_import");
  container.innerHTML = modules.map((item) => {
    const checked = defaults.has(item.name) ? "checked" : "";
    return `<label class="chip ${checked ? "checked" : ""}" title="${esc(item.description || "")}">
      <input type="checkbox" value="${esc(item.name)}" ${checked}>
      <span class="chip-dot"></span>${esc(item.label || item.name)}
    </label>`;
  }).join("");
  container.addEventListener("change", (event) => {
    const label = event.target.closest(".chip");
    if (label) label.classList.toggle("checked", event.target.checked);
  });
}

function renderEngineGrid(target, providers, defaults) {
  const chosen = new Set(defaults || []);
  target.innerHTML = (providers || []).map((provider) => {
    const available = provider.name === "manual" || provider.available;
    const checked = chosen.has(provider.name) && available;
    const reason = provider.reason ? esc(provider.reason) : "";
    return `<label class="engine-card ${checked ? "checked" : ""} ${available ? "ready" : "unavailable"}" title="${reason}">
      <input type="checkbox" value="${esc(provider.name)}" ${checked ? "checked" : ""} ${available ? "" : "disabled"}>
      <span>${esc(provider.display_name || provider.name)}</span>
      <span class="engine-state">${available ? (provider.kind === "manual" ? "manual" : "ready") : "setup"}</span>
    </label>`;
  }).join("");
  target.addEventListener("change", (event) => {
    const card = event.target.closest(".engine-card");
    if (card) card.classList.toggle("checked", event.target.checked);
  });
}

function selectedValues(target) {
  return $$("input[type=checkbox]:checked", target).map((input) => input.value);
}

function renderStats(summary, counts) {
  const data = counts || {};
  $("#stat-urls").textContent = num(data.total);
  $("#stat-records").textContent = `${num(data.records)} records · ${num(data.duplicates)} duplicate refs`;
  $("#stat-posts").textContent = num(data.posts);
  $("#stat-reels").textContent = num(data.reels);
  $("#stat-mentions").textContent = num(data.mentions);
  $("#stat-liked").textContent = num(data.liked);
  $("#stat-confirmed").textContent = num(summary && summary.confirmed);
  $("#stat-verification").textContent = `${num(summary && summary.unverified)} unverified · ${num(summary && summary.probable)} probable`;
}

function statusPillClass(status) {
  const value = String(status || "idle").toLowerCase();
  if (["running", "queued", "starting"].includes(value)) return "pill-running";
  if (value === "paused") return "pill-paused";
  if (value === "completed") return "pill-completed";
  if (["failed", "cancelled", "interrupted"].includes(value)) return `pill-${value}`;
  if (value === "partial") return "pill-amber";
  return "pill-idle";
}

function setActiveStatus(status, label) {
  const pill = $("#active-status");
  pill.textContent = String(label || status || "idle").toUpperCase();
  pill.className = `pill ${statusPillClass(status)}`;
}

function setProgress(percent, queriesDone, queriesTotal, urls) {
  const pct = Math.max(0, Math.min(100, Number(percent) || 0));
  $("#progress-bar").style.width = `${pct}%`;
  $("#progress-wrap").setAttribute("aria-valuenow", String(Math.round(pct)));
  $("#progress-percent").textContent = `${pct.toFixed(pct < 10 ? 1 : 0)}%`;
  $("#progress-queries").textContent = `${num(queriesDone)} / ${num(queriesTotal)} queries`;
  $("#progress-urls").textContent = `${num(urls)} URLs`;
}

function updateElapsed() {
  if (!state.startedAt) { $("#progress-elapsed").textContent = "00:00"; return; }
  const end = state.finishedAt ? new Date(state.finishedAt).getTime() : Date.now();
  const seconds = (end - new Date(state.startedAt).getTime()) / 1000;
  $("#progress-elapsed").textContent = fmtDuration(seconds);
}

function renderJob(job, message) {
  if (!job) return;
  state.job = job;
  state.jobId = job.job_id || state.jobId;
  if (job.scan_id) state.scanId = job.scan_id;
  state.startedAt = job.started_at || state.startedAt;
  state.finishedAt = job.finished_at || "";
  const progress = job.progress || {};
  const username = job.username || progress.username || "—";
  $("#active-username").textContent = `@${username}`;
  $("#active-module").textContent = progress.current_label || progress.current_module || "waiting for module…";
  $("#active-subtitle").textContent = message || job.message || "Scanning public sources…";
  setActiveStatus(job.state || job.status, job.state || job.status);
  setProgress(progress.percent, progress.queries_done, progress.total_queries, progress.urls);

  const running = job.state === "running" || job.state === "queued";
  const paused = job.state === "paused";
  const active = ["running", "queued", "paused", "cancelling"].includes(job.state);
  $("#pause-btn").disabled = !(job.state === "running");
  $("#resume-btn").disabled = !paused;
  $("#cancel-btn").disabled = !active;
  $("#view-live-results").disabled = !job.scan_id;
  $("#start-btn").disabled = active;

  clearInterval(state.elapsedTimer);
  state.elapsedTimer = setInterval(updateElapsed, 1000);
  updateElapsed();

  if (!active) {
    clearInterval(state.elapsedTimer);
  }
  if (job.scan_id) {
    $("#view-live-results").dataset.id = String(job.scan_id);
    setExportLinks(job.scan_id);
  }
}

function appendLog(message, kind = "info") {
  const log = $("#event-log");
  if (!log) return;
  const empty = log.querySelector(".log-empty");
  if (empty) empty.remove();
  const line = document.createElement("div");
  line.className = `log-line ${kind}`;
  const stamp = new Date().toLocaleTimeString(undefined, { hour12: false });
  line.innerHTML = `<span class="log-key">${esc(stamp)}</span> ${esc(message)}`;
  log.appendChild(line);
  while (log.children.length > 160) log.removeChild(log.firstChild);
  log.scrollTop = log.scrollHeight;
}

function clearLog() {
  const log = $("#event-log");
  if (log) log.innerHTML = '<div class="log-line log-empty">Waiting for activity…</div>';
}

/* ------------------------------------------------------------------ jobs */
function connectJob(jobId) {
  if (!jobId) return;
  if (state.ws) {
    try { state.ws.close(); } catch { /* ignore */ }
    state.ws = null;
  }
  clearTimeout(state.wsRetry);
  clearInterval(state.pollTimer);
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${scheme}://${window.location.host}/api/ws/jobs/${encodeURIComponent(jobId)}`);
  state.ws = socket;

  socket.addEventListener("open", () => {
    state.wsRetries = 0;
    appendLog("Live progress connected", "ok");
  });

  socket.addEventListener("message", (event) => {
    let payload;
    try { payload = JSON.parse(event.data); } catch { return; }
    if (payload.type === "snapshot") {
      renderJob(payload.job, payload.job.message);
      (payload.events || []).slice(-30).forEach((item) => appendLog(item.message, logKind(item.type)));
      return;
    }
    if (payload.type === "ping") return;
    if (payload.type === "closed") {
      if (payload.job) renderJob(payload.job, payload.job.message);
      return;
    }
    if (payload.job) renderJob(payload.job, payload.message);
    if (payload.message) appendLog(payload.message, logKind(payload.type));
    if (payload.type === "finished" || payload.type === "failed" || payload.type === "cancelled") {
      clearInterval(state.elapsedTimer);
      state.finishedAt = payload.job && payload.job.finished_at ? payload.job.finished_at : new Date().toISOString();
      updateElapsed();
      refreshScans();
      const scanId = (payload.job && payload.job.scan_id) || (payload.data && payload.data.scan_id);
      if (scanId) {
        state.scanId = scanId;
        $("#start-btn").disabled = false;
        loadScan(scanId, { view: false, silent: true });
        toast(`Scan #${scanId} ${payload.job ? payload.job.state : "finished"}`, payload.type === "failed" ? "error" : "success");
        if (payload.type === "finished") setView("results");
      }
    }
  });

  socket.addEventListener("close", () => {
    state.ws = null;
    if (state.job && ["running", "queued", "paused", "cancelling"].includes(state.job.state)) {
      if (state.wsRetries < 4) {
        state.wsRetries += 1;
        appendLog(`Live socket closed — reconnecting (${state.wsRetries}/4)`, "warn");
        state.wsRetry = setTimeout(() => connectJob(state.jobId), 2500);
      } else {
        appendLog("Live socket unavailable — using polling", "warn");
      }
      startPolling();
    }
  });

  socket.addEventListener("error", () => {
    appendLog("Live socket error — falling back to polling", "warn");
    startPolling();
  });
}

function logKind(type) {
  if (["failed", "error", "blocked"].includes(type)) return "err";
  if (["warning", "cancelled"].includes(type)) return "warn";
  if (["finished", "started", "reports"].includes(type)) return "ok";
  return "info";
}

function startPolling() {
  if (state.pollTimer || !state.jobId) return;
  state.pollTimer = setInterval(async () => {
    if (!state.jobId) return;
    try {
      const data = await api(`/api/jobs/${encodeURIComponent(state.jobId)}`);
      renderJob(data.job, data.job.message);
      if (!["running", "queued", "paused", "cancelling"].includes(data.job.state)) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        refreshScans();
        if (data.job.scan_id) loadScan(data.job.scan_id, { view: false, silent: true });
      }
    } catch {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }, 2500);
}

async function control(action) {
  const id = state.job && state.job.scan_id ? `scans/${state.job.scan_id}` : state.jobId ? `jobs/${encodeURIComponent(state.jobId)}` : null;
  if (!id) { toast("No scan selected", "error"); return; }
  try {
    const data = await api(`/api/${id}/${action}`, { method: "POST" });
    if (data.job) renderJob(data.job, data.job.message);
    toast(`${titleCase(action)} requested`, "success");
    if (data.job) connectJob(data.job.job_id);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ------------------------------------------------------------------ scans */
async function startScan(event) {
  event.preventDefault();
  const username = $("#username").value.trim().replace(/^@/, "");
  if (!username) { toast("Enter an Instagram username", "error"); return; }
  const modules = selectedValues($("#module-chips"));
  if (!modules.length) { toast("Select at least one module", "error"); return; }
  const engines = selectedValues($("#engine-grid"));
  if (!engines.length) { toast("Select at least one search engine", "error"); return; }
  const formats = selectedValues($("#format-checks"));
  const payload = {
    username,
    modules,
    engines,
    depth: $("#depth").value,
    formats: formats.length ? formats : ["html"],
    validate_network: $("#validate-network").checked,
  };
  setBusy($("#start-btn"), true, "Starting…");
  try {
    const data = await api("/api/scans", { method: "POST", body: JSON.stringify(payload) });
    state.job = data.job;
    state.jobId = data.job.job_id;
    state.startedAt = data.job.started_at;
    state.finishedAt = "";
    clearLog();
    appendLog(`Scan of @${username} queued (${modules.join(", ")})`, "ok");
    renderJob(data.job, "Queued — connecting to live progress…");
    connectJob(data.job.job_id);
    refreshScans();
    toast("Scan started", "success");
  } catch (error) {
    showAlert(error.message, "error");
    toast(error.message, "error");
  } finally {
    setBusy($("#start-btn"), false);
    if (state.job && ["queued", "running", "paused", "cancelling"].includes(state.job.state)) {
      $("#start-btn").disabled = true;
    }
  }
}

function applyBrief(brief) {
  if (!brief) return;
  state.scanId = brief.id || brief.scan_id;
  renderStats(brief, brief);
  if (brief.id) {
    setExportLinks(brief.id);
    $("#results-title").textContent = `Discovered URLs · @${brief.username}`;
    $("#results-subtitle").textContent = `Scan #${brief.id} · ${titleCase(brief.status)} · ${brief.engine || "manual"} · ${fmtDate(brief.started_at)}`;
    $("#results-meta").textContent = `${num(brief.urls_total)} URLs · ${num(brief.confirmed)} confirmed · ${num(brief.unverified)} unverified`;
    $("#nav-results-count").textContent = num(brief.urls_total);
  }
}

function setExportLinks(scanId) {
  if (!scanId) return;
  const links = {
    "#export-html": `/api/scans/${scanId}/export/html`,
    "#export-json": `/api/scans/${scanId}/export/json`,
    "#export-csv": `/api/scans/${scanId}/export/csv`,
    "#export-txt": `/api/scans/${scanId}/export/txt`,
  };
  Object.entries(links).forEach(([selector, href]) => {
    const link = $(selector);
    if (!link) return;
    link.href = href;
    link.classList.remove("disabled");
    link.setAttribute("download", "");
  });
  $("#files-btn").disabled = false;
  $("#bundle-btn").disabled = false;
}

async function refreshScans() {
  try {
    const data = await api("/api/scans?limit=40");
    state.scans = data.scans || [];
    renderRecentScans();
    renderHistory();
    const first = state.scans[0];
    if (!state.scanId && first) applyBrief(first);
  } catch (error) {
    showAlert(`Could not load history: ${error.message}`, "error");
  }
}

function actionButtons(scan, compact) {
  const status = String(scan.status || "").toLowerCase();
  const buttons = [];
  buttons.push(`<button class="btn btn-ghost" data-action="open" data-id="${scan.id}">Open</button>`);
  if (["paused", "interrupted", "partial"].includes(status)) {
    buttons.push(`<button class="btn btn-secondary" data-action="resume" data-id="${scan.id}">Resume</button>`);
  }
  if (scan.active && ["running", "queued"].includes(status)) {
    buttons.push(`<button class="btn btn-ghost" data-action="pause" data-id="${scan.id}">Pause</button>`);
  }
  if (scan.active) {
    buttons.push(`<button class="btn btn-danger" data-action="cancel" data-id="${scan.id}">Cancel</button>`);
  }
  if (!compact) {
    buttons.push(`<a class="btn btn-ghost" href="/api/scans/${scan.id}/export/html" download>HTML</a>`);
    buttons.push(`<a class="btn btn-ghost" href="/api/scans/${scan.id}/bundle" download>ZIP</a>`);
  }
  return buttons.join("");
}

function renderRecentScans() {
  const container = $("#recent-scans");
  if (!state.scans.length) {
    container.innerHTML = '<p class="empty">No scans yet. Your first scan will appear here.</p>';
    return;
  }
  container.innerHTML = `<table>
    <thead><tr><th>Scan</th><th>Target</th><th>Status</th><th>URLs</th><th></th></tr></thead>
    <tbody>${state.scans.slice(0, 5).map((scan) => `<tr>
      <td class="mono">#${scan.id}</td>
      <td class="table-user">@${esc(scan.username)}</td>
      <td><span class="pill ${statusPillClass(scan.status)}">${esc(scan.status)}</span></td>
      <td>${num(scan.urls_total)}</td>
      <td><div class="row-actions">${actionButtons(scan, true)}</div></td>
    </tr>`).join("")}</tbody></table>`;
}

function renderHistory() {
  const body = $("#history-body");
  if (!state.scans.length) {
    body.innerHTML = '<tr><td colspan="8"><p class="empty">No scans yet.</p></td></tr>';
    return;
  }
  body.innerHTML = state.scans.map((scan) => `<tr>
    <td class="mono">#${scan.id}</td>
    <td class="table-user">@${esc(scan.username)}</td>
    <td><span class="pill ${statusPillClass(scan.status)}">${esc(scan.status)}</span></td>
    <td class="table-muted">${esc(scan.engine || "—")}</td>
    <td>${num(scan.urls_total)}</td>
    <td><div class="verif-stack">
      <span class="badge confirmed">${num(scan.confirmed)}</span>
      <span class="badge probable">${num(scan.probable)}</span>
      <span class="badge unverified">${num(scan.unverified)}</span>
    </div></td>
    <td class="table-muted">${fmtDate(scan.started_at)}</td>
    <td><div class="row-actions">${actionButtons(scan, false)}</div></td>
  </tr>`).join("");
}

async function loadScan(scanId, options = {}) {
  if (!scanId) return;
  const { view = false, silent = false } = options;
  try {
    const detail = await api(`/api/scans/${scanId}`);
    state.detail = detail;
    state.scanId = scanId;
    applyBrief({ ...detail.summary, ...detail.scan, id: scanId, urls_total: detail.summary.urls_total });
    renderProfile(detail.profile, detail.scan);
    renderNotes(detail.notes);
    renderQueries(detail.queries);
    renderComments(detail);
    renderImports(detail.imports);
    renderFiles(detail.files);
    if (detail.job) {
      renderJob(detail.job, detail.job.message);
      if (detail.job.active) connectJob(detail.job.job_id);
    }
    state.results.scanId = scanId;
    state.results.page = 1;
    await fetchResults();
    if (view) setView("results");
  } catch (error) {
    if (!silent) {
      showAlert(error.message, "error");
      toast(error.message, "error");
    }
  }
}

async function handleAction(action, id) {
  if (!id) return;
  if (action === "open") {
    await loadScan(Number(id), { view: true });
    return;
  }
  const path = `/api/scans/${id}/${action}`;
  try {
    const data = await api(path, { method: "POST" });
    toast(`${titleCase(action)} requested`, "success");
    refreshScans();
    if (data.job) {
      state.jobId = data.job.job_id;
      state.job = data.job;
      renderJob(data.job, data.job.message);
      connectJob(data.job.job_id);
    }
    setTimeout(() => loadScan(Number(id), { view: false, silent: true }), 900);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ----------------------------------------------------------------- results */
async function fetchResults() {
  if (!state.scanId) return;
  const params = new URLSearchParams();
  params.set("page", String(state.results.page));
  params.set("page_size", String(state.results.pageSize));
  const [sort, direction] = state.results.sort.split(":");
  params.set("sort", sort || "first_seen");
  params.set("direction", direction || "desc");
  if (state.results.query) params.set("q", state.results.query);
  ["category", "verification", "origin", "module", "status"].forEach((key) => {
    if (state.results[key]) params.append(key, state.results[key]);
  });
  try {
    const data = await api(`/api/scans/${state.scanId}/results?${params.toString()}`);
    state.results.total = data.total;
    state.results.pages = data.pages;
    renderResults(data);
    renderFacets(data.facets);
    $("#nav-results-count").textContent = num(data.counts.total);
    $("#results-meta").textContent = `${num(data.total)} matching · ${num(data.records)} records · ${num(data.unique_urls)} unique URLs · ${num(data.duplicates_merged)} duplicate refs merged`;
    $("#page-info").textContent = `Page ${data.page} of ${data.pages}`;
    $("#page-prev").disabled = data.page <= 1;
    $("#page-next").disabled = data.page >= data.pages;
    renderStats(data.summary, data.counts);
  } catch (error) {
    $("#results-body").innerHTML = `<tr><td colspan="6"><p class="empty">${esc(error.message)}</p></td></tr>`;
    toast(error.message, "error");
  }
}

function renderResults(data) {
  const body = $("#results-body");
  if (!data.items || !data.items.length) {
    body.innerHTML = `<tr><td colspan="6"><p class="empty">No URLs match these filters.</p></td></tr>`;
    return;
  }
  body.innerHTML = data.items.map((row) => {
    const sources = (row.sources || []).map((source) => {
      const href = safeHref(source.source_url);
      const link = source.source_url
        ? (href !== "#"
            ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(source.source_url)}</a>`
            : `<span class="source-label">${esc(source.source_url)}</span>`)
        : "";
      const meta = [source.engine, source.query].filter(Boolean).map((item) => esc(item)).join(" · ");
      return `<div class="source-item">${link}${meta ? `<div class="source-meta">${meta}</div>` : ""}</div>`;
    }).join("");
    const sourceBlock = sources
      ? `<details class="sources"><summary>${num((row.sources || []).length)} source${(row.sources || []).length === 1 ? "" : "s"}</summary><div class="source-list">${sources}</div></details>`
      : "";
    return `<tr>
      <td><span class="tag">${esc(row.category || "other")}</span></td>
      <td>
        <a class="result-url" href="${esc(safeHref(row.url))}" target="_blank" rel="noopener noreferrer">${esc(row.url)}</a>
        ${row.title ? `<div class="result-title">${esc(row.title)}</div>` : ""}
        ${row.snippet ? `<div class="result-snippet">${esc(row.snippet)}</div>` : ""}
        ${sourceBlock}
      </td>
      <td><span class="badge ${esc(row.verification || "unverified")}">${esc(row.verification || "unverified")}</span>
        <div class="table-muted">${Math.round((Number(row.confidence) || 0) * 100)}% match</div></td>
      <td><span class="tag">${esc(row.module || "—")}</span></td>
      <td><span class="status-dot ${esc(row.status || "")}"></span>${esc(row.status || "unknown")}</td>
      <td class="table-muted">${fmtDate(row.first_seen || row.scan_seen_at)}</td>
    </tr>`;
  }).join("");
}

function renderFacets(facets) {
  const mapping = {
    "#filter-category": facets.categories,
    "#filter-verification": facets.verifications,
    "#filter-origin": facets.origins,
    "#filter-module": facets.modules,
    "#filter-status": facets.statuses,
  };
  Object.entries(mapping).forEach(([selector, counts]) => {
    const select = $(selector);
    if (!select) return;
    const current = select.value;
    const label = select.options[0] ? select.options[0].textContent : "All";
    select.innerHTML = `<option value="">${esc(label)}</option>` + Object.entries(counts || {}).map(
      ([key, count]) => `<option value="${esc(key)}">${esc(titleCase(key))} (${num(count)})</option>`
    ).join("");
    select.value = current && Object.prototype.hasOwnProperty.call(counts || {}, current) ? current : "";
  });
}

function resetFilters() {
  state.results = { ...state.results, page: 1, query: "", category: "", verification: "", origin: "", module: "", status: "", sort: "first_seen:desc" };
  $("#results-search").value = "";
  ["#filter-category", "#filter-verification", "#filter-origin", "#filter-module", "#filter-status"].forEach((selector) => { $(selector).value = ""; });
  $("#sort-select").value = "first_seen:desc";
  fetchResults();
}

/* ------------------------------------------------------------- detail views */
function renderProfile(profile, scan) {
  const card = $("#profile-card");
  if (!profile) { card.classList.add("hidden"); return; }
  card.classList.remove("hidden");
  $("#profile-status").textContent = profile.status || "unknown";
  $("#profile-status").className = `pill ${statusPillClass(profile.status === "ok" ? "completed" : profile.status)}`;
  const avatar = profile.profile_pic_url
    ? `<img class="avatar" src="${esc(safeHref(profile.profile_pic_url))}" alt="Profile picture" referrerpolicy="no-referrer">`
    : `<div class="avatar">${esc((profile.username || "?")[0].toUpperCase())}</div>`;
  const external = (profile.external_links || []).map((link) => `<a href="${esc(safeHref(link))}" target="_blank" rel="noopener noreferrer">${esc(link)}</a>`).join("<br>");
  $("#profile-body").innerHTML = `
    ${avatar}
    <div class="profile-info">
      <h3>${esc(profile.full_name || profile.username || scan.username)}</h3>
      <div class="handle">@${esc(profile.username || scan.username)} · <a href="${esc(safeHref(profile.url))}" target="_blank" rel="noopener noreferrer">instagram.com/${esc(profile.username || scan.username)}</a></div>
      ${profile.biography ? `<div class="profile-bio">${esc(profile.biography)}</div>` : '<div class="profile-bio muted">No public bio available.</div>'}
      <div class="kv-grid">
        <div class="kv"><span>Followers</span><b>${profile.follower_count === null || profile.follower_count === undefined ? "n/a" : num(profile.follower_count)}</b></div>
        <div class="kv"><span>Following</span><b>${profile.following_count === null || profile.following_count === undefined ? "n/a" : num(profile.following_count)}</b></div>
        <div class="kv"><span>Posts</span><b>${profile.post_count === null || profile.post_count === undefined ? "n/a" : num(profile.post_count)}</b></div>
        <div class="kv"><span>Private</span><b>${profile.is_private ? "yes" : "no"}</b></div>
      </div>
      ${external ? `<div class="hint">Bio links:<br>${external}</div>` : ""}
    </div>`;
}

function renderNotes(notes) {
  const box = $("#scan-notes");
  if (!notes || !notes.length) { box.innerHTML = ""; return; }
  box.innerHTML = notes.map((note) => `<div class="note">${esc(note)}</div>`).join("");
}

function renderQueries(queries) {
  const body = $("#queries-body");
  $("#queries-scan").textContent = state.scanId ? `scan #${state.scanId}` : "—";
  if (!queries || !queries.length) {
    body.innerHTML = '<tr><td colspan="6"><p class="empty">No queries recorded for this scan.</p></td></tr>';
    return;
  }
  body.innerHTML = queries.map((query) => `<tr>
    <td>${esc(query.engine || "—")}</td>
    <td><span class="tag">${esc(query.module || "—")}</span></td>
    <td class="mono">${esc(query.query)}</td>
    <td><span class="status-dot ${esc(query.status)}"></span>${esc(query.status)}</td>
    <td>${num(query.result_count)}</td>
    <td class="table-muted">${fmtDate(query.executed_at)}</td>
  </tr>`).join("");
}

function renderComments(detail) {
  const body = $("#comments-body");
  const records = detail.public_comments || [];
  $("#comments-scan").textContent = state.scanId ? `scan #${state.scanId}` : "—";
  if (!records.length) {
    body.innerHTML = '<tr><td colspan="5"><p class="empty">No comment records for this scan. Import your own export to add authorized history.</p></td></tr>';
    return;
  }
  body.innerHTML = records.map((record) => {
    const authorized = String(record.origin || "").startsWith("import") || record.verification === "confirmed";
    const sourceHref = safeHref(record.source);
    const source = sourceHref !== "#" ? `<a href="${esc(sourceHref)}" target="_blank" rel="noopener noreferrer">${esc(record.source)}</a>` : esc(record.source || "—");
    return `<tr>
      <td><span class="badge ${authorized ? "confirmed" : "unverified"}">${authorized ? "authorized" : "indexed lead"}</span></td>
      <td><a class="result-url" href="${esc(safeHref(record.url))}" target="_blank" rel="noopener noreferrer">${esc(record.url)}</a></td>
      <td>${esc(record.comment_text || "—")}${record.note ? `<div class="table-muted">${esc(record.note)}</div>` : ""}</td>
      <td class="table-muted">${fmtDate(record.timestamp)}</td>
      <td class="table-muted">${source}</td>
    </tr>`;
  }).join("");
}

function renderImports(imports) {
  const body = $("#imports-body");
  if (!imports || !imports.length) {
    body.innerHTML = '<tr><td colspan="6"><p class="empty">No authorized imports recorded.</p></td></tr>';
    return;
  }
  body.innerHTML = imports.map((item) => `<tr>
    <td class="table-muted">${fmtDate(item.imported_at)}</td>
    <td class="mono">${esc(item.source_file || "—")}</td>
    <td>${esc(item.export_type || "—")}</td>
    <td>${num(item.likes)}</td>
    <td>${num(item.comments)}</td>
    <td>${num(item.skipped)}</td>
  </tr>`).join("");
}

function renderFiles(files) {
  state.files = files || [];
}

/* ------------------------------------------------------------------ files */
function showFiles() {
  if (!state.scanId) return;
  const files = state.files || [];
  const html = files.length
    ? `<div class="file-list">${files.map((file) => `<div class="file-item">
        <a class="mono" href="${esc(file.url)}" download>${esc(file.name)}</a>
        <span class="file-meta">${fmtBytes(file.size)}</span>
      </div>`).join("")}</div>
      <div class="form-actions"><a class="btn btn-secondary btn-sm" href="/api/scans/${state.scanId}/bundle" download>Download complete ZIP</a></div>`
    : '<p class="empty">No artifacts have been written for this scan yet.</p>';
  openModal(`Scan #${state.scanId} files`, html);
}

/* --------------------------------------------------------------- dorks UI */
async function previewDorks() {
  const username = $("#username").value.trim().replace(/^@/, "");
  if (!username) { toast("Enter a username first", "error"); return; }
  const modules = selectedValues($("#module-chips"));
  const engines = selectedValues($("#engine-grid"));
  const params = new URLSearchParams({ username });
  modules.forEach((item) => params.append("modules", item));
  engines.forEach((item) => params.append("engines", item));
  try {
    const data = await api(`/api/dorks?${params.toString()}`);
    const blocks = Object.entries(data.grouped || {}).map(([module, entries]) => `<div class="dork-block">
      <h3>${esc(module)} · ${entries.length}</h3>
      ${entries.map((entry) => `<div class="dork-line"><span>${esc(entry.query)}</span>${entry.url ? `<a href="${esc(safeHref(entry.url))}" target="_blank" rel="noopener noreferrer">open ${esc(entry.engine)} →</a>` : ""}</div>`).join("")}
    </div>`).join("");
    openModal(`Dork preview · @${data.username} · ${data.count} entries`, blocks || '<p class="empty">No dorks generated.</p>');
  } catch (error) {
    toast(error.message, "error");
  }
}

/* ------------------------------------------------------------------ import */
async function submitImport(event) {
  event.preventDefault();
  const fileInput = $("#import-file");
  if (!fileInput.files.length) { toast("Choose an export file", "error"); return; }
  const form = new FormData();
  form.append("file", fileInput.files[0]);
  form.append("username", $("#import-username").value.trim().replace(/^@/, ""));
  form.append("kind", $("#import-kind").value);
  setBusy($("#import-btn"), true, "Importing…");
  try {
    const data = await api("/api/imports", { method: "POST", body: form });
    const result = data.import;
    toast(`Imported ${result.added_urls} URLs and ${result.stored_comments} comment records`, "success");
    appendLog(`Authorized import complete · scan #${result.scan_id}`, "ok");
    $("#import-form").reset();
    await refreshScans();
    if (result.scan_id) await loadScan(result.scan_id, { view: true });
  } catch (error) {
    showAlert(error.message, "error");
    toast(error.message, "error");
  } finally {
    setBusy($("#import-btn"), false);
  }
}

/* ---------------------------------------------------------------- settings */
async function loadSettings() {
  try {
    const settings = await api("/api/settings");
    state.settings = settings;
    $("#settings-path").textContent = settings.paths.config;
    $("#set-rate").value = settings.general.rate_limit;
    $("#set-concurrency").value = settings.general.concurrency;
    $("#set-timeout").value = settings.general.request_timeout;
    $("#set-retries").value = settings.general.max_retries;
    $("#set-depth").value = settings.search.default_depth;
    $("#set-proxy").value = settings.general.proxy || "";
    $("#set-tls").checked = Boolean(settings.general.verify_tls);
    $("#set-open-reports").checked = Boolean(settings.general.open_reports);
    Object.entries({
      google_api_key: "#key-google",
      google_cx: "#key-google-cx",
      brave_api_key: "#key-brave",
      serpapi_key: "#key-serpapi",
    }).forEach(([key, selector]) => {
      const input = $(selector);
      input.value = "";
      input.placeholder = settings.configured_keys && settings.configured_keys[key] ? "configured (leave blank to keep)" : "not set";
    });
    $("#settings-web").textContent = `Bound to ${settings.web.host}:${settings.web.port} · ${settings.web.auth_required ? "token authentication enabled" : "localhost only"}`;
    renderEngineGrid($("#settings-providers"), state.providers, settings.search.providers);
  } catch (error) {
    showAlert(`Settings unavailable: ${error.message}`, "error");
  }
}

async function saveSettings(event) {
  event.preventDefault();
  const apiKeys = {};
  $$("[data-key]", $("#settings-form")).forEach((input) => {
    if (input.value.trim()) apiKeys[input.dataset.key] = input.value.trim();
  });
  const payload = {
    general: {
      rate_limit: Number($("#set-rate").value),
      concurrency: Number($("#set-concurrency").value),
      request_timeout: Number($("#set-timeout").value),
      max_retries: Number($("#set-retries").value),
      verify_tls: $("#set-tls").checked,
      open_reports: $("#set-open-reports").checked,
      proxy: $("#set-proxy").value.trim(),
    },
    search: {
      providers: selectedValues($("#settings-providers")),
      default_depth: $("#set-depth").value,
    },
    api_keys: apiKeys,
    web: $("#set-token").value.trim() ? { token: $("#set-token").value.trim() } : null,
  };
  if (!payload.search.providers.length) { toast("Choose at least one provider", "error"); return; }
  setBusy($("#settings-save"), true, "Saving…");
  try {
    const data = await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    state.settings = data.settings;
    $("#set-token").value = "";
    toast("Settings saved", "success");
    if (data.changed && data.changed.length) appendLog(`Settings updated: ${data.changed.join(", ")}`, "ok");
    if (data.restart_required) toast("Access token changed — authentication is active immediately.", "info");
    loadSettings();
  } catch (error) {
    showAlert(error.message, "error");
    toast(error.message, "error");
  } finally {
    setBusy($("#settings-save"), false);
  }
}

/* ------------------------------------------------------------ about/system */
async function loadVersion() {
  try {
    const info = await api("/api/version");
    $("#about-version").textContent = info.version;
    const meta = {
      Application: info.app,
      Version: info.version,
      Developer: info.developer,
      Python: info.python,
      Platform: info.platform,
      Database: info.database.path,
      "Schema version": info.database.schema_version,
      "Database size": fmtBytes(info.database.size_bytes),
      Scans: num(info.database.scans),
      Accounts: num(info.database.accounts),
      "URLs stored": num(info.database.urls),
      Imports: num(info.database.imports),
      "Web host": `${info.web.host}:${info.web.port}`,
      "Auth required": info.web.auth_required ? "yes" : "no",
    };
    $("#about-meta").innerHTML = Object.entries(meta).map(([key, value]) => `<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`).join("");
    $("#feature-list").innerHTML = (info.features || []).map((feature) => `<li>${esc(feature)}</li>`).join("");
    $("#version-badge").textContent = `v${info.version}`;
  } catch (error) {
    $("#about-meta").innerHTML = `<dt>Error</dt><dd>${esc(error.message)}</dd>`;
  }
}

async function loadSystem() {
  try {
    const data = await api("/api/system");
    state.system = data;
    const cpu = Number(data.cpu.percent || 0);
    const mem = Number(data.memory.percent || 0);
    const disk = Number(data.disk.percent || 0);
    $("#chip-cpu").textContent = `${cpu.toFixed(0)}%`;
    $("#chip-mem").textContent = `${mem.toFixed(0)}%`;
    $("#chip-disk").textContent = `${disk.toFixed(0)}%`;
    setMeter("#meter-cpu", "#meter-cpu-label", cpu);
    setMeter("#meter-mem", "#meter-mem-label", mem);
    setMeter("#meter-disk", "#meter-disk-label", disk);
    $("#system-time").textContent = new Date(data.timestamp).toLocaleTimeString(undefined, { hour12: false });
    const meta = {
      Host: data.host.hostname,
      System: `${data.host.system} ${data.host.release}`,
      Machine: data.host.machine,
      Python: data.host.python,
      "Load (1/5/15)": `${data.cpu.load["1m"] ?? "—"} / ${data.cpu.load["5m"] ?? "—"} / ${data.cpu.load["15m"] ?? "—"}`,
      Cores: data.cpu.cores,
      "Process RSS": fmtBytes(data.process.rss),
      "Process PID": data.process.pid,
      Threads: data.process.threads,
      "Host uptime": fmtDuration(data.host.uptime_seconds),
      "Dashboard uptime": fmtDuration(data.process.uptime_seconds),
      "Database size": fmtBytes(data.database_bytes),
      "Memory total": fmtBytes(data.memory.total),
      "Disk free": fmtBytes(data.disk.free),
      "psutil available": data.psutil ? "yes" : "no (stdlib fallback)",
    };
    $("#system-meta").innerHTML = Object.entries(meta).map(([key, value]) => `<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`).join("");
  } catch (error) {
    $("#system-meta").innerHTML = `<dt>Error</dt><dd>${esc(error.message)}</dd>`;
  }
}

function setMeter(barSelector, labelSelector, value) {
  const bar = $(barSelector);
  bar.style.width = `${Math.max(0, Math.min(100, value))}%`;
  bar.classList.toggle("warn", value >= 70 && value < 85);
  bar.classList.toggle("danger", value >= 85);
  $(labelSelector).textContent = `${value.toFixed(0)}%`;
}

async function checkUpdates(force = true) {
  const result = $("#update-result");
  result.classList.remove("hidden", "available", "error");
  result.innerHTML = '<span class="muted">Checking GitHub releases…</span>';
  try {
    const data = await api(`/api/updates/check?force=${force ? "true" : "false"}`);
    state.updateInfo = data;
    if (data.error) {
      result.classList.add("error");
      result.innerHTML = `<b>Update check unavailable.</b><br><span class="muted">${esc(data.error)}</span>`;
      toast("Update check failed", "error");
      return;
    }
    if (data.update_available) {
      result.classList.add("available");
      result.innerHTML = `<b>Version ${esc(data.latest)} is available</b> (you run ${esc(data.current)}).<br>
        <a href="${esc(safeHref(data.release_url))}" target="_blank" rel="noopener noreferrer">Open the GitHub release →</a>
        ${data.notes ? `<pre>${esc(data.notes)}</pre>` : ""}`;
      toast(`InstaTrace ${data.latest} is available`, "success");
    } else {
      result.innerHTML = `<b>You are up to date.</b> Latest published version: ${esc(data.latest)}.`;
      toast("InstaTrace is up to date", "success");
    }
  } catch (error) {
    result.classList.add("error");
    result.innerHTML = `<b>Update check failed.</b><br><span class="muted">${esc(error.message)}</span>`;
  }
}

/* ------------------------------------------------------------------- boot */
async function bootstrap() {
  try {
    const data = await api("/api/bootstrap");
    state.boot = data;
    state.providers = data.providers || [];
    state.modules = data.modules || [];
    state.scans = data.scans || [];
    state.system = data.system;
    renderModuleChips();
    renderEngineGrid($("#engine-grid"), state.providers, data.defaults.providers);
    renderRecentScans();
    renderHistory();
    if (data.system) {
      const cpu = Number(data.system.cpu.percent || 0);
      const mem = Number(data.system.memory.percent || 0);
      const disk = Number(data.system.disk.percent || 0);
      $("#chip-cpu").textContent = `${cpu.toFixed(0)}%`;
      $("#chip-mem").textContent = `${mem.toFixed(0)}%`;
      $("#chip-disk").textContent = `${disk.toFixed(0)}%`;
    }
    const active = (data.jobs || [])[0];
    if (active) {
      state.jobId = active.job_id;
      renderJob(active, active.message);
      connectJob(active.job_id);
    } else if (state.scans.length) {
      applyBrief(state.scans[0]);
      await loadScan(state.scans[0].id, { view: false, silent: true });
    }
    if (data.auth && data.auth.required) {
      $("#footer-auth").textContent = "Token authentication enabled";
    }
    loadSystem();
    loadVersion();
  } catch (error) {
    showAlert(`Dashboard could not initialise: ${error.message}`, "error");
  }
}

function bindEvents() {
  $$(".nav-item").forEach((button) => button.addEventListener("click", () => setView(button.dataset.view)));
  $$("[data-view]").forEach((element) => {
    if (element.classList.contains("nav-item")) return;
    element.addEventListener("click", () => setView(element.dataset.view));
  });
  $("#menu-btn").addEventListener("click", openSidebar);
  $("#scrim").addEventListener("click", closeSidebar);
  $("#scan-form").addEventListener("submit", startScan);
  $("#import-form").addEventListener("submit", submitImport);
  $("#settings-form").addEventListener("submit", saveSettings);
  $("#dorks-btn").addEventListener("click", previewDorks);
  $("#modules-all").addEventListener("click", () => {
    const boxes = $$("#module-chips input[type=checkbox]");
    const allChecked = boxes.every((box) => box.checked);
    boxes.forEach((box) => {
      box.checked = !allChecked;
      box.closest(".chip").classList.toggle("checked", box.checked);
    });
  });
  $("#pause-btn").addEventListener("click", () => control("pause"));
  $("#resume-btn").addEventListener("click", () => control("resume"));
  $("#cancel-btn").addEventListener("click", () => {
    if (confirm("Cancel this scan? Partial evidence and reports are preserved.")) control("cancel");
  });
  $("#view-live-results").addEventListener("click", () => {
    const id = $("#view-live-results").dataset.id || state.scanId;
    if (id) loadScan(Number(id), { view: true });
  });

  $("#results-search").addEventListener("input", (event) => {
    state.results.query = event.target.value.trim();
    state.results.page = 1;
    debounce(fetchResults);
  });
  [["#filter-category", "category"], ["#filter-verification", "verification"], ["#filter-origin", "origin"], ["#filter-module", "module"], ["#filter-status", "status"]].forEach(([selector, key]) => {
    $(selector).addEventListener("change", (event) => {
      state.results[key] = event.target.value;
      state.results.page = 1;
      fetchResults();
    });
  });
  $("#sort-select").addEventListener("change", (event) => {
    state.results.sort = event.target.value;
    state.results.page = 1;
    fetchResults();
  });
  $("#filter-reset").addEventListener("click", resetFilters);
  $("#page-prev").addEventListener("click", () => {
    if (state.results.page > 1) { state.results.page -= 1; fetchResults(); }
  });
  $("#page-next").addEventListener("click", () => {
    if (state.results.page < state.results.pages) { state.results.page += 1; fetchResults(); }
  });
  $("#files-btn").addEventListener("click", showFiles);
  $("#bundle-btn").addEventListener("click", () => {
    if (state.scanId) window.location.href = `/api/scans/${state.scanId}/bundle`;
  });
  $("#history-refresh").addEventListener("click", refreshScans);
  $("#check-updates").addEventListener("click", () => checkUpdates(true));
  $("#update-btn").addEventListener("click", () => { setView("about"); checkUpdates(true); });
  $("#modal-close").addEventListener("click", closeModal);
  $("#modal").addEventListener("click", (event) => {
    if (event.target === $("#modal")) closeModal();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeModal();
    if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
      event.preventDefault();
      setView("results");
      $("#results-search").focus();
    }
  });
  $("#recent-scans").addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (button) handleAction(button.dataset.action, button.dataset.id);
  });
  $("#history-body").addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (button) handleAction(button.dataset.action, button.dataset.id);
  });
  window.addEventListener("online", () => toast("Connection restored", "success"));
  window.addEventListener("offline", () => toast("You are offline — live updates paused", "error"));
}

function startSystemPolling() {
  clearInterval(state.systemTimer);
  state.systemTimer = setInterval(() => {
    const active = document.querySelector(".view.active");
    if (active && ["view-overview", "view-about"].includes(active.id)) loadSystem();
  }, 8000);
}

function boot() {
  if (window.__instatraceBooted) return;
  window.__instatraceBooted = true;
  initTheme();
  bindEvents();
  bootstrap();
  startSystemPolling();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", boot);
} else {
  boot();
}
