/* global window, document, URL, FormData */
(function () {
  "use strict";
  const POA = window.POA;
  const U = POA.ui;
  const { esc, icons, toast, openModal, setBusy, showFormAlert, loadingHTML, emptyState, errorBlock, badge, diffBadge, fmtDate, fmtNumber, fmtClock, statCard, humanizeKey, externalLink, startCountdown, debounce, queryParam } = U;

  const CRITERIA_LABELS = {
    correct_identification: "Correct identification",
    geographical_accuracy: "Geographical accuracy",
    evidence_verification: "Evidence verification",
    investigation_methodology: "Investigation methodology",
    time_management: "Time management",
    submission_quality: "Submission quality"
  };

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

  function evalBadge(statusText) {
    const map = {
      "Evaluated": "evaluated",
      "Rejected": "rejected",
      "Under Review": "under_review",
      "Awaiting Review": "submitted",
      "In Review": "under_review",
      "Not attempted": "neutral"
    };
    const key = map[statusText] || "neutral";
    return badge(key, statusText || "Not attempted");
  }

  function timerClass(status) {
    if (status === "paused") return "paused";
    if (status === "completed") return "ended";
    return "";
  }

  function timerLabel(status) {
    if (status === "live") return "Time remaining";
    if (status === "paused") return "Timer frozen — competition paused";
    if (status === "completed") return "Competition ended";
    if (status === "ready") return "Ready — countdown starts when the organizer begins";
    return "Countdown starts when the organizer begins";
  }

  function lockMessage(status) {
    if (status === "paused") return "The competition is paused. The timer and submissions resume when the organizer resumes the event. You can keep inspecting the photograph.";
    if (status === "completed") return "The competition has ended. You can still inspect the photograph and review your earlier attempts.";
    if (status === "draft" || status === "ready") return "The competition has not started yet. Submissions open when the organizer starts the event.";
    return "The submission deadline has passed. New attempts are not accepted.";
  }

  function participantChallengeCard(item, compStatus) {
    const started = ["live", "paused", "completed"].includes(compStatus);
    const scoreLine = item.score_released && item.best_score !== null && item.best_score !== undefined
      ? `<span class="score">Best score ${esc(fmtNumber(item.best_score))} / ${esc(item.max_marks)}</span>`
      : `<span>${esc(item.attempt_count)} attempt${item.attempt_count === 1 ? "" : "s"}</span>`;
    return `<article class="card challenge-card">
      <div class="challenge-thumb">
        ${item.image_url ? `<img src="${esc(item.image_url)}" alt="Photograph for ${esc(item.title)}" loading="lazy">` : `<div class="thumb-placeholder"><i data-lucide="image-off"></i></div>`}
        <div class="thumb-badges">${diffBadge(item.difficulty)}${evalBadge(item.evaluation_status)}</div>
      </div>
      <div class="challenge-card-body">
        <div class="eyebrow">${esc(item.category_label || U.categoryLabel(item.category))} · ${esc(item.max_marks)} marks</div>
        <h3>${esc(item.title)}</h3>
        <p class="challenge-desc">${esc(item.description)}</p>
        <div class="challenge-card-foot">
          ${scoreLine}
          ${started
            ? `<a href="/participant/challenge-view.html?id=${esc(item.id)}">Open workspace<i data-lucide="arrow-right"></i></a>`
            : '<span class="badge badge-neutral"><i data-lucide="lock"></i>Opens at start</span>'}
        </div>
      </div>
    </article>`;
  }

  function attemptRowsHTML(submissions, showScore) {
    if (!submissions.length) return '<p class="muted text-sm">No attempts submitted yet.</p>';
    return `<div class="attempt-list">${submissions.map((item) => `<div class="attempt-card">
      <div class="attempt-main">
        <div class="attempt-num">#${esc(item.attempt_number)}</div>
        <div><div class="attempt-title">Attempt ${esc(item.attempt_number)}</div><div class="attempt-sub">${esc(fmtDate(item.submitted_at))}</div></div>
        ${badge(item.status)}
      </div>
      <div class="attempt-side">
        ${showScore && item.score_released && item.final_score !== null && item.final_score !== undefined ? `<span class="attempt-score">${esc(fmtNumber(item.final_score))} / ${esc(item.max_marks)}</span>` : ""}
        <button type="button" class="btn btn-secondary btn-sm" data-view-attempt="${esc(item.id)}"><i data-lucide="eye"></i>View</button>
      </div>
    </div>`).join("")}</div>`;
  }

  // ======================================================================
  // Participant submission detail modal
  // ======================================================================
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

  function participantSubmissionHTML(detail) {
    const answers = (detail.answers || []).length
      ? detail.answers.map((answer) => `<div class="answer-item">
          <div class="answer-prompt">${esc(answer.question_prompt)}</div>
          <div class="answer-given">${esc(answer.answer_text || "No answer provided.")}</div>
        </div>`).join("")
      : '<p class="muted text-sm">No answers were recorded.</p>';
    let evaluationHTML;
    if (detail.score_released) {
      const criteria = detail.criteria_scores
        ? Object.entries(detail.criteria_scores).map(([key, value]) => `<div class="criteria-line"><span>${esc(CRITERIA_LABELS[key] || humanizeKey(key))}</span><span class="mark">${esc(fmtNumber(value))}</span></div>`).join("")
        : "";
      evaluationHTML = `<div class="eval-card is-final">
        <div class="eval-card-head">
          <div><div class="cell-primary">Finalized evaluation</div><div class="meta-strip" style="margin:6px 0 0;">${badge("evaluated", "Score released")}</div></div>
          <div class="text-right"><div class="eval-score">${esc(fmtNumber(detail.final_score))} <small>/ ${esc(detail.max_marks)}</small></div><div class="cell-sub">Finalized ${esc(fmtDate(detail.finalized_at))}</div></div>
        </div>
        ${criteria ? `<div class="criteria-grid" style="grid-template-columns:1fr;">${criteria}</div>` : ""}
        ${detail.judge_comments ? `<div class="eval-comment">${esc(detail.judge_comments)}</div>` : ""}
      </div>`;
    } else {
      evaluationHTML = `<div class="mini-note ${["rejected", "under_review"].includes(detail.status) ? "warn" : ""}"><i data-lucide="${detail.status === "rejected" ? "ban" : "lock"}"></i><span>${detail.status === "rejected" ? "This attempt was rejected by the organizer and is not counted toward your score. You can still submit new attempts while the competition is open." : "Marks and judge comments appear here after an administrator finalizes the evaluation and releases results."}</span></div>`;
    }
    return `
      <div class="meta-strip">${badge(detail.status)}${detail.score_released ? badge("evaluated", "Score released") : ""}<span class="muted text-xs">Submitted ${esc(fmtDate(detail.submitted_at))} · server time</span></div>
      <div class="detail-grid mb-3">
        <div class="detail-fact"><div class="k">Challenge</div><div class="v">${esc(detail.challenge_title)}<br><span class="muted">Attempt #${esc(detail.attempt_number)} · ${esc(detail.max_marks)} marks</span></div></div>
        <div class="detail-fact"><div class="k">Your coordinates</div><div class="v">${detail.latitude !== null && detail.longitude !== null ? `${esc(detail.latitude)}, ${esc(detail.longitude)}` : '<span class="muted">Not provided</span>'}</div></div>
      </div>
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Your answers</span></div>
        <div class="stack" style="gap:10px;">${answers}</div>
      </div>
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Evidence links</span><span class="muted text-xs">Stored as submitted · never fetched by the server</span></div>
        ${evidenceBlocksHTML(detail.evidence)}
      </div>
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Investigation methodology</span></div>
        <div class="pre-wrap" style="font-size:.86rem;color:#cbd5e1;">${esc(detail.methodology)}</div>
      </div>
      <div class="form-section-title"><span>Evaluation</span><span class="subtle">${detail.score_released ? "Released by the organizer" : "Not released yet"}</span></div>
      ${evaluationHTML}`;
  }

  async function openParticipantSubmissionModal(id, onChanged) {
    let detail;
    try {
      detail = await POA.api.get(`/participant/submissions/${id}`);
    } catch (error) {
      toast(error.message, "error");
      return;
    }
    const layer = openModal({
      size: "lg",
      eyebrow: "Your attempt",
      title: `${detail.challenge_title} · Attempt ${detail.attempt_number}`,
      subtitle: "Submitted attempts are stored unchanged. This view shows exactly what the judges received.",
      content: participantSubmissionHTML(detail),
      footer: `<span class="left muted text-xs">${detail.finalized_at ? `Finalized ${esc(fmtDate(detail.finalized_at))}` : "Not finalized"}</span><button type="button" class="btn btn-secondary" data-modal-close>Close</button>`
    });
    icons();
    layer.querySelector("[data-modal-close]")?.addEventListener("click", () => layer.close());
    // The evaluation block is part of the modal; the callback lets the parent refresh after closing.
    layer._onClose = () => { if (typeof onChanged === "function") onChanged(); };
  }

  // ======================================================================
  // Dashboard
  // ======================================================================
  async function initDashboard() {
    const container = document.getElementById("participant-dashboard");
    const welcome = document.getElementById("participant-welcome");
    const welcomeSub = document.getElementById("participant-welcome-sub");
    let stopTimer = () => {};

    function render(data) {
      stopTimer();
      const comp = data.competition;
      const started = ["live", "paused", "completed"].includes(comp.status);
      const firstName = (data.full_name || "investigator").trim().split(/\s+/)[0];
      if (welcome) welcome.textContent = `Welcome, ${firstName}.`;
      if (welcomeSub) welcomeSub.textContent = `Participant ${data.participant_code} · ${data.college} · ${STATE_TEXT[comp.status] || comp.status}`;

      const heroTitle = comp.status === "draft" || comp.status === "ready" ? (comp.name || "PHOTO OSINT ARENA") : comp.name;
      const heroDesc = comp.status === "draft" || comp.status === "ready"
        ? "The organizer is preparing the arena. Published challenges unlock automatically when the competition starts. Keep this page open — the countdown runs on the server, not on your browser clock."
        : comp.status === "paused"
          ? "The competition is paused. The timer is frozen at its current value and submissions are temporarily blocked. Use this time to review the photographs already released."
          : comp.status === "completed"
            ? "The competition has ended. New submissions are no longer accepted. You can keep reviewing challenge material and your own attempts."
            : (comp.description || "Investigate every photograph, document your evidence and submit your best findings before the timer expires.");

      const scorePanel = data.results_visible
        ? `<div class="participant-score-row">
            <div>
              <div class="score-big">${esc(fmtNumber(data.total_score))}<small> / ${esc(fmtNumber(data.max_available))}</small></div>
              <div class="score-caption">Your personal total · ${esc(fmtNumber(data.percentage))}%</div>
            </div>
            <div class="score-ring" style="--pct:${Math.max(0, Math.min(100, Number(data.percentage) || 0))};" aria-label="Score percentage"><span>${esc(fmtNumber(data.percentage))}%</span></div>
          </div>
          <a class="btn btn-secondary btn-sm" href="/participant/results.html" style="align-self:flex-start;"><i data-lucide="award"></i>Open my results</a>`
        : `<div class="mini-note"><i data-lucide="lock"></i><span><strong>Scores are not released yet.</strong> Your personal total and judge feedback will appear here only after the organizer releases results. The global leaderboard always stays private to organizers.</span></div>`;

      const instructionsHTML = comp.instructions || comp.rules ? `<div class="grid-2" style="margin-bottom:20px;">
          ${comp.instructions ? `<section class="card"><div class="card-head"><div><h2>Competition instructions</h2><p>How the session runs.</p></div></div><div class="card-body"><div class="pre-wrap" style="font-size:.87rem;color:#c3d0e2;line-height:1.7;">${esc(comp.instructions)}</div></div></section>` : ""}
          ${comp.rules ? `<section class="card"><div class="card-head"><div><h2>General rules</h2><p>Fair play and evidence standards.</p></div></div><div class="card-body"><div class="pre-wrap" style="font-size:.87rem;color:#c3d0e2;line-height:1.7;">${esc(comp.rules)}</div></div></section>` : ""}
        </div>` : "";

      const challenges = data.challenges || [];
      const challengeSection = challenges.length
        ? `<div class="participant-challenge-grid">${challenges.slice(0, 6).map((item) => participantChallengeCard(item, comp.status)).join("")}</div>`
        : emptyState({
            icon: "images",
            title: started ? "No published challenges are available" : "Challenges unlock when the competition starts",
            text: started ? "The organizer has not published any challenges yet. Check back soon — the page refreshes when you reload." : "You can preview the event details here. Published challenges appear the moment the organizer starts the session."
          });

      const recent = data.recent_submissions || [];
      const recentHTML = recent.length
        ? `<div class="table-wrap"><table class="data-table">
            <thead><tr><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Status</th><th>Score</th><th></th></tr></thead>
            <tbody>${recent.map((item) => `<tr>
              <td><span class="cell-primary">${esc(item.challenge_title)}</span></td>
              <td class="mono">#${esc(item.attempt_number)}</td>
              <td class="nowrap">${esc(fmtDate(item.submitted_at))}</td>
              <td>${badge(item.status)}</td>
              <td>${item.score_released && item.final_score !== null && item.final_score !== undefined ? `<strong class="mono">${esc(fmtNumber(item.final_score))} / ${esc(item.max_marks)}</strong>` : `<span class="muted">${item.score_released ? "—" : "Pending"}</span>`}</td>
              <td class="text-right"><button type="button" class="btn btn-secondary btn-sm" data-view-attempt="${esc(item.id)}"><i data-lucide="eye"></i>View</button></td>
            </tr>`).join("")}</tbody>
          </table></div>`
        : emptyState({ icon: "file-text", title: "No attempts yet", text: started ? "Pick a challenge, study the photograph and submit your first findings. You can submit multiple attempts." : "Once the competition starts, your submissions and their evaluation status will appear here." });

      container.innerHTML = `
        <div class="participant-hero">
          <section class="card competition-hero">
            <div class="competition-hero-head">
              <div>
                <span class="eyebrow">Competition session</span>
                <h2>${esc(heroTitle)}</h2>
                <p class="hero-desc">${esc(heroDesc)}</p>
              </div>
              ${badge(comp.status, comp.status === "live" ? "Live now" : undefined)}
            </div>
            <div class="timer-panel">
              <div>
                <div class="timer-label"><i data-lucide="timer"></i><span>${esc(timerLabel(comp.status))}</span></div>
                <div class="timer-value ${timerClass(comp.status)}" id="p-dash-countdown">${esc(fmtClock(comp.remaining_seconds))}</div>
              </div>
              <div class="timer-side">
                <div>Session length: <strong>${esc(comp.duration_minutes)} minutes</strong></div>
                <div>Server time: <strong>${esc(fmtDate(comp.server_time))}</strong></div>
              </div>
            </div>
            <div class="hero-meta">
              <div class="meta-item"><div class="meta-label">Status</div><div class="meta-value">${esc(STATE_TEXT[comp.status] || humanizeKey(comp.status))}</div></div>
              <div class="meta-item"><div class="meta-label">Started</div><div class="meta-value">${comp.started_at ? esc(fmtDate(comp.started_at)) : "Not started"}</div></div>
              <div class="meta-item"><div class="meta-label">Deadline</div><div class="meta-value">${comp.ends_at ? esc(fmtDate(comp.ends_at)) : "Set when the competition starts"}</div></div>
              <div class="meta-item"><div class="meta-label">Submission window</div><div class="meta-value">${comp.can_submit ? "Open now" : "Closed"}</div></div>
            </div>
            <div class="hero-actions">
              ${started && challenges.length ? '<a class="btn btn-primary" href="/participant/challenges.html"><i data-lucide="scan-search"></i>Investigate challenges</a>' : ""}
              <a class="btn btn-secondary" href="/participant/submissions.html"><i data-lucide="file-text"></i>My submissions</a>
              ${data.results_visible ? '<a class="btn btn-secondary" href="/participant/results.html"><i data-lucide="award"></i>My results</a>' : ""}
            </div>
          </section>
          <aside class="card participant-id-card">
            <div>
              <div class="participant-id-label">Participant ID</div>
              <div class="participant-code">${esc(data.participant_code)}</div>
              <div class="college">${esc(data.full_name)} · ${esc(data.college)}</div>
            </div>
            ${scorePanel}
          </aside>
        </div>

        <div class="stats-grid">
          ${statCard({ icon: "images", label: "Available challenges", value: data.stats.available_challenges, meta: started ? "Published for this session" : "Unlock when the event starts", tone: "sky" })}
          ${statCard({ icon: "file-text", label: "Attempts submitted", value: data.stats.attempts_submitted, meta: "Every attempt is kept separately", tone: "emerald" })}
          ${statCard({ icon: "scan-search", label: "Challenges attempted", value: data.stats.challenges_attempted, meta: "Distinct challenges with at least one attempt", tone: "amber" })}
          ${statCard({ icon: "clock", label: "Awaiting evaluation", value: data.stats.pending_evaluations, meta: "Submitted or under review", tone: "rose" })}
        </div>

        ${instructionsHTML}

        <div class="section-title-row">
          <div><h2>Your challenges</h2><p>${started ? "All published challenges stay available for the whole session. There are no rounds." : "A preview of what will unlock at the start."}</p></div>
          <a href="/participant/challenges.html">All challenges<i data-lucide="arrow-right"></i></a>
        </div>
        <div style="margin-bottom:24px;">${challengeSection}</div>

        <section class="card table-card">
          <div class="card-head">
            <div><h2>Recent submissions</h2><p>Your latest attempts, recorded with server time.</p></div>
            <div class="head-actions"><a class="btn btn-ghost btn-sm" href="/participant/submissions.html">View all<i data-lucide="arrow-right"></i></a></div>
          </div>
          <div style="margin-top:12px;">${recentHTML}</div>
        </section>`;
      icons();

      const countdownEl = container.querySelector("#p-dash-countdown");
      stopTimer = startCountdown(countdownEl, {
        status: comp.status,
        timer_running: comp.timer_running,
        remaining_seconds: comp.remaining_seconds,
        onZero: () => window.setTimeout(() => load(false), 1500)
      });
      container.querySelectorAll("[data-view-attempt]").forEach((button) => {
        button.addEventListener("click", () => openParticipantSubmissionModal(button.dataset.viewAttempt));
      });
    }

    async function load(showLoader) {
      if (showLoader) container.innerHTML = loadingHTML("Loading your dashboard…");
      let data;
      try {
        data = await POA.api.get("/participant/dashboard");
      } catch (error) {
        container.innerHTML = errorBlock(error.message, "Retry");
        icons();
        bindRetry(container, () => load(true));
        return;
      }
      render(data);
    }
    await load(true);
  }

  // ======================================================================
  // Challenges list
  // ======================================================================
  async function initChallenges() {
    const notice = document.getElementById("participant-challenge-notice");
    const grid = document.getElementById("participant-challenges-grid");
    const searchInput = document.getElementById("p-challenge-search");
    const difficultySelect = document.getElementById("p-challenge-difficulty");
    let allItems = [];
    let competitionStatus = "draft";

    function applyFilters() {
      const term = (searchInput?.value || "").trim().toLowerCase();
      const difficulty = difficultySelect?.value || "";
      const filtered = allItems.filter((item) => {
        if (difficulty && item.difficulty !== difficulty) return false;
        if (!term) return true;
        const haystack = `${item.title} ${item.description} ${item.category_label || U.categoryLabel(item.category)}`.toLowerCase();
        return haystack.includes(term);
      });
      renderGrid(filtered);
    }

    function renderGrid(items) {
      if (!items.length) {
        const hasFilters = Boolean((searchInput?.value || "").trim() || difficultySelect?.value);
        grid.innerHTML = `<div class="card" style="grid-column:1/-1;">${emptyState({
          icon: "images",
          title: hasFilters ? "No challenges match these filters" : "No challenges available yet",
          text: hasFilters ? "Try a different keyword or difficulty level." : (["draft", "ready"].includes(competitionStatus) ? "The competition has not started. Published challenges appear here as soon as the organizer begins the session." : "The organizer has not published any challenges yet. Check back shortly.")
        })}</div>`;
        icons();
        return;
      }
      grid.innerHTML = items.map((item) => participantChallengeCard(item, competitionStatus)).join("");
      icons();
    }

    async function load() {
      grid.innerHTML = `<div class="card" style="grid-column:1/-1;">${loadingHTML("Loading challenges…")}</div>`;
      let data;
      try {
        data = await POA.api.get("/participant/challenges");
      } catch (error) {
        grid.innerHTML = `<div class="card" style="grid-column:1/-1;">${errorBlock(error.message, "Retry")}</div>`;
        icons();
        bindRetry(grid, load);
        return;
      }
      allItems = data.items || [];
      competitionStatus = data.competition_status;
      let noteHTML = "";
      if (competitionStatus === "draft" || competitionStatus === "ready") {
        noteHTML = `<div class="mini-note warn mb-3"><i data-lucide="lock"></i><span><strong>Competition not started.</strong> The organizer has not started the session yet. Challenges you see here unlock when the timer begins.</span></div>`;
      } else if (competitionStatus === "paused") {
        noteHTML = `<div class="mini-note warn mb-3"><i data-lucide="pause-circle"></i><span><strong>Competition paused.</strong> You can keep inspecting challenge photographs, but new submissions are blocked until the organizer resumes the timer.</span></div>`;
      } else if (competitionStatus === "completed") {
        noteHTML = `<div class="mini-note mb-3"><i data-lucide="flag"></i><span><strong>Competition ended.</strong> New submissions are not accepted. You can still review these challenges and your own attempts.</span></div>`;
      } else {
        noteHTML = `<div class="mini-note mb-3"><i data-lucide="info"></i><span><strong>${allItems.length} challenge${allItems.length === 1 ? "" : "s"} available.</strong> All published challenges stay open for the whole session. Submit as many attempts as you need — your highest valid evaluated attempt per challenge counts.</span></div>`;
      }
      if (notice) {
        notice.innerHTML = noteHTML;
        icons();
      }
      applyFilters();
    }

    searchInput?.addEventListener("input", debounce(applyFilters, 180));
    difficultySelect?.addEventListener("change", applyFilters);
    await load();
  }

  // ======================================================================
  // Challenge workspace
  // ======================================================================
  function setupImageViewer(root) {
    const img = root.querySelector("#challenge-image");
    if (!img) return;
    const zoomLabel = root.querySelector("#viewer-zoom-label");
    let zoom = 1;
    let panX = 0;
    let panY = 0;
    let dragging = false;
    let startX = 0;
    let startY = 0;
    let originX = 0;
    let originY = 0;

    function apply() {
      img.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
      if (zoomLabel) zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
    }
    function setZoom(next) {
      zoom = Math.min(8, Math.max(1, next));
      if (zoom === 1) { panX = 0; panY = 0; }
      apply();
    }
    function reset() { zoom = 1; panX = 0; panY = 0; apply(); }

    root.querySelectorAll("[data-viewer]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        const action = button.dataset.viewer;
        if (action === "zoom-in") setZoom(zoom * 1.35);
        else if (action === "zoom-out") setZoom(zoom / 1.35);
        else if (action === "reset") reset();
        else if (action === "fullscreen") {
          if (document.fullscreenElement === root) {
            document.exitFullscreen?.().catch(() => {});
          } else if (typeof root.requestFullscreen === "function") {
            root.requestFullscreen().catch(() => toast("Full screen is not available in this browser.", "info"));
          } else {
            toast("Full screen is not available in this browser. Use your browser zoom instead.", "info");
          }
        }
      });
    });

    root.addEventListener("wheel", (event) => {
      event.preventDefault();
      setZoom(zoom * (event.deltaY < 0 ? 1.15 : 1 / 1.15));
    }, { passive: false });

    root.addEventListener("pointerdown", (event) => {
      if (event.target.closest(".viewer-toolbar") || zoom <= 1) return;
      dragging = true;
      startX = event.clientX;
      startY = event.clientY;
      originX = panX;
      originY = panY;
      root.classList.add("dragging");
      try { root.setPointerCapture(event.pointerId); } catch (error) { /* ignore */ }
    });
    root.addEventListener("pointermove", (event) => {
      if (!dragging) return;
      panX = originX + (event.clientX - startX);
      panY = originY + (event.clientY - startY);
      apply();
    });
    const endDrag = () => { dragging = false; root.classList.remove("dragging"); };
    root.addEventListener("pointerup", endDrag);
    root.addEventListener("pointercancel", endDrag);
    root.addEventListener("dblclick", (event) => {
      if (event.target.closest(".viewer-toolbar")) return;
      if (zoom > 1) reset(); else setZoom(2);
    });
    root.addEventListener("keydown", (event) => {
      if (event.key === "+" || event.key === "=") { event.preventDefault(); setZoom(zoom * 1.25); }
      else if (event.key === "-" || event.key === "_") { event.preventDefault(); setZoom(zoom / 1.25); }
      else if (event.key === "0") { event.preventDefault(); reset(); }
    });
    img.addEventListener("error", () => {
      toast("The challenge image could not be loaded. Reload the page to request a fresh secure link.", "error");
    });
    apply();
  }

  function isValidEvidenceUrl(value) {
    if (!value || /\s/.test(value)) return false;
    try {
      const url = new URL(value);
      return (url.protocol === "http:" || url.protocol === "https:") && url.hostname.includes(".");
    } catch (error) {
      return false;
    }
  }

  async function initChallengeView() {
    const root = document.getElementById("challenge-view-root");
    const challengeId = queryParam("id");
    let stopTimer = () => {};
    let detailData = null;
    let attemptsData = [];
    let successMessage = "";

    if (!challengeId) {
      root.innerHTML = `<div class="card">${errorBlock("No challenge was selected. Choose a challenge from the library to open its workspace.", "Back to challenges")}</div>`;
      root.querySelector("[data-retry-load]")?.addEventListener("click", () => window.location.replace("/participant/challenges.html"));
      icons();
      return;
    }

    function questionOptionsHTML(selectedId) {
      return `<option value="">General evidence (not tied to a question)</option>${(detailData.questions || []).map((q, index) => `<option value="${esc(q.id)}" ${selectedId === q.id ? "selected" : ""}>Question ${index + 1}: ${esc(q.prompt.length > 60 ? `${q.prompt.slice(0, 57)}…` : q.prompt)}</option>`).join("")}`;
    }

    function evidenceRowHTML() {
      return `<div class="evidence-row">
        <div class="evidence-row-head"><span class="ev-num">Evidence</span><button type="button" class="evidence-remove" data-remove-evidence><i data-lucide="trash-2"></i>Remove</button></div>
        <div class="form-grid cols-2">
          <div><label>Source URL <span class="required-star">*</span></label><input class="ev-url" type="url" maxlength="2048" placeholder="https://…" autocomplete="off" spellcheck="false"></div>
          <div><label>Source description <span class="required-star">*</span></label><input class="ev-desc" type="text" maxlength="300" placeholder="What does this source show or prove?" autocomplete="off"></div>
          <div><label>Related question <span class="optional-tag">Optional</span></label><select class="ev-question">${questionOptionsHTML("")}</select></div>
          <div><label>Evidence notes <span class="optional-tag">Optional</span></label><input class="ev-notes" type="text" maxlength="1000" placeholder="Short note for the judge" autocomplete="off"></div>
        </div>
      </div>`;
    }

    function questionFieldHTML(question, index) {
      const id = `q-${question.id}`;
      const common = `id="${esc(id)}" class="q-input" data-question-id="${esc(question.id)}" data-required="${question.required ? "true" : "false"}"`;
      let field;
      if (question.question_type === "textarea") field = `<textarea ${common} rows="3" maxlength="5000" placeholder="Write your answer"></textarea>`;
      else if (question.question_type === "url") field = `<input ${common} type="url" maxlength="2048" placeholder="https://…" autocomplete="off" spellcheck="false">`;
      else if (question.question_type === "number") field = `<input ${common} type="number" step="any" placeholder="Enter a number">`;
      else field = `<input ${common} type="text" maxlength="5000" placeholder="Type your answer" autocomplete="off">`;
      return `<div class="question-field">
        <label class="question-label" for="${esc(id)}"><span class="question-index">${index + 1}</span><span>${esc(question.prompt)} ${question.required ? '<span class="required-star">*</span>' : '<span class="optional-tag">Optional</span>'}</span></label>
        ${field}
      </div>`;
    }

    function render() {
      stopTimer();
      const detail = detailData;
      const compStatus = detail.competition_status;
      const nextAttempt = attemptsData.length + 1;
      const sortedAttempts = attemptsData.slice().sort((a, b) => a.attempt_number - b.attempt_number);

      let timerHTML = "";
      if (["live", "paused", "completed"].includes(compStatus)) {
        timerHTML = `<div class="card timer-panel" style="margin-bottom:20px;">
          <div>
            <div class="timer-label"><i data-lucide="timer"></i><span>${esc(timerLabel(compStatus))}</span></div>
            <div class="timer-value ${timerClass(compStatus)}" id="challenge-countdown">${esc(fmtClock(detail.remaining_seconds))}</div>
          </div>
          <div class="timer-side">
            <div>Status: <strong>${esc(STATE_TEXT[compStatus] || humanizeKey(compStatus))}</strong></div>
            <div>${detail.can_submit ? "Submissions are open" : "Submissions are locked"}</div>
          </div>
        </div>`;
      }

      const viewer = detail.image_url
        ? `<div class="image-viewer" id="challenge-viewer" tabindex="0" aria-label="Challenge image viewer. Use the toolbar or scroll to zoom. Drag to pan while zoomed.">
            <img id="challenge-image" src="${esc(detail.image_url)}" alt="Challenge photograph for ${esc(detail.title)}" draggable="false">
            <div class="viewer-toolbar" role="toolbar" aria-label="Image zoom controls">
              <button type="button" data-viewer="zoom-out" title="Zoom out" aria-label="Zoom out"><i data-lucide="zoom-out"></i></button>
              <button type="button" data-viewer="reset" title="Reset view" aria-label="Reset zoom and pan"><i data-lucide="rotate-ccw"></i></button>
              <button type="button" data-viewer="zoom-in" title="Zoom in" aria-label="Zoom in"><i data-lucide="zoom-in"></i></button>
              <button type="button" data-viewer="fullscreen" title="Full screen" aria-label="Toggle full screen"><i data-lucide="maximize"></i></button>
            </div>
            <span class="viewer-zoom-label" id="viewer-zoom-label">100%</span>
          </div>
          <div class="viewer-help"><i data-lucide="mouse-pointer-click"></i><span>Scroll or use the toolbar to zoom. Drag to pan. Double-click to reset. Fine details matter — read signs, architecture, reflections and text.</span></div>`
        : `<div class="image-placeholder" style="margin:16px;"><i data-lucide="image-off"></i><span>The challenge image is temporarily unavailable. Reload the page in a moment.</span></div>`;

      let formHTML;
      if (detail.can_submit) {
        formHTML = `<div id="submission-form-alert" class="alert" role="alert" hidden></div>
          ${successMessage ? `<div class="alert alert-success" role="status"><i data-lucide="check-circle-2"></i><span>${esc(successMessage)}</span></div>` : ""}
          <form id="submission-form" class="form-grid" novalidate>
            <div>
              <div class="form-section-title" style="margin-top:0;padding-top:0;border-top:0;"><span>Investigation questions</span><span class="subtle">Answers are visible to judges only</span></div>
              ${(detail.questions || []).map(questionFieldHTML).join("") || '<p class="muted text-sm">This challenge has no questions. Add coordinates, evidence and methodology below.</p>'}
            </div>

            <div>
              <div class="form-section-title"><span>Geographical coordinates</span><span class="subtle">Optional · decimal degrees</span></div>
              <div class="coord-grid">
                <div><label for="sub-latitude">Latitude</label><input id="sub-latitude" type="number" step="any" min="-90" max="90" inputmode="decimal" placeholder="e.g. 28.6139" autocomplete="off"></div>
                <div><label for="sub-longitude">Longitude</label><input id="sub-longitude" type="number" step="any" min="-180" max="180" inputmode="decimal" placeholder="e.g. 77.2090" autocomplete="off"></div>
              </div>
              <div class="field-hint">Fill both latitude and longitude together, or leave both blank if coordinates do not apply. WGS84 decimal degrees.</div>
            </div>

            <div>
              <div class="form-section-title"><span>Supporting evidence</span><button type="button" class="btn btn-secondary btn-sm" id="add-evidence-btn"><i data-lucide="plus"></i>Add evidence</button></div>
              <div id="evidence-list" class="evidence-form-list">${evidenceRowHTML()}</div>
              <div class="field-hint" style="margin-top:8px;">At least one public source is required. Add Google Maps, OpenStreetMap, official websites, articles or other public links that support your findings. Links are stored as text — our server never fetches them.</div>
            </div>

            <div>
              <div class="form-section-title"><span>Investigation methodology</span><span class="subtle">Required · minimum 10 characters</span></div>
              <textarea id="submission-methodology" rows="5" maxlength="5000" placeholder="Explain how you investigated the photograph: what clues you noticed, which tools or searches you used, and how you verified the location or information."></textarea>
            </div>

            <div class="submit-row">
              <button type="submit" class="btn btn-primary btn-lg" id="submit-attempt-btn"><i data-lucide="send"></i>Submit attempt #${esc(nextAttempt)}</button>
              <div class="field-hint">Submitted attempts cannot be changed. Submit again later if you find stronger evidence — only your highest valid evaluated attempt counts toward your total.</div>
            </div>
          </form>`;
      } else {
        formHTML = `<div class="mini-note warn"><i data-lucide="lock"></i><span><strong>Submissions are locked.</strong> ${esc(lockMessage(compStatus))}</span></div>`;
      }

      root.innerHTML = `
        <div class="page-heading">
          <div>
            <span class="eyebrow">Investigation workspace</span>
            <h1>${esc(detail.title)}</h1>
            <p>${esc(detail.category_label || U.categoryLabel(detail.category))} · ${esc(detail.max_marks)} marks · Attempts are evaluated individually by judges.</p>
          </div>
          <div class="page-actions">
            <a class="btn btn-secondary" href="/participant/challenges.html"><i data-lucide="arrow-left"></i>All challenges</a>
            <a class="btn btn-secondary" href="/participant/submissions.html"><i data-lucide="file-text"></i>My submissions</a>
          </div>
        </div>
        ${timerHTML}
        <div class="challenge-workspace">
          <section class="card image-panel" aria-label="Challenge photograph and briefing">
            ${viewer}
            <div class="image-panel-info">
              <div class="badge-row">${diffBadge(detail.difficulty)}<span class="badge badge-neutral">${esc(detail.category_label || U.categoryLabel(detail.category))}</span><span class="badge badge-neutral">${esc(detail.max_marks)} marks</span></div>
              <h1>${esc(detail.title)}</h1>
              <div class="challenge-description">${esc(detail.description)}</div>
              ${detail.hints && detail.hints.length ? `<details class="hints-box"><summary><i data-lucide="lightbulb"></i>Hints (${detail.hints.length})<span class="optional-tag">open when you need a nudge</span></summary><ul>${detail.hints.map((hint) => `<li>${esc(hint)}</li>`).join("")}</ul></details>` : ""}
            </div>
          </section>

          <section class="card submission-panel" aria-label="Submit an attempt">
            <div class="panel-head">
              <div>
                <span class="eyebrow">Submission</span>
                <h2>${detail.can_submit ? `Submit attempt #${esc(nextAttempt)}` : "Submission locked"}</h2>
              </div>
              <span class="badge badge-blue"><i data-lucide="layers"></i>${sortedAttempts.length} previous attempt${sortedAttempts.length === 1 ? "" : "s"}</span>
            </div>
            ${formHTML}
            <div class="divider"></div>
            <div class="panel-head" style="margin-bottom:10px;">
              <div><h2 style="font-size:1rem;">Your attempts on this challenge</h2><p class="muted text-sm" style="margin-top:4px;">All attempts are kept for audit. Only your highest valid evaluated attempt counts.</p></div>
            </div>
            ${attemptRowsHTML(sortedAttempts, true)}
          </section>
        </div>`;
      icons();

      const countdownEl = root.querySelector("#challenge-countdown");
      if (countdownEl) {
        stopTimer = startCountdown(countdownEl, {
          status: compStatus,
          timer_running: compStatus === "live",
          remaining_seconds: detail.remaining_seconds,
          onZero: () => window.setTimeout(() => load(false), 1600)
        });
      }

      setupImageViewer(root.querySelector("#challenge-viewer") || document.createElement("div"));

      root.querySelectorAll("[data-view-attempt]").forEach((button) => {
        button.addEventListener("click", () => openParticipantSubmissionModal(button.dataset.viewAttempt, () => load(false)));
      });

      const form = root.querySelector("#submission-form");
      if (form) bindSubmissionForm(form);
    }

    function renumberEvidence() {
      const list = root.querySelector("#evidence-list");
      if (!list) return;
      const rows = Array.from(list.querySelectorAll(".evidence-row"));
      rows.forEach((row, index) => {
        const label = row.querySelector(".ev-num");
        if (label) label.textContent = `Evidence ${index + 1}`;
        const remove = row.querySelector("[data-remove-evidence]");
        if (remove) {
          remove.disabled = rows.length <= 1;
          remove.style.opacity = rows.length <= 1 ? "0.4" : "";
        }
      });
    }

    function bindSubmissionForm(form) {
      const alertBox = root.querySelector("#submission-form-alert");
      const evidenceList = root.querySelector("#evidence-list");
      const addEvidenceBtn = root.querySelector("#add-evidence-btn");
      const submitButton = root.querySelector("#submit-attempt-btn");
      renumberEvidence();

      addEvidenceBtn?.addEventListener("click", () => {
        evidenceList.insertAdjacentHTML("beforeend", evidenceRowHTML());
        icons();
        renumberEvidence();
        const rows = evidenceList.querySelectorAll(".evidence-row");
        rows[rows.length - 1]?.querySelector(".ev-url")?.focus();
      });
      evidenceList?.addEventListener("click", (event) => {
        const remove = event.target.closest("[data-remove-evidence]");
        if (!remove) return;
        if (evidenceList.querySelectorAll(".evidence-row").length <= 1) {
          toast("At least one evidence source is required.", "warning");
          return;
        }
        remove.closest(".evidence-row")?.remove();
        renumberEvidence();
      });

      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        showFormAlert(alertBox, "");
        successMessage = "";

        // Collect answers.
        const answers = [];
        const missing = [];
        const fieldNodes = Array.from(form.querySelectorAll(".q-input"));
        fieldNodes.forEach((field, index) => {
          const value = field.value.trim();
          const required = field.dataset.required === "true";
          if (!value) {
            if (required) missing.push(index + 1);
            return;
          }
          answers.push({ question_id: field.dataset.questionId, answer_text: value });
        });
        if (missing.length) {
          return showFormAlert(alertBox, `Answer all required questions. Missing: question ${missing.join(", ")}.`, "error");
        }

        // Coordinates.
        const latRaw = (root.querySelector("#sub-latitude")?.value || "").trim();
        const lonRaw = (root.querySelector("#sub-longitude")?.value || "").trim();
        let latitude = null;
        let longitude = null;
        if ((latRaw && !lonRaw) || (!latRaw && lonRaw)) {
          return showFormAlert(alertBox, "Provide both latitude and longitude, or leave both blank.", "error");
        }
        if (latRaw && lonRaw) {
          latitude = Number(latRaw);
          longitude = Number(lonRaw);
          if (!Number.isFinite(latitude) || latitude < -90 || latitude > 90) {
            return showFormAlert(alertBox, "Latitude must be a number between -90 and 90.", "error");
          }
          if (!Number.isFinite(longitude) || longitude < -180 || longitude > 180) {
            return showFormAlert(alertBox, "Longitude must be a number between -180 and 180.", "error");
          }
        }

        // Evidence.
        const evidence = [];
        const rows = Array.from(evidenceList.querySelectorAll(".evidence-row"));
        for (let i = 0; i < rows.length; i += 1) {
          const url = rows[i].querySelector(".ev-url").value.trim();
          const description = rows[i].querySelector(".ev-desc").value.trim();
          const questionId = rows[i].querySelector(".ev-question").value || null;
          const notes = rows[i].querySelector(".ev-notes").value.trim() || null;
          if (!isValidEvidenceUrl(url)) {
            return showFormAlert(alertBox, `Evidence ${i + 1}: enter a valid public http:// or https:// URL with a domain name (no spaces).`, "error");
          }
          if (description.length < 2) {
            return showFormAlert(alertBox, `Evidence ${i + 1}: add a short description of at least 2 characters.`, "error");
          }
          evidence.push({ source_url: url, source_description: description, question_id: questionId, notes });
        }
        if (!evidence.length) return showFormAlert(alertBox, "Add at least one evidence source.", "error");

        // Methodology.
        const methodology = root.querySelector("#submission-methodology").value.trim();
        if (methodology.length < 10) {
          return showFormAlert(alertBox, "Describe your investigation methodology in at least 10 characters.", "error");
        }

        const payload = { challenge_id: detailData.id, answers, latitude, longitude, evidence, methodology };
        setBusy(submitButton, true, "Submitting…");
        try {
          const result = await POA.api.post("/participant/submissions", payload);
          successMessage = `Attempt #${result.attempt_number} submitted successfully at ${fmtDate(result.submitted_at)}. Earlier attempts are unchanged.`;
          toast(successMessage, "success");
          await load(false);
          root.querySelector(".challenge-workspace")?.scrollIntoView({ behavior: "smooth", block: "start" });
        } catch (error) {
          showFormAlert(alertBox, error.message, "error");
          alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
          if (error.status === 409 || error.status === 404) {
            window.setTimeout(() => load(false), 1600);
          } else {
            setBusy(submitButton, false);
          }
        }
      });
    }

    async function load(showLoader) {
      if (showLoader) root.innerHTML = loadingHTML("Loading investigation workspace…");
      let detail;
      let submissions;
      try {
        [detail, submissions] = await Promise.all([
          POA.api.get(`/participant/challenges/${encodeURIComponent(challengeId)}`),
          POA.api.get(`/participant/submissions?challenge_id=${encodeURIComponent(challengeId)}&page_size=100`)
        ]);
      } catch (error) {
        stopTimer();
        root.innerHTML = `<div class="card">${errorBlock(error.message, "Retry")}</div>
          <div style="margin-top:14px;"><a class="btn btn-secondary" href="/participant/challenges.html"><i data-lucide="arrow-left"></i>Back to challenges</a></div>`;
        icons();
        bindRetry(root, () => load(true));
        return;
      }
      detailData = detail;
      attemptsData = submissions.items || [];
      render();
    }

    await load(true);
  }

  // ======================================================================
  // My submissions
  // ======================================================================
  async function initSubmissions() {
    const table = document.getElementById("p-submissions-table");
    const pagination = document.getElementById("p-submissions-pagination");
    const challengeSelect = document.getElementById("p-submission-challenge");
    const statusSelect = document.getElementById("p-submission-status");
    const state = { page: 1, page_size: 15, challenge_id: "", status: "" };

    try {
      const challenges = await POA.api.get("/participant/challenges");
      if (challenges.items && challenges.items.length) {
        challengeSelect.innerHTML = `<option value="">All challenges</option>${challenges.items.map((item) => `<option value="${esc(item.id)}">${esc(item.title)}</option>`).join("")}`;
      }
    } catch (error) { /* non-critical filter */ }

    async function load() {
      table.innerHTML = loadingHTML("Loading your submissions…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.challenge_id) params.set("challenge_id", state.challenge_id);
      if (state.status) params.set("status", state.status);
      let data;
      try {
        data = await POA.api.get(`/participant/submissions?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; icons(); bindRetry(table, load); return;
      }
      if (!data.items.length) {
        const filtered = Boolean(state.challenge_id || state.status);
        table.innerHTML = emptyState({
          icon: "file-text",
          title: filtered ? "No attempts match these filters" : "No submissions yet",
          text: filtered ? "Try another challenge or status filter." : "Open a challenge, investigate the photograph and submit your findings. You can submit multiple attempts while the competition is open.",
          action: filtered ? "" : '<a class="btn btn-primary" href="/participant/challenges.html"><i data-lucide="scan-search"></i>Browse challenges</a>'
        });
        icons();
      } else {
        table.innerHTML = `<table class="data-table" style="min-width:860px;">
          <thead><tr><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Status</th><th>Evaluation</th><th class="text-right">Score</th><th class="text-right">Action</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            <td><span class="cell-primary">${esc(item.challenge_title)}</span><span class="cell-sub">${esc(item.max_marks)} marks available</span></td>
            <td class="mono">#${esc(item.attempt_number)}</td>
            <td class="nowrap">${esc(fmtDate(item.submitted_at))}</td>
            <td>${badge(item.status)}</td>
            <td>${item.score_released ? badge("evaluated", "Score released") : '<span class="muted text-sm">Not released</span>'}</td>
            <td class="text-right">${item.score_released && item.final_score !== null && item.final_score !== undefined ? `<strong class="mono">${esc(fmtNumber(item.final_score))} / ${esc(item.max_marks)}</strong>` : '<span class="muted">—</span>'}</td>
            <td class="text-right"><button type="button" class="btn btn-secondary btn-sm" data-view-p-submission="${esc(item.id)}"><i data-lucide="eye"></i>View</button></td>
          </tr>`).join("")}</tbody>
        </table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      table.querySelectorAll("[data-view-p-submission]").forEach((button) => {
        button.addEventListener("click", () => openParticipantSubmissionModal(button.dataset.viewPSubmission, load));
      });
    }

    challengeSelect?.addEventListener("change", (event) => { state.challenge_id = event.target.value; state.page = 1; load(); });
    statusSelect?.addEventListener("change", (event) => { state.status = event.target.value; state.page = 1; load(); });
    await load();
  }

  // ======================================================================
  // My results
  // ======================================================================
  async function initResults() {
    const container = document.getElementById("participant-results");

    async function load(showLoader) {
      if (showLoader) container.innerHTML = loadingHTML("Loading your results…");
      let data;
      try {
        data = await POA.api.get("/participant/results");
      } catch (error) {
        container.innerHTML = errorBlock(error.message, "Retry"); icons(); bindRetry(container, () => load(true)); return;
      }
      if (!data.visible) {
        container.innerHTML = `<div class="card">${emptyState({
          icon: "lock",
          title: "Results have not been released yet",
          text: data.message || "The organizer will release personal results after evaluations are finalized. Your individual results stay private — no other participant can see them.",
          action: '<a class="btn btn-primary" href="/participant/dashboard.html"><i data-lucide="layout-dashboard"></i>Back to dashboard</a>'
        })}</div>`;
        icons();
        return;
      }
      const challenges = data.challenges || [];
      const scored = challenges.filter((item) => item.best_score !== null && item.best_score !== undefined);
      const pct = Math.max(0, Math.min(100, Number(data.percentage) || 0));
      const rows = challenges.map((item) => {
        const hasScore = item.best_score !== null && item.best_score !== undefined;
        return `<div class="result-challenge">
          <div>
            <div class="r-title">${esc(item.title)}</div>
            <div class="r-sub">${hasScore ? `Best attempt: #${esc(item.selected_attempt)} · Finalized ${esc(fmtDate(item.finalized_at))}` : "No finalized attempt yet"}</div>
          </div>
          <div class="r-score ${hasScore ? "" : "missing"}">${hasScore ? `<strong>${esc(fmtNumber(item.best_score))}</strong> / ${esc(item.max_marks)}` : `— / ${esc(item.max_marks)}`}<br><span class="muted text-xs">${hasScore ? `${esc(fmtNumber(item.percentage))}%` : "Not scored"}</span></div>
          <div class="r-meta">${hasScore ? `Submitted ${esc(fmtDate(item.submitted_at))}<br>Evidence ${esc(fmtNumber(item.evidence_score))} · Geo ${esc(fmtNumber(item.geo_accuracy_score))}` : "Your best finalized evaluation for this challenge will appear here."}</div>
          <div>${hasScore && item.submission_id ? `<button type="button" class="btn btn-secondary btn-sm" data-view-result-attempt="${esc(item.submission_id)}"><i data-lucide="eye"></i>View</button>` : ""}</div>
        </div>`;
      }).join("");

      container.innerHTML = `
        <div class="result-hero">
          <section class="card result-total-card">
            <div>
              <span class="eyebrow">Personal total score</span>
              <div class="big-score" style="margin-top:8px;">${esc(fmtNumber(data.total_score))} <small>/ ${esc(fmtNumber(data.max_available))}</small></div>
              <div class="result-caption">${esc(fmtNumber(data.percentage))}% of the maximum available marks · Only your own results are shown.</div>
              <div class="progress-track" style="margin-top:14px;max-width:420px;"><div class="progress-fill" style="width:${pct}%;"></div></div>
            </div>
            <div class="score-ring" style="--pct:${pct};width:92px;height:92px;--ring-bg:#121a2a;"><span style="font-size:.9rem;">${esc(fmtNumber(data.percentage))}%</span></div>
          </section>
          <aside class="card result-side-card">
            <div class="row"><span>Participant ID</span><strong class="mono" style="color:var(--accent);">${esc(data.participant_code)}</strong></div>
            <div class="row"><span>Challenges with a counting score</span><strong>${esc(scored.length)} / ${esc(challenges.length)}</strong></div>
            <div class="row"><span>Maximum available marks</span><strong class="mono">${esc(fmtNumber(data.max_available))}</strong></div>
            <div class="row"><span>Result visibility</span><strong>${badge("active", "Released to you")}</strong></div>
            <div class="mini-note"><i data-lucide="shield-check"></i><span>Scores are calculated from your highest valid finalized attempt per challenge. The global leaderboard remains private to organizers.</span></div>
          </aside>
        </div>

        <section class="card">
          <div class="card-head">
            <div><h2>Challenge breakdown</h2><p>Your counting attempt and released marks for each published challenge.</p></div>
            <div class="head-actions"><a class="btn btn-secondary btn-sm" href="/participant/submissions.html"><i data-lucide="file-text"></i>All attempts</a></div>
          </div>
          <div class="card-body">
            ${challenges.length ? `<div class="result-challenge-rows">${rows}</div>` : emptyState({ icon: "images", title: "No published challenges", text: "Results will appear here once the organizer publishes challenges and finalizes evaluations." })}
          </div>
        </section>`;
      icons();
      container.querySelectorAll("[data-view-result-attempt]").forEach((button) => {
        button.addEventListener("click", () => openParticipantSubmissionModal(button.dataset.viewResultAttempt, () => load(false)));
      });
    }

    await load(true);
  }

  // ======================================================================
  // Profile
  // ======================================================================
  async function initProfile() {
    const details = document.getElementById("profile-details");
    const form = document.getElementById("profile-password-form");
    const alertBox = document.getElementById("profile-password-alert");
    const submit = document.getElementById("profile-password-submit");

    async function load() {
      let user;
      try {
        user = await POA.api.get("/auth/me");
      } catch (error) {
        details.innerHTML = errorBlock(error.message, "Retry"); icons(); bindRetry(details, load); return;
      }
      details.innerHTML = `
        <div class="person-line mb-3">
          <div class="avatar">${esc(U.initials(user.full_name))}</div>
          <div class="who"><strong>${esc(user.full_name)}</strong><span>${esc(user.email)}</span></div>
        </div>
        <div class="detail-grid">
          <div class="detail-fact"><div class="k">Participant ID</div><div class="v mono" style="color:var(--accent);font-weight:600;">${esc(user.participant_code || "—")}</div></div>
          <div class="detail-fact"><div class="k">Username</div><div class="v mono">${esc(user.username)}</div></div>
          <div class="detail-fact"><div class="k">College / institution</div><div class="v">${esc(user.college || "—")}</div></div>
          <div class="detail-fact"><div class="k">Role</div><div class="v">${badge("active", "Participant")}</div></div>
          <div class="detail-fact"><div class="k">Account status</div><div class="v">${user.is_active ? "Active" : "Disabled"}</div></div>
          <div class="detail-fact"><div class="k">Last login</div><div class="v">${esc(fmtDate(user.last_login_at))}</div></div>
        </div>
        <div class="mini-note mt-3"><i data-lucide="info"></i><span>Registration details are managed by the organizer. If anything is incorrect, contact the organizing team — you cannot edit your participant ID, college or name.</span></div>`;
      icons();
    }

    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(alertBox, "");
      const current = document.getElementById("profile-current-password").value;
      const next = document.getElementById("profile-new-password").value;
      const confirm = document.getElementById("profile-confirm-password").value;
      if (!current) return showFormAlert(alertBox, "Enter your current password.", "error");
      if (next.length < 10) return showFormAlert(alertBox, "The new password must be at least 10 characters long.", "error");
      if (next !== confirm) return showFormAlert(alertBox, "The new passwords do not match.", "error");
      setBusy(submit, true, "Updating…");
      try {
        const result = await POA.api.post("/auth/change-password", { current_password: current, new_password: next });
        POA.api.auth.setToken(result.access_token);
        form.reset();
        showFormAlert(alertBox, "Password updated. All other sessions have been signed out.", "success");
        toast("Password updated.", "success");
      } catch (error) {
        showFormAlert(alertBox, error.message, "error");
      } finally {
        setBusy(submit, false);
      }
    });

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
        case "challenges": await initChallenges(); break;
        case "challenge-view": await initChallengeView(); break;
        case "submissions": await initSubmissions(); break;
        case "results": await initResults(); break;
        case "profile": await initProfile(); break;
        default: break;
      }
    } catch (error) {
      toast(error.message || "The page could not be loaded.", "error");
    }
  })();
})();
