(() => {
  "use strict";

  const attemptId = Number(document.body.dataset.attemptId);
  const $ = (id) => document.getElementById(id);

  const SUBJECT_ORDER = ["Mathematics", "Physics", "Chemistry"];
  const SUBJECT_COLOR = {
    Mathematics: "var(--m-math)",
    Physics: "var(--m-phys)",
    Chemistry: "var(--m-chem)"
  };
  const OUTCOME_COLOR = {
    correct: "var(--m-success)",
    incorrect: "var(--m-danger)",
    unattempted: "var(--m-chart-unattempted)",
    dropped: "var(--m-purple)",
    ungraded: "var(--m-warn)"
  };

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

  function showTip(e, html) {
    const tip = $("chartTooltip");
    tip.innerHTML = html;
    tip.classList.add("visible");
    const w = tip.offsetWidth || 160;
    const h = tip.offsetHeight || 56;
    const x = Math.min(Math.max(e.clientX, w / 2 + 10), window.innerWidth - w / 2 - 10);
    const above = e.clientY - h - 16 >= 8;
    tip.style.left = `${x}px`;
    tip.style.top = above ? `${e.clientY - 12}px` : `${e.clientY + h + 16}px`;
  }

  function hideTip() {
    $("chartTooltip").classList.remove("visible");
  }

  function renderKPIs(overall) {
    const acc = overall.attempted > 0 ? `${Math.round((1000 * overall.correct) / overall.attempted) / 10}%` : "—";
    const posMarks = overall.correct > 0 ? `+${overall.correct * 4} marks` : "0 marks";
    const negMarks = overall.incorrect > 0 ? `-${overall.incorrect} marks` : "0 marks";
    const cards = [
      { label: "Total Score", val: `${overall.raw_score} / ${overall.max_score}`, sub: `Accuracy: ${acc}`, accent: "var(--m-accent)" },
      { label: "Attempted", val: `${overall.attempted} / ${overall.total}`, sub: `${overall.unattempted} unattempted`, accent: "var(--m-phys)" },
      { label: "Correct", val: overall.correct, sub: posMarks, accent: "var(--m-success)" },
      { label: "Incorrect", val: overall.incorrect, sub: negMarks, accent: "var(--m-danger)" },
      { label: "Dropped", val: overall.dropped, sub: "Credited per key", accent: "var(--m-purple)" },
      { label: "Time Taken", val: fmtTime(overall.elapsed_seconds), sub: "Total elapsed", accent: "var(--m-chem)" }
    ];
    $("kpiGrid").innerHTML = cards.map((c) => `
      <div class="kpi-card" style="--kpi-accent:${c.accent};">
        <div class="kpi-label">${c.label}</div>
        <div class="kpi-val">${c.val}</div>
        <div class="kpi-sub">${c.sub}</div>
      </div>
    `).join("");
  }

  /* ---- Chart 1: Outcome Distribution Donut ---- */
  function renderOutcomeDonut(overall) {
    const items = [
      { key: "correct", label: "Correct", val: overall.correct, color: OUTCOME_COLOR.correct },
      { key: "incorrect", label: "Incorrect", val: overall.incorrect, color: OUTCOME_COLOR.incorrect },
      { key: "unattempted", label: "Unattempted", val: overall.unattempted, color: OUTCOME_COLOR.unattempted },
      { key: "dropped", label: "Dropped", val: overall.dropped, color: OUTCOME_COLOR.dropped }
    ];
    if (overall.ungraded > 0) {
      items.push({ key: "ungraded", label: "Ungraded", val: overall.ungraded, color: OUTCOME_COLOR.ungraded });
    }

    const total = Math.max(1, overall.total || items.reduce((a, b) => a + b.val, 0));
    const acc = overall.attempted > 0 ? `${Math.round((1000 * overall.correct) / overall.attempted) / 10}%` : "—";
    $("chartDonutSub").textContent = `${overall.total} questions`;

    const r = 64;
    const cx = 85;
    const cy = 85;
    const circ = 2 * Math.PI * r;
    let offset = 0;

    const slices = items.filter((it) => it.val > 0).map((it) => {
      const frac = it.val / total;
      const len = frac * circ;
      const seg = `<circle class="donut-seg" data-key="${it.key}" cx="${cx}" cy="${cy}" r="${r}"
        fill="none" stroke="${it.color}" stroke-width="22"
        stroke-dasharray="${len.toFixed(2)} ${(circ - len).toFixed(2)}"
        stroke-dashoffset="${(-offset).toFixed(2)}"
        transform="rotate(-90 ${cx} ${cy})" />`;
      offset += len;
      return seg;
    }).join("");

    const legend = items.map((it) => {
      const pct = Math.round((100 * it.val) / total);
      return `
        <div class="legend-row">
          <span class="legend-left"><span class="legend-dot" style="background:${it.color};"></span>${it.label}</span>
          <span class="legend-val">${it.val} <span class="txt-muted" style="font-weight:500;">(${pct}%)</span></span>
        </div>
      `;
    }).join("");

    const wrap = $("chartOutcomeDonut");
    wrap.innerHTML = `
      <div class="donut-wrap">
        <svg class="donut-svg" viewBox="0 0 170 170" role="img" aria-label="Donut chart: ${overall.correct} correct, ${overall.incorrect} incorrect, ${overall.unattempted} unattempted, ${overall.dropped} dropped">
          <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--m-surface-2)" stroke-width="22" />
          ${slices}
          <text x="${cx}" y="${cy - 4}" text-anchor="middle" font-size="22" font-weight="800" fill="var(--m-text)">${acc}</text>
          <text x="${cx}" y="${cy + 14}" text-anchor="middle" font-size="11" font-weight="600" fill="var(--m-muted)">ACCURACY</text>
        </svg>
        <div class="chart-legend">${legend}</div>
      </div>
    `;

    wrap.querySelectorAll(".donut-seg").forEach((seg) => {
      const item = items.find((i) => i.key === seg.dataset.key);
      if (!item) return;
      const pct = Math.round((1000 * item.val) / total) / 10;
      const html = `<strong>${item.label}</strong>: ${item.val} / ${overall.total} (${pct}%)`;
      seg.addEventListener("mouseenter", (e) => showTip(e, html));
      seg.addEventListener("mousemove", (e) => showTip(e, html));
      seg.addEventListener("mouseleave", hideTip);
    });
  }

  /* ---- Chart 2: Subject-Wise Score Comparison ---- */
  function renderSubjectScoreChart(subjects) {
    const list = SUBJECT_ORDER.filter((name) => subjects[name]).map((name) => ({ name, ...subjects[name] }));
    const wrap = $("chartSubjectScore");
    if (!list.length) {
      wrap.innerHTML = `<p class="txt-muted" style="margin:0;font-size:13px;">No subject data.</p>`;
      return;
    }

    const maxV = Math.max(...list.map((s) => s.max_score || 100), ...list.map((s) => s.score), 20);
    const minV = Math.min(0, ...list.map((s) => s.score));
    const hasNeg = minV < 0;
    const W = 340;
    const H = hasNeg ? 228 : 200;
    const pad = { top: 24, right: 14, bottom: hasNeg ? 60 : 38, left: 38 };
    const cw = W - pad.left - pad.right;
    const ch = H - pad.top - pad.bottom;

    const span = Math.max(1, maxV - minV);
    const yAt = (v) => pad.top + ch - ((v - minV) / span) * ch;
    const zeroY = yAt(0);

    const rawTicks = [minV, 0, Math.round(maxV / 2), maxV].filter((v, i, arr) => arr.indexOf(v) === i);
    const gridVals = rawTicks.filter((v) => v === 0 || Math.abs(yAt(v) - zeroY) >= 14);
    const grid = gridVals.map((v) => {
      const y = yAt(v);
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}"
          stroke="${v === 0 ? "var(--m-border-strong)" : "var(--m-chart-grid)"}"
          stroke-dasharray="${v === 0 ? "" : "3,3"}" />
        <text x="${pad.left - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10.5" fill="var(--m-muted)">${v}</text>
      `;
    }).join("");

    const colW = cw / list.length;
    const barW = Math.min(44, colW * 0.46);
    const bars = list.map((s, i) => {
      const cx = pad.left + colW * i + colW / 2;
      const x = cx - barW / 2;
      const maxTop = yAt(s.max_score);
      const valY = yAt(s.score);
      const top = Math.min(zeroY, valY);
      const h = Math.max(2, Math.abs(valY - zeroY));
      const color = SUBJECT_COLOR[s.name] || "var(--m-accent)";
      const labelY = s.score >= 0 ? top - 6 : top + h + 15;
      const shortName = s.name === "Mathematics" ? "Maths" : s.name;
      return `
        <g class="subj-bar-group" data-subj="${esc(s.name)}">
          <rect x="${x.toFixed(1)}" y="${maxTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(2, zeroY - maxTop).toFixed(1)}"
            rx="5" fill="var(--m-surface-2)" />
          <rect x="${x.toFixed(1)}" y="${top.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}"
            rx="5" fill="${color}" />
          <text x="${cx.toFixed(1)}" y="${labelY.toFixed(1)}" text-anchor="middle" font-size="12" font-weight="700" fill="var(--m-text)">${s.score}</text>
          <text x="${cx.toFixed(1)}" y="${H - 20}" text-anchor="middle" font-size="11.5" font-weight="600" fill="var(--m-text-secondary)">${shortName}</text>
          <text x="${cx.toFixed(1)}" y="${H - 5}" text-anchor="middle" font-size="10.5" fill="var(--m-muted)">${s.accuracy_pct !== null ? s.accuracy_pct + "% acc" : "—"}</text>
        </g>
      `;
    }).join("");

    wrap.innerHTML = `
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Bar chart of subject scores: ${list.map((s) => `${s.name} ${s.score} of ${s.max_score}`).join(", ")}">
        ${grid}
        ${bars}
      </svg>
    `;

    wrap.querySelectorAll(".subj-bar-group").forEach((g) => {
      const s = subjects[g.dataset.subj];
      if (!s) return;
      const html = `<strong>${esc(g.dataset.subj)}</strong><br>Score: <strong>${s.score} / ${s.max_score}</strong><br>Correct: +${s.correct} &middot; Wrong: -${s.incorrect}${s.accuracy_pct !== null ? `<br>Accuracy: ${s.accuracy_pct}%` : ""}`;
      g.addEventListener("mouseenter", (e) => showTip(e, html));
      g.addEventListener("mousemove", (e) => showTip(e, html));
      g.addEventListener("mouseleave", hideTip);
    });
  }

  /* ---- Chart 3: Time Allocation by Subject ---- */
  function renderSubjectTimeChart(subjects) {
    const list = SUBJECT_ORDER.filter((name) => subjects[name]).map((name) => ({ name, ...subjects[name] }));
    const totalSec = list.reduce((acc, s) => acc + (s.time_seconds || 0), 0);
    $("chartTimeSub").textContent = `Total ${fmtTime(totalSec)}`;

    const wrap = $("chartSubjectTime");
    if (!list.length) {
      wrap.innerHTML = `<p class="txt-muted" style="margin:0;font-size:13px;">No timing data.</p>`;
      return;
    }

    const maxSec = Math.max(1, ...list.map((s) => s.time_seconds || 0));
    wrap.innerHTML = `<div style="display:flex;flex-direction:column;gap:14px;">` + list.map((s) => {
      const share = totalSec > 0 ? Math.round((100 * s.time_seconds) / totalSec) : 0;
      const widthPct = Math.max(2, Math.round((100 * s.time_seconds) / maxSec));
      const avgQ = s.total > 0 ? Math.round(s.time_seconds / s.total) : 0;
      const color = SUBJECT_COLOR[s.name] || "var(--m-accent)";
      return `
        <div>
          <div style="display:flex;justify-content:space-between;align-items:baseline;font-size:13px;margin-bottom:5px;">
            <strong style="color:var(--m-text);">${esc(s.name)}</strong>
            <span style="font-variant-numeric:tabular-nums;color:var(--m-text-secondary);"><strong>${fmtTime(s.time_seconds)}</strong> <span class="txt-muted">(${share}%)</span></span>
          </div>
          <div class="progress-track" role="progressbar" aria-label="${esc(s.name)} time share" aria-valuenow="${share}" aria-valuemin="0" aria-valuemax="100" style="height:10px;margin:0 0 4px;">
            <div class="progress-fill" style="width:${totalSec > 0 ? widthPct : 0}%;background:${color};"></div>
          </div>
          <div style="display:flex;justify-content:space-between;font-size:11.5px;color:var(--m-muted);">
            <span>Avg ${fmtTime(avgQ)} / question</span>
            <span>${s.attempted}/${s.total} attempted</span>
          </div>
        </div>
      `;
    }).join("") + `</div>`;
  }

  /* ---- Chart 4: Question-by-Question Time & Outcome Timeline ---- */
  function renderQuestionTimeline(questions) {
    const wrap = $("chartQuestionTimeline");
    if (!questions || !questions.length) {
      wrap.innerHTML = `<p class="txt-muted" style="margin:0;font-size:13px;">No question telemetry recorded.</p>`;
      return;
    }

    const W = 980;
    const H = 205;
    const pad = { top: 18, right: 16, bottom: 34, left: 46 };
    const cw = W - pad.left - pad.right;
    const ch = H - pad.top - pad.bottom;

    const times = questions.map((q) => q.time_spent_seconds || 0);
    const maxT = Math.max(10, ...times);
    const avgT = times.reduce((a, b) => a + b, 0) / times.length;
    $("chartTimelineSub").textContent = `Avg ${fmtTime(avgT)} / Q · Click any bar to inspect question below`;

    const yAt = (v) => pad.top + ch - (v / maxT) * ch;
    const slotW = cw / questions.length;
    const barW = Math.max(3, slotW * 0.72);

    // Y gridlines
    const yTicks = [0, maxT / 2, maxT];
    const grid = yTicks.map((v) => {
      const y = yAt(v);
      return `
        <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--m-chart-grid)" stroke-dasharray="${v === 0 ? "" : "3,3"}" />
        <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" font-size="10.5" fill="var(--m-muted)">${fmtTime(v)}</text>
      `;
    }).join("");

    // Average line
    const avgY = yAt(avgT);
    const avgLine = avgT > 0 ? `
      <line x1="${pad.left}" y1="${avgY.toFixed(1)}" x2="${W - pad.right}" y2="${avgY.toFixed(1)}"
        stroke="var(--m-accent)" stroke-width="1.2" stroke-dasharray="5,4" opacity="0.85" />
    ` : "";

    // Bars + x-axis ticks
    const step = questions.length > 50 ? 5 : questions.length > 25 ? 2 : 1;
    let barsHtml = "";
    let xLabelsHtml = "";
    let dividersHtml = "";

    questions.forEach((q, i) => {
      const x = pad.left + i * slotW + (slotW - barW) / 2;
      const t = q.time_spent_seconds || 0;
      const y = yAt(t);
      const h = Math.max(2, pad.top + ch - y);
      const color = OUTCOME_COLOR[q.outcome] || OUTCOME_COLOR.unattempted;

      if (i > 0 && q.subject !== questions[i - 1].subject) {
        const divX = pad.left + i * slotW;
        dividersHtml += `<line x1="${divX.toFixed(1)}" y1="${pad.top}" x2="${divX.toFixed(1)}" y2="${pad.top + ch}" stroke="var(--m-border-strong)" stroke-dasharray="2,3" />`;
      }

      barsHtml += `<rect class="timeline-bar" data-qnum="${q.question_number}" data-idx="${i}"
        x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}"
        rx="2" fill="${color}" tabindex="0" role="button"
        aria-label="Q${q.question_number} (${q.subject}): ${q.outcome}, ${fmtTime(t)}" />`;

      if (i === 0 || q.question_number % step === 0 || i === questions.length - 1) {
        xLabelsHtml += `<text x="${(x + barW / 2).toFixed(1)}" y="${H - 12}" text-anchor="middle" font-size="10.5" fill="var(--m-muted)">Q${q.question_number}</text>`;
      }
    });

    const legendItems = [
      { label: "Correct", color: OUTCOME_COLOR.correct },
      { label: "Incorrect", color: OUTCOME_COLOR.incorrect },
      { label: "Unattempted", color: OUTCOME_COLOR.unattempted },
      { label: "Dropped", color: OUTCOME_COLOR.dropped }
    ];

    wrap.innerHTML = `
      <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Bar chart of time spent and outcome for all ${questions.length} questions">
        ${grid}
        ${dividersHtml}
        ${barsHtml}
        ${avgLine}
        ${xLabelsHtml}
      </svg>
      <div class="chart-legend inline">
        ${legendItems.map((it) => `<span class="legend-left" style="font-size:12px;color:var(--m-text-secondary);"><span class="legend-dot" style="background:${it.color};"></span>${it.label}</span>`).join("")}
        ${avgT > 0 ? `<span class="legend-left" style="font-size:12px;color:var(--m-muted);"><span style="display:inline-block;width:14px;border-top:2px dashed var(--m-accent);"></span>Avg (${fmtTime(avgT)})</span>` : ""}
      </div>
    `;

    wrap.querySelectorAll(".timeline-bar").forEach((bar) => {
      const q = questions[Number(bar.dataset.idx)];
      const marks = q.marks_awarded > 0 ? `+${q.marks_awarded}` : `${q.marks_awarded}`;
      const html = `<strong>Q${q.question_number}</strong> (${esc(q.subject)} &middot; ${esc(q.question_type)})<br>Outcome: <strong>${esc(q.outcome)}</strong> (${marks})<br>Time: <strong>${fmtTime(q.time_spent_seconds)}</strong> &middot; Visits: ${q.visit_count}`;
      bar.addEventListener("mouseenter", (e) => showTip(e, html));
      bar.addEventListener("mousemove", (e) => showTip(e, html));
      bar.addEventListener("mouseleave", hideTip);
      const jump = () => focusQuestionRow(q.question_number);
      bar.addEventListener("click", jump);
      bar.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          jump();
        }
      });
    });
  }

  function focusQuestionRow(qNum) {
    hideTip();
    if ($("filterSubject").value !== "ALL" || $("filterOutcome").value !== "ALL") {
      $("filterSubject").value = "ALL";
      $("filterOutcome").value = "ALL";
      renderQuestionsTable();
    }
    const row = $("questionsTable").querySelector(`tr[data-qnum="${qNum}"]`);
    if (!row) return;
    row.scrollIntoView({ behavior: "smooth", block: "center" });
    row.classList.add("row-highlight");
    setTimeout(() => row.classList.remove("row-highlight"), 1600);
    const btn = row.querySelector("button");
    if (btn && btn.getAttribute("aria-expanded") !== "true") btn.click();
  }

  function renderSubjects(subjects) {
    const tbody = $("subjectTable").querySelector("tbody");
    tbody.innerHTML = SUBJECT_ORDER.filter((s) => subjects[s]).map((name) => {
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
      el.innerHTML = `<p class="txt-muted" style="font-size:13px;margin:0;">None recorded.</p>`;
      return;
    }
    el.innerHTML = `<table class="data-table"><tbody>` + rows.slice(0, 8).map((r) => `
      <tr>
        <td><strong>Q${r.question_number}</strong> <span class="txt-muted">(${esc(r.subject.slice(0, 4))})</span></td>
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
      if (opt) {
        return opt.option_label === opt.option_id ? opt.option_label : `${opt.option_label} (${opt.option_id})`;
      }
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
      tr.dataset.qnum = String(r.question_number);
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
        <td><button class="btn btn-outline btn-sm" type="button" aria-expanded="false">View</button></td>
      `;
      const btn = tr.querySelector("button");
      let previewTr = null;
      btn.addEventListener("click", () => {
        if (previewTr) {
          previewTr.remove();
          previewTr = null;
          btn.textContent = "View";
          btn.setAttribute("aria-expanded", "false");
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
            img.alt = `Question ${r.question_number}`;
            inner.appendChild(img);
          });
          if (q.options && q.options.length) {
            q.options.forEach((o) => {
              const row = document.createElement("div");
              row.className = `q-opt-preview${
                o.is_correct ? " is-correct" : o.option_id === r.user_response ? " is-wrong" : ""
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
                img.alt = `Option ${o.option_label}`;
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
        btn.setAttribute("aria-expanded", "true");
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
    renderOutcomeDonut(analyticsData.overall);
    renderSubjectScoreChart(analyticsData.subjects);
    renderSubjectTimeChart(analyticsData.subjects);
    renderQuestionTimeline(analyticsData.questions);
    renderSubjects(analyticsData.subjects);
    renderHighlightList("hlTime", analyticsData.highlights.high_time, (r) => fmtTime(r.time_spent_seconds));
    renderHighlightList("hlRevision", analyticsData.highlights.high_revision, (r) => `${r.visit_count} visits · ${r.option_change_count} changes`);
    renderQuestionsTable();

    $("filterSubject").addEventListener("change", renderQuestionsTable);
    $("filterOutcome").addEventListener("change", renderQuestionsTable);
    window.addEventListener("scroll", hideTip, { passive: true });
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
