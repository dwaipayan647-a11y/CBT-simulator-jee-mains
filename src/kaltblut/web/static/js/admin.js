(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const CSRF = document.querySelector('meta[name="csrf-token"]').content;
  const MAX_DOM_ROWS = 2000;

  let lastId = 0;
  let logReqSeq = 0;
  let timer = null;
  let activeTab = "logs";
  let defaults = {};

  function esc(s) {
    return String(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  }

  async function api(url, opts = {}) {
    const headers = { "X-CSRF-Token": CSRF, ...(opts.headers || {}) };
    if (opts.body) headers["Content-Type"] = "application/json";
    let res;
    try {
      res = await fetch(url, { ...opts, headers });
    } catch (_) {
      return { ok: false, status: 0, data: { message: "Network error" } };
    }
    if (res.status === 401) { window.location.href = "/admin/login"; return { ok: false, status: 401, data: {} }; }
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  /* ---------- Tabs ---------- */
  function switchTab(tab) {
    activeTab = tab;
    document.querySelectorAll(".dash-tab").forEach((b) => {
      const on = b.dataset.tab === tab;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", String(on));
    });
    $("panelLogs").hidden = tab !== "logs";
    $("panelSettings").hidden = tab !== "settings";
    $("panelSystem").hidden = tab !== "system";
    if (tab === "settings") loadSettings();
    if (tab === "system") loadSystem();
    if (tab === "logs") fetchLogs(false);
  }

  /* ---------- Logs ---------- */
  function rowHtml(e) {
    const exc = e.exc ? `<pre class="log-exc">${esc(e.exc)}</pre>` : "";
    return `<div class="log-row lvl-${esc(e.level)}" data-id="${e.id}">` +
      `<span class="log-time">${esc(e.time)}</span>` +
      `<span class="log-level">${esc(e.level)}</span>` +
      `<span class="log-logger">${esc(e.logger)}</span>` +
      `<span class="log-msg">${esc(e.message)}</span>${exc}</div>`;
  }

  async function fetchLogs(incremental = true) {
    if (activeTab !== "logs") return;
    const seq = ++logReqSeq;
    const view = $("logView");
    if (!incremental) { lastId = 0; view.innerHTML = ""; }
    const params = new URLSearchParams({
      since: String(lastId), level: $("logLevel").value, q: $("logSearch").value, limit: "500"
    });
    const r = await api(`/admin/api/logs?${params}`);
    if (!r.ok || seq !== logReqSeq) return;
    const { entries, latest_id, buffered, capacity } = r.data;
    lastId = latest_id;
    $("logStats").textContent = `${buffered} / ${capacity} buffered`;
    if (!entries.length) {
      if (!view.children.length) view.innerHTML = `<div class="log-empty">No log entries match.</div>`;
      return;
    }
    const empty = view.querySelector(".log-empty");
    if (empty) empty.remove();
    view.insertAdjacentHTML("beforeend", entries.map(rowHtml).join(""));
    while (view.children.length > MAX_DOM_ROWS) view.removeChild(view.firstChild);
    if ($("logFollow").checked) view.scrollTop = view.scrollHeight;
  }

  function resetTimer() {
    if (timer) clearInterval(timer);
    timer = $("logLive").checked ? setInterval(() => fetchLogs(true), 2000) : null;
  }

  let searchDebounce = null;

  /* ---------- Settings ---------- */
  function fillSettings(settings) {
    document.querySelectorAll("#settingsForm [data-key]").forEach((el) => {
      el.value = String(settings[el.dataset.key]);
    });
  }

  function setAlert(type, msg) {
    const el = $("settingsAlert");
    if (!msg) { el.className = "alert-box"; el.textContent = ""; return; }
    el.className = `alert-box show alert-${type}`;
    el.textContent = msg;
  }

  async function loadSettings() {
    setAlert(null, "");
    const r = await api("/admin/api/settings");
    if (!r.ok) return;
    defaults = r.data.defaults;
    fillSettings(r.data.settings);
    Object.entries(r.data.meta).forEach(([k, m]) => {
      const h = document.querySelector(`[data-hint="${k}"]`);
      if (h) h.textContent = m.description;
    });
  }

  async function saveSettings(e) {
    e.preventDefault();
    const body = {};
    document.querySelectorAll("#settingsForm [data-key]").forEach((el) => {
      const key = el.dataset.key;
      if (el.type === "number") body[key] = el.value === "" ? null : Number(el.value);
      else if (key === "request_logging") body[key] = el.value === "true";
      else body[key] = el.value;
    });
    const r = await api("/admin/api/settings", { method: "POST", body: JSON.stringify(body) });
    if (r.ok) { setAlert("success", "Settings saved and applied."); fillSettings(r.data.settings); }
    else setAlert("error", r.data.message || "Failed to save settings.");
  }

  /* ---------- System ---------- */
  const fmtBytes = (n) => {
    if (n < 1024) return `${n} B`;
    const u = ["KB", "MB", "GB"]; let v = n / 1024, i = 0;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(1)} ${u[i]}`;
  };
  const fmtUptime = (s) => {
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`;
  };

  async function loadSystem() {
    const r = await api("/admin/api/system");
    if (!r.ok) return;
    const { runtime, data, logging, paths, security } = r.data;
    const st = data.attempts_by_status || {};
    const cards = [
      { label: "Papers", val: data.papers, sub: `${data.questions} questions` },
      { label: "Attempts", val: data.attempts_total, sub: `${st.submitted || 0} submitted · ${st.in_progress || 0} in progress` },
      { label: "Database", val: fmtBytes(data.db_bytes), sub: "SQLite file" },
      { label: "Media", val: fmtBytes(data.media_bytes), sub: `${data.media_files} files` },
      { label: "Uptime", val: fmtUptime(runtime.uptime_seconds), sub: `PID ${runtime.pid}` },
      { label: "Log file", val: fmtBytes(logging.log_file_bytes), sub: `${logging.buffered}/${logging.capacity} in memory` }
    ];
    $("sysKpis").innerHTML = cards.map((c) => `
      <div class="kpi-card"><div class="kpi-label">${esc(c.label)}</div>
      <div class="kpi-val">${esc(c.val)}</div><div class="kpi-sub">${esc(c.sub)}</div></div>`).join("");
    const rows = [
      ["Python", runtime.python], ["Flask", runtime.flask], ["Platform", runtime.platform],
      ["Database", paths.database], ["Media directory", paths.media], ["Raw directory", paths.raw],
      ["Logs directory", paths.logs], ["Settings file", paths.settings],
      ["Default admin credentials", security.default_credentials ? "YES — change them" : "No"]
    ];
    $("sysTable").innerHTML = rows.map(([k, v]) =>
      `<tr><td><strong>${esc(k)}</strong></td><td><code>${esc(v)}</code></td></tr>`).join("");
  }

  /* ---------- Wire up ---------- */
  document.querySelectorAll(".dash-tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  $("logLevel").addEventListener("change", () => fetchLogs(false));
  $("logSearch").addEventListener("input", () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => fetchLogs(false), 250);
  });
  $("logLive").addEventListener("change", resetTimer);
  $("logRefresh").addEventListener("click", () => fetchLogs(false));
  $("logClear").addEventListener("click", async () => {
    if (!confirm("Clear the in-memory log buffer? (The log file on disk is kept.)")) return;
    await api("/admin/api/logs/clear", { method: "POST" });
    fetchLogs(false);
  });
  $("settingsForm").addEventListener("submit", saveSettings);
  $("settingsDefaults").addEventListener("click", () => { fillSettings(defaults); setAlert("info", "Defaults loaded in the form — click Save to apply."); });

  resetTimer();
  fetchLogs(false);
})();
