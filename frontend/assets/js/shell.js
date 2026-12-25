/* global window, document, sessionStorage */
(function () {
  "use strict";
  const POA = (window.POA = window.POA || {});
  const { esc, icons, initials, toast } = POA.ui;

  const HOME = { admin: "/admin/dashboard.html", participant: "/participant/dashboard.html", judge: "/judge/dashboard.html" };

  const NAV = {
    admin: [
      { key: "dashboard", label: "Dashboard", href: "/admin/dashboard.html", icon: "layout-dashboard" },
      { key: "competition", label: "Competition Settings", href: "/admin/competition.html", icon: "trophy" },
      { key: "participants", label: "Participants", href: "/admin/participants.html", icon: "users" },
      { key: "judges", label: "Judges", href: "/admin/judges.html", icon: "scale" },
      { key: "challenges", label: "Challenge Management", href: "/admin/challenges.html", icon: "image" },
      { key: "submissions", label: "Submissions", href: "/admin/submissions.html", icon: "file-text" },
      { key: "evaluations", label: "Evaluation Management", href: "/admin/evaluations.html", icon: "clipboard-check" },
      { key: "leaderboard", label: "Private Leaderboard", href: "/admin/leaderboard.html", icon: "bar-chart-3", tag: "Private" },
      { key: "reports", label: "Reports", href: "/admin/reports.html", icon: "file-bar-chart" },
      { key: "audit", label: "Audit Logs", href: "/admin/audit.html", icon: "scroll-text" },
      { key: "settings", label: "Settings", href: "/admin/settings.html", icon: "settings" }
    ],
    participant: [
      { key: "dashboard", label: "Dashboard", href: "/participant/dashboard.html", icon: "layout-dashboard" },
      { key: "challenges", label: "All Challenges", href: "/participant/challenges.html", icon: "images" },
      { key: "challenge-view", label: "Challenge Workspace", href: "/participant/challenges.html", icon: "scan-search", activeOn: [] },
      { key: "submissions", label: "My Submissions", href: "/participant/submissions.html", icon: "file-text" },
      { key: "results", label: "My Results", href: "/participant/results.html", icon: "award" },
      { key: "profile", label: "Profile", href: "/participant/profile.html", icon: "circle-user" }
    ],
    judge: [
      { key: "dashboard", label: "Dashboard", href: "/judge/dashboard.html", icon: "layout-dashboard" },
      { key: "submissions", label: "Assigned Submissions", href: "/judge/submissions.html", icon: "inbox", activePages: ["submissions", "evaluation"] },
      { key: "review", label: "Review Submission", href: "/judge/submissions.html?status=submitted", icon: "clipboard-check" },
      { key: "history", label: "Evaluation History", href: "/judge/history.html", icon: "history" }
    ]
  };

  const TITLES = {
    admin: {
      dashboard: "Operations Dashboard", competition: "Competition Settings", participants: "Participants", judges: "Judges",
      challenges: "Challenge Management", submissions: "Submissions", evaluations: "Evaluation Management",
      leaderboard: "Private Leaderboard", reports: "Reports", audit: "Audit Logs", settings: "Settings"
    },
    participant: {
      dashboard: "Dashboard", challenges: "All Challenges", "challenge-view": "Challenge Workspace",
      submissions: "My Submissions", results: "My Results", profile: "Profile"
    },
    judge: {
      dashboard: "Dashboard", submissions: "Assigned Submissions", evaluation: "Review Submission", history: "Evaluation History"
    }
  };

  const ROLE_LABELS = { admin: "Admin Console", participant: "Participant Portal", judge: "Judge Console" };
  const ROLE_ICONS = { admin: "shield-check", participant: "user-round", judge: "scale" };

  function renderSidebar(user, role, activeKey) {
    const sidebar = document.getElementById("sidebar");
    if (!sidebar) return;
    const items = NAV[role] || [];
    const subtitle = role === "participant" ? (user.participant_code || user.username) : user.username;
    const navHTML = items.map((item) => {
      if (item.key === "challenge-view") return "";
      const active = item.key === activeKey;
      return `<a class="nav-link ${active ? "active" : ""}" href="${item.href}" ${active ? 'aria-current="page"' : ""}>
        <i data-lucide="${item.icon}"></i><span>${esc(item.label)}</span>${item.tag ? `<span class="nav-tag">${esc(item.tag)}</span>` : ""}
      </a>`;
    }).join("");

    sidebar.innerHTML = `
      <a class="sidebar-brand" href="${HOME[role]}" aria-label="PHOTO OSINT ARENA home">
        <img src="/assets/images/logo.svg" alt="">
        <span class="brand-text">
          <span class="brand-title">PHOTO OSINT <em>ARENA</em></span>
          <span class="brand-tag">Investigate · Discover · Verify</span>
        </span>
      </a>
      <div class="sidebar-role"><span class="role-chip"><i data-lucide="${ROLE_ICONS[role]}"></i>${esc(ROLE_LABELS[role])}</span></div>
      <nav class="sidebar-nav" aria-label="Primary navigation">${navHTML}</nav>
      <div class="sidebar-footer">
        <div class="sidebar-user">
          <div class="avatar" aria-hidden="true">${esc(initials(user.full_name))}</div>
          <div class="who"><strong>${esc(user.full_name)}</strong><span>${esc(subtitle)}</span></div>
        </div>
        <button type="button" class="btn btn-ghost btn-block" id="logout-button"><i data-lucide="log-out"></i>Log out</button>
      </div>`;
  }

  function renderTopbar(user, role, title) {
    const topbar = document.getElementById("topbar");
    if (!topbar) return;
    topbar.innerHTML = `
      <div class="topbar-left">
        <button type="button" class="icon-btn mobile-menu" id="mobile-menu-button" aria-label="Open navigation"><i data-lucide="menu"></i></button>
        <div class="topbar-title">
          <span class="eyebrow">${esc(ROLE_LABELS[role])}</span>
          <h2>${esc(title)}</h2>
        </div>
      </div>
      <div class="topbar-right">
        <div class="topbar-user">
          <div class="avatar" aria-hidden="true">${esc(initials(user.full_name))}</div>
          <div class="who"><strong>${esc(user.full_name)}</strong><span>${esc(role === "participant" ? (user.participant_code || "Participant") : (role === "admin" ? "Organizer" : "Judge"))}</span></div>
        </div>
      </div>`;
  }

  function closeMobileSidebar() {
    document.body.classList.remove("sidebar-open");
  }

  async function init() {
    const role = document.body.dataset.role;
    const page = document.body.dataset.page;
    if (!role || !page) throw new Error("Shell configuration is missing.");
    if (!POA.api.auth.getToken()) {
      window.location.replace("/login.html");
      throw new Error("Authentication required.");
    }
    const user = await POA.api.get("/auth/me");
    if (user.must_change_password) {
      sessionStorage.setItem("poa_flash", "Change your temporary password to unlock the platform.");
      window.location.replace("/change-password.html");
      throw new Error("Password change required.");
    }
    if (user.role !== role) {
      window.location.replace(HOME[user.role] || "/login.html");
      throw new Error("Role mismatch.");
    }

    let activeKey = page;
    if (role === "judge") {
      if (page === "submissions" && POA.ui.queryParam("status") === "submitted") activeKey = "review";
      if (page === "evaluation") activeKey = "submissions";
    }
    if (page === "challenge-view") activeKey = "challenges";

    const title = (TITLES[role] && TITLES[role][page]) || "PHOTO OSINT ARENA";
    document.title = `${title} · Photo OSINT Arena`;
    renderSidebar(user, role, activeKey);
    renderTopbar(user, role, title);

    const sidebar = document.getElementById("sidebar");
    const scrim = document.getElementById("sidebar-scrim");
    const menuButton = document.getElementById("mobile-menu-button");
    menuButton?.addEventListener("click", () => document.body.classList.toggle("sidebar-open"));
    scrim?.addEventListener("click", closeMobileSidebar);
    sidebar?.querySelectorAll(".nav-link").forEach((link) => link.addEventListener("click", closeMobileSidebar));

    document.getElementById("logout-button")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      await POA.api.logout();
    });

    icons();
    const flash = sessionStorage.getItem("poa_flash");
    if (flash) {
      sessionStorage.removeItem("poa_flash");
      toast(flash, "success");
    }
    return user;
  }

  POA.shell = { init, HOME, NAV, TITLES };
})();
