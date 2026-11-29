(() => {
  "use strict";

  const attemptId = Number(document.body.dataset.attemptId);
  const $ = (id) => document.getElementById(id);

  let analyticsData = null;
  let questionDetailById = {};

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function fmtTime(sec) {
    const s = Math.round(sec || 0);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m > 0 ? `${m}m ${r}s` : `${r}s`;
  }

  function pillHtml(outcome) {
    const label = outcome ? outcome[0].toUpperCase() + outcome.slice(1) : "—";
    return `<span class="pill pill-${outcome || 'unattempted'}">${label}</span>`;
  }

  function renderKPIs(overall) {
    const acc = overall.attempted > 0 ? `${Math.round((1000 * overall.correct) / overall.attempted) / 10}%` : "—";
    const cards = [
      { label: "Total Score", val: `${overall.raw_score} / ${overall.max_score}`, sub: `Accuracy: ${acc}` },
      { label: "Attempted", val: `${overall.attempted} / ${overall.total}`, sub: `${overall.unattempted} unattempted` },
      { label: "Correct", val: overall.correct, sub: `+${overall.correct * 4} marks` },
      { label: "Incorrect", val: overall.incorrect, sub: `-${overall.incorrect} marks` },
      { label: "Dropped", val: overall.dropped, sub: "Credited per NTA key" },
      { label: "Time Taken", val: fmtTime(overall.elapsed_seconds), sub: "Total elapsed" }
    ];
    $("kpiGrid").innerHTML = cards.map((c) => `
      <div class="kpi-card">
        <div class="kpi-label">${c.label}</div>
        <div class="kpi-val">${c.val}</div>
        <div class="kpi-sub">${c.sub}</div>
      </div>
    `).join("");
  }

  function renderSubjects(subjects) {
    const tbody = $("subjectTable").querySelector("tbody");
    const order = ["Mathematics", "Physics", "Chemistry"];
    tbody.innerHTML = order.filter((s) => subjects[s]).map((name) => {
      const s = subjects[name];
      return `<tr>
        <td><strong>${name}</strong></td>
        <td><strong>${s.score}</strong> / ${s.max_score}</td>
        <td>${s.accuracy_pct !== null ? s.accuracy_pct + "%" : "—"}</td>
        <td>${s.attempted} / ${s.total}</td>
        <td>${s.correct}</td>
        <td>${s.incorrect}</td>
        <td>${s.unattempted}</td>
        <td>${s.dropped}</td>
        <td>${fmtTime(s.time_seconds)}</td>
      </tr>`;
    }).join("");
  }

  function renderHighlightList(elId, rows, metricFn) {
    const el = $(elId);
    if (!rows || !rows.length) {
      el.innerHTML = `<p style="color:var(--muted);font-size:13px;margin:0;">None recorded.</p>`;
      return;
    }
    el.innerHTML = `<table class="data-table"><tbody>` + rows.slice(0, 8).map((r) => `
      <tr>
        <td><strong>Q${r.question_number}</strong> <span style="color:var(--muted);">(${esc(r.subject.slice(0, 4))})</span></td>
        <td>${pillHtml(r.outcome)}</td>
        <td style="text-align:right;font-size:12px;">${esc(metricFn(r))}</td>
      </tr>
    `).join("") + `</tbody></table>`;
  }

  function formatUserResp(r) {
    if (!r.user_response) return "—";
    const q = questionDetailById[r.question_id];
    if (q && q.question_type === "MCQ") {
      const opt = (q.options || []).find((o) => o.option_id === r.user_response);
      if (opt) return `${opt.option_label} (${opt.option_id})`;
    }
    return r.user_response;
  }

  function renderQuestionsTable() {
    const subj = $("filterSubject").value;
    const out = $("filterOutcome").value;
    const rows = analyticsData.questions.filter((r) =>
      (subj === "ALL" || r.subject === subj) && (out === "ALL" || r.outcome === out)
    );
    const tbody = $("questionsTable").querySelector("tbody");
    tbody.innerHTML = "";
    rows.forEach((r) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><strong>Q${r.question_number}</strong></td>
        <td>${esc(r.subject)}</td>
        <td>${esc(r.question_type)}</td>
        <td>${pillHtml(r.outcome)}</td>
        <td>${r.marks_awarded > 0 ? "+" + r.marks_awarded : r.marks_awarded}</td>
        <td>${esc(formatUserResp(r))}</td>
        <td>${esc(r.correct_answer)}</td>
        <td>${fmtTime(r.time_spent_seconds)}</td>
        <td>${r.visit_count}</td>
        <td>${r.option_change_count}</td>
        <td><button class="btn btn-outline" style="padding:3px 8px;font-size:12px;" type="button">View</button></td>
      `;
      const btn = tr.querySelector("button");
      let previewTr = null;
      btn.addEventListener("click", () => {
        if (previewTr) {
          previewTr.remove();
          previewTr = null;
          btn.textContent = "View";
          return;
        }
        const q = questionDetailById[r.question_id];
        previewTr = document.createElement("tr");
        previewTr.className = "q-preview-row";
        const td = document.createElement("td");
        td.colSpan = 11;
        const inner = document.createElement("div");
        inner.className = "q-preview-inner";
        if (q) {
          if (q.prompt_text) {
            const pt = document.createElement("div");
            pt.className = "stem-text";
            pt.textContent = q.prompt_text;
            inner.appendChild(pt);
          }
          (q.media_urls || []).forEach((u) => {
            const img = document.createElement("img");
            img.src = u;
            inner.appendChild(img);
          });
          if (q.options && q.options.length) {
            q.options.forEach((o) => {
              const row = document.createElement("div");
              row.style.cssText = `display:flex;align-items:center;gap:10px;padding:4px 8px;margin:4px 0;border-radius:4px;${
                o.is_correct ? "background:#d4edda;border:1px solid #8fd19e;" :
                o.option_id === r.user_response ? "background:#f8d7da;border:1px solid #f1aeb5;" : ""
              }`;
              const tag = document.createElement("strong");
              tag.textContent = `(${o.option_label})${o.is_correct ? " ✓" : ""}`;
              row.appendChild(tag);
              if (o.option_text) {
                const ot = document.createElement("span");
                ot.textContent = o.option_text;
                row.appendChild(ot);
              }
              (o.media_urls || []).forEach((u) => {
                const img = document.createElement("img");
                img.src = u;
                img.style.margin = "0";
                row.appendChild(img);
              });
              inner.appendChild(row);
            });
          }
        }
        td.appendChild(inner);
        previewTr.appendChild(td);
        tr.after(previewTr);
        btn.textContent = "Hide";
      });
      tbody.appendChild(tr);
    });
  }

  async function init() {
    const [aRes, dRes] = await Promise.all([
      fetch(`/api/attempts/${attemptId}/analytics`),
      fetch(`/api/attempts/${attemptId}`)
    ]);
    if (!aRes.ok) {
      $("analyticsRoot").innerHTML = `<div class="card"><p>Analytics not available for this attempt.</p></div>`;
      return;
    }
    analyticsData = await aRes.json();
    if (dRes.ok) {
      const detail = await dRes.json();
      detail.questions.forEach((q) => { questionDetailById[q.question_id] = q; });
    }

    renderKPIs(analyticsData.overall);
    renderSubjects(analyticsData.subjects);
    renderHighlightList("hlTime", analyticsData.highlights.high_time, (r) => fmtTime(r.time_spent_seconds));
    renderHighlightList("hlRevision", analyticsData.highlights.high_revision, (r) => `${r.visit_count} visits · ${r.option_change_count} changes`);
    renderHighlightList("hlWrong", analyticsData.highlights.wrong_answers, (r) => `Ans: ${r.correct_answer}`);
    renderQuestionsTable();

    $("filterSubject").addEventListener("change", renderQuestionsTable);
    $("filterOutcome").addEventListener("change", renderQuestionsTable);
    const delBtn = $("btnDeleteAttempt");
    if (delBtn) {
      delBtn.addEventListener("click", async () => {
        if (!confirm(`Permanently delete Attempt #${attemptId} and all its analytics?`)) return;
        delBtn.disabled = true;
        const res = await fetch(`/api/attempts/${attemptId}`, { method: "DELETE" });
        if (res.ok) window.location.href = "/#analytics";
        else { alert("Failed to delete attempt."); delBtn.disabled = false; }
      });
    }
  }

  init();
})();
