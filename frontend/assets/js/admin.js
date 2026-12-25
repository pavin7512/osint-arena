/* global window, document, navigator, URL, FormData */
(function () {
  "use strict";
  const POA = window.POA;
  const U = POA.ui;
  const { esc, icons, toast, openModal, confirmDialog, setBusy, showFormAlert, loadingHTML, emptyState, errorBlock, badge, diffBadge, fmtDate, fmtNumber, fmtClock, statCard, humanizeKey, externalLink, renderPagination, startCountdown, debounce } = U;

  const DEFAULT_CRITERIA = [
    { key: "correct_identification", label: "Correct identification", max_marks: 25, description: "Accuracy of the identified place, building, landmark and organisation." },
    { key: "geographical_accuracy", label: "Geographical accuracy", max_marks: 25, description: "Accuracy of coordinates, city, state and country." },
    { key: "evidence_verification", label: "Evidence verification", max_marks: 20, description: "Quality and relevance of supporting public sources." },
    { key: "investigation_methodology", label: "Investigation methodology", max_marks: 15, description: "Clarity and soundness of the OSINT process described." },
    { key: "time_management", label: "Time management", max_marks: 10, description: "Efficiency of the attempt relative to the difficulty." },
    { key: "submission_quality", label: "Submission quality", max_marks: 5, description: "Clarity, completeness and presentation of the submission." }
  ];

  const ACTION_CONFIRM = {
    ready: { title: "Mark competition as ready?", message: "The event moves to READY. Participants still cannot see challenges until you start the competition.", confirmLabel: "Mark ready", tone: "primary" },
    start: { title: "Start the competition?", message: "The server-side countdown starts immediately. All published challenges become available to participants and they can begin submitting attempts.", confirmLabel: "Start competition", tone: "primary" },
    pause: { title: "Pause the competition?", message: "The countdown freezes at its current value and new submissions are blocked. Participants can still view challenge material while paused.", confirmLabel: "Pause competition", tone: "primary" },
    resume: { title: "Resume the competition?", message: "The countdown continues from the remaining time and participants can submit again.", confirmLabel: "Resume competition", tone: "primary" },
    end: { title: "End the competition?", message: "The event closes immediately. New submissions are rejected and the countdown stops. This cannot be undone.", confirmLabel: "End competition", tone: "danger" }
  };

  function bindRetry(container, fn) {
    container.querySelector("[data-retry-load]")?.addEventListener("click", fn);
  }

  async function runCompetitionAction(action) {
    const confirmOptions = ACTION_CONFIRM[action];
    const confirmed = await confirmDialog(confirmOptions);
    if (!confirmed) return null;
    const result = await POA.api.post(`/admin/competition/${action}`, undefined);
    toast(result.message, "success");
    return result;
  }

  function competitionActionButtons(comp, compact) {
    const size = compact ? "btn-sm" : "";
    const button = (action, label, icon, cls) => `<button type="button" class="btn ${cls} ${size}" data-competition-action="${action}"><i data-lucide="${icon}"></i>${label}</button>`;
    switch (comp.status) {
      case "draft": return button("ready", "Mark ready", "badge-check", "btn-secondary") + button("start", "Start competition", "play", "btn-primary");
      case "ready": return button("start", "Start competition", "play", "btn-primary");
      case "live": return button("pause", "Pause competition", "pause", "btn-warning") + button("end", "End competition", "square", "btn-danger");
      case "paused": return button("resume", "Resume competition", "play", "btn-primary") + button("end", "End competition", "square", "btn-danger");
      default: return "";
    }
  }

  function bindCompetitionActions(root, onDone) {
    root.querySelectorAll("[data-competition-action]").forEach((button) => {
      button.addEventListener("click", async () => {
        const action = button.dataset.competitionAction;
        setBusy(button, true, "Working…");
        try {
          const result = await runCompetitionAction(action);
          if (result) await onDone();
        } catch (error) {
          toast(error.message, "error");
          setBusy(button, false);
        }
      });
    });
  }

  function timerClass(comp) {
    if (comp.status === "paused") return "paused";
    if (comp.status === "completed") return "ended";
    return "";
  }

  function timerLabel(comp) {
    if (comp.status === "live") return "Time remaining";
    if (comp.status === "paused") return "Timer frozen — competition paused";
    if (comp.status === "completed") return "Competition ended";
    return "Countdown starts when you begin";
  }

  function heroMeta(comp, extra) {
    return `<div class="hero-meta">
      <div class="meta-item"><div class="meta-label">Status</div><div class="meta-value">${esc(humanizeKey(comp.status))}</div></div>
      <div class="meta-item"><div class="meta-label">Server time</div><div class="meta-value">${esc(fmtDate(comp.server_time))}</div></div>
      <div class="meta-item"><div class="meta-label">Actual start</div><div class="meta-value">${comp.started_at ? esc(fmtDate(comp.started_at)) : "Not started"}</div></div>
      <div class="meta-item"><div class="meta-label">Deadline</div><div class="meta-value">${comp.ends_at ? esc(fmtDate(comp.ends_at)) : "Not set"}</div></div>
      ${extra || ""}
    </div>`;
  }

  // ======================================================================
  // Dashboard
  // ======================================================================
  async function initDashboard() {
    const container = document.getElementById("dash-content");
    let stopTimer = () => {};

    async function load(showLoader) {
      if (showLoader) container.innerHTML = loadingHTML("Loading dashboard…");
      let data;
      try {
        data = await POA.api.get("/admin/dashboard");
      } catch (error) {
        if (showLoader) {
          container.innerHTML = errorBlock(error.message, "Retry");
          icons();
          bindRetry(container, () => load(true));
        } else {
          toast(error.message, "error");
        }
        return;
      }
      stopTimer();
      const comp = data.competition;
      const total = Number(data.total_submissions) || 0;
      const completed = Number(data.completed_evaluations) || 0;
      const progress = total ? Math.min(100, Math.round((completed / total) * 100)) : 0;
      const recent = data.recent_submissions || [];
      const recentHTML = recent.length ? `
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Participant</th><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Status</th><th>Evaluations</th><th>Final score</th><th></th></tr></thead>
            <tbody>${recent.map((item) => `<tr>
              <td><span class="cell-primary">${esc(item.participant_code)}</span><span class="cell-sub">${esc(item.participant_name)} · ${esc(item.college)}</span></td>
              <td>${esc(item.challenge_title)}</td>
              <td class="mono">#${esc(item.attempt_number)}</td>
              <td class="nowrap">${esc(fmtDate(item.submitted_at))}</td>
              <td>${badge(item.status)}${item.is_suspicious ? ` ${badge("suspicious", "Flagged")}` : ""}</td>
              <td>${esc(item.completed_evaluation_count)} completed · ${esc(item.evaluation_count)} total</td>
              <td>${item.final_score === null || item.final_score === undefined ? '<span class="muted">—</span>' : `<strong class="mono">${esc(fmtNumber(item.final_score))}</strong>`}</td>
              <td class="text-right"><button type="button" class="btn btn-secondary btn-sm" data-view-submission="${esc(item.id)}">Review</button></td>
            </tr>`).join("")}</tbody>
          </table>
        </div>` : emptyState({ icon: "file-text", title: "No submissions yet", text: "Participant attempts will appear here as soon as the first one is submitted." });

      container.innerHTML = `
        <div class="stats-grid">
          ${statCard({ icon: "users", label: "Registered participants", value: data.total_participants, meta: `${data.active_participants} active accounts`, tone: "emerald" })}
          ${statCard({ icon: "images", label: "Challenges", value: data.total_challenges, meta: `${data.published_challenges} published`, tone: "sky" })}
          ${statCard({ icon: "file-text", label: "Total submissions", value: data.total_submissions, meta: `${data.pending_evaluations} awaiting review`, tone: "amber" })}
          ${statCard({ icon: "clipboard-check", label: "Evaluations finalised", value: data.completed_evaluations, meta: `${data.rejected_submissions} rejected · ${data.suspicious_evaluations} flagged`, tone: "rose" })}
        </div>

        <div class="grid-2 dashboard-main-grid">
          <section class="card competition-hero">
            <div class="competition-hero-head">
              <div>
                <span class="eyebrow">Competition session</span>
                <h2>${esc(comp.name)}</h2>
                <p class="hero-desc">${esc(comp.description || "No description configured yet.")}</p>
              </div>
              ${badge(comp.status, comp.status === "live" ? "Live now" : undefined)}
            </div>
            <div class="timer-panel">
              <div>
                <div class="timer-label"><i data-lucide="timer"></i><span id="dash-timer-label">${esc(timerLabel(comp))}</span></div>
                <div class="timer-value ${timerClass(comp)}" id="dash-countdown">${esc(fmtClock(comp.remaining_seconds))}</div>
              </div>
              <div class="timer-side">
                <div><strong>${esc(comp.duration_minutes)}</strong> minute session</div>
                <div>${comp.ends_at ? `Deadline <strong>${esc(fmtDate(comp.ends_at))}</strong>` : "Deadline is set when the event starts"}</div>
              </div>
            </div>
            ${heroMeta(comp, `
              <div class="meta-item"><div class="meta-label">Participants</div><div class="meta-value">${esc(data.active_participants)} / ${esc(comp.max_participants)} active</div></div>
              <div class="meta-item"><div class="meta-label">Judges</div><div class="meta-value">${esc(data.active_judges)} / ${esc(data.total_judges)} active</div></div>
              <div class="meta-item"><div class="meta-label">Published challenges</div><div class="meta-value">${esc(data.published_challenges)} available</div></div>
              <div class="meta-item"><div class="meta-label">Results visibility</div><div class="meta-value">${comp.results_visible ? "Released to participants" : "Private to organizers"}</div></div>`)}
            <div class="hero-actions">
              ${competitionActionButtons(comp)}
              <a class="btn btn-secondary" href="/admin/competition.html"><i data-lucide="sliders-horizontal"></i>Competition settings</a>
            </div>
          </section>

          <section class="card">
            <div class="card-head">
              <div><h2>Evaluation progress</h2><p>Finalised submissions across all published challenges.</p></div>
              <div class="head-actions"><a class="btn btn-secondary btn-sm" href="/admin/evaluations.html"><i data-lucide="arrow-up-right"></i>Manage</a></div>
            </div>
            <div class="card-body">
              <div class="progress-summary">
                <div class="progress-big"><span class="big">${esc(progress)}%</span><span class="of">${esc(completed)} of ${esc(total)} submissions finalised</span></div>
                <div class="progress-track" aria-hidden="true"><div class="progress-fill" style="width:${progress}%;"></div></div>
                <div class="pipeline-grid">
                  <div class="pipeline-item"><div class="lbl">Pending</div><div class="num text-warn">${esc(data.pending_evaluations)}</div></div>
                  <div class="pipeline-item"><div class="lbl">Finalised</div><div class="num text-success">${esc(data.completed_evaluations)}</div></div>
                  <div class="pipeline-item"><div class="lbl">Rejected</div><div class="num">${esc(data.rejected_submissions)}</div></div>
                </div>
                ${data.suspicious_evaluations ? `<div class="mini-note warn"><i data-lucide="flag"></i><span><strong>${esc(data.suspicious_evaluations)} completed evaluation${data.suspicious_evaluations === 1 ? "" : "s"} flagged as suspicious.</strong> Review the reason before finalising.</span></div>` : ""}
                <div class="quick-links">
                  <a class="btn btn-secondary btn-sm" href="/admin/submissions.html"><i data-lucide="file-text"></i>All submissions</a>
                  <a class="btn btn-secondary btn-sm" href="/admin/leaderboard.html"><i data-lucide="bar-chart-3"></i>Private leaderboard</a>
                  <a class="btn btn-secondary btn-sm" href="/admin/reports.html"><i data-lucide="file-bar-chart"></i>Reports</a>
                </div>
              </div>
            </div>
          </section>
        </div>

        <section class="card table-card">
          <div class="card-head">
            <div><h2>Recent submissions</h2><p>The latest attempts recorded using server time.</p></div>
            <div class="head-actions"><a class="btn btn-ghost btn-sm" href="/admin/submissions.html">View all<i data-lucide="arrow-right"></i></a></div>
          </div>
          <div style="margin-top:12px;">${recentHTML}</div>
        </section>`;
      icons();

      const timerEl = container.querySelector("#dash-countdown");
      stopTimer = startCountdown(timerEl, {
        status: comp.status,
        timer_running: comp.timer_running,
        remaining_seconds: comp.remaining_seconds,
        onZero: () => window.setTimeout(() => load(false), 1400)
      });

      bindCompetitionActions(container, () => load(false));
      container.querySelectorAll("[data-view-submission]").forEach((button) => {
        button.addEventListener("click", () => openSubmissionModal(button.dataset.viewSubmission, () => load(false)));
      });
    }

    await load(true);
  }

  // ======================================================================
  // Competition settings
  // ======================================================================
  function toLocalInput(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
    return local.toISOString().slice(0, 16);
  }

  async function initCompetition() {
    const container = document.getElementById("competition-content");
    let stopTimer = () => {};

    function render(comp) {
      stopTimer();
      const locked = !["draft", "ready"].includes(comp.status);
      const dis = locked ? "disabled" : "";
      container.innerHTML = `
        <div class="stack">
          <section class="card competition-hero">
            <div class="competition-hero-head">
              <div>
                <span class="eyebrow">Single continuous session</span>
                <h2>${esc(comp.name)}</h2>
                <p class="hero-desc">Start the event when participants are ready. Published challenges unlock for the whole session. There are no rounds or elimination stages.</p>
              </div>
              ${badge(comp.status, comp.status === "live" ? "Live now" : undefined)}
            </div>
            <div class="timer-panel">
              <div>
                <div class="timer-label"><i data-lucide="timer"></i><span>${esc(timerLabel(comp))}</span></div>
                <div class="timer-value ${timerClass(comp)}" id="competition-countdown">${esc(fmtClock(comp.remaining_seconds))}</div>
              </div>
              <div class="timer-side">
                <div>Duration: <strong>${esc(comp.duration_minutes)} minutes</strong></div>
                <div>Server time: <strong>${esc(fmtDate(comp.server_time))}</strong></div>
              </div>
            </div>
            ${heroMeta(comp, `
              <div class="meta-item"><div class="meta-label">Published challenges</div><div class="meta-value">${esc(comp.published_challenges_count)} available</div></div>
              <div class="meta-item"><div class="meta-label">Paused at</div><div class="meta-value">${comp.paused_at ? esc(fmtDate(comp.paused_at)) : "—"}</div></div>
              <div class="meta-item"><div class="meta-label">Completed at</div><div class="meta-value">${comp.completed_at ? esc(fmtDate(comp.completed_at)) : "—"}</div></div>
              <div class="meta-item"><div class="meta-label">Results</div><div class="meta-value">${comp.results_visible ? "Released" : "Not released"}</div></div>`)}
            <div class="hero-actions">${competitionActionButtons(comp) || '<span class="badge badge-neutral"><i data-lucide="lock"></i>Competition closed</span>'}</div>
          </section>

          <section class="card">
            <div class="card-head">
              <div><h2>Competition configuration</h2><p>One event, one continuous timeline. Timing fields lock once the competition starts.</p></div>
              <div class="head-actions"><a class="btn btn-secondary btn-sm" href="/admin/settings.html"><i data-lucide="settings"></i>Release results in Settings</a></div>
            </div>
            <div class="card-body">
              <div id="competition-settings-alert" class="alert" role="alert" hidden></div>
              <form id="competition-settings-form" class="form-grid" novalidate>
                <div class="form-grid cols-2">
                  <div class="span-2">
                    <label for="comp-name">Competition name</label>
                    <input id="comp-name" type="text" minlength="3" maxlength="200" value="${esc(comp.name)}" required>
                  </div>
                  <div class="span-2">
                    <label for="comp-description">Description</label>
                    <textarea id="comp-description" rows="3" maxlength="5000">${esc(comp.description || "")}</textarea>
                  </div>
                  <div>
                    <label for="comp-date">Competition date <span class="optional">(planning)</span></label>
                    <input id="comp-date" type="date" value="${esc(comp.competition_date || "")}">
                  </div>
                  <div>
                    <label for="comp-duration">Session duration (minutes)</label>
                    <input id="comp-duration" type="number" min="5" max="1440" step="1" value="${esc(comp.duration_minutes)}" ${dis} required>
                    <div class="field-hint">The countdown starts from this duration when you press Start.</div>
                  </div>
                  <div>
                    <label for="comp-scheduled-start">Scheduled start <span class="optional">(planning)</span></label>
                    <input id="comp-scheduled-start" type="datetime-local" value="${esc(toLocalInput(comp.scheduled_start_at))}" ${dis}>
                  </div>
                  <div>
                    <label for="comp-scheduled-end">Scheduled end <span class="optional">(planning)</span></label>
                    <input id="comp-scheduled-end" type="datetime-local" value="${esc(toLocalInput(comp.scheduled_end_at))}" ${dis}>
                  </div>
                  <div>
                    <label for="comp-max">Maximum participants</label>
                    <input id="comp-max" type="number" min="1" max="100000" step="1" value="${esc(comp.max_participants)}" required>
                    <div class="field-hint">Account creation stops when this limit is reached.</div>
                  </div>
                  <div>
                    <label>Participant ID year</label>
                    <input type="text" value="${esc(comp.participant_id_year)}" disabled>
                    <div class="field-hint">Manage this on the Settings page.</div>
                  </div>
                  <div class="span-2">
                    <label for="comp-instructions">Competition instructions</label>
                    <textarea id="comp-instructions" rows="4" maxlength="10000" placeholder="Shown to participants on their dashboard and in guidance notes.">${esc(comp.instructions || "")}</textarea>
                  </div>
                  <div class="span-2">
                    <label for="comp-rules">General rules</label>
                    <textarea id="comp-rules" rows="4" maxlength="10000" placeholder="Rules about public sources, evidence, conduct and fair play.">${esc(comp.rules || "")}</textarea>
                  </div>
                </div>
                ${locked ? `<div class="mini-note"><i data-lucide="lock"></i><span>Duration and planned timings are locked because the competition has already started. You can still edit the name, description, instructions, rules and participant limit.</span></div>` : `<div class="mini-note"><i data-lucide="info"></i><span>Scheduled start and end are planning fields. The actual countdown is always controlled by the server when you press <strong>Start competition</strong>.</span></div>`}
                <div class="form-actions">
                  <button type="submit" class="btn btn-primary" id="competition-settings-submit"><i data-lucide="save"></i>Save competition settings</button>
                </div>
              </form>
            </div>
          </section>
        </div>`;
      icons();
      stopTimer = startCountdown(container.querySelector("#competition-countdown"), {
        status: comp.status, timer_running: comp.timer_running, remaining_seconds: comp.remaining_seconds,
        onZero: () => window.setTimeout(() => load(false), 1400)
      });
      bindCompetitionActions(container, () => load(false));

      const form = container.querySelector("#competition-settings-form");
      const alertBox = container.querySelector("#competition-settings-alert");
      const submit = container.querySelector("#competition-settings-submit");
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        showFormAlert(alertBox, "");
        const name = container.querySelector("#comp-name").value.trim();
        const duration = Number(container.querySelector("#comp-duration").value);
        const maxParticipants = Number(container.querySelector("#comp-max").value);
        if (name.length < 3) return showFormAlert(alertBox, "Competition name must be at least 3 characters.", "error");
        if (!Number.isInteger(duration) || duration < 5 || duration > 1440) return showFormAlert(alertBox, "Duration must be a whole number between 5 and 1440 minutes.", "error");
        if (!Number.isInteger(maxParticipants) || maxParticipants < 1) return showFormAlert(alertBox, "Maximum participants must be at least 1.", "error");
        const startValue = container.querySelector("#comp-scheduled-start").value;
        const endValue = container.querySelector("#comp-scheduled-end").value;
        const payload = {
          name,
          description: container.querySelector("#comp-description").value.trim(),
          competition_date: container.querySelector("#comp-date").value || null,
          scheduled_start_at: startValue ? new Date(startValue).toISOString() : null,
          scheduled_end_at: endValue ? new Date(endValue).toISOString() : null,
          duration_minutes: duration,
          max_participants: maxParticipants,
          instructions: container.querySelector("#comp-instructions").value.trim(),
          rules: container.querySelector("#comp-rules").value.trim()
        };
        if (startValue && endValue && new Date(endValue) <= new Date(startValue)) {
          return showFormAlert(alertBox, "Scheduled end time must be after the scheduled start time.", "error");
        }
        setBusy(submit, true, "Saving…");
        try {
          const updated = await POA.api.patch("/admin/competition/settings", payload);
          toast("Competition settings saved.", "success");
          render(updated);
        } catch (error) {
          showFormAlert(alertBox, error.message, "error");
          setBusy(submit, false);
          alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      });
    }

    async function load(showLoader) {
      if (showLoader) container.innerHTML = loadingHTML("Loading competition settings…");
      try {
        render(await POA.api.get("/admin/competition/settings"));
      } catch (error) {
        container.innerHTML = errorBlock(error.message, "Retry");
        icons();
        bindRetry(container, () => load(true));
      }
    }
    await load(true);
  }

  // ======================================================================
  // Participants
  // ======================================================================
  function credentialsModal(opts) {
    const copyLines = [];
    if (opts.participantCode) copyLines.push(`Participant ID: ${opts.participantCode}`);
    if (opts.username) copyLines.push(`Username: ${opts.username}`);
    if (opts.temporaryPassword) copyLines.push(`Temporary password: ${opts.temporaryPassword}`);
    const layer = openModal({
      size: "sm",
      eyebrow: opts.eyebrow || "Credentials",
      title: opts.title || "Account created",
      content: `<p class="muted text-sm">${esc(opts.message || "Share these credentials securely. The temporary password is shown only once.")}</p>
        <div class="credential-box">
          ${opts.participantCode ? `<div class="credential-row"><div><div class="k">Participant ID</div><div class="v">${esc(opts.participantCode)}</div></div></div>` : ""}
          ${opts.username ? `<div class="credential-row"><div><div class="k">Username</div><div class="v">${esc(opts.username)}</div></div></div>` : ""}
          ${opts.temporaryPassword ? `<div class="credential-row"><div><div class="k">Temporary password</div><div class="v secret">${esc(opts.temporaryPassword)}</div></div></div>` : ""}
        </div>
        ${opts.temporaryPassword ? `<div class="mini-note warn mt-3"><i data-lucide="key-round"></i><span>The account holder must change this temporary password at first login. It cannot be shown again.</span></div>` : ""}`,
      footer: `<button type="button" class="btn btn-secondary" data-copy-credentials><i data-lucide="copy"></i>Copy credentials</button><button type="button" class="btn btn-primary" data-credential-done>Done</button>`
    });
    layer.querySelector("[data-copy-credentials]")?.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(copyLines.join("\n"));
        toast("Credentials copied to clipboard.", "success");
      } catch (error) {
        toast("Could not copy automatically. Select the values and copy them manually.", "warning");
      }
    });
    layer.querySelector("[data-credential-done]")?.addEventListener("click", () => layer.close());
  }

  function openParticipantModal(existing, onSaved) {
    const isEdit = Boolean(existing);
    const value = (key) => esc(existing ? (existing[key] ?? "") : "");
    const layer = openModal({
      size: "lg",
      eyebrow: isEdit ? "Edit account" : "New account",
      title: isEdit ? `Edit ${existing.participant_code}` : "Add participant",
      subtitle: isEdit ? "Update the participant's details. Email and username changes affect login immediately." : "A participant ID is generated automatically. Leave the password blank to generate a secure temporary password.",
      content: `<div id="participant-form-alert" class="alert" role="alert" hidden></div>
        <form id="participant-form" class="form-grid" novalidate>
          <div class="form-grid cols-2">
            <div class="span-2"><label for="pf-name">Full name</label><input id="pf-name" type="text" minlength="2" maxlength="150" value="${value("full_name")}" autocomplete="off" required></div>
            <div><label for="pf-email">Email address</label><input id="pf-email" type="email" maxlength="254" value="${value("email")}" autocomplete="off" required></div>
            <div><label for="pf-username">Username</label><input id="pf-username" type="text" minlength="3" maxlength="32" pattern="[A-Za-z0-9._-]{3,32}" value="${value("username")}" autocomplete="off" required><div class="field-hint">3–32 characters: letters, numbers, dots, underscores or hyphens.</div></div>
            <div class="span-2"><label for="pf-college">College / institution</label><input id="pf-college" type="text" minlength="2" maxlength="180" value="${value("college")}" autocomplete="off" required></div>
            <div><label for="pf-department">Department <span class="optional">(optional)</span></label><input id="pf-dept" type="text" maxlength="150" value="${value("department")}" autocomplete="off"></div>
            <div><label for="pf-year">Year of study <span class="optional">(optional)</span></label><input id="pf-year" type="number" min="1" max="7" step="1" value="${existing && existing.year_of_study ? esc(existing.year_of_study) : ""}"></div>
            <div><label for="pf-phone">Phone <span class="optional">(optional)</span></label><input id="pf-phone" type="tel" maxlength="30" value="${value("phone")}" autocomplete="off"></div>
            ${isEdit ? "" : `<div><label for="pf-password">Initial password <span class="optional">(optional)</span></label><input id="pf-password" type="text" minlength="10" maxlength="128" autocomplete="off" placeholder="Leave blank to auto-generate"><div class="field-hint">If supplied, it must meet the password policy and the participant still changes it on first login.</div></div>`}
          </div>
        </form>`,
      footer: `<button type="button" class="btn btn-secondary" data-modal-cancel>Cancel</button><button type="submit" form="participant-form" class="btn btn-primary" id="participant-save-btn"><i data-lucide="${isEdit ? "save" : "user-plus"}"></i>${isEdit ? "Save changes" : "Create participant"}</button>`
    });
    const form = layer.querySelector("#participant-form");
    const alertBox = layer.querySelector("#participant-form-alert");
    const save = layer.querySelector("#participant-save-btn");
    layer.querySelector("[data-modal-cancel]")?.addEventListener("click", () => layer.close());
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(alertBox, "");
      const yearRaw = layer.querySelector("#pf-year").value.trim();
      const payload = {
        full_name: layer.querySelector("#pf-name").value.trim(),
        email: layer.querySelector("#pf-email").value.trim(),
        username: layer.querySelector("#pf-username").value.trim(),
        college: layer.querySelector("#pf-college").value.trim(),
        department: layer.querySelector("#pf-dept").value.trim() || null,
        year_of_study: yearRaw === "" ? null : Number(yearRaw),
        phone: layer.querySelector("#pf-phone").value.trim() || null
      };
      if (!payload.full_name || !payload.email || !payload.username || !payload.college) {
        return showFormAlert(alertBox, "Full name, email, username and college are required.", "error");
      }
      if (yearRaw !== "" && (!Number.isInteger(payload.year_of_study) || payload.year_of_study < 1)) {
        return showFormAlert(alertBox, "Year of study must be a whole number between 1 and 7.", "error");
      }
      const password = isEdit ? "" : layer.querySelector("#pf-password").value;
      if (!isEdit && password) payload.password = password;
      setBusy(save, true, isEdit ? "Saving…" : "Creating…");
      try {
        if (isEdit) {
          await POA.api.patch(`/admin/participants/${existing.id}`, payload);
          layer.close();
          toast("Participant updated.", "success");
          if (typeof onSaved === "function") await onSaved();
        } else {
          const result = await POA.api.post("/admin/participants", payload);
          layer.close();
          if (typeof onSaved === "function") await onSaved();
          credentialsModal({
            eyebrow: "Participant created",
            title: `${result.participant.full_name} is ready`,
            username: result.participant.username,
            participantCode: result.participant.participant_code,
            temporaryPassword: result.temporary_password,
            message: result.message
          });
        }
      } catch (error) {
        showFormAlert(alertBox, error.message, "error");
        setBusy(save, false);
        alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
    window.setTimeout(() => layer.querySelector("#pf-name")?.focus(), 40);
  }

  async function initParticipants() {
    const table = document.getElementById("participants-table");
    const pagination = document.getElementById("participants-pagination");
    const state = { page: 1, page_size: 10, search: "", is_active: "" };
    let itemsById = new Map();

    async function load() {
      table.innerHTML = loadingHTML("Loading participants…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.search) params.set("search", state.search);
      if (state.is_active !== "") params.set("is_active", state.is_active);
      let data;
      try {
        data = await POA.api.get(`/admin/participants?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry");
        pagination.innerHTML = "";
        icons();
        bindRetry(table, load);
        return;
      }
      itemsById = new Map(data.items.map((item) => [item.id, item]));
      if (!data.items.length) {
        table.innerHTML = emptyState({
          icon: "users", title: "No participants found",
          text: state.search || state.is_active !== "" ? "No participant matches these filters." : "Add the first participant to start building the roster."
        });
        icons();
      } else {
        table.innerHTML = `<table class="data-table">
          <thead><tr><th>Participant</th><th>Participant ID</th><th>College</th><th>Status</th><th>Submissions</th><th>Created</th><th class="text-right">Actions</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            <td><span class="cell-primary">${esc(item.full_name)}</span><span class="cell-sub">${esc(item.email)} · @${esc(item.username)}</span></td>
            <td><span class="mono" style="color:var(--accent);">${esc(item.participant_code)}</span></td>
            <td>${esc(item.college)}${item.department ? `<span class="cell-sub">${esc(item.department)}</span>` : ""}</td>
            <td>${badge(item.is_active ? "active" : "disabled", item.is_active ? "Active" : "Disabled")}${item.must_change_password ? `<span class="cell-sub">Temporary password</span>` : ""}</td>
            <td class="mono">${esc(item.submission_count)}</td>
            <td class="nowrap">${esc(fmtDate(item.created_at))}</td>
            <td><div class="cell-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-participant-action="edit" data-id="${esc(item.id)}"><i data-lucide="pencil"></i>Edit</button>
              <button type="button" class="icon-btn" data-participant-action="reset" data-id="${esc(item.id)}" title="Reset password" aria-label="Reset password for ${esc(item.full_name)}"><i data-lucide="key-round"></i></button>
              <button type="button" class="icon-btn" data-participant-action="toggle" data-id="${esc(item.id)}" title="${item.is_active ? "Disable account" : "Enable account"}" aria-label="${item.is_active ? "Disable" : "Enable"} ${esc(item.full_name)}"><i data-lucide="${item.is_active ? "user-x" : "user-check"}"></i></button>
            </div></td>
          </tr>`).join("")}</tbody></table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      table.querySelectorAll("[data-participant-action]").forEach((button) => {
        button.addEventListener("click", () => handleAction(button.dataset.participantAction, itemsById.get(button.dataset.id), button));
      });
    }

    async function handleAction(action, item, button) {
      if (!item) return;
      if (action === "edit") return openParticipantModal(item, load);
      if (action === "reset") {
        const ok = await confirmDialog({
          title: "Reset participant password?",
          message: `Generate a new temporary password for ${item.full_name} (${item.participant_code})? All existing sessions for this account end immediately.`,
          confirmLabel: "Generate temporary password"
        });
        if (!ok) return;
        try {
          const result = await POA.api.post(`/admin/participants/${item.id}/reset-password`, undefined);
          credentialsModal({
            eyebrow: "Password reset", title: `New temporary password for ${item.participant_code}`,
            username: item.username, temporaryPassword: result.temporary_password, message: result.message
          });
        } catch (error) { toast(error.message, "error"); }
        return;
      }
      if (action === "toggle") {
        const disabling = item.is_active;
        const ok = await confirmDialog({
          title: disabling ? "Disable participant account?" : "Enable participant account?",
          message: disabling
            ? `${item.full_name} (${item.participant_code}) will be signed out and cannot sign in or submit until re-enabled. Existing submissions and scores are kept.`
            : `${item.full_name} (${item.participant_code}) will be able to sign in again. Their previous password remains in effect.`,
          confirmLabel: disabling ? "Disable account" : "Enable account",
          tone: disabling ? "danger" : "primary"
        });
        if (!ok) return;
        setBusy(button, true, "");
        try {
          await POA.api.patch(`/admin/participants/${item.id}`, { is_active: !item.is_active });
          toast(disabling ? "Participant disabled." : "Participant enabled.", "success");
          await load();
        } catch (error) {
          toast(error.message, "error");
          setBusy(button, false);
        }
      }
    }

    document.getElementById("add-participant-btn")?.addEventListener("click", () => openParticipantModal(null, load));
    document.getElementById("participant-search")?.addEventListener("input", debounce((event) => {
      state.search = event.target.value.trim(); state.page = 1; load();
    }, 320));
    document.getElementById("participant-status")?.addEventListener("change", (event) => {
      state.is_active = event.target.value; state.page = 1; load();
    });
    await load();
  }

  // ======================================================================
  // Judges
  // ======================================================================
  function openJudgeModal(existing, onSaved) {
    const isEdit = Boolean(existing);
    const value = (key) => esc(existing ? (existing[key] ?? "") : "");
    const layer = openModal({
      size: "lg",
      eyebrow: isEdit ? "Edit account" : "New account",
      title: isEdit ? `Edit ${existing.full_name}` : "Add judge",
      subtitle: "Judges can review submissions and award marks against each challenge rubric. They cannot change competition settings or finalize scores.",
      content: `<div id="judge-form-alert" class="alert" role="alert" hidden></div>
        <form id="judge-form" class="form-grid" novalidate>
          <div class="form-grid cols-2">
            <div class="span-2"><label for="jf-name">Full name</label><input id="jf-name" type="text" minlength="2" maxlength="150" value="${value("full_name")}" autocomplete="off" required></div>
            <div><label for="jf-email">Email address</label><input id="jf-email" type="email" maxlength="254" value="${value("email")}" autocomplete="off" required></div>
            <div><label for="jf-username">Username</label><input id="jf-username" type="text" minlength="3" maxlength="32" pattern="[A-Za-z0-9._-]{3,32}" value="${value("username")}" autocomplete="off" required></div>
            <div><label for="jf-designation">Designation <span class="optional">(optional)</span></label><input id="jf-designation" type="text" maxlength="150" value="${value("designation")}" autocomplete="off" placeholder="e.g. Senior OSINT Analyst"></div>
            <div><label for="jf-organization">Organisation <span class="optional">(optional)</span></label><input id="jf-organization" type="text" maxlength="180" value="${value("organization")}" autocomplete="off"></div>
            ${isEdit ? "" : `<div class="span-2"><label for="jf-password">Initial password <span class="optional">(optional)</span></label><input id="jf-password" type="text" minlength="10" maxlength="128" autocomplete="off" placeholder="Leave blank to auto-generate"><div class="field-hint">If supplied, it must meet the password policy and the judge still changes it on first login.</div></div>`}
          </div>
        </form>`,
      footer: `<button type="button" class="btn btn-secondary" data-modal-cancel>Cancel</button><button type="submit" form="judge-form" class="btn btn-primary" id="judge-save-btn"><i data-lucide="${isEdit ? "save" : "user-plus"}"></i>${isEdit ? "Save changes" : "Create judge"}</button>`
    });
    const form = layer.querySelector("#judge-form");
    const alertBox = layer.querySelector("#judge-form-alert");
    const save = layer.querySelector("#judge-save-btn");
    layer.querySelector("[data-modal-cancel]")?.addEventListener("click", () => layer.close());
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(alertBox, "");
      const payload = {
        full_name: layer.querySelector("#jf-name").value.trim(),
        email: layer.querySelector("#jf-email").value.trim(),
        username: layer.querySelector("#jf-username").value.trim(),
        designation: layer.querySelector("#jf-designation").value.trim() || null,
        organization: layer.querySelector("#jf-organization").value.trim() || null
      };
      if (!payload.full_name || !payload.email || !payload.username) {
        return showFormAlert(alertBox, "Full name, email and username are required.", "error");
      }
      const password = isEdit ? "" : layer.querySelector("#jf-password").value;
      if (!isEdit && password) payload.password = password;
      setBusy(save, true, isEdit ? "Saving…" : "Creating…");
      try {
        if (isEdit) {
          await POA.api.patch(`/admin/judges/${existing.id}`, payload);
          layer.close();
          toast("Judge updated.", "success");
          if (typeof onSaved === "function") await onSaved();
        } else {
          const result = await POA.api.post("/admin/judges", payload);
          layer.close();
          if (typeof onSaved === "function") await onSaved();
          credentialsModal({
            eyebrow: "Judge account created", title: `${result.judge.full_name} can now sign in`,
            username: result.judge.username, temporaryPassword: result.temporary_password, message: result.message
          });
        }
      } catch (error) {
        showFormAlert(alertBox, error.message, "error");
        setBusy(save, false);
        alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
    window.setTimeout(() => layer.querySelector("#jf-name")?.focus(), 40);
  }

  async function initJudges() {
    const table = document.getElementById("judges-table");
    const pagination = document.getElementById("judges-pagination");
    const state = { page: 1, page_size: 10, search: "", is_active: "" };
    let itemsById = new Map();

    async function load() {
      table.innerHTML = loadingHTML("Loading judges…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.search) params.set("search", state.search);
      if (state.is_active !== "") params.set("is_active", state.is_active);
      let data;
      try {
        data = await POA.api.get(`/admin/judges?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry");
        pagination.innerHTML = "";
        icons();
        bindRetry(table, load);
        return;
      }
      itemsById = new Map(data.items.map((item) => [item.id, item]));
      if (!data.items.length) {
        table.innerHTML = emptyState({
          icon: "scale", title: "No judges found",
          text: state.search || state.is_active !== "" ? "No judge matches these filters." : "Create judge accounts so evaluations can begin as submissions arrive."
        });
        icons();
      } else {
        table.innerHTML = `<table class="data-table">
          <thead><tr><th>Judge</th><th>Role / organisation</th><th>Status</th><th>Completed evaluations</th><th>Created</th><th class="text-right">Actions</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            <td><span class="cell-primary">${esc(item.full_name)}</span><span class="cell-sub">${esc(item.email)} · @${esc(item.username)}</span></td>
            <td>${esc(item.designation || "—")}${item.organization ? `<span class="cell-sub">${esc(item.organization)}</span>` : ""}</td>
            <td>${badge(item.is_active ? "active" : "disabled", item.is_active ? "Active" : "Disabled")}${item.must_change_password ? `<span class="cell-sub">Temporary password</span>` : ""}</td>
            <td class="mono">${esc(item.completed_evaluations)}</td>
            <td class="nowrap">${esc(fmtDate(item.created_at))}</td>
            <td><div class="cell-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-judge-action="edit" data-id="${esc(item.id)}"><i data-lucide="pencil"></i>Edit</button>
              <button type="button" class="icon-btn" data-judge-action="reset" data-id="${esc(item.id)}" title="Reset password" aria-label="Reset password for ${esc(item.full_name)}"><i data-lucide="key-round"></i></button>
              <button type="button" class="icon-btn" data-judge-action="toggle" data-id="${esc(item.id)}" title="${item.is_active ? "Disable account" : "Enable account"}" aria-label="${item.is_active ? "Disable" : "Enable"} ${esc(item.full_name)}"><i data-lucide="${item.is_active ? "user-x" : "user-check"}"></i></button>
            </div></td>
          </tr>`).join("")}</tbody></table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      table.querySelectorAll("[data-judge-action]").forEach((button) => {
        button.addEventListener("click", () => handleAction(button.dataset.judgeAction, itemsById.get(button.dataset.id), button));
      });
    }

    async function handleAction(action, item, button) {
      if (!item) return;
      if (action === "edit") return openJudgeModal(item, load);
      if (action === "reset") {
        const ok = await confirmDialog({
          title: "Reset judge password?",
          message: `Generate a new temporary password for ${item.full_name}? Existing sessions for this judge end immediately. Their evaluations are kept.`,
          confirmLabel: "Generate temporary password"
        });
        if (!ok) return;
        try {
          const result = await POA.api.post(`/admin/judges/${item.id}/reset-password`, undefined);
          credentialsModal({
            eyebrow: "Password reset", title: `New temporary password for ${item.full_name}`,
            username: item.username, temporaryPassword: result.temporary_password, message: result.message
          });
        } catch (error) { toast(error.message, "error"); }
        return;
      }
      if (action === "toggle") {
        const disabling = item.is_active;
        const ok = await confirmDialog({
          title: disabling ? "Disable judge account?" : "Enable judge account?",
          message: disabling
            ? `${item.full_name} will be signed out and cannot review submissions until re-enabled. Their saved evaluations remain available.`
            : `${item.full_name} will be able to sign in and evaluate again.`,
          confirmLabel: disabling ? "Disable account" : "Enable account",
          tone: disabling ? "danger" : "primary"
        });
        if (!ok) return;
        setBusy(button, true, "");
        try {
          await POA.api.patch(`/admin/judges/${item.id}`, { is_active: !item.is_active });
          toast(disabling ? "Judge disabled." : "Judge enabled.", "success");
          await load();
        } catch (error) {
          toast(error.message, "error");
          setBusy(button, false);
        }
      }
    }

    document.getElementById("add-judge-btn")?.addEventListener("click", () => openJudgeModal(null, load));
    document.getElementById("judge-search")?.addEventListener("input", debounce((event) => {
      state.search = event.target.value.trim(); state.page = 1; load();
    }, 320));
    document.getElementById("judge-status")?.addEventListener("change", (event) => {
      state.is_active = event.target.value; state.page = 1; load();
    });
    await load();
  }

  // ======================================================================
  // Challenges
  // ======================================================================
  function categoryOptions(selected) {
    return Object.entries(U.CATEGORY_LABELS).map(([value, label]) => `<option value="${esc(value)}" ${selected === value ? "selected" : ""}>${esc(label)}</option>`).join("");
  }

  function populateCategoryFilter() {
    const select = document.getElementById("challenge-category");
    if (!select) return;
    select.innerHTML = `<option value="">All categories</option>${categoryOptions("")}`;
  }

  function questionRowHTML(question) {
    const q = question || {};
    const type = q.question_type || "text";
    const typeOptions = [["text", "Short text"], ["textarea", "Long text"], ["url", "URL"], ["number", "Number"]]
      .map(([value, label]) => `<option value="${value}" ${type === value ? "selected" : ""}>${label}</option>`).join("");
    return `<div class="evidence-row question-row" data-id="${q.id ? esc(q.id) : ""}">
      <div class="evidence-row-head">
        <span class="ev-num">Question</span>
        <button type="button" class="evidence-remove" data-remove-question><i data-lucide="trash-2"></i>Remove</button>
      </div>
      <div>
        <label>Question prompt <span class="required-star">*</span></label>
        <textarea class="q-prompt" rows="2" maxlength="1000" placeholder="What should the participant find or explain?">${esc(q.prompt || "")}</textarea>
      </div>
      <div class="form-grid cols-2">
        <div>
          <label>Answer field type</label>
          <select class="q-type">${typeOptions}</select>
        </div>
        <div>
          <label>Official answer <span class="optional">(visible to judges only)</span></label>
          <input class="q-answer" type="text" maxlength="4000" value="${esc(q.official_answer || "")}" placeholder="Expected answer or key facts" autocomplete="off">
        </div>
      </div>
      <label class="checkbox-row"><input type="checkbox" class="q-required" ${q.required !== false ? "checked" : ""}><span>Required question</span></label>
    </div>`;
  }

  function criterionRowHTML(criterion) {
    const c = criterion || {};
    return `<div class="criteria-edit-row" data-key="${esc(c.key || "")}" style="display:grid;grid-template-columns:minmax(0,1fr) 112px 36px;gap:10px;align-items:end;">
      <div><label>${esc(c.label ? "Criterion label" : "Criterion label")}</label><input class="c-label" type="text" maxlength="80" value="${esc(c.label || "")}" placeholder="Criterion label" autocomplete="off"></div>
      <div><label>Max marks</label><input class="c-max" type="number" min="0" max="10000" step="1" value="${esc(c.max_marks ?? 0)}"></div>
      <button type="button" class="icon-btn" data-remove-criterion title="Remove criterion" aria-label="Remove criterion"><i data-lucide="trash-2"></i></button>
    </div>`;
  }

  function defaultCriteria() {
    return DEFAULT_CRITERIA.map((criterion) => Object.assign({}, criterion));
  }

  function openChallengeModal(existing, onSaved) {
    const isEdit = Boolean(existing);
    const criteria = existing && Array.isArray(existing.evaluation_criteria) && existing.evaluation_criteria.length
      ? existing.evaluation_criteria.map((c) => Object.assign({}, c))
      : defaultCriteria();
    const descriptions = {};
    criteria.forEach((c) => { descriptions[c.key] = c.description || ""; });
    const questions = existing && existing.questions && existing.questions.length ? existing.questions : [{}];
    const maxMarks = existing ? existing.max_marks : 100;
    const hints = existing ? (existing.hints || []).join("\n") : "";
    const preview = existing && existing.image_url
      ? `<img id="challenge-image-preview" src="${esc(existing.image_url)}" alt="Current challenge image preview" style="width:100%;max-height:240px;object-fit:contain;border-radius:11px;border:1px solid var(--border);background:#05080e;">`
      : `<img id="challenge-image-preview" class="hidden" alt="Selected challenge image preview" style="width:100%;max-height:240px;object-fit:contain;border-radius:11px;border:1px solid var(--border);background:#05080e;">`;

    const layer = openModal({
      size: "xl",
      eyebrow: isEdit ? "Edit challenge" : "New challenge",
      title: isEdit ? existing.title : "Create challenge",
      subtitle: isEdit ? "Changes apply immediately. If the challenge is published, participants see updated content on their next load." : "Upload a photograph into private storage, add investigation questions and define how judges will mark submissions.",
      content: `<div id="challenge-form-alert" class="alert" role="alert" hidden></div>
        <form id="challenge-form" class="form-grid" novalidate>
          <div class="form-grid cols-2">
            <div class="span-2">
              <label for="cf-title">Challenge title</label>
              <input id="cf-title" type="text" minlength="3" maxlength="200" value="${esc(existing ? existing.title : "")}" placeholder="e.g. The Harbour Clock Tower" autocomplete="off" required>
            </div>
            <div class="span-2">
              <label for="cf-description">Challenge description</label>
              <textarea id="cf-description" rows="3" minlength="10" maxlength="10000" placeholder="Describe the task and what participants must investigate." required>${esc(existing ? existing.description : "")}</textarea>
            </div>
            <div>
              <label for="cf-difficulty">Difficulty</label>
              <select id="cf-difficulty">${["easy", "medium", "hard", "expert"].map((value) => `<option value="${value}" ${(existing ? existing.difficulty : "medium") === value ? "selected" : ""}>${humanizeKey(value)}</option>`).join("")}</select>
            </div>
            <div>
              <label for="cf-category">Category</label>
              <select id="cf-category">${categoryOptions(existing ? existing.category : "landmark_identification")}</select>
            </div>
            <div>
              <label for="cf-max-marks">Maximum marks</label>
              <input id="cf-max-marks" type="number" min="1" max="1000" step="1" value="${esc(maxMarks)}" required>
              <div class="field-hint">Must equal the sum of the rubric below.</div>
            </div>
            <div>
              <label for="cf-hints">Hints <span class="optional">(optional — one per line)</span></label>
              <textarea id="cf-hints" rows="3" maxlength="5000" placeholder="Optional clues shown to participants">${esc(hints)}</textarea>
            </div>
          </div>

          <div class="form-section-title"><span>Challenge photograph</span><span class="subtle">JPEG, PNG or WebP · maximum 8 MB</span></div>
          <div class="form-grid cols-2">
            <div class="span-2" id="challenge-image-preview-wrap">${preview}</div>
            <div>
              <label for="cf-image">${isEdit ? "Replace image" : "Image file"} ${isEdit ? '<span class="optional">(optional)</span>' : '<span class="required-star">*</span>'}</label>
              <input id="cf-image" type="file" accept="image/jpeg,image/png,image/webp" ${isEdit ? "" : "required"}>
              <div class="field-hint">Original bytes and metadata are kept by default. The photograph stays in private storage and is served through short-lived signed links.${existing ? ` Current file: <span class="inline-code">${esc(existing.image_filename)}</span>` : ""}</div>
            </div>
            <div>
              <label class="checkbox-row" for="cf-sanitize" style="margin-top:24px;">
                <input id="cf-sanitize" type="checkbox" ${existing && existing.image_sanitized ? "checked" : ""}>
                <span><strong>Create a sanitised copy</strong><br><span class="muted text-sm">Strip EXIF and other metadata from the uploaded image. Leave unticked to preserve the original photograph exactly.</span></span>
              </label>
            </div>
          </div>

          <div class="form-section-title"><span>Investigation questions</span><button type="button" class="btn btn-secondary btn-sm" id="add-question-btn"><i data-lucide="plus"></i>Add question</button></div>
          <div id="questions-list" class="stack" style="gap:12px;">${questions.map(questionRowHTML).join("")}</div>

          <div class="form-section-title"><span>Official answer key</span><span class="subtle">Judges and administrators only</span></div>
          <div>
            <label for="cf-answer-key">Answer key summary <span class="optional">(optional)</span></label>
            <textarea id="cf-answer-key" rows="3" maxlength="20000" placeholder="Full reference solution, key facts or a sample ideal answer.">${esc(existing ? existing.official_answer_key : "")}</textarea>
          </div>

          <div class="form-section-title"><span>Evaluation rubric</span><span class="subtle" id="rubric-total"></span></div>
          <div class="mini-note"><i data-lucide="info"></i><span>Judges award partial marks against each criterion. The rubric must add up to the challenge maximum marks. Keep standard criteria keys to support evidence and geographical tie-breaking on the leaderboard.</span></div>
          <div id="criteria-list" class="stack" style="gap:10px;">${criteria.map(criterionRowHTML).join("")}</div>
          <div><button type="button" class="btn btn-secondary btn-sm" id="add-criterion-btn"><i data-lucide="plus"></i>Add criterion</button></div>

          <button type="submit" class="hidden" tabindex="-1" aria-hidden="true">Submit</button>
        </form>`,
      footer: `<button type="button" class="btn btn-secondary" data-modal-cancel>Cancel</button><button type="submit" form="challenge-form" class="btn btn-primary" id="challenge-save-btn"><i data-lucide="save"></i>${isEdit ? "Save changes" : "Create challenge"}</button>`
    });

    const form = layer.querySelector("#challenge-form");
    const alertBox = layer.querySelector("#challenge-form-alert");
    const saveButton = layer.querySelector("#challenge-save-btn");
    const questionsList = layer.querySelector("#questions-list");
    const criteriaList = layer.querySelector("#criteria-list");
    const maxMarksInput = layer.querySelector("#cf-max-marks");
    const rubricTotalEl = layer.querySelector("#rubric-total");
    let previewUrl = null;
    let customCounter = 1;

    layer.querySelector("[data-modal-cancel]")?.addEventListener("click", () => layer.close());

    function renumberQuestions() {
      const rows = Array.from(questionsList.querySelectorAll(".question-row"));
      rows.forEach((row, index) => {
        const label = row.querySelector(".ev-num");
        if (label) label.textContent = `Question ${index + 1}`;
        const remove = row.querySelector("[data-remove-question]");
        if (remove) {
          remove.disabled = rows.length <= 1;
          remove.style.opacity = rows.length <= 1 ? "0.4" : "";
        }
      });
    }

    function updateRubricTotal() {
      const rows = Array.from(criteriaList.querySelectorAll(".criteria-edit-row"));
      const total = rows.reduce((sum, row) => {
        const value = Number(row.querySelector(".c-max").value);
        return sum + (Number.isFinite(value) ? value : 0);
      }, 0);
      const max = Number(maxMarksInput.value) || 0;
      rubricTotalEl.textContent = `Total: ${total} / ${max} marks`;
      rubricTotalEl.style.color = total === max ? "var(--accent)" : "var(--warn)";
    }

    function nextCriterionRow() {
      const keys = new Set(Array.from(criteriaList.querySelectorAll(".criteria-edit-row")).map((row) => row.dataset.key));
      let key;
      do { key = `custom_${customCounter++}`; } while (keys.has(key));
      return criterionRowHTML({ key, label: "", max_marks: 0, description: "" });
    }

    renumberQuestions();
    updateRubricTotal();
    icons();

    layer.querySelector("#add-question-btn")?.addEventListener("click", () => {
      questionsList.insertAdjacentHTML("beforeend", questionRowHTML({}));
      icons();
      renumberQuestions();
      const rows = questionsList.querySelectorAll(".question-row");
      rows[rows.length - 1]?.querySelector(".q-prompt")?.focus();
    });
    questionsList.addEventListener("click", (event) => {
      const remove = event.target.closest("[data-remove-question]");
      if (!remove) return;
      if (questionsList.querySelectorAll(".question-row").length <= 1) {
        toast("At least one investigation question is required.", "warning");
        return;
      }
      remove.closest(".question-row")?.remove();
      renumberQuestions();
    });

    layer.querySelector("#add-criterion-btn")?.addEventListener("click", () => {
      criteriaList.insertAdjacentHTML("beforeend", nextCriterionRow());
      icons();
      updateRubricTotal();
      const rows = criteriaList.querySelectorAll(".criteria-edit-row");
      rows[rows.length - 1]?.querySelector(".c-label")?.focus();
    });
    criteriaList.addEventListener("click", (event) => {
      const remove = event.target.closest("[data-remove-criterion]");
      if (!remove) return;
      if (criteriaList.querySelectorAll(".criteria-edit-row").length <= 1) {
        toast("At least one rubric criterion is required.", "warning");
        return;
      }
      remove.closest(".criteria-edit-row")?.remove();
      updateRubricTotal();
    });
    criteriaList.addEventListener("input", updateRubricTotal);
    maxMarksInput.addEventListener("input", updateRubricTotal);

    const imageInput = layer.querySelector("#cf-image");
    imageInput.addEventListener("change", () => {
      const file = imageInput.files && imageInput.files[0];
      const previewEl = layer.querySelector("#challenge-image-preview");
      if (!file) return;
      if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
        showFormAlert(alertBox, "Choose a JPEG, PNG or WebP image.", "error");
        imageInput.value = "";
        return;
      }
      if (file.size > 8 * 1024 * 1024) {
        showFormAlert(alertBox, "The image is larger than 8 MB. Choose a smaller file.", "error");
        imageInput.value = "";
        return;
      }
      showFormAlert(alertBox, "");
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = URL.createObjectURL(file);
      previewEl.src = previewUrl;
      previewEl.classList.remove("hidden");
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(alertBox, "");
      const title = layer.querySelector("#cf-title").value.trim();
      const description = layer.querySelector("#cf-description").value.trim();
      const max = Number(maxMarksInput.value);
      if (title.length < 3) return showFormAlert(alertBox, "Challenge title must be at least 3 characters.", "error");
      if (description.length < 10) return showFormAlert(alertBox, "Challenge description must be at least 10 characters.", "error");
      if (!Number.isInteger(max) || max < 1 || max > 1000) return showFormAlert(alertBox, "Maximum marks must be a whole number between 1 and 1000.", "error");

      const questionData = Array.from(questionsList.querySelectorAll(".question-row")).map((row) => {
        const item = {
          prompt: row.querySelector(".q-prompt").value.trim(),
          question_type: row.querySelector(".q-type").value,
          required: row.querySelector(".q-required").checked,
          official_answer: row.querySelector(".q-answer").value.trim() || null
        };
        if (row.dataset.id) item.id = row.dataset.id;
        return item;
      });
      if (!questionData.length) return showFormAlert(alertBox, "Add at least one investigation question.", "error");
      const badQuestion = questionData.findIndex((q) => q.prompt.length < 3);
      if (badQuestion >= 0) return showFormAlert(alertBox, `Question ${badQuestion + 1} needs a prompt of at least 3 characters.`, "error");

      const criteriaData = Array.from(criteriaList.querySelectorAll(".criteria-edit-row")).map((row) => ({
        key: row.dataset.key,
        label: row.querySelector(".c-label").value.trim(),
        max_marks: Number(row.querySelector(".c-max").value),
        description: descriptions[row.dataset.key] || ""
      }));
      if (!criteriaData.length) return showFormAlert(alertBox, "Add at least one rubric criterion.", "error");
      for (let i = 0; i < criteriaData.length; i += 1) {
        const c = criteriaData[i];
        if (!c.label) return showFormAlert(alertBox, `Rubric criterion ${i + 1} needs a label.`, "error");
        if (!Number.isInteger(c.max_marks) || c.max_marks < 0) return showFormAlert(alertBox, `Rubric criterion '${c.label}' needs a whole-number maximum of 0 or more.`, "error");
      }
      const rubricSum = criteriaData.reduce((sum, c) => sum + c.max_marks, 0);
      if (rubricSum !== max) {
        return showFormAlert(alertBox, `The rubric adds up to ${rubricSum} marks, but the challenge maximum is ${max}. Adjust the rubric or maximum marks so they match.`, "error");
      }
      const file = imageInput.files && imageInput.files[0];
      if (!isEdit && !file) return showFormAlert(alertBox, "Upload a challenge photograph.", "error");
      if (file && file.size > 8 * 1024 * 1024) return showFormAlert(alertBox, "The image is larger than 8 MB. Choose a smaller file.", "error");

      const fd = new FormData();
      fd.append("title", title);
      fd.append("description", description);
      fd.append("difficulty", layer.querySelector("#cf-difficulty").value);
      fd.append("category", layer.querySelector("#cf-category").value);
      fd.append("max_marks", String(max));
      fd.append("hints", JSON.stringify(layer.querySelector("#cf-hints").value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)));
      fd.append("questions", JSON.stringify(questionData));
      fd.append("official_answer_key", layer.querySelector("#cf-answer-key").value.trim());
      fd.append("evaluation_criteria", JSON.stringify(criteriaData));
      fd.append("sanitize_image", layer.querySelector("#cf-sanitize").checked ? "true" : "false");
      if (file) fd.append("image", file, file.name);

      setBusy(saveButton, true, isEdit ? "Saving…" : "Uploading…");
      try {
        await POA.api.upload(isEdit ? `/admin/challenges/${existing.id}` : "/admin/challenges", fd, isEdit ? "PATCH" : "POST");
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        layer.close();
        toast(isEdit ? "Challenge updated." : "Challenge created as a draft. Publish it when it is ready.", "success");
        if (typeof onSaved === "function") await onSaved();
      } catch (error) {
        showFormAlert(alertBox, error.message, "error");
        setBusy(saveButton, false);
        alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
    window.setTimeout(() => layer.querySelector("#cf-title")?.focus(), 40);
  }

  async function initChallenges() {
    populateCategoryFilter();
    const grid = document.getElementById("challenges-grid");
    const pagination = document.getElementById("challenges-pagination");
    const state = { page: 1, page_size: 12, search: "", status: "", difficulty: "", category: "" };
    let itemsById = new Map();

    async function load() {
      grid.innerHTML = `<div class="loading-block" style="grid-column:1/-1;"><span class="spinner"></span><span>Loading challenges…</span></div>`;
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      Object.entries(state).forEach(([key, value]) => { if (key !== "page" && key !== "page_size" && value) params.set(key, value); });
      let data;
      try {
        data = await POA.api.get(`/admin/challenges?${params.toString()}`);
      } catch (error) {
        grid.innerHTML = `<div class="card" style="grid-column:1/-1;">${errorBlock(error.message, "Retry")}</div>`;
        pagination.innerHTML = "";
        icons();
        bindRetry(grid, load);
        return;
      }
      itemsById = new Map(data.items.map((item) => [item.id, item]));
      if (!data.items.length) {
        const hasFilters = Boolean(state.search || state.status || state.difficulty || state.category);
        grid.innerHTML = `<div class="card" style="grid-column:1/-1;">${emptyState({
          icon: "image", title: hasFilters ? "No challenges match these filters" : "No challenges yet",
          text: hasFilters ? "Try a different search, status, difficulty or category." : "Create your first photo investigation challenge. You can save it as a draft and publish it later.",
          action: hasFilters ? "" : '<button type="button" class="btn btn-primary" data-empty-create><i data-lucide="plus"></i>Create challenge</button>'
        })}</div>`;
        icons();
        grid.querySelector("[data-empty-create]")?.addEventListener("click", () => openChallengeModal(null, load));
      } else {
        grid.innerHTML = data.items.map((item) => `<article class="card challenge-admin-card ${item.status === "archived" ? "challenge-archive" : ""}">
          <div class="challenge-thumb">
            ${item.image_url ? `<img src="${esc(item.image_url)}" alt="Challenge image for ${esc(item.title)}" loading="lazy">` : `<div class="thumb-placeholder"><i data-lucide="image-off"></i></div>`}
            <div class="thumb-badges">${badge(item.status)}${diffBadge(item.difficulty)}</div>
          </div>
          <div class="challenge-admin-body">
            <div class="challenge-admin-meta">
              <span><i data-lucide="tag"></i>${esc(item.category_label || U.categoryLabel(item.category))}</span>
              <span><i data-lucide="list-checks"></i>${esc(item.questions.length)} question${item.questions.length === 1 ? "" : "s"}</span>
              <span><i data-lucide="award"></i>${esc(item.max_marks)} marks</span>
            </div>
            <h3>${esc(item.title)}</h3>
            <p class="challenge-desc">${esc(item.description)}</p>
            <div class="challenge-admin-footer">
              <span class="muted text-xs">${esc(item.submission_count)} submission${item.submission_count === 1 ? "" : "s"} · ${esc(fmtDate(item.created_at))}</span>
              <div class="btn-row">
                ${item.status !== "archived" ? `<button type="button" class="btn btn-secondary btn-sm" data-ch-action="edit" data-id="${esc(item.id)}"><i data-lucide="pencil"></i>Edit</button>` : ""}
                ${["draft", "unpublished"].includes(item.status) ? `<button type="button" class="btn btn-outline-accent btn-sm" data-ch-action="publish" data-id="${esc(item.id)}"><i data-lucide="send"></i>Publish</button>` : ""}
                ${item.status === "published" ? `<button type="button" class="btn btn-warning btn-sm" data-ch-action="unpublish" data-id="${esc(item.id)}"><i data-lucide="eye-off"></i>Unpublish</button>` : ""}
                ${item.status !== "archived" ? `<button type="button" class="icon-btn" data-ch-action="archive" data-id="${esc(item.id)}" title="Archive challenge" aria-label="Archive ${esc(item.title)}"><i data-lucide="archive"></i></button>` : ""}
              </div>
            </div>
          </div>
        </article>`).join("");
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      grid.querySelectorAll("[data-ch-action]").forEach((button) => {
        button.addEventListener("click", () => handleAction(button.dataset.chAction, itemsById.get(button.dataset.id), button));
      });
    }

    async function handleAction(action, item, button) {
      if (!item) return;
      if (action === "edit") return openChallengeModal(item, load);
      const config = {
        publish: {
          title: "Publish challenge?", message: `"${item.title}" will become available to participants while the competition is live.`, confirmLabel: "Publish", tone: "primary", path: "publish"
        },
        unpublish: {
          title: "Unpublish challenge?", message: `"${item.title}" will be hidden from participants. If any evaluations were finalized for it, its scores are removed from the leaderboard while it is unpublished.`, confirmLabel: "Unpublish", tone: "danger", path: "unpublish"
        },
        archive: {
          title: "Archive challenge?", message: `"${item.title}" will be hidden from participants and excluded from scores. Submissions and audit history are retained. Archived challenges cannot be edited or republished.`, confirmLabel: "Archive challenge", tone: "danger", path: "archive"
        }
      }[action];
      if (!config) return;
      const ok = await confirmDialog(config);
      if (!ok) return;
      setBusy(button, true, "");
      try {
        await POA.api.post(`/admin/challenges/${item.id}/${config.path}`, undefined);
        toast(`Challenge ${config.path === "publish" ? "published" : config.path === "unpublish" ? "unpublished" : "archived"}.`, "success");
        await load();
      } catch (error) {
        toast(error.message, "error");
        setBusy(button, false);
      }
    }

    document.getElementById("add-challenge-btn")?.addEventListener("click", () => openChallengeModal(null, load));
    document.getElementById("challenge-search")?.addEventListener("input", debounce((event) => { state.search = event.target.value.trim(); state.page = 1; load(); }, 320));
    ["status", "difficulty", "category"].forEach((field) => {
      document.getElementById(`challenge-${field}`)?.addEventListener("change", (event) => { state[field] = event.target.value; state.page = 1; load(); });
    });
    await load();
  }

  // ======================================================================
  // Shared submission review modal
  // ======================================================================
  function answerBlocksHTML(answers) {
    if (!answers || !answers.length) return '<p class="muted text-sm">No answers were recorded.</p>';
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

  function criteriaGridHTML(rubric, scores) {
    const items = (rubric || []).map((criterion) => `<div class="criteria-line"><span>${esc(criterion.label)}</span><span class="mark">${esc(fmtNumber((scores || {})[criterion.key] ?? 0))} / ${esc(fmtNumber(criterion.max_marks))}</span></div>`).join("");
    return `<div class="criteria-grid">${items}</div>`;
  }

  function evaluationCardsHTML(detail) {
    if (!detail.evaluations || !detail.evaluations.length) {
      return '<div class="mini-note"><i data-lucide="clock"></i><span>No judge has recorded an evaluation for this submission yet.</span></div>';
    }
    return detail.evaluations.map((ev) => `<div class="eval-card ${ev.is_final ? "is-final" : ""}">
      <div class="eval-card-head">
        <div>
          <div class="cell-primary">${esc(ev.judge_name)}</div>
          <div class="meta-strip" style="margin:6px 0 0;">${badge(ev.status)}${ev.is_final ? badge("active", "Finalized — counting") : ""}${ev.is_suspicious ? badge("suspicious", "Flagged suspicious") : ""}</div>
        </div>
        <div class="text-right">
          <div class="eval-score">${esc(fmtNumber(ev.total_score))} <small>/ ${esc(detail.max_marks)}</small></div>
          <div class="cell-sub">Updated ${esc(fmtDate(ev.updated_at))}</div>
        </div>
      </div>
      ${criteriaGridHTML(detail.evaluation_criteria, ev.criteria_scores)}
      ${ev.comments ? `<div class="eval-comment">${esc(ev.comments)}</div>` : ""}
      ${ev.is_suspicious && ev.suspicious_reason ? `<div class="alert alert-warning mt-2"><i data-lucide="flag"></i><span><strong>Suspicious flag:</strong> ${esc(ev.suspicious_reason)}</span></div>` : ""}
      <div class="btn-row mt-3">
        ${detail.status !== "rejected" && ev.status === "completed" && !ev.is_final ? `<button type="button" class="btn btn-primary btn-sm" data-finalize-eval="${esc(ev.id)}"><i data-lucide="check-check"></i>${detail.finalized_evaluation_id ? "Finalize this evaluation instead" : "Finalize this evaluation"}</button>` : ""}
        ${ev.is_final ? `<button type="button" class="btn btn-warning btn-sm" data-unfinalize><i data-lucide="rotate-ccw"></i>Unfinalize</button>` : ""}
        ${ev.status === "draft" ? '<span class="muted text-xs">Draft — the judge must mark it complete before it can be finalized.</span>' : ""}
      </div>
    </div>`).join("");
  }

  function adminDetailHTML(detail) {
    const suspicious = (detail.evaluations || []).some((ev) => ev.is_suspicious);
    return `
      <div class="meta-strip">${badge(detail.status)}${suspicious ? badge("suspicious", "Suspicious flag") : ""}${detail.finalized_at ? badge("active", "Finalized") : ""}
        <span class="muted text-xs">Submitted ${esc(fmtDate(detail.submitted_at))} · server time</span></div>
      <div class="detail-grid mb-3">
        <div class="detail-fact"><div class="k">Participant</div><div class="v">${esc(detail.participant_code)} · ${esc(detail.participant_name)}<br><span class="muted">${esc(detail.college)}</span></div></div>
        <div class="detail-fact"><div class="k">Challenge</div><div class="v">${esc(detail.challenge_title)}<br><span class="muted">Attempt #${esc(detail.attempt_number)} · ${esc(detail.max_marks)} marks</span></div></div>
        <div class="detail-fact"><div class="k">Submitted coordinates</div><div class="v">${detail.latitude !== null && detail.longitude !== null ? `${esc(detail.latitude)}, ${esc(detail.longitude)}` : '<span class="muted">Not provided</span>'}</div></div>
        <div class="detail-fact"><div class="k">Finalized</div><div class="v">${detail.finalized_at ? esc(fmtDate(detail.finalized_at)) : '<span class="muted">Not finalized</span>'}</div></div>
      </div>
      ${detail.status === "rejected" && detail.rejected_reason ? `<div class="alert alert-error mb-3"><i data-lucide="ban"></i><span><strong>Rejected:</strong> ${esc(detail.rejected_reason)}</span></div>` : ""}
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Participant answers</span>${detail.image_url ? `<a class="text-xs" href="${esc(detail.image_url)}" target="_blank" rel="noopener noreferrer">Open challenge image <i data-lucide="external-link" style="display:inline;width:12px;height:12px;vertical-align:-1px;"></i></a>` : ""}</div>
        ${answerBlocksHTML(detail.answers)}
      </div>
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Evidence links</span><span class="muted text-xs">Opened only in your browser — never fetched by the server</span></div>
        ${evidenceBlocksHTML(detail.evidence)}
      </div>
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Investigation methodology</span></div>
        <div class="pre-wrap" style="font-size:.86rem;color:#cbd5e1;">${esc(detail.methodology)}</div>
      </div>
      <div class="detail-block">
        <div class="detail-block-head"><span class="detail-block-title">Official answer key</span><span class="badge badge-accent">Confidential</span></div>
        <div class="pre-wrap" style="font-size:.86rem;color:#cbd5e1;">${detail.official_answer_key ? esc(detail.official_answer_key) : "No answer key summary recorded."}</div>
      </div>
      <div class="form-section-title"><span>Judge evaluations</span><span class="subtle">${(detail.evaluations || []).length} recorded</span></div>
      <div id="admin-evaluations-list">${evaluationCardsHTML(detail)}</div>`;
  }

  function openRejectDialog(detail, parentLayer, onChanged) {
    const layer = openModal({
      size: "sm",
      eyebrow: "Administrative action",
      title: "Reject submission",
      subtitle: `${detail.participant_code} · ${detail.challenge_title} · Attempt #${detail.attempt_number}`,
      content: `<div id="reject-alert" class="alert" role="alert" hidden></div>
        <form id="reject-form" class="form-grid">
          <div>
            <label for="reject-reason">Reason for rejection</label>
            <textarea id="reject-reason" rows="4" minlength="3" maxlength="1000" placeholder="Explain why this attempt is not valid. This is stored in the audit log."></textarea>
            <div class="field-hint">If this submission was finalized, its score is removed from the leaderboard. Judge evaluations are kept for audit.</div>
          </div>
        </form>`,
      footer: `<button type="button" class="btn btn-secondary" data-modal-cancel>Cancel</button><button type="submit" form="reject-form" class="btn btn-danger" id="reject-submit"><i data-lucide="ban"></i>Reject submission</button>`
    });
    const form = layer.querySelector("#reject-form");
    const alertBox = layer.querySelector("#reject-alert");
    const submit = layer.querySelector("#reject-submit");
    layer.querySelector("[data-modal-cancel]")?.addEventListener("click", () => layer.close());
    window.setTimeout(() => layer.querySelector("#reject-reason")?.focus(), 40);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const reason = layer.querySelector("#reject-reason").value.trim();
      if (reason.length < 3) return showFormAlert(alertBox, "Enter a rejection reason of at least 3 characters.", "error");
      setBusy(submit, true, "Rejecting…");
      try {
        const result = await POA.api.post(`/admin/submissions/${detail.id}/reject`, { reason });
        toast(result.message, "success");
        layer.close();
        parentLayer.close();
        if (typeof onChanged === "function") await onChanged(); else window.location.reload();
      } catch (error) {
        showFormAlert(alertBox, error.message, "error");
        setBusy(submit, false);
      }
    });
  }

  async function openSubmissionModal(id, onChanged) {
    let detail;
    try {
      detail = await POA.api.get(`/admin/submissions/${id}`);
    } catch (error) {
      toast(error.message, "error");
      return;
    }
    const reload = typeof onChanged === "function" ? onChanged : () => window.location.reload();
    const footer = `<span class="left">${detail.status === "rejected" ? '<span class="muted text-xs">Rejected submissions are excluded from scores.</span>' : '<span class="muted text-xs">Finalising an evaluation recalculates the leaderboard immediately.</span>'}</span>
      ${detail.status === "rejected"
        ? '<button type="button" class="btn btn-secondary" data-reopen-submission><i data-lucide="rotate-ccw"></i>Reopen submission</button>'
        : '<button type="button" class="btn btn-danger" data-reject-submission><i data-lucide="ban"></i>Reject submission</button>'}
      <button type="button" class="btn btn-secondary" data-modal-close>Close</button>`;
    const layer = openModal({
      size: "xl",
      eyebrow: "Submission review",
      title: `${detail.challenge_title} · Attempt ${detail.attempt_number}`,
      subtitle: `${detail.participant_code} · ${detail.participant_name} · ${detail.college}`,
      content: adminDetailHTML(detail),
      footer
    });
    icons();
    layer.querySelector("[data-modal-close]")?.addEventListener("click", () => layer.close());

    layer.querySelectorAll("[data-finalize-eval]").forEach((button) => {
      button.addEventListener("click", async () => {
        const ok = await confirmDialog({
          title: "Finalize this evaluation?",
          message: "These marks become the counting score for this submission. The participant's best valid finalized attempt per challenge is recalculated immediately.",
          confirmLabel: "Finalize evaluation"
        });
        if (!ok) return;
        setBusy(button, true, "Finalizing…");
        try {
          const result = await POA.api.post(`/admin/submissions/${detail.id}/finalize`, { evaluation_id: button.dataset.finalizeEval });
          toast(result.message, "success");
          layer.close();
          await reload();
        } catch (error) {
          toast(error.message, "error");
          setBusy(button, false);
        }
      });
    });

    layer.querySelector("[data-unfinalize]")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const ok = await confirmDialog({
        title: "Remove finalization?",
        message: "The submission returns to review and its counting score is recalculated. Existing judge evaluations are kept and can be finalized again later.",
        confirmLabel: "Unfinalize",
        tone: "danger"
      });
      if (!ok) return;
      setBusy(button, true, "");
      try {
        const result = await POA.api.post(`/admin/submissions/${detail.id}/unfinalize`, undefined);
        toast(result.message, "success");
        layer.close();
        await reload();
      } catch (error) {
        toast(error.message, "error");
        setBusy(button, false);
      }
    });

    layer.querySelector("[data-reject-submission]")?.addEventListener("click", () => openRejectDialog(detail, layer, reload));

    layer.querySelector("[data-reopen-submission]")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const ok = await confirmDialog({
        title: "Reopen rejected submission?",
        message: "The submission returns to review. It is not counted toward any score until an evaluation is finalized again.",
        confirmLabel: "Reopen submission"
      });
      if (!ok) return;
      setBusy(button, true, "");
      try {
        const result = await POA.api.post(`/admin/submissions/${detail.id}/reopen`, undefined);
        toast(result.message, "success");
        layer.close();
        await reload();
      } catch (error) {
        toast(error.message, "error");
        setBusy(button, false);
      }
    });
  }

  // ======================================================================
  // Submissions list
  // ======================================================================
  function summaryRowCells(item) {
    return `<td><span class="cell-primary">${esc(item.participant_code)}</span><span class="cell-sub">${esc(item.participant_name)} · ${esc(item.college)}</span></td>
      <td>${esc(item.challenge_title)}</td>
      <td class="mono">#${esc(item.attempt_number)}</td>
      <td class="nowrap">${esc(fmtDate(item.submitted_at))}</td>
      <td>${badge(item.status)}${item.is_suspicious ? ` ${badge("suspicious", "Flagged")}` : ""}</td>`;
  }

  async function populateChallengeSelect(selectId, includeAll) {
    const select = document.getElementById(selectId);
    if (!select) return;
    try {
      const data = await POA.api.get("/admin/challenges?page_size=100");
      select.innerHTML = `${includeAll ? '<option value="">All challenges</option>' : '<option value="">All challenges</option>'}${data.items.map((item) => `<option value="${esc(item.id)}">${esc(item.title)}</option>`).join("")}`;
    } catch (error) { /* non-critical filter */ }
  }

  async function initSubmissions() {
    await populateChallengeSelect("submission-challenge");
    const table = document.getElementById("submissions-table");
    const pagination = document.getElementById("submissions-pagination");
    const state = { page: 1, page_size: 15, search: "", status: "", challenge_id: "" };

    async function load() {
      table.innerHTML = loadingHTML("Loading submissions…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.search) params.set("search", state.search);
      if (state.status) params.set("status", state.status);
      if (state.challenge_id) params.set("challenge_id", state.challenge_id);
      let data;
      try {
        data = await POA.api.get(`/admin/submissions?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; icons(); bindRetry(table, load); return;
      }
      if (!data.items.length) {
        table.innerHTML = emptyState({ icon: "file-text", title: "No submissions found", text: "No attempts match these filters yet." });
        icons();
      } else {
        table.innerHTML = `<table class="data-table">
          <thead><tr><th>Participant</th><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Status</th><th>Evaluations</th><th>Final score</th><th class="text-right">Action</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            ${summaryRowCells(item)}
            <td>${esc(item.completed_evaluation_count)} completed<span class="cell-sub">${esc(item.evaluation_count)} recorded</span></td>
            <td>${item.final_score === null || item.final_score === undefined ? '<span class="muted">—</span>' : `<strong class="mono">${esc(fmtNumber(item.final_score))}</strong>`}</td>
            <td class="text-right"><button type="button" class="btn btn-secondary btn-sm" data-review-submission="${esc(item.id)}"><i data-lucide="eye"></i>Review</button></td>
          </tr>`).join("")}</tbody></table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      table.querySelectorAll("[data-review-submission]").forEach((button) => {
        button.addEventListener("click", () => openSubmissionModal(button.dataset.reviewSubmission, load));
      });
    }

    document.getElementById("submission-search")?.addEventListener("input", debounce((event) => { state.search = event.target.value.trim(); state.page = 1; load(); }, 320));
    document.getElementById("submission-challenge")?.addEventListener("change", (event) => { state.challenge_id = event.target.value; state.page = 1; load(); });
    document.getElementById("submission-status")?.addEventListener("change", (event) => { state.status = event.target.value; state.page = 1; load(); });
    await load();
  }

  // ======================================================================
  // Evaluation management list
  // ======================================================================
  async function initEvaluations() {
    const table = document.getElementById("evaluations-table");
    const pagination = document.getElementById("evaluations-pagination");
    const state = { page: 1, page_size: 15, search: "", status: "under_review" };

    async function load() {
      table.innerHTML = loadingHTML("Loading evaluation queue…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.search) params.set("search", state.search);
      if (state.status) params.set("status", state.status);
      let data;
      try {
        data = await POA.api.get(`/admin/submissions?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; icons(); bindRetry(table, load); return;
      }
      if (!data.items.length) {
        table.innerHTML = emptyState({
          icon: "clipboard-check",
          title: state.status === "under_review" ? "Nothing waiting for finalisation" : "No submissions match this view",
          text: state.status === "under_review" ? "Submissions appear here after a judge saves an evaluation, or while they are under review." : "Try another status or clear the search."
        });
        icons();
      } else {
        table.innerHTML = `<table class="data-table">
          <thead><tr><th>Participant</th><th>Challenge</th><th>Attempt</th><th>Submitted</th><th>Status</th><th>Evaluations</th><th>Flags</th><th>Final score</th><th class="text-right">Action</th></tr></thead>
          <tbody>${data.items.map((item) => `<tr>
            ${summaryRowCells(item)}
            <td>${esc(item.completed_evaluation_count)} completed<span class="cell-sub">${esc(item.evaluation_count)} recorded</span></td>
            <td>${item.is_suspicious ? badge("suspicious", "Suspicious") : '<span class="muted">—</span>'}</td>
            <td>${item.final_score === null || item.final_score === undefined ? '<span class="muted">—</span>' : `<strong class="mono">${esc(fmtNumber(item.final_score))}</strong>`}</td>
            <td class="text-right"><button type="button" class="btn btn-primary btn-sm" data-eval-review="${esc(item.id)}"><i data-lucide="clipboard-check"></i>${item.finalized_evaluation_id ? "Review" : "Finalize"}</button></td>
          </tr>`).join("")}</tbody></table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      table.querySelectorAll("[data-eval-review]").forEach((button) => {
        button.addEventListener("click", () => openSubmissionModal(button.dataset.evalReview, load));
      });
    }

    document.getElementById("eval-search")?.addEventListener("input", debounce((event) => { state.search = event.target.value.trim(); state.page = 1; load(); }, 320));
    document.getElementById("eval-status")?.addEventListener("change", (event) => { state.status = event.target.value; state.page = 1; load(); });
    await load();
  }

  // ======================================================================
  // Private leaderboard
  // ======================================================================
  async function initLeaderboard() {
    const table = document.getElementById("leaderboard-table");
    const pagination = document.getElementById("leaderboard-pagination");
    const summary = document.getElementById("leaderboard-summary");
    const exportButton = document.getElementById("leaderboard-export-btn");
    const state = { page: 1, page_size: 15, search: "", college: "", sort: "rank", order: "asc" };

    function queryParams(includePage) {
      const params = new URLSearchParams();
      if (includePage) { params.set("page", state.page); params.set("page_size", state.page_size); }
      if (state.search) params.set("search", state.search);
      if (state.college) params.set("college", state.college);
      params.set("sort", state.sort);
      params.set("order", state.order);
      return params.toString();
    }

    async function load() {
      table.innerHTML = loadingHTML("Calculating standings…");
      let data;
      try {
        data = await POA.api.get(`/admin/leaderboard?${queryParams(true)}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; summary.textContent = "Could not load standings."; icons(); bindRetry(table, load); return;
      }
      summary.textContent = `${data.total} ranked participant${data.total === 1 ? "" : "s"} · ${data.total_published_challenges} published challenge${data.total_published_challenges === 1 ? "" : "s"} · ${fmtNumber(data.max_available)} maximum available marks · Updated ${fmtDate(data.generated_at)}`;
      if (!data.entries.length) {
        table.innerHTML = emptyState({ icon: "bar-chart-3", title: "No participants to rank", text: "The leaderboard fills as active participants register and evaluations are finalized." });
        icons();
      } else {
        table.innerHTML = `<table class="data-table leaderboard-table">
          <thead><tr><th>Rank</th><th>Participant ID</th><th>Participant name</th><th>College</th><th class="text-right">Total score</th><th class="text-right">Max available</th><th>Percentage</th><th>Challenges completed</th><th>Evaluation status</th><th>Last submission</th></tr></thead>
          <tbody>${data.entries.map((entry) => {
            const pct = Math.max(0, Math.min(100, Number(entry.percentage) || 0));
            return `<tr>
              <td><span class="badge ${entry.rank <= 3 ? "badge-accent" : "badge-neutral"}" style="min-width:32px;justify-content:center;">#${esc(entry.rank)}</span></td>
              <td><span class="mono" style="color:var(--accent);font-weight:600;">${esc(entry.participant_code)}</span></td>
              <td><span class="cell-primary">${esc(entry.participant_name)}</span></td>
              <td>${esc(entry.college)}</td>
              <td class="text-right"><strong class="mono" title="Evidence score ${esc(fmtNumber(entry.evidence_score))} · Geographical accuracy ${esc(fmtNumber(entry.geo_accuracy_score))}">${esc(fmtNumber(entry.total_score))}</strong></td>
              <td class="text-right mono">${esc(fmtNumber(data.max_available))}</td>
              <td><div class="score-bar-wrap"><div class="progress-track"><div class="progress-fill" style="width:${pct}%;"></div></div><span class="pct">${esc(fmtNumber(entry.percentage))}%</span></div></td>
              <td class="mono">${esc(entry.challenges_completed)} / ${esc(data.total_published_challenges)}</td>
              <td>${badge(entry.evaluation_status === "Complete" ? "active" : entry.evaluation_status === "In Progress" ? "under_review" : "neutral", entry.evaluation_status)}</td>
              <td class="nowrap">${entry.last_submission_at ? esc(fmtDate(entry.last_submission_at)) : '<span class="muted">—</span>'}</td>
            </tr>`;
          }).join("")}</tbody></table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
    }

    exportButton?.addEventListener("click", async () => {
      setBusy(exportButton, true, "Exporting…");
      try {
        const filename = await POA.api.download(`/admin/leaderboard/export?${queryParams(false)}`, "photo-osint-leaderboard.csv");
        toast(`Export ready: ${filename}`, "success");
      } catch (error) {
        toast(error.message, "error");
      } finally {
        setBusy(exportButton, false);
      }
    });

    document.getElementById("leaderboard-search")?.addEventListener("input", debounce((event) => { state.search = event.target.value.trim(); state.page = 1; load(); }, 320));
    document.getElementById("leaderboard-college")?.addEventListener("input", debounce((event) => { state.college = event.target.value.trim(); state.page = 1; load(); }, 320));
    document.getElementById("leaderboard-sort")?.addEventListener("change", (event) => { state.sort = event.target.value; state.page = 1; load(); });
    document.getElementById("leaderboard-order")?.addEventListener("change", (event) => { state.order = event.target.value; state.page = 1; load(); });
    await load();
  }

  // ======================================================================
  // Reports
  // ======================================================================
  async function initReports() {
    const container = document.getElementById("reports-content");
    document.querySelectorAll("[data-export-report]").forEach((button) => {
      button.addEventListener("click", async () => {
        const type = button.dataset.exportReport;
        setBusy(button, true, "Exporting…");
        try {
          const filename = await POA.api.download(`/admin/reports/export?type=${encodeURIComponent(type)}`, `photo-osint-${type}.csv`);
          toast(`Export ready: ${filename}`, "success");
        } catch (error) {
          toast(error.message, "error");
        } finally {
          setBusy(button, false);
        }
      });
    });

    async function load() {
      container.innerHTML = loadingHTML("Building reports…");
      let data;
      try {
        data = await POA.api.get("/admin/reports");
      } catch (error) {
        container.innerHTML = errorBlock(error.message, "Retry"); icons(); bindRetry(container, load); return;
      }
      const bucketMax = Math.max(1, ...data.score_distribution.map((bucket) => Number(bucket.count) || 0));
      const distribution = data.score_distribution.map((bucket) => `<div class="bar-row">
        <span class="bar-label">${esc(bucket.label)}</span>
        <div class="progress-track"><div class="progress-fill blue" style="width:${Math.round(((Number(bucket.count) || 0) / bucketMax) * 100)}%;"></div></div>
        <span class="bar-value">${esc(bucket.count)}</span>
      </div>`).join("");
      const pipelineMax = Math.max(1, Number(data.total_submissions) || 0);
      const challengeRows = data.challenges.length ? `<div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Challenge</th><th>Status</th><th>Difficulty</th><th class="text-right">Max marks</th><th class="text-right">Submissions</th><th class="text-right">Participants</th><th class="text-right">Finalized</th><th class="text-right">Average</th><th class="text-right">Highest</th></tr></thead>
          <tbody>${data.challenges.map((c) => `<tr>
            <td><span class="cell-primary">${esc(c.title)}</span><span class="cell-sub">${esc(U.categoryLabel(c.category))}</span></td>
            <td>${badge(c.status)}</td>
            <td>${diffBadge(c.difficulty)}</td>
            <td class="text-right mono">${esc(c.max_marks)}</td>
            <td class="text-right mono">${esc(c.submissions)}</td>
            <td class="text-right mono">${esc(c.participants_attempted)}</td>
            <td class="text-right mono">${esc(c.finalized_submissions)}</td>
            <td class="text-right mono">${c.average_score === null ? '<span class="muted">—</span>' : esc(fmtNumber(c.average_score))}</td>
            <td class="text-right mono">${c.highest_score === null ? '<span class="muted">—</span>' : esc(fmtNumber(c.highest_score))}</td>
          </tr>`).join("")}</tbody>
        </table></div>` : emptyState({ icon: "images", title: "No challenges yet", text: "Challenge performance appears after challenges are created." });

      container.innerHTML = `
        <div class="stats-grid">
          ${statCard({ icon: "users", label: "Registered participants", value: data.participants_registered, meta: `${data.participants_with_submissions} submitted at least once`, tone: "emerald" })}
          ${statCard({ icon: "activity", label: "Participation rate", value: `${fmtNumber(data.participation_rate)}%`, meta: "Participants with at least one attempt", tone: "sky" })}
          ${statCard({ icon: "file-text", label: "Submissions", value: data.total_submissions, meta: `${data.pending_submissions} pending · ${data.rejected_submissions} rejected`, tone: "amber" })}
          ${statCard({ icon: "clipboard-check", label: "Evaluated submissions", value: `${fmtNumber(data.evaluation_completion_rate)}%`, meta: `${data.evaluated_submissions} of ${data.total_submissions} finalised`, tone: "rose" })}
        </div>
        <div class="grid-2 mb-4">
          <section class="card">
            <div class="card-head"><div><h2>Score distribution</h2><p>Active participants grouped by their current overall percentage.</p></div></div>
            <div class="card-body"><div class="bar-list">${distribution}</div></div>
          </section>
          <section class="card">
            <div class="card-head"><div><h2>Evaluation pipeline</h2><p>Submission counts by evaluation state, and the total number of judge evaluations recorded.</p></div></div>
            <div class="card-body">
              <div class="progress-summary">
                <div class="progress-row"><span class="muted text-sm" style="width:92px;">Finalised</span><div class="progress-track"><div class="progress-fill" style="width:${Math.round((data.evaluated_submissions / pipelineMax) * 100)}%;"></div></div><span class="progress-value">${esc(data.evaluated_submissions)}</span></div>
                <div class="progress-row"><span class="muted text-sm" style="width:92px;">Pending</span><div class="progress-track"><div class="progress-fill amber" style="width:${Math.round((data.pending_submissions / pipelineMax) * 100)}%;"></div></div><span class="progress-value">${esc(data.pending_submissions)}</span></div>
                <div class="progress-row"><span class="muted text-sm" style="width:92px;">Rejected</span><div class="progress-track"><div class="progress-fill blue" style="width:${Math.round((data.rejected_submissions / pipelineMax) * 100)}%;"></div></div><span class="progress-value">${esc(data.rejected_submissions)}</span></div>
                <div class="divider"></div>
                <div class="pipeline-grid">
                  <div class="pipeline-item"><div class="lbl">Judge evaluations</div><div class="num">${esc(data.total_evaluations)}</div></div>
                  <div class="pipeline-item"><div class="lbl">Completed</div><div class="num text-success">${esc(data.completed_evaluations)}</div></div>
                  <div class="pipeline-item"><div class="lbl">Participants</div><div class="num">${esc(data.participants_registered)}</div></div>
                </div>
                <div class="mini-note"><i data-lucide="info"></i><span>Generated ${esc(fmtDate(data.generated_at))} from live competition data. Export CSV files for an offline snapshot.</span></div>
              </div>
            </div>
          </section>
        </div>
        <section class="card table-card">
          <div class="card-head"><div><h2>Challenge performance</h2><p>Attempts, finalisation and selected challenge scores across every challenge.</p></div></div>
          <div style="margin-top:12px;">${challengeRows}</div>
        </section>`;
      icons();
    }
    await load();
  }

  // ======================================================================
  // Audit logs
  // ======================================================================
  async function initAudit() {
    const table = document.getElementById("audit-table");
    const pagination = document.getElementById("audit-pagination");
    const actionSelect = document.getElementById("audit-action");
    const state = { page: 1, page_size: 25, search: "", action: "" };

    function summarize(details) {
      if (!details || typeof details !== "object") return "—";
      const entries = Object.entries(details).filter(([, value]) => value !== null && value !== undefined && typeof value !== "object");
      if (!entries.length) return Object.keys(details).length ? "{…}" : "—";
      return entries.slice(0, 3).map(([key, value]) => `${key}=${String(value)}`).join(" · ");
    }

    async function load() {
      table.innerHTML = loadingHTML("Loading audit trail…");
      const params = new URLSearchParams({ page: state.page, page_size: state.page_size });
      if (state.search) params.set("search", state.search);
      if (state.action) params.set("action", state.action);
      let data;
      try {
        data = await POA.api.get(`/admin/audit-logs?${params.toString()}`);
      } catch (error) {
        table.innerHTML = errorBlock(error.message, "Retry"); pagination.innerHTML = ""; icons(); bindRetry(table, load); return;
      }
      const current = actionSelect.value;
      actionSelect.innerHTML = `<option value="">All actions</option>${(data.actions || []).map((action) => `<option value="${esc(action)}" ${action === current ? "selected" : ""}>${esc(action)}</option>`).join("")}`;

      if (!data.items.length) {
        table.innerHTML = emptyState({ icon: "scroll-text", title: "No audit entries found", text: "No log entry matches these filters." });
        icons();
      } else {
        table.innerHTML = `<table class="data-table" style="min-width:980px;">
          <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th><th>IP address</th><th></th></tr></thead>
          <tbody>${data.items.map((log) => `<tr>
            <td class="nowrap">${esc(fmtDate(log.created_at))}</td>
            <td>${log.actor_name || log.actor_user_id ? `<span class="cell-primary">${esc(log.actor_name || "System / account")}</span>` : '<span class="muted">Unauthenticated</span>'}${log.actor_role ? `<span class="cell-sub">${esc(humanizeKey(log.actor_role))}</span>` : ""}</td>
            <td><span class="badge badge-blue mono" style="letter-spacing:0;">${esc(log.action)}</span></td>
            <td>${esc(log.entity_type)}${log.entity_id ? `<span class="cell-sub mono">${esc(log.entity_id.length > 18 ? `${log.entity_id.slice(0, 8)}…${log.entity_id.slice(-6)}` : log.entity_id)}</span>` : ""}</td>
            <td><span class="audit-details" title="${esc(JSON.stringify(log.details || {}))}">${esc(summarize(log.details))}</span></td>
            <td class="mono text-xs">${esc(log.ip_address || "—")}</td>
            <td class="text-right"><button type="button" class="btn btn-secondary btn-sm" data-audit-details="${esc(log.id)}"><i data-lucide="braces"></i>JSON</button></td>
          </tr>`).join("")}</tbody></table>`;
        icons();
      }
      renderPagination(pagination, data, (page) => { state.page = page; load(); });
      const byId = new Map(data.items.map((item) => [item.id, item]));
      table.querySelectorAll("[data-audit-details]").forEach((button) => {
        button.addEventListener("click", () => {
          const log = byId.get(button.dataset.auditDetails);
          if (!log) return;
          const layer = openModal({
            size: "md",
            eyebrow: "Audit entry",
            title: log.action,
            subtitle: `${fmtDate(log.created_at)} · ${log.actor_name || "Unauthenticated"}${log.actor_role ? ` (${log.actor_role})` : ""}`,
            content: `<div class="detail-grid mb-3">
                <div class="detail-fact"><div class="k">Entity</div><div class="v">${esc(log.entity_type)}${log.entity_id ? ` · ${esc(log.entity_id)}` : ""}</div></div>
                <div class="detail-fact"><div class="k">IP address</div><div class="v">${esc(log.ip_address || "Not recorded")}</div></div>
              </div>
              <pre class="audit-json">${esc(JSON.stringify(log.details || {}, null, 2))}</pre>`,
            footer: '<button type="button" class="btn btn-secondary" data-modal-close>Close</button>'
          });
          layer.querySelector("[data-modal-close]")?.addEventListener("click", () => layer.close());
        });
      });
    }

    document.getElementById("audit-search")?.addEventListener("input", debounce((event) => { state.search = event.target.value.trim(); state.page = 1; load(); }, 320));
    actionSelect?.addEventListener("change", (event) => { state.action = event.target.value; state.page = 1; load(); });
    document.getElementById("audit-refresh-btn")?.addEventListener("click", () => load());
    await load();
  }

  // ======================================================================
  // Settings
  // ======================================================================
  async function initSettings() {
    const platformForm = document.getElementById("platform-settings-form");
    const platformAlert = document.getElementById("platform-settings-alert");
    const platformSubmit = document.getElementById("platform-settings-submit");
    const accountCard = document.getElementById("admin-account-card");
    const passwordForm = document.getElementById("settings-password-form");
    const passwordAlert = document.getElementById("settings-password-alert");
    const passwordSubmit = document.getElementById("settings-password-submit");

    async function load() {
      try {
        const data = await POA.api.get("/admin/settings");
        document.getElementById("participant-id-year").value = data.participant_id_year;
        document.getElementById("results-visible").checked = Boolean(data.results_visible);
        accountCard.innerHTML = `<div class="person-line mb-3">
            <div class="avatar">${esc(U.initials(data.admin_name))}</div>
            <div class="who"><strong>${esc(data.admin_name)}</strong><span>${esc(data.admin_email)}</span></div>
          </div>
          <div class="detail-grid">
            <div class="detail-fact"><div class="k">Username</div><div class="v mono">${esc(data.admin_username)}</div></div>
            <div class="detail-fact"><div class="k">Role</div><div class="v">${badge("active", "Administrator")}</div></div>
            <div class="detail-fact"><div class="k">Results visibility</div><div class="v">${data.results_visible ? "Released to participants" : "Private to organizers"}</div></div>
            <div class="detail-fact"><div class="k">Participant ID year</div><div class="v mono">POA-${esc(data.participant_id_year)}-###</div></div>
          </div>`;
        icons();
      } catch (error) {
        accountCard.innerHTML = errorBlock(error.message, "Retry");
        icons();
        bindRetry(accountCard, load);
      }
    }

    platformForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(platformAlert, "");
      const year = Number(document.getElementById("participant-id-year").value);
      if (!Number.isInteger(year) || year < 2020 || year > 2100) {
        return showFormAlert(platformAlert, "Participant ID year must be a whole number between 2020 and 2100.", "error");
      }
      setBusy(platformSubmit, true, "Saving…");
      try {
        await POA.api.patch("/admin/settings", { participant_id_year: year, results_visible: document.getElementById("results-visible").checked });
        toast("Platform settings saved.", "success");
        showFormAlert(platformAlert, "Platform settings updated.", "success");
        await load();
      } catch (error) {
        showFormAlert(platformAlert, error.message, "error");
      } finally {
        setBusy(platformSubmit, false);
      }
    });

    passwordForm?.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(passwordAlert, "");
      const current = document.getElementById("settings-current-password").value;
      const next = document.getElementById("settings-new-password").value;
      const confirm = document.getElementById("settings-confirm-password").value;
      if (!current) return showFormAlert(passwordAlert, "Enter your current password.", "error");
      if (next.length < 10) return showFormAlert(passwordAlert, "The new password must be at least 10 characters long.", "error");
      if (next !== confirm) return showFormAlert(passwordAlert, "The new passwords do not match.", "error");
      setBusy(passwordSubmit, true, "Updating…");
      try {
        const result = await POA.api.post("/auth/change-password", { current_password: current, new_password: next });
        POA.api.auth.setToken(result.access_token);
        passwordForm.reset();
        showFormAlert(passwordAlert, "Password updated. All other sessions have been signed out.", "success");
        toast("Password updated.", "success");
      } catch (error) {
        showFormAlert(passwordAlert, error.message, "error");
      } finally {
        setBusy(passwordSubmit, false);
      }
    });

    await load();
  }

  // ======================================================================
  // Dispatch
  // ======================================================================
  (async function start() {
    let user;
    try {
      user = await POA.shell.init();
    } catch (error) {
      return;
    }
    const page = document.body.dataset.page;
    try {
      switch (page) {
        case "dashboard": await initDashboard(); break;
        case "competition": await initCompetition(); break;
        case "participants": await initParticipants(); break;
        case "judges": await initJudges(); break;
        case "challenges": await initChallenges(); break;
        case "submissions": await initSubmissions(); break;
        case "evaluations": await initEvaluations(); break;
        case "leaderboard": await initLeaderboard(); break;
        case "reports": await initReports(); break;
        case "audit": await initAudit(); break;
        case "settings": await initSettings(); break;
        default: break;
      }
    } catch (error) {
      toast(error.message || "The page could not be loaded.", "error");
    }
  })();
})();
