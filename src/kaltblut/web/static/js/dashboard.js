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

  const selectedIds = { papers: new Set(), analytics: new Set() };
  const lastClickedId = { papers: null, analytics: null };
  const visibleIds = { papers: [], analytics: [] };
  let suppressNextClick = false;
  let contextMenuOpen = false;

  const GROUP_STATE_KEY = "kaltblut_group_state";
  let groupExpandState = loadGroupState();

  function loadGroupState() {
    try {
      const raw = localStorage.getItem(GROUP_STATE_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch (_) {
      return {};
    }
  }

  function saveGroupState() {
    try {
      localStorage.setItem(GROUP_STATE_KEY, JSON.stringify(groupExpandState));
    } catch (_) {}
  }

  function groupStorageKey(kind, groupBy, groupKey) {
    return `${kind}:${groupBy}:${groupKey}`;
  }

  function isGroupExpanded(kind, groupBy, groupKey, isSearching) {
    if (isSearching) return true;
    const key = groupStorageKey(kind, groupBy, groupKey);
    if (Object.prototype.hasOwnProperty.call(groupExpandState, key)) {
      return Boolean(groupExpandState[key]);
    }
    return groupBy === "none";
  }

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

  function getContainerForKind(kind) {
    return kind === "papers" ? $("paperGroupsContainer") : $("analyticsGroupsContainer");
  }

  function pruneSelections() {
    if (!state) return;
    const validPapers = new Set(state.papers.map((p) => p.id));
    const validAttempts = new Set(state.attempts.map((a) => a.id));
    for (const id of Array.from(selectedIds.papers)) {
      if (!validPapers.has(id)) selectedIds.papers.delete(id);
    }
    for (const id of Array.from(selectedIds.analytics)) {
      if (!validAttempts.has(id)) selectedIds.analytics.delete(id);
    }
  }

  function updateBatchBar() {
    const bar = $("batchActionBar");
    const sel = selectedIds[activeTab];
    if (!sel || sel.size === 0) {
      bar.hidden = true;
      return;
    }
    const noun = activeTab === "papers"
      ? (sel.size === 1 ? "paper" : "papers")
      : (sel.size === 1 ? "attempt" : "attempts");
    $("batchCountText").textContent = `${sel.size} ${noun} selected`;
    bar.hidden = false;
  }

  function syncSelectionUI(kind) {
    const container = getContainerForKind(kind);
    const sel = selectedIds[kind];
    if (container) {
      container.querySelectorAll("tr.selectable-row").forEach((tr) => {
        const id = Number(tr.dataset.itemId);
        const isSel = sel.has(id);
        tr.classList.toggle("selected", isSel);
        const cb = tr.querySelector(".row-select-cb");
        if (cb) cb.checked = isSel;
      });
      container.querySelectorAll(".group-head").forEach((head) => {
        const cb = head.querySelector(".group-select-cb");
        if (!cb) return;
        const ids = (head.dataset.groupIds || "").split(",").filter(Boolean).map(Number);
        const selectedCount = ids.filter((id) => sel.has(id)).length;
        cb.checked = ids.length > 0 && selectedCount === ids.length;
        cb.indeterminate = selectedCount > 0 && selectedCount < ids.length;
      });
    }
    if (kind === activeTab) updateBatchBar();
  }

  function getExpandedRowIds(kind) {
    const container = getContainerForKind(kind);
    if (!container) return [];
    return Array.from(
      container.querySelectorAll(".group-card:not(.collapsed) tr.selectable-row")
    ).map((tr) => Number(tr.dataset.itemId));
  }

  function selectRange(kind, fromId, toId, additive = true) {
    const expanded = getExpandedRowIds(kind);
    let ordered = expanded;
    let i1 = ordered.indexOf(fromId);
    let i2 = ordered.indexOf(toId);
    if (i1 === -1 || i2 === -1) {
      ordered = visibleIds[kind];
      i1 = ordered.indexOf(fromId);
      i2 = ordered.indexOf(toId);
    }
    if (i1 === -1 || i2 === -1) {
      selectedIds[kind].add(toId);
      return;
    }
    const start = Math.min(i1, i2);
    const end = Math.max(i1, i2);
    if (!additive) selectedIds[kind].clear();
    for (let i = start; i <= end; i++) {
      selectedIds[kind].add(ordered[i]);
    }
  }

  function selectAllVisible(kind) {
    const expanded = getExpandedRowIds(kind);
    const targetIds = expanded.length > 0 ? expanded : visibleIds[kind];
    targetIds.forEach((id) => selectedIds[kind].add(id));
    syncSelectionUI(kind);
  }

  function clearSelection(kind) {
    selectedIds[kind].clear();
    lastClickedId[kind] = null;
    syncSelectionUI(kind);
  }

  function updateSearchBadge(badgeId, query, matchedCount, totalCount) {
    const el = $(badgeId);
    if (!el) return;
    if (!query) {
      el.hidden = true;
      el.textContent = "";
      return;
    }
    el.hidden = false;
    el.textContent = `${matchedCount} / ${totalCount}`;
  }

  function renderPapers() {
    const q = $("paperSearch").value.trim();
    const filter = $("paperFilter").value;
    const groupBy = $("paperGroupBy").value;

    const filteredByStatus = state.papers.filter((p) => {
      if (filter === "attempted" && p.submitted_count === 0) return false;
      if (filter === "unattempted" && p.submitted_count > 0) return false;
      if (filter === "in_progress" && !p.in_progress_attempt_id) return false;
      return true;
    });

    const fuzzyHits = window.FuzzyFinder.searchItems(filteredByStatus, q, (p) => ({
      primary: p.paper_name,
      secondary: `${p.exam_date} ${p.shift} Shift ${p.center_type} ${p.group_label} S${p.session}`
    }));

    updateSearchBadge("paperSearchCount", q, fuzzyHits.length, filteredByStatus.length);

    const container = $("paperGroupsContainer");
    if (!fuzzyHits.length) {
      visibleIds.papers = [];
      container.innerHTML = `<div class="card empty-state">
        No question papers match this view. Click <strong>+ Add Question Paper</strong> to ingest a JEE Main PDF.
      </div>`;
      syncSelectionUI("papers");
      return;
    }

    let groups;
    if (groupBy === "year_session") {
      groups = groupItems(fuzzyHits, (h) => h.item.group_key, (h) => h.item.group_label);
    } else if (groupBy === "exam_date") {
      groups = groupItems(fuzzyHits, (h) => h.item.exam_date, (h) => `Exam Date: ${h.item.exam_date}`);
    } else if (groupBy === "scope_shift") {
      groups = groupItems(fuzzyHits, (h) => `${h.item.center_type}|${h.item.shift}`, (h) => `${h.item.center_type} · ${h.item.shift} Shift`);
    } else if (groupBy === "attempt_status") {
      groups = groupItems(
        fuzzyHits,
        (h) => (h.item.submitted_count > 0 ? "attempted" : "unattempted"),
        (h) => (h.item.submitted_count > 0 ? "Attempted Papers" : "Not Yet Attempted")
      );
    } else {
      groups = [{ key: "all", label: `All Question Papers (${fuzzyHits.length})`, items: fuzzyHits }];
    }

    visibleIds.papers = groups.flatMap((g) => g.items.map((h) => h.item.id));

    container.innerHTML = groups.map((g, gi) => {
      const papersInGroup = g.items.map((h) => h.item);
      const groupIds = papersInGroup.map((p) => p.id);
      const bestScores = papersInGroup.map((p) => p.best_score).filter((v) => v !== null);
      const groupBest = bestScores.length ? Math.max(...bestScores) : null;
      const bodyId = `paperGroupBody_${gi}`;
      const storageKey = groupStorageKey("papers", groupBy, g.key);
      const expanded = isGroupExpanded("papers", groupBy, g.key, Boolean(q));
      const rowsHtml = g.items.map((hit) => {
        const p = hit.item;
        const isSel = selectedIds.papers.has(p.id);
        const nameHtml = q
          ? window.FuzzyFinder.highlight(p.paper_name, hit.primaryIndices, esc)
          : esc(p.paper_name);
        const perf = p.submitted_count > 0
          ? `<strong>Best: ${p.best_score}/${p.total_marks}</strong> <span class="txt-muted">(${p.submitted_count} submitted${p.avg_score !== null ? `, avg ${p.avg_score}` : ""})</span> ${deltaChip(p.score_delta)}`
          : `<span class="txt-muted">Not attempted yet</span>`;
        const resumeBtn = p.in_progress_attempt_id
          ? `<a class="btn btn-blue btn-sm" href="/attempts/${p.in_progress_attempt_id}">Resume #${p.in_progress_attempt_id}</a>`
          : "";
        return `
          <tr class="selectable-row${isSel ? " selected" : ""}" data-item-kind="papers" data-item-id="${p.id}">
            <td class="col-select">
              <input type="checkbox" class="row-select-cb" ${isSel ? "checked" : ""} aria-label="Select ${esc(p.paper_name)}">
            </td>
            <td>
              <strong>${nameHtml}</strong>
              <div class="meta-sub">${esc(p.exam_date)} &middot; ${esc(p.shift)} Shift &middot; ${esc(p.center_type)}</div>
            </td>
            <td>${p.duration_minutes} min &middot; ${p.total_marks} marks</td>
            <td>${perf}</td>
            <td>
              <div class="paper-row-actions">
                ${resumeBtn}
                <button class="btn btn-green btn-sm start-paper-btn" data-id="${p.id}" data-name="${esc(p.paper_name)}" data-duration="${p.duration_minutes}" type="button">Start Test</button>
              </div>
            </td>
          </tr>
        `;
      }).join("");

      return `
        <div class="group-card${expanded ? "" : " collapsed"}" data-storage-key="${esc(storageKey)}">
          <div class="group-head" data-group-kind="papers" data-group-label="${esc(g.label)}" data-group-ids="${groupIds.join(",")}">
            <label class="group-cb-wrap" title="Select all in ${esc(g.label)}">
              <input type="checkbox" class="group-select-cb" aria-label="Select all in ${esc(g.label)}">
            </label>
            <button class="group-toggle-btn" type="button" aria-expanded="${expanded}" aria-controls="${bodyId}">
              <span class="group-title"><span class="group-chevron" aria-hidden="true">&#9660;</span> ${esc(g.label)}</span>
              <span class="group-stats">
                <span class="stat-chip">${g.items.length} paper${g.items.length === 1 ? "" : "s"}</span>
                <span class="stat-chip">${bestScores.length} attempted</span>
                ${groupBest !== null ? `<span class="stat-chip">Best: ${groupBest}</span>` : ""}
              </span>
            </button>
          </div>
          <div class="group-body" id="${bodyId}">
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th class="col-select"><span class="sr-only">Select</span></th>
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
    wireSelectionHandlers(container, "papers");
    syncSelectionUI("papers");
    container.querySelectorAll(".start-paper-btn").forEach((btn) => {
      btn.addEventListener("click", () => openInstructionsModal(
        Number(btn.dataset.id), btn.dataset.name, btn.dataset.duration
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

    const q = $("attemptSearch").value.trim();
    const statusFilter = $("attemptStatusFilter").value;
    const groupBy = $("attemptGroupBy").value;

    const filteredByStatus = state.attempts.filter((a) => statusFilter === "all" || a.status === statusFilter);
    const fuzzyHits = window.FuzzyFinder.searchItems(filteredByStatus, q, (a) => ({
      primary: a.paper_name,
      secondary: `#${a.id} ${a.exam_date} ${a.shift} Shift ${a.status} ${a.attempt_date} S${a.session} ${a.exam_year}`
    }));

    updateSearchBadge("attemptSearchCount", q, fuzzyHits.length, filteredByStatus.length);

    const container = $("analyticsGroupsContainer");
    if (!fuzzyHits.length) {
      visibleIds.analytics = [];
      container.innerHTML = `<div class="card empty-state">No attempts or analytics match this filter.</div>`;
      syncSelectionUI("analytics");
      return;
    }

    let groups;
    if (groupBy === "paper") {
      groups = groupItems(fuzzyHits, (h) => String(h.item.paper_id), (h) => `${h.item.paper_name} (${h.item.exam_date} · ${h.item.shift})`);
    } else if (groupBy === "date") {
      groups = groupItems(fuzzyHits, (h) => h.item.attempt_date, (h) => `Attempted on ${h.item.attempt_date}`);
    } else if (groupBy === "status") {
      const labels = { in_progress: "In Progress", submitted: "Submitted", abandoned: "Abandoned" };
      groups = groupItems(fuzzyHits, (h) => h.item.status, (h) => labels[h.item.status] || h.item.status);
    } else if (groupBy === "year_session") {
      groups = groupItems(fuzzyHits, (h) => `${h.item.exam_year}-S${h.item.session}`, (h) => `JEE Main ${h.item.exam_year} · Session ${h.item.session}`);
    } else {
      groups = [{ key: "all", label: `All Attempts (${fuzzyHits.length})`, items: fuzzyHits }];
    }

    visibleIds.analytics = groups.flatMap((g) => g.items.map((h) => h.item.id));

    container.innerHTML = groups.map((g, gi) => {
      const itemsInGroup = g.items.map((h) => h.item);
      const groupIds = itemsInGroup.map((a) => a.id);
      const sub = itemsInGroup.filter((a) => a.status === "submitted" && a.raw_score !== null);
      const scores = sub.map((a) => a.raw_score);
      const best = scores.length ? Math.max(...scores) : null;
      const avg = scores.length ? Math.round((scores.reduce((x, y) => x + y, 0) / scores.length) * 10) / 10 : null;
      const delta = groupBy === "paper" && sub.length >= 2 ? Math.round((sub[0].raw_score - sub[1].raw_score) * 10) / 10 : null;
      const bodyId = `attemptGroupBody_${gi}`;
      const storageKey = groupStorageKey("analytics", groupBy, g.key);
      const expanded = isGroupExpanded("analytics", groupBy, g.key, Boolean(q));

      const rowsHtml = g.items.map((hit) => {
        const a = hit.item;
        const isSel = selectedIds.analytics.has(a.id);
        const paperHtml = q
          ? window.FuzzyFinder.highlight(a.paper_name, hit.primaryIndices, esc)
          : esc(a.paper_name);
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
          <tr class="selectable-row${isSel ? " selected" : ""}" data-item-kind="analytics" data-item-id="${a.id}">
            <td class="col-select">
              <input type="checkbox" class="row-select-cb" ${isSel ? "checked" : ""} aria-label="Select Attempt #${a.id}">
            </td>
            <td><strong>#${a.id}</strong></td>
            ${groupBy !== "paper" ? `<td>${paperHtml}</td>` : ""}
            <td>${statusPill(a.status)}</td>
            <td class="meta-sub">${esc(a.started_at.slice(0, 19).replace("T", " "))} UTC</td>
            <td>${scoreCell}</td>
            <td>${accCell}</td>
            <td style="font-size:12px;">${breakdown}</td>
            <td>${fmtDuration(a.elapsed_seconds)}</td>
            <td>
              <div class="attempt-row-actions">
                ${primaryAction}
              </div>
            </td>
          </tr>
        `;
      }).join("");

      return `
        <div class="group-card${expanded ? "" : " collapsed"}" data-storage-key="${esc(storageKey)}">
          <div class="group-head" data-group-kind="analytics" data-group-label="${esc(g.label)}" data-group-ids="${groupIds.join(",")}">
            <label class="group-cb-wrap" title="Select all in ${esc(g.label)}">
              <input type="checkbox" class="group-select-cb" aria-label="Select all in ${esc(g.label)}">
            </label>
            <button class="group-toggle-btn" type="button" aria-expanded="${expanded}" aria-controls="${bodyId}">
              <span class="group-title"><span class="group-chevron" aria-hidden="true">&#9660;</span> ${esc(g.label)}</span>
              <span class="group-stats">
                <span class="stat-chip">${g.items.length} attempt${g.items.length === 1 ? "" : "s"}</span>
                ${best !== null ? `<span class="stat-chip">Best: ${best}</span>` : ""}
                ${avg !== null ? `<span class="stat-chip">Avg: ${avg}</span>` : ""}
                ${deltaChip(delta)}
              </span>
            </button>
          </div>
          <div class="group-body" id="${bodyId}">
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th class="col-select"><span class="sr-only">Select</span></th>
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
    wireSelectionHandlers(container, "analytics");
    syncSelectionUI("analytics");
  }

  function wireGroupToggles(container) {
    container.querySelectorAll(".group-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const card = btn.closest(".group-card");
        if (!card) return;
        const collapsed = card.classList.toggle("collapsed");
        btn.setAttribute("aria-expanded", String(!collapsed));
        const key = card.dataset.storageKey;
        if (key) {
          groupExpandState[key] = !collapsed;
          saveGroupState();
        }
      });
    });
  }

  function wireSelectionHandlers(container, kind) {
    // Group checkbox select/deselect all in group
    container.querySelectorAll(".group-select-cb").forEach((cb) => {
      cb.addEventListener("click", (e) => e.stopPropagation());
      cb.addEventListener("change", () => {
        const head = cb.closest(".group-head");
        const ids = (head.dataset.groupIds || "").split(",").filter(Boolean).map(Number);
        const sel = selectedIds[kind];
        if (cb.checked) {
          ids.forEach((id) => sel.add(id));
        } else {
          ids.forEach((id) => sel.delete(id));
        }
        syncSelectionUI(kind);
      });
    });

    // Row checkboxes & row clicks
    container.querySelectorAll("tr.selectable-row").forEach((tr) => {
      const id = Number(tr.dataset.itemId);
      const cb = tr.querySelector(".row-select-cb");
      if (cb) {
        cb.addEventListener("click", (e) => {
          e.stopPropagation();
          const sel = selectedIds[kind];
          if (e.shiftKey && lastClickedId[kind] !== null) {
            selectRange(kind, lastClickedId[kind], id, true);
          } else if (cb.checked) {
            sel.add(id);
          } else {
            sel.delete(id);
          }
          lastClickedId[kind] = id;
          syncSelectionUI(kind);
        });
      }

      tr.addEventListener("click", (e) => {
        if (suppressNextClick) return;
        if (e.target.closest("button, a, input, label, select")) return;
        const sel = selectedIds[kind];
        if (e.shiftKey && lastClickedId[kind] !== null) {
          const winSel = window.getSelection();
          if (winSel) winSel.removeAllRanges();
          selectRange(kind, lastClickedId[kind], id, true);
        } else if (e.ctrlKey || e.metaKey) {
          const winSel = window.getSelection();
          if (winSel) winSel.removeAllRanges();
          if (sel.has(id)) sel.delete(id);
          else sel.add(id);
        } else {
          if (sel.size === 1 && sel.has(id)) {
            sel.clear();
          } else {
            sel.clear();
            sel.add(id);
          }
        }
        lastClickedId[kind] = id;
        syncSelectionUI(kind);
      });
    });
  }

  function closeContextMenu() {
    const menu = $("contextMenu");
    if (!menu) return;
    menu.classList.remove("open");
    menu.setAttribute("aria-hidden", "true");
    menu.innerHTML = "";
    contextMenuOpen = false;
  }

  function openContextMenu(clientX, clientY, entries) {
    const menu = $("contextMenu");
    if (!menu || !entries.length) return;
    menu.innerHTML = entries.map((entry, idx) => {
      if (entry.divider) return `<div class="ctx-divider" role="separator"></div>`;
      const cls = `ctx-item${entry.danger ? " ctx-danger" : ""}`;
      const hint = entry.shortcut ? `<kbd class="kbd-hint">${esc(entry.shortcut)}</kbd>` : "";
      return `<button class="${cls}" type="button" role="menuitem" data-ctx-idx="${idx}"><span>${esc(entry.label)}</span>${hint}</button>`;
    }).join("");

    menu.classList.add("open");
    menu.setAttribute("aria-hidden", "false");
    contextMenuOpen = true;

    const mw = menu.offsetWidth || 210;
    const mh = menu.offsetHeight || 120;
    const x = Math.min(clientX, window.innerWidth - mw - 10);
    const y = Math.min(clientY, window.innerHeight - mh - 10);
    menu.style.left = `${Math.max(8, x)}px`;
    menu.style.top = `${Math.max(8, y)}px`;

    menu.querySelectorAll(".ctx-item").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = entries[Number(btn.dataset.ctxIdx)];
        closeContextMenu();
        if (item && typeof item.action === "function") item.action();
      });
    });
  }

  function setupContainerInteractions(container, kind) {
    // 1. Marquee drag-select
    container.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      if (e.target.closest("button, a, input, select, textarea, .group-head")) return;
      // Prevent native browser table-cell selection (Firefox Ctrl+Click) and text highlight (Shift+Click)
      if (e.ctrlKey || e.metaKey || e.shiftKey) {
        e.preventDefault();
      }
      closeContextMenu();

      const startX = e.clientX;
      const startY = e.clientY;
      const additive = e.ctrlKey || e.metaKey || e.shiftKey;
      const baseSelection = new Set(selectedIds[kind]);
      let dragging = false;
      const box = $("dragSelectBox");

      const onMove = (ev) => {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        if (!dragging && Math.hypot(dx, dy) < 6) return;

        if (!dragging) {
          dragging = true;
          document.body.classList.add("dragging-select");
          box.classList.add("active");
          const winSel = window.getSelection();
          if (winSel) winSel.removeAllRanges();
        }

        const left = Math.min(startX, ev.clientX);
        const top = Math.min(startY, ev.clientY);
        const width = Math.abs(ev.clientX - startX);
        const height = Math.abs(ev.clientY - startY);
        box.style.left = `${left}px`;
        box.style.top = `${top}px`;
        box.style.width = `${width}px`;
        box.style.height = `${height}px`;

        const rectRight = left + width;
        const rectBottom = top + height;
        const nextSet = additive ? new Set(baseSelection) : new Set();

        container.querySelectorAll("tr.selectable-row").forEach((tr) => {
          const r = tr.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) return;
          const intersects = !(r.right < left || r.left > rectRight || r.bottom < top || r.top > rectBottom);
          if (intersects) nextSet.add(Number(tr.dataset.itemId));
        });

        selectedIds[kind] = nextSet;
        syncSelectionUI(kind);
      };

      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        if (dragging) {
          box.classList.remove("active");
          document.body.classList.remove("dragging-select");
          suppressNextClick = true;
          setTimeout(() => { suppressNextClick = false; }, 0);
        }
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    // 2. Right-click context menu on group headers & rows
    container.addEventListener("contextmenu", (e) => {
      const head = e.target.closest(".group-head");
      if (head) {
        e.preventDefault();
        const label = head.dataset.groupLabel || "Group";
        const ids = (head.dataset.groupIds || "").split(",").filter(Boolean).map(Number);
        if (!ids.length) return;
        const sel = selectedIds[kind];
        const anySelected = ids.some((id) => sel.has(id));
        const noun = kind === "papers"
          ? (ids.length === 1 ? "paper" : "papers")
          : (ids.length === 1 ? "attempt" : "attempts");
        const menuItems = [
          {
            label: `Select all in group (${ids.length})`,
            action: () => {
              ids.forEach((id) => sel.add(id));
              syncSelectionUI(kind);
            }
          }
        ];
        if (anySelected) {
          menuItems.push({
            label: "Deselect group",
            action: () => {
              ids.forEach((id) => sel.delete(id));
              syncSelectionUI(kind);
            }
          });
        }
        menuItems.push({ divider: true });
        menuItems.push({
          label: `Delete entire group (${ids.length} ${noun})...`,
          danger: true,
          action: () => {
            if (kind === "papers") openBatchDeletePapersModal(ids, label);
            else openBatchDeleteAttemptsModal(ids, label);
          }
        });
        openContextMenu(e.clientX, e.clientY, menuItems);
        return;
      }

      const row = e.target.closest("tr.selectable-row");
      if (!row) return;
      e.preventDefault();
      const id = Number(row.dataset.itemId);
      const sel = selectedIds[kind];
      if (!sel.has(id)) {
        sel.clear();
        sel.add(id);
        lastClickedId[kind] = id;
        syncSelectionUI(kind);
      }

      const selectedList = Array.from(sel);
      const groupHead = row.closest(".group-card")?.querySelector(".group-head");
      const groupIds = groupHead ? (groupHead.dataset.groupIds || "").split(",").filter(Boolean).map(Number) : [];
      const menuItems = [];

      if (selectedList.length === 1) {
        if (kind === "papers") {
          const p = state.papers.find((x) => x.id === id);
          if (p) {
            menuItems.push({
              label: "Start Test",
              action: () => openInstructionsModal(p.id, p.paper_name, p.duration_minutes)
            });
            if (p.in_progress_attempt_id) {
              menuItems.push({
                label: `Resume Attempt #${p.in_progress_attempt_id}`,
                action: () => { window.location.href = `/attempts/${p.in_progress_attempt_id}`; }
              });
            }
          }
        } else {
          const a = state.attempts.find((x) => x.id === id);
          if (a) {
            if (a.status === "submitted") {
              menuItems.push({
                label: "View Analytics",
                action: () => { window.location.href = `/attempts/${a.id}/analytics`; }
              });
            } else if (a.status === "in_progress") {
              menuItems.push({
                label: "Resume Attempt",
                action: () => { window.location.href = `/attempts/${a.id}`; }
              });
            }
          }
        }
        if (groupIds.length > 1) {
          menuItems.push({
            label: `Select all in group (${groupIds.length})`,
            action: () => {
              groupIds.forEach((gid) => sel.add(gid));
              syncSelectionUI(kind);
            }
          });
        }
        menuItems.push({ divider: true });
        if (kind === "papers") {
          const p = state.papers.find((x) => x.id === id);
          menuItems.push({
            label: "Delete Paper...",
            shortcut: "Del",
            danger: true,
            action: () => p && openDeletePaperModal(p.id, p.paper_name, p.attempt_count)
          });
        } else {
          const a = state.attempts.find((x) => x.id === id);
          menuItems.push({
            label: "Delete Attempt & Analytics...",
            shortcut: "Del",
            danger: true,
            action: () => a && openDeleteAttemptModal(a.id, a.paper_name)
          });
        }
      } else {
        const noun = kind === "papers" ? "Papers" : "Attempts";
        const expandedCount = getExpandedRowIds(kind).length || visibleIds[kind].length;
        menuItems.push({
          label: `Delete ${selectedList.length} Selected ${noun}...`,
          shortcut: "Del",
          danger: true,
          action: () => triggerBatchDelete(kind)
        });
        menuItems.push({ divider: true });
        menuItems.push({
          label: `Select all visible (${expandedCount})`,
          shortcut: "Ctrl+A",
          action: () => selectAllVisible(kind)
        });
        menuItems.push({
          label: "Clear selection",
          shortcut: "Esc",
          action: () => clearSelection(kind)
        });
      }

      openContextMenu(e.clientX, e.clientY, menuItems);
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

  function openBatchDeletePapersModal(ids, groupLabel = null) {
    if (!ids.length) return;
    if (ids.length === 1 && !groupLabel) {
      const p = state.papers.find((x) => x.id === ids[0]);
      if (p) {
        openDeletePaperModal(p.id, p.paper_name, p.attempt_count);
        return;
      }
    }
    const items = ids.map((id) => state.papers.find((p) => p.id === id)).filter(Boolean);
    const totalAttempts = items.reduce((acc, p) => acc + (p.attempt_count || 0), 0);
    pendingDelete = { kind: "papers_batch", ids: items.map((p) => p.id), cascade: totalAttempts > 0 };

    $("deleteModalTitle").textContent = groupLabel
      ? `Delete Group (${items.length} Paper${items.length === 1 ? "" : "s"})`
      : `Delete ${items.length} Selected Papers`;

    const preview = items.slice(0, 5).map((p) => `<li>${esc(p.paper_name)}</li>`).join("");
    const more = items.length > 5 ? `<li class="txt-muted">…and ${items.length - 5} more</li>` : "";
    const heading = groupLabel
      ? `Permanently delete all <strong>${items.length}</strong> paper${items.length === 1 ? "" : "s"} in <strong>${esc(groupLabel)}</strong>?`
      : `Permanently delete <strong>${items.length}</strong> selected question papers?`;
    const warn = totalAttempts > 0
      ? ` This will also delete <strong>${totalAttempts} associated attempt(s) / analytics</strong> and all extracted images.`
      : ` All questions and extracted images will be removed. This cannot be undone.`;

    $("deleteModalBody").innerHTML = `${heading}${warn}<ul class="delete-preview-list">${preview}${more}</ul>`;
    setAlert("deleteAlert", null, "");
    $("deleteConfirm").disabled = false;
    $("deleteConfirm").textContent = totalAttempts > 0
      ? `Delete ${items.length} Paper(s) & ${totalAttempts} Attempt(s)`
      : `Delete ${items.length} Paper(s)`;
    openModalEl("deleteModal");
  }

  function openBatchDeleteAttemptsModal(ids, groupLabel = null) {
    if (!ids.length) return;
    if (ids.length === 1 && !groupLabel) {
      const a = state.attempts.find((x) => x.id === ids[0]);
      if (a) {
        openDeleteAttemptModal(a.id, a.paper_name);
        return;
      }
    }
    const items = ids.map((id) => state.attempts.find((a) => a.id === id)).filter(Boolean);
    pendingDelete = { kind: "attempts_batch", ids: items.map((a) => a.id) };

    $("deleteModalTitle").textContent = groupLabel
      ? `Delete Group (${items.length} Attempt${items.length === 1 ? "" : "s"})`
      : `Delete ${items.length} Selected Attempts`;

    const preview = items.slice(0, 5).map((a) => `<li>Attempt #${a.id} — ${esc(a.paper_name)}</li>`).join("");
    const more = items.length > 5 ? `<li class="txt-muted">…and ${items.length - 5} more</li>` : "";
    const heading = groupLabel
      ? `Permanently delete all <strong>${items.length}</strong> attempt${items.length === 1 ? "" : "s"} in <strong>${esc(groupLabel)}</strong> and their analytics?`
      : `Permanently delete <strong>${items.length}</strong> selected attempts and all their recorded telemetry and analytics?`;

    $("deleteModalBody").innerHTML = `${heading}<ul class="delete-preview-list">${preview}${more}</ul>`;
    setAlert("deleteAlert", null, "");
    $("deleteConfirm").disabled = false;
    $("deleteConfirm").textContent = `Delete ${items.length} Attempt(s)`;
    openModalEl("deleteModal");
  }

  function triggerBatchDelete(kind) {
    const ids = Array.from(selectedIds[kind]);
    if (!ids.length) return;
    if (kind === "papers") openBatchDeletePapersModal(ids);
    else openBatchDeleteAttemptsModal(ids);
  }

  function switchTab(tab, focusTab = false) {
    activeTab = tab;
    window.location.hash = tab;
    closeContextMenu();
    document.querySelectorAll(".dash-tab").forEach((b) => {
      const isSelected = b.dataset.tab === tab;
      b.classList.toggle("active", isSelected);
      b.setAttribute("aria-selected", String(isSelected));
      b.setAttribute("tabindex", isSelected ? "0" : "-1");
      if (isSelected && focusTab) b.focus();
    });
    $("panelPapers").hidden = tab !== "papers";
    $("panelAnalytics").hidden = tab !== "analytics";
    updateBatchBar();
  }

  async function loadDashboard() {
    const res = await fetch("/api/dashboard");
    if (!res.ok) return;
    state = await res.json();
    pruneSelections();
    renderKPIs(state.overall);
    renderSubjects(state.subject_summary);
    renderPapers();
    renderAnalytics();
    updateBatchBar();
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

    // Delete modal (single & batch)
    const closeDel = () => closeModalEl("deleteModal");
    $("deleteClose").addEventListener("click", closeDel);
    $("deleteCancel").addEventListener("click", closeDel);
    $("deleteConfirm").addEventListener("click", async () => {
      if (!pendingDelete) return;
      $("deleteConfirm").disabled = true;
      let res;
      if (pendingDelete.kind === "papers_batch") {
        res = await fetch("/api/papers/batch-delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ paper_ids: pendingDelete.ids, cascade: pendingDelete.cascade })
        });
      } else if (pendingDelete.kind === "attempts_batch") {
        res = await fetch("/api/attempts/batch-delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ attempt_ids: pendingDelete.ids })
        });
      } else {
        const url = pendingDelete.kind === "paper"
          ? `/api/papers/${pendingDelete.id}${pendingDelete.cascade ? "?cascade=true" : ""}`
          : `/api/attempts/${pendingDelete.id}`;
        res = await fetch(url, { method: "DELETE" });
      }
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        setAlert("deleteAlert", "error", err.message || "Delete failed.");
        $("deleteConfirm").disabled = false;
        return;
      }
      if (pendingDelete.kind === "papers_batch") {
        pendingDelete.ids.forEach((id) => selectedIds.papers.delete(id));
      } else if (pendingDelete.kind === "attempts_batch") {
        pendingDelete.ids.forEach((id) => selectedIds.analytics.delete(id));
      } else if (pendingDelete.kind === "paper") {
        selectedIds.papers.delete(pendingDelete.id);
      } else if (pendingDelete.kind === "attempt") {
        selectedIds.analytics.delete(pendingDelete.id);
      }
      closeDel();
      await loadDashboard();
    });

    // Batch selection bar actions
    $("batchSelectAll").addEventListener("click", () => selectAllVisible(activeTab));
    $("batchClear").addEventListener("click", () => clearSelection(activeTab));
    $("batchDeleteBtn").addEventListener("click", () => triggerBatchDelete(activeTab));

    // Drag-select & right-click context menu on both tab containers
    setupContainerInteractions($("paperGroupsContainer"), "papers");
    setupContainerInteractions($("analyticsGroupsContainer"), "analytics");

    // Dismiss context menu on outside click or scroll
    document.addEventListener("click", (e) => {
      if (contextMenuOpen && !e.target.closest("#contextMenu")) closeContextMenu();
    });
    window.addEventListener("resize", closeContextMenu);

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

    // Admin warning modal (shown once per browser session)
    const ADMIN_WARN_KEY = "kaltblut_admin_warned";
    const closeAdmin = () => closeModalEl("adminModal");
    $("btnOpenAdmin").addEventListener("click", (e) => {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
      try {
        if (sessionStorage.getItem(ADMIN_WARN_KEY) === "1") return;
      } catch (_) {}
      e.preventDefault();
      openModalEl("adminModal");
      $("adminProceed").focus();
    });
    $("adminProceed").addEventListener("click", () => {
      try {
        sessionStorage.setItem(ADMIN_WARN_KEY, "1");
      } catch (_) {}
    });
    $("adminClose").addEventListener("click", closeAdmin);
    $("adminCancel").addEventListener("click", closeAdmin);

    // Hide tooltip / context menu on scroll & global keyboard shortcuts
    window.addEventListener("scroll", () => {
      hideDashTip();
      if (contextMenuOpen) closeContextMenu();
    }, { passive: true });

    const anyModalOpen = () =>
      $("ingestModal").classList.contains("open") ||
      $("deleteModal").classList.contains("open") ||
      $("adminModal").classList.contains("open") ||
      $("instModal").classList.contains("open");

    document.addEventListener("keydown", (e) => {
      const target = e.target;
      const inEditable = target && (
        target.tagName === "INPUT" ||
        target.tagName === "TEXTAREA" ||
        target.tagName === "SELECT" ||
        target.isContentEditable
      );

      if (e.key === "Escape") {
        if (target && (target.id === "paperSearch" || target.id === "attemptSearch")) {
          if (target.value) {
            target.value = "";
            if (target.id === "paperSearch") renderPapers();
            else renderAnalytics();
          }
          target.blur();
          return;
        }
        if (contextMenuOpen) { closeContextMenu(); return; }
        if ($("ingestModal").classList.contains("open")) { closeIngest(); return; }
        if ($("deleteModal").classList.contains("open")) { closeDel(); return; }
        if ($("adminModal").classList.contains("open")) { closeAdmin(); return; }
        if ($("instModal").classList.contains("open")) { closeInst(); return; }
        if (selectedIds[activeTab].size > 0) { clearSelection(activeTab); return; }
        return;
      }

      if (inEditable || anyModalOpen()) return;

      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        const searchEl = activeTab === "papers" ? $("paperSearch") : $("attemptSearch");
        if (searchEl) {
          searchEl.focus();
          searchEl.select();
        }
        return;
      }

      if ((e.key === "Delete" || e.key === "Backspace") && selectedIds[activeTab].size > 0) {
        e.preventDefault();
        closeContextMenu();
        triggerBatchDelete(activeTab);
        return;
      }

      if ((e.key === "a" || e.key === "A") && (e.ctrlKey || e.metaKey) && !e.altKey) {
        if (visibleIds[activeTab].length > 0) {
          e.preventDefault();
          selectAllVisible(activeTab);
        }
      }
    });
  }

  bindEvents();
  switchTab(activeTab);
  loadDashboard();
})();
