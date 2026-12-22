(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  let state = null;
  let activeTab = window.location.hash === "#analytics" ? "analytics" : "papers";
  let selectedPaperId = null;
  let pendingDelete = null;
  let ingestRunning = false;
  let ingestCancelled = false;
  let ingestCompleted = false;
  let autoCloseTimer = null;
  let lastFocusedBeforeModal = null;

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function fmtDuration(sec) {
    const s = Math.round(sec || 0);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return `${h}h ${m}m`;
    if (m > 0) return `${m}m ${r}s`;
    return `${r}s`;
  }

  function statusPill(status) {
    if (status === "in_progress") return `<span class="pill pill-progress">In Progress</span>`;
    if (status === "submitted") return `<span class="pill pill-submitted">Submitted</span>`;
    return `<span class="pill pill-abandoned">Abandoned</span>`;
  }

  function deltaChip(delta) {
    if (delta === null || delta === undefined) return "";
    if (delta > 0) return `<span class="stat-chip delta-pos">+${delta} vs prev</span>`;
    if (delta < 0) return `<span class="stat-chip delta-neg">${delta} vs prev</span>`;
    return `<span class="stat-chip">0 vs prev</span>`;
  }

  function openModalEl(id) {
    lastFocusedBeforeModal = document.activeElement;
    const modal = $(id);
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
    const firstFocus = modal.querySelector("button:not(:disabled), input:not(:disabled), select:not(:disabled), [tabindex='0']");
    if (firstFocus) firstFocus.focus();
  }

  function closeModalEl(id) {
    const modal = $(id);
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
    if (lastFocusedBeforeModal && typeof lastFocusedBeforeModal.focus === "function") {
      lastFocusedBeforeModal.focus();
      lastFocusedBeforeModal = null;
    }
  }

  function renderKPIs(o) {
    const cards = [
      { label: "Papers in Bank", val: o.total_papers, sub: `${o.attempted_papers} attempted`, accent: "var(--m-accent)" },
      { label: "Submitted Tests", val: o.submitted_attempts, sub: o.in_progress_attempts ? `${o.in_progress_attempts} in progress` : `${o.total_attempts} total`, accent: "var(--m-success)" },
      { label: "Average Score", val: o.avg_score !== null ? `${o.avg_score}` : "—", sub: o.best_score !== null ? `Best: ${o.best_score} / 300` : "No submitted tests", accent: "var(--m-purple)" },
      { label: "Overall Accuracy", val: o.overall_accuracy_pct !== null ? `${o.overall_accuracy_pct}%` : "—", sub: "Across submitted attempts", accent: "var(--m-phys)" },
      { label: "Practice Time", val: fmtDuration(o.total_practice_seconds), sub: "Submitted sessions", accent: "var(--m-chem)" }
    ];
    $("dashKpis").innerHTML = cards.map((c) => `
      <div class="kpi-card" style="--kpi-accent:${c.accent};">
        <div class="kpi-label">${c.label}</div>
        <div class="kpi-val">${c.val}</div>
        <div class="kpi-sub">${c.sub}</div>
      </div>
    `).join("");
    $("tabPaperCount").textContent = state.papers.length;
    $("tabAttemptCount").textContent = state.attempts.length;
  }

  function renderSubjects(list) {
    const cls = { Mathematics: "math", Physics: "phys", Chemistry: "chem" };
    $("subjectStrip").innerHTML = list.map((s) => {
      const pct = s.avg_score !== null ? Math.max(0, Math.min(100, (s.avg_score / s.max_per_paper) * 100)) : 0;
      const scoreText = s.avg_score !== null ? `Avg ${s.avg_score} / ${s.max_per_paper}` : "No data yet";
      const accText = s.accuracy_pct !== null ? `Accuracy: ${s.accuracy_pct}%` : "Accuracy: —";
      return `
        <div class="subj-card">
          <div class="subj-head">
            <span class="subj-name">${s.subject}</span>
            <span class="subj-score">${scoreText}</span>
          </div>
          <div class="progress-track" role="progressbar" aria-label="${s.subject} average score" aria-valuenow="${Math.round(pct)}" aria-valuemin="0" aria-valuemax="100">
            <div class="progress-fill ${cls[s.subject] || ""}" style="width:${pct}%"></div>
          </div>
          <div class="subj-meta">
            <span>${accText}</span>
            <span>+${s.correct} / -${s.incorrect}</span>
          </div>
        </div>
      `;
    }).join("");
  }

  function groupItems(items, keyFn, labelFn) {
    const map = new Map();
    items.forEach((it) => {
      const k = keyFn(it);
      if (!map.has(k)) map.set(k, { key: k, label: labelFn(it), items: [] });
      map.get(k).items.push(it);
    });
    return Array.from(map.values());
  }

  function renderPapers() {
    const q = $("paperSearch").value.trim().toLowerCase();
    const filter = $("paperFilter").value;
    const groupBy = $("paperGroupBy").value;

    const list = state.papers.filter((p) => {
      if (q) {
        const hay = `${p.paper_name} ${p.exam_date} ${p.shift} ${p.center_type} ${p.group_label}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (filter === "attempted" && p.submitted_count === 0) return false;
      if (filter === "unattempted" && p.submitted_count > 0) return false;
      if (filter === "in_progress" && !p.in_progress_attempt_id) return false;
      return true;
    });

    const container = $("paperGroupsContainer");
    if (!list.length) {
      container.innerHTML = `<div class="card empty-state">
        No question papers match this view. Click <strong>+ Add Question Paper</strong> to ingest a JEE Main PDF.
      </div>`;
      return;
    }

    let groups;
    if (groupBy === "year_session") {
      groups = groupItems(list, (p) => p.group_key, (p) => p.group_label);
    } else if (groupBy === "exam_date") {
      groups = groupItems(list, (p) => p.exam_date, (p) => `Exam Date: ${p.exam_date}`);
    } else if (groupBy === "scope_shift") {
      groups = groupItems(list, (p) => `${p.center_type}|${p.shift}`, (p) => `${p.center_type} · ${p.shift} Shift`);
    } else if (groupBy === "attempt_status") {
      groups = groupItems(
        list,
        (p) => (p.submitted_count > 0 ? "attempted" : "unattempted"),
        (p) => (p.submitted_count > 0 ? "Attempted Papers" : "Not Yet Attempted")
      );
    } else {
      groups = [{ key: "all", label: `All Question Papers (${list.length})`, items: list }];
    }

    container.innerHTML = groups.map((g, gi) => {
      const bestScores = g.items.map((p) => p.best_score).filter((v) => v !== null);
      const groupBest = bestScores.length ? Math.max(...bestScores) : null;
      const bodyId = `paperGroupBody_${gi}`;
      const rowsHtml = g.items.map((p) => {
        const perf = p.submitted_count > 0
          ? `<strong>Best: ${p.best_score}/${p.total_marks}</strong> <span class="txt-muted">(${p.submitted_count} submitted${p.avg_score !== null ? `, avg ${p.avg_score}` : ""})</span> ${deltaChip(p.score_delta)}`
          : `<span class="txt-muted">Not attempted yet</span>`;
        const resumeBtn = p.in_progress_attempt_id
          ? `<a class="btn btn-blue btn-sm" href="/attempts/${p.in_progress_attempt_id}">Resume #${p.in_progress_attempt_id}</a>`
          : "";
        return `
          <tr>
            <td>
              <strong>${esc(p.paper_name)}</strong>
              <div class="meta-sub">${esc(p.exam_date)} &middot; ${esc(p.shift)} Shift &middot; ${esc(p.center_type)}</div>
            </td>
            <td>${p.duration_minutes} min &middot; ${p.total_marks} marks</td>
            <td>${perf}</td>
            <td>
              <div class="paper-row-actions">
                ${resumeBtn}
                <button class="btn btn-green btn-sm start-paper-btn" data-id="${p.id}" data-name="${esc(p.paper_name)}" data-duration="${p.duration_minutes}" type="button">Start Test</button>
                <button class="btn btn-danger-outline btn-sm del-paper-btn" data-id="${p.id}" data-name="${esc(p.paper_name)}" data-attempts="${p.attempt_count}" type="button">Delete</button>
              </div>
            </td>
          </tr>
        `;
      }).join("");

      return `
        <div class="group-card">
          <button class="group-head" type="button" aria-expanded="true" aria-controls="${bodyId}">
            <span class="group-title"><span class="group-chevron" aria-hidden="true">&#9660;</span> ${esc(g.label)}</span>
            <span class="group-stats">
              <span class="stat-chip">${g.items.length} paper${g.items.length === 1 ? "" : "s"}</span>
              <span class="stat-chip">${bestScores.length} attempted</span>
              ${groupBest !== null ? `<span class="stat-chip">Best: ${groupBest}</span>` : ""}
            </span>
          </button>
          <div class="group-body" id="${bodyId}">
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Paper &amp; Shift</th>
                    <th>Format</th>
                    <th>Performance</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>${rowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>
      `;
    }).join("");

    wireGroupToggles(container);
    container.querySelectorAll(".start-paper-btn").forEach((btn) => {
      btn.addEventListener("click", () => openInstructionsModal(
        Number(btn.dataset.id), btn.dataset.name, btn.dataset.duration
      ));
    });
    container.querySelectorAll(".del-paper-btn").forEach((btn) => {
      btn.addEventListener("click", () => openDeletePaperModal(
        Number(btn.dataset.id), btn.dataset.name, Number(btn.dataset.attempts)
      ));
    });
  }

  function showDashTip(e, html) {
    const tip = $("dashTooltip");
    tip.innerHTML = html;
    tip.classList.add("visible");
    const w = tip.offsetWidth || 160;
    const h = tip.offsetHeight || 56;
    const x = Math.min(Math.max(e.clientX, w / 2 + 10), window.innerWidth - w / 2 - 10);
    const above = e.clientY - h - 16 >= 8;
    tip.style.left = `${x}px`;
    tip.style.top = above ? `${e.clientY - 12}px` : `${e.clientY + h + 16}px`;
  }

  function hideDashTip() {
    $("dashTooltip").classList.remove("visible");
  }

  function renderDashScoreTrend() {
    const wrap = $("dashScoreTrend");
    const submitted = (state?.attempts || [])
      .filter((a) => a.status === "submitted" && a.raw_score !== null)
      .slice()
      .reverse();

    if (submitted.length < 2) {
      wrap.innerHTML = "";
      return;
    }

    const W = 760;
    const H = 190;
    const pad = { top: 20, right: 24, bottom: 32, left: 46 };
    const cw = W - pad.left - pad.right;
    const ch = H - pad.top - pad.bottom;

    const scores = submitted.map((a) => a.raw_score);
    const maxM = Math.max(...submitted.map((a) => a.max_score || 300), ...scores, 10);
    const minM = Math.min(0, ...scores);
    const span = Math.max(1, maxM - minM);

    const xAt = (i) => pad.left + (submitted.length === 1 ? cw / 2 : (i / (submitted.length - 1)) * cw);
    const yAt = (v) => pad.top + ch - ((v - minM) / span) * ch;

    const pts = submitted.map((a, i) => ({ x: xAt(i), y: yAt(a.raw_score), a }));
    const lineD = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const zeroY = yAt(Math.max(minM, 0));
    const areaD = `${lineD} L${pts[pts.length - 1].x.toFixed(1)},${zeroY.toFixed(1)} L${pts[0].x.toFixed(1)},${zeroY.toFixed(1)} Z`;

    const ticks = 4;
    let gridHtml = "";
    for (let t = 0; t <= ticks; t++) {
      const v = minM + (span * t) / ticks;
      const y = yAt(v);
      gridHtml += `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--m-chart-grid)" stroke-dasharray="3,3" />
        <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="var(--m-muted)">${Math.round(v)}</text>
      `;
    }

    const step = Math.max(1, Math.ceil(submitted.length / 8));
    const xLabels = pts.map((p, i) => (i % step === 0 || i === pts.length - 1)
      ? `<text x="${p.x.toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="var(--m-muted)">#${p.a.id}</text>`
      : ""
    ).join("");

    const dots = pts.map((p, i) => `
      <circle class="trend-dot" data-idx="${i}" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="5"
        fill="var(--m-surface)" stroke="var(--m-accent)" stroke-width="2.5" tabindex="0"
        role="button" aria-label="Attempt #${p.a.id}: ${p.a.raw_score} out of ${p.a.max_score}" />
    `).join("");

    const latest = submitted[submitted.length - 1];
    wrap.innerHTML = `
      <div class="trend-card">
        <div class="chart-head">
          <h2 class="chart-title">Score Progression Across Submitted Tests</h2>
          <span class="chart-sub">${submitted.length} submitted attempts &middot; Latest: <strong>${latest.raw_score} / ${latest.max_score}</strong></span>
        </div>
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Line chart showing score progression across ${submitted.length} submitted attempts">
          <defs>
            <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="var(--m-accent)" stop-opacity="0.26" />
              <stop offset="100%" stop-color="var(--m-accent)" stop-opacity="0.02" />
            </linearGradient>
          </defs>
          ${gridHtml}
          <path d="${areaD}" fill="url(#trendGrad)" />
          <path d="${lineD}" fill="none" stroke="var(--m-accent)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" />
          ${xLabels}
          ${dots}
        </svg>
      </div>
    `;

    wrap.querySelectorAll(".trend-dot").forEach((dot) => {
      const a = submitted[Number(dot.dataset.idx)];
      const tipHtml = `<strong>Attempt #${a.id}</strong><br>${esc(a.paper_name)}<br>Score: <strong>${a.raw_score} / ${a.max_score}</strong>${a.accuracy_pct !== null ? ` (${a.accuracy_pct}% acc)` : ""}`;
      dot.addEventListener("mouseenter", (e) => showDashTip(e, tipHtml));
      dot.addEventListener("mousemove", (e) => showDashTip(e, tipHtml));
      dot.addEventListener("mouseleave", hideDashTip);
      dot.addEventListener("click", () => { window.location.href = `/attempts/${a.id}/analytics`; });
      dot.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          window.location.href = `/attempts/${a.id}/analytics`;
        }
      });
    });
  }

  function renderAnalytics() {
    renderDashScoreTrend();

    const q = $("attemptSearch").value.trim().toLowerCase();
    const statusFilter = $("attemptStatusFilter").value;
    const groupBy = $("attemptGroupBy").value;

    const list = state.attempts.filter((a) => {
      if (statusFilter !== "all" && a.status !== statusFilter) return false;
      if (q) {
        const hay = `#${a.id} ${a.paper_name} ${a.exam_date} ${a.shift} ${a.status}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const container = $("analyticsGroupsContainer");
    if (!list.length) {
      container.innerHTML = `<div class="card empty-state">No attempts or analytics match this filter.</div>`;
      return;
    }

    let groups;
    if (groupBy === "paper") {
      groups = groupItems(list, (a) => String(a.paper_id), (a) => `${a.paper_name} (${a.exam_date} · ${a.shift})`);
    } else if (groupBy === "date") {
      groups = groupItems(list, (a) => a.attempt_date, (a) => `Attempted on ${a.attempt_date}`);
    } else if (groupBy === "status") {
      const labels = { in_progress: "In Progress", submitted: "Submitted", abandoned: "Abandoned" };
      groups = groupItems(list, (a) => a.status, (a) => labels[a.status] || a.status);
    } else if (groupBy === "year_session") {
      groups = groupItems(list, (a) => `${a.exam_year}-S${a.session}`, (a) => `JEE Main ${a.exam_year} · Session ${a.session}`);
    } else {
      groups = [{ key: "all", label: `All Attempts (${list.length})`, items: list }];
    }

    container.innerHTML = groups.map((g, gi) => {
      const sub = g.items.filter((a) => a.status === "submitted" && a.raw_score !== null);
      const scores = sub.map((a) => a.raw_score);
      const best = scores.length ? Math.max(...scores) : null;
      const avg = scores.length ? Math.round((scores.reduce((x, y) => x + y, 0) / scores.length) * 10) / 10 : null;
      const delta = groupBy === "paper" && sub.length >= 2 ? Math.round((sub[0].raw_score - sub[1].raw_score) * 10) / 10 : null;
      const bodyId = `attemptGroupBody_${gi}`;

      const rowsHtml = g.items.map((a) => {
        const scoreCell = a.raw_score !== null
          ? `<strong>${a.raw_score}</strong> / ${a.max_score}`
          : "—";
        const accCell = a.accuracy_pct !== null ? `${a.accuracy_pct}%` : "—";
        const breakdown = a.status === "submitted"
          ? `<span class="txt-pos">+${a.correct_count}</span> / <span class="txt-neg">-${a.incorrect_count}</span> (${a.attempted_count}/${a.total_questions})`
          : "—";
        const primaryAction = a.status === "in_progress"
          ? `<a class="btn btn-blue btn-sm" href="/attempts/${a.id}">Resume</a>`
          : a.status === "submitted"
            ? `<a class="btn btn-navy btn-sm" href="/attempts/${a.id}/analytics">View Analytics</a>`
            : `<span class="meta-sub">Closed</span>`;

        return `
          <tr>
            <td><strong>#${a.id}</strong></td>
            ${groupBy !== "paper" ? `<td>${esc(a.paper_name)}</td>` : ""}
            <td>${statusPill(a.status)}</td>
            <td class="meta-sub">${esc(a.started_at.slice(0, 19).replace("T", " "))} UTC</td>
            <td>${scoreCell}</td>
            <td>${accCell}</td>
            <td style="font-size:12px;">${breakdown}</td>
            <td>${fmtDuration(a.elapsed_seconds)}</td>
            <td>
              <div class="attempt-row-actions">
                ${primaryAction}
                <button class="btn btn-danger-outline btn-sm del-attempt-btn" data-id="${a.id}" data-paper="${esc(a.paper_name)}" type="button">Delete</button>
              </div>
            </td>
          </tr>
        `;
      }).join("");

      return `
        <div class="group-card">
          <button class="group-head" type="button" aria-expanded="true" aria-controls="${bodyId}">
            <span class="group-title"><span class="group-chevron" aria-hidden="true">&#9660;</span> ${esc(g.label)}</span>
            <span class="group-stats">
              <span class="stat-chip">${g.items.length} attempt${g.items.length === 1 ? "" : "s"}</span>
              ${best !== null ? `<span class="stat-chip">Best: ${best}</span>` : ""}
              ${avg !== null ? `<span class="stat-chip">Avg: ${avg}</span>` : ""}
              ${deltaChip(delta)}
            </span>
          </button>
          <div class="group-body" id="${bodyId}">
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>#</th>
                    ${groupBy !== "paper" ? "<th>Paper</th>" : ""}
                    <th>Status</th>
                    <th>Started</th>
                    <th>Score</th>
                    <th>Accuracy</th>
                    <th>Breakdown</th>
                    <th>Time</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>${rowsHtml}</tbody>
              </table>
            </div>
          </div>
        </div>
      `;
    }).join("");

    wireGroupToggles(container);
    container.querySelectorAll(".del-attempt-btn").forEach((btn) => {
      btn.addEventListener("click", () => openDeleteAttemptModal(Number(btn.dataset.id), btn.dataset.paper));
    });
  }

  function wireGroupToggles(container) {
    container.querySelectorAll(".group-head").forEach((head) => {
      head.addEventListener("click", () => {
        const collapsed = head.parentElement.classList.toggle("collapsed");
        head.setAttribute("aria-expanded", String(!collapsed));
      });
    });
  }

  function getSelectedPaperFiles() {
    const isFolder = $("paperModeFolder").checked;
    const raw = Array.from((isFolder ? $("paperFolderInput") : $("paperPdfInput")).files || []);
    const pdfs = raw
      .filter((f) => !f.name.startsWith(".") && f.name.toLowerCase().endsWith(".pdf"))
      .sort((a, b) => (a.webkitRelativePath || a.name).localeCompare(b.webkitRelativePath || b.name));
    const ignored = raw.length - pdfs.length;
    return { pdfs, ignored, isFolder };
  }

  function resetPostIngestButtons() {
    ingestCompleted = false;
    $("ingestSubmit").style.display = "";
    $("ingestReset").style.display = "none";
    $("ingestCancel").textContent = "Cancel";
    $("ingestCancel").className = "btn btn-outline";
  }

  function markIngestFinished() {
    ingestCompleted = true;
    $("ingestSubmit").style.display = "none";
    $("ingestReset").style.display = "";
    $("ingestCancel").textContent = "Done";
    $("ingestCancel").className = "btn btn-green";
  }

  function updatePaperSelectionSummary() {
    if (ingestCompleted) {
      resetPostIngestButtons();
      $("ingestProgressWrap").style.display = "none";
      setAlert("ingestAlert", null, "");
    }
    const { pdfs, ignored, isFolder } = getSelectedPaperFiles();
    const summaryEl = $("paperSelectionSummary");
    if (!pdfs.length && !ignored) {
      summaryEl.style.display = "none";
      summaryEl.textContent = "";
    } else if (!pdfs.length) {
      summaryEl.style.display = "block";
      summaryEl.textContent = `No .pdf files found in selection (${ignored} non-PDF file${ignored === 1 ? "" : "s"} ignored).`;
    } else if (pdfs.length === 1 && !isFolder && !ignored) {
      summaryEl.style.display = "none";
      summaryEl.textContent = "";
    } else {
      const folderPart = isFolder ? " in selected folder" : "";
      const ignoredPart = ignored ? ` (${ignored} non-PDF file${ignored === 1 ? "" : "s"} ignored)` : "";
      summaryEl.style.display = "block";
      summaryEl.textContent = `${pdfs.length} PDF file${pdfs.length === 1 ? "" : "s"} ready${folderPart}${ignoredPart}.`;
    }
    if (!ingestRunning && !ingestCompleted) {
      $("ingestSubmit").textContent = pdfs.length > 1
        ? `Parse & Ingest ${pdfs.length} Papers`
        : "Parse & Ingest Paper";
    }
  }

  function togglePaperMode() {
    const isFolder = $("paperModeFolder").checked;
    $("paperFilesWrap").style.display = isFolder ? "none" : "block";
    $("paperFolderWrap").style.display = isFolder ? "block" : "none";
    $("paperPdfInput").required = !isFolder;
    $("paperFolderInput").required = isFolder;
    updatePaperSelectionSummary();
  }

  function setIngestControlsDisabled(disabled) {
    [
      "paperModeFiles", "paperModeFolder", "paperPdfInput", "paperFolderInput", "ingestSubmit"
    ].forEach((id) => {
      const el = $(id);
      if (el) el.disabled = disabled;
    });
  }

  function appendBatchRow(kind, filename, detail) {
    const li = document.createElement("li");
    li.className = `batch-${kind}`;
    const icon = kind === "ok" ? "✓" : kind === "skip" ? "⊘" : "✕";
    li.innerHTML = `<span class="batch-file">${icon} ${esc(filename)}</span><span class="batch-detail">${esc(detail)}</span>`;
    const list = $("ingestBatchResults");
    list.appendChild(li);
    list.scrollTop = list.scrollHeight;
  }

  function setAlert(id, type, msg) {
    const el = $(id);
    if (!msg) { el.className = "alert-box"; el.textContent = ""; return; }
    el.className = `alert-box show alert-${type}`;
    el.setAttribute("role", type === "error" ? "alert" : "status");
    el.textContent = msg;
  }

  function resetIngestForm() {
    if (autoCloseTimer) { clearTimeout(autoCloseTimer); autoCloseTimer = null; }
    ingestRunning = false;
    ingestCancelled = false;
    $("ingestForm").reset();
    $("paperModeFiles").checked = true;
    resetPostIngestButtons();
    togglePaperMode();
    setIngestControlsDisabled(false);
    setAlert("ingestAlert", null, "");
    $("ingestProgressWrap").style.display = "none";
    $("ingestBatchResults").innerHTML = "";
    $("ingestProgressBar").style.width = "0%";
    $("ingestProgressCount").textContent = "";
    $("ingestSubmit").textContent = "Parse & Ingest Paper";
  }

  function openIngestModal() {
    resetIngestForm();
    openModalEl("ingestModal");
  }

  function openInstructionsModal(paperId, paperName, duration) {
    selectedPaperId = paperId;
    $("instPaperName").textContent = paperName;
    $("instDuration").textContent = duration;
    $("instAgree").checked = false;
    $("instProceed").disabled = true;
    $("instProceed").textContent = "Proceed to Test";
    openModalEl("instModal");
  }

  function openDeletePaperModal(paperId, paperName, attemptCount) {
    pendingDelete = { kind: "paper", id: paperId, cascade: attemptCount > 0 };
    $("deleteModalTitle").textContent = "Delete Question Paper";
    $("deleteModalBody").innerHTML = attemptCount > 0
      ? `Delete <strong>${esc(paperName)}</strong>? This will permanently delete all questions, extracted images, <strong>and ${attemptCount} associated attempt(s) / analytics</strong>.`
      : `Delete <strong>${esc(paperName)}</strong> and its extracted question images? This cannot be undone.`;
    setAlert("deleteAlert", null, "");
    $("deleteConfirm").disabled = false;
    $("deleteConfirm").textContent = attemptCount > 0 ? `Delete Paper & ${attemptCount} Attempt(s)` : "Delete Paper";
    openModalEl("deleteModal");
  }

  function openDeleteAttemptModal(attemptId, paperName) {
    pendingDelete = { kind: "attempt", id: attemptId };
    $("deleteModalTitle").textContent = "Delete Attempt & Analytics";
    $("deleteModalBody").innerHTML = `Permanently delete <strong>Attempt #${attemptId}</strong> (${esc(paperName)}) and all its recorded telemetry and analytics?`;
    setAlert("deleteAlert", null, "");
    $("deleteConfirm").disabled = false;
    $("deleteConfirm").textContent = "Delete Analytics";
    openModalEl("deleteModal");
  }

  function switchTab(tab, focusTab = false) {
    activeTab = tab;
    window.location.hash = tab;
    document.querySelectorAll(".dash-tab").forEach((b) => {
      const isSelected = b.dataset.tab === tab;
      b.classList.toggle("active", isSelected);
      b.setAttribute("aria-selected", String(isSelected));
      b.setAttribute("tabindex", isSelected ? "0" : "-1");
      if (isSelected && focusTab) b.focus();
    });
    $("panelPapers").hidden = tab !== "papers";
    $("panelAnalytics").hidden = tab !== "analytics";
  }

  async function loadDashboard() {
    const res = await fetch("/api/dashboard");
    if (!res.ok) return;
    state = await res.json();
    renderKPIs(state.overall);
    renderSubjects(state.subject_summary);
    renderPapers();
    renderAnalytics();
  }

  function bindEvents() {
    const tabs = Array.from(document.querySelectorAll(".dash-tab"));
    tabs.forEach((b, idx) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
      b.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          e.preventDefault();
          const next = tabs[(idx + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
          switchTab(next.dataset.tab, true);
        } else if (e.key === "Home") {
          e.preventDefault();
          switchTab(tabs[0].dataset.tab, true);
        } else if (e.key === "End") {
          e.preventDefault();
          switchTab(tabs[tabs.length - 1].dataset.tab, true);
        }
      });
    });

    ["paperSearch", "paperGroupBy", "paperFilter"].forEach((id) => {
      $(id).addEventListener("input", renderPapers);
      $(id).addEventListener("change", renderPapers);
    });
    ["attemptSearch", "attemptGroupBy", "attemptStatusFilter"].forEach((id) => {
      $(id).addEventListener("input", renderAnalytics);
      $(id).addEventListener("change", renderAnalytics);
    });

    // Ingest modal (single trigger in top-right)
    $("btnOpenIngest").addEventListener("click", openIngestModal);
    const closeIngest = () => {
      if (autoCloseTimer) { clearTimeout(autoCloseTimer); autoCloseTimer = null; }
      if (ingestRunning) {
        ingestCancelled = true;
        $("ingestProgressText").textContent = "Stopping after current paper...";
        return;
      }
      closeModalEl("ingestModal");
    };
    $("ingestClose").addEventListener("click", closeIngest);
    $("ingestCancel").addEventListener("click", closeIngest);
    $("ingestReset").addEventListener("click", () => {
      resetIngestForm();
      $("paperPdfInput").focus();
    });
    $("paperModeFiles").addEventListener("change", togglePaperMode);
    $("paperModeFolder").addEventListener("change", togglePaperMode);
    $("paperPdfInput").addEventListener("change", updatePaperSelectionSummary);
    $("paperFolderInput").addEventListener("change", updatePaperSelectionSummary);

    $("ingestForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (ingestRunning || ingestCompleted) return;
      const { pdfs } = getSelectedPaperFiles();
      if (!pdfs.length) {
        setAlert("ingestAlert", "error", "Please select at least one Question Paper PDF.");
        return;
      }

      const isBatch = pdfs.length > 1;
      ingestRunning = true;
      ingestCancelled = false;
      setIngestControlsDisabled(true);
      $("ingestCancel").textContent = isBatch ? "Stop" : "Cancel";

      if (isBatch) {
        setAlert("ingestAlert", null, "");
        $("ingestProgressWrap").style.display = "block";
        $("ingestBatchResults").innerHTML = "";
        $("ingestProgressBar").style.width = "0%";
        $("ingestProgressWrap").scrollIntoView({ behavior: "smooth", block: "nearest" });
      } else {
        $("ingestSubmit").textContent = "Parsing & Ingesting...";
        $("ingestProgressWrap").style.display = "none";
        setAlert("ingestAlert", "info", "Parsing question paper, rendering images, and extracting answer key...");
      }

      let loaded = 0;
      let skipped = 0;
      let failed = 0;
      let processed = 0;
      let singleSuccessMsg = "";

      for (let i = 0; i < pdfs.length; i++) {
        if (ingestCancelled) break;
        const paperFile = pdfs[i];
        const displayName = paperFile.webkitRelativePath || paperFile.name;
        const currentNum = i + 1;

        if (isBatch) {
          $("ingestSubmit").textContent = `Ingesting ${currentNum} / ${pdfs.length}...`;
          $("ingestProgressText").textContent = `Processing ${paperFile.name}...`;
          $("ingestProgressCount").textContent = `${currentNum} / ${pdfs.length}`;
        }

        const fd = new FormData();
        fd.append("paper_pdf", paperFile);

        try {
          const res = await fetch("/api/papers/ingest", { method: "POST", body: fd });
          const data = await res.json().catch(() => ({}));
          if (res.ok) {
            loaded++;
            const diagCount = (data.paper_diagnostics?.length || 0) + (data.link_diagnostics?.length || 0);
            const detail = `${data.paper.paper_name} (${data.question_count} Qs${diagCount ? `, ${diagCount} flags` : ""})`;
            if (isBatch) {
              appendBatchRow("ok", displayName, detail);
            } else {
              singleSuccessMsg =
                `Loaded "${data.paper.paper_name}" (${data.question_count} questions, ${data.option_count} options` +
                (diagCount ? `, ${diagCount} review flags` : "") + ").";
            }
          } else if (res.status === 409) {
            skipped++;
            if (isBatch) {
              appendBatchRow("skip", displayName, "Already ingested");
            } else {
              setAlert("ingestAlert", "error", data.message || "Paper already exists.");
            }
          } else {
            failed++;
            const msg = data.message || "Ingestion failed.";
            if (isBatch) {
              appendBatchRow("err", displayName, msg);
            } else {
              setAlert("ingestAlert", "error", msg);
            }
          }
        } catch (_) {
          failed++;
          if (isBatch) {
            appendBatchRow("err", displayName, "Network error");
          } else {
            setAlert("ingestAlert", "error", "Network error while uploading PDF.");
          }
        }

        processed = currentNum;
        if (isBatch) {
          $("ingestProgressBar").style.width = `${Math.round((processed / pdfs.length) * 100)}%`;
          $("ingestProgressCount").textContent = `${processed} / ${pdfs.length}`;
        }
      }

      ingestRunning = false;
      setIngestControlsDisabled(false);

      if (loaded > 0) {
        await loadDashboard();
      }

      if (!isBatch) {
        if (loaded === 1) {
          markIngestFinished();
          setAlert("ingestAlert", "success", singleSuccessMsg);
          autoCloseTimer = setTimeout(() => {
            autoCloseTimer = null;
            if ($("ingestModal").classList.contains("open")) closeModalEl("ingestModal");
          }, 1200);
        } else {
          $("ingestCancel").textContent = "Cancel";
          $("ingestSubmit").textContent = "Parse & Ingest Paper";
        }
        return;
      }

      markIngestFinished();
      const doneLabel = ingestCancelled ? "Stopped" : "Completed";
      $("ingestProgressText").textContent = `${doneLabel}: ${loaded} loaded, ${skipped} skipped, ${failed} failed`;
      $("ingestProgressCount").textContent = `${processed} / ${pdfs.length}`;
      const alertType = failed === 0 && loaded > 0 ? "success" : loaded === 0 && failed > 0 ? "error" : "info";
      const parts = [`${loaded} loaded`];
      if (skipped) parts.push(`${skipped} skipped`);
      if (failed) parts.push(`${failed} failed`);
      if (ingestCancelled) parts.push("stopped early");
      setAlert("ingestAlert", alertType, `Batch finished: ${parts.join(", ")}.`);
    });

    // Delete modal
    const closeDel = () => closeModalEl("deleteModal");
    $("deleteClose").addEventListener("click", closeDel);
    $("deleteCancel").addEventListener("click", closeDel);
    $("deleteConfirm").addEventListener("click", async () => {
      if (!pendingDelete) return;
      $("deleteConfirm").disabled = true;
      const url = pendingDelete.kind === "paper"
        ? `/api/papers/${pendingDelete.id}${pendingDelete.cascade ? "?cascade=true" : ""}`
        : `/api/attempts/${pendingDelete.id}`;
      const res = await fetch(url, { method: "DELETE" });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setAlert("deleteAlert", "error", err.message || "Delete failed.");
        $("deleteConfirm").disabled = false;
        return;
      }
      closeDel();
      await loadDashboard();
    });

    // NTA Instructions modal
    const closeInst = () => closeModalEl("instModal");
    $("instClose").addEventListener("click", closeInst);
    $("instCancel").addEventListener("click", closeInst);
    $("instAgree").addEventListener("change", () => { $("instProceed").disabled = !$("instAgree").checked; });
    $("instProceed").addEventListener("click", async () => {
      $("instProceed").disabled = true;
      $("instProceed").textContent = "Starting...";
      const res = await fetch("/api/attempts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paper_id: selectedPaperId })
      });
      if (!res.ok) {
        alert("Failed to start attempt.");
        $("instProceed").disabled = false;
        $("instProceed").textContent = "Proceed to Test";
        return;
      }
      const data = await res.json();
      window.location.href = `/attempts/${data.attempt_id}`;
    });

    // Close modals on Escape key & hide tooltip on scroll
    window.addEventListener("scroll", hideDashTip, { passive: true });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      if ($("ingestModal").classList.contains("open")) closeIngest();
      else if ($("deleteModal").classList.contains("open")) closeDel();
      else if ($("instModal").classList.contains("open")) closeInst();
    });
  }

  bindEvents();
  switchTab(activeTab);
  loadDashboard();
})();
