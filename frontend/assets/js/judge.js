/* global window, document */
(function () {
  "use strict";
  const POA = window.POA;
  const U = POA.ui;
  const { esc, icons, toast, setBusy, showFormAlert, loadingHTML, emptyState, errorBlock, badge, diffBadge, fmtDate, fmtNumber, statCard, humanizeKey, externalLink, renderPagination, debounce, queryParam } = U;

  function bindRetry(container, fn) {
    container.querySelector("[data-retry-load]")?.addEventListener("click", fn);
  }

  const STATE_TEXT = {
    draft: "Not started",
    ready: "Ready — waiting for the organizer to start",
    live: "Live now",
    paused: "Paused by the organizer",
    completed: "Completed"
  };

  function evalBadge(status) {
    if (!status) return '<span class="badge badge-neutral">Not evaluated</span>';
    const key = status === "completed" ? "evaluated" : "under_review";
    return badge(key, status === "completed" ? "Completed" : "Draft");
  }

  function answerBlocksHTML(answers) {
    if (!answers || !answers.length) return '<p class="muted text-sm">This challenge has no questions.</p>';
    return answers.map((answer) => `<div class="answer-item">
      <div class="answer-prompt">${esc(answer.question_prompt)}</div>
      <div class="answer-given">${answer.answer_text ? esc(answer.answer_text) : '<span class="muted">No answer provided.</span>'}</div>
      <div class="answer-key"><span class="k">Official answer</span>${answer.official_answer ? esc(answer.official_answer) : "No official answer recorded."}</div>
    </div>`).join("");
  }

  function evidenceBlocksHTML(evidence) {
    if (!evidence || !evidence.length) return '<p class="muted text-sm">No evidence links were submitted.</p>';
    return `<div class="evidence-list">${evidence.map((item) => `<div class="evidence-item">
      <i data-lucide="link-2"></i>
      <div class="ev-body">
        <div class="ev-desc">${esc(item.source_description)}</div>
        ${externalLink(item.source_url, item.source_url)}
        ${item.notes ? `<div class="ev-notes">${esc(item.notes)}</div>` : ""}
      </div>
    </div>`).join("")}</div>`;
  }

  // ======================================================================
  // Judge dashboard
  // ======================================================================
  async function initDashboard() {
    const container = document.getElementById("judge-dashboard");

    function reviewLink(item) {
      return `/judge/evaluation.html?id=${encodeURIComponent(item.id)}`;
    }

    function actionLabel(item) {
      if (!item.my_evaluation_id) return '<i data-lucide="clipboard-check"></i>Evaluate';
      if (item.my_evaluation_status === "draft") return '<i data-lucide="play"></i>Continue draft';
      return '<i data-lucide="pencil"></i>Revise';
    }

    function render(data) {
      const assigned = data.assigned_challenges || [];
      const queue = data.pending_queue || [];
      const completionRate = data.total_submissions ? Math.min(100, Math.round((data.completed_evaluations / data.total_submissions) * 100)) : 100;

      const queueHTML = queue.length ? `<div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Participant</th><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Status</th><th>My evaluation</th><th class="text-right">Action</th></tr></thead>
          <tbody>${queue.map((item) => `<tr>
            <td><span class="cell-primary mono" style="color:var(--accent);">${esc(item.participant_code)}</span><span class="cell-sub">${esc(item.participant_name)} · ${esc(item.college)}</span></td>
            <td>${esc(item.challenge_title)}</td>
            <td class="mono">#${esc(item.attempt_number)}</td>
            <td class="nowrap">${esc(fmtDate(item.submitted_at))}</td>
            <td>${badge(item.status)}</td>
            <td>${evalBadge(item.my_evaluation_status)}${item.my_total_score !== null && item.my_total_score !== undefined ? `<span class="cell-sub mono">${esc(fmtNumber(item.my_total_score))} marks</span>` : ""}</td>
            <td class="text-right"><a class="btn btn-primary btn-sm" href="${reviewLink(item)}">${actionLabel(item)}</a></td>
          </tr>`).join("")}</tbody>
        </table>
      </div>` : emptyState({ icon: "check-circle-2", title: "Review queue is clear", text: "There are no pending submissions right now. New attempts appear here as participants submit during the competition." });

      const assignedHTML = assigned.length ? `<div class="table-wrap">
        <table class="data-table" style="min-width:560px;">
          <thead><tr><th>Challenge</th><th class="text-right">Submissions</th><th class="text-right">Pending</th><th class="text-right">Finalized</th><th>Finalisation progress</th><th></th></tr></thead>
          <tbody>${assigned.map((item) => {
            const pct = item.submission_count ? Math.round((item.finalized_count / item.submission_count) * 100) : 0;
            return `<tr>
              <td><span class="cell-primary">${esc(item.title)}</span></td>
              <td class="text-right mono">${esc(item.submission_count)}</td>
              <td class="text-right mono">${esc(item.pending_count)}</td>
              <td class="text-right mono">${esc(item.finalized_count)}</td>
              <td><div class="score-bar-wrap"><div class="progress-track"><div class="progress-fill" style="width:${pct}%;"></div></div><span class="pct">${pct}%</span></div></td>
              <td class="text-right"><a class="btn btn-secondary btn-sm" href="/judge/submissions.html?challenge_id=${encodeURIComponent(item.challenge_id)}">Open</a></td>
            </tr>`;
          }).join("")}</tbody>
        </table>
      </div>` : emptyState({ icon: "images", title: "No submissions to evaluate yet", text: "Challenges appear here as soon as participants submit attempts." });

      container.innerHTML = `
        <div class="stats-grid">
          ${statCard({ icon: "inbox", label: "Pending submissions", value: data.pending_submissions, meta: "Submitted or under review across the event", tone: "amber" })}
          ${statCard({ icon: "clipboard-check", label: "My completed evaluations", value: data.completed_evaluations, meta: "Completed and available for finalisation", tone: "emerald" })}
          ${statCard({ icon: "file-pen-line", label: "My draft evaluations", value: data.draft_evaluations, meta: "Not yet submitted as complete", tone: "sky" })}
          ${statCard({ icon: "files", label: "Total submissions", value: data.total_submissions, meta: "All participants and challenges", tone: "rose" })}
        </div>

        <div class="grid-2 mb-4">
          <section class="card competition-hero">
            <div class="competition-hero-head">
              <div>
                <span class="eyebrow">Judge workspace</span>
                <h2>Independent evaluation, explicit finalisation</h2>
                <p class="hero-desc">Award marks against each challenge rubric and mark your evaluation complete. Administrators compare evaluations and finalize which one counts. Your work is never overwritten by another judge.</p>
              </div>
              <span class="badge badge-blue"><i data-lucide="scale"></i>Judge</span>
            </div>
            <div class="progress-summary" style="margin-top:18px;">
              <div class="progress-big"><span class="big">${esc(data.completed_evaluations)}</span><span class="of">of ${esc(data.total_submissions)} submissions have your completed evaluation (${completionRate}%)</span></div>
              <div class="progress-track"><div class="progress-fill" style="width:${data.total_submissions ? Math.min(100, (data.completed_evaluations / data.total_submissions) * 100) : 0}%;"></div></div>
              <div class="quick-links">
                <a class="btn btn-primary btn-sm" href="/judge/submissions.html?status=under_review"><i data-lucide="inbox"></i>Open review queue</a>
                <a class="btn btn-secondary btn-sm" href="/judge/history.html"><i data-lucide="history"></i>My evaluation history</a>
              </div>
            </div>
          </section>

          <section class="card">
            <div class="card-head"><div><h2>How evaluation works</h2><p>Key rules for judges.</p></div></div>
            <div class="card-body">
              <div class="stack" style="gap:11px;">
                <div class="mini-note"><i data-lucide="list-checks"></i><span><strong>Follow the rubric.</strong> Each criterion has its own maximum. Partial and decimal marks are allowed, but the total can never exceed the challenge maximum.</span></div>
                <div class="mini-note"><i data-lucide="users"></i><span><strong>Multiple judges are independent.</strong> Your evaluation is stored separately. Nothing is overwritten and nothing counts until an administrator finalizes it.</span></div>
                <div class="mini-note"><i data-lucide="flag"></i><span><strong>Flag real concerns.</strong> If evidence looks fabricated or copied, tick "Flag as suspicious" and give a reason. Administrators see the flag before finalising.</span></div>
                <div class="mini-note"><i data-lucide="link-2"></i><span><strong>Evidence links open only in your browser.</strong> The platform never fetches participant URLs, so judge links carefully and never download untrusted files.</span></div>
              </div>
            </div>
          </section>
        </div>

        <section class="card table-card">
          <div class="card-head">
            <div><h2>Pending review queue</h2><p>Oldest submissions are shown first come, first served by arrival time. The eight most recent pending attempts are listed.</p></div>
            <div class="head-actions"><a class="btn btn-ghost btn-sm" href="/judge/submissions.html">View all<i data-lucide="arrow-right"></i></a></div>
          </div>
          <div style="margin-top:12px;">${queueHTML}</div>
        </section>

        <section class="card table-card">
          <div class="card-head">
            <div><h2>Assigned challenges</h2><p>Every challenge with submissions, including how many are still pending and how many are finalised.</p></div>
          </div>
          <div style="margin-top:12px;">${assignedHTML}</div>
        </section>`;
      icons();
    }

    async function load(showLoader) {
      if (showLoader) container.innerHTML = loadingHTML("Loading judge dashboard…");
      try {
        render(await POA.api.get("/judge/dashboard"));
      } catch (error) {
        container.innerHTML = errorBlock(error.message, "Retry"); icons(); bindRetry(container, () => load(true));
      }
    }
    await load(true);
  }

  // ======================================================================
  // Assigned submissions
  // ======================================================================
  async function initSubmissions() {
    const table = document.getElementById("judge-submissions-table");
    const pagination = document.getElementById("judge-submissions-pagination");
    const challengeSelect = document.getElementById("judge-sub-challenge");
    const statusSelect = document.getElementById("judge-sub-status");
    const searchInput = document.getElementById("judge-sub-search");
    const initialStatus = queryParam("status") || "";
    const initialChallenge = queryParam("challenge_id") || "";
    const state = { page: 1, page_size: 20, search: "", challenge_id: initialChallenge, status: initialStatus };

    if (statusSelect && initialStatus) statusSelect.value = initialStatus;

    try {
      const dash = await POA.api.get("/judge/dashboard");
      const assigned = dash.assigned_challenges || [];
      challengeSelect.innerHTML = `<option value="">All challenges</option>${assigned.map((item) => `<option value="${esc(item.challenge_id)}">${esc(item.title)} (${esc(item.submission_count)})</option>`).join("")}`;
      if (initialChallenge) challengeSelect.value = initialChallenge;
    } catch (error) { /* non-critical filter */ }

    function actionLink(item) {
      const label = !item.my_evaluation_id ? '<i data-lucide="clipboard-check"></i>Evaluate' : item.my_evaluation_status === "draft" ? '<i data-lucide="play"></i>Continue' : item.my_evaluation_status === "completed" ? '<i data-lucide="pencil"></i>Revise' : '<i data-lucide="eye"></i>Open';
      return `<a class="btn btn-secondary btn-sm" href="/judge/evaluation.html?id=${encodeURIComponent(item.id)}">${label}</a>`;
    }

    async function load() {
      table.innerHTML = loadingHTML("Loading assigned submissions…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.search) params.set("search", state.search);
      if (state.challenge_id) params.set("challenge_id", state.challenge_id);
      if (state.status) params.set("status", state.status);
      let data;
      try {
        data = await POA.api.get(`/judge/submissions?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; icons(); bindRetry(table, load); return;
      }
      if (!data.items.length) {
        const filtered = Boolean(state.search || state.challenge_id || state.status);
        table.innerHTML = emptyState({
          icon: "inbox",
          title: filtered ? "No submissions match these filters" : "No submissions yet",
          text: filtered ? "Try a different participant ID, challenge or evaluation status." : "Participant attempts appear here as soon as they are submitted."
        });
        icons();
      } else {
        table.innerHTML = `<table class="data-table" style="min-width:1040px;">
          <thead><tr><th>Participant</th><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Submission status</th><th>My evaluation</th><th>Finalized</th><th class="text-right">Action</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            <td><span class="cell-primary mono" style="color:var(--accent);">${esc(item.participant_code)}</span><span class="cell-sub">${esc(item.participant_name)} · ${esc(item.college)}</span></td>
            <td>${esc(item.challenge_title)}</td>
            <td class="mono">#${esc(item.attempt_number)}</td>
            <td class="nowrap">${esc(fmtDate(item.submitted_at))}</td>
            <td>${badge(item.status)}</td>
            <td>${item.my_evaluation_id ? `${evalBadge(item.my_evaluation_status)}<span class="cell-sub mono">${item.my_total_score !== null && item.my_total_score !== undefined ? `${esc(fmtNumber(item.my_total_score))} marks` : ""}</span>` : '<span class="muted text-sm">Not evaluated by you</span>'}</td>
            <td>${item.is_final ? badge("active", "Counting") : '<span class="muted text-sm">—</span>'}</td>
            <td class="text-right">${actionLink(item)}</td>
          </tr>`).join("")}</tbody>
        </table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
    }

    searchInput?.addEventListener("input", debounce((event) => { state.search = event.target.value.trim(); state.page = 1; load(); }, 320));
    challengeSelect?.addEventListener("change", (event) => { state.challenge_id = event.target.value; state.page = 1; load(); });
    statusSelect?.addEventListener("change", (event) => { state.status = event.target.value; state.page = 1; load(); });
    await load();
  }

  // ======================================================================
  // Evaluation workspace
  // ======================================================================
  async function initEvaluation() {
    const root = document.getElementById("judge-evaluation");
    const submissionId = queryParam("id");
    let detailData = null;

    if (!submissionId) {
      root.innerHTML = `<div class="card">${errorBlock("No submission was selected. Open a submission from the review queue.", "Open review queue")}</div>
        <div style="margin-top:14px;"><a class="btn btn-secondary" href="/judge/submissions.html"><i data-lucide="arrow-left"></i>Assigned submissions</a></div>`;
      root.querySelector("[data-retry-load]")?.addEventListener("click", () => window.location.replace("/judge/submissions.html"));
      icons();
      return;
    }

    function rubricFormHTML(detail) {
      const my = detail.my_evaluation;
      const criteria = detail.evaluation_criteria || [];
      if (!criteria.length) {
        return '<div class="mini-note warn"><i data-lucide="alert-triangle"></i><span>This challenge has no evaluation rubric configured. Ask the administrator to add a rubric before evaluating.</span></div>';
      }
      const rows = criteria.map((criterion) => {
        const key = String(criterion.key);
        const existing = my && my.criteria_scores && my.criteria_scores[key] !== undefined && my.criteria_scores[key] !== null ? Number(my.criteria_scores[key]) : 0;
        const max = Number(criterion.max_marks) || 0;
        const pct = max > 0 ? Math.max(0, Math.min(100, (existing / max) * 100)) : 0;
        return `<div class="rubric-item" data-key="${esc(key)}" data-label="${esc(criterion.label)}" data-max="${esc(max)}">
          <div class="rubric-item-head">
            <div>
              <label for="score-${esc(key)}">${esc(criterion.label)}</label>
              ${criterion.description ? `<div class="rubric-desc">${esc(criterion.description)}</div>` : ""}
            </div>
          </div>
          <div class="rubric-input-wrap">
            <input id="score-${esc(key)}" class="rubric-score" type="number" min="0" max="${esc(max)}" step="0.01" inputmode="decimal" value="${esc(existing)}" aria-label="${esc(criterion.label)} marks out of ${esc(max)}">
            <span class="rubric-max">/ ${esc(max)}</span>
            <div class="progress-track" aria-hidden="true"><div class="progress-fill" style="width:${pct}%;"></div></div>
          </div>
        </div>`;
      }).join("");

      const isFinal = Boolean(my && my.is_final);
      const completeLabel = my && my.status === "completed" ? "Save changes" : "Save &amp; mark complete";
      const draftButton = isFinal
        ? ""
        : `<button type="button" class="btn btn-secondary" data-eval-save="draft" id="eval-save-draft"><i data-lucide="save"></i>${my && my.status === "completed" ? "Return to draft" : "Save draft"}</button>`;

      return `<div id="evaluation-alert" class="alert" role="alert" hidden></div>
        ${isFinal ? `<div class="mini-note mb-3"><i data-lucide="check-check"></i><span><strong>This evaluation is finalized and counting.</strong> Saving changes updates the participant's score immediately. Ask an administrator to unfinalize it if it must return to draft.</span></div>` : ""}
        <form id="evaluation-form" class="form-grid" novalidate>
          <div class="rubric-list">${rows}</div>
          <div class="eval-total-bar" id="eval-total-bar">
            <span class="lbl">Total awarded</span>
            <span class="total" id="eval-total">0 <small>/ ${esc(detail.max_marks)}</small></span>
          </div>
          <div>
            <label for="eval-comments">Evaluation comments <span class="optional-tag">Optional · shown to the participant if results are released</span></label>
            <textarea id="eval-comments" rows="4" maxlength="5000" placeholder="Feedback on the answers, evidence quality, methodology and areas for improvement.">${esc(my ? my.comments : "")}</textarea>
          </div>
          <div class="suspicious-box ${my && my.is_suspicious ? "flagged" : ""}" id="suspicious-box">
            <label class="checkbox-row" for="eval-suspicious" style="margin:0;">
              <input id="eval-suspicious" type="checkbox" ${my && my.is_suspicious ? "checked" : ""}>
              <span><strong>Flag as suspicious</strong><br><span class="muted text-sm">Use when evidence or answers suggest fabrication, plagiarism or rule violations. An administrator reviews the flag before finalizing.</span></span>
            </label>
            <div id="suspicious-reason-wrap" class="${my && my.is_suspicious ? "" : "hidden"}">
              <label for="eval-suspicious-reason">Reason for flag <span class="required-star">*</span></label>
              <textarea id="eval-suspicious-reason" rows="2" maxlength="2000" placeholder="Describe what looks suspicious and which evidence is affected.">${esc(my ? my.suspicious_reason || "" : "")}</textarea>
            </div>
          </div>
          <div class="form-actions" style="flex-wrap:wrap;">
            ${draftButton}
            <button type="button" class="btn btn-primary" data-eval-save="complete" id="eval-save-complete"><i data-lucide="check-circle-2"></i>${completeLabel}</button>
          </div>
        </form>`;
    }

    function render(detail) {
      const my = detail.my_evaluation;
      const canEvaluate = Boolean(detail.can_evaluate);

      const challengeCard = `<section class="card">
        <div class="card-head">
          <div><h2>Challenge &amp; official key</h2><p>Confidential reference material. Never share it with participants.</p></div>
          <div class="head-actions">${diffBadge(detail.challenge_difficulty)}<span class="badge badge-neutral">${esc(detail.category_label || humanizeKey(detail.challenge_category))}</span><span class="badge badge-neutral">${esc(detail.max_marks)} marks</span></div>
        </div>
        <div class="card-body">
          ${detail.image_url
            ? `<a href="${esc(detail.image_url)}" target="_blank" rel="noopener noreferrer" title="Open the challenge image in a new tab"><img class="evaluation-image" src="${esc(detail.image_url)}" alt="Challenge photograph for ${esc(detail.challenge_title)}" style="cursor:zoom-in;"></a><div class="field-hint" style="margin-top:6px;">Click the photograph to open it in a new tab for close inspection.</div>`
            : '<div class="image-placeholder"><i data-lucide="image-off"></i><span>Challenge image unavailable</span></div>'}
          <div class="pre-wrap" style="margin-top:12px;font-size:.86rem;color:#c3d0e2;line-height:1.65;">${esc(detail.challenge_description)}</div>
          <div class="form-section-title"><span>Official answer key</span><span class="subtle">Judges and administrators only</span></div>
          <div class="answer-key-box">${detail.official_answer_key ? esc(detail.official_answer_key) : "No answer key summary was recorded for this challenge."}</div>
          ${detail.hints && detail.hints.length ? `<details class="hints-box"><summary><i data-lucide="lightbulb"></i>Hints shown to participants (${detail.hints.length})</summary><ul>${detail.hints.map((hint) => `<li>${esc(hint)}</li>`).join("")}</ul></details>` : ""}
        </div>
      </section>`;

      const submissionCard = `<section class="card">
        <div class="card-head">
          <div><h2>Participant submission</h2><p>${esc(detail.participant_code)} · ${esc(detail.participant_name)} · ${esc(detail.college)}</p></div>
          <div class="head-actions">${badge(detail.status)}${detail.finalized ? badge("active", "Finalized") : ""}</div>
        </div>
        <div class="card-body">
          <div class="detail-grid mb-3">
            <div class="detail-fact"><div class="k">Participant</div><div class="v"><span class="mono" style="color:var(--accent);font-weight:600;">${esc(detail.participant_code)}</span><br><span class="muted">${esc(detail.participant_name)}</span></div></div>
            <div class="detail-fact"><div class="k">Submitted</div><div class="v">${esc(fmtDate(detail.submitted_at))}<br><span class="muted">Attempt #${esc(detail.attempt_number)} · server time</span></div></div>
            <div class="detail-fact"><div class="k">Coordinates</div><div class="v">${detail.latitude !== null && detail.longitude !== null ? `${esc(detail.latitude)}, ${esc(detail.longitude)}` : '<span class="muted">Not provided</span>'}</div></div>
            <div class="detail-fact"><div class="k">Finalized</div><div class="v">${detail.finalized_at ? esc(fmtDate(detail.finalized_at)) : '<span class="muted">Not finalized</span>'}</div></div>
          </div>
          ${detail.status === "rejected" && detail.rejected_reason ? `<div class="alert alert-error mb-3"><i data-lucide="ban"></i><span><strong>Rejected by administrator:</strong> ${esc(detail.rejected_reason)}</span></div>` : ""}
          <div class="detail-block">
            <div class="detail-block-head"><span class="detail-block-title">Participant answers</span><span class="muted text-xs">Compare with the official answers shown under each response</span></div>
            <div class="stack" style="gap:10px;">${answerBlocksHTML(detail.answers)}</div>
          </div>
        </div>
      </section>`;

      const evidenceCard = `<section class="card">
        <div class="card-head">
          <div><h2>Evidence &amp; methodology</h2><p>Links open in a new browser tab. The platform never fetches participant URLs.</p></div>
          <div class="head-actions"><span class="badge badge-neutral"><i data-lucide="link-2"></i>${esc((detail.evidence || []).length)} source${(detail.evidence || []).length === 1 ? "" : "s"}</span></div>
        </div>
        <div class="card-body">
          ${evidenceBlocksHTML(detail.evidence)}
          <div class="divider"></div>
          <div class="detail-block-head"><span class="detail-block-title">Investigation methodology</span></div>
          <div class="pre-wrap" style="font-size:.86rem;color:#cbd5e1;line-height:1.7;">${esc(detail.methodology)}</div>
        </div>
      </section>`;

      const rightCard = `<section class="card" id="evaluation-card">
        <div class="card-head">
          <div><h2>Your evaluation</h2><p>${my ? `Last updated ${esc(fmtDate(my.updated_at))}` : "No evaluation recorded by you yet."}</p></div>
          <div class="head-actions">${evalBadge(my ? my.status : null)}${my && my.is_final ? badge("active", "Counting") : ""}</div>
        </div>
        <div class="card-body">
          ${canEvaluate ? rubricFormHTML(detail) : `<div class="mini-note warn"><i data-lucide="ban"></i><span><strong>Evaluation is locked.</strong> This submission was rejected by an administrator. Ask them to reopen it before evaluating.</span></div>`}
        </div>
      </section>`;

      const guideCard = `<section class="card">
        <div class="card-head"><div><h2>Marking guidance</h2><p>Keep your evaluation consistent and defensible.</p></div></div>
        <div class="card-body">
          <div class="stack" style="gap:10px;">
            ${my && my.status === "completed" ? `<div class="mini-note"><i data-lucide="history"></i><span><strong>Revision history is kept.</strong> Every change to a saved evaluation is written to the audit log with old and new marks, and the administrator can see when it was last updated.</span></div>` : ""}
            <div class="mini-note"><i data-lucide="list-checks"></i><span><strong>Partial marks are allowed.</strong> Award what the attempt deserves on each criterion, from 0 up to the criterion maximum. The total cannot exceed ${esc(detail.max_marks)} marks.</span></div>
            <div class="mini-note"><i data-lucide="save"></i><span><strong>Draft vs complete.</strong> A draft is private working state. Only a completed evaluation can be finalized by an administrator.</span></div>
            <div class="mini-note"><i data-lucide="link-2"></i><span><strong>Check evidence directly.</strong> Open the source links in your browser, confirm they support the answer, and compare the methodology with how the location could realistically be verified.</span></div>
            <div class="mini-note"><i data-lucide="shield-alert"></i><span><strong>Stay objective.</strong> Evaluate only what is in the submission. Do not use knowledge of the participant's identity or other judges' marks.</span></div>
          </div>
        </div>
      </section>`;

      root.innerHTML = `
        <div class="page-heading">
          <div>
            <span class="eyebrow">Review submission</span>
            <h1>${esc(detail.challenge_title)} · Attempt ${esc(detail.attempt_number)}</h1>
            <p>${esc(detail.participant_code)} · ${esc(detail.participant_name)} · ${esc(detail.college)} · Submitted ${esc(fmtDate(detail.submitted_at))}</p>
          </div>
          <div class="page-actions">
            <a class="btn btn-secondary" href="/judge/submissions.html"><i data-lucide="arrow-left"></i>Assigned submissions</a>
            <a class="btn btn-secondary" href="/judge/history.html"><i data-lucide="history"></i>Evaluation history</a>
          </div>
        </div>
        <div class="evaluation-layout">
          <div class="stack">${challengeCard}${submissionCard}${evidenceCard}</div>
          <div class="evaluation-right">${rightCard}${guideCard}</div>
        </div>`;
      icons();

      if (canEvaluate && my !== null && my !== undefined) {
        // nothing else; form binding happens in bindForm
      }
      if (canEvaluate) bindForm();
    }

    function bindForm() {
      const form = root.querySelector("#evaluation-form");
      if (!form) return;
      const alertBox = root.querySelector("#evaluation-alert");
      const alertGuard = alertBox || (() => null);
      const totalBar = root.querySelector("#eval-total-bar");
      const totalEl = root.querySelector("#eval-total");
      const rows = Array.from(form.querySelectorAll(".rubric-item"));
      const comments = form.querySelector("#eval-comments");
      const suspiciousBox = form.querySelector("#suspicious-box");
      const suspiciousCheck = form.querySelector("#eval-suspicious");
      const suspiciousWrap = form.querySelector("#suspicious-reason-wrap");
      const suspiciousReason = form.querySelector("#eval-suspicious-reason");
      const saveButtons = Array.from(form.querySelectorAll("[data-eval-save]"));
      const maxMarks = Number(detailData.max_marks) || 0;

      function recalc() {
        let total = 0;
        let invalid = false;
        rows.forEach((row) => {
          const input = row.querySelector(".rubric-score");
          const max = Number(row.dataset.max) || 0;
          const raw = input.value.trim();
          const value = raw === "" ? 0 : Number(raw);
          const bad = !Number.isFinite(value) || value < 0 || value > max;
          if (raw !== "" && bad) invalid = true;
          input.style.borderColor = raw !== "" && bad ? "var(--danger, #ef4444)" : "";
          input.setAttribute("aria-invalid", raw !== "" && bad ? "true" : "false");
          const safe = Number.isFinite(value) ? Math.max(0, Math.min(value, max)) : 0;
          total += safe;
          const pct = max > 0 ? Math.max(0, Math.min(100, (safe / max) * 100)) : 0;
          row.querySelector(".progress-fill").style.width = `${pct}%`;
        });
        total = Math.round(total * 100) / 100;
        totalEl.innerHTML = `${esc(fmtNumber(total))} <small>/ ${esc(maxMarks)}</small>`;
        totalBar.classList.toggle("over", total > maxMarks || invalid);
      }

      form.querySelectorAll(".rubric-score").forEach((input) => {
        input.addEventListener("input", recalc);
        input.addEventListener("blur", () => {
          const row = input.closest(".rubric-item");
          const max = Number(row.dataset.max) || 0;
          if (input.value.trim() === "") return;
          const value = Number(input.value);
          if (Number.isFinite(value) && value >= 0 && value <= max) {
            input.value = String(Math.round(value * 100) / 100);
          }
          recalc();
        });
      });

      suspiciousCheck.addEventListener("change", () => {
        suspiciousWrap.classList.toggle("hidden", !suspiciousCheck.checked);
        suspiciousBox.classList.toggle("flagged", suspiciousCheck.checked);
        if (suspiciousCheck.checked) window.setTimeout(() => suspiciousReason.focus(), 30);
      });

      recalc();

      async function save(complete, button) {
        showFormAlert(alertGuard, "");
        const scores = {};
        let problem = "";
        let total = 0;
        rows.forEach((row) => {
          const input = row.querySelector(".rubric-score");
          const label = row.dataset.label || "Criterion";
          const max = Number(row.dataset.max) || 0;
          const raw = input.value.trim();
          const value = raw === "" ? NaN : Number(raw);
          if (!raw || !Number.isFinite(value)) {
            problem = problem || `Enter marks for '${label}' between 0 and ${max}.`;
            return;
          }
          if (value < 0 || value > max) {
            problem = problem || `'${label}' must be between 0 and ${max} marks.`;
            return;
          }
          const rounded = Math.round(value * 100) / 100;
          scores[row.dataset.key] = rounded;
          total += rounded;
        });
        if (!problem) {
          total = Math.round(total * 100) / 100;
          if (total > maxMarks) problem = `Total marks (${total}) cannot exceed the challenge maximum (${maxMarks}).`;
        }
        const suspicious = suspiciousCheck.checked;
        const reason = suspiciousReason.value.trim();
        if (!problem && suspicious && reason.length < 3) problem = "Provide a short reason (at least 3 characters) when flagging the submission as suspicious.";
        if (problem) {
          showFormAlert(alertGuard, problem, "error");
          alertBox?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          return;
        }
        const payload = {
          criteria_scores: scores,
          comments: comments.value.trim(),
          complete: Boolean(complete),
          is_suspicious: suspicious,
          suspicious_reason: suspicious ? reason : null
        };
        const my = detailData.my_evaluation;
        saveButtons.forEach((b) => { b.disabled = true; });
        setBusy(button, true, "Saving…");
        try {
          if (my) {
            await POA.api.patch(`/judge/evaluations/${my.id}`, payload);
          } else {
            await POA.api.post("/judge/evaluations", Object.assign({ submission_id: detailData.id }, payload));
          }
          let message = "Draft evaluation saved. It is not counted until you mark it complete and an administrator finalizes it.";
          if (complete) {
            if (my && my.status === "completed") message = my.is_final ? "Evaluation updated. The finalized score was recalculated." : "Evaluation changes saved.";
            else message = "Evaluation saved and marked complete. An administrator can now finalize it.";
          }
          toast(message, "success");
          await load(false);
        } catch (error) {
          showFormAlert(alertGuard, error.message, "error");
          alertBox?.scrollIntoView({ behavior: "smooth", block: "nearest" });
          saveButtons.forEach((b) => { b.disabled = false; });
          setBusy(button, false);
        }
      }

      saveButtons.forEach((button) => {
        button.addEventListener("click", () => save(button.dataset.evalSave === "complete", button));
      });
    }

    async function load(showLoader) {
      if (showLoader) root.innerHTML = loadingHTML("Loading submission for review…");
      let detail;
      try {
        detail = await POA.api.get(`/judge/submissions/${encodeURIComponent(submissionId)}`);
      } catch (error) {
        root.innerHTML = `<div class="card">${errorBlock(error.message, "Retry")}</div>
          <div style="margin-top:14px;"><a class="btn btn-secondary" href="/judge/submissions.html"><i data-lucide="arrow-left"></i>Back to assigned submissions</a></div>`;
        icons();
        bindRetry(root, () => load(true));
        return;
      }
      detailData = detail;
      render(detail);
    }

    await load(true);
  }

  // ======================================================================
  // Evaluation history
  // ======================================================================
  async function initHistory() {
    const table = document.getElementById("judge-history-table");
    const pagination = document.getElementById("judge-history-pagination");
    const state = { page: 1, page_size: 15 };

    async function load() {
      table.innerHTML = loadingHTML("Loading your evaluation history…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      let data;
      try {
        data = await POA.api.get(`/judge/evaluations?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; icons(); bindRetry(table, load); return;
      }
      if (!data.items.length) {
        table.innerHTML = emptyState({
          icon: "history",
          title: "No evaluations yet",
          text: "Evaluations you save as draft or mark complete appear here with their latest status.",
          action: '<a class="btn btn-primary" href="/judge/submissions.html"><i data-lucide="inbox"></i>Open review queue</a>'
        });
        icons();
      } else {
        table.innerHTML = `<table class="data-table" style="min-width:900px;">
          <thead><tr><th>Participant</th><th>Challenge</th><th>Attempt</th><th class="text-right">My score</th><th>Evaluation status</th><th>Finalized</th><th>Last updated</th><th class="text-right">Action</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            <td><span class="cell-primary mono" style="color:var(--accent);">${esc(item.participant_code)}</span><span class="cell-sub">${esc(item.participant_name)}</span></td>
            <td>${esc(item.challenge_title)}</td>
            <td class="mono">#${esc(item.attempt_number)}</td>
            <td class="text-right mono"><strong>${esc(fmtNumber(item.total_score))}</strong></td>
            <td>${evalBadge(item.status)}${item.is_suspicious ? ` ${badge("suspicious", "Flagged")}` : ""}</td>
            <td>${item.is_final ? badge("active", "Counting") : '<span class="muted text-sm">—</span>'}</td>
            <td class="nowrap">${esc(fmtDate(item.updated_at))}</td>
            <td class="text-right"><a class="btn btn-secondary btn-sm" href="/judge/evaluation.html?id=${encodeURIComponent(item.submission_id)}"><i data-lucide="pencil"></i>${item.status === "completed" ? "Revise" : "Continue"}</a></td>
          </tr>`).join("")}</tbody>
        </table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
    }
    await load();
  }

  // ======================================================================
  // Dispatch
  // ======================================================================
  (async function start() {
    try {
      await POA.shell.init();
    } catch (error) {
      return;
    }
    const page = document.body.dataset.page;
    try {
      switch (page) {
        case "dashboard": await initDashboard(); break;
        case "submissions": await initSubmissions(); break;
        case "evaluation": await initEvaluation(); break;
        case "history": await initHistory(); break;
        default: break;
      }
    } catch (error) {
      toast(error.message || "The page could not be loaded.", "error");
    }
  })();
})();
