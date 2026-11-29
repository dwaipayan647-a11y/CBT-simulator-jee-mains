(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  let state = null;
  let activeTab = window.location.hash === "#analytics" ? "analytics" : "papers";
  let selectedPaperId = null;
  let pendingDelete = null;
  let ingestRunning = false;
  let ingestCancelled = false;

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

  function renderKPIs(o) {
    const cards = [
      { label: "Papers in Bank", val: o.total_papers, sub: `${o.attempted_papers} attempted` },
      { label: "Submitted Tests", val: o.submitted_attempts, sub: o.in_progress_attempts ? `${o.in_progress_attempts} in progress` : `${o.total_attempts} total` },
      { label: "Average Score", val: o.avg_score !== null ? `${o.avg_score}` : "—", sub: o.best_score !== null ? `Best: ${o.best_score} / 300` : "No submitted tests" },
      { label: "Overall Accuracy", val: o.overall_accuracy_pct !== null ? `${o.overall_accuracy_pct}%` : "—", sub: "Across submitted attempts" },
      { label: "Practice Time", val: fmtDuration(o.total_practice_seconds), sub: "Submitted sessions" }
    ];
    $("dashKpis").innerHTML = cards.map((c) => `
      <div class="kpi-card">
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
          <div class="progress-track">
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

    let list = state.papers.filter((p) => {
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

    container.innerHTML = groups.map((g) => {
      const bestScores = g.items.map((p) => p.best_score).filter((v) => v !== null);
      const groupBest = bestScores.length ? Math.max(...bestScores) : null;
      const rowsHtml = g.items.map((p) => {
        const perf = p.submitted_count > 0
          ? `<strong>Best: ${p.best_score}/${p.total_marks}</strong> <span style="color:var(--muted);">(${p.submitted_count} submitted${p.avg_score !== null ? `, avg ${p.avg_score}` : ""})</span> ${deltaChip(p.score_delta)}`
          : `<span style="color:var(--muted);">Not attempted yet</span>`;
        const resumeBtn = p.in_progress_attempt_id
          ? `<a class="btn btn-blue btn-sm" href="/attempts/${p.in_progress_attempt_id}">Resume #${p.in_progress_attempt_id}</a>`
          : "";
        return `
          <tr>
            <td>
              <strong>${esc(p.paper_name)}</strong>
              <div style="font-size:12px;color:var(--muted);">${esc(p.exam_date)} &middot; ${esc(p.shift)} Shift &middot; ${esc(p.center_type)}</div>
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
          <div class="group-head">
            <div class="group-title"><span class="group-chevron">&#9660;</span> ${esc(g.label)}</div>
            <div class="group-stats">
              <span class="stat-chip">${g.items.length} paper${g.items.length === 1 ? "" : "s"}</span>
              <span class="stat-chip">${bestScores.length} attempted</span>
              ${groupBest !== null ? `<span class="stat-chip">Best: ${groupBest}</span>` : ""}
            </div>
          </div>
          <div class="group-body">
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

  function renderAnalytics() {
    const q = $("attemptSearch").value.trim().toLowerCase();
    const statusFilter = $("attemptStatusFilter").value;
    const groupBy = $("attemptGroupBy").value;

    let list = state.attempts.filter((a) => {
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

    container.innerHTML = groups.map((g) => {
      const sub = g.items.filter((a) => a.status === "submitted" && a.raw_score !== null);
      const scores = sub.map((a) => a.raw_score);
      const best = scores.length ? Math.max(...scores) : null;
      const avg = scores.length ? Math.round((scores.reduce((x, y) => x + y, 0) / scores.length) * 10) / 10 : null;
      const delta = groupBy === "paper" && sub.length >= 2 ? Math.round((sub[0].raw_score - sub[1].raw_score) * 10) / 10 : null;

      const rowsHtml = g.items.map((a) => {
        const scoreCell = a.raw_score !== null
          ? `<strong>${a.raw_score}</strong> / ${a.max_score}`
          : "—";
        const accCell = a.accuracy_pct !== null ? `${a.accuracy_pct}%` : "—";
        const breakdown = a.status === "submitted"
          ? `<span style="color:#155724;">+${a.correct_count}</span> / <span style="color:#b91c1c;">-${a.incorrect_count}</span> (${a.attempted_count}/${a.total_questions})`
          : "—";
        const primaryAction = a.status === "in_progress"
          ? `<a class="btn btn-blue btn-sm" href="/attempts/${a.id}">Resume</a>`
          : a.status === "submitted"
            ? `<a class="btn btn-navy btn-sm" href="/attempts/${a.id}/analytics">View Analytics</a>`
            : `<span style="font-size:12px;color:var(--muted);">Closed</span>`;

        return `
          <tr>
            <td><strong>#${a.id}</strong></td>
            ${groupBy !== "paper" ? `<td>${esc(a.paper_name)}</td>` : ""}
            <td>${statusPill(a.status)}</td>
            <td style="font-size:12px;color:var(--muted);">${esc(a.started_at.slice(0, 19).replace("T", " "))} UTC</td>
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
          <div class="group-head">
            <div class="group-title"><span class="group-chevron">&#9660;</span> ${esc(g.label)}</div>
            <div class="group-stats">
              <span class="stat-chip">${g.items.length} attempt${g.items.length === 1 ? "" : "s"}</span>
              ${best !== null ? `<span class="stat-chip">Best: ${best}</span>` : ""}
              ${avg !== null ? `<span class="stat-chip">Avg: ${avg}</span>` : ""}
              ${deltaChip(delta)}
            </div>
          </div>
          <div class="group-body">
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
      `;
    }).join("");

    wireGroupToggles(container);
    container.querySelectorAll(".del-attempt-btn").forEach((btn) => {
      btn.addEventListener("click", () => openDeleteAttemptModal(Number(btn.dataset.id), btn.dataset.paper));
    });
  }

  function wireGroupToggles(container) {
    container.querySelectorAll(".group-head").forEach((head) => {
      head.addEventListener("click", () => head.parentElement.classList.toggle("collapsed"));
    });
  }

  function populateStoredKeys() {
    const sel = $("existingKeySelect");
    const keys = state.available_keys || [];
    sel.innerHTML = "";
    if (!keys.length) {
      $("keyModeUpload").checked = true;
      $("keyModeExisting").disabled = true;
      toggleKeyMode();
      return;
    }
    $("keyModeExisting").disabled = false;
    keys.forEach((k) => {
      const opt = document.createElement("option");
      opt.value = k.filename;
      opt.textContent = `${k.filename} (${k.shift_count} shifts · ${k.date_range})`;
      sel.appendChild(opt);
    });
    toggleKeyMode();
  }

  function toggleKeyMode() {
    const upload = $("keyModeUpload").checked;
    $("existingKeyWrap").style.display = upload ? "none" : "block";
    $("uploadKeyWrap").style.display = upload ? "block" : "none";
    $("keyPdfInput").required = upload;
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

  function updatePaperSelectionSummary() {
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
    if (!ingestRunning) {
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
      "paperModeFiles", "paperModeFolder", "paperPdfInput", "paperFolderInput",
      "keyModeExisting", "keyModeUpload", "existingKeySelect", "keyPdfInput", "ingestSubmit"
    ].forEach((id) => {
      const el = $(id);
      if (el) el.disabled = disabled;
    });
    if (!disabled && !(state?.available_keys?.length)) {
      $("keyModeExisting").disabled = true;
    }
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
    el.textContent = msg;
  }

  function openIngestModal() {
    ingestRunning = false;
    ingestCancelled = false;
    $("ingestForm").reset();
    $("paperModeFiles").checked = true;
    togglePaperMode();
    populateStoredKeys();
    setIngestControlsDisabled(false);
    setAlert("ingestAlert", null, "");
    $("ingestProgressWrap").style.display = "none";
    $("ingestBatchResults").innerHTML = "";
    $("ingestProgressBar").style.width = "0%";
    $("ingestCancel").textContent = "Cancel";
    $("ingestSubmit").textContent = "Parse & Ingest Paper";
    $("ingestModal").classList.add("open");
  }

  function openInstructionsModal(paperId, paperName, duration) {
    selectedPaperId = paperId;
    $("instPaperName").textContent = paperName;
    $("instDuration").textContent = duration;
    $("instAgree").checked = false;
    $("instProceed").disabled = true;
    $("instProceed").textContent = "Proceed to Test";
    $("instModal").classList.add("open");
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
    $("deleteModal").classList.add("open");
  }

  function openDeleteAttemptModal(attemptId, paperName) {
    pendingDelete = { kind: "attempt", id: attemptId };
    $("deleteModalTitle").textContent = "Delete Attempt & Analytics";
    $("deleteModalBody").innerHTML = `Permanently delete <strong>Attempt #${attemptId}</strong> (${esc(paperName)}) and all its recorded telemetry and analytics?`;
    setAlert("deleteAlert", null, "");
    $("deleteConfirm").disabled = false;
    $("deleteConfirm").textContent = "Delete Analytics";
    $("deleteModal").classList.add("open");
  }

  function switchTab(tab) {
    activeTab = tab;
    window.location.hash = tab;
    document.querySelectorAll(".dash-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    $("panelPapers").style.display = tab === "papers" ? "block" : "none";
    $("panelAnalytics").style.display = tab === "analytics" ? "block" : "none";
  }

  async function loadDashboard() {
    const res = await fetch("/api/dashboard");
    if (!res.ok) return;
    state = await res.json();
    renderKPIs(state.overall);
    renderSubjects(state.subject_summary);
    renderPapers();
    renderAnalytics();
    populateStoredKeys();
  }

  function bindEvents() {
    document.querySelectorAll(".dash-tab").forEach((b) => {
      b.addEventListener("click", () => switchTab(b.dataset.tab));
    });

    ["paperSearch", "paperGroupBy", "paperFilter"].forEach((id) => {
      $(id).addEventListener("input", renderPapers);
      $(id).addEventListener("change", renderPapers);
    });
    ["attemptSearch", "attemptGroupBy", "attemptStatusFilter"].forEach((id) => {
      $(id).addEventListener("input", renderAnalytics);
      $(id).addEventListener("change", renderAnalytics);
    });

    // Ingest modal
    $("btnOpenIngest").addEventListener("click", openIngestModal);
    $("btnAddPaperInline").addEventListener("click", openIngestModal);
    const closeIngest = () => {
      if (ingestRunning) {
        ingestCancelled = true;
        $("ingestProgressText").textContent = "Stopping after current paper...";
        return;
      }
      $("ingestModal").classList.remove("open");
    };
    $("ingestClose").addEventListener("click", closeIngest);
    $("ingestCancel").addEventListener("click", closeIngest);
    $("paperModeFiles").addEventListener("change", togglePaperMode);
    $("paperModeFolder").addEventListener("change", togglePaperMode);
    $("paperPdfInput").addEventListener("change", updatePaperSelectionSummary);
    $("paperFolderInput").addEventListener("change", updatePaperSelectionSummary);
    $("keyModeExisting").addEventListener("change", toggleKeyMode);
    $("keyModeUpload").addEventListener("change", toggleKeyMode);

    $("ingestForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const { pdfs } = getSelectedPaperFiles();
      if (!pdfs.length) {
        setAlert("ingestAlert", "error", "Please select at least one Question Paper PDF.");
        return;
      }

      const uploadKey = $("keyModeUpload").checked;
      const keyFile = uploadKey ? $("keyPdfInput").files[0] : null;
      let resolvedExistingKey = uploadKey ? null : $("existingKeySelect").value;
      if (uploadKey && !keyFile) {
        setAlert("ingestAlert", "error", "Please select an Answer Key PDF.");
        return;
      }
      if (!uploadKey && !resolvedExistingKey) {
        setAlert("ingestAlert", "error", "Please select a stored Answer Key or upload a new one.");
        return;
      }

      const isBatch = pdfs.length > 1;
      ingestRunning = true;
      ingestCancelled = false;
      setIngestControlsDisabled(true);
      $("ingestSubmit").textContent = isBatch ? `Ingesting 0 / ${pdfs.length}...` : "Parsing & Linking...";
      $("ingestCancel").textContent = isBatch ? "Stop" : "Cancel";

      if (isBatch) {
        setAlert("ingestAlert", null, "");
        $("ingestProgressWrap").style.display = "block";
        $("ingestBatchResults").innerHTML = "";
        $("ingestProgressBar").style.width = "0%";
        $("ingestProgressCount").textContent = `0 / ${pdfs.length}`;
        $("ingestProgressWrap").scrollIntoView({ behavior: "smooth", block: "nearest" });
      } else {
        $("ingestProgressWrap").style.display = "none";
        setAlert("ingestAlert", "info", "Extracting question images and linking against NTA answer key...");
      }

      let loaded = 0;
      let skipped = 0;
      let failed = 0;
      let abortedByBadKey = false;
      let singleSuccessMsg = "";

      for (let i = 0; i < pdfs.length; i++) {
        if (ingestCancelled) break;
        const paperFile = pdfs[i];
        const displayName = paperFile.webkitRelativePath || paperFile.name;

        if (isBatch) {
          $("ingestSubmit").textContent = `Ingesting ${i + 1} / ${pdfs.length}...`;
          $("ingestProgressText").textContent = `Processing ${paperFile.name}...`;
          $("ingestProgressCount").textContent = `${i} / ${pdfs.length}`;
        }

        // Skip if the selected answer key PDF itself is inside the chosen folder
        if (isBatch && (
          (keyFile && paperFile.name === keyFile.name && paperFile.size === keyFile.size) ||
          (!uploadKey && resolvedExistingKey && paperFile.name === resolvedExistingKey)
        )) {
          skipped++;
          appendBatchRow("skip", displayName, "Skipped (selected answer key)");
          $("ingestProgressBar").style.width = `${Math.round(((i + 1) / pdfs.length) * 100)}%`;
          $("ingestProgressCount").textContent = `${i + 1} / ${pdfs.length}`;
          continue;
        }

        const fd = new FormData();
        fd.append("paper_pdf", paperFile);
        if (resolvedExistingKey) {
          fd.append("existing_key", resolvedExistingKey);
        } else {
          fd.append("key_pdf", keyFile);
        }

        try {
          const res = await fetch("/api/papers/ingest", { method: "POST", body: fd });
          const data = await res.json().catch(() => ({}));
          if (res.ok) {
            loaded++;
            if (data.key_filename) resolvedExistingKey = data.key_filename;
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
          } else if (data.error === "invalid_answer_key") {
            failed++;
            abortedByBadKey = true;
            const msg = data.message || "Invalid Answer Key PDF.";
            if (isBatch) appendBatchRow("err", displayName, msg);
            setAlert("ingestAlert", "error", `Answer Key error: ${msg}`);
            break;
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

        if (isBatch) {
          $("ingestProgressBar").style.width = `${Math.round(((i + 1) / pdfs.length) * 100)}%`;
          $("ingestProgressCount").textContent = `${i + 1} / ${pdfs.length}`;
        }
      }

      ingestRunning = false;
      setIngestControlsDisabled(false);
      $("ingestCancel").textContent = "Close";
      updatePaperSelectionSummary();

      if (loaded > 0) {
        await loadDashboard();
      }

      if (!isBatch) {
        if (loaded === 1) {
          setAlert("ingestAlert", "success", singleSuccessMsg);
          setTimeout(() => $("ingestModal").classList.remove("open"), 1100);
        } else {
          $("ingestCancel").textContent = "Cancel";
        }
        return;
      }

      const doneLabel = ingestCancelled ? "Stopped" : abortedByBadKey ? "Aborted" : "Completed";
      $("ingestProgressText").textContent = `${doneLabel}: ${loaded} loaded, ${skipped} skipped, ${failed} failed`;
      if (!abortedByBadKey) {
        const alertType = failed === 0 && loaded > 0 ? "success" : loaded === 0 && failed > 0 ? "error" : "info";
        const parts = [`${loaded} loaded`];
        if (skipped) parts.push(`${skipped} skipped`);
        if (failed) parts.push(`${failed} failed`);
        if (ingestCancelled) parts.push("stopped early");
        setAlert("ingestAlert", alertType, `Batch finished: ${parts.join(", ")}.`);
      }
    });

    // Delete modal
    const closeDel = () => $("deleteModal").classList.remove("open");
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
    const closeInst = () => $("instModal").classList.remove("open");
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
  }

  bindEvents();
  switchTab(activeTab);
  loadDashboard();
})();
