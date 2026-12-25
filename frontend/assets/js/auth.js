/* global window, document, sessionStorage */
(function () {
  "use strict";
  const POA = (window.POA = window.POA || {});
  const { icons, showFormAlert, setBusy, toast } = POA.ui;
  const HOME = { admin: "/admin/dashboard.html", participant: "/participant/dashboard.html", judge: "/judge/dashboard.html" };
  const page = document.body.dataset.page;

  function initialisePasswordToggles() {
    document.querySelectorAll("[data-toggle-password]").forEach((button) => {
      button.addEventListener("click", () => {
        const input = document.getElementById(button.dataset.togglePassword);
        if (!input) return;
        const reveal = input.type === "password";
        input.type = reveal ? "text" : "password";
        button.setAttribute("aria-label", reveal ? "Hide password" : "Show password");
        button.innerHTML = `<i data-lucide="${reveal ? "eye-off" : "eye"}"></i>`;
        icons();
      });
    });
  }

  async function initLogin() {
    icons();
    initialisePasswordToggles();
    const form = document.getElementById("login-form");
    const alertBox = document.getElementById("login-alert");
    const submit = document.getElementById("login-submit");
    const identifier = document.getElementById("identifier");
    const password = document.getElementById("password");

    if (new URLSearchParams(window.location.search).get("expired")) {
      showFormAlert(alertBox, "Your session ended or expired. Sign in again to continue.", "warning");
    }

    // If a valid session already exists, skip the login screen.
    if (POA.api.auth.getToken()) {
      try {
        const me = await POA.api.get("/auth/me", { redirectOn401: false });
        window.location.replace(me.must_change_password ? "/change-password.html" : (HOME[me.role] || "/login.html"));
        return;
      } catch (error) {
        POA.api.auth.clear();
      }
    }

    identifier?.focus();
    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(alertBox, "");
      const idValue = (identifier.value || "").trim();
      const passwordValue = password.value || "";
      if (!idValue || !passwordValue) {
        showFormAlert(alertBox, "Enter the email or username and password assigned to your account.", "error");
        return;
      }
      setBusy(submit, true, "Authenticating…");
      try {
        const data = await POA.api.login(idValue, passwordValue);
        if (data.user.must_change_password) {
          sessionStorage.setItem("poa_flash", "Change your temporary password to unlock the platform.");
          window.location.replace("/change-password.html");
          return;
        }
        window.location.replace(HOME[data.user.role] || "/login.html");
      } catch (error) {
        showFormAlert(alertBox, error.message || "Sign-in failed. Try again.", "error");
        setBusy(submit, false);
        password.select?.();
      }
    });
  }

  async function initChangePassword() {
    icons();
    initialisePasswordToggles();
    const form = document.getElementById("change-password-form");
    const alertBox = document.getElementById("change-password-alert");
    const submit = document.getElementById("change-password-submit");
    const note = document.getElementById("change-password-note");
    const backLink = document.getElementById("change-password-back");

    if (!POA.api.auth.getToken()) {
      window.location.replace("/login.html");
      return;
    }
    let me;
    try {
      me = await POA.api.get("/auth/me", { redirectOn401: false });
    } catch (error) {
      POA.api.auth.clear();
      window.location.replace("/login.html?expired=1");
      return;
    }
    const forced = Boolean(me.must_change_password);
    if (forced) {
      if (note) {
        note.className = "alert alert-warning mb-3";
        note.innerHTML = '<i data-lucide="key-round"></i><span>You are using a temporary password. Choose a new password before you continue.</span>';
        note.hidden = false;
      }
      if (backLink) backLink.classList.add("hidden");
    } else if (backLink) {
      backLink.href = HOME[me.role] || "/login.html";
      backLink.classList.remove("hidden");
    }
    icons();

    form?.addEventListener("submit", async (event) => {
      event.preventDefault();
      showFormAlert(alertBox, "");
      const current = document.getElementById("current-password").value;
      const next = document.getElementById("new-password").value;
      const confirm = document.getElementById("confirm-password").value;
      if (!current) return showFormAlert(alertBox, "Enter your current or temporary password.", "error");
      if (next.length < 10) return showFormAlert(alertBox, "The new password must be at least 10 characters long.", "error");
      if (next !== confirm) return showFormAlert(alertBox, "The new passwords do not match.", "error");
      if (next === current) return showFormAlert(alertBox, "The new password must be different from the current password.", "error");
      setBusy(submit, true, "Updating password…");
      try {
        const data = await POA.api.post("/auth/change-password", { current_password: current, new_password: next }, { redirectOn401: false });
        POA.api.auth.setToken(data.access_token);
        sessionStorage.setItem("poa_flash", "Password updated successfully.");
        window.location.replace(HOME[data.user.role] || "/login.html");
      } catch (error) {
        showFormAlert(alertBox, error.message || "Could not update your password.", "error");
        setBusy(submit, false);
        if (error.status === 401) {
          window.setTimeout(() => window.location.replace("/login.html?expired=1"), 800);
        }
      }
    });
  }

  if (page === "login") initLogin();
  if (page === "change-password") initChangePassword();
})();
