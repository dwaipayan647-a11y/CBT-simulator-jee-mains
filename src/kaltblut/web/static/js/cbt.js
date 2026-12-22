(() => {
  "use strict";

  const attemptId = Number(document.body.dataset.attemptId);
  const storageKey = `kaltblut_attempt_${attemptId}`;
  const NUM_RE = /^-?\d+(\.\d+)?$/;

  let paper = null;
  let questions = [];
  let teleById = {};
  let dirtyIds = new Set();
  let currentIdx = 0;
  let draftResponse = null;
  let enteredAt = performance.now();
  let remainingSec = 0;
  let elapsedSec = 0;
  let timerHandle = null;
  let syncHandle = null;
  let submitting = false;

  const $ = (id) => document.getElementById(id);

  function deriveState(t) {
    const answered = t.user_response !== null && t.user_response !== "";
    if (t.marked_for_review) return answered ? "answered_and_marked" : "marked_for_review";
    if (answered) return "answered";
    return t.visit_count > 0 ? "not_answered" : "not_visited";
  }

  function fmtHMS(sec) {
    const s = Math.max(0, Math.floor(sec));
    const h = String(Math.floor(s / 3600)).padStart(2, "0");
    const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
    const r = String(s % 60).padStart(2, "0");
    return `${h}:${m}:${r}`;
  }

  function flushTimeOnCurrent() {
    if (!questions.length) return;
    const now = performance.now();
    const dt = (now - enteredAt) / 1000;
    enteredAt = now;
    if (dt > 0 && dt < 3600) {
      const q = questions[currentIdx];
      const t = teleById[q.question_id];
      t.time_spent_seconds = Math.round((t.time_spent_seconds + dt) * 10) / 10;
      dirtyIds.add(q.question_id);
    }
  }

  function saveLocalBackup() {
    try {
      localStorage.setItem(storageKey, JSON.stringify({
        savedAt: Date.now(),
        currentIdx,
        elapsedSec,
        teleById
      }));
    } catch (_) { /* ignore quota errors */ }
  }

  function clearLocalBackup() {
    try { localStorage.removeItem(storageKey); } catch (_) {}
  }

  function loadLocalBackup() {
    try {
      const raw = localStorage.getItem(storageKey);
      return raw ? JSON.parse(raw) : null;
    } catch (_) { return null; }
  }

  async function syncToServer(forceAll = false, keepalive = false) {
    if (submitting) return;
    flushTimeOnCurrent();
    const ids = forceAll ? questions.map((q) => q.question_id) : Array.from(dirtyIds);
    if (!ids.length) return;

    const payload = {
      elapsed_seconds: Math.max(0, Math.floor(elapsedSec)),
      current_q_number: questions[currentIdx]?.question_number || 1,
      questions: ids.map((qid) => {
        const t = teleById[qid];
        return {
          question_id: qid,
          user_response: t.user_response,
          time_spent_seconds: t.time_spent_seconds,
          visit_count: t.visit_count,
          option_change_count: t.option_change_count,
          marked_for_review: Boolean(t.marked_for_review)
        };
      })
    };

    saveLocalBackup();
    $("syncStatus").textContent = "Syncing...";
    try {
      const res = await fetch(`/api/attempts/${attemptId}/telemetry`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        keepalive
      });
      if (res.ok) {
        ids.forEach((id) => dirtyIds.delete(id));
        $("syncStatus").textContent = "Saved";
      } else if (res.status === 409) {
        const err = await res.json().catch(() => ({}));
        if (err.error === "time_expired") {
          autoSubmit();
        }
      } else {
        $("syncStatus").textContent = "Local backup only";
      }
    } catch (_) {
      $("syncStatus").textContent = "Offline (saved locally)";
    }
  }

  function enterQuestion(idx) {
    if (idx < 0 || idx >= questions.length) return;
    flushTimeOnCurrent();
    currentIdx = idx;
    const q = questions[currentIdx];
    const t = teleById[q.question_id];
    t.visit_count += 1;
    t.status_state = deriveState(t);
    dirtyIds.add(q.question_id);
    draftResponse = t.user_response;
    enteredAt = performance.now();
    renderAll();
    saveLocalBackup();
    $("questionScroll").scrollTop = 0;
  }

  function commitDraft(markForReview) {
    const q = questions[currentIdx];
    const t = teleById[q.question_id];
    let val = draftResponse !== null ? String(draftResponse).trim() : "";
    if (val === "") val = null;

    if (val !== null && q.question_type === "SA" && !NUM_RE.test(val)) {
      alert("Please enter a valid number (e.g. 42, -5, or 3.14).");
      return false;
    }

    if (t.user_response !== null && val !== null && t.user_response !== val) {
      t.option_change_count += 1;
    }
    t.user_response = val;
    t.marked_for_review = markForReview;
    t.status_state = deriveState(t);
    dirtyIds.add(q.question_id);
    saveLocalBackup();
    return true;
  }

  function renderSectionTabs() {
    const subjects = ["Mathematics", "Physics", "Chemistry"];
    const curSubj = questions[currentIdx].subject;
    const wrap = $("sectionTabs");
    wrap.innerHTML = "";
    subjects.forEach((subj) => {
      const firstIdx = questions.findIndex((q) => q.subject === subj);
      if (firstIdx === -1) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `section-tab${subj === curSubj ? " active" : ""}`;
      btn.textContent = subj;
      btn.addEventListener("click", () => {
        if (subj !== curSubj) {
          enterQuestion(firstIdx);
          syncToServer();
        }
      });
      wrap.appendChild(btn);
    });
    $("sectionSummaryText").textContent = `${questions[currentIdx].section_name}`;
  }

  function renderQuestion() {
    const q = questions[currentIdx];
    $("qTitle").textContent = `Question ${q.question_number} of ${questions.length}`;
    $("qTypeBadge").textContent = q.question_type === "MCQ" ? "Multiple Choice (MCQ)" : "Numerical (SA)";
    $("qMarksBadge").textContent = `+${q.marks_correct} / ${q.marks_incorrect}`;
    $("qIdBadge").textContent = `ID: ${q.question_id}`;

    const body = $("questionBody");
    body.innerHTML = "";

    if (q.prompt_text) {
      const p = document.createElement("div");
      p.className = "stem-text";
      p.textContent = q.prompt_text;
      body.appendChild(p);
    }

    if (q.media_urls && q.media_urls.length) {
      const imgs = document.createElement("div");
      imgs.className = "stem-images";
      q.media_urls.forEach((url) => {
        const img = document.createElement("img");
        img.src = url;
        img.alt = `Question ${q.question_number}`;
        imgs.appendChild(img);
      });
      body.appendChild(imgs);
    }

    if (q.question_type === "MCQ") {
      const list = document.createElement("div");
      list.className = "options-list";
      q.options.forEach((opt) => {
        const row = document.createElement("div");
        row.className = `option-row${draftResponse === opt.option_id ? " selected" : ""}`;
        row.dataset.optionId = opt.option_id;

        const radio = document.createElement("div");
        radio.className = "option-radio";
        const tag = document.createElement("span");
        tag.className = "option-label-tag";
        tag.textContent = `(${opt.option_label})`;

        const content = document.createElement("div");
        content.className = "option-content";
        if (opt.option_text) {
          const span = document.createElement("span");
          span.textContent = opt.option_text;
          content.appendChild(span);
        }
        (opt.media_urls || []).forEach((url) => {
          const img = document.createElement("img");
          img.src = url;
          img.alt = `Option ${opt.option_label}`;
          content.appendChild(img);
        });

        row.append(radio, tag, content);
        row.addEventListener("click", () => {
          // NTA rule: clicking an already-selected option deselects it
          draftResponse = draftResponse === opt.option_id ? null : opt.option_id;
          renderQuestion();
        });
        list.appendChild(row);
      });
      body.appendChild(list);
    } else {
      const box = document.createElement("div");
      box.className = "sa-box";
      const lbl = document.createElement("label");
      lbl.className = "sa-label";
      lbl.textContent = "Enter Numerical Answer:";
      const input = document.createElement("input");
      input.type = "text";
      input.className = "sa-input";
      input.id = "saInput";
      input.placeholder = "Type or use keypad";
      input.value = draftResponse ?? "";
      input.addEventListener("input", () => {
        draftResponse = input.value;
      });

      const keypad = document.createElement("div");
      keypad.className = "keypad";
      const keys = ["7", "8", "9", "4", "5", "6", "1", "2", "3", "-", "0", ".", "⌫", "Clear"];
      keys.forEach((k) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = k;
        if (k === "Clear") { b.className = "kp-wide kp-clear"; }
        b.addEventListener("click", () => {
          let cur = String(input.value || "");
          if (k === "⌫") cur = cur.slice(0, -1);
          else if (k === "Clear") cur = "";
          else if (k === "-" && cur.length > 0) return;
          else if (k === "." && cur.includes(".")) return;
          else cur += k;
          input.value = cur;
          draftResponse = cur;
        });
        keypad.appendChild(b);
      });

      box.append(lbl, input, keypad);
      body.appendChild(box);
    }
  }

  function renderPalette() {
    const showAll = $("toggleAllPalette").checked;
    const curSubj = questions[currentIdx].subject;
    const subset = showAll ? questions : questions.filter((q) => q.subject === curSubj);
    $("paletteSectionTitle").textContent = showAll
      ? `All Sections (${questions.length})`
      : `${curSubj} (${subset.length})`;
    const allLbl = $("toggleAllLabel");
    if (allLbl) allLbl.textContent = `All ${questions.length}`;

    // Legend counts reflect the visible scope (section or all), matching NTA section summary
    const counts = { not_visited: 0, not_answered: 0, answered: 0, marked_for_review: 0, answered_and_marked: 0 };
    subset.forEach((q) => {
      const st = deriveState(teleById[q.question_id]);
      counts[st] += 1;
    });
    $("cntNotVisited").textContent = counts.not_visited;
    $("cntNotAnswered").textContent = counts.not_answered;
    $("cntAnswered").textContent = counts.answered;
    $("cntMarked").textContent = counts.marked_for_review;
    $("cntAnsMarked").textContent = counts.answered_and_marked;

    const grid = $("paletteGrid");
    grid.innerHTML = "";
    subset.forEach((q) => {
      const idx = questions.indexOf(q);
      const st = deriveState(teleById[q.question_id]);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `pal-btn${idx === currentIdx ? " current" : ""}`;
      btn.title = `Q${q.question_number} (${q.subject}) — ${st.replaceAll("_", " ")}`;
      const badge = document.createElement("span");
      badge.className = `nta-badge st-${st}`;
      badge.textContent = String(q.question_number).padStart(2, "0");
      btn.appendChild(badge);
      btn.addEventListener("click", () => {
        // NTA rule j(a): clicking palette navigates WITHOUT saving unsaved draft
        if (idx !== currentIdx) {
          enterQuestion(idx);
          syncToServer();
        }
      });
      grid.appendChild(btn);
    });
  }

  function renderAll() {
    renderSectionTabs();
    renderQuestion();
    renderPalette();
    $("btnBack").disabled = currentIdx === 0;
    $("btnNext").disabled = currentIdx === questions.length - 1;
  }

  function startTimer() {
    const updateDisplay = () => {
      const el = $("timerDisplay");
      el.textContent = fmtHMS(remainingSec);
      el.classList.remove("warn", "danger");
      if (remainingSec <= 300) el.classList.add("danger");
      else if (remainingSec <= 900) el.classList.add("warn");
    };
    updateDisplay();
    timerHandle = setInterval(() => {
      remainingSec = Math.max(0, remainingSec - 1);
      elapsedSec += 1;
      updateDisplay();
      if (remainingSec <= 0) {
        clearInterval(timerHandle);
        autoSubmit();
      }
    }, 1000);
  }

  async function autoSubmit() {
    if (submitting) return;
    await doSubmit();
  }

  async function doSubmit() {
    if (submitting) return;
    submitting = true;
    clearInterval(timerHandle);
    clearInterval(syncHandle);
    $("confirmSubmit").disabled = true;
    $("confirmSubmit").textContent = "Submitting...";

    // Push final telemetry before locking
    flushTimeOnCurrent();
    const payload = {
      elapsed_seconds: Math.max(0, Math.floor(elapsedSec)),
      current_q_number: questions[currentIdx]?.question_number || 1,
      questions: Array.from(dirtyIds).map((qid) => {
        const t = teleById[qid];
        return {
          question_id: qid,
          user_response: t.user_response,
          time_spent_seconds: t.time_spent_seconds,
          visit_count: t.visit_count,
          option_change_count: t.option_change_count,
          marked_for_review: Boolean(t.marked_for_review)
        };
      })
    };
    if (payload.questions.length || elapsedSec > 0) {
      await fetch(`/api/attempts/${attemptId}/telemetry`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).catch(() => {});
    }

    const res = await fetch(`/api/attempts/${attemptId}/submit`, { method: "POST" });
    if (res.ok) {
      const data = await res.json();
      clearLocalBackup();
      window.location.href = data.analytics_page_url || `/attempts/${attemptId}/analytics`;
    } else {
      submitting = false;
      $("confirmSubmit").disabled = false;
      $("confirmSubmit").textContent = "Yes, Submit Test";
      alert("Submission failed. Please try again.");
    }
  }

  function openSubmitModal() {
    const bySubj = {};
    questions.forEach((q) => {
      if (!bySubj[q.subject]) {
        bySubj[q.subject] = { total: 0, answered: 0, not_answered: 0, marked: 0, ans_marked: 0, not_visited: 0 };
      }
      const b = bySubj[q.subject];
      b.total += 1;
      const st = deriveState(teleById[q.question_id]);
      if (st === "answered") b.answered += 1;
      else if (st === "not_answered") b.not_answered += 1;
      else if (st === "marked_for_review") b.marked += 1;
      else if (st === "answered_and_marked") b.ans_marked += 1;
      else b.not_visited += 1;
    });
    let html = `<table class="data-table"><thead><tr>
      <th>Section</th><th>Total</th><th>Answered</th><th>Not Answered</th><th>Marked</th><th>Ans &amp; Marked</th><th>Not Visited</th>
    </tr></thead><tbody>`;
    Object.entries(bySubj).forEach(([subj, b]) => {
      html += `<tr><td><strong>${subj}</strong></td><td>${b.total}</td><td>${b.answered}</td><td>${b.not_answered}</td><td>${b.marked}</td><td>${b.ans_marked}</td><td>${b.not_visited}</td></tr>`;
    });
    html += `</tbody></table><p style="margin-top:12px;color:var(--muted);font-size:13px;">Questions in <strong>Answered</strong> and <strong>Answered &amp; Marked for Review</strong> will be evaluated. Are you sure you want to submit?</p>`;
    $("submitSummaryBody").innerHTML = html;
    $("submitModal").classList.add("open");
  }

  function openQuestionPaperModal() {
    const body = $("paperModalBody");
    body.innerHTML = "";
    questions.forEach((q) => {
      const card = document.createElement("div");
      card.style.cssText = "border-bottom:1px solid #e2e8f0;padding:12px 0;";
      const h = document.createElement("div");
      h.style.cssText = "font-weight:700;color:var(--nta-navy);margin-bottom:6px;font-size:13px;";
      h.textContent = `Q${q.question_number}. [${q.subject} · ${q.question_type}] (ID: ${q.question_id})`;
      card.appendChild(h);
      if (q.prompt_text) {
        const pt = document.createElement("div");
        pt.className = "stem-text";
        pt.textContent = q.prompt_text;
        card.appendChild(pt);
      }
      (q.media_urls || []).forEach((u) => {
        const img = document.createElement("img");
        img.src = u;
        img.style.cssText = "max-width:100%;height:auto;display:block;";
        card.appendChild(img);
      });
      body.appendChild(card);
    });
    $("paperModal").classList.add("open");
  }

  function bindEvents() {
    $("btnSaveNext").addEventListener("click", () => {
      if (!commitDraft(false)) return;
      if (currentIdx < questions.length - 1) enterQuestion(currentIdx + 1);
      else renderAll();
      syncToServer();
    });

    $("btnSaveMark").addEventListener("click", () => {
      if (!commitDraft(true)) return;
      if (currentIdx < questions.length - 1) enterQuestion(currentIdx + 1);
      else renderAll();
      syncToServer();
    });

    $("btnClear").addEventListener("click", () => {
      draftResponse = null;
      const q = questions[currentIdx];
      const t = teleById[q.question_id];
      t.user_response = null;
      t.marked_for_review = false;
      t.status_state = deriveState(t);
      dirtyIds.add(q.question_id);
      renderAll();
      syncToServer();
    });

    $("btnMarkNext").addEventListener("click", () => {
      const q = questions[currentIdx];
      const t = teleById[q.question_id];
      t.marked_for_review = true;
      t.status_state = deriveState(t);
      dirtyIds.add(q.question_id);
      if (currentIdx < questions.length - 1) {
        enterQuestion(currentIdx + 1);
      } else {
        draftResponse = t.user_response;
        renderAll();
      }
      syncToServer();
    });

    $("btnBack").addEventListener("click", () => {
      if (currentIdx > 0) { enterQuestion(currentIdx - 1); syncToServer(); }
    });
    $("btnNext").addEventListener("click", () => {
      if (currentIdx < questions.length - 1) { enterQuestion(currentIdx + 1); syncToServer(); }
    });

    $("btnScrollDown").addEventListener("click", () => {
      const el = $("questionScroll"); el.scrollTop = el.scrollHeight;
    });
    $("btnScrollUp").addEventListener("click", () => {
      $("questionScroll").scrollTop = 0;
    });

    $("paletteToggle").addEventListener("click", () => {
      const wrap = $("paletteWrap");
      const collapsed = wrap.classList.toggle("collapsed");
      $("paletteToggle").textContent = collapsed ? "<" : ">";
    });

    $("toggleAllPalette").addEventListener("change", renderPalette);

    $("btnQuestionPaper").addEventListener("click", openQuestionPaperModal);
    const closePaper = () => $("paperModal").classList.remove("open");
    $("closePaperModal").addEventListener("click", closePaper);
    $("closePaperModalFoot").addEventListener("click", closePaper);

    $("btnOpenSubmit").addEventListener("click", openSubmitModal);
    const closeSub = () => $("submitModal").classList.remove("open");
    $("closeSubmitModal").addEventListener("click", closeSub);
    $("cancelSubmit").addEventListener("click", closeSub);
    $("confirmSubmit").addEventListener("click", doSubmit);

    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") syncToServer(false, true);
    });
    window.addEventListener("beforeunload", () => {
      syncToServer(false, true);
    });
  }

  async function init() {
    const res = await fetch(`/api/attempts/${attemptId}`);
    if (!res.ok) {
      $("questionBody").textContent = "Could not load attempt.";
      return;
    }
    const data = await res.json();
    if (data.attempt.status !== "in_progress") {
      window.location.href = `/attempts/${attemptId}/analytics`;
      return;
    }
    paper = data.paper;
    questions = data.questions;
    remainingSec = data.remaining_seconds;
    elapsedSec = data.attempt.elapsed_seconds || 0;

    data.telemetry.forEach((t) => { teleById[t.question_id] = { ...t }; });

    // Merge localStorage backup if it has more progress (e.g. accidental refresh before sync)
    const backup = loadLocalBackup();
    if (backup) {
      if (typeof backup.elapsedSec === "number" && backup.elapsedSec > elapsedSec) {
        const diff = backup.elapsedSec - elapsedSec;
        elapsedSec = backup.elapsedSec;
        remainingSec = Math.max(0, remainingSec - diff);
      }
      if (backup.teleById) {
        questions.forEach((q) => {
          const local = backup.teleById[q.question_id];
          const srv = teleById[q.question_id];
          if (!local || !srv) return;
          const hasMoreActivity =
            local.time_spent_seconds > srv.time_spent_seconds ||
            local.visit_count > srv.visit_count ||
            (local.visit_count >= srv.visit_count && (
              local.user_response !== srv.user_response ||
              Boolean(local.marked_for_review) !== Boolean(srv.marked_for_review)
            ));
          if (hasMoreActivity) {
            teleById[q.question_id] = { ...srv, ...local };
            dirtyIds.add(q.question_id);
          }
        });
      }
    }

    const startQNum = data.attempt.current_q_number || 1;
    const startIdx = Math.max(0, questions.findIndex((q) => q.question_number === startQNum));
    bindEvents();
    startTimer();
    enterQuestion(startIdx);
    syncHandle = setInterval(() => syncToServer(false), 15000);
  }

  init();
})();
